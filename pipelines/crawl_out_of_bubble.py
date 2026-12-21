#!/usr/bin/env python3
"""Graph-Independent ("Out-of-Bubble") Global Cult Album Crawler (v1.1).

Builds a geo-neutral candidate album pool COMPLETELY DETACHED from the user's listening
history and artist-similarity graph so Tower A (512-D LAION-CLAP neural audio similarity)
can surface genuine left-field cult discoveries the scene graph never reached.

Uses explicit `market=US` across 28 global genres & underground subgenres × 4 eras (1985–present),
avoiding geo-localized regional editorial charts.

Saves deduplicated studio albums to `data/bronze/raw_unbiased_catalog.parquet` using
the shared `pipelines/text_norm.py` normalization contract.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import os
import re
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

from text_norm import core_album_norm, norm_text  # noqa: E402

console = Console()
OUT_PATH = ROOT / "data" / "bronze" / "raw_unbiased_catalog.parquet"
USER_AGENT = "SonicLake/1.1 (https://github.com/FinnGebauer/sonic-lake)"

NOISE_TITLE_RE = re.compile(
    r"\b(live at|live in|live from|greatest hits|best of|anthology|collection|box set|"
    r"instrumental|karaoke|commentary|remixes|remix|stripped|acoustic sessions?|demos?|b-sides|rarities|"
    r"deluxe|expanded|anniversary|reissue|remaster|bonus track|edition|audiotree|daytrotter|bbc sessions|"
    r"soundtrack|motion picture|original score|various artists|compilation)\b",
    re.I,
)

# 28 global genres & cult underground subgenres (broad + left-field, zero personal artist seeds!)
GLOBAL_GENRES = [
    "shoegaze",
    "post-rock",
    "slowcore",
    "dream pop",
    "post-punk",
    "math rock",
    "krautrock",
    "ambient",
    "trip-hop",
    "chamber pop",
    "indie folk",
    "art rock",
    "noise rock",
    "jazz fusion",
    "neo-soul",
    "synth-pop",
    "abstract hip hop",
    "boom bap",
    "screamo",
    "midwest emo",
    "post-hardcore",
    "sludge metal",
    "blackgaze",
    "sadcore",
    "emo",
    "folk rock",
    "darkwave",
    "electronic",
]

ERAS = [
    ("1985-1994", 1985, 1994),
    ("1995-2004", 1995, 2004),
    ("2005-2014", 2005, 2014),
    ("2015-2026", 2015, datetime.date.today().year),
]


def get_spotify_creds() -> tuple[str, str]:
    cid = os.environ.get("SPOTIFY_CLIENT_ID")
    csec = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if cid and csec:
        return cid, csec
    helper_dir = Path(os.environ.get("MUSICDB_SCRIPTS_DIR", str(Path.home() / ".gemini/config/skills/musicdb/scripts")))
    if (helper_dir / "musicdb.py").exists():
        if str(helper_dir) not in sys.path:
            sys.path.insert(0, str(helper_dir))
        import musicdb  # type: ignore
        cid = getattr(musicdb, "SPOTIFY_CLIENT_ID", None)
        csec = getattr(musicdb, "SPOTIFY_CLIENT_SECRET", None)
        if cid and csec:
            return cid, csec
    raise RuntimeError("SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET must be set in .env")


class SpotifyPublicClient:
    def __init__(self) -> None:
        self.cid, self.csec = get_spotify_creds()
        self.client = httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT})
        self.token = ""
        self.exp = 0.0
        self._auth()

    def _auth(self) -> None:
        auth = base64.b64encode(f"{self.cid}:{self.csec}".encode()).decode()
        r = self.client.post(
            "https://accounts.spotify.com/api/token",
            headers={"Authorization": f"Basic {auth}"},
            data={"grant_type": "client_credentials"},
        )
        r.raise_for_status()
        d = r.json()
        self.token = d["access_token"]
        self.exp = time.time() + int(d.get("expires_in", 3600)) - 60

    def get(self, path: str, params: dict | None = None) -> dict:
        if time.time() >= self.exp:
            self._auth()
        url = f"https://api.spotify.com/v1/{path.lstrip('/')}"
        for attempt in range(4):
            try:
                r = self.client.get(url, headers={"Authorization": f"Bearer {self.token}"}, params=params)
            except httpx.HTTPError:
                time.sleep(1.2 * (attempt + 1))
                self.client = httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT})
                continue
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", "2"))
                time.sleep(min(wait, 12.0))
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code >= 500:
                time.sleep(1.5 * (attempt + 1))
                continue
            return {}
        return {}


def parse_year(release_date: str | None) -> int | None:
    if not release_date:
        return None
    m = re.match(r"^(\d{4})", str(release_date))
    return int(m.group(1)) if m else None


def crawl_spotify_global_cult(sp: SpotifyPublicClient, target_per_cell: int = 24) -> dict[str, dict]:
    """Sample geo-neutral global studio albums across 28 genres × 4 eras (zero personal seeds)."""
    albums: dict[str, dict] = {}
    album_ids_to_hydrate: dict[str, str] = {}
    cur_year = datetime.date.today().year

    console.print(f"[cyan]Sampling geo-neutral global cult catalog ({len(GLOBAL_GENRES)} genres × {len(ERAS)} eras, market=US)...[/cyan]")
    for g_idx, genre in enumerate(GLOBAL_GENRES, 1):
        for _, y0, y1 in ERAS:
            q = f'genre:"{genre}" year:{y0}-{y1}'
            found_cell = 0
            for offset in (0, 50, 100):
                res = sp.get("search", {"q": q, "type": "track", "market": "US", "limit": 50, "offset": offset})
                items = (res.get("tracks") or {}).get("items") or []
                if not items:
                    break
                for trk in items:
                    alb = trk.get("album") or {}
                    if alb.get("album_type") != "album":
                        continue
                    if int(alb.get("total_tracks") or 0) < 6:
                        continue
                    title = alb.get("name") or ""
                    if not title or NOISE_TITLE_RE.search(title):
                        continue
                    arts = alb.get("artists") or []
                    if not arts:
                        continue
                    artist = arts[0].get("name") or ""
                    if artist.lower() in ("various artists", "various"):
                        continue
                    yr = parse_year(alb.get("release_date"))
                    if not yr or yr < 1985 or yr > cur_year:
                        continue

                    anorm = norm_text(artist)
                    alnorm = core_album_norm(title)
                    if not anorm or not alnorm:
                        continue
                    key = f"{anorm}::{alnorm}"
                    if key in albums:
                        existing_g = set(x.strip() for x in albums[key]["genres"].split(",") if x.strip())
                        existing_g.add(genre)
                        albums[key]["genres"] = ", ".join(sorted(existing_g))
                        continue

                    imgs = alb.get("images") or []
                    cover = imgs[0]["url"] if imgs else ""
                    albums[key] = {
                        "canonical_album_key": key,
                        "spotify_album_id": alb.get("id") or "",
                        "artist": artist,
                        "album": title,
                        "artist_norm": anorm,
                        "album_norm": alnorm,
                        "release_date": alb.get("release_date") or "",
                        "release_year": yr,
                        "popularity": int(trk.get("popularity") or 0),
                        "label": "",
                        "tracks": int(alb.get("total_tracks") or 0),
                        "genres": genre,
                        "cover_url": cover,
                        "spotify_url": (alb.get("external_urls") or {}).get("spotify") or "",
                        "graph_score": 0.0,
                        "discovery_sources": f"out_of_bubble:spotify_genre:{genre}",
                    }
                    if alb.get("id"):
                        album_ids_to_hydrate[alb["id"]] = key
                    found_cell += 1
                    if found_cell >= target_per_cell:
                        break
                if found_cell >= target_per_cell:
                    break
                time.sleep(0.05)
        if g_idx % 7 == 0 or g_idx == len(GLOBAL_GENRES):
            console.print(f"  genre {g_idx:>2d}/{len(GLOBAL_GENRES)} ({genre:<16s}) | unique albums: {len(albums):,}")

    # Batch-hydrate real album popularity & indie record label (20 albums per call)
    all_ids = list(album_ids_to_hydrate.keys())
    console.print(f"[cyan]Hydrating labels & album popularity for {len(all_ids):,} albums...[/cyan]")
    for i in range(0, len(all_ids), 20):
        batch = all_ids[i : i + 20]
        res = sp.get("albums", {"ids": ",".join(batch), "market": "US"})
        for full in (res.get("albums") or []):
            if not full or not full.get("id"):
                continue
            k = album_ids_to_hydrate.get(full["id"])
            if not k or k not in albums:
                continue
            albums[k]["popularity"] = int(full.get("popularity") or albums[k]["popularity"])
            albums[k]["label"] = full.get("label") or ""
        time.sleep(0.05)

    return albums


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl geo-neutral Out-of-Bubble global cult studio album pool")
    parser.add_argument("--per-cell", type=int, default=24, help="Target albums per (genre, era) cell")
    args = parser.parse_args()

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    sp = SpotifyPublicClient()
    albums = crawl_spotify_global_cult(sp, target_per_cell=args.per_cell)

    rows = list(albums.values())
    pq.write_table(pa.Table.from_pylist(rows), OUT_PATH, compression="zstd")
    console.print(f"[green]✓[/green] Saved [bold]{len(rows):,}[/bold] geo-neutral Out-of-Bubble studio albums -> {OUT_PATH}")


if __name__ == "__main__":
    main()
