#!/usr/bin/env python3
"""Paginated, resumable, rate-limit-aware ListenBrainz ingestion into Bronze Parquet.

Pulls all historical listens for a ListenBrainz user (e.g., 190,381 plays for Yndi_)
into data/bronze/raw_listens.parquet, with --incremental support for fast daily syncs.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import zipfile
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from dotenv import load_dotenv
from rich.console import Console

console = Console()

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
BRONZE_DIR = ROOT / "data" / "bronze"
OUT_PATH = BRONZE_DIR / "raw_listens.parquet"
CHUNK_DIR = BRONZE_DIR / "listenbrainz_chunks"
USER_AGENT = "SonicLake/0.1 (https://github.com/FinnGebauer/sonic-lake)"

SCHEMA = pa.schema([
    ("listened_at", pa.int64()),
    ("inserted_at", pa.int64()),
    ("recording_msid", pa.string()),
    ("artist_name", pa.string()),
    ("release_name", pa.string()),
    ("track_name", pa.string()),
    ("recording_mbid", pa.string()),
    ("release_mbid", pa.string()),
    ("release_group_mbid", pa.string()),
    ("artist_mbid", pa.string()),
    ("spotify_album_id", pa.string()),
    ("spotify_track_id", pa.string()),
    ("duration_ms", pa.int64()),
    ("submission_client", pa.string()),
    ("music_service", pa.string()),
])


def extract_id_tail(val: str | None) -> str | None:
    if not val:
        return None
    s = str(val).strip()
    if "/" in s:
        return s.rsplit("/", 1)[-1] or None
    return s or None


def flatten_listen(item: dict) -> dict:
    tm = item.get("track_metadata") or {}
    ai = tm.get("additional_info") or {}
    mb = tm.get("mbid_mapping") or {}

    artist_mbids = mb.get("artist_mbids") or []
    artist_mbid = artist_mbids[0] if artist_mbids else ai.get("lastfm_artist_mbid")
    release_mbid = mb.get("release_mbid") or ai.get("lastfm_release_mbid")
    recording_mbid = mb.get("recording_mbid") or ai.get("lastfm_track_mbid")
    release_group_mbid = mb.get("release_group_mbid")

    dur = ai.get("duration_ms")
    try:
        dur_int = int(dur) if dur is not None else None
    except (ValueError, TypeError):
        dur_int = None

    return {
        "listened_at": int(item.get("listened_at") or 0),
        "inserted_at": int(item.get("inserted_at") or 0) if item.get("inserted_at") else None,
        "recording_msid": item.get("recording_msid"),
        "artist_name": (tm.get("artist_name") or "").strip() or None,
        "release_name": (tm.get("release_name") or "").strip() or None,
        "track_name": (tm.get("track_name") or "").strip() or None,
        "recording_mbid": recording_mbid,
        "release_mbid": release_mbid,
        "release_group_mbid": release_group_mbid,
        "artist_mbid": artist_mbid,
        "spotify_album_id": extract_id_tail(ai.get("spotify_album_id")),
        "spotify_track_id": extract_id_tail(ai.get("spotify_id")),
        "duration_ms": dur_int,
        "submission_client": ai.get("submission_client"),
        "music_service": ai.get("music_service"),
    }


def fetch_page(client: httpx.Client, url: str, params: dict) -> dict:
    for attempt in range(8):
        try:
            resp = client.get(url, params=params)
        except httpx.HTTPError as exc:
            wait = min(2.0 * (attempt + 1), 15.0)
            console.print(f"[yellow]HTTP error ({exc}), retrying in {wait:.1f}s...[/yellow]")
            time.sleep(wait)
            continue
        rem = resp.headers.get("X-RateLimit-Remaining")
        reset_in = resp.headers.get("X-RateLimit-Reset-In")
        if resp.status_code == 429:
            wait = float(reset_in or 5.0) + 0.5
            console.print(f"[yellow]Rate limited (429), sleeping {wait:.1f}s...[/yellow]")
            time.sleep(wait)
            continue
        if resp.status_code >= 500 or resp.status_code == 204:
            wait = min(2.0 * (attempt + 1), 12.0)
            console.print(f"[yellow]Status {resp.status_code}, retrying in {wait:.1f}s...[/yellow]")
            time.sleep(wait)
            continue
        resp.raise_for_status()
        body = resp.text.strip()
        if body.startswith("<!DOCTYPE html") or "Verifying your browser" in body:
            raise RuntimeError(
                "ListenBrainz gated anonymous API requests with a browser-verification page.\n"
                "Use one of the two official sanctioned paths:\n"
                "  1) Set LISTENBRAINZ_TOKEN=<your user token from https://listenbrainz.org/settings/> in .env\n"
                "  2) Download your official archive from https://listenbrainz.org/settings/export/ "
                "and run: ingest_listenbrainz.py --from-export ~/Downloads/listenbrainz_export.zip"
            )
        if not body or not body.startswith("{"):
            wait = min(2.5 * (attempt + 1), 15.0)
            console.print(f"[yellow]Empty body (status {resp.status_code}), retrying in {wait:.1f}s...[/yellow]")
            time.sleep(wait)
            continue
        if rem is not None and int(rem) <= 2 and reset_in:
            time.sleep(min(float(reset_in) + 0.3, 6.0))
        else:
            time.sleep(0.15)
        return resp.json()
    raise RuntimeError(f"Failed to fetch {url} after retries")


def merge_chunks_to_parquet(extra_existing: pa.Table | None = None) -> int:
    tables: list[pa.Table] = []
    if extra_existing is not None:
        tables.append(extra_existing)
    for p in sorted(CHUNK_DIR.glob("chunk_*.parquet")):
        tables.append(pq.read_table(p))
    if not tables:
        return 0
    combined = pa.concat_tables(tables)
    pq.write_table(combined, OUT_PATH, compression="zstd")
    return combined.num_rows


def ingest_from_export_zip(zip_path: Path) -> int:
    """Ingest ListenBrainz official ZIP export (listens/*.jsonl or listens.jsonl) into Bronze Parquet."""
    rows: list[dict] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for name in zf.namelist():
            if not (name.endswith(".jsonl") or name.endswith(".listens")) or "listens" not in name.lower():
                continue
            with zf.open(name) as fp:
                for line in fp:
                    s = line.decode("utf-8", errors="ignore").strip()
                    if not s:
                        continue
                    try:
                        item = json.loads(s)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(item, dict) and "track_metadata" in item:
                        rows.append(flatten_listen(item))
    if not rows:
        raise RuntimeError(f"No listen records found in {zip_path}")
    tbl = pa.Table.from_pylist(rows, schema=SCHEMA)
    pq.write_table(tbl, OUT_PATH, compression="zstd")
    return tbl.num_rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest ListenBrainz history into Bronze Parquet")
    parser.add_argument("--user", default=os.environ.get("LISTENBRAINZ_USER", "Yndi_"))
    parser.add_argument("--token", default=os.environ.get("LISTENBRAINZ_TOKEN"))
    parser.add_argument("--from-export", type=Path, help="Ingest official ListenBrainz export .zip (fastest for full history)")
    parser.add_argument("--merge-chunks", action="store_true", help="Merge already-downloaded chunks into raw_listens.parquet")
    parser.add_argument("--incremental", action="store_true", help="Fetch only listens newer than existing parquet")
    parser.add_argument("--max-pages", type=int, default=500, help="Safety cap on 1000-listen pages")
    parser.add_argument("--batch-size", type=int, default=1000, help="Listens per request (max 1000)")
    args = parser.parse_args()

    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    CHUNK_DIR.mkdir(parents=True, exist_ok=True)

    if args.from_export:
        n = ingest_from_export_zip(args.from_export)
        console.print(f"[green]✓[/green] Ingested [bold]{n:,}[/bold] listens from export archive -> {OUT_PATH}")
        return

    if args.merge_chunks:
        n = merge_chunks_to_parquet()
        console.print(f"[green]✓[/green] Merged [bold]{n:,}[/bold] chunked listens -> {OUT_PATH} (chunks kept for resume)")
        return

    headers = {"User-Agent": USER_AGENT}
    if args.token:
        headers["Authorization"] = f"Token {args.token}"

    base_url = f"https://api.listenbrainz.org/1/user/{args.user}"

    with httpx.Client(headers=headers, timeout=30.0, http2=False, follow_redirects=True) as client:
        count_resp = fetch_page(client, f"{base_url}/listen-count", {})
        total_remote = int(count_resp.get("payload", {}).get("count") or 0)
        console.print(f"[cyan]ListenBrainz user [bold]{args.user}[/bold]: {total_remote:,} total listens reported[/cyan]")

        existing_table = None
        min_ts_stop: int | None = None
        max_ts_cursor: int | None = None
        chunk_idx = 0

        if args.incremental and OUT_PATH.exists():
            existing_table = pq.read_table(OUT_PATH)
            max_existing = max(existing_table["listened_at"].to_pylist() or [0])
            min_ts_stop = max_existing
            # Clear old temp chunks before incremental run
            for old in CHUNK_DIR.glob("chunk_*.parquet"):
                old.unlink()
            console.print(f"[dim]Incremental mode: fetching listens newer than ts={min_ts_stop}[/dim]")
        else:
            # Resume if chunks already exist from a prior interrupted full backfill
            existing_chunks = sorted(CHUNK_DIR.glob("chunk_*.parquet"))
            if existing_chunks:
                last_tbl = pq.read_table(existing_chunks[-1])
                ts_vals = last_tbl["listened_at"].to_pylist()
                if ts_vals:
                    max_ts_cursor = min(ts_vals)
                    chunk_idx = len(existing_chunks)
                    console.print(f"[yellow]Resuming from {chunk_idx} saved chunks (max_ts={max_ts_cursor})[/yellow]")

        buffer: list[dict] = []
        total_fetched = 0
        t0 = time.time()

        for page in range(1, args.max_pages + 1):
            params: dict = {"count": args.batch_size}
            if max_ts_cursor is not None:
                params["max_ts"] = max_ts_cursor
            if min_ts_stop is not None:
                params["min_ts"] = min_ts_stop

            data = fetch_page(client, f"{base_url}/listens", params)
            listens = data.get("payload", {}).get("listens", [])
            if not listens:
                break

            reached_stop = False
            for item in listens:
                ts = int(item.get("listened_at") or 0)
                if min_ts_stop is not None and ts <= min_ts_stop:
                    reached_stop = True
                    continue
                buffer.append(flatten_listen(item))

            total_fetched += len(listens)
            next_cursor = int(listens[-1].get("listened_at") or 0)
            if max_ts_cursor is not None and next_cursor >= max_ts_cursor:
                # Guard against infinite pagination loop if many events share exact timestamp
                next_cursor -= 1
            max_ts_cursor = next_cursor

            if page % 10 == 0 or reached_stop or len(listens) < args.batch_size:
                if buffer:
                    chunk_idx += 1
                    tbl = pa.Table.from_pylist(buffer, schema=SCHEMA)
                    pq.write_table(tbl, CHUNK_DIR / f"chunk_{chunk_idx:04d}.parquet", compression="zstd")
                    buffer.clear()
                elapsed = time.time() - t0
                rate = total_fetched / max(elapsed, 0.1)
                console.print(
                    f"  page {page:>3d} | fetched {total_fetched:>7,d} | oldest_ts={max_ts_cursor} | {rate:,.0f} listens/s",
                    highlight=False,
                )

            if reached_stop or len(listens) < args.batch_size:
                break

        if buffer:
            chunk_idx += 1
            tbl = pa.Table.from_pylist(buffer, schema=SCHEMA)
            pq.write_table(tbl, CHUNK_DIR / f"chunk_{chunk_idx:04d}.parquet", compression="zstd")
            buffer.clear()

    total_rows = merge_chunks_to_parquet(extra_existing=existing_table)
    # Clean up temp chunk files once merged cleanly
    for p in CHUNK_DIR.glob("chunk_*.parquet"):
        p.unlink()
    if CHUNK_DIR.exists() and not any(CHUNK_DIR.iterdir()):
        CHUNK_DIR.rmdir()

    console.print(f"[green]✓[/green] Merged [bold]{total_rows:,}[/bold] raw listens -> {OUT_PATH}")


if __name__ == "__main__":
    main()
