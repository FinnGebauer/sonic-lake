#!/usr/bin/env python3
"""Tower E: ListenBrainz "Taste Twins" Collaborative Filtering Crawler.

Fetches Finn's top ListenBrainz `similar-users` (`Yndi_`), pulls each twin's all-time
top release-groups from ListenBrainz Stats API, and computes similarity-weighted
human-to-human collaborative filtering scores:
  - `data/bronze/raw_taste_twins.parquet` (raw twin × album plays)
  - `data/ml/tower_e_taste_twins.parquet` (aggregated album & artist consensus scores + twin names)

Zero popularity shortcuts — pure underground human-to-human taste overlap!
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))

from text_norm import core_album_norm, norm_text  # noqa: E402

console = Console()
BRONZE_OUT = ROOT / "data" / "bronze" / "raw_taste_twins.parquet"
ML_OUT = ROOT / "data" / "ml" / "tower_e_taste_twins.parquet"
USER_AGENT = "SonicLake/1.2 (https://github.com/FinnGebauer/sonic-lake)"


def fetch_similar_users(client: httpx.Client, user: str, limit: int = 35) -> list[dict]:
    r = client.get(f"https://api.listenbrainz.org/1/user/{user}/similar-users")
    r.raise_for_status()
    payload = r.json().get("payload") or []
    return payload[:limit]


def fetch_user_top_albums(client: httpx.Client, username: str, count: int = 50) -> list[dict]:
    for rng in ("all_time", "this_year", "year"):
        for attempt in range(2):
            try:
                r = client.get(
                    f"https://api.listenbrainz.org/1/stats/user/{username}/release-groups",
                    params={"range": rng, "count": count},
                )
                if r.status_code == 200 and r.text.strip().startswith("{"):
                    items = (r.json().get("payload") or {}).get("release_groups") or []
                    if items:
                        return items
                if r.status_code in (200, 204):
                    break
                if r.status_code in (429, 503):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
            except httpx.HTTPError:
                time.sleep(1.2 * (attempt + 1))
    return []


def main() -> None:
    parser = argparse.ArgumentParser(description="Tower E: ListenBrainz Taste Twins collaborative filtering")
    parser.add_argument("--user", default="Yndi_")
    parser.add_argument("--twins", type=int, default=35, help="Number of top similar ListenBrainz users to fetch")
    parser.add_argument("--albums-per-twin", type=int, default=50)
    args = parser.parse_args()

    BRONZE_OUT.parent.mkdir(parents=True, exist_ok=True)
    ML_OUT.parent.mkdir(parents=True, exist_ok=True)

    raw_rows: list[dict] = []
    alb_score: defaultdict[str, float] = defaultdict(float)
    alb_twins: defaultdict[str, list[tuple[float, str]]] = defaultdict(list)
    alb_meta: dict[str, tuple[str, str, str, str]] = {}
    art_score: defaultdict[str, float] = defaultdict(float)
    art_twins: defaultdict[str, set[str]] = defaultdict(set)

    with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
        twins = fetch_similar_users(client, args.user, limit=args.twins)
        console.print(f"[cyan]Found {len(twins)} ListenBrainz Taste Twins for {args.user} (top similarity={twins[0]['similarity']:.3f})[/cyan]")

        for idx, t in enumerate(twins, 1):
            uname = t["user_name"]
            sim = float(t["similarity"])
            rgs = fetch_user_top_albums(client, uname, count=args.albums_per_twin)
            for rg in rgs:
                artist = (rg.get("artist_name") or "").strip()
                album = (rg.get("release_group_name") or "").strip()
                plays = int(rg.get("listen_count") or 0)
                rg_mbid = rg.get("release_group_mbid") or ""
                if not artist or not album or plays < 5:
                    continue
                anorm = norm_text(artist)
                alnorm = core_album_norm(album)
                if not anorm or not alnorm:
                    continue
                ckey = f"{anorm}::{alnorm}"
                w = sim * math.log1p(plays)
                raw_rows.append({
                    "twin_user": uname,
                    "twin_similarity": round(sim, 4),
                    "canonical_album_key": ckey,
                    "artist_norm": anorm,
                    "artist": artist,
                    "album": album,
                    "release_group_mbid": rg_mbid,
                    "twin_plays": plays,
                })
                alb_score[ckey] += w
                alb_twins[ckey].append((sim, uname))
                alb_meta.setdefault(ckey, (anorm, artist, album, rg_mbid))
                art_score[anorm] += w * 0.5
                art_twins[anorm].add(uname)
            if idx % 10 == 0 or idx == len(twins):
                console.print(f"  twins {idx:>2d}/{len(twins)} | raw entries={len(raw_rows):,} | unique albums={len(alb_score):,}")
            time.sleep(0.15)

    if raw_rows:
        pq.write_table(pa.Table.from_pylist(raw_rows), BRONZE_OUT, compression="zstd")

    # Build Tower E parquet (both album-level and artist-level consensus)
    tower_rows: list[dict] = []
    max_alb = max(alb_score.values()) if alb_score else 1.0
    for ckey, sc in sorted(alb_score.items(), key=lambda kv: kv[1], reverse=True):
        anorm, artist, album, rg_mbid = alb_meta[ckey]
        tw_list = sorted(alb_twins[ckey], reverse=True)
        unique_twins = []
        seen_t = set()
        for _, u in tw_list:
            if u not in seen_t:
                seen_t.add(u)
                unique_twins.append(u)
        tower_rows.append({
            "canonical_album_key": ckey,
            "artist_norm": anorm,
            "artist": artist,
            "album": album,
            "release_group_mbid": rg_mbid,
            "twin_score": round(sc / max_alb, 5),
            "raw_score": round(sc, 3),
            "twin_count": len(unique_twins),
            "top_twins": ", ".join(unique_twins[:4]),
            "artist_twin_count": len(art_twins[anorm]),
            "artist_twin_score": round(art_score[anorm], 3),
        })

    pq.write_table(pa.Table.from_pylist(tower_rows), ML_OUT, compression="zstd")
    console.print(f"[green]✓[/green] Saved [bold]{len(tower_rows):,}[/bold] Taste Twin album signals -> {ML_OUT}")

    # Show top consensus albums across Finn's Taste Twins!
    tbl = Table(title="Top Consensus Albums Among Your ListenBrainz Taste Twins")
    for col in ["#", "Twins", "Artist — Album", "Sample Twins"]:
        tbl.add_column(col)
    for i, r in enumerate(tower_rows[:18], 1):
        tbl.add_row(str(i), str(r["twin_count"]), f"{r['artist']} — {r['album']}", r["top_twins"])
    console.print(tbl)


if __name__ == "__main__":
    main()
