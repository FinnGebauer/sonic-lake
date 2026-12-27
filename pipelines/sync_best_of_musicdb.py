#!/usr/bin/env python3
"""Auto-sync Finn's Spotify `Best of <year>` playlist straight into the MusicDB Google Sheet.

Uses `Best of <year>` as the single source of truth for new-year favorites (zero manual staging UI).
Duplicate-safe against existing rows in the `<year>` tab, enriches full Spotify metadata
(release date, label, track count, duration, mean track popularity, explicit tracks, artist genres)
+ existing MusicDB country history, and records strong positive `musicdb` Rocchio signals.

Usage:
  # 3-step sandbox-friendly flow:
  gsheets readonly read-all <SHEET_ID> --json > /tmp/musicdb_sheets.json
  .venv/bin/python pipelines/sync_best_of_musicdb.py --sheets-json /tmp/musicdb_sheets.json --out /tmp/musicdb_batch.json
  gsheets mutate batch <SHEET_ID> -f /tmp/musicdb_batch.json

  # Direct 1-shot local run (when gsheets CLI is available on PATH):
  .venv/bin/python pipelines/sync_best_of_musicdb.py --apply
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
from dotenv import load_dotenv
from rich.console import Console

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
for p in (ROOT / "pipelines", ROOT / "backend" / "app"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import refresh_forgotten_playlist as rfp  # noqa: E402
import state_store  # noqa: E402
from ingest_musicdb import parse_read_all  # noqa: E402
from text_norm import make_canonical_key, norm_text  # noqa: E402

console = Console()
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
DEFAULT_SHEET_ID = os.environ.get("MUSICDB_SHEET_ID", "15qttIvmuT34yhpWJhorXrMkYPx2dCNNBtbgn9NR9bYo")
ENGLISH_MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _format_duration(ms_total: int) -> str:
    sec = max(0, round(ms_total / 1000))
    hrs, rem = divmod(sec, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs}:{mins:02d}:{secs:02d}"


def _find_best_of_playlist(sp: rfp.SpotifyUserAPI, year: int) -> dict | None:
    me = sp.req("GET", "me")
    uid = me["id"]
    target = f"best of {year}"
    offset = 0
    while offset < 150:
        page = sp.req("GET", "me/playlists", params={"limit": 50, "offset": offset})
        items = page.get("items") or []
        for p in items:
            if not p or (p.get("owner") or {}).get("id") != uid:
                continue
            name_low = (p.get("name") or "").strip().lower()
            if name_low == target or name_low.startswith(target):
                return p
        if not page.get("next") or len(items) < 50:
            break
        offset += 50
    return None


def _fetch_playlist_album_ids(sp: rfp.SpotifyUserAPI, playlist_id: str) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    offset = 0
    while offset < 1200:
        page = sp.req(
            "GET",
            f"playlists/{playlist_id}/tracks",
            params={"fields": "items(track(album(id))),next", "limit": 100, "offset": offset},
        )
        items = page.get("items") or []
        for row in items:
            aid = ((row.get("track") or {}).get("album") or {}).get("id")
            if aid and aid not in seen:
                seen.add(aid)
                ids.append(aid)
        if not page.get("next") or len(items) < 100:
            break
        offset += 100
    return ids


def _load_country_map() -> dict[str, str]:
    if not DB_PATH.exists():
        return {}
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        return {
            r[0]: str(r[1]).upper()
            for r in con.execute(
                "select artist_norm, max(country) from main_silver.stg_musicdb_albums "
                "where country is not null and country != '' group by 1"
            ).fetchall()
        }
    except Exception:
        return {}
    finally:
        con.close()


def build_best_of_batch(
    year: int,
    sheets_json: Path,
    dry_run: bool = False,
) -> tuple[list[dict], list[str]]:
    sp = rfp.SpotifyUserAPI()
    pl = _find_best_of_playlist(sp, year)
    if not pl:
        console.print(f"[yellow]No Spotify playlist matching 'Best of {year}' found.[/yellow]")
        return [], []

    album_ids = _fetch_playlist_album_ids(sp, pl["id"])
    console.print(f"Found [bold]{pl['name']}[/bold]: {len(album_ids)} unique album(s)")
    if not album_ids:
        return [], []

    sheets = parse_read_all(sheets_json.read_text(encoding="utf-8")) if sheets_json.exists() else {}
    tab = str(year)
    if tab not in sheets:
        console.print(f"[yellow]Tab '{tab}' not present in sheet snapshot ({sheets_json}) — skipping.[/yellow]")
        return [], []

    rows = sheets[tab]
    next_row = len(rows) + 1
    existing_keys: set[str] = set()
    if rows:
        col = {h.strip(): i for i, h in enumerate(rows[0])}
        ai, bi = col.get("Artist"), col.get("Album")
        if ai is not None and bi is not None:
            for r in rows[1:]:
                art = str(r[ai]).strip() if ai < len(r) else ""
                alb = str(r[bi]).strip() if bi < len(r) else ""
                if art and alb:
                    existing_keys.add(make_canonical_key(art, alb))

    country_map = _load_country_map()
    today_iso = datetime.date.today().isoformat()
    updates: list[dict] = []
    added_keys: list[str] = []

    for aid in album_ids:
        alb_obj = sp.req("GET", f"albums/{aid}")
        arts = alb_obj.get("artists") or []
        artist_name = arts[0].get("name") if arts else "Unknown"
        artist_id = arts[0].get("id") if arts else None
        album_name = alb_obj.get("name") or ""
        ck = make_canonical_key(artist_name, album_name)

        if ck in existing_keys:
            continue

        rdate = alb_obj.get("release_date") or ""
        rmonth = ""
        if len(rdate) >= 7 and rdate[5:7].isdigit():
            mi = int(rdate[5:7])
            if 1 <= mi <= 12:
                rmonth = ENGLISH_MONTHS[mi - 1]
        label = (alb_obj.get("label") or "").strip()
        total_tracks = int(alb_obj.get("total_tracks") or 0)

        trk_items = (alb_obj.get("tracks") or {}).get("items") or []
        dur_ms = sum(int(t.get("duration_ms") or 0) for t in trk_items)
        explicit_cnt = sum(1 for t in trk_items if t.get("explicit"))
        trk_ids = [t["id"] for t in trk_items if t.get("id")][:50]

        pop_mean: float | None = None
        if trk_ids:
            try:
                tdata = sp.req("GET", "tracks", params={"ids": ",".join(trk_ids)})
                pops = [int(t["popularity"]) for t in (tdata.get("tracks") or []) if t and t.get("popularity") is not None]
                if pops:
                    pop_mean = round(sum(pops) / len(pops), 1)
            except Exception:
                pass
        if pop_mean is None and alb_obj.get("popularity") is not None:
            pop_mean = round(float(alb_obj["popularity"]), 1)

        genres_str = ""
        if artist_id:
            try:
                aobj = sp.req("GET", f"artists/{artist_id}")
                genres_str = ", ".join([g.strip().lower() for g in (aobj.get("genres") or []) if g.strip()][:6])
            except Exception:
                pass

        country = country_map.get(norm_text(artist_name), "")
        values = [
            "",
            artist_name,
            album_name,
            rmonth,
            rdate,
            "",
            "",
            genres_str,
            country,
            label,
            "",
            total_tracks,
            _format_duration(dur_ms) if dur_ms else "",
            pop_mean if pop_mean is not None else "",
            explicit_cnt,
        ]
        updates.append({"op": "write", "range": f"'{tab}'!A{next_row}:O{next_row}", "data": [values]})
        if year >= 2026:
            updates.append({"op": "write", "range": f"'{tab}'!AB{next_row}", "data": [[today_iso]]})
        existing_keys.add(ck)
        added_keys.append(ck)
        if not dry_run:
            state_store.record_album_outcome(ck, "musicdb", artist=artist_name, album=album_name)
        console.print(f"  [green]+[/green] {tab}!row {next_row}: {artist_name} — {album_name}")
        next_row += 1

    return updates, added_keys


def main() -> None:
    parser = argparse.ArgumentParser(description="Auto-sync Spotify Best of <year> playlist into MusicDB Google Sheet")
    parser.add_argument("--year", type=int, default=datetime.date.today().year)
    parser.add_argument("--sheet-id", default=DEFAULT_SHEET_ID)
    parser.add_argument("--sheets-json", type=Path, default=Path("/tmp/musicdb_sheets.json"))
    parser.add_argument("--out", type=Path, default=Path("/tmp/musicdb_batch.json"))
    parser.add_argument("--apply", action="store_true", help="Invoke gsheets CLI directly to read & write the sheet")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    state_store.init_state_store(duckdb_path=DB_PATH if DB_PATH.exists() else None)

    if args.apply:
        gsheets_bin = shutil.which("gsheets")
        if not gsheets_bin:
            raise SystemExit("gsheets CLI not found on PATH; run 3-step mode with --sheets-json and --out.")
        snap = subprocess.check_output([gsheets_bin, "readonly", "read-all", args.sheet_id, "--json"], text=True)
        args.sheets_json.write_text(snap, encoding="utf-8")

    updates, keys = build_best_of_batch(args.year, args.sheets_json, dry_run=args.dry_run)
    args.out.write_text(json.dumps(updates, indent=2, ensure_ascii=False), encoding="utf-8")

    if not keys:
        console.print(f"[dim]MusicDB '{args.year}' tab is already up to date with Best of {args.year}.[/dim]")
        return

    console.print(f"[bold green]Prepared {len(keys)} new Best of {args.year} album(s)[/bold green] -> {args.out}")
    if args.apply and not args.dry_run:
        subprocess.check_call([shutil.which("gsheets"), "mutate", "batch", args.sheet_id, "-f", str(args.out)])
        console.print(f"[bold green]Synced {len(keys)} album(s) into MusicDB Google Sheet![/bold green]")


if __name__ == "__main__":
    main()
