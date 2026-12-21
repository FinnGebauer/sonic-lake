#!/usr/bin/env python3
"""Phase 2: Cache Deezer album cover art & up to 3 representative 30s MP3 preview URLs per album.

Selects up to 3 tracks per album (opener, highest-ranked track, midpoint) to support:
  - Phase 3: Local M1 MPS 3-track mean-pooled LAION-CLAP 512-D embeddings.
  - Phase 4: Instant 30-second audio preview deck in the FastAPI + React workbench.

Resumable and checkpointed into data/bronze/raw_album_previews.parquet.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import re
import threading
import time
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console

from text_norm import norm_text

console = Console()

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
BRONZE_DIR = ROOT / "data" / "bronze"
OUT_PATH = BRONZE_DIR / "raw_album_previews.parquet"
USER_AGENT = "SonicLake/0.2 (https://github.com/FinnGebauer/sonic-lake)"

_rate_lock = threading.Lock()
_next_allowed = 0.0


def deezer_get(client: httpx.Client, url: str, params: dict | None = None) -> dict:
    global _next_allowed
    for attempt in range(4):
        with _rate_lock:
            now = time.time()
            wait = _next_allowed - now
            if wait > 0:
                time.sleep(wait)
            _next_allowed = time.time() + 0.08  # ~12 req/s polite cap
        try:
            r = client.get(url, params=params)
            if r.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 200 and r.text.strip().startswith("{"):
                data = r.json()
                if "error" in data and data["error"].get("code") == 4:
                    # Deezer Quota limit exceeded
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return data
        except httpx.HTTPError:
            time.sleep(1.0 * (attempt + 1))
    return {}


def fetch_album_previews(client: httpx.Client, key: str, artist: str, album: str) -> dict:
    q = f'artist:"{artist}" album:"{album}"'
    res = deezer_get(client, "https://api.deezer.com/search/album", {"q": q, "limit": 5})
    items = res.get("data") or []
    if not items:
        res = deezer_get(client, "https://api.deezer.com/search/album", {"q": f"{artist} {album}", "limit": 5})
        items = res.get("data") or []

    al = norm_text(artist)
    bl = norm_text(album)
    best = None
    for it in items:
        ia = norm_text((it.get("artist") or {}).get("name"))
        ib = norm_text(it.get("title"))
        if (al in ia or ia in al) and (bl in ib or ib in bl):
            best = it
            break
    if not best and items:
        ia = norm_text((items[0].get("artist") or {}).get("name"))
        if al in ia or ia in al:
            best = items[0]

    base = {
        "canonical_album_key": key,
        "artist": artist,
        "album": album,
        "deezer_album_id": None,
        "cover_medium": None,
        "cover_big": None,
        "preview_count": 0,
        "track_1_title": None,
        "track_1_preview": None,
        "track_2_title": None,
        "track_2_preview": None,
        "track_3_title": None,
        "track_3_preview": None,
        "status": "not_found",
    }
    if not best:
        return base

    dz_id = int(best["id"])
    tr_res = deezer_get(client, f"https://api.deezer.com/album/{dz_id}/tracks", {"limit": 50})
    tracks = [t for t in (tr_res.get("data") or []) if t.get("preview")]
    if not tracks:
        base["deezer_album_id"] = dz_id
        base["cover_medium"] = best.get("cover_medium")
        base["cover_big"] = best.get("cover_big")
        base["status"] = "no_previews"
        return base

    # Pick up to 3 diverse representative tracks: opener, highest-rank track, midpoint
    picks: list[dict] = []
    seen_ids: set[int] = set()

    def add_pick(t: dict) -> None:
        tid = int(t["id"])
        if tid not in seen_ids:
            seen_ids.add(tid)
            picks.append(t)

    add_pick(tracks[0])  # opener
    top_ranked = max(tracks, key=lambda x: int(x.get("rank") or 0))
    add_pick(top_ranked)  # signature/highest-ranked track
    add_pick(tracks[len(tracks) // 2])  # midpoint
    for t in tracks:
        if len(picks) >= 3:
            break
        add_pick(t)

    base.update({
        "deezer_album_id": dz_id,
        "cover_medium": best.get("cover_medium"),
        "cover_big": best.get("cover_big"),
        "preview_count": len(picks),
        "track_1_title": picks[0].get("title") if len(picks) > 0 else None,
        "track_1_preview": picks[0].get("preview") if len(picks) > 0 else None,
        "track_2_title": picks[1].get("title") if len(picks) > 1 else None,
        "track_2_preview": picks[1].get("preview") if len(picks) > 1 else None,
        "track_3_title": picks[2].get("title") if len(picks) > 2 else None,
        "track_3_preview": picks[2].get("preview") if len(picks) > 2 else None,
        "status": "ok",
    })
    return base


def main() -> None:
    parser = argparse.ArgumentParser(description="Cache Deezer cover art and 30s track previews")
    parser.add_argument("--limit", type=int, default=2500, help="Max albums to enrich in this run")
    parser.add_argument("--workers", type=int, default=6, help="Concurrent HTTP workers")
    parser.add_argument("--unheard-only", action="store_true", help="Prioritize strictly unheard external catalog albums")
    parser.add_argument("--out-of-bubble", action="store_true", help="Prioritize strictly Out-of-Bubble global catalog albums")
    args = parser.parse_args()

    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    existing: dict[str, dict] = {}
    if OUT_PATH.exists():
        for row in pq.read_table(OUT_PATH).to_pylist():
            existing[row["canonical_album_key"]] = row

    con = duckdb.connect(str(DB_PATH), read_only=True)
    targets: list[tuple[str, str, str]] = []
    seen_keys: set[str] = set()

    if not args.unheard_only and not args.out_of_bubble:
        for r in con.execute("""
            select canonical_album_key, artist, album
            from main_gold.mart_album_engagement
            where in_musicdb or total_plays >= 25
            order by is_favorite desc, in_musicdb desc, total_plays desc
        """).fetchall():
            if r[0] not in seen_keys:
                seen_keys.add(r[0])
                targets.append((r[0], r[1], r[2]))

    if args.out_of_bubble:
        for r in con.execute("""
            select canonical_album_key, artist, album
            from main_gold.mart_unheard_candidates
            where is_unheard_album and candidate_pool = 'out_of_bubble'
            order by is_brand_new_artist desc, release_year desc
        """).fetchall():
            if r[0] not in seen_keys:
                seen_keys.add(r[0])
                targets.append((r[0], r[1], r[2]))
    elif args.unheard_only:
        for r in con.execute("""
            select canonical_album_key, artist, album
            from main_gold.mart_unheard_candidates
            where is_unheard_album
            order by is_brand_new_artist desc, graph_score desc, popularity desc
        """).fetchall():
            if r[0] not in seen_keys:
                seen_keys.add(r[0])
                targets.append((r[0], r[1], r[2]))
    else:
        cat_path = BRONZE_DIR / "raw_catalog_albums.parquet"
        if cat_path.exists():
            for r in con.execute(f"""
                select canonical_album_key, artist, album
                from read_parquet('{cat_path}')
                order by graph_score desc, popularity desc
            """).fetchall():
                if r[0] not in seen_keys:
                    seen_keys.add(r[0])
                    targets.append((r[0], r[1], r[2]))
    con.close()

    todo = [t for t in targets if t[0] not in existing][: args.limit]
    console.print(
        f"[cyan]Deezer preview enrichment: {len(existing):,} cached | {len(todo):,} to fetch (total pool {len(targets):,})[/cyan]"
    )
    if not todo:
        return

    t0 = time.time()
    completed = 0
    ok_count = 0

    with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(fetch_album_previews, client, k, a, b) for k, a, b in todo]
            for fut in concurrent.futures.as_completed(futs):
                rec = fut.result()
                existing[rec["canonical_album_key"]] = rec
                completed += 1
                if rec["status"] == "ok":
                    ok_count += 1
                if completed % 150 == 0 or completed == len(todo):
                    pq.write_table(pa.Table.from_pylist(list(existing.values())), OUT_PATH, compression="zstd")
                    elapsed = time.time() - t0
                    console.print(
                        f"  {completed:>4d}/{len(todo)} fetched | {ok_count} with 30s previews | {completed / max(elapsed, 0.1):.1f} alb/s"
                    )

    total_ok = sum(1 for r in existing.values() if r["status"] == "ok")
    console.print(f"[green]✓[/green] Cached [bold]{len(existing):,}[/bold] albums ({total_ok:,} with 30s MP3 previews) -> {OUT_PATH}")


if __name__ == "__main__":
    main()
