"""Sonic Lake Local Vault Importer & Audio Integrity Pipeline.

Organizes Bandcamp ZIP downloads, CD rips, and existing audio album folders into a
clean, app-agnostic local Vault:

    ~/Music/Vault/Library/<Album Artist>/<Year> - <Album>/<NN> - <Title>.<ext>

Capabilities:
  - Scans ZIP archives (Bandcamp FLAC/MP3 downloads) or loose album folders
  - Caps hi-res FLACs (>16-bit or >48 kHz) to 16-bit / 44.1 kHz FLAC (level 8)
    via ffmpeg + libsoxr (precision=28, triangular dither), preserving all tags
    and embedded cover art
  - Leaves native 16-bit / <=48 kHz FLACs and MP3s bit-identical
  - Verifies EVERY imported FLAC file with `flac -t` (MD5 stream integrity)
  - Preserves cover art, jacket scans, PDF booklets, and text liner notes
  - Supports deduplicating & migrating an existing legacy folder (e.g., Apple
    Music's Media.localized), optionally deleting legacy MP3 albums once
    verified lossless replacements exist in the Vault
"""

from __future__ import annotations

import argparse
import concurrent.futures
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipelines.text_norm import core_album_norm, make_canonical_key, norm_text

AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".aiff", ".aif"}
LOSSLESS_EXTS = {".flac", ".wav", ".aiff", ".aif"}
LOSSY_EXTS = AUDIO_EXTS - LOSSLESS_EXTS
EXTRA_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".pdf", ".txt", ".log", ".cue"}
JUNK_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}
YEAR_RE = re.compile(r"(19|20)\d{2}")
TRACK_NUM_RE = re.compile(r"^\s*(\d+)")


@dataclass
class TrackInfo:
    src_path: Path
    ext: str
    codec: str
    sample_rate: int
    bit_depth: int
    channels: int
    duration_s: float
    has_attached_pic: bool
    artist: str
    album_artist: str
    album: str
    title: str
    year: str
    track_num: int
    disc_num: int
    disc_total: int
    size_bytes: int
    genre: str = ""


@dataclass
class AlbumImportResult:
    source_label: str
    album_artist: str
    album: str
    year: str
    canonical_key: str
    dest_dir: Path
    track_count: int
    reencoded_count: int = 0
    copied_count: int = 0
    verified_flac_count: int = 0
    extras_copied: int = 0
    src_bytes: int = 0
    dest_bytes: int = 0
    formats: set[str] = field(default_factory=set)
    is_lossless: bool = False
    skipped_reason: str | None = None


def sanitize_filename(name: str, fallback: str = "Unknown") -> str:
    """Make a clean cross-platform filename while keeping Unicode readable."""
    if not name:
        return fallback
    s = name.strip()
    # Replace path separators & problematic chars
    s = s.replace("/", " - ").replace("\\", " - ").replace(":", " - ")
    s = re.sub(r'[*?"<>|]', "", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip(".")
    return s or fallback


def parse_int_pair(raw: str | None, default: int = 0) -> tuple[int, int]:
    """Parse tag values like '3/12' or '03' into (num, total)."""
    if not raw:
        return default, 0
    parts = str(raw).strip().split("/")
    m1 = TRACK_NUM_RE.match(parts[0])
    num = int(m1.group(1)) if m1 else default
    tot = 0
    if len(parts) > 1:
        m2 = TRACK_NUM_RE.match(parts[1])
        if m2:
            tot = int(m2.group(1))
    return num, tot


def extract_year(tags: dict[str, str]) -> str:
    for key in ("originaldate", "originalyear", "date", "year", "tdrc", "tyer"):
        val = tags.get(key)
        if val:
            m = YEAR_RE.search(str(val))
            if m:
                return m.group(0)
    return ""


def probe_track(path: Path) -> TrackInfo:
    """Read audio stream properties and metadata tags via ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration,size:format_tags:stream=index,codec_name,codec_type,sample_rate,bits_per_raw_sample,bits_per_sample,sample_fmt,channels:stream_tags:stream_disposition=attached_pic",
        "-of",
        "json",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio_stream is None:
        raise ValueError(f"No audio stream found in {path}")

    has_pic = any(
        s.get("codec_type") == "video"
        and (s.get("disposition", {}).get("attached_pic") == 1 or s.get("codec_name") in {"mjpeg", "png"})
        for s in streams
    )

    # Merge format tags and audio stream tags (case-insensitive keys)
    tags: dict[str, str] = {}
    for src_tags in (audio_stream.get("tags") or {}, fmt.get("tags") or {}):
        for k, v in src_tags.items():
            if v is not None and str(v).strip():
                tags[k.lower()] = str(v).strip()

    # Determine bit depth cleanly
    bit_depth = 0
    for k in ("bits_per_raw_sample", "bits_per_sample"):
        raw = audio_stream.get(k)
        if raw and str(raw).isdigit() and int(raw) > 0:
            bit_depth = int(raw)
            break
    if bit_depth == 0:
        sfmt = str(audio_stream.get("sample_fmt", "")).lower()
        if "s16" in sfmt:
            bit_depth = 16
        elif "s32" in sfmt or "flt" in sfmt:
            bit_depth = 24
        else:
            bit_depth = 16

    sample_rate = int(audio_stream.get("sample_rate") or 44100)
    channels = int(audio_stream.get("channels") or 2)
    duration_s = float(fmt.get("duration") or 0.0)
    size_bytes = int(fmt.get("size") or path.stat().st_size)

    artist = tags.get("artist") or tags.get("album_artist") or tags.get("albumartist") or ""
    album_artist = tags.get("album_artist") or tags.get("albumartist") or artist
    album = tags.get("album") or ""
    title = tags.get("title") or path.stem
    year = extract_year(tags)
    track_num, _ = parse_int_pair(tags.get("track") or tags.get("tracknumber"), 0)
    disc_num, disc_total = parse_int_pair(tags.get("disc") or tags.get("discnumber"), 1)

    return TrackInfo(
        src_path=path,
        ext=path.suffix.lower(),
        codec=str(audio_stream.get("codec_name") or "").lower(),
        sample_rate=sample_rate,
        bit_depth=bit_depth,
        channels=channels,
        duration_s=duration_s,
        has_attached_pic=has_pic,
        artist=artist,
        album_artist=album_artist,
        album=album,
        title=title,
        year=year,
        track_num=track_num,
        disc_num=disc_num or 1,
        disc_total=disc_total,
        size_bytes=size_bytes,
        genre=tags.get("genre") or "",
    )


def needs_flac_downsample(t: TrackInfo) -> bool:
    """True if FLAC exceeds 16-bit or 48 kHz (e.g., 24-bit/44.1k, 24-bit/48k, 24-bit/96k)."""
    return t.ext == ".flac" and (t.bit_depth > 16 or t.sample_rate > 48000)


def verify_flac(path: Path) -> None:
    """Run flac -t stream & MD5 integrity check; raises CalledProcessError on failure."""
    subprocess.run(
        ["flac", "-t", "--totally-silent", str(path)],
        check=True,
        capture_output=True,
    )


def process_single_track(
    t: TrackInfo,
    dest_path: Path,
    cap_16bit: bool = True,
    move_source: bool = False,
) -> tuple[str, int]:
    """Copy, move, or downsample track to dest_path, verifying FLAC integrity.

    Returns (action: 'reencoded' | 'copied' | 'moved', dest_bytes).
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if move_source and not (cap_16bit and needs_flac_downsample(t)):
        if t.ext == ".flac":
            verify_flac(t.src_path)
        shutil.move(str(t.src_path), str(dest_path))
        return "moved", dest_path.stat().st_size

    tmp_path = dest_path.with_suffix(dest_path.suffix + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    try:
        if cap_16bit and needs_flac_downsample(t):
            # High-precision SoX resample to 44.1kHz (if >44.1kHz) + triangular dither to 16-bit
            if t.sample_rate > 44100:
                af = "aresample=resampler=soxr:osr=44100:precision=28:dither_method=triangular"
            else:
                af = "aresample=dither_method=triangular"

            cmd = [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(t.src_path),
                "-map",
                "0:a:0",
                "-af",
                af,
                "-sample_fmt",
                "s16",
                "-c:a",
                "flac",
                "-compression_level",
                "8",
                "-map_metadata",
                "0",
            ]
            if t.has_attached_pic:
                cmd.extend(["-map", "0:v:0", "-c:v", "copy", "-disposition:v", "attached_pic"])
            else:
                cmd.append("-vn")
            cmd.extend(["-f", "flac", str(tmp_path)])
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            verify_flac(tmp_path)
            tmp_path.replace(dest_path)
            if move_source:
                t.src_path.unlink(missing_ok=True)
            return "reencoded", dest_path.stat().st_size
        else:
            shutil.copy2(t.src_path, tmp_path)
            if t.ext == ".flac":
                verify_flac(tmp_path)
            tmp_path.replace(dest_path)
            return "copied", dest_path.stat().st_size
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def choose_album_metadata(tracks: list[TrackInfo], fallback_artist: str = "", fallback_album: str = "") -> tuple[str, str, str]:
    """Derive consistent (album_artist, album, year) across all tracks in an album."""
    from collections import Counter

    # Group album_artist by normalized key so case/punctuation variants (e.g. 'by the' vs 'By The')
    # never falsely trigger 'Various Artists'.
    aa_groups: dict[str, Counter[str]] = {}
    for t in tracks:
        if not t.album_artist:
            continue
        nk = norm_text(t.album_artist) or t.album_artist.lower()
        aa_groups.setdefault(nk, Counter())[t.album_artist] += 1

    if len(aa_groups) > 1:
        ranked = sorted(aa_groups.items(), key=lambda kv: sum(kv[1].values()), reverse=True)
        top_group = ranked[0][1]
        top_cnt = sum(top_group.values())
        album_artist = top_group.most_common(1)[0][0] if top_cnt >= len(tracks) * 0.6 else "Various Artists"
    elif aa_groups:
        only_group = next(iter(aa_groups.values()))
        album_artist = only_group.most_common(1)[0][0]
    else:
        album_artist = fallback_artist or "Unknown Artist"

    alb_counts = Counter(t.album for t in tracks if t.album)
    album = alb_counts.most_common(1)[0][0] if alb_counts else (fallback_album or "Unknown Album")

    yr_counts = Counter(t.year for t in tracks if t.year)
    if yr_counts:
        year = yr_counts.most_common(1)[0][0]
    else:
        m_yr = re.match(r"^\s*((?:19|20)\d{2})\s*[-–—]\s*", fallback_album or "")
        year = m_yr.group(1) if m_yr else ""
    return album_artist, album, year


def build_track_filename(t: TrackInfo, multi_disc: bool, fallback_idx: int) -> str:
    num = t.track_num if t.track_num > 0 else fallback_idx
    title = sanitize_filename(t.title, fallback=f"Track {num:02d}")
    if multi_disc:
        return f"{t.disc_num}-{num:02d} - {title}{t.ext}"
    return f"{num:02d} - {title}{t.ext}"


def build_album_dest_dir(library_root: Path, album_artist: str, album: str, year: str) -> Path:
    artist_dir = sanitize_filename(album_artist, "Unknown Artist")
    album_clean = sanitize_filename(album, "Unknown Album")
    folder_name = f"{year} - {album_clean}" if year else album_clean
    return library_root / artist_dir / folder_name


def zip_has_audio(zip_path: Path) -> bool:
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for name in zf.namelist():
                if name.startswith("__MACOSX/") or name.endswith("/"):
                    continue
                if Path(name).suffix.lower() in AUDIO_EXTS:
                    return True
    except zipfile.BadZipFile:
        return False
    return False


def is_hidden_fs_name(name: str) -> bool:
    """True for hidden dotfiles/dotdirs (like .DS_Store, ._foo, .git), False for ellipsis titles like '...Like Clockwork'."""
    return name.startswith(".") and not name.startswith("..")


def collect_folder_files(folder: Path, recursive: bool = True) -> tuple[list[Path], list[Path]]:
    """Return (audio_files, extra_files) inside folder, skipping junk."""
    audio_files: list[Path] = []
    extra_files: list[Path] = []
    if recursive:
        walker = os.walk(folder)
    else:
        entries = sorted(folder.iterdir())
        walker = [(str(folder), [], [p.name for p in entries if p.is_file()])]
    for root, dirnames, filenames in walker:
        dirnames[:] = [d for d in dirnames if d != "__MACOSX" and not is_hidden_fs_name(d)]
        for fname in sorted(filenames):
            if is_hidden_fs_name(fname) or fname.lower() in JUNK_NAMES:
                continue
            p = Path(root) / fname
            ext = p.suffix.lower()
            if ext in AUDIO_EXTS:
                audio_files.append(p)
            elif ext in EXTRA_EXTS:
                extra_files.append(p)
    return sorted(audio_files), sorted(extra_files)


def safe_probe_track(path: Path) -> TrackInfo | None:
    try:
        return probe_track(path)
    except Exception as exc:
        print(f"  [WARN] Unreadable audio skipped: {path} ({exc})", file=sys.stderr)
        return None


def import_album_folder(
    src_folder: Path,
    library_root: Path,
    source_label: str,
    cap_16bit: bool = True,
    dry_run: bool = False,
    workers: int = 4,
    fallback_artist: str = "",
    fallback_album: str = "",
    move_source: bool = False,
    recursive: bool = True,
    preprobed_tracks: list[TrackInfo] | None = None,
    precollected_extras: list[Path] | None = None,
) -> AlbumImportResult:
    if preprobed_tracks is not None:
        tracks = list(preprobed_tracks)
        extra_files = list(precollected_extras or [])
    else:
        audio_files, extra_files = collect_folder_files(src_folder, recursive=recursive)
        if not audio_files:
            raise ValueError(f"No audio files found in {source_label}")
        tracks = [t for p in audio_files if (t := safe_probe_track(p)) is not None]
    if not tracks:
        raise ValueError(f"No readable audio files found in {source_label}")

    tracks.sort(key=lambda t: (t.disc_num, t.track_num, t.src_path.name))

    album_artist, album, year = choose_album_metadata(tracks, fallback_artist, fallback_album)
    ckey = make_canonical_key(album_artist, album) or f"{norm_text(album_artist)}::{core_album_norm(album)}"
    dest_dir = build_album_dest_dir(library_root, album_artist, album, year)

    disc_nums = {t.disc_num for t in tracks}
    multi_disc = len(disc_nums) > 1 or any(t.disc_num > 1 or t.disc_total > 1 for t in tracks)

    src_bytes = sum(t.size_bytes for t in tracks)
    formats = {f"{t.codec.upper()} {t.bit_depth}b/{t.sample_rate/1000:.1f}k" if t.ext == ".flac" else t.ext.lstrip(".").upper() for t in tracks}
    is_lossless = all(t.ext in LOSSLESS_EXTS for t in tracks)

    result = AlbumImportResult(
        source_label=source_label,
        album_artist=album_artist,
        album=album,
        year=year,
        canonical_key=ckey,
        dest_dir=dest_dir,
        track_count=len(tracks),
        src_bytes=src_bytes,
        formats=formats,
        is_lossless=is_lossless,
    )

    if dry_run:
        result.reencoded_count = sum(1 for t in tracks if cap_16bit and needs_flac_downsample(t))
        result.copied_count = len(tracks) - result.reencoded_count
        result.extras_copied = len(extra_files)
        return result

    dest_dir.mkdir(parents=True, exist_ok=True)

    # Deduplicate target filenames if two tracks share identical title & missing track_num
    seen_names: set[str] = set()
    jobs: list[tuple[TrackInfo, Path]] = []
    for idx, t in enumerate(tracks, start=1):
        fname = build_track_filename(t, multi_disc, idx)
        if fname.lower() in seen_names:
            stem = Path(fname).stem
            fname = f"{stem} ({idx}){t.ext}"
        seen_names.add(fname.lower())
        jobs.append((t, dest_dir / fname))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(process_single_track, t, dst, cap_16bit, move_source) for t, dst in jobs]
        for (t, _), fut in zip(jobs, futs):
            action, dbytes = fut.result()
            result.dest_bytes += dbytes
            if action == "reencoded":
                result.reencoded_count += 1
            else:
                result.copied_count += 1
            if t.ext == ".flac":
                result.verified_flac_count += 1

    # Copy or move cover art, PDF booklets, jacket scans, and liner notes
    for extra in extra_files:
        target = dest_dir / extra.name
        if not target.exists():
            if move_source:
                shutil.move(str(extra), str(target))
            else:
                shutil.copy2(extra, target)
            result.extras_copied += 1

    return result


def import_zip_archive(
    zip_path: Path,
    library_root: Path,
    cap_16bit: bool = True,
    dry_run: bool = False,
    workers: int = 4,
) -> AlbumImportResult:
    # Infer fallback artist/album from Bandcamp zip filename "<Artist> - <Album>.zip"
    fb_artist, fb_album = "", ""
    if " - " in zip_path.stem:
        fb_artist, fb_album = zip_path.stem.split(" - ", 1)
    with tempfile.TemporaryDirectory(prefix="sonic_vault_") as td:
        tmp_dir = Path(td)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp_dir)
        return import_album_folder(
            tmp_dir,
            library_root=library_root,
            source_label=zip_path.name,
            cap_16bit=cap_16bit,
            dry_run=dry_run,
            workers=workers,
            fallback_artist=fb_artist,
            fallback_album=fb_album,
        )


def make_compact_key(artist: str, album: str) -> str:
    """Punctuation/the/ampersand-tolerant fallback key so 'A.F.I'/'AFI' and 'Belle & Sebastian'/'Belle and Sebastian' match."""
    a_norm = re.sub(r"^the\s+", "", norm_text((artist or "").replace("&", " and ")))
    a = re.sub(r"[^a-z0-9]", "", a_norm)
    b = re.sub(r"[^a-z0-9]", "", core_album_norm(album or ""))
    return f"compact::{a}::{b}" if a and b else ""


def scan_existing_vault_keys(library_root: Path, workers: int = 6) -> dict[str, Path]:
    """Build canonical_key (and compact fallback key) -> album_dir map for every album in the Vault.

    Uses Bronze Parquet cache when available for near-instant lookups, probing only unindexed folders.
    """
    keys: dict[str, Path] = {}
    if not library_root.exists():
        return keys

    indexed_dirs: set[Path] = set()
    parquet_path = REPO_ROOT / "data" / "bronze" / "raw_local_library_albums.parquet"
    if parquet_path.exists():
        try:
            import pyarrow.parquet as pq

            tbl = pq.read_table(parquet_path, columns=["canonical_album_key", "artist", "album", "folder_abs"])
            for ckey, artist, album, folder_abs in zip(
                tbl["canonical_album_key"].to_pylist(),
                tbl["artist"].to_pylist(),
                tbl["album"].to_pylist(),
                tbl["folder_abs"].to_pylist(),
            ):
                p = Path(folder_abs)
                if p.exists() and str(p).startswith(str(library_root)):
                    indexed_dirs.add(p)
                    if ckey:
                        keys[ckey] = p
                    comp = make_compact_key(artist, album)
                    if comp:
                        keys.setdefault(comp, p)
        except Exception:
            indexed_dirs.clear()
            keys.clear()

    to_probe: list[tuple[Path, Path]] = []
    for root, dirnames, filenames in os.walk(library_root):
        dirnames[:] = [d for d in dirnames if not is_hidden_fs_name(d)]
        rpath = Path(root)
        if rpath in indexed_dirs:
            continue
        audio = [rpath / f for f in sorted(filenames) if Path(f).suffix.lower() in AUDIO_EXTS and not is_hidden_fs_name(f)]
        if audio:
            to_probe.append((rpath, audio[0]))

    def _probe_one(pair: tuple[Path, Path]):
        rpath, first_audio = pair
        t = safe_probe_track(first_audio)
        return rpath, t

    if to_probe:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(4, workers)) as pool:
            for rpath, t in pool.map(_probe_one, to_probe):
                if t is None:
                    continue
                aa = t.album_artist or rpath.parent.name
                alb = t.album or rpath.name
                ckey = make_canonical_key(aa, alb)
                if ckey:
                    keys[ckey] = rpath
                comp = make_compact_key(aa, alb)
                if comp:
                    keys.setdefault(comp, rpath)
    return keys


def _is_same_dir(a: Path, b: Path) -> bool:
    """True if a and b refer to the same directory inode (safe on case-insensitive APFS)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return a.resolve() == b.resolve()


def _rel_display(path: Path, root: Path) -> Path:
    try:
        return path.relative_to(root)
    except ValueError:
        return path


def upgrade_lossy_if_exists(
    res: AlbumImportResult,
    vault_keys: dict[str, Path],
    library_root: Path,
    dry_run: bool = False,
) -> None:
    """When a verified lossless album lands in Vault, replace any older lossy MP3/M4A copy of the same album."""
    if not res.is_lossless:
        return

    comp_key = make_compact_key(res.album_artist, res.album)
    candidate_dirs: list[Path] = []
    for k in (res.canonical_key, comp_key):
        if k and k in vault_keys:
            d = vault_keys[k]
            if not any(existing.exists() and d.exists() and _is_same_dir(existing, d) for existing in candidate_dirs) and d not in candidate_dirs:
                candidate_dirs.append(d)

    # Always include res.dest_dir itself so leftover lossy files sitting alongside newly written
    # lossless tracks are purged even if vault_keys didn't match (e.g. APFS case difference or split rip).
    if res.dest_dir.exists() and not any(d.exists() and _is_same_dir(d, res.dest_dir) for d in candidate_dirs):
        candidate_dirs.append(res.dest_dir)

    for old_dir in candidate_dirs:
        if not old_dir.exists():
            continue
        if res.dest_dir.exists() and _is_same_dir(old_dir, res.dest_dir):
            # Same folder (including case-only path differences on macOS APFS):
            # remove any older lossy tracks sitting alongside the newly written lossless tracks.
            lossy_files = [
                p for p in sorted(old_dir.iterdir())
                if p.is_file() and not is_hidden_fs_name(p.name) and p.suffix.lower() in LOSSY_EXTS
            ]
            if lossy_files:
                if not dry_run:
                    for lf in lossy_files:
                        lf.unlink(missing_ok=True)
                print(f"    [UPGRADED -> LOSSLESS] Removed {len(lossy_files)} older lossy track(s) in {_rel_display(old_dir, library_root)}")
        else:
            # Truly different folder (e.g. missing year, apostrophe diff, or acronym variant like A.F.I vs AFI)
            old_audio, _ = collect_folder_files(old_dir, recursive=False)
            if old_audio and all(p.suffix.lower() in LOSSY_EXTS for p in old_audio):
                rescued = copy_missing_extras(old_dir, res.dest_dir, dry_run=dry_run, recursive=False)
                if not dry_run:
                    shutil.rmtree(old_dir, ignore_errors=True)
                    prune_empty_parents(old_dir.parent, library_root)
                rescue_note = f" (+{rescued} booklets/scans carried over)" if rescued else ""
                print(f"    [UPGRADED -> LOSSLESS] Replaced older lossy folder: {_rel_display(old_dir, library_root)}{rescue_note}")

    if res.canonical_key:
        vault_keys[res.canonical_key] = res.dest_dir
    if comp_key:
        vault_keys[comp_key] = res.dest_dir


def find_legacy_album_dirs(legacy_root: Path) -> list[Path]:
    dirs: list[Path] = []
    for root, dirnames, filenames in os.walk(legacy_root):
        dirnames[:] = [d for d in dirnames if not is_hidden_fs_name(d)]
        if any(Path(f).suffix.lower() in AUDIO_EXTS and not is_hidden_fs_name(f) for f in filenames):
            dirs.append(Path(root))
    return sorted(dirs)


def copy_missing_extras(src_dir: Path, dst_dir: Path, dry_run: bool = False, recursive: bool = True) -> int:
    """Carry over any unique PDF booklets / jacket scans from a replaced MP3 folder."""
    _, extras = collect_folder_files(src_dir, recursive=recursive)
    copied = 0
    for extra in extras:
        target = dst_dir / extra.name
        if not target.exists():
            if not dry_run:
                shutil.copy2(extra, target)
            copied += 1
    return copied


def prune_empty_parents(path: Path, stop_at: Path) -> None:
    cur = path
    while cur != stop_at and cur.exists():
        remaining = [p for p in cur.iterdir() if p.name != ".DS_Store"]
        if remaining:
            break
        for p in cur.iterdir():
            p.unlink()
        cur.rmdir()
        cur = cur.parent


def iter_inbox_items(inbox_dir: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """Find audio ZIPs, direct album folders, and any loose root-level audio files inside inbox_dir."""
    zips = sorted(p for p in inbox_dir.glob("*.zip") if p.is_file() and zip_has_audio(p))
    folders: list[Path] = []
    loose_audio: list[Path] = []
    for p in sorted(inbox_dir.iterdir()):
        if p.name.startswith("."):
            continue
        if p.is_dir():
            audio, _ = collect_folder_files(p)
            if audio:
                folders.append(p)
        elif p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            loose_audio.append(p)
    return zips, folders, loose_audio


def snapshot_inbox(inbox_dir: Path) -> dict[str, tuple[int, float]]:
    """Capture (size, mtime) of every non-hidden file under inbox_dir for settle detection."""
    snap: dict[str, tuple[int, float]] = {}
    if not inbox_dir.exists():
        return snap
    for root, dirnames, filenames in os.walk(inbox_dir):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in filenames:
            if fname.startswith("."):
                continue
            p = Path(root) / fname
            try:
                st = p.stat()
                snap[str(p)] = (st.st_size, st.st_mtime)
            except OSError:
                pass
    return snap


def wait_for_inbox_settle(inbox_dir: Path, settle_seconds: int = 12, max_wait: int = 600) -> bool:
    """Wait until files in inbox_dir stop changing size/mtime (protects active downloads & XLD CD rips)."""
    t0 = time.time()
    prev = snapshot_inbox(inbox_dir)
    if not prev:
        return False
    stalled_flac_checks = 0
    while time.time() - t0 < max_wait:
        # Also wait while Chrome/Safari partial downloads exist
        has_partial = any(k.endswith((".crdownload", ".download", ".part", ".tmp")) for k in prev)
        time.sleep(settle_seconds)
        curr = snapshot_inbox(inbox_dir)
        if not curr:
            return False
        if not has_partial and curr == prev:
            # Guard against XLD stalling mid-track while retrying a scratched CD sector:
            # verify every .flac stream in inbox is complete before importing.
            incomplete_flac = False
            for path_str in curr:
                if path_str.lower().endswith(".flac"):
                    try:
                        verify_flac(Path(path_str))
                    except Exception:
                        incomplete_flac = True
                        break
            if not incomplete_flac:
                return True
            stalled_flac_checks += 1
            if stalled_flac_checks >= 5:
                return True
        else:
            stalled_flac_checks = 0
        prev = curr
    return True


def notify_macos(title: str, message: str) -> None:
    safe_title = title.replace('"', '\\"')
    safe_msg = message.replace('"', '\\"')
    subprocess.run(
        ["osascript", "-e", f'display notification "{safe_msg}" with title "{safe_title}"'],
        capture_output=True,
    )


def format_mb(nbytes: int) -> str:
    return f"{nbytes / (1024 ** 2):.1f} MB"


def _maybe_upgrade_cover(res: AlbumImportResult, dry_run: bool = False) -> None:
    """Auto-fetch 1200x1200 cover.jpg (+ FLAC embed) when local cover is missing or <800px."""
    try:
        from pipelines.fetch_vault_covers import ensure_album_cover

        cov = ensure_album_cover(
            res.dest_dir,
            artist=res.album_artist,
            album=res.album,
            year=res.year,
            min_px=800,
            embed_flac=True,
            dry_run=dry_run,
        )
        if cov.status in ("upgraded", "extracted_embedded", "dry_run_upgrade"):
            old_s = f"{cov.old_dims[0]}x{cov.old_dims[1]}" if cov.old_dims[0] else "none"
            new_s = f"{cov.new_dims[0]}x{cov.new_dims[1]}"
            emb_s = f", embedded in {cov.embedded_flacs} FLAC" if cov.embedded_flacs else ""
            print(f"    [COVER -> {cov.source}] {old_s} -> {new_s}{emb_s}")
    except Exception as exc:
        print(f"    [COVER WARN] {res.album_artist} — {res.album}: {exc}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sonic Lake Local Vault Importer & FLAC Integrity Encoder")
    parser.add_argument("--vault", type=Path, default=Path.home() / "Music" / "Vault", help="Vault root directory")
    parser.add_argument("--inbox", type=Path, default=None, help="Source folder containing Bandcamp ZIPs or album folders (default: <vault>/_inbox)")
    parser.add_argument("--legacy-media", type=Path, default=None, help="Legacy audio folder (e.g. Media.localized/Music) to deduplicate & migrate after inbox")
    parser.add_argument("--move-legacy", action="store_true", help="Move legacy files into Vault in-place instead of copying (saves disk space on same volume)")
    parser.add_argument("--delete-replaced-legacy", action="store_true", help="Delete legacy MP3 album folders that were replaced by verified FLACs in Vault")
    parser.add_argument("--no-cap-16bit", action="store_true", help="Keep hi-res >16-bit / >48kHz FLACs untouched")
    parser.add_argument("--no-fetch-cover", action="store_true", help="Skip auto-fetching high-res 1200x1200 cover.jpg for imported albums")
    parser.add_argument("--zips-only", action="store_true", help="Only process .zip archives in inbox (ignore subfolders)")
    parser.add_argument("--watch-trigger", action="store_true", help="Run in launchd WatchPaths mode (lockfile + settle wait + quiet exit if empty)")
    parser.add_argument("--settle-seconds", type=int, default=12, help="Seconds files must stay unchanged in --watch-trigger mode")
    parser.add_argument("--clean-inbox", action="store_true", help="Delete processed ZIPs/folders from inbox after verified import")
    parser.add_argument("--notify", action="store_true", help="Send a native macOS notification after import")
    parser.add_argument("--skip-reindex", action="store_true", help="Skip refreshing raw_local_library_*.parquet after import")
    parser.add_argument("--workers", type=int, default=4, help="Parallel ffmpeg/flac worker threads")
    parser.add_argument("--dry-run", action="store_true", help="Preview plan without writing or deleting files")
    args = parser.parse_args()

    vault_root: Path = args.vault.expanduser()
    library_root = vault_root / "Library"
    default_inbox = vault_root / "_inbox"
    inbox_dir: Path = (args.inbox or default_inbox).expanduser()
    cap_16bit = not args.no_cap_16bit

    lock_fh = None
    if args.watch_trigger:
        lock_path = Path("/tmp/sonic_vault_inbox.lock")
        lock_fh = open(lock_path, "w")
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        if not wait_for_inbox_settle(inbox_dir, settle_seconds=args.settle_seconds):
            return 0

    if not args.dry_run:
        library_root.mkdir(parents=True, exist_ok=True)
        default_inbox.mkdir(parents=True, exist_ok=True)

    print(f"Vault Library : {library_root}")
    print(f"Inbox Source  : {inbox_dir}")
    print(f"16-bit Cap    : {'ON (SoX 16-bit/44.1kHz FLAC L8)' if cap_16bit else 'OFF'}")
    print(f"Mode          : {'DRY RUN' if args.dry_run else 'LIVE'}\n")

    vault_keys = scan_existing_vault_keys(library_root, workers=args.workers)
    total_src_bytes = 0
    total_dest_bytes = 0
    imported_results: list[AlbumImportResult] = []

    if inbox_dir.exists():
        zips, folders, loose_audio = iter_inbox_items(inbox_dir)
        if args.zips_only:
            folders = []
            loose_audio = []
        if args.watch_trigger and not (zips or folders or loose_audio):
            return 0

        print(f"=== Stage 1: Inbox Import ({len(zips)} audio ZIPs, {len(folders)} folders, {len(loose_audio)} loose tracks) ===")
        for zp in zips:
            res = import_zip_archive(zp, library_root, cap_16bit=cap_16bit, dry_run=args.dry_run, workers=args.workers)
            imported_results.append(res)
            upgrade_lossy_if_exists(res, vault_keys, library_root, dry_run=args.dry_run)
            if not args.no_fetch_cover:
                _maybe_upgrade_cover(res, dry_run=args.dry_run)
            vault_keys[res.canonical_key] = res.dest_dir
            total_src_bytes += res.src_bytes
            total_dest_bytes += res.dest_bytes
            tag = f"re-encode {res.reencoded_count}" if res.reencoded_count else f"copy {res.copied_count}"
            fmt_str = ", ".join(sorted(res.formats))
            size_note = f"{format_mb(res.src_bytes)} -> {format_mb(res.dest_bytes)}" if not args.dry_run else format_mb(res.src_bytes)
            print(f"  [FLAC] {res.album_artist} — {res.year or '????'} - {res.album} [{fmt_str}] ({res.track_count} trk, {tag}, {size_note}, extras={res.extras_copied})")
            if args.clean_inbox and not args.dry_run:
                zp.unlink()

        for fld in folders:
            res = import_album_folder(fld, library_root, source_label=fld.name, cap_16bit=cap_16bit, dry_run=args.dry_run, workers=args.workers)
            imported_results.append(res)
            upgrade_lossy_if_exists(res, vault_keys, library_root, dry_run=args.dry_run)
            if not args.no_fetch_cover:
                _maybe_upgrade_cover(res, dry_run=args.dry_run)
            vault_keys[res.canonical_key] = res.dest_dir
            total_src_bytes += res.src_bytes
            total_dest_bytes += res.dest_bytes
            print(f"  [DIR ] {res.album_artist} — {res.year or '????'} - {res.album} ({res.track_count} trk)")
            if args.clean_inbox and not args.dry_run:
                shutil.rmtree(fld)

        if loose_audio:
            probed_loose = [t for p in loose_audio if (t := safe_probe_track(p)) is not None]
            loose_groups: dict[str, list[TrackInfo]] = {}
            for t in probed_loose:
                gkey = (
                    make_canonical_key(t.album_artist or t.artist, t.album)
                    or f"{norm_text(t.album_artist or t.artist)}::{core_album_norm(t.album)}"
                    or "__loose__"
                )
                loose_groups.setdefault(gkey, []).append(t)

            loose_extras = [
                p for p in sorted(inbox_dir.iterdir())
                if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in EXTRA_EXTS
            ]
            claimed_extras: set[Path] = set()
            multi_group = len(loose_groups) > 1

            for gkey, grp_tracks in loose_groups.items():
                if not multi_group:
                    grp_extras = list(loose_extras)
                else:
                    alb_norm = core_album_norm(grp_tracks[0].album)
                    grp_extras = [
                        ex for ex in loose_extras
                        if ex not in claimed_extras and alb_norm and alb_norm in norm_text(ex.stem)
                    ]
                claimed_extras.update(grp_extras)

                res = import_album_folder(
                    inbox_dir,
                    library_root=library_root,
                    source_label="_inbox",
                    cap_16bit=cap_16bit,
                    dry_run=args.dry_run,
                    workers=args.workers,
                    recursive=False,
                    preprobed_tracks=grp_tracks,
                    precollected_extras=grp_extras,
                )
                imported_results.append(res)
                upgrade_lossy_if_exists(res, vault_keys, library_root, dry_run=args.dry_run)
                if not args.no_fetch_cover:
                    _maybe_upgrade_cover(res, dry_run=args.dry_run)
                vault_keys[res.canonical_key] = res.dest_dir
                total_src_bytes += res.src_bytes
                total_dest_bytes += res.dest_bytes
                print(f"  [LOOSE] {res.album_artist} — {res.year or '????'} - {res.album} ({res.track_count} trk)")
                if args.clean_inbox and not args.dry_run:
                    for t in grp_tracks:
                        t.src_path.unlink(missing_ok=True)
                    for ex in grp_extras:
                        ex.unlink(missing_ok=True)

    legacy_migrated_count = 0
    if args.legacy_media:
        legacy_root = args.legacy_media.expanduser()
        raw_legacy_dirs = find_legacy_album_dirs(legacy_root)
        disc_pat = re.compile(r"^(cd|disc|disk)\s*\d", re.I)

        # Collapse CD1/CD2 sibling disc subfolders into their parent album dir (recursive)
        # while keeping every other legacy folder non-recursive so loose tracks don't scoop children.
        legacy_targets: dict[Path, bool] = {}  # dir -> recursive
        for d in raw_legacy_dirs:
            if disc_pat.match(d.name) and d.parent != legacy_root:
                legacy_targets[d.parent] = True
            else:
                legacy_targets.setdefault(d, False)

        sorted_targets = sorted(legacy_targets.items(), key=lambda kv: str(kv[0]))
        print(f"\n=== Stage 2: Legacy Deduplication & Migration ({len(sorted_targets)} folders in {legacy_root}) ===")

        def _probe_legacy_dir(item: tuple[Path, bool]):
            ldir, is_rec = item
            audio_files, extras = collect_folder_files(ldir, recursive=is_rec)
            tracks = [t for p in audio_files if (t := safe_probe_track(p)) is not None]
            if not tracks:
                return None
            fb_artist = ldir.parent.name if ldir.parent != legacy_root else ldir.name
            fb_album = ldir.name if ldir.parent != legacy_root else ""
            aa, alb, yr = choose_album_metadata(tracks, fb_artist, fb_album)
            ckey = make_canonical_key(aa, alb)
            fb_ckey = make_canonical_key(fb_artist, fb_album) if fb_album else ""
            is_lossless = all(t.ext in {".flac", ".wav", ".aiff", ".aif"} for t in tracks)
            total_b = sum(t.size_bytes for t in tracks)
            return {
                "ldir": ldir,
                "recursive": is_rec,
                "tracks": tracks,
                "extras": extras,
                "fb_artist": fb_artist,
                "fb_album": fb_album,
                "aa": aa,
                "alb": alb,
                "yr": yr,
                "ckey": ckey,
                "fb_ckey": fb_ckey,
                "is_lossless": is_lossless,
                "total_bytes": total_b,
            }

        probed_items: list[dict] = []
        probe_workers = max(6, args.workers)
        with concurrent.futures.ThreadPoolExecutor(max_workers=probe_workers) as pool:
            for item in pool.map(_probe_legacy_dir, sorted_targets):
                if item is not None:
                    probed_items.append(item)

        # Prefer lossless, then higher track count, then larger total bytes (e.g. full album beats 1-track partial)
        probed_items.sort(
            key=lambda x: (
                0 if x["is_lossless"] else 1,
                -len(x["tracks"]),
                -x["total_bytes"],
                str(x["ldir"]),
            )
        )

        # Group legacy folders by canonical album key so split compilations,
        # multi-disc folders (e.g. Disc 1 / Disc 2), and feat-artist folders merge
        # cleanly while exact duplicate tracks (e.g. iTunes/ vs root) deduplicate!
        existing_vault_keys = set(vault_keys.keys())
        grouped_legacy: dict[str, list[dict]] = {}
        ungrouped_idx = 0
        for item in probed_items:
            ckey = item["ckey"] or item["fb_ckey"]
            if not ckey:
                ungrouped_idx += 1
                ckey = f"__ungrouped_{ungrouped_idx}"
            grouped_legacy.setdefault(ckey, []).append(item)

        replaced_by_vault = 0
        deduped_tracks_total = 0
        merged_groups = 0
        migrated_count = 0

        for ckey, group_items in sorted(grouped_legacy.items(), key=lambda kv: kv[0]):
            # Check if pre-existing Vault (e.g. lossless FLAC) already owns this album
            matched_vault_key = None
            for it in group_items:
                if it["ckey"] and it["ckey"] in existing_vault_keys:
                    matched_vault_key = it["ckey"]
                    break
                if it["fb_ckey"] and it["fb_ckey"] in existing_vault_keys:
                    matched_vault_key = it["fb_ckey"]
                    break

            if matched_vault_key is not None:
                matched_dest = vault_keys[matched_vault_key]
                replaced_by_vault += len(group_items)
                rescued = 0
                for it in group_items:
                    rescued += copy_missing_extras(it["ldir"], matched_dest, dry_run=args.dry_run, recursive=it["recursive"])
                    if args.delete_replaced_legacy and not args.dry_run:
                        if it["recursive"]:
                            shutil.rmtree(it["ldir"], ignore_errors=True)
                        else:
                            for t in it["tracks"]:
                                t.src_path.unlink(missing_ok=True)
                            for ex in it["extras"]:
                                ex.unlink(missing_ok=True)
                            prune_empty_parents(it["ldir"], legacy_root)
                rescue_note = f" (+{rescued} booklets/scans carried over)" if rescued else ""
                tag = "DELETED" if args.delete_replaced_legacy else "SKIPPED"
                print(f"  [REPLACED BY VAULT -> {tag}] {group_items[0]['aa']} — {group_items[0]['alb']} ({sum(len(i['tracks']) for i in group_items)} trk){rescue_note}")
                continue

            # Merge tracks across all legacy folders belonging to this album,
            # keeping lossless > larger bitrate/size when duplicate tracks collide.
            all_tracks: list[TrackInfo] = []
            all_extras: list[Path] = []
            for it in group_items:
                all_tracks.extend(it["tracks"])
                all_extras.extend(it["extras"])

            all_tracks.sort(
                key=lambda t: (
                    0 if t.ext in {".flac", ".wav", ".aiff", ".aif"} else 1,
                    -t.size_bytes,
                    str(t.src_path),
                )
            )
            deduped_tracks: list[TrackInfo] = []
            dropped_tracks: list[TrackInfo] = []
            seen_track_keys: set[tuple[int, str, str]] = set()
            for t in all_tracks:
                tnorm = norm_text(t.title) or norm_text(t.src_path.stem)
                anorm = norm_text(t.artist)
                tkey = (t.disc_num, anorm, tnorm)
                if tkey in seen_track_keys:
                    dropped_tracks.append(t)
                    deduped_tracks_total += 1
                else:
                    seen_track_keys.add(tkey)
                    deduped_tracks.append(t)

            if len(group_items) > 1:
                merged_groups += 1

            # Deduplicate extras by lowercase filename (prefer larger image/file)
            extras_by_name: dict[str, Path] = {}
            for ex in all_extras:
                k = ex.name.lower()
                if k not in extras_by_name or ex.stat().st_size > extras_by_name[k].stat().st_size:
                    extras_by_name[k] = ex
            deduped_extras = list(extras_by_name.values())

            primary = group_items[0]
            res = import_album_folder(
                primary["ldir"],
                library_root=library_root,
                source_label=str(primary["ldir"].relative_to(legacy_root)),
                cap_16bit=cap_16bit,
                dry_run=args.dry_run,
                workers=args.workers,
                fallback_artist=primary["fb_artist"],
                fallback_album=primary["fb_album"],
                move_source=args.move_legacy,
                recursive=primary["recursive"],
                preprobed_tracks=deduped_tracks,
                precollected_extras=deduped_extras,
            )
            if args.move_legacy and not args.dry_run:
                if args.delete_replaced_legacy:
                    for dt in dropped_tracks:
                        dt.src_path.unlink(missing_ok=True)
                    kept_extra_set = set(deduped_extras)
                    for ex in all_extras:
                        if ex not in kept_extra_set:
                            ex.unlink(missing_ok=True)
                for it in group_items:
                    prune_empty_parents(it["ldir"], legacy_root)
            if res.canonical_key:
                vault_keys[res.canonical_key] = res.dest_dir
            migrated_count += 1
            legacy_migrated_count += 1
            action_tag = "MOVED" if args.move_legacy else "MIGRATED"
            merge_note = f", merged {len(group_items)} folders" if len(group_items) > 1 else ""
            dupe_note = f", deduped {len(dropped_tracks)} trk" if dropped_tracks else ""
            if migrated_count <= 40 or len(group_items) > 1 or args.dry_run:
                print(f"  [{action_tag}] {res.album_artist} — {res.year or '????'} - {res.album} ({res.track_count} trk, {format_mb(res.src_bytes)}, extras={res.extras_copied}{merge_note}{dupe_note})")

        print(
            f"\nLegacy summary: {replaced_by_vault} folders skipped (already in Vault FLAC), "
            f"{merged_groups} multi-folder albums merged, {deduped_tracks_total} duplicate tracks skipped, "
            f"{migrated_count} albums {'moved' if args.move_legacy else 'migrated'}."
        )

    if (imported_results or legacy_migrated_count > 0) and not args.dry_run:
        if imported_results:
            saved_mb = (total_src_bytes - total_dest_bytes) / (1024 ** 2)
            summary_msg = (
                f"Imported {len(imported_results)} album(s) "
                f"({sum(r.track_count for r in imported_results)} tracks, "
                f"{sum(r.verified_flac_count for r in imported_results)} FLAC verified)."
            )
            print(
                f"\nInbox summary: {len(imported_results)} albums imported, "
                f"{sum(r.verified_flac_count for r in imported_results)} FLAC tracks verified with `flac -t`, "
                f"{format_mb(total_src_bytes)} -> {format_mb(total_dest_bytes)} (saved {saved_mb:.1f} MB)."
            )
        if not args.skip_reindex:
            try:
                from pipelines.ingest_vault import ingest_vault

                n_alb, n_trk = ingest_vault(vault_root, workers=max(6, args.workers))
                print(f"Re-indexed Vault Parquet: {n_alb} albums, {n_trk} tracks.")
            except Exception as exc:
                print(f"Warning: Vault re-index failed: {exc}", file=sys.stderr)
        if args.notify and imported_results:
            if len(imported_results) == 1:
                r = imported_results[0]
                notify_macos("Sonic Lake Vault", f"Added {r.album_artist} — {r.album} ({r.track_count} tracks)")
            else:
                notify_macos("Sonic Lake Vault", summary_msg)

    if lock_fh is not None:
        lock_fh.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
