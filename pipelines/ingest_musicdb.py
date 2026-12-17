#!/usr/bin/env python3
"""Ingest Finn's MusicDB Google Sheet (all year tabs + Concerts tab) into Bronze Parquet."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console

console = Console()

ROOT = Path(__file__).resolve().parent.parent
BRONZE_DIR = ROOT / "data" / "bronze"
SPREADSHEET_ID = "15qttIvmuT34yhpWJhorXrMkYPx2dCNNBtbgn9NR9bYo"

AUDIO_COLS = [
    ("danceability", "Danceability"),
    ("energy", "Energy"),
    ("speechiness", "Speechiness"),
    ("acousticness", "Acousticness"),
    ("instrumentalness", "Instrumentalness"),
    ("liveness", "Liveness"),
    ("valence", "Valence"),
    ("loudness", "Loudness (dB)"),
    ("tempo", "Tempo (BPM)"),
    ("energy_range", "Energy Range"),
    ("share_major", "Share Major"),
]


def parse_float(v) -> float | None:
    if v is None:
        return None
    s = str(v).strip()
    if not s or s in ("#N/A", "N/A", "-", "None"):
        return None
    pct = s.endswith("%")
    s = s.rstrip("%").replace(",", ".")
    try:
        x = float(s)
        if pct and x > 1.0:
            x /= 100.0
        return x
    except ValueError:
        return None


def parse_int(v) -> int | None:
    f = parse_float(v)
    return int(round(f)) if f is not None else None


def parse_duration_sec(v) -> int | None:
    if not v:
        return None
    parts = str(v).strip().split(":")
    try:
        nums = [int(p) for p in parts]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        if len(nums) == 3:
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
    except ValueError:
        return None
    return None


def parse_read_all(raw: str) -> dict[str, list[list[str]]]:
    if raw.lstrip().startswith("{"):
        return json.loads(raw)
    parts = re.split(r"^--- (.+?) ---$", raw, flags=re.M)
    sheets: dict[str, list[list[str]]] = {}
    for i in range(1, len(parts), 2):
        name = parts[i].strip()
        body = parts[i + 1].strip()
        if body.startswith("["):
            sheets[name] = json.loads(body)
    return sheets


def load_sheets(sheets_json: Path | None) -> dict[str, list[list[str]]]:
    if sheets_json and sheets_json.exists():
        return parse_read_all(sheets_json.read_text())
    raw = subprocess.check_output(
        ["gsheets", "readonly", "read-all", SPREADSHEET_ID, "--json"],
        text=True,
    )
    return parse_read_all(raw)


def ingest_albums(sheets: dict[str, list[list[str]]]) -> list[dict]:
    records: list[dict] = []
    year_tabs = sorted([k for k in sheets if k.isdigit()], key=int, reverse=True)
    for yr_str in year_tabs:
        yr = int(yr_str)
        rows = sheets[yr_str]
        if not rows:
            continue
        col = {h.strip(): i for i, h in enumerate(rows[0])}

        def cell(row: list, name: str) -> str:
            idx = col.get(name)
            if idx is None or idx >= len(row):
                return ""
            return str(row[idx]).strip()

        for r_idx, row in enumerate(rows[1:], 2):
            artist = cell(row, "Artist")
            album = cell(row, "Album")
            if not artist or not album:
                continue
            rank = parse_int(cell(row, "Rank"))
            rating = parse_float(cell(row, "Rating"))
            orig_rating = parse_float(cell(row, "Original Rating (/10)"))
            rec: dict = {
                "musicdb_uid": f"{yr}:{r_idx}",
                "musicdb_year": yr,
                "sheet_row": r_idx,
                "rank": rank,
                "artist": artist,
                "album": album,
                "month": cell(row, "Month") or None,
                "release_date": cell(row, "Release Date") or None,
                "rating": rating,
                "orig_rating_10": orig_rating,
                "is_favorite": bool(
                    (rank is not None and rank <= 10)
                    or (rating is not None and rating >= 4.5)
                    or (orig_rating is not None and orig_rating >= 8.5)
                ),
                "genres": cell(row, "Genres") or None,
                "country": cell(row, "Country").upper() or None,
                "label": cell(row, "Label") or None,
                "notes": cell(row, "Notes") or None,
                "tracks": parse_int(cell(row, "Tracks")),
                "duration_sec": parse_duration_sec(cell(row, "Duration")),
                "popularity": parse_float(cell(row, "Popularity")),
                "explicit_tracks": parse_int(cell(row, "Explicit Tracks")),
                "key_mode": cell(row, "Key") or None,
                "added_date": cell(row, "Added") or None,
            }
            for key, hdr in AUDIO_COLS:
                val = parse_float(cell(row, hdr))
                if key == "share_major" and val is not None and val > 1.0:
                    val /= 100.0
                rec[key] = val
            records.append(rec)
    return records


def ingest_concerts(sheets: dict[str, list[list[str]]]) -> list[dict]:
    rows = sheets.get("Concerts", [])
    if not rows:
        return []
    col = {h.strip(): i for i, h in enumerate(rows[0])}

    def cell(row: list, name: str) -> str:
        idx = col.get(name)
        if idx is None or idx >= len(row):
            return ""
        return str(row[idx]).strip()

    records: list[dict] = []
    for r_idx, row in enumerate(rows[1:], 2):
        artist = cell(row, "Artist")
        if not artist:
            continue
        records.append({
            "concert_id": r_idx - 1,
            "year": parse_int(cell(row, "Year")),
            "concert_date": cell(row, "Date") or None,
            "artist": artist,
            "support": cell(row, "Support") or None,
            "venue": cell(row, "Venue") or None,
            "city": cell(row, "City") or None,
            "attended_with": cell(row, "With") or None,
            "rating": parse_float(cell(row, "Rating")),
        })
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest MusicDB & Concerts to Bronze Parquet")
    parser.add_argument("--sheets-json", type=Path, default=Path("/tmp/musicdb_sheets.json"))
    args = parser.parse_args()

    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    sheets = load_sheets(args.sheets_json)

    albums = ingest_albums(sheets)
    concerts = ingest_concerts(sheets)

    alb_path = BRONZE_DIR / "raw_musicdb_albums.parquet"
    con_path = BRONZE_DIR / "raw_concerts.parquet"

    pq.write_table(pa.Table.from_pylist(albums), alb_path, compression="zstd")
    pq.write_table(pa.Table.from_pylist(concerts), con_path, compression="zstd")

    console.print(f"[green]✓[/green] Wrote [bold]{len(albums):,}[/bold] MusicDB albums -> {alb_path}")
    console.print(f"[green]✓[/green] Wrote [bold]{len(concerts):,}[/bold] Concerts -> {con_path}")


if __name__ == "__main__":
    main()
