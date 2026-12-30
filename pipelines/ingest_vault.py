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
import sys
import time
from collections import Counter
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


def ingest_vault(vault_root: Path, workers: int = 6) -> tuple[int, int]:
    library_root = vault_root / "Library"
    BRONZE_DIR.mkdir(parents=True, exist_ok=True)

    album_dirs: list[Path] = []
    if library_root.exists():
        for root, dirnames, filenames in os.walk(library_root):
            dirnames[:] = [d for d in dirnames if not is_hidden_fs_name(d)]
            if any(Path(f).suffix.lower() in AUDIO_EXTS and not is_hidden_fs_name(f) for f in filenames):
                album_dirs.append(Path(root))
    album_dirs.sort()

    album_rows: list[dict] = []
    track_rows: list[dict] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(scan_album_dir, d, library_root) for d in album_dirs]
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
    args = parser.parse_args()

    t0 = time.time()
    n_alb, n_trk = ingest_vault(args.vault.expanduser(), workers=args.workers)
    dt = time.time() - t0
    print(f"Indexed {n_alb} albums ({n_trk} tracks) from {args.vault} -> {ALBUMS_PARQUET.name} in {dt:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
