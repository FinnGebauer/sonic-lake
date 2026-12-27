#!/usr/bin/env python3
"""Bandcamp Curated Underground Tag Wildcards Crawler (Sonic Lake v2.2).

Pulls human-curated top digital albums from Bandcamp's public Discover API
across Finn's core underground tags (`screamo`, `math-rock`, `shoegaze`,
`post-punk`, `slowcore`, `emo`, `post-rock`, `indie-rock`, `copenhagen`),
filters out live/reissue/compilation noise, resolves Spotify album metadata
for seamless 1-click Spotify routing, and:
  1. Writes `data/bronze/raw_bandcamp_wildcards.parquet` (canonical_album_key -> bandcamp_url + tag)
  2. Merges verified studio albums into `data/bronze/raw_unbiased_catalog.parquet`
     so `dbt run` + `ml/embed_clap.py` automatically fold them into the
     existing `Wildcards` pool with zero UI bloat.
"""

from __future__ import annotations

import argparse
import datetime
import sys
import time
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from dotenv import load_dotenv
from rich.console import Console

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))

from album_filters import is_non_studio_album, is_rerelease_title  # noqa: E402
from crawl_out_of_bubble import NOISE_TITLE_RE, OUT_PATH as UNBIASED_PATH, SpotifyPublicClient  # noqa: E402
from text_norm import core_album_norm, make_canonical_key, norm_text  # noqa: E402

console = Console()
BC_WILDCARDS_PATH = ROOT / "data" / "bronze" / "raw_bandcamp_wildcards.parquet"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

BANDCAMP_TAGS = [
    "screamo",
    "math-rock",
    "shoegaze",
    "post-punk",
    "slowcore",
    "emo",
    "post-rock",
    "indie-rock",
    "noise-rock",
    "dream-pop",
    "copenhagen",
]


def fetch_bandcamp_tag_albums(client: httpx.Client, tag: str, size: int = 24) -> list[dict]:
    """Query Bandcamp's public discover_web JSON API for top albums in a tag."""
    payload = {
        "category_id": 0,
        "tag_norm_names": [tag],
        "geoname_id": 0,
        "slice": "top",
        "time_facet_id": None,
        "cursor": "*",
        "size": size,
        "include_result_types": ["a"],
    }
    try:
        r = client.post("https://bandcamp.com/api/discover/1/discover_web", json=payload)
        if r.status_code != 200:
            return []
        data = r.json() or {}
        return data.get("results") or []
    except Exception:
        return []


def resolve_spotify_album(sp: SpotifyPublicClient, artist: str, album: str) -> dict | None:
    q = f'artist:"{artist}" album:"{album}"'
    res = sp.get("search", {"q": q, "type": "album", "market": "US", "limit": 3})
    items = (res.get("albums") or {}).get("items") or []
    an_target = norm_text(artist)
    al_target = core_album_norm(album)
    for it in items:
        if it.get("album_type") != "album" or int(it.get("total_tracks") or 0) < 5:
            continue
        arts = it.get("artists") or []
        an = norm_text(arts[0].get("name") or "") if arts else ""
        al = core_album_norm(it.get("name") or "")
        if an == an_target and (al == al_target or al_target in al or al in al_target):
            return it
    return None


def crawl_bandcamp_wildcards(per_tag: int = 20) -> list[dict]:
    console.print(
        f"[cyan]Bandcamp Wildcards:[/cyan] Crawling curated top albums across [bold]{len(BANDCAMP_TAGS)}[/bold] underground tags..."
    )
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    raw_by_key: dict[str, dict] = {}

    with httpx.Client(timeout=15.0, headers=headers) as client:
        for tag in BANDCAMP_TAGS:
            results = fetch_bandcamp_tag_albums(client, tag, size=per_tag)
            added_tag = 0
            for it in results:
                artist = (it.get("albumArtist") or it.get("bandName") or it.get("album_artist") or it.get("band_name") or "").strip()
                title = (it.get("title") or "").strip()
                track_cnt = int(it.get("trackCount") or it.get("track_count") or 0)
                if not artist or not title or (track_cnt and track_cnt < 5):
                    continue
                if artist.lower() in ("various artists", "various"):
                    continue
                if (
                    NOISE_TITLE_RE.search(title)
                    or is_non_studio_album(title)
                    or is_rerelease_title(title)
                ):
                    continue
                anorm = norm_text(artist)
                alnorm = core_album_norm(title)
                if not anorm or not alnorm:
                    continue
                ckey = make_canonical_key(artist, title)
                raw_url = (it.get("itemUrl") or it.get("item_url") or "").strip()
                url = raw_url.split("?", 1)[0] if raw_url else ""
                pimg = it.get("primaryImage") or it.get("primary_image") or {}
                art_id = pimg.get("imageId") or pimg.get("image_id") if isinstance(pimg, dict) else it.get("art_id")
                cover = f"https://f4.bcbits.com/img/a{art_id}_10.jpg" if art_id else ""
                rdate = (it.get("releaseDate") or it.get("release_date") or "").strip()
                if ckey in raw_by_key:
                    if tag not in raw_by_key[ckey]["tags"]:
                        raw_by_key[ckey]["tags"].append(tag)
                    continue
                raw_by_key[ckey] = {
                    "canonical_album_key": ckey,
                    "artist": artist,
                    "album": title,
                    "artist_norm": anorm,
                    "album_norm": alnorm,
                    "bandcamp_url": url,
                    "cover_url": cover,
                    "release_date_raw": rdate,
                    "tags": [tag],
                }
                added_tag += 1
            console.print(f"  tag [bold]{tag:12s}[/bold] -> {len(results):2d} results ({added_tag} new unique studio LPs)")
            time.sleep(0.18)

    # Resolve Spotify album IDs & hydrate popularity/label so they work seamlessly with 1-click Spotify push!
    sp = SpotifyPublicClient()
    sp_matches: dict[str, dict] = {}
    all_candidates = list(raw_by_key.values())
    console.print(f"[cyan]Resolving Spotify metadata for {len(all_candidates)} Bandcamp tag albums...[/cyan]")

    sid_to_entry: dict[str, dict] = {}
    for idx, entry in enumerate(all_candidates, 1):
        hit = resolve_spotify_album(sp, entry["artist"], entry["album"])
        if hit and hit.get("id"):
            sid_to_entry[hit["id"]] = entry
        if idx % 30 == 0:
            console.print(f"  [{idx:3d}/{len(all_candidates)}] Resolved {len(sid_to_entry)} on Spotify...")
        time.sleep(0.04)

    # Batch hydrate via /v1/albums?ids=...
    sids = list(sid_to_entry.keys())
    for i in range(0, len(sids), 20):
        batch = sids[i : i + 20]
        res = sp.get("albums", {"ids": ",".join(batch), "market": "US"})
        for alb in res.get("albums") or []:
            if not alb or not alb.get("id"):
                continue
            sid = alb["id"]
            entry = sid_to_entry[sid]
            rdate = (alb.get("release_date") or "")[:10]
            try:
                ryr = int(rdate[:4]) if len(rdate) >= 4 else 0
            except ValueError:
                ryr = 0
            imgs = alb.get("images") or []
            cover = imgs[0].get("url") if imgs else entry["cover_url"]
            sp_matches[entry["canonical_album_key"]] = {
                "canonical_album_key": entry["canonical_album_key"],
                "spotify_album_id": sid,
                "artist": entry["artist"],
                "album": entry["album"],
                "artist_norm": entry["artist_norm"],
                "album_norm": entry["album_norm"],
                "release_date": rdate,
                "release_year": ryr,
                "popularity": int(alb.get("popularity") or 18),
                "label": (alb.get("label") or "").strip(),
                "tracks": int(alb.get("total_tracks") or 0),
                "genres": ", ".join(t.replace("-", " ") for t in entry["tags"]),
                "cover_url": cover or "",
                "spotify_url": f"https://open.spotify.com/album/{sid}",
                "graph_score": 0.0,
                "discovery_sources": f"out_of_bubble:bandcamp:{entry['tags'][0]}",
            }
        time.sleep(0.05)

    # 1. Save Bandcamp URL index parquet
    crawled_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    bc_rows = [
        {
            "canonical_album_key": e["canonical_album_key"],
            "artist": e["artist"],
            "album": e["album"],
            "bandcamp_url": e["bandcamp_url"],
            "tags": ", ".join(e["tags"]),
            "spotify_matched": e["canonical_album_key"] in sp_matches,
            "crawled_at": crawled_at,
        }
        for e in all_candidates
        if e["bandcamp_url"]
    ]
    BC_WILDCARDS_PATH.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.Table.from_pylist(
            bc_rows,
            schema=pa.schema([
                ("canonical_album_key", pa.string()),
                ("artist", pa.string()),
                ("album", pa.string()),
                ("bandcamp_url", pa.string()),
                ("tags", pa.string()),
                ("spotify_matched", pa.bool_()),
                ("crawled_at", pa.string()),
            ]),
        ),
        BC_WILDCARDS_PATH,
    )

    # 2. Merge into raw_unbiased_catalog.parquet (preserving all existing rows, deduplicated by canonical_album_key)
    existing_rows = pq.read_table(UNBIASED_PATH).to_pylist() if UNBIASED_PATH.exists() else []
    merged: dict[str, dict] = {r["canonical_album_key"]: r for r in existing_rows}
    new_added = 0
    for k, row in sp_matches.items():
        if k not in merged:
            merged[k] = row
            new_added += 1
        else:
            # Enrich genres with Bandcamp tag if helpful
            old_g = merged[k].get("genres") or ""
            if row["genres"] and row["genres"] not in old_g:
                merged[k]["genres"] = f"{old_g}, {row['genres']}".strip(", ")

    unbiased_schema = pa.schema([
        ("canonical_album_key", pa.string()),
        ("spotify_album_id", pa.string()),
        ("artist", pa.string()),
        ("album", pa.string()),
        ("artist_norm", pa.string()),
        ("album_norm", pa.string()),
        ("release_date", pa.string()),
        ("release_year", pa.int64()),
        ("popularity", pa.int64()),
        ("label", pa.string()),
        ("tracks", pa.int64()),
        ("genres", pa.string()),
        ("cover_url", pa.string()),
        ("spotify_url", pa.string()),
        ("graph_score", pa.float64()),
        ("discovery_sources", pa.string()),
    ])
    pq.write_table(pa.Table.from_pylist(list(merged.values()), schema=unbiased_schema), UNBIASED_PATH)

    console.print(
        f"[bold green]✓ Bandcamp Wildcards complete:[/bold green] "
        f"[bold]{len(bc_rows)}[/bold] Bandcamp URLs saved · "
        f"[bold]+{new_added}[/bold] new curated albums merged into Wildcards pool ({len(merged)} total)!"
    )
    return list(sp_matches.values())


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl curated Bandcamp underground tags into Wildcards pool")
    parser.add_argument("--per-tag", type=int, default=20, help="Albums per Bandcamp tag (default 20)")
    args = parser.parse_args()
    crawl_bandcamp_wildcards(per_tag=args.per_tag)


if __name__ == "__main__":
    main()
