#!/usr/bin/env python3
"""Scan Finn's local owned music Vault (`~/Music/Vault/Library`) into Bronze Parquet.

Produces:
  - data/bronze/raw_local_library_albums.parquet
  - data/bronze/raw_local_library_tracks.parquet

Uses strict NFKD canonical key parity (`pipelines/text_norm.py`) so owned albums join
cleanly against DuckDB (`mart_album_engagement`, `stg_musicdb_albums`, `raw_bandcamp_fan`),
the Cosmic Starfield, and FastAPI's live Vault streaming endpoints.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipelines.import_vault_inbox import (
    AUDIO_EXTS,
    EXTRA_EXTS,
    JUNK_NAMES,
    choose_album_metadata,
    collect_folder_files,
    is_hidden_fs_name,
    safe_probe_track,
)
from pipelines.text_norm import core_album_norm, make_canonical_key, norm_text

BRONZE_DIR = REPO_ROOT / "data" / "bronze"
ALBUMS_PARQUET = BRONZE_DIR / "raw_local_library_albums.parquet"
TRACKS_PARQUET = BRONZE_DIR / "raw_local_library_tracks.parquet"
LOSSLESS_EXTS = {".flac", ".wav", ".aiff", ".aif"}

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
COVER_PRIORITY = ("cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.png", "front.jpg", "front.png")

# Strict canonical genre taxonomy (~20 buckets) to prevent tag explosion from messy ID3/Vorbis tags.
_JUNK_GENRES = frozenset({
    "trop rock", "other", "unknown", "misc", "miscellaneous", "none", "n/a", "na",
    "general", "genre", "music", "various", "podcast", "audiobook", "speech",
    "soundtrack", "ost", "books & spoken", "unclassifiable", "seen live",
    "favorites", "favourites", "usa", "uk", "american", "british", "english",
    "german", "danish", "canadian", "swedish", "australian", "french", "japanese",
    "album", "lp", "ep", "vinyl", "cd", "flac", "mp3", "compilation", "live",
})

_GENRE_EXACT_MAP: dict[str, str] = {
    # Indie
    "indie": "indie",
    "indie rock": "indie",
    "indie-rock": "indie",
    "indierock": "indie",
    "indie pop": "indie",
    "indie-pop": "indie",
    "indie pop/rock": "indie",
    "indie punk": "indie",
    "jangle pop": "indie",
    "britpop": "indie",
    "slacker rock": "indie",
    "lo-fi": "indie",
    "lofi": "indie",
    "lo-fi indie": "indie",
    "garage rock": "indie",
    "chamber pop": "indie",
    "baroque pop": "indie",
    "art rock": "indie",
    "college rock": "indie",
    "twee pop": "indie",
    # Alternative
    "alternative": "alternative",
    "alt rock": "alternative",
    "alt-rock": "alternative",
    "alt. rock": "alternative",
    "alternative rock": "alternative",
    "alternative/indie": "alternative",
    "alternative & punk": "alternative",
    "grunge": "alternative",
    # Rock
    "rock": "rock",
    "pop rock": "rock",
    "pop/rock": "rock",
    "rock & roll": "rock",
    "rock and roll": "rock",
    "classic rock": "rock",
    "hard rock": "rock",
    "psychedelic": "rock",
    "psychedelic rock": "rock",
    "psych rock": "rock",
    "neo-psychedelic": "rock",
    "neo-psychedelia": "rock",
    "progressive rock": "rock",
    "prog rock": "rock",
    "krautrock": "rock",
    "stoner rock": "rock",
    "blues rock": "rock",
    "southern rock": "rock",
    "heartland rock": "rock",
    "garage": "rock",
    # Post-hardcore / Screamo
    "post-hardcore": "post-hardcore",
    "post hardcore": "post-hardcore",
    "posthardcore": "post-hardcore",
    "melodic hardcore": "post-hardcore",
    "screamo": "post-hardcore",
    "skramz": "post-hardcore",
    "emoviolence": "post-hardcore",
    # Emo
    "emo": "emo",
    "midwest emo": "emo",
    "emo revival": "emo",
    "emo pop": "emo",
    "indie emo": "emo",
    # Hardcore
    "hardcore": "hardcore",
    "hardcore punk": "hardcore",
    "hc": "hardcore",
    "mathcore": "hardcore",
    "metalcore": "hardcore",
    "metallic hardcore": "hardcore",
    "grindcore": "hardcore",
    "powerviolence": "hardcore",
    "beatdown": "hardcore",
    "youth crew": "hardcore",
    "crossover": "hardcore",
    # Punk
    "punk": "punk",
    "punk rock": "punk",
    "pop punk": "punk",
    "pop-punk": "punk",
    "skate punk": "punk",
    "garage punk": "punk",
    "folk punk": "punk",
    "anarcho-punk": "punk",
    "crust punk": "punk",
    "ska punk": "punk",
    # Post-punk
    "post-punk": "post-punk",
    "post punk": "post-punk",
    "postpunk": "post-punk",
    "new wave": "post-punk",
    "darkwave": "post-punk",
    "coldwave": "post-punk",
    "goth rock": "post-punk",
    "gothic rock": "post-punk",
    "no wave": "post-punk",
    "synth-punk": "post-punk",
    # Shoegaze / Dream pop / Slowcore
    "shoegaze": "shoegaze",
    "dream pop": "shoegaze",
    "dreampop": "shoegaze",
    "dream-pop": "shoegaze",
    "slowcore": "shoegaze",
    "sadcore": "shoegaze",
    "blackgaze": "shoegaze",
    "blackened shoegaze": "shoegaze",
    "nu-gaze": "shoegaze",
    "noise pop": "shoegaze",
    "ethereal wave": "shoegaze",
    # Post-rock / Math rock
    "post-rock": "post-rock",
    "post rock": "post-rock",
    "postrock": "post-rock",
    "math rock": "post-rock",
    "math-rock": "post-rock",
    "instrumental rock": "post-rock",
    # Noise rock
    "noise rock": "noise rock",
    "noise-rock": "noise rock",
    "noise": "noise rock",
    "experimental rock": "noise rock",
    "experimental": "noise rock",
    "industrial": "noise rock",
    "avant-garde": "noise rock",
    # Metal
    "metal": "metal",
    "heavy metal": "metal",
    "black metal": "metal",
    "atmospheric black metal": "metal",
    "doom metal": "metal",
    "doom": "metal",
    "sludge metal": "metal",
    "sludge": "metal",
    "post-metal": "metal",
    "post metal": "metal",
    "death metal": "metal",
    "thrash metal": "metal",
    "progressive metal": "metal",
    "stoner metal": "metal",
    # Folk / Singer-songwriter / Country
    "folk": "folk",
    "indie folk": "folk",
    "indie-folk": "folk",
    "folk rock": "folk",
    "folk-rock": "folk",
    "ambient folk": "folk",
    "chamber folk": "folk",
    "neofolk": "folk",
    "singer-songwriter": "folk",
    "singer/songwriter": "folk",
    "acoustic": "folk",
    "americana": "folk",
    "country": "folk",
    "alt-country": "folk",
    "alt country": "folk",
    "southern gothic": "folk",
    "bluegrass": "folk",
    # Pop
    "pop": "pop",
    "art pop": "pop",
    "power pop": "pop",
    "synthpop": "pop",
    "synth-pop": "pop",
    "electropop": "pop",
    "bedroom pop": "pop",
    "hyperpop": "pop",
    "dance-pop": "pop",
    "europop": "pop",
    "k-pop": "pop",
    "j-pop": "pop",
    # Electronic
    "electronic": "electronic",
    "electronica": "electronic",
    "electro": "electronic",
    "house": "electronic",
    "deep house": "electronic",
    "tech house": "electronic",
    "dance": "electronic",
    "dance & house": "electronic",
    "edm": "electronic",
    "techno": "electronic",
    "ambient": "electronic",
    "ambient electronic": "electronic",
    "idm": "electronic",
    "downtempo": "electronic",
    "trip-hop": "electronic",
    "trip hop": "electronic",
    "drum & bass": "electronic",
    "drum and bass": "electronic",
    "dnb": "electronic",
    "dubstep": "electronic",
    "uk garage": "electronic",
    "breakbeat": "electronic",
    "trance": "electronic",
    "synthwave": "electronic",
    "chillwave": "electronic",
    "vaporwave": "electronic",
    "minimal": "electronic",
    "glitch": "electronic",
    # Hip-Hop
    "hip-hop": "hip-hop",
    "hip hop": "hip-hop",
    "hip.hop": "hip-hop",
    "hiphop": "hip-hop",
    "rap": "hip-hop",
    "rap & hip-hop": "hip-hop",
    "hip-hop/rap": "hip-hop",
    "hip hop/rap": "hip-hop",
    "rap/hip-hop": "hip-hop",
    "trap": "hip-hop",
    "boom bap": "hip-hop",
    "grime": "hip-hop",
    "alternative hip-hop": "hip-hop",
    "underground hip-hop": "hip-hop",
    "experimental hip-hop": "hip-hop",
    "abstract hip hop": "hip-hop",
    # R&B / Soul / Funk
    "r&b": "r&b",
    "rnb": "r&b",
    "r&b/soul": "r&b",
    "soul": "r&b",
    "neo-soul": "r&b",
    "neo soul": "r&b",
    "funk": "r&b",
    "motown": "r&b",
    "contemporary r&b": "r&b",
    "alternative r&b": "r&b",
    # Jazz / Blues
    "jazz": "jazz",
    "nu jazz": "jazz",
    "spiritual jazz": "jazz",
    "free jazz": "jazz",
    "acid jazz": "jazz",
    "jazz fusion": "jazz",
    "fusion": "jazz",
    "bossa nova": "jazz",
    "swing": "jazz",
    "bebop": "jazz",
    "blues": "jazz",
    "rhythm & blues": "jazz",
    # Classical
    "classical": "classical",
    "modern classical": "classical",
    "contemporary classical": "classical",
    "neo-classical": "classical",
    "neoclassical": "classical",
    "chamber music": "classical",
    "orchestral": "classical",
    "minimalism": "classical",
    "piano": "classical",
    # Reggae / Dub / Ska
    "reggae": "reggae",
    "dub": "reggae",
    "ska": "reggae",
    "rocksteady": "reggae",
    "dancehall": "reggae",
}

_GENRE_SUBSTRING_RULES: tuple[tuple[str, str], ...] = (
    ("post-hardcore", "post-hardcore"),
    ("post hardcore", "post-hardcore"),
    ("screamo", "post-hardcore"),
    ("shoegaze", "shoegaze"),
    ("blackgaze", "shoegaze"),
    ("dream pop", "shoegaze"),
    ("slowcore", "shoegaze"),
    ("post-punk", "post-punk"),
    ("post punk", "post-punk"),
    ("post-rock", "post-rock"),
    ("post rock", "post-rock"),
    ("math rock", "post-rock"),
    ("noise rock", "noise rock"),
    ("hip-hop", "hip-hop"),
    ("hip hop", "hip-hop"),
    ("hip.hop", "hip-hop"),
    ("hiphop", "hip-hop"),
    ("rap", "hip-hop"),
    ("hardcore", "hardcore"),
    ("mathcore", "hardcore"),
    ("metalcore", "hardcore"),
    ("metal", "metal"),
    ("punk", "punk"),
    ("emo", "emo"),
    ("indie folk", "folk"),
    ("folk", "folk"),
    ("singer-songwriter", "folk"),
    ("country", "folk"),
    ("americana", "folk"),
    ("indie", "indie"),
    ("electronic", "electronic"),
    ("techno", "electronic"),
    ("house", "electronic"),
    ("ambient", "electronic"),
    ("dance", "electronic"),
    ("r&b", "r&b"),
    ("soul", "r&b"),
    ("funk", "r&b"),
    ("jazz", "jazz"),
    ("blues", "jazz"),
    ("classical", "classical"),
    ("reggae", "reggae"),
    ("alternative", "alternative"),
    ("alt rock", "alternative"),
    ("pop", "pop"),
    ("rock", "rock"),
)

_ID3_NUM_RE = re.compile(r"^\(?\d+\)?$")
_GENRE_SPLIT_RE = re.compile(r"[,;/|]+")


def _map_single_genre(raw: str) -> str | None:
    s = re.sub(r"\s+", " ", (raw or "").strip()).lower()
    if not s or len(s) < 2 or _ID3_NUM_RE.match(s) or s in _JUNK_GENRES:
        return None
    if s in _GENRE_EXACT_MAP:
        return _GENRE_EXACT_MAP[s]
    # Also handle leading ID3 numeric prefix like "(17)Rock"
    s_stripped = re.sub(r"^\(\d+\)\s*", "", s).strip()
    if not s_stripped or s_stripped in _JUNK_GENRES:
        return None
    if s_stripped in _GENRE_EXACT_MAP:
        return _GENRE_EXACT_MAP[s_stripped]
    for needle, canon in _GENRE_SUBSTRING_RULES:
        if needle in s_stripped:
            return canon
    return None


def normalize_genres(raw_values: str | Iterable[str] | None, max_tags: int = 2) -> str:
    """Normalize raw genre strings (ID3/Vorbis/MusicDB) into <= max_tags clean canonical buckets."""
    if not raw_values:
        return ""
    items = [raw_values] if isinstance(raw_values, str) else list(raw_values)
    counts: Counter[str] = Counter()
    order: list[str] = []

    for item in items:
        if not item:
            continue
        raw = str(item).strip()
        if not raw:
            continue
        # Check full string first (protects "R&B", "Dance & House", "Rap & Hip-Hop", "Indie Pop/Rock")
        whole = _map_single_genre(raw)
        parts = _GENRE_SPLIT_RE.split(raw)
        if len(parts) == 1:
            if whole:
                if whole not in counts:
                    order.append(whole)
                counts[whole] += 1
            continue
        for part in parts:
            mapped = _map_single_genre(part)
            if mapped:
                if mapped not in counts:
                    order.append(mapped)
                counts[mapped] += 1

    if not counts:
        return ""
    # Prefer most frequent canonical genre across tracks/sources, preserving first-seen order on ties
    ranked = sorted(order, key=lambda g: (-counts[g], order.index(g)))
    return ", ".join(ranked[:max_tags])


def _probe_track_genre(path: Path) -> str:
    """Lightweight single-track ffprobe reading only embedded genre tags (used for fast Parquet migration)."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format_tags=genre:stream_tags=genre",
        "-of",
        "json",
        str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(res.stdout)
    except Exception:
        return ""
    raw_tags: list[str] = []
    fmt_tags = (data.get("format") or {}).get("tags") or {}
    for k, v in fmt_tags.items():
        if k.lower() == "genre" and v:
            raw_tags.append(str(v).strip())
    for st in data.get("streams") or []:
        for k, v in (st.get("tags") or {}).items():
            if k.lower() == "genre" and v:
                raw_tags.append(str(v).strip())
    return normalize_genres(raw_tags)


def short_id(rel_path: str) -> str:
    return hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:16]


def pick_cover_file(extra_files: list[Path]) -> Path | None:
    by_lower = {p.name.lower(): p for p in extra_files}
    for cand in COVER_PRIORITY:
        if cand in by_lower:
            return by_lower[cand]
    imgs = [p for p in extra_files if p.suffix.lower() in IMAGE_EXTS]
    if imgs:
        # Prefer largest image if no explicit cover.jpg
        return max(imgs, key=lambda p: p.stat().st_size)
    return None


def classify_extra(p: Path) -> str:
    ext = p.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext == ".pdf":
        return "pdf"
    return "text"


def format_badge_for_tracks(tracks) -> tuple[str, bool, int, int, str]:
    exts = Counter(t.ext for t in tracks)
    top_ext = exts.most_common(1)[0][0]
    primary_fmt = top_ext.lstrip(".").upper()
    is_lossless = all(t.ext in LOSSLESS_EXTS for t in tracks)
    sr = Counter(t.sample_rate for t in tracks).most_common(1)[0][0]
    bd = Counter(t.bit_depth for t in tracks).most_common(1)[0][0]
    sr_khz = f"{sr / 1000:.1f}".rstrip("0").rstrip(".")

    if top_ext == ".flac":
        badge = f"FLAC {bd}/{sr_khz}"
    elif top_ext == ".mp3":
        avg_kbps = int(
            round(
                sum((t.size_bytes * 8 / max(t.duration_s, 1.0)) / 1000.0 for t in tracks) / max(len(tracks), 1)
            )
        )
        # Snap near 320 to 320 for clean display
        if 305 <= avg_kbps <= 335:
            badge = "MP3 320"
        elif avg_kbps > 0:
            badge = f"MP3 {avg_kbps}k"
        else:
            badge = "MP3"
    else:
        badge = primary_fmt

    return primary_fmt, is_lossless, bd, sr, badge


def scan_album_dir(album_dir: Path, library_root: Path) -> tuple[dict, list[dict]] | None:
    audio_files, extra_files = collect_folder_files(album_dir, recursive=False)
    if not audio_files:
        return None

    tracks = [t for p in audio_files if (t := safe_probe_track(p)) is not None]
    if not tracks:
        return None
    tracks.sort(key=lambda t: (t.disc_num, t.track_num, t.src_path.name))

    fb_artist = album_dir.parent.name
    fb_album = album_dir.name
    album_artist, album, year_str = choose_album_metadata(tracks, fb_artist, fb_album)
    year_int = int(year_str) if year_str.isdigit() else None

    ckey = make_canonical_key(album_artist, album) or f"{norm_text(album_artist)}::{core_album_norm(album)}"
    folder_rel = str(album_dir.relative_to(library_root))
    vault_album_id = short_id(folder_rel)

    primary_fmt, is_lossless, bd, sr, badge = format_badge_for_tracks(tracks)
    cover_file = pick_cover_file(extra_files)
    cover_rel = str(cover_file.relative_to(library_root)) if cover_file else ""

    extras_payload = []
    for ef in extra_files:
        extras_payload.append(
            {
                "name": ef.name,
                "rel_path": str(ef.relative_to(library_root)),
                "kind": classify_extra(ef),
                "size_bytes": ef.stat().st_size,
            }
        )

    total_bytes = sum(t.size_bytes for t in tracks) + sum(e["size_bytes"] for e in extras_payload)
    total_dur = round(sum(t.duration_s for t in tracks), 2)
    now_ts = time.time()
    added_at = max(p.stat().st_mtime for p in audio_files)

    album_row = {
        "vault_album_id": vault_album_id,
        "canonical_album_key": ckey,
        "artist_norm": norm_text(album_artist),
        "album_norm": core_album_norm(album),
        "artist": album_artist,
        "album": album,
        "year": year_int,
        "genre": normalize_genres([t.genre for t in tracks if t.genre]),
        "folder_rel": folder_rel,
        "folder_abs": str(album_dir),
        "track_count": len(tracks),
        "total_duration_s": total_dur,
        "total_bytes": total_bytes,
        "primary_format": primary_fmt,
        "is_lossless": is_lossless,
        "bit_depth": bd,
        "sample_rate": sr,
        "format_badge": badge,
        "cover_rel": cover_rel,
        "has_embedded_art": any(t.has_attached_pic for t in tracks),
        "extras_json": json.dumps(extras_payload, ensure_ascii=False),
        "extras_count": len(extras_payload),
        "booklet_count": sum(1 for e in extras_payload if e["kind"] == "pdf" or (e["kind"] == "image" and e["rel_path"] != cover_rel)),
        "added_at": added_at,
        "indexed_at": now_ts,
    }

    track_rows = []
    for idx, t in enumerate(tracks, start=1):
        file_rel = str(t.src_path.relative_to(library_root))
        kbps = int(round((t.size_bytes * 8 / max(t.duration_s, 1.0)) / 1000.0)) if t.duration_s > 0 else 0
        track_rows.append(
            {
                "track_id": short_id(file_rel),
                "vault_album_id": vault_album_id,
                "canonical_album_key": ckey,
                "disc_num": t.disc_num,
                "track_num": t.track_num if t.track_num > 0 else idx,
                "title": t.title,
                "artist": t.artist or album_artist,
                "album_artist": album_artist,
                "album": album,
                "year": year_int,
                "duration_s": round(t.duration_s, 2),
                "codec": t.codec,
                "ext": t.ext,
                "bit_depth": t.bit_depth,
                "sample_rate": t.sample_rate,
                "bitrate_kbps": kbps,
                "channels": t.channels,
                "size_bytes": t.size_bytes,
                "has_attached_pic": t.has_attached_pic,
                "file_rel": file_rel,
                "file_abs": str(t.src_path),
                "mtime": t.src_path.stat().st_mtime,
            }
        )

    return album_row, track_rows


def _load_existing_cache() -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """Load existing Bronze Parquet rows keyed for incremental directory reuse."""
    if not (ALBUMS_PARQUET.exists() and TRACKS_PARQUET.exists()):
        return {}, {}
    try:
        alb_rows = pq.read_table(ALBUMS_PARQUET).to_pylist()
        trk_rows = pq.read_table(TRACKS_PARQUET).to_pylist()
    except Exception:
        return {}, {}
    cached_albums = {r["folder_rel"]: r for r in alb_rows if r.get("folder_rel")}
    cached_tracks: dict[str, list[dict]] = {}
    for tr in trk_rows:
        aid = tr.get("vault_album_id")
        if aid:
            cached_tracks.setdefault(aid, []).append(tr)
    return cached_albums, cached_tracks


def _dir_matches_cache(
    album_dir: Path,
    library_root: Path,
    prev_alb: dict,
    prev_trks: list[dict],
) -> bool:
    """True when an album folder's audio & extra files are unchanged since the last scan."""
    try:
        audio_files, extra_files = collect_folder_files(album_dir, recursive=False)
        if len(audio_files) != len(prev_trks):
            return False
        curr_audio_sig = sorted(
            (str(p.relative_to(library_root)), st.st_size, int(st.st_mtime))
            for p in audio_files
            for st in (p.stat(),)
        )
        prev_audio_sig = sorted(
            (t["file_rel"], int(t["size_bytes"]), int(t["mtime"]))
            for t in prev_trks
        )
        if curr_audio_sig != prev_audio_sig:
            return False
        curr_extra_sig = sorted((p.name, p.stat().st_size) for p in extra_files)
        prev_extra_sig = sorted(
            (e["name"], int(e["size_bytes"]))
            for e in json.loads(prev_alb.get("extras_json") or "[]")
        )
        return curr_extra_sig == prev_extra_sig
    except OSError:
        return False


def ingest_vault(vault_root: Path, workers: int = 6, full: bool = False) -> tuple[int, int]:
    library_root = vault_root / "Library"
    BRONZE_DIR.mkdir(parents=True, exist_ok=True)

    album_dirs: list[Path] = []
    if library_root.exists():
        for root, dirnames, filenames in os.walk(library_root):
            dirnames[:] = [d for d in dirnames if not is_hidden_fs_name(d)]
            if any(Path(f).suffix.lower() in AUDIO_EXTS and not is_hidden_fs_name(f) for f in filenames):
                album_dirs.append(Path(root))
    album_dirs.sort()

    cached_albums, cached_tracks = ({}, {}) if full else _load_existing_cache()

    album_rows: list[dict] = []
    track_rows: list[dict] = []
    dirs_to_scan: list[Path] = []
    rows_needing_genre: list[tuple[dict, Path]] = []

    for d in album_dirs:
        folder_rel = str(d.relative_to(library_root))
        prev_alb = cached_albums.get(folder_rel)
        if prev_alb is not None:
            prev_trks = cached_tracks.get(prev_alb["vault_album_id"], [])
            if _dir_matches_cache(d, library_root, prev_alb, prev_trks):
                if "genre" not in prev_alb or prev_alb["genre"] is None:
                    prev_alb = dict(prev_alb)
                    prev_alb["genre"] = ""
                    if prev_trks:
                        rows_needing_genre.append((prev_alb, Path(prev_trks[0]["file_abs"])))
                album_rows.append(prev_alb)
                track_rows.extend(prev_trks)
                continue
        dirs_to_scan.append(d)

    if rows_needing_genre:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(_probe_track_genre, p): row for row, p in rows_needing_genre}
            for fut in concurrent.futures.as_completed(futs):
                futs[fut]["genre"] = fut.result()

    if dirs_to_scan:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(scan_album_dir, d, library_root) for d in dirs_to_scan]
            for fut in futs:
                res = fut.result()
                if res is not None:
                    arow, trows = res
                    album_rows.append(arow)
                    track_rows.extend(trows)

    album_rows.sort(key=lambda r: (r["artist"].lower(), r["year"] or 0, r["album"].lower()))
    track_rows.sort(key=lambda r: (r["vault_album_id"], r["disc_num"], r["track_num"]))

    album_schema = pa.schema(
        [
            ("vault_album_id", pa.string()),
            ("canonical_album_key", pa.string()),
            ("artist_norm", pa.string()),
            ("album_norm", pa.string()),
            ("artist", pa.string()),
            ("album", pa.string()),
            ("year", pa.int32()),
            ("genre", pa.string()),
            ("folder_rel", pa.string()),
            ("folder_abs", pa.string()),
            ("track_count", pa.int32()),
            ("total_duration_s", pa.float64()),
            ("total_bytes", pa.int64()),
            ("primary_format", pa.string()),
            ("is_lossless", pa.bool_()),
            ("bit_depth", pa.int32()),
            ("sample_rate", pa.int32()),
            ("format_badge", pa.string()),
            ("cover_rel", pa.string()),
            ("has_embedded_art", pa.bool_()),
            ("extras_json", pa.string()),
            ("extras_count", pa.int32()),
            ("booklet_count", pa.int32()),
            ("added_at", pa.float64()),
            ("indexed_at", pa.float64()),
        ]
    )
    track_schema = pa.schema(
        [
            ("track_id", pa.string()),
            ("vault_album_id", pa.string()),
            ("canonical_album_key", pa.string()),
            ("disc_num", pa.int32()),
            ("track_num", pa.int32()),
            ("title", pa.string()),
            ("artist", pa.string()),
            ("album_artist", pa.string()),
            ("album", pa.string()),
            ("year", pa.int32()),
            ("duration_s", pa.float64()),
            ("codec", pa.string()),
            ("ext", pa.string()),
            ("bit_depth", pa.int32()),
            ("sample_rate", pa.int32()),
            ("bitrate_kbps", pa.int32()),
            ("channels", pa.int32()),
            ("size_bytes", pa.int64()),
            ("has_attached_pic", pa.bool_()),
            ("file_rel", pa.string()),
            ("file_abs", pa.string()),
            ("mtime", pa.float64()),
        ]
    )

    tmp_alb = ALBUMS_PARQUET.with_suffix(".parquet.tmp")
    tmp_trk = TRACKS_PARQUET.with_suffix(".parquet.tmp")
    pq.write_table(pa.Table.from_pylist(album_rows, schema=album_schema), tmp_alb)
    pq.write_table(pa.Table.from_pylist(track_rows, schema=track_schema), tmp_trk)
    tmp_alb.replace(ALBUMS_PARQUET)
    tmp_trk.replace(TRACKS_PARQUET)

    return len(album_rows), len(track_rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Index ~/Music/Vault/Library into Bronze Parquet")
    parser.add_argument("--vault", type=Path, default=Path.home() / "Music" / "Vault")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--full", action="store_true", help="Force full ffprobe rescan of every album (ignore Parquet cache)")
    args = parser.parse_args()

    t0 = time.time()
    n_alb, n_trk = ingest_vault(args.vault.expanduser(), workers=args.workers, full=args.full)
    dt = time.time() - t0
    print(f"Indexed {n_alb} albums ({n_trk} tracks) from {args.vault} -> {ALBUMS_PARQUET.name} in {dt:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
