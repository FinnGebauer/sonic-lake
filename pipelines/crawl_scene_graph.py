#!/usr/bin/env python3
"""Phase 2: Deep Scene Graph & External Album Catalog Crawler (3,000–5,000 albums, 1985–2026).

Combines three orthogonal discovery crawlers into Bronze Parquet:
  1. MusicBrainz Scene Genealogy Graph (band members -> side projects/former bands,
     album producers/recording engineers, indie labels, and crowd tags).
  2. ListenBrainz Labs Session-Based Similar Artists across top seed artists.
  3. Spotify Studio Album Expansion + Indie Label Vaults (1985–2026).

All outputs are checkpointed and idempotent under data/bronze/.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import re
import time
import urllib.parse
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from dotenv import load_dotenv
from rich.console import Console

console = Console()

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
BRONZE_DIR = ROOT / "data" / "bronze"
RELATIONS_PATH = BRONZE_DIR / "raw_mb_relations.parquet"
TAGS_PATH = BRONZE_DIR / "raw_mb_tags.parquet"
CATALOG_PATH = BRONZE_DIR / "raw_catalog_albums.parquet"
SIMILAR_PATH = BRONZE_DIR / "raw_lb_similar_artists.parquet"
CACHE_DIR = BRONZE_DIR / "crawl_cache"

USER_AGENT = "SonicLake/0.2 (https://github.com/FinnGebauer/sonic-lake)"
LB_SIM_ALGO = "session_based_days_9000_session_300_contribution_5_threshold_15_limit_50_skip_30"

NOISE_TITLE_RE = re.compile(
    r"\b(live at|live in|live from|greatest hits|best of|anthology|collection|box set|"
    r"instrumental|karaoke|commentary|remixes|remix|stripped|acoustic sessions?|demos?|b-sides|rarities|"
    r"deluxe|expanded|anniversary|reissue|remaster|bonus track|edition|audiotree|daytrotter|bbc sessions|"
    r"soundtrack|motion picture|original score)\b",
    re.I,
)
STRIP_PARENS_RE = re.compile(r"\s*[\(\[].*?[\)\]]\s*")
MAJOR_SKIP_LABELS = {
    "columbia", "universal", "sony", "warner", "atlantic", "interscope",
    "republic", "island", "capitol", "rca", "emi", "polydor", "virgin",
}

CURATED_INDIE_LABELS = [
    "Run For Cover Records",
    "Big Scary Monsters",
    "Saddle Creek",
    "Dead Oceans",
    "Sub Pop Records",
    "4AD",
    "Domino Recording Co",
    "Merge Records",
    "Deathwish",
    "Dog Knights Productions",
    "Iodine Recordings",
    "Topshelf Records",
    "Pure Noise Records",
    "Matador",
    "Polyvinyl Record Co.",
    "Sacred Bones Records",
    "Sargent House",
    "Partisan Records",
    "Epitaph",
    "Counter Intuitive Records",
]


def norm_text(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def core_album_norm(s: str | None) -> str:
    base = STRIP_PARENS_RE.sub(" ", s or "")
    base = re.sub(r"\s*[-–:]\s*(deluxe|expanded|remaster|anniversary|reissue|special|bonus).*$", "", base, flags=re.I)
    return norm_text(base)


def get_spotify_creds() -> tuple[str, str]:
    cid = os.environ.get("SPOTIFY_CLIENT_ID")
    csec = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if cid and csec:
        return cid, csec
    # Fallback to existing local musicdb skill config if not duplicated into .env
    mdb_py = Path.home() / ".gemini/config/skills/musicdb/scripts/musicdb.py"
    if mdb_py.exists():
        txt = mdb_py.read_text()
        m1 = re.search(r'SPOTIFY_CLIENT_ID\s*=\s*os\.environ\.get\([^,]+,\s*"([^"]+)"\)', txt)
        m2 = re.search(r'SPOTIFY_CLIENT_SECRET\s*=\s*os\.environ\.get\([^,]+,\s*"([^"]+)"\)', txt)
        if m1 and m2:
            return m1.group(1), m2.group(1)
    raise RuntimeError("SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET not found in .env or musicdb.py")


class SpotifyClient:
    def __init__(self) -> None:
        self.cid, self.csec = get_spotify_creds()
        self.client = httpx.Client(timeout=25.0, headers={"User-Agent": USER_AGENT})
        self.token = ""
        self.token_exp = 0.0
        self._auth()

    def _auth(self) -> None:
        basic = base64.b64encode(f"{self.cid}:{self.csec}".encode()).decode()
        r = self.client.post(
            "https://accounts.spotify.com/api/token",
            headers={"Authorization": f"Basic {basic}"},
            data={"grant_type": "client_credentials"},
        )
        r.raise_for_status()
        d = r.json()
        self.token = d["access_token"]
        self.token_exp = time.time() + int(d.get("expires_in", 3600)) - 120

    def get(self, path: str, params: dict | None = None) -> dict:
        if time.time() >= self.token_exp:
            self._auth()
        url = f"https://api.spotify.com/v1/{path.lstrip('/')}"
        for attempt in range(6):
            try:
                r = self.client.get(url, params=params, headers={"Authorization": f"Bearer {self.token}"})
            except httpx.HTTPError:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", 3)) + 0.5
                console.print(f"[yellow]Spotify 429, sleeping {wait:.1f}s...[/yellow]")
                time.sleep(wait)
                continue
            if r.status_code == 401:
                self._auth()
                continue
            if r.status_code >= 500:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 404:
                return {}
            r.raise_for_status()
            return r.json()
        return {}


class MusicBrainzClient:
    def __init__(self) -> None:
        self.client = httpx.Client(timeout=25.0, headers={"User-Agent": USER_AGENT})
        self.last_req = 0.0

    def get(self, path: str, params: dict | None = None) -> dict:
        elapsed = time.time() - self.last_req
        if elapsed < 1.05:
            time.sleep(1.05 - elapsed)
        url = f"https://musicbrainz.org/ws/2/{path.lstrip('/')}"
        p = dict(params or {})
        p["fmt"] = "json"
        for attempt in range(5):
            self.last_req = time.time()
            try:
                r = self.client.get(url, params=p)
            except httpx.HTTPError:
                time.sleep(2.0 * (attempt + 1))
                continue
            if r.status_code in (429, 503):
                time.sleep(2.5 * (attempt + 1))
                continue
            if r.status_code == 404:
                return {}
            if r.status_code >= 500:
                time.sleep(2.0 * (attempt + 1))
                continue
            if r.status_code == 200 and r.text.strip().startswith("{"):
                return r.json()
            time.sleep(1.5)
        return {}


def load_seed_artists(con: duckdb.DuckDBPyConnection, limit: int = 80) -> list[dict]:
    """Select top seed artists balancing MusicDB Favorites and 12-year ListenBrainz engagement."""
    rows = con.execute(f"""
        with artist_mbids as (
            select
                artist_norm,
                mode(artist_mbid) filter (where artist_mbid is not null) as artist_mbid
            from main_silver.dim_canonical_albums
            group by artist_norm
        ),
        ranked as (
            select
                c.artist_norm,
                c.artist,
                m.artist_mbid,
                c.total_plays,
                c.musicdb_favorites,
                c.musicdb_albums,
                c.seen_live,
                (ln(1 + c.total_plays) * 1.2 + c.musicdb_favorites * 4.0 + c.musicdb_albums * 1.2 + case when c.seen_live then 1.5 else 0 end) as seed_score
            from main_gold.mart_concerts_crossover c
            left join artist_mbids m on c.artist_norm = m.artist_norm
            where c.artist is not null
              and c.total_plays >= 20 or c.musicdb_favorites > 0
        )
        select artist_norm, artist, artist_mbid, total_plays, musicdb_favorites, seed_score
        from ranked
        where artist_mbid is not null
        order by seed_score desc
        limit {limit}
    """).fetchall()
    return [
        {
            "artist_norm": r[0],
            "artist": r[1],
            "artist_mbid": r[2],
            "total_plays": int(r[3] or 0),
            "musicdb_favorites": int(r[4] or 0),
            "seed_score": float(r[5] or 0),
        }
        for r in rows
    ]


def load_top_labels(con: duckdb.DuckDBPyConnection) -> list[str]:
    rows = con.execute("""
        select label, count(*) as n
        from main_silver.stg_musicdb_albums
        where label is not null and trim(label) != ''
        group by label
        order by n desc
        limit 40
    """).fetchall()
    out = []
    seen = set()
    for lbl, _ in rows:
        if any(m in lbl.lower() for m in MAJOR_SKIP_LABELS):
            continue
        k = norm_text(lbl)
        if k not in seen:
            seen.add(k)
            out.append(lbl)
        if len(out) >= 15:
            break
    for lbl in CURATED_INDIE_LABELS:
        k = norm_text(lbl)
        if k not in seen:
            seen.add(k)
            out.append(lbl)
    return out[:22]


def crawl_musicbrainz_graph(mb: MusicBrainzClient, seeds: list[dict], max_members_expand: int = 45) -> tuple[list[dict], list[dict], set[str]]:
    """Crawl MusicBrainz band members, side projects, collaborators, labels, and crowd tags."""
    cache_file = CACHE_DIR / "mb_artist_cache.json"
    cache: dict[str, dict] = json.loads(cache_file.read_text()) if cache_file.exists() else {}

    relations: list[dict] = []
    tags: list[dict] = []
    member_mbids: Counter[str] = Counter()
    discovered_bands: set[str] = set()

    def fetch_artist(mbid: str) -> dict:
        if mbid in cache:
            return cache[mbid]
        data = mb.get(f"artist/{mbid}", {"inc": "artist-rels+label-rels+tags+genres"})
        if data:
            cache[mbid] = data
        return data

    console.print(f"[cyan]Step 1/4: Crawling MusicBrainz scene graph for {len(seeds)} seed artists...[/cyan]")
    for i, s in enumerate(seeds, 1):
        mbid = s["artist_mbid"]
        data = fetch_artist(mbid)
        if not data:
            continue
        src_name = data.get("name") or s["artist"]
        # Crowd tags & genres
        for t in (data.get("tags") or []) + (data.get("genres") or []):
            tname = (t.get("name") or "").strip().lower()
            tcnt = int(t.get("count") or 1)
            if tname and tcnt > 0:
                tags.append({
                    "artist_mbid": mbid,
                    "artist_name": src_name,
                    "artist_norm": norm_text(src_name),
                    "tag": tname,
                    "tag_count": tcnt,
                })
        # Artist & label relationships
        for rel in data.get("relations") or []:
            rtype = rel.get("type") or ""
            if "artist" in rel and rel["artist"]:
                tgt = rel["artist"]
                tgt_id = tgt.get("id")
                tgt_name = tgt.get("name") or ""
                tgt_type = tgt.get("type") or ""
                if not tgt_id or tgt_id == mbid:
                    continue
                if rtype in ("member of band", "collaboration", "subgroup", "founder", "supporting musician", "producer", "vocal", "instrumental"):
                    relations.append({
                        "src_mbid": mbid,
                        "src_name": src_name,
                        "src_norm": norm_text(src_name),
                        "rel_type": rtype,
                        "target_kind": "artist",
                        "target_id": tgt_id,
                        "target_name": tgt_name,
                        "target_norm": norm_text(tgt_name),
                        "direction": rel.get("direction") or "",
                    })
                    if rtype == "member of band" and tgt_type == "Person":
                        member_mbids[tgt_id] += 1
                    elif tgt_type in ("Group", ""):
                        discovered_bands.add(tgt_name)
            elif "label" in rel and rel["label"]:
                lbl = rel["label"]
                relations.append({
                    "src_mbid": mbid,
                    "src_name": src_name,
                    "src_norm": norm_text(src_name),
                    "rel_type": rtype or "label",
                    "target_kind": "label",
                    "target_id": lbl.get("id") or "",
                    "target_name": lbl.get("name") or "",
                    "target_norm": norm_text(lbl.get("name")),
                    "direction": rel.get("direction") or "",
                })
        if i % 20 == 0:
            cache_file.write_text(json.dumps(cache))
            console.print(f"  MB seeds {i}/{len(seeds)} | rels={len(relations)} | members={len(member_mbids)}")

    # 2nd hop: expand top band members to discover their side projects & former bands!
    top_members = [m for m, _ in member_mbids.most_common(max_members_expand)]
    console.print(f"[cyan]  Expanding {len(top_members)} band members to find side projects & former bands...[/cyan]")
    for i, mmbid in enumerate(top_members, 1):
        mdata = fetch_artist(mmbid)
        if not mdata:
            continue
        mname = mdata.get("name") or ""
        for rel in mdata.get("relations") or []:
            if rel.get("type") in ("member of band", "founder", "collaboration", "producer") and rel.get("artist"):
                band = rel["artist"]
                bname = band.get("name") or ""
                bid = band.get("id") or ""
                if not bname or not bid:
                    continue
                relations.append({
                    "src_mbid": mmbid,
                    "src_name": mname,
                    "src_norm": norm_text(mname),
                    "rel_type": "side_project_band",
                    "target_kind": "artist",
                    "target_id": bid,
                    "target_name": bname,
                    "target_norm": norm_text(bname),
                    "direction": "forward",
                })
                discovered_bands.add(bname)
        if i % 15 == 0:
            cache_file.write_text(json.dumps(cache))

    cache_file.write_text(json.dumps(cache))
    return relations, tags, discovered_bands


def crawl_lb_similar_artists(seeds: list[dict]) -> list[dict]:
    """Batch query ListenBrainz Labs session-based similar artists across all seed MBIDs."""
    console.print(f"[cyan]Step 2/4: Querying ListenBrainz Labs similar-artists for {len(seeds)} seeds...[/cyan]")
    url = "https://labs.api.listenbrainz.org/similar-artists/json"
    mbids = [s["artist_mbid"] for s in seeds if s.get("artist_mbid")]
    seed_by_mbid = {s["artist_mbid"]: s["artist"] for s in seeds}
    out: list[dict] = []
    with httpx.Client(timeout=30.0, headers={"User-Agent": USER_AGENT}) as client:
        for i in range(0, len(mbids), 20):
            batch = mbids[i : i + 20]
            try:
                r = client.post(url, json=[{"artist_mbids": batch, "algorithm": LB_SIM_ALGO}])
                if r.status_code == 200 and r.text.strip().startswith("["):
                    for row in r.json():
                        ref = row.get("reference_mbid") or ""
                        out.append({
                            "seed_mbid": ref,
                            "seed_artist": seed_by_mbid.get(ref, ""),
                            "similar_mbid": row.get("artist_mbid") or "",
                            "similar_artist": row.get("name") or "",
                            "similar_norm": norm_text(row.get("name")),
                            "score": int(row.get("score") or 0),
                        })
            except Exception as exc:
                console.print(f"[yellow]LB Labs batch warning: {exc}[/yellow]")
            time.sleep(0.3)
    console.print(f"  Pulled [bold]{len(out):,}[/bold] similar-artist edges across {len({x['similar_norm'] for x in out}):,} unique artists")
    return out


CURRENT_YEAR = datetime.date.today().year


def is_clean_album(alb: dict, min_year: int = 1985, max_year: int = CURRENT_YEAR) -> bool:
    if alb.get("album_type") != "album":
        return False
    if (alb.get("total_tracks") or 0) < 6:
        return False
    if NOISE_TITLE_RE.search(alb.get("name") or ""):
        return False
    rel = alb.get("release_date") or ""
    yr = int(rel[:4]) if len(rel) >= 4 and rel[:4].isdigit() else 0
    return min_year <= yr <= max_year


def crawl_spotify_catalog(
    sp: SpotifyClient,
    target_artists: list[tuple[str, float, str]],
    labels: list[str],
    min_year: int = 1985,
    max_year: int = CURRENT_YEAR,
) -> list[dict]:
    """Expand top scene artists + indie label vaults into 3,000–5,000 clean studio albums."""
    catalog: dict[tuple[str, str], dict] = {}
    artist_cache_file = CACHE_DIR / "sp_artist_albums_cache.json"
    artist_cache: dict[str, list[dict]] = json.loads(artist_cache_file.read_text()) if artist_cache_file.exists() else {}

    def add_album(rec: dict) -> None:
        key = (norm_text(rec["artist"]), core_album_norm(rec["album"]))
        if not key[0] or not key[1]:
            return
        if key not in catalog:
            catalog[key] = rec
        else:
            existing = catalog[key]
            # Merge discovery sources and keep higher graph score
            srcs = set(existing["discovery_sources"].split("|")) | set(rec["discovery_sources"].split("|"))
            existing["discovery_sources"] = "|".join(sorted(s for s in srcs if s))
            existing["graph_score"] = max(existing["graph_score"], rec["graph_score"])
            if not existing.get("genres") and rec.get("genres"):
                existing["genres"] = rec["genres"]

    # 3A: Artist studio albums
    console.print(f"[cyan]Step 3/4: Expanding Spotify studio albums for {len(target_artists)} scene-graph artists...[/cyan]")
    for i, (art_name, score, reason) in enumerate(target_artists, 1):
        ak = norm_text(art_name)
        if ak in artist_cache:
            for item in artist_cache[ak]:
                item_copy = dict(item)
                item_copy["graph_score"] = score
                item_copy["discovery_sources"] = reason
                add_album(item_copy)
            continue

        res = sp.get("search", {"q": f'artist:"{art_name}"', "type": "artist", "limit": 5})
        items = res.get("artists", {}).get("items", [])
        art_obj = next((a for a in items if norm_text(a.get("name")) == ak), items[0] if items else None)
        if not art_obj:
            artist_cache[ak] = []
            continue

        art_genres = ", ".join(g.lower() for g in art_obj.get("genres", []))
        raw_albs = sp.get(f"artists/{art_obj['id']}/albums", {"include_groups": "album", "limit": 50}).get("items", [])
        clean = [a for a in raw_albs if is_clean_album(a, min_year, max_year)]

        # Fetch full album details in batches of 20 (gives popularity, label, cover art)
        picked: list[dict] = []
        seen_core: set[str] = set()
        for j in range(0, min(len(clean), 40), 20):
            ids = [a["id"] for a in clean[j : j + 20]]
            if not ids:
                continue
            full = sp.get("albums", {"ids": ",".join(ids)}).get("albums", [])
            for b in full:
                if not b or not b.get("artists"):
                    continue
                cn = core_album_norm(b["name"])
                if cn in seen_core:
                    continue
                seen_core.add(cn)
                rel = b.get("release_date") or ""
                yr = int(rel[:4]) if len(rel) >= 4 and rel[:4].isdigit() else 0
                imgs = b.get("images") or []
                cover = imgs[1]["url"] if len(imgs) > 1 else (imgs[0]["url"] if imgs else "")
                picked.append({
                    "spotify_album_id": b["id"],
                    "artist": b["artists"][0]["name"],
                    "album": b["name"],
                    "artist_norm": norm_text(b["artists"][0]["name"]),
                    "album_norm": cn,
                    "canonical_album_key": f"{norm_text(b['artists'][0]['name'])}::{cn}",
                    "release_date": rel,
                    "release_year": yr,
                    "popularity": int(b.get("popularity") or 0),
                    "label": b.get("label") or "",
                    "tracks": int(b.get("total_tracks") or 0),
                    "genres": art_genres,
                    "cover_url": cover,
                    "spotify_url": b.get("external_urls", {}).get("spotify", f"https://open.spotify.com/album/{b['id']}"),
                    "graph_score": score,
                    "discovery_sources": reason,
                })

        # Keep up to 6 most notable albums per artist so catalog stays rich & balanced
        picked.sort(key=lambda x: (x["popularity"], x["release_year"]), reverse=True)
        picked = picked[:6]
        artist_cache[ak] = picked
        for rec in picked:
            add_album(dict(rec))

        if i % 30 == 0:
            artist_cache_file.write_text(json.dumps(artist_cache))
            console.print(f"  Artists {i}/{len(target_artists)} | unique catalog albums so far: [bold]{len(catalog):,}[/bold]")

    artist_cache_file.write_text(json.dumps(artist_cache))

    # 3B: Indie Label Vaults across 3 era slices
    console.print(f"[cyan]Step 4/4: Crate-digging {len(labels)} indie labels across 1985–{CURRENT_YEAR}...[/cyan]")
    era_slices = [(1985, 2004), (2005, 2017), (2018, CURRENT_YEAR)]
    for lbl in labels:
        for y0, y1 in era_slices:
            res = sp.get("search", {"q": f'label:"{lbl}" year:{y0}-{y1}', "type": "album", "limit": 50})
            raw_items = res.get("albums", {}).get("items", [])
            clean = [a for a in raw_items if is_clean_album(a, y0, y1)]
            ids = [a["id"] for a in clean[:40]]
            for j in range(0, len(ids), 20):
                full = sp.get("albums", {"ids": ",".join(ids[j : j + 20])}).get("albums", [])
                for b in full:
                    if not b or not b.get("artists"):
                        continue
                    art = b["artists"][0]["name"]
                    if art.lower() in ("various artists", "various"):
                        continue
                    rel = b.get("release_date") or ""
                    yr = int(rel[:4]) if len(rel) >= 4 and rel[:4].isdigit() else 0
                    cn = core_album_norm(b["name"])
                    imgs = b.get("images") or []
                    cover = imgs[1]["url"] if len(imgs) > 1 else (imgs[0]["url"] if imgs else "")
                    add_album({
                        "spotify_album_id": b["id"],
                        "artist": art,
                        "album": b["name"],
                        "artist_norm": norm_text(art),
                        "album_norm": cn,
                        "canonical_album_key": f"{norm_text(art)}::{cn}",
                        "release_date": rel,
                        "release_year": yr,
                        "popularity": int(b.get("popularity") or 0),
                        "label": b.get("label") or lbl,
                        "tracks": int(b.get("total_tracks") or 0),
                        "genres": "",
                        "cover_url": cover,
                        "spotify_url": b.get("external_urls", {}).get("spotify", f"https://open.spotify.com/album/{b['id']}"),
                        "graph_score": 20.0,
                        "discovery_sources": f"label:{lbl}",
                    })
    console.print(f"[green]✓[/green] Total clean external studio albums collected: [bold]{len(catalog):,}[/bold]")
    return list(catalog.values())


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl MusicBrainz Scene Graph & 3k–5k External Catalog")
    parser.add_argument("--seed-limit", type=int, default=75, help="Top seed artists from DuckDB")
    parser.add_argument("--artist-expand", type=int, default=320, help="Top discovered scene artists to expand on Spotify")
    parser.add_argument("--member-expand", type=int, default=45, help="Top band members to expand for side projects")
    args = parser.parse_args()

    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(DB_PATH), read_only=True)
    seeds = load_seed_artists(con, limit=args.seed_limit)
    labels = load_top_labels(con)
    con.close()

    mb = MusicBrainzClient()
    sp = SpotifyClient()

    relations, tags, mb_bands = crawl_musicbrainz_graph(mb, seeds, max_members_expand=args.member_expand)
    lb_sim = crawl_lb_similar_artists(seeds)

    # Aggregate candidate artists across LB similar-artists + MB side projects + seeds
    agg_score: defaultdict[str, float] = defaultdict(float)
    agg_name: dict[str, str] = {}
    agg_src: defaultdict[str, set[str]] = defaultdict(set)

    for r in lb_sim:
        k = r["similar_norm"]
        if not k:
            continue
        agg_name[k] = r["similar_artist"]
        agg_score[k] += float(r["score"])
        agg_src[k].add("lb_similar")

    for b in mb_bands:
        k = norm_text(b)
        if not k:
            continue
        agg_name.setdefault(k, b)
        agg_score[k] += 150.0  # strong boost for band-member side projects / former bands!
        agg_src[k].add("mb_scene_graph")

    for s in seeds:
        k = s["artist_norm"]
        agg_name[k] = s["artist"]
        agg_score[k] += 80.0
        agg_src[k].add("seed_backlog")

    ranked_artists = sorted(agg_score.items(), key=lambda x: x[1], reverse=True)[: args.artist_expand]
    target_artists = [(agg_name[k], sc, "|".join(sorted(agg_src[k]))) for k, sc in ranked_artists]

    catalog = crawl_spotify_catalog(sp, target_artists, labels)

    if relations:
        pq.write_table(pa.Table.from_pylist(relations), RELATIONS_PATH, compression="zstd")
    if tags:
        pq.write_table(pa.Table.from_pylist(tags), TAGS_PATH, compression="zstd")
    if lb_sim:
        pq.write_table(pa.Table.from_pylist(lb_sim), SIMILAR_PATH, compression="zstd")
    if catalog:
        pq.write_table(pa.Table.from_pylist(catalog), CATALOG_PATH, compression="zstd")

    console.print(
        f"\n[bold green]Phase 2 Crawl Complete:[/bold green]\n"
        f"  MB Relations  : {len(relations):,} -> {RELATIONS_PATH}\n"
        f"  MB Crowd Tags : {len(tags):,} -> {TAGS_PATH}\n"
        f"  LB Similar    : {len(lb_sim):,} -> {SIMILAR_PATH}\n"
        f"  Catalog Albums: {len(catalog):,} -> {CATALOG_PATH}"
    )


if __name__ == "__main__":
    main()
