#!/usr/bin/env python3
"""Bandcamp Fan Collection & Wishlist Sync (Sonic Lake v2.2).

Fetches Finn's public Bandcamp profile (`https://bandcamp.com/kolden`), reads
`fan_id` from the embedded `data-blob` JSON, and paginates Bandcamp's public
`fancollection/1/collection_items` & `fancollection/1/wishlist_items` endpoints.

Why:
  - Owned Bandcamp albums (`kind="collection"`) are guaranteed `heard` across
    Discover, New Releases, and Missed by Favs even if spun on Bandcamp/vinyl.
  - Wishlisted Bandcamp albums (`kind="wishlist"`) surface as subtle
    `On Bandcamp Wishlist` badges with direct 1-click Bandcamp album URLs.

Output: `data/bronze/raw_bandcamp_fan.parquet`
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import re
import sys
import time
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))

from text_norm import core_album_norm, make_canonical_key, norm_text  # noqa: E402

console = Console()
OUT_PATH = ROOT / "data" / "bronze" / "raw_bandcamp_fan.parquet"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

_BLOB_RE = re.compile(r'id="pagedata"[^>]*data-blob="([^"]+)"', re.S)


def _cover_url_from_item(item: dict) -> str:
    art_id = item.get("item_art_id")
    if art_id:
        return f"https://f4.bcbits.com/img/a{art_id}_10.jpg"
    return (item.get("item_art_url") or "").strip()


def _extract_pagedata(page_html: str) -> dict:
    m = _BLOB_RE.search(page_html)
    if not m:
        raise RuntimeError("Could not find Bandcamp pagedata data-blob on profile page")
    return json.loads(html.unescape(m.group(1)))


def _fetch_paginated_items(
    client: httpx.Client,
    fan_id: int,
    endpoint: str,
    initial_items: list[dict],
    initial_token: str | None,
    max_pages: int = 25,
) -> list[dict]:
    items = list(initial_items)
    seen_ids = {str(it.get("tralbum_id") or it.get("item_id") or it.get("item_url")) for it in items}
    token = initial_token
    if not token and items:
        token = items[-1].get("token")

    pages = 0
    while token and pages < max_pages:
        pages += 1
        resp = client.post(
            f"https://bandcamp.com/api/fancollection/1/{endpoint}",
            json={"fan_id": fan_id, "older_than_token": token, "count": 50},
        )
        if resp.status_code != 200:
            break
        data = resp.json() or {}
        batch = data.get("items") or []
        if not batch:
            break
        added = 0
        for it in batch:
            uid = str(it.get("tralbum_id") or it.get("item_id") or it.get("item_url"))
            if uid not in seen_ids:
                seen_ids.add(uid)
                items.append(it)
                added += 1
        if not data.get("more_available") or added == 0:
            break
        token = data.get("last_token") or batch[-1].get("token")
        time.sleep(0.2)
    return items


def sync_bandcamp_fan(username: str = "kolden") -> list[dict]:
    console.print(f"[cyan]Bandcamp Sync:[/cyan] Fetching public profile [bold]bandcamp.com/{username}[/bold]...")
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    with httpx.Client(timeout=20.0, headers=headers, follow_redirects=True) as client:
        r = client.get(f"https://bandcamp.com/{username}")
        r.raise_for_status()
        blob = _extract_pagedata(r.text)

        fan_data = blob.get("fan_data") or {}
        fan_id = fan_data.get("fan_id")
        if not fan_id:
            raise RuntimeError(f"Bandcamp profile '{username}' has no public fan_id")

        item_cache = blob.get("item_cache") or {}
        col_data = blob.get("collection_data") or {}
        wish_data = blob.get("wishlist_data") or {}

        col_init = list((item_cache.get("collection") or {}).values())
        wish_init = list((item_cache.get("wishlist") or {}).values())

        # Start from the oldest token in initial cache (or far-future token if cache was empty)
        far_future = f"{int(time.time()) + 86400}:0:a::"
        col_tok = col_data.get("last_token") or (far_future if not col_init else None)
        wish_tok = wish_data.get("last_token") or (far_future if not wish_init else None)

        col_items = _fetch_paginated_items(client, int(fan_id), "collection_items", col_init, col_tok)
        wish_items = _fetch_paginated_items(client, int(fan_id), "wishlist_items", wish_init, wish_tok)

    crawled_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    rows: list[dict] = []
    seen_key_kind: set[tuple[str, str]] = set()

    for kind, raw_list in (("collection", col_items), ("wishlist", wish_items)):
        for it in raw_list:
            artist = (it.get("band_name") or "").strip()
            album = (it.get("album_title") or it.get("item_title") or "").strip()
            if not artist or not album:
                continue
            anorm = norm_text(artist)
            alnorm = core_album_norm(album)
            if not anorm or not alnorm:
                continue
            ckey = make_canonical_key(artist, album)
            if (kind, ckey) in seen_key_kind:
                continue
            seen_key_kind.add((kind, ckey))

            rows.append({
                "kind": kind,
                "canonical_album_key": ckey,
                "artist_norm": anorm,
                "album_norm": alnorm,
                "artist": artist,
                "album": album,
                "bandcamp_url": (it.get("item_url") or "").strip(),
                "cover_url": _cover_url_from_item(it),
                "item_type": (it.get("tralbum_type") or it.get("item_type") or "album").strip(),
                "purchased_at": (it.get("purchased") or "").strip(),
                "crawled_at": crawled_at,
            })

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema([
        ("kind", pa.string()),
        ("canonical_album_key", pa.string()),
        ("artist_norm", pa.string()),
        ("album_norm", pa.string()),
        ("artist", pa.string()),
        ("album", pa.string()),
        ("bandcamp_url", pa.string()),
        ("cover_url", pa.string()),
        ("item_type", pa.string()),
        ("purchased_at", pa.string()),
        ("crawled_at", pa.string()),
    ])
    table = pa.Table.from_pylist(rows, schema=schema)
    pq.write_table(table, OUT_PATH)

    n_col = sum(1 for r in rows if r["kind"] == "collection")
    n_wish = sum(1 for r in rows if r["kind"] == "wishlist")
    console.print(
        f"[green]✓ Saved {len(rows)} Bandcamp items[/green] "
        f"([bold]{n_col}[/bold] collection, [bold]{n_wish}[/bold] wishlist) -> {OUT_PATH}"
    )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync public Bandcamp collection & wishlist")
    parser.add_argument("--user", default="kolden", help="Bandcamp fan username (default: kolden)")
    args = parser.parse_args()
    sync_bandcamp_fan(username=args.user)


if __name__ == "__main__":
    main()
