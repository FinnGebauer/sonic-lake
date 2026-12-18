#!/usr/bin/env python3
"""Enrich top Live Concert Wishlist artists with MusicBrainz `life-span` metadata.

Uses MetaBrainz's fast batch ListenBrainz `/1/metadata/artist/` mirror (25 MBIDs/request)
plus local `mb_artist_cache.json` to identify disbanded groups (`end_year` present, e.g.
mewithoutYou, BROCKHAMPTON) and deceased solo artists (`type='Person'`, e.g. Elliott Smith)
so the Live Concert Wishlist can filter cleanly to Active / Touring-eligible artists.

Cached at `data/bronze/raw_artist_lifespans.parquet`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console

console = Console()

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
OUT_PATH = ROOT / "data" / "bronze" / "raw_artist_lifespans.parquet"
MB_CACHE_PATH = ROOT / "data" / "bronze" / "crawl_cache" / "mb_artist_cache.json"
USER_AGENT = "SonicLake/0.7 (https://github.com/FinnGebauer/sonic-lake)"


def fetch_lb_metadata_batch(client: httpx.Client, mbids: list[str]) -> dict[str, dict]:
    """Batch-fetch MusicBrainz artist metadata via ListenBrainz mirror (up to 25 MBIDs/call)."""
    if not mbids:
        return {}
    r = client.get(
        "https://api.listenbrainz.org/1/metadata/artist/",
        params={"artist_mbids": ",".join(mbids)},
    )
    if r.status_code != 200:
        raise RuntimeError(f"ListenBrainz artist metadata HTTP {r.status_code}: {r.text[:200]}")
    out: dict[str, dict] = {}
    for item in r.json() or []:
        mid = item.get("artist_mbid") or item.get("mbid")
        if mid:
            out[mid] = item
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich Live Wishlist artists with life-span status")
    parser.add_argument("--limit", type=int, default=120, help="Top never-seen-live artists to enrich")
    args = parser.parse_args()

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, dict] = {}
    if OUT_PATH.exists():
        for r in pq.read_table(OUT_PATH).to_pylist():
            existing[r["artist_norm"]] = r

    mb_cache = json.loads(MB_CACHE_PATH.read_text()) if MB_CACHE_PATH.exists() else {}

    con = duckdb.connect(str(DB_PATH), read_only=True)
    rows = con.execute(f"""
        with mbids as (
            select artist_norm, mode(artist_mbid) filter (where artist_mbid is not null) as artist_mbid
            from main_silver.dim_canonical_albums
            group by artist_norm
        )
        select c.artist_norm, c.artist, m.artist_mbid, c.total_plays
        from main_gold.mart_concerts_crossover c
        left join mbids m on c.artist_norm = m.artist_norm
        where not c.seen_live and c.total_plays > 0
        order by c.total_plays desc
        limit {int(args.limit)}
    """).fetchall()
    con.close()

    todo = [r for r in rows if r[0] not in existing]
    console.print(f"[cyan]Artist Lifespan Enricher: {len(existing)} cached | {len(todo)} to fetch[/cyan]")

    if todo:
        mbids_to_fetch = [r[2] for r in todo if r[2] and r[2] not in mb_cache]
        lb_meta: dict[str, dict] = {}
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            for i in range(0, len(mbids_to_fetch), 25):
                chunk = mbids_to_fetch[i : i + 25]
                lb_meta.update(fetch_lb_metadata_batch(client, chunk))

        ended_found = []
        for anorm, artist, mbid, plays in todo:
            if mbid and mbid in mb_cache:
                d = mb_cache[mbid]
                ls = d.get("life-span") or {}
                ended = bool(ls.get("ended"))
                end_date = str(ls.get("end") or "")
                begin_date = str(ls.get("begin") or "")
                atype = d.get("type") or ""
            elif mbid and mbid in lb_meta:
                d = lb_meta[mbid]
                ey = d.get("end_year")
                by = d.get("begin_year")
                ended = ey is not None
                end_date = str(ey) if ey is not None else ""
                begin_date = str(by) if by is not None else ""
                atype = d.get("type") or ""
            else:
                ended = False
                end_date = ""
                begin_date = ""
                atype = ""

            existing[anorm] = {
                "artist_norm": anorm,
                "artist": artist,
                "artist_mbid": mbid or "",
                "artist_type": atype,
                "begin_date": begin_date,
                "end_date": end_date,
                "ended": ended,
            }
            if ended:
                ended_found.append(f"{artist} ({atype or 'Act'}, ended {end_date or '?'})")

        pq.write_table(pa.Table.from_pylist(list(existing.values())), OUT_PATH, compression="zstd")
        console.print(f"[yellow]Disbanded / deceased artists flagged ({len(ended_found)}):[/yellow]")
        for e in ended_found:
            console.print(f"  - {e}")

    console.print(f"[green]✓[/green] Saved {len(existing)} artist lifespans -> {OUT_PATH}")


if __name__ == "__main__":
    main()
