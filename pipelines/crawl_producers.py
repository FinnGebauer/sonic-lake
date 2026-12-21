#!/usr/bin/env python3
"""Release-Level Studio Producer & Recording Engineer Crawler (MusicBrainz).

Extracts real studio `producer`, `engineer`, `mix`, and `recording` credits from MusicBrainz
release/recording relationships for Finn's top favorite & high-engagement albums, then expands
the top studio producers' discographies to link them to other bands (both known and unheard!).

Checkpointed under `data/bronze/crawl_cache/mb_release_credits.json` and saved to
`data/bronze/raw_mb_producers.parquet`.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))

from text_norm import core_album_norm, norm_text  # noqa: E402

console = Console()
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
BRONZE_DIR = ROOT / "data" / "bronze"
CACHE_DIR = BRONZE_DIR / "crawl_cache"
OUT_PATH = BRONZE_DIR / "raw_mb_producers.parquet"
USER_AGENT = "SonicLake/1.1 (https://github.com/FinnGebauer/sonic-lake)"

STUDIO_ROLES = {"producer", "engineer", "mix", "recording", "co-producer"}


class MBClient:
    def __init__(self) -> None:
        self.client = httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT})
        self.last_req = 0.0

    def get(self, path: str, params: dict | None = None) -> dict:
        elapsed = time.time() - self.last_req
        if elapsed < 1.08:
            time.sleep(1.08 - elapsed)
        url = f"https://musicbrainz.org/ws/2/{path.lstrip('/')}"
        p = dict(params or {})
        p["fmt"] = "json"
        for attempt in range(4):
            self.last_req = time.time()
            try:
                r = self.client.get(url, params=p)
            except httpx.HTTPError:
                time.sleep(2.0 * (attempt + 1))
                continue
            if r.status_code in (429, 503):
                time.sleep(2.5 * (attempt + 1))
                continue
            if r.status_code == 200 and r.text.strip().startswith("{"):
                return r.json()
            if r.status_code == 404:
                return {}
            time.sleep(1.5)
        return {}


def extract_studio_people(release_json: dict) -> list[tuple[str, str, str]]:
    """Return deduplicated (producer_mbid, producer_name, role) from release + recording rels."""
    found: dict[tuple[str, str], str] = {}

    def scan_rels(rels: list[dict]) -> None:
        for rel in rels or []:
            rtype = (rel.get("type") or "").lower()
            if rtype not in STUDIO_ROLES:
                continue
            art = rel.get("artist") or {}
            pid = art.get("id")
            pname = art.get("name") or ""
            if pid and pname:
                key = (pid, pname)
                # Prefer 'producer' over 'engineer'/'mix' if a person holds multiple roles
                if key not in found or rtype == "producer":
                    found[key] = rtype

    scan_rels(release_json.get("relations") or [])
    for med in release_json.get("media") or []:
        for trk in (med.get("tracks") or [])[:6]:
            rec = trk.get("recording") or {}
            scan_rels(rec.get("relations") or [])

    return [(pid, pname, role) for (pid, pname), role in found.items()]


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl MusicBrainz studio producer & engineer credits")
    parser.add_argument("--albums", type=int, default=85, help="Top favorite/high-play albums to inspect")
    parser.add_argument("--expand-producers", type=int, default=22, help="Top studio producers to expand discographies for")
    args = parser.parse_args()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    rel_cache_file = CACHE_DIR / "mb_release_credits.json"
    prod_cache_file = CACHE_DIR / "mb_producer_credits.json"
    rel_cache: dict[str, dict] = json.loads(rel_cache_file.read_text()) if rel_cache_file.exists() else {}
    prod_cache: dict[str, dict] = json.loads(prod_cache_file.read_text()) if prod_cache_file.exists() else {}

    con = duckdb.connect(str(DB_PATH), read_only=True)
    rows = con.execute(f"""
        with rmbids as (
            select canonical_album_key, mode(release_mbid) filter (where release_mbid is not null) as release_mbid
            from main_silver.stg_listens_deduped
            where canonical_album_key is not null
            group by canonical_album_key
        ),
        ranked as (
            select
                e.canonical_album_key,
                e.artist,
                e.artist_norm,
                e.album,
                r.release_mbid,
                e.is_favorite,
                e.total_plays,
                row_number() over (partition by e.artist_norm order by e.is_favorite desc, e.total_plays desc) as art_rn
            from main_gold.mart_album_engagement e
            join rmbids r on e.canonical_album_key = r.canonical_album_key
            where r.release_mbid is not null
              and (e.is_favorite or e.total_plays >= 60)
        )
        select canonical_album_key, artist, artist_norm, album, release_mbid
        from ranked
        where art_rn <= 2
        order by is_favorite desc, total_plays desc
        limit {int(args.albums)}
    """).fetchall()
    con.close()

    mb = MBClient()
    edges: list[dict] = []
    prod_counts: Counter[tuple[str, str]] = Counter()
    seen_edges: set[tuple[str, str, str]] = set()

    console.print(f"[cyan]Step 1/2: Crawling MusicBrainz studio credits for {len(rows)} top albums...[/cyan]")
    for i, (ckey, artist, anorm, album, rmbid) in enumerate(rows, 1):
        if rmbid in rel_cache:
            data = rel_cache[rmbid]
        else:
            data = mb.get(f"release/{rmbid}", {"inc": "artist-rels+recordings+recording-level-rels"})
            rel_cache[rmbid] = data
            if i % 10 == 0:
                rel_cache_file.write_text(json.dumps(rel_cache))

        people = extract_studio_people(data)
        for pid, pname, role in people:
            pnorm = norm_text(pname)
            if not pnorm or pnorm == anorm:
                continue
            ek = (anorm, pnorm, role)
            if ek not in seen_edges:
                seen_edges.add(ek)
                edges.append({
                    "artist_norm": anorm,
                    "artist_name": artist,
                    "album_name": album,
                    "producer_mbid": pid,
                    "producer_name": pname,
                    "producer_norm": pnorm,
                    "role": role,
                    "source": "mb_album_credit",
                })
            prod_counts[(pid, pname)] += 1
        if i % 20 == 0 or i == len(rows):
            rel_cache_file.write_text(json.dumps(rel_cache))
            console.print(f"  albums {i:>3d}/{len(rows)} | studio credits found: {len(edges)} ({len(prod_counts)} unique producers/engineers)")

    # Build local album_norm -> [(artist_norm, artist_name)] lookup across ALL heard + unheard lake albums
    # so MusicBrainz `artist/{pid}?inc=release-rels` (which omits artist-credit) links straight to our lake!
    con2 = duckdb.connect(str(DB_PATH), read_only=True)
    title_lookup: dict[str, list[tuple[str, str]]] = {}
    for anorm, aname, alnorm in con2.execute("""
        select artist_norm, artist, album_norm from main_silver.dim_canonical_albums where album_norm is not null and length(album_norm) >= 4
        union
        select artist_norm, artist, album_norm from main_gold.mart_unheard_candidates where album_norm is not null and length(album_norm) >= 4
    """).fetchall():
        lst = title_lookup.setdefault(alnorm, [])
        if (anorm, aname) not in lst and len(lst) < 3:
            lst.append((anorm, aname))
    con2.close()

    # Step 2: Expand top studio producers/engineers -> other bands they produced!
    top_prods = prod_counts.most_common(args.expand_producers)
    console.print(f"[cyan]Step 2/2: Expanding discographies for top {len(top_prods)} studio producers/engineers...[/cyan]")
    for idx, ((pid, pname), cnt) in enumerate(top_prods, 1):
        if pid in prod_cache:
            pdata = prod_cache[pid]
        else:
            pdata = mb.get(f"artist/{pid}", {"inc": "release-rels"})
            prod_cache[pid] = pdata
            if idx % 5 == 0:
                prod_cache_file.write_text(json.dumps(prod_cache))

        pnorm = norm_text(pname)
        for rel in (pdata.get("relations") or []):
            rtype = (rel.get("type") or "").lower()
            if rtype not in STUDIO_ROLES:
                continue
            robj = rel.get("release") or {}
            rtitle = robj.get("title") or ""
            # 1. Direct artist-credit if present
            matched_artists: list[tuple[str, str]] = []
            ac = robj.get("artist-credit") or []
            if ac and isinstance(ac, list):
                aname = ac[0].get("name") or (ac[0].get("artist") or {}).get("name") or ""
                an = norm_text(aname)
                if an:
                    matched_artists.append((an, aname))
            # 2. Match release title against our 20k-album local lake (only unambiguous titles with 1–2 matches!)
            if not matched_artists and rtitle:
                tn = core_album_norm(rtitle)
                if tn and len(tn) >= 5 and tn in title_lookup and len(title_lookup[tn]) <= 2:
                    matched_artists.extend(title_lookup[tn])

            for an, aname in matched_artists:
                if an and an != pnorm:
                    ek = (an, pnorm, rtype)
                    if ek not in seen_edges:
                        seen_edges.add(ek)
                        edges.append({
                            "artist_norm": an,
                            "artist_name": aname,
                            "album_name": rtitle,
                            "producer_mbid": pid,
                            "producer_name": pname,
                            "producer_norm": pnorm,
                            "role": rtype,
                            "source": "mb_producer_discog",
                        })
        if idx % 10 == 0 or idx == len(top_prods):
            prod_cache_file.write_text(json.dumps(prod_cache))
            console.print(f"  producers {idx:>2d}/{len(top_prods)} ({pname}) | total producer edges: {len(edges)}")

    if edges:
        pq.write_table(pa.Table.from_pylist(edges), OUT_PATH, compression="zstd")
    else:
        schema = pa.schema([
            ("artist_norm", pa.string()), ("artist_name", pa.string()), ("album_name", pa.string()),
            ("producer_mbid", pa.string()), ("producer_name", pa.string()), ("producer_norm", pa.string()),
            ("role", pa.string()), ("source", pa.string()),
        ])
        pq.write_table(pa.Table.from_pylist([], schema=schema), OUT_PATH, compression="zstd")

    console.print(f"[green]✓[/green] Saved [bold]{len(edges):,}[/bold] release-level studio producer/engineer edges -> {OUT_PATH}")
    console.print("  Top studio hubs discovered:")
    for (pid, pname), cnt in top_prods[:12]:
        console.print(f"    • {pname} ({cnt} of your top albums)")


if __name__ == "__main__":
    main()
