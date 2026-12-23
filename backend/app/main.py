#!/usr/bin/env python3
"""Sonic Lake — FastAPI Backend (DuckDB Warehouse + 4-Tower RecSys + Live Deezer Previews + Write-Back)."""

from __future__ import annotations

import datetime
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Literal

import duckdb
import httpx
import numpy as np
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT / "ml"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ranker  # noqa: E402
import state_store  # noqa: E402

DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
USER_AGENT = "SonicLake/0.6 (https://github.com/FinnGebauer/sonic-lake)"

app = FastAPI(title="Sonic Lake API", version="0.6.0")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_cache_html(request: Request, call_next):
    response = await call_next(request)
    if request.url.path in ("/", "/index.html"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response

# In-memory caches
_TOWERS: dict | None = None
_CLAP_MODEL = None
_CLAP_PROC = None
_CLAP_DEVICE = None
_PREVIEW_CACHE: dict[int, tuple[float, list[dict]]] = {}  # deezer_album_id -> (expires_at, tracks)
_PLAYLISTS_CACHE: tuple[float, dict] | None = None  # (expires_at, payload)


def get_con() -> duckdb.DuckDBPyConnection:
    """Open the analytics warehouse strictly read-only to prevent DuckDB rw/ro lock races."""
    return duckdb.connect(str(DB_PATH), read_only=True)


def get_towers() -> dict:
    global _TOWERS
    if _TOWERS is None:
        _TOWERS = ranker.load_towers()
    return _TOWERS


def get_triage_map() -> dict[str, str]:
    return state_store.get_triage_map()


@app.on_event("startup")
def _startup() -> None:
    state_store.init_state_store(duckdb_path=DB_PATH)
    get_towers()


# -------------------- Request Schemas --------------------

class TriageReq(BaseModel):
    canonical_album_key: str
    status: Literal["queued", "heard", "dismissed", "staged_musicdb", "sent_to_spotify", "clear"]
    artist: str | None = None
    album: str | None = None


class ConcertRsvpReq(BaseModel):
    show_id: str
    status: Literal["ticket", "interested", "cant_go", "hidden", "clear"]
    artist: str | None = None
    venue: str | None = None
    event_date: str | None = None


class VibeReq(BaseModel):
    prompt: str
    unheard_only: bool = False
    top_k: int = 16


class PushCrateReq(BaseModel):
    playlist_name: str = "Need to listen"
    target_playlist_id: str | None = None
    append_existing: bool = True
    full_albums: bool = True
    tracks_per_album: int = 2
    clear_queue_after: bool = True
    dry_run: bool = False


class CreatePlaylistReq(BaseModel):
    name: str
    description: str = "Curated full albums via Sonic Lake"
    public: bool = False


class AddAlbumReq(BaseModel):
    spotify_album_id: str | None = None
    canonical_album_key: str | None = None
    artist: str = ""
    album: str = ""


class RemoveAlbumReq(BaseModel):
    track_uris: list[str]


class PromoteAlbumReq(BaseModel):
    spotify_album_id: str | None = None
    target_playlist_id: str
    artist: str = ""
    album: str = ""


class ForgottenPlaylistReq(BaseModel):
    mode: Literal["top", "rotating", "deep_cut"] = "top"
    album_count: int = 10
    full_albums: bool = True
    tracks_per_album: int | None = None
    clap_sequence: bool = True
    update_in_place: bool = True
    smart_skip_unchanged: bool = False
    playlist_name: str = "Sonic Lake — Forgotten Obsessions"
    dry_run: bool = False


# -------------------- Endpoints --------------------

@app.get("/api/health")
def api_health() -> dict:
    con = get_con()
    towers = get_towers()
    stats = con.execute("""
        select
            (select count(*) from main_silver.stg_listens_deduped),
            (select count(*) from main_silver.dim_canonical_albums),
            (select count(*) from main_silver.stg_musicdb_albums),
            (select count(*) from main_gold.mart_unheard_candidates where is_unheard_album),
            (select count(*) from main_silver.int_artists_seen_live),
            (select count(*) from main_silver.dim_scene_graph_edges)
    """).fetchone()
    triage = get_triage_map()
    con.close()
    return {
        "status": "ok",
        "deduped_listens": stats[0],
        "canonical_albums": stats[1],
        "musicdb_albums": stats[2],
        "unheard_albums": stats[3],
        "artists_seen_live": stats[4],
        "scene_graph_edges": stats[5],
        "clap_embedded": len(towers["clap"]),
        "ppr_artists": len(towers["ppr"]),
        "item2vec_artists": len(towers["i2v"]),
        "queued_count": sum(1 for v in triage.values() if v == "queued"),
        "staged_count": sum(1 for v in triage.values() if v == "staged_musicdb"),
    }


@app.get("/api/recommendations")
def api_recommendations(
    era: str = Query("all"),
    brand_new_artists: bool = Query(True),
    pool: str = Query("all"),
    max_pop: int | None = Query(None),
    seed: str | None = Query(None),
    top: int = Query(24, ge=1, le=60),
) -> dict:
    con = get_con()
    towers = get_towers()
    triage = get_triage_map()

    # Request extra candidates so filtering out queued/sent_to_spotify/heard/dismissed still returns `top` items
    recs = ranker.recommend_unheard(
        con,
        towers,
        era=era,
        brand_new_artists=brand_new_artists,
        max_pop=max_pop,
        top_k=min(300, top + len(triage) + 25),
        max_per_artist=1,
        seed_query=seed,
        pool=pool,
    )
    # Attach deezer_album_id for instant on-demand 30s audio preview re-signing
    dz_map = {
        r[0]: r[1]
        for r in con.execute(
            "select canonical_album_key, deezer_album_id from main_silver.stg_album_previews where has_previews"
        ).fetchall()
    }
    con.close()

    filtered = []
    for r in recs:
        st = triage.get(r["canonical_album_key"])
        if st in ("queued", "sent_to_spotify", "heard", "dismissed"):
            continue
        r["triage_status"] = st
        r["deezer_album_id"] = dz_map.get(r["canonical_album_key"])
        filtered.append(r)
        if len(filtered) >= top:
            break
    return {"count": len(filtered), "items": filtered}


@app.get("/api/preview")
def api_preview(key: str = Query(...)) -> dict:
    """Re-sign fresh 30s Deezer MP3 preview URLs on demand using permanent deezer_album_id."""
    con = get_con()
    row = con.execute("""
        select deezer_album_id, cover_big, cover_medium
        from main_silver.stg_album_previews
        where canonical_album_key = ?
    """, [key]).fetchone()
    if not row or not row[0]:
        lr_pq = ROOT / "data" / "bronze" / "raw_label_radar.parquet"
        if lr_pq.exists():
            row = con.execute(
                f"select deezer_album_id, cover_url, cover_url from read_parquet('{lr_pq}') where canonical_album_key = ? limit 1",
                [key],
            ).fetchone()
    con.close()

    if not row or not row[0]:
        raise HTTPException(status_code=404, detail="No Deezer preview cached for this album")

    dz_id = int(row[0])
    now = time.time()
    cached = _PREVIEW_CACHE.get(dz_id)
    if cached and cached[0] > now:
        return {"deezer_album_id": dz_id, "cover": row[1] or row[2], "tracks": cached[1]}

    with httpx.Client(timeout=12.0, headers={"User-Agent": USER_AGENT}) as client:
        resp = client.get(f"https://api.deezer.com/album/{dz_id}/tracks", params={"limit": 30})
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail="Deezer preview lookup failed")
        raw_tracks = [t for t in (resp.json().get("data") or []) if t.get("preview")]

    tracks = [
        {"id": t["id"], "title": t["title"], "duration": t.get("duration", 30), "preview": t["preview"]}
        for t in raw_tracks[:6]
    ]
    _PREVIEW_CACHE[dz_id] = (now + 600.0, tracks)
    return {"deezer_album_id": dz_id, "cover": row[1] or row[2], "tracks": tracks}


@app.post("/api/vibe")
def api_vibe(req: VibeReq) -> dict:
    """Zero-shot natural-language text-to-audio CLAP search (cached model in memory)."""
    global _CLAP_MODEL, _CLAP_PROC, _CLAP_DEVICE
    import torch
    from transformers import ClapModel, ClapProcessor

    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    towers = get_towers()
    if not towers["clap"]:
        raise HTTPException(status_code=400, detail="CLAP embeddings not built yet")

    if _CLAP_MODEL is None:
        _CLAP_DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
        _CLAP_PROC = ClapProcessor.from_pretrained(ranker.MODEL_ID, local_files_only=True)
        _CLAP_MODEL = ClapModel.from_pretrained(ranker.MODEL_ID, local_files_only=True).to(_CLAP_DEVICE)
        _CLAP_MODEL.eval()

    inputs = _CLAP_PROC(text=[req.prompt], return_tensors="pt", padding=True)
    inputs = {k: v.to(_CLAP_DEVICE) for k, v in inputs.items()}
    with torch.no_grad():
        out = _CLAP_MODEL.get_text_features(**inputs)
        if not isinstance(out, torch.Tensor):
            out = out.pooler_output
        qvec = out.detach().cpu().numpy().astype(np.float32)[0]
    qvec /= max(float(np.linalg.norm(qvec)), 1e-8)

    con = get_con()
    triage = get_triage_map()
    meta = {
        r[0]: r
        for r in con.execute("""
            select
                coalesce(e.canonical_album_key, u.canonical_album_key) as k,
                coalesce(e.artist, u.artist) as artist,
                coalesce(e.album, u.album) as album,
                coalesce(u.release_year, e.musicdb_year, 0) as yr,
                coalesce(e.in_musicdb, false) as in_mdb,
                coalesce(e.total_plays, 0) as plays,
                coalesce(u.is_unheard_album, false) as unheard,
                coalesce(e.label, u.label, '') as label,
                coalesce(u.popularity, e.popularity) as pop,
                coalesce(u.best_cover_url, p.cover_big, p.cover_medium) as cover,
                p.deezer_album_id,
                coalesce(u.spotify_url, '') as sp_url
            from main_gold.mart_album_engagement e
            full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
            left join main_silver.stg_album_previews p on coalesce(e.canonical_album_key, u.canonical_album_key) = p.canonical_album_key
        """).fetchall()
    }
    con.close()

    scored = []
    for k, info in towers["clap"].items():
        m = meta.get(k)
        if not m:
            continue
        if req.unheard_only and not m[6]:
            continue
        if triage.get(k) in ("dismissed",):
            continue
        sim = float(np.dot(info["raw_vec"], qvec))
        scored.append({
            "canonical_album_key": k,
            "artist": m[1],
            "album": m[2],
            "year": int(m[3] or 0),
            "in_musicdb": bool(m[4]),
            "plays": int(m[5] or 0),
            "unheard": bool(m[6]),
            "label": m[7],
            "popularity": m[8],
            "cover_url": m[9],
            "deezer_album_id": m[10],
            "spotify_url": m[11],
            "triage_status": triage.get(k),
            "vibe_score": round(sim, 4),
        })
    scored.sort(key=lambda x: x["vibe_score"], reverse=True)
    return {"prompt": req.prompt, "items": scored[: req.top_k]}


@app.get("/api/universe")
def api_universe() -> dict:
    """Return combined 2D CLAP UMAP + Thayer Plane dataset + 2014–2026 Time Machine comet path."""
    con = get_con()
    towers = get_towers()
    triage = get_triage_map()

    # Load exact concert years per normalized artist from raw_concerts.parquet
    concert_years_map: dict[str, list[int]] = {}
    concerts_pq = ROOT / "data" / "bronze" / "raw_concerts.parquet"
    if concerts_pq.exists():
        c_rows = con.execute(f"""
            select artist, support, concert_date
            from read_parquet('{concerts_pq}')
            where concert_date is not null and length(concert_date) >= 4
        """).fetchall()
        for art, sup, cdate in c_rows:
            try:
                cyr = int(str(cdate)[:4])
            except ValueError:
                continue
            names = [art or ""]
            if sup:
                names.extend(s.strip() for s in str(sup).replace("&", ",").split(","))
            for nm in names:
                an = ranker.norm_text(nm)
                if an:
                    concert_years_map.setdefault(an, [])
                    if cyr not in concert_years_map[an]:
                        concert_years_map[an].append(cyr)

    rows = con.execute("""
        select
            coalesce(e.canonical_album_key, u.canonical_album_key) as k,
            coalesce(e.artist, u.artist) as artist,
            coalesce(e.album, u.album) as album,
            coalesce(e.artist_norm, u.artist_norm) as artist_norm,
            coalesce(u.release_year, e.musicdb_year, 0) as yr,
            coalesce(e.is_favorite, false) as is_fav,
            coalesce(e.in_musicdb, false) as in_mdb,
            coalesce(u.is_unheard_album, false) as unheard,
            coalesce(e.total_plays, 0) as plays,
            coalesce(e.seen_live_flag, false) as seen_live,
            e.energy,
            e.valence,
            e.acousticness,
            coalesce(e.label, u.label, '') as label,
            coalesce(e.genres, u.genres, '') as genres,
            coalesce(u.popularity, e.popularity) as pop,
            coalesce(u.best_cover_url, p.cover_big, p.cover_medium) as cover,
            p.deezer_album_id,
            coalesce(extract(year from e.first_played_at)::int, e.musicdb_year) as first_yr,
            coalesce(extract(year from e.last_played_at)::int, e.musicdb_year) as last_yr
        from main_gold.mart_album_engagement e
        full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
        left join main_silver.stg_album_previews p on coalesce(e.canonical_album_key, u.canonical_album_key) = p.canonical_album_key
        where coalesce(e.in_musicdb, false)
           or coalesce(u.is_unheard_album, false)
           or (coalesce(e.total_plays, 0) >= 10 and p.has_previews)
    """).fetchall()

    # Compute play-weighted 2014–2026 UMAP centroid trajectory ("Taste Drift Comet")
    yr_rows = con.execute("""
        select listen_year, canonical_album_key, count(*) as plays
        from main_silver.int_listening_sessions
        where canonical_album_key is not null and listen_year >= 2014
        group by listen_year, canonical_album_key
    """).fetchall()
    con.close()

    yr_acc: dict[int, list[float]] = {}
    for lyr, ckey, plays in yr_rows:
        cinfo = towers["clap"].get(ckey)
        if not cinfo:
            continue
        w = float(plays)
        acc = yr_acc.setdefault(int(lyr), [0.0, 0.0, 0.0, 0.0])
        acc[0] += cinfo["umap_x"] * w
        acc[1] += cinfo["umap_y"] * w
        acc[2] += w
        acc[3] += 1.0
    yearly_centroids = [
        {
            "year": yr,
            "x": round(acc[0] / acc[2], 3),
            "y": round(acc[1] / acc[2], 3),
            "plays": int(acc[2]),
            "albums": int(acc[3]),
        }
        for yr, acc in sorted(yr_acc.items())
        if acc[2] > 0
    ]

    points = []
    for r in rows:
        k = r[0]
        cinfo = towers["clap"].get(k)
        if not cinfo and r[10] is None:
            continue
        points.append({
            "key": k,
            "artist": r[1],
            "album": r[2],
            "artist_norm": r[3],
            "year": int(r[4] or 0),
            "is_fav": bool(r[5]),
            "in_musicdb": bool(r[6]),
            "unheard": bool(r[7]),
            "plays": int(r[8] or 0),
            "seen_live": bool(r[9]),
            "concert_years": sorted(concert_years_map.get(r[3], [])),
            "first_year": int(r[18]) if r[18] else None,
            "last_year": int(r[19]) if r[19] else None,
            "energy": r[10],
            "valence": r[11],
            "acousticness": r[12],
            "label": r[13],
            "genres": r[14],
            "popularity": r[15],
            "cover_url": r[16],
            "deezer_album_id": r[17],
            "umap_x": round(cinfo["umap_x"], 3) if cinfo else None,
            "umap_y": round(cinfo["umap_y"], 3) if cinfo else None,
            "sonic_spread": round(cinfo["spread"], 3) if cinfo else None,
            "triage_status": triage.get(k),
        })
    return {"count": len(points), "points": points, "yearly_centroids": yearly_centroids}


@app.get("/api/neighbors")
def api_neighbors(key: str = Query(...), top_k: int = Query(10, ge=3, le=20)) -> dict:
    """Return 3-layer constellation connections for a selected Sonic Universe star:
      - clap:    Top nearest neighbors in 512-D mean-centered CLAP neural audio space
      - scene:   Connected albums via MusicBrainz / indie labels / ListenBrainz scene graph
      - session: Connected albums via 12-year Session Item2Vec listening flow
    """
    con = get_con()
    towers = get_towers()
    anorm = key.split("::", 1)[0] if "::" in key else ""

    # Lookup all universe album metadata keyed by canonical_album_key and by artist_norm
    meta_rows = con.execute("""
        select
            coalesce(e.canonical_album_key, u.canonical_album_key) as k,
            coalesce(e.artist, u.artist) as artist,
            coalesce(e.album, u.album) as album,
            coalesce(e.artist_norm, u.artist_norm) as artist_norm,
            coalesce(u.release_year, e.musicdb_year, 0) as yr,
            coalesce(u.is_unheard_album, false) as unheard,
            coalesce(e.is_favorite, false) as is_fav
        from main_gold.mart_album_engagement e
        full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
        where coalesce(e.in_musicdb, false) or coalesce(u.is_unheard_album, false)
    """).fetchall()

    by_key = {r[0]: r for r in meta_rows}
    by_artist: dict[str, list[tuple]] = {}
    for r in meta_rows:
        by_artist.setdefault(r[3], []).append(r)

    # 1. Layer A: 512-D CLAP nearest neighbors
    clap_nbrs: list[dict] = []
    if key in towers["clap"]:
        qv = towers["clap"][key]["vec"]
        scored = []
        for ok, info in towers["clap"].items():
            if ok == key or ok not in by_key:
                continue
            scored.append((float(np.dot(qv, info["vec"])), ok))
        scored.sort(reverse=True)
        for sc, ok in scored[:top_k]:
            m = by_key[ok]
            clap_nbrs.append({
                "key": ok, "artist": m[1], "album": m[2], "year": int(m[4] or 0),
                "unheard": bool(m[5]), "score": round(sc, 3), "layer": "clap",
                "reason": f"CLAP 512-D ({sc*100:.0f}%)",
            })

    # 2. Layer B: Scene Graph neighbors (direct edges or shared indie label)
    scene_nbrs: list[dict] = []
    seen_scene_keys: set[str] = {key}
    if anorm:
        edge_rows = con.execute("""
            select
                case when src_node = ? then dst_node else src_node end as other_art,
                edge_type,
                edge_weight
            from main_silver.dim_scene_graph_edges
            where (src_node = ? and dst_kind = 'artist')
               or (dst_node = ? and src_kind = 'artist')
            order by edge_weight desc
            limit 30
        """, [anorm, anorm, anorm]).fetchall()
        for other_art, etype, ew in edge_rows:
            cands = by_artist.get(other_art) or []
            # Pick best album for that artist (prefer CLAP-embedded / favorite / recent)
            cands_sorted = sorted(cands, key=lambda x: (x[0] in towers["clap"], bool(x[6]), int(x[4] or 0)), reverse=True)
            for m in cands_sorted[:1]:
                if m[0] in seen_scene_keys:
                    continue
                seen_scene_keys.add(m[0])
                scene_nbrs.append({
                    "key": m[0], "artist": m[1], "album": m[2], "year": int(m[4] or 0),
                    "unheard": bool(m[5]), "score": round(float(ew), 2), "layer": "scene",
                    "reason": etype.replace("_", " "),
                })
                if len(scene_nbrs) >= 8:
                    break
            if len(scene_nbrs) >= 8:
                break

    # 3. Layer C: 12-Year Session Item2Vec neighbors
    session_nbrs: list[dict] = []
    seen_sess_keys: set[str] = {key}
    if anorm and anorm in towers["i2v"]:
        qv = towers["i2v"][anorm]
        art_sims = sorted(
            ((float(np.dot(qv, ov)), oa) for oa, ov in towers["i2v"].items() if oa != anorm and oa in by_artist),
            reverse=True,
        )
        for sc, oa in art_sims[:12]:
            cands_sorted = sorted(by_artist[oa], key=lambda x: (x[0] in towers["clap"], bool(x[6]), int(x[4] or 0)), reverse=True)
            for m in cands_sorted[:1]:
                if m[0] in seen_sess_keys:
                    continue
                seen_sess_keys.add(m[0])
                session_nbrs.append({
                    "key": m[0], "artist": m[1], "album": m[2], "year": int(m[4] or 0),
                    "unheard": bool(m[5]), "score": round(sc, 3), "layer": "session",
                    "reason": f"Session flow ({sc*100:.0f}%)",
                })
                if len(session_nbrs) >= 8:
                    break
            if len(session_nbrs) >= 8:
                break

    con.close()
    return {"key": key, "clap": clap_nbrs, "scene": scene_nbrs, "session": session_nbrs}


@app.get("/api/scene-graph")
def api_scene_graph(artist: str = Query("Foxing")) -> dict:
    """Return Playable Scenealogy graph: studio producers, band members, indie labels,
    scene peers, and 12-year Session Item2Vec neighbors with playable album metadata per node."""
    con = get_con()
    towers = get_towers()
    triage = get_triage_map()
    qnorm = ranker.norm_text(artist)

    # 1. Fetch direct edges touching qnorm (supports artist, producer, OR label center!)
    raw_edges = con.execute("""
        select src_node, src_label, src_kind, dst_node, dst_label, dst_kind, edge_type, edge_weight
        from main_silver.dim_scene_graph_edges
        where src_node = ? or dst_node = ?
        order by edge_weight desc
        limit 90
    """, [qnorm, qnorm]).fetchall()

    # Also add shared indie-label links from MusicDB + Unheard Catalog for the center artist
    lbl_rows = con.execute("""
        with my_labels as (
            select distinct lower(trim(label)) as lnorm, label
            from (
                select artist_norm, label from main_silver.stg_musicdb_albums where artist_norm = ?
                union all
                select artist_norm, label from main_gold.mart_unheard_candidates where artist_norm = ?
            )
            where label is not null and trim(label) != ''
        )
        select lnorm, any_value(label) as label from my_labels group by lnorm limit 6
    """, [qnorm, qnorm]).fetchall()
    major_skip = ("columbia", "universal", "sony", "warner", "atlantic", "interscope", "republic", "island", "capitol", "rca", "epic")
    label_edges = []
    for lnorm, lname in lbl_rows:
        if any(m in lnorm for m in major_skip):
            continue
        label_edges.append((qnorm, artist, "artist", lnorm, lname, "label", "released_on", 2.2))

    # If center itself IS a label, find artists on that label!
    center_kind = "artist"
    center_label = artist
    for e in raw_edges:
        if e[0] == qnorm:
            center_kind = e[2]
            center_label = e[1] or artist
            break
        if e[3] == qnorm:
            center_kind = e[5]
            center_label = e[4] or artist
            break

    def classify_lens(etype: str, okind: str) -> str:
        if okind == "producer" or etype in ("produced_by", "engineered_by", "producer"):
            return "producer"
        if okind == "label" or etype in ("released_on", "label"):
            return "label"
        if etype in ("member of band", "side_project_band", "subgroup", "collaboration"):
            return "member"
        return "peer"

    # Normalize edges so `other` is always the neighbor relative to qnorm
    formatted_edges = []
    neighbor_norms: set[str] = {qnorm}
    seen_edge_keys: set[tuple[str, str, str]] = set()
    for src, slbl, skind, dst, dlbl, dkind, etype, weight in list(raw_edges) + label_edges:
        if src == qnorm:
            onorm, olbl, okind = dst, dlbl, dkind
        else:
            onorm, olbl, okind = src, slbl, skind
        if not onorm or onorm == qnorm:
            continue
        lens = classify_lens(etype, okind)
        ek = (onorm, okind, lens)
        if ek in seen_edge_keys:
            continue
        seen_edge_keys.add(ek)
        neighbor_norms.add(onorm)
        formatted_edges.append({
            "src": center_label,
            "src_norm": qnorm,
            "dst": olbl or onorm,
            "dst_norm": onorm,
            "dst_kind": okind,
            "type": etype,
            "lens": lens,
            "weight": round(float(weight or 1.0), 2),
        })

    # 2. Session Item2Vec nearest neighbors (for artist centers)
    i2v_nbrs = []
    if center_kind == "artist" and qnorm in towers["i2v"]:
        qv = towers["i2v"][qnorm]
        sims = []
        for other, ov in towers["i2v"].items():
            if other != qnorm:
                sims.append((float(np.dot(qv, ov)), other))
        sims.sort(reverse=True)
        for sc, other in sims[:10]:
            neighbor_norms.add(other)
            i2v_nbrs.append({"artist_norm": other, "cosine": round(sc, 3)})

    # 3. Hydrate plays, seen_live, is_unheard, and playable albums for every node in the neighborhood!
    norm_list = list(neighbor_norms)
    ph = ",".join("?" for _ in norm_list)

    artist_stats: dict[str, tuple[str, int, bool]] = {}
    for r in con.execute(
        f"select artist_norm, artist, total_plays, seen_live from main_gold.mart_concerts_crossover where artist_norm in ({ph})",
        norm_list,
    ).fetchall():
        artist_stats[r[0]] = (r[1], int(r[2] or 0), bool(r[3]))

    # Hydrate Item2Vec names/plays
    for n in i2v_nbrs:
        st = artist_stats.get(n["artist_norm"])
        n["artist"] = st[0] if st else n["artist_norm"]
        n["plays"] = st[1] if st else 0
        n["seen_live"] = st[2] if st else False

    # Pull playable albums (unheard + heard) for every artist in `norm_list`
    albums_by_artist: dict[str, list[dict]] = {}
    alb_rows = con.execute(
        f"""
        select
            coalesce(u.canonical_album_key, e.canonical_album_key) as k,
            coalesce(u.artist_norm, e.artist_norm) as anorm,
            coalesce(u.artist, e.artist) as artist,
            coalesce(u.album, e.album) as album,
            coalesce(u.release_year, e.musicdb_year, 0) as yr,
            coalesce(e.total_plays, 0) as plays,
            coalesce(u.is_unheard_album, false) as unheard,
            coalesce(u.best_cover_url, p.cover_big, p.cover_medium) as cover,
            p.deezer_album_id,
            coalesce(u.spotify_url, '') as sp_url,
            coalesce(u.label, e.label, '') as label
        from main_gold.mart_unheard_candidates u
        full outer join main_gold.mart_album_engagement e on u.canonical_album_key = e.canonical_album_key
        left join main_silver.stg_album_previews p on coalesce(u.canonical_album_key, e.canonical_album_key) = p.canonical_album_key
        where coalesce(u.artist_norm, e.artist_norm) in ({ph})
          and (coalesce(u.is_unheard_album, false) or coalesce(e.in_musicdb, false) or coalesce(e.total_plays, 0) >= 15)
        order by coalesce(u.is_unheard_album, false) desc, (p.deezer_album_id is not null) desc, coalesce(e.total_plays, 0) desc, coalesce(u.release_year, 0) desc
        """,
        norm_list,
    ).fetchall()

    for r in alb_rows:
        lst = albums_by_artist.setdefault(r[1], [])
        if len(lst) < 5:
            lst.append({
                "key": r[0],
                "canonical_album_key": r[0],
                "artist": r[2],
                "album": r[3],
                "year": int(r[4] or 0),
                "plays": int(r[5] or 0),
                "unheard": bool(r[6]),
                "cover_url": r[7],
                "deezer_album_id": r[8],
                "spotify_url": r[9],
                "label": r[10],
                "triage_status": triage.get(r[0]),
            })

    # Attach plays/unheard status onto edges and build `nodes_meta`
    nodes_meta: dict[str, dict] = {}
    center_st = artist_stats.get(qnorm)
    nodes_meta[qnorm] = {
        "norm": qnorm,
        "name": (center_st[0] if center_st else center_label),
        "kind": center_kind,
        "plays": center_st[1] if center_st else 0,
        "seen_live": center_st[2] if center_st else False,
        "is_unheard": (center_kind == "artist" and (not center_st or center_st[1] == 0)),
        "albums": albums_by_artist.get(qnorm, []),
    }

    for e in formatted_edges:
        dn = e["dst_norm"]
        st = artist_stats.get(dn)
        plays = st[1] if st else 0
        seen = st[2] if st else False
        is_unheard = (e["dst_kind"] == "artist" and plays == 0)
        e["dst_plays"] = plays
        e["dst_seen_live"] = seen
        e["dst_is_unheard"] = is_unheard
        if dn not in nodes_meta:
            nodes_meta[dn] = {
                "norm": dn,
                "name": st[0] if st else e["dst"],
                "kind": e["dst_kind"],
                "plays": plays,
                "seen_live": seen,
                "is_unheard": is_unheard,
                "albums": albums_by_artist.get(dn, []),
            }

    for n in i2v_nbrs:
        dn = n["artist_norm"]
        if dn not in nodes_meta:
            nodes_meta[dn] = {
                "norm": dn,
                "name": n["artist"],
                "kind": "artist",
                "plays": n["plays"],
                "seen_live": n["seen_live"],
                "is_unheard": n["plays"] == 0,
                "albums": albums_by_artist.get(dn, []),
            }

    # For producer nodes, attach albums by artists connected to that producer!
    prod_norms = [k for k, v in nodes_meta.items() if v["kind"] == "producer"]
    if prod_norms:
        pph = ",".join("?" for _ in prod_norms)
        p_links = con.execute(
            f"""
            select dst_node as pnorm, src_node as anorm
            from main_silver.dim_scene_graph_edges
            where dst_node in ({pph}) and dst_kind = 'producer'
            """,
            prod_norms,
        ).fetchall()
        for pn, an in p_links:
            if an in albums_by_artist:
                for alb in albums_by_artist[an][:2]:
                    if len(nodes_meta[pn]["albums"]) < 6 and alb["key"] not in {x["key"] for x in nodes_meta[pn]["albums"]}:
                        nodes_meta[pn]["albums"].append(alb)

    # Top studio producers across the whole lake (quick-jump discovery pills!)
    top_producers = [
        {"norm": r[0], "name": r[1], "artist_count": int(r[2])}
        for r in con.execute("""
            select dst_node, any_value(dst_label) as name, count(distinct src_node) as n
            from main_silver.dim_scene_graph_edges
            where dst_kind = 'producer'
            group by dst_node
            order by n desc
            limit 12
        """).fetchall()
    ]

    con.close()
    return {
        "artist_norm": qnorm,
        "center": nodes_meta[qnorm],
        "edges": formatted_edges,
        "session_neighbors": i2v_nbrs,
        "nodes_meta": nodes_meta,
        "top_producers": top_producers,
    }


@app.get("/api/listening-lab")
def api_listening_lab() -> dict:
    """12-Year Listening Lab analytics: Taste Drift, Archetypes, Forgotten Obsessions, Live Wishlist."""
    con = get_con()
    drift = [
        {
            "year": r[0], "plays": r[1], "sessions": r[2], "artists": r[3],
            "albums": r[4], "new_artists": r[5], "discovery_pct": r[6], "tracks_per_session": r[7],
        }
        for r in con.execute("select * from main_gold.mart_taste_drift order by listen_year").fetchall()
    ]
    forgotten = [
        {
            "key": r[0], "artist": r[1], "album": r[2], "plays": r[3],
            "tracks": r[4], "active_months": r[5], "last_played": str(r[6])[:10],
            "in_musicdb": bool(r[7]), "musicdb_year": r[8],
            "deezer_album_id": r[9], "cover_url": r[10],
        }
        for r in con.execute("""
            select f.canonical_album_key, f.artist, f.album, f.total_plays, f.unique_tracks_played,
                   f.active_months, f.last_played_at, f.in_musicdb, f.musicdb_year,
                   p.deezer_album_id, coalesce(p.cover_big, p.cover_medium) as cover_url
            from main_gold.mart_forgotten_obsessions f
            left join main_silver.stg_album_previews p on f.canonical_album_key = p.canonical_album_key
            order by f.total_plays desc
            limit 40
        """).fetchall()
    ]
    lifespan_map: dict[str, tuple[bool, str, str]] = {}
    ls_pq = ROOT / "data" / "bronze" / "raw_artist_lifespans.parquet"
    if ls_pq.exists():
        for lr in con.execute(f"select artist_norm, ended, end_date, artist_type from read_parquet('{ls_pq}')").fetchall():
            lifespan_map[lr[0]] = (bool(lr[1]), lr[2] or "", lr[3] or "")

    wishlist = [
        {
            "artist": r[0],
            "artist_norm": r[1],
            "plays": r[2],
            "albums": r[3],
            "musicdb_favs": r[4],
            "span": f"{r[5]}–{r[6]}",
            "ended": lifespan_map.get(r[1], (False, "", ""))[0],
            "end_date": lifespan_map.get(r[1], (False, "", ""))[1],
            "artist_type": lifespan_map.get(r[1], (False, "", ""))[2],
        }
        for r in con.execute("""
            select artist, artist_norm, total_plays, albums_played, musicdb_favorites, first_year, last_year
            from main_gold.mart_concerts_crossover
            where not seen_live and total_plays > 0
            order by total_plays desc
            limit 60
        """).fetchall()
    ]
    archetypes = [
        {"archetype": r[0], "count": r[1]}
        for r in con.execute("""
            select obsession_archetype, count(*) as n
            from main_gold.mart_album_engagement
            where total_plays >= 20
            group by obsession_archetype
            order by n desc
        """).fetchall()
    ]
    con.close()
    return {
        "drift": drift,
        "forgotten": forgotten,
        "forgotten_playlist": {
            "url": state_store.get_kv("forgotten_playlist_url"),
            "updated_at": state_store.get_kv("forgotten_playlist_updated_at"),
        },
        "live_wishlist": wishlist,
        "archetypes": archetypes,
    }


@app.post("/api/triage")
def api_triage(req: TriageReq) -> dict:
    """Closed-loop write-back to isolated durable SQLite store (`data/user_state.sqlite` + JSON backup)."""
    state_store.set_triage(req.canonical_album_key, req.status, req.artist, req.album)
    return {"ok": True, "canonical_album_key": req.canonical_album_key, "status": req.status}


@app.get("/api/queue")
def api_queue() -> dict:
    triage_rows = state_store.get_triage_rows(statuses=("queued", "staged_musicdb"))
    if not triage_rows:
        return {"queued": [], "staged_musicdb": []}

    keys = [r["canonical_album_key"] for r in triage_rows]
    ph = ",".join("?" for _ in keys)
    con = get_con()
    meta_map = {
        r[0]: r
        for r in con.execute(
            f"""
            select
                coalesce(u.canonical_album_key, e.canonical_album_key) as k,
                coalesce(u.artist, e.artist) as artist,
                coalesce(u.album, e.album) as album,
                u.spotify_album_id,
                coalesce(u.release_year, e.musicdb_year) as yr,
                u.best_cover_url
            from main_gold.mart_unheard_candidates u
            full outer join main_gold.mart_album_engagement e
                on u.canonical_album_key = e.canonical_album_key
            where coalesce(u.canonical_album_key, e.canonical_album_key) in ({ph})
            """,
            keys,
        ).fetchall()
    }
    lr_pq = ROOT / "data" / "bronze" / "raw_label_radar.parquet"
    if lr_pq.exists():
        missing_keys = [k for k in keys if k not in meta_map]
        if missing_keys:
            mph = ",".join("?" for _ in missing_keys)
            for r in con.execute(
                f"""
                select canonical_album_key, artist, album, spotify_album_id, release_year, cover_url
                from read_parquet('{lr_pq}')
                where canonical_album_key in ({mph})
                """,
                missing_keys,
            ).fetchall():
                meta_map[r[0]] = r
    con.close()

    queued, staged = [], []
    for t in triage_rows:
        k = t["canonical_album_key"]
        m = meta_map.get(k)
        item = {
            "key": k,
            "artist": t["artist"] or (m[1] if m else ""),
            "album": t["album"] or (m[2] if m else ""),
            "spotify_id": m[3] if m else None,
            "year": m[4] if m else None,
            "cover_url": m[5] if m else None,
        }
        if t["status"] == "queued":
            queued.append(item)
        elif t["status"] == "staged_musicdb":
            staged.append(item)
    return {
        "queued": queued,
        "staged_musicdb": staged,
        "target_playlist": {
            "id": state_store.get_kv("need_to_listen_playlist_id"),
            "name": state_store.get_kv("need_to_listen_playlist_name") or "Need to listen",
            "url": state_store.get_kv("need_to_listen_playlist_url"),
        },
    }


@app.post("/api/spotify/push-crate")
def api_push_crate(req: PushCrateReq) -> dict:
    """Append queued full albums to your existing pinned Spotify playlist (e.g. `Need to listen`)
    with duplicate-track protection, or create a new private playlist when `append_existing=False`."""
    q_data = api_queue()
    q = q_data["queued"]
    if not q:
        raise HTTPException(status_code=400, detail="No albums queued for Spotify playlist")

    pipelines_dir = str(ROOT / "pipelines")
    if pipelines_dir not in sys.path:
        sys.path.insert(0, pipelines_dir)
    import refresh_forgotten_playlist as rfp  # noqa: E402

    try:
        sp = rfp.SpotifyUserAPI()
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc

    uris: list[str] = []
    chosen: list[str] = []
    resolved_keys: list[str] = []
    for item in q:
        sp_tracks = sp.find_album_tracks(item["artist"], item["album"], item.get("spotify_id"))
        if not sp_tracks:
            continue
        picks = sp_tracks if req.full_albums else sp_tracks[: req.tracks_per_album]
        resolved_keys.append(item["key"])
        for t in picks:
            uris.append(t["uri"])
            chosen.append(f"{item['artist']} — {t['name']}")

    if req.dry_run or not uris:
        return {"dry_run": True, "tracks": chosen, "spotify_url": None, "album_count": len(resolved_keys)}

    target_id = req.target_playlist_id or (state_store.get_kv("need_to_listen_playlist_id") if req.append_existing else None)
    target_url = (
        f"https://open.spotify.com/playlist/{req.target_playlist_id}"
        if req.target_playlist_id
        else (state_store.get_kv("need_to_listen_playlist_url") if req.append_existing else None)
    )

    # Deduplicate against tracks already on the target playlist so re-pushing never duplicates!
    skipped_dupes = 0
    if target_id:
        existing_uris: set[str] = set()
        offset = 0
        while True:
            page = sp.req("GET", f"playlists/{target_id}/tracks", params={"fields": "items(track(uri)),next", "limit": 100, "offset": offset})
            for row in page.get("items") or []:
                u = (row.get("track") or {}).get("uri")
                if u:
                    existing_uris.add(u)
            if not page.get("next"):
                break
            offset += 100
        dedup_uris = [u for u in uris if u not in existing_uris]
        skipped_dupes = len(uris) - len(dedup_uris)
        for i in range(0, len(dedup_uris), 100):
            sp.req("POST", f"playlists/{target_id}/tracks", payload={"uris": dedup_uris[i : i + 100]})
        pl_id = target_id
        sp_url = target_url or f"https://open.spotify.com/playlist/{pl_id}"
        appended = True
        added_tracks = len(dedup_uris)
    else:
        me = sp.req("GET", "me")
        pl = sp.req(
            "POST",
            f"users/{me['id']}/playlists",
            payload={"name": req.playlist_name, "public": False, "description": "Full albums curated via Sonic Lake"},
        )
        pl_id = pl["id"]
        sp_url = (pl.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/playlist/{pl_id}"
        for i in range(0, len(uris), 100):
            sp.req("POST", f"playlists/{pl_id}/tracks", payload={"uris": uris[i : i + 100]})
        appended = False
        added_tracks = len(uris)

    if req.clear_queue_after:
        for k in resolved_keys:
            # Mark permanently as sent_to_spotify (not dismissed!) so it leaves the active
            # queue AND never resurfaces in Discover / New Releases / Missed-by-Favs.
            state_store.set_triage(k, "sent_to_spotify")

    state_store.log_playlist_run(f"crate_{int(time.time())}", req.playlist_name, sp_url, len(resolved_keys))
    return {
        "dry_run": False,
        "appended": appended,
        "tracks_added": added_tracks,
        "skipped_dupes": skipped_dupes,
        "tracks": chosen,
        "spotify_url": sp_url,
        "album_count": len(resolved_keys),
    }


@app.post("/api/spotify/forgotten-playlist")
def api_forgotten_playlist(req: ForgottenPlaylistReq) -> dict:
    """Create or refresh Sonic Lake's auto-rotating Forgotten Obsessions Spotify playlist (CLAP-sequenced)."""
    pipelines_dir = str(ROOT / "pipelines")
    if pipelines_dir not in sys.path:
        sys.path.insert(0, pipelines_dir)
    import refresh_forgotten_playlist  # noqa: E402

    try:
        return refresh_forgotten_playlist.run_forgotten_playlist(
            mode=req.mode,
            album_count=max(2, min(15, req.album_count)),
            full_albums=req.full_albums,
            tracks_per_album=req.tracks_per_album,
            clap_sequence=req.clap_sequence,
            update_in_place=req.update_in_place,
            smart_skip_unchanged=req.smart_skip_unchanged,
            playlist_name=req.playlist_name,
            dry_run=req.dry_run,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@app.get("/api/label-radar")
def api_label_radar(
    unheard_only: bool = Query(True),
    known_artists_only: bool = Query(False),
    source: str = Query("all"),  # 'all' | 'artist' | 'label'
    label: str | None = Query(None),
    limit: int = Query(100, ge=1, le=250),
) -> dict:
    """New Releases Radar: studio album drops from your favorite artists + 28 watched indie labels."""
    lr_pq = ROOT / "data" / "bronze" / "raw_label_radar.parquet"
    if not lr_pq.exists():
        return {
            "count": 0, "total": 0, "unheard_count": 0, "known_artist_count": 0,
            "artist_count": 0, "label_count": 0,
            "labels": [], "updated_at": None, "items": [],
        }
    triage = get_triage_map()
    con = get_con()
    cols = {r[0] for r in con.execute(f"describe select * from read_parquet('{lr_pq}')").fetchall()}
    src_expr = "source_kind" if "source_kind" in cols else "'label' as source_kind"
    rows = con.execute(
        f"""
        select canonical_album_key, artist, album, watched_label, spotify_label,
               label_musicdb_count, release_date, release_year, total_tracks, popularity,
               spotify_album_id, spotify_url, cover_url, deezer_album_id,
               is_unheard, in_musicdb, album_plays, artist_plays, crawled_at, {src_expr}
        from read_parquet('{lr_pq}')
        order by release_date desc, artist_plays desc, popularity desc
        """
    ).fetchall()
    con.close()

    label_counts: dict[str, int] = {}
    updated_at = rows[0][18] if rows else None
    unheard_total = 0
    known_art_total = 0
    artist_feed_total = 0
    label_feed_total = 0
    items: list[dict] = []

    for r in rows:
        key = r[0]
        st = triage.get(key)
        if st in ("dismissed", "queued", "sent_to_spotify"):
            continue
        is_unheard = bool(r[14]) and st != "heard"
        art_plays = int(r[17] or 0)
        skind = r[19] or "label"
        if is_unheard:
            unheard_total += 1
            if art_plays > 0:
                known_art_total += 1
        if not unheard_only or is_unheard:
            if skind in ("artist", "both"):
                artist_feed_total += 1
            if skind in ("label", "both"):
                label_feed_total += 1

        wlbl = r[3] or r[4] or ""
        if unheard_only and not is_unheard:
            continue
        if known_artists_only and art_plays <= 0:
            continue
        if source == "artist" and skind not in ("artist", "both"):
            continue
        if source == "label" and skind not in ("label", "both"):
            continue
        if wlbl and (skind in ("label", "both")):
            label_counts[wlbl] = label_counts.get(wlbl, 0) + 1
        if label and wlbl.lower() != label.lower():
            continue
        if len(items) < limit:
            items.append({
                "canonical_album_key": key,
                "artist": r[1],
                "album": r[2],
                "source_kind": skind,
                "watched_label": wlbl,
                "spotify_label": r[4],
                "label_musicdb_count": int(r[5] or 0),
                "release_date": r[6],
                "release_year": int(r[7] or 0),
                "total_tracks": int(r[8] or 0),
                "popularity": int(r[9] or 0),
                "spotify_album_id": r[10],
                "spotify_url": r[11],
                "cover_url": r[12],
                "deezer_album_id": int(r[13]) if r[13] else None,
                "is_unheard": is_unheard,
                "in_musicdb": bool(r[15]),
                "album_plays": int(r[16] or 0),
                "artist_plays": art_plays,
                "triage_status": st,
            })

    labels_sorted = [
        {"name": k, "count": v}
        for k, v in sorted(label_counts.items(), key=lambda x: (-x[1], x[0]))
    ]
    return {
        "count": len(items),
        "total": len(rows),
        "unheard_count": unheard_total,
        "known_artist_count": known_art_total,
        "artist_count": artist_feed_total,
        "label_count": label_feed_total,
        "labels": labels_sorted,
        "updated_at": updated_at,
        "items": items,
    }


@app.post("/api/label-radar/refresh")
def api_label_radar_refresh(lookback_days: int = Query(180, ge=30, le=365)) -> dict:
    """Re-scan your favorite indie labels for brand-new studio album drops."""
    pipelines_dir = str(ROOT / "pipelines")
    if pipelines_dir not in sys.path:
        sys.path.insert(0, pipelines_dir)
    import crawl_label_radar  # noqa: E402

    try:
        rows = crawl_label_radar.crawl_label_radar(lookback_days=lookback_days)
        return {"ok": True, "count": len(rows), "unheard_count": sum(1 for r in rows if r["is_unheard"])}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Label radar refresh failed: {exc}") from exc


@app.post("/api/concerts/rsvp")
def api_concert_rsvp(req: ConcertRsvpReq) -> dict:
    """Persist user RSVP status (ticket / interested / cant_go / hidden / clear) for a concert."""
    state_store.set_concert_rsvp(
        show_id=req.show_id,
        status=req.status,
        artist=req.artist,
        venue=req.venue,
        event_date=req.event_date,
    )
    return {"ok": True, "show_id": req.show_id, "status": req.status}


@app.get("/api/copenhagen-tours")
def api_copenhagen_tours(
    venue: str | None = Query(None),
    include_all: bool = Query(False),
) -> dict:
    """Upcoming Copenhagen concerts across 48 venues, enriched with RSVP state,
    Google Calendar evening/all-day conflicts, and same-night show clashes."""
    matches_pq = ROOT / "data" / "bronze" / "raw_copenhagen_matches.parquet"
    events_pq = ROOT / "data" / "bronze" / "raw_copenhagen_events.parquet"
    gcal_pq = ROOT / "data" / "bronze" / "raw_gcal_events.parquet"
    if not matches_pq.exists() and not events_pq.exists():
        return {
            "matched_count": 0, "all_count": 0, "wishlist_count": 0,
            "ticket_count": 0, "interested_count": 0, "clash_days": 0,
            "venues": [], "updated_at": None, "calendar_synced_at": None,
            "matches": [], "all_events": [],
        }

    rsvp_map = state_store.get_concert_rsvp_map()
    con = get_con()

    # Load Google Calendar day-slots (Personal + Family)
    gcal_by_date: dict[str, list[dict]] = {}
    calendar_synced_at = None
    if gcal_pq.exists():
        grows = con.execute(
            f"""
            select event_date, calendar, title, title_norm, location, all_day,
                   start_time, end_time, evening_conflict, synced_at
            from read_parquet('{gcal_pq}')
            """
        ).fetchall()
        if grows:
            calendar_synced_at = grows[0][9]
        for gr in grows:
            gcal_by_date.setdefault(gr[0], []).append({
                "calendar": gr[1],
                "title": gr[2],
                "title_norm": gr[3] or "",
                "location": gr[4] or "",
                "all_day": bool(gr[5]),
                "start_time": gr[6] or "",
                "end_time": gr[7] or "",
                "evening_conflict": bool(gr[8]),
            })

    NON_BLOCKING_ALLDAY_RE = re.compile(
        r"\b(geburtstag|birthday|b-?day|fødselsdag|grundlovsdag|holiday|feiertag|helligdag|"
        r"anniversary|jahrestag|mors dag|fars dag|valentine|halloween|juleaften|nytår|påske|pinse)\b",
        re.I,
    )

    def _calendar_info(ev_date: str, artist_norm: str) -> tuple[str, list[dict], list[dict], dict | None]:
        if not gcal_pq.exists() or not ev_date:
            return "unknown", [], [], None
        slots = [s for s in gcal_by_date.get(ev_date, []) if s["evening_conflict"]]
        if not slots:
            return "free", [], [], None
        on_cal = None
        conflicts: list[dict] = []
        notes: list[dict] = []
        for s in slots:
            tn = s["title_norm"]
            if artist_norm and len(artist_norm) >= 3 and (artist_norm == tn or f" {artist_norm} " in f" {tn} "):
                on_cal = s
            elif s["all_day"] and NON_BLOCKING_ALLDAY_RE.search(s["title"]):
                # Birthdays / public holidays are FYI notes, NEVER concert blockers!
                notes.append(s)
            else:
                conflicts.append(s)
        if on_cal and not conflicts:
            return "on_calendar", [], notes, on_cal
        if on_cal and conflicts:
            return "on_calendar_with_conflict", conflicts, notes, on_cal
        if conflicts:
            return "conflict", conflicts, notes, None
        return "free", [], notes, None

    matches: list[dict] = []
    updated_at = None
    if matches_pq.exists():
        mrows = con.execute(
            f"""
            select show_id, venue, venue_group, event_date, event_time, title, subtitle,
                   ticket_status, image_url, event_url, ticket_url, matched_artist,
                   artist_norm, match_tier, priority, plays, seen_live,
                   times_seen_live, musicdb_albums, musicdb_favs, is_unheard_rec, crawled_at
            from read_parquet('{matches_pq}')
            """
        ).fetchall()
        if mrows:
            updated_at = mrows[0][21]
        for r in mrows:
            if venue and r[2].lower() != venue.lower() and r[1].lower() != venue.lower():
                continue
            sid = r[0]
            ev_date = r[3] or ""
            anorm = r[12] or ""
            cal_status, cal_conflicts, cal_notes, cal_match = _calendar_info(ev_date, anorm)
            matches.append({
                "show_id": sid,
                "venue": r[1],
                "venue_group": r[2],
                "event_date": ev_date,
                "event_time": r[4] or "",
                "title": r[5],
                "subtitle": r[6] or "",
                "ticket_status": r[7] or "",
                "image_url": r[8] or "",
                "event_url": r[9],
                "ticket_url": r[10] or r[9],
                "matched_artist": r[11],
                "artist_norm": anorm,
                "match_tier": r[13],
                "priority": int(r[14] or 3),
                "plays": int(r[15] or 0),
                "seen_live": bool(r[16]),
                "times_seen_live": int(r[17] or 0),
                "musicdb_albums": int(r[18] or 0),
                "musicdb_favs": int(r[19] or 0),
                "is_unheard_rec": bool(r[20]),
                "rsvp_status": rsvp_map.get(sid),
                "calendar_status": cal_status,
                "calendar_conflicts": cal_conflicts,
                "calendar_notes": cal_notes,
                "calendar_match": cal_match,
                "same_night_clashes": [],
            })

    # Compute same-night clashes across non-hidden matched shows at DIFFERENT venues
    # (Two matched artists at the SAME venue on the same night are a double-bill bonus, not a clash!)
    by_date: dict[str, list[dict]] = {}
    for m in matches:
        if m["event_date"] and m["rsvp_status"] != "hidden":
            by_date.setdefault(m["event_date"], []).append(m)
    clash_days = 0
    for d, group in by_date.items():
        distinct_venues = {x["venue"] for x in group}
        if len(distinct_venues) > 1:
            clash_days += 1
            for m in group:
                m["same_night_clashes"] = [
                    {
                        "show_id": o["show_id"],
                        "matched_artist": o["matched_artist"],
                        "venue": o["venue"],
                        "rsvp_status": o["rsvp_status"],
                        "on_calendar": o["calendar_status"] in ("on_calendar", "on_calendar_with_conflict"),
                    }
                    for o in group
                    if o["show_id"] != m["show_id"] and o["venue"] != m["venue"]
                ]

    all_events: list[dict] = []
    all_count = 0
    venue_counts: dict[str, int] = {}
    if events_pq.exists():
        erows = con.execute(
            f"""
            select venue, venue_group, event_date, event_time, title, subtitle, genre,
                   ticket_status, image_url, event_url, ticket_url, crawled_at
            from read_parquet('{events_pq}')
            """
        ).fetchall()
        all_count = len(erows)
        if not updated_at and erows:
            updated_at = erows[0][11]
        for r in erows:
            vg = r[1] or r[0]
            venue_counts[vg] = venue_counts.get(vg, 0) + 1
            if include_all:
                if venue and vg.lower() != venue.lower() and (r[0] or "").lower() != venue.lower():
                    continue
                ev_date = r[2] or ""
                cal_status, cal_conflicts, cal_notes, _ = _calendar_info(ev_date, "")
                all_events.append({
                    "venue": r[0],
                    "venue_group": vg,
                    "event_date": ev_date,
                    "event_time": r[3] or "",
                    "title": r[4],
                    "subtitle": r[5] or "",
                    "genre": r[6] or "",
                    "ticket_status": r[7] or "",
                    "image_url": r[8] or "",
                    "event_url": r[9],
                    "ticket_url": r[10] or r[9],
                    "calendar_status": cal_status,
                    "calendar_conflicts": cal_conflicts,
                    "calendar_notes": cal_notes,
                })
    con.close()

    venues = [{"name": k, "count": v} for k, v in sorted(venue_counts.items(), key=lambda x: (-x[1], x[0]))]
    active_matches = [m for m in matches if m["rsvp_status"] != "hidden"]
    wishlist_count = sum(1 for m in active_matches if m["match_tier"] == "wishlist")
    ticket_count = sum(1 for m in active_matches if m["rsvp_status"] == "ticket" or m["calendar_status"] in ("on_calendar", "on_calendar_with_conflict"))
    interested_count = sum(1 for m in active_matches if m["rsvp_status"] == "interested")
    return {
        "matched_count": len(active_matches),
        "total_matched": len(matches),
        "all_count": all_count,
        "wishlist_count": wishlist_count,
        "ticket_count": ticket_count,
        "interested_count": interested_count,
        "clash_days": clash_days,
        "venues": venues,
        "updated_at": updated_at,
        "calendar_synced_at": calendar_synced_at,
        "matches": matches,
        "all_events": all_events[:400] if include_all else [],
    }


@app.post("/api/copenhagen-tours/refresh")
def api_copenhagen_tours_refresh() -> dict:
    """Re-scan Copenhagen's 7 indie venue calendars for upcoming shows."""
    pipelines_dir = str(ROOT / "pipelines")
    if pipelines_dir not in sys.path:
        sys.path.insert(0, pipelines_dir)
    import crawl_copenhagen_tours  # noqa: E402

    try:
        events, matches = crawl_copenhagen_tours.crawl_copenhagen_tours()
        return {"ok": True, "all_count": len(events), "matched_count": len(matches)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Copenhagen tours refresh failed: {exc}") from exc


# -------------------- Spotify Full-Album Cockpit (v2.0) --------------------

_GERMAN_MONTHS = [
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]


def _get_spotify_user():
    pipelines_dir = str(ROOT / "pipelines")
    if pipelines_dir not in sys.path:
        sys.path.insert(0, pipelines_dir)
    import refresh_forgotten_playlist as rfp  # noqa: E402

    try:
        return rfp.SpotifyUserAPI()
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


def _append_album_tracks_dedup(sp, playlist_id: str, uris: list[str]) -> tuple[int, int]:
    """Append track URIs to `playlist_id`, skipping tracks already present."""
    existing: set[str] = set()
    offset = 0
    while True:
        page = sp.req(
            "GET",
            f"playlists/{playlist_id}/tracks",
            params={"fields": "items(track(uri)),next", "limit": 100, "offset": offset},
        )
        for row in page.get("items") or []:
            u = (row.get("track") or {}).get("uri")
            if u:
                existing.add(u)
        if not page.get("next"):
            break
        offset += 100
    dedup = [u for u in uris if u not in existing]
    for i in range(0, len(dedup), 100):
        sp.req("POST", f"playlists/{playlist_id}/tracks", payload={"uris": dedup[i : i + 100]})
    return len(dedup), len(uris) - len(dedup)


@app.get("/api/spotify/playlists")
def api_spotify_playlists(refresh: bool = Query(False)) -> dict:
    """List owned Spotify playlists and smart-pin Current Month, Need to listen, and Best of <year>."""
    global _PLAYLISTS_CACHE
    now = time.time()
    if not refresh and _PLAYLISTS_CACHE and _PLAYLISTS_CACHE[0] > now:
        return _PLAYLISTS_CACHE[1]

    sp = _get_spotify_user()
    me = sp.req("GET", "me")
    uid = me["id"]

    owned: list[dict] = []
    offset = 0
    while offset < 150:
        page = sp.req("GET", "me/playlists", params={"limit": 50, "offset": offset})
        items = page.get("items") or []
        for p in items:
            if not p or (p.get("owner") or {}).get("id") != uid:
                continue
            owned.append({
                "id": p["id"],
                "name": p["name"],
                "tracks_total": int((p.get("tracks") or {}).get("total") or 0),
                "url": (p.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/playlist/{p['id']}",
                "public": bool(p.get("public")),
            })
        if not page.get("next") or len(items) < 50:
            break
        offset += 50

    today = datetime.date.today()
    cur_yr = today.year
    cur_mon_de = _GERMAN_MONTHS[today.month - 1]
    next_month_date = (today.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    next_mon_de = _GERMAN_MONTHS[next_month_date.month - 1]

    ntl_id = state_store.get_kv("need_to_listen_playlist_id")
    need_to_listen = next((p for p in owned if p["id"] == ntl_id), None) or next(
        (p for p in owned if p["name"].strip().lower() == "need to listen"), None
    )

    # Find current month playlist (exact e.g. 'Januar 2027', or 'November & Rest 2026' in Dec, or latest monthly of current year)
    month_tokens = [m.lower() for m in _GERMAN_MONTHS] + ["march", "may", "october", "december", "nov"]
    def _is_month_pl(p: dict, yr: int) -> bool:
        nl = p["name"].lower()
        return str(yr) in nl and any(mt in nl for mt in month_tokens)

    current_month = next((p for p in owned if f"{cur_mon_de.lower()} {cur_yr}" in p["name"].lower()), None)
    if not current_month and today.month == 12:
        current_month = next((p for p in owned if str(cur_yr) in p["name"] and ("november" in p["name"].lower() or "nov" in p["name"].lower())), None)
    if not current_month:
        current_month = next((p for p in owned if _is_month_pl(p, cur_yr)), None)

    best_of = next((p for p in owned if p["name"].strip().lower() == f"best of {cur_yr}"), None) or next(
        (p for p in owned if p["name"].strip().lower().startswith(f"best of {cur_yr}")), None
    )

    # Smart 1-click creation suggestions (e.g. 'Januar 2027' or 'Best of 2027' if not created yet!)
    owned_names_low = {p["name"].strip().lower() for p in owned}
    suggested_create: list[dict] = []
    cur_mon_name = f"{cur_mon_de} {cur_yr}"
    next_mon_name = f"{next_mon_de} {next_month_date.year}"
    if cur_mon_name.lower() not in owned_names_low and today.month != 12:
        suggested_create.append({"name": cur_mon_name, "kind": "month"})
    if today.day >= 20 and next_mon_name.lower() not in owned_names_low:
        suggested_create.append({"name": next_mon_name, "kind": "month"})
    best_next_name = f"Best of {next_month_date.year}"
    if best_next_name.lower() not in owned_names_low and (today.month == 12 and today.day >= 20 or next_month_date.year == cur_yr):
        suggested_create.append({"name": best_next_name, "kind": "best_of"})

    payload = {
        "pinned": {
            "current_month": current_month,
            "need_to_listen": need_to_listen,
            "best_of": best_of,
        },
        "suggested_create": suggested_create,
        "playlists": owned,
    }
    _PLAYLISTS_CACHE = (now + 120.0, payload)
    return payload


@app.post("/api/spotify/playlists/create")
def api_spotify_create_playlist(req: CreatePlaylistReq) -> dict:
    """Create a new private Spotify playlist (e.g. 'Januar 2027' or 'Best of 2027')."""
    global _PLAYLISTS_CACHE
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Playlist name required")
    sp = _get_spotify_user()
    me = sp.req("GET", "me")
    pl = sp.req(
        "POST",
        f"users/{me['id']}/playlists",
        payload={"name": name, "public": req.public, "description": req.description},
    )
    _PLAYLISTS_CACHE = None
    return {
        "ok": True,
        "playlist": {
            "id": pl["id"],
            "name": pl["name"],
            "tracks_total": 0,
            "url": (pl.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/playlist/{pl['id']}",
        },
    }


@app.get("/api/spotify/playlist/{playlist_id}/albums")
def api_spotify_playlist_albums(playlist_id: str) -> dict:
    """Inspect a Spotify playlist grouped cleanly by FULL ALBUM instead of hundreds of scattered tracks."""
    sp = _get_spotify_user()
    albums_order: list[str] = []
    albums_map: dict[str, dict] = {}
    total_tracks = 0
    offset = 0

    while offset < 1200:
        page = sp.req(
            "GET",
            f"playlists/{playlist_id}/tracks",
            params={
                "fields": "items(added_at,track(uri,name,album(id,name,release_date,total_tracks,images,artists,external_urls))),next",
                "limit": 100,
                "offset": offset,
            },
        )
        items = page.get("items") or []
        for row in items:
            trk = row.get("track") or {}
            uri = trk.get("uri")
            alb = trk.get("album") or {}
            aid = alb.get("id")
            if not uri or not aid:
                continue
            total_tracks += 1
            if aid not in albums_map:
                arts = alb.get("artists") or []
                artist = arts[0].get("name") if arts else "Unknown"
                imgs = alb.get("images") or []
                rdate = alb.get("release_date") or ""
                albums_order.append(aid)
                albums_map[aid] = {
                    "spotify_album_id": aid,
                    "artist": artist,
                    "album": alb.get("name") or "",
                    "year": rdate[:4] if len(rdate) >= 4 else "",
                    "release_date": rdate,
                    "album_total_tracks": int(alb.get("total_tracks") or 0),
                    "cover_url": imgs[-1]["url"] if len(imgs) > 1 else (imgs[0]["url"] if imgs else ""),
                    "spotify_url": (alb.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/album/{aid}",
                    "added_at": (row.get("added_at") or "")[:10],
                    "track_count": 0,
                    "track_uris": [],
                }
            albums_map[aid]["track_count"] += 1
            albums_map[aid]["track_uris"].append(uri)
        if not page.get("next") or len(items) < 100:
            break
        offset += 100

    # Show most recently added albums first so newly dropped records are right at the top
    albums = [albums_map[aid] for aid in reversed(albums_order)]
    return {
        "playlist_id": playlist_id,
        "total_tracks": total_tracks,
        "album_count": len(albums),
        "albums": albums,
    }


@app.post("/api/spotify/playlist/{playlist_id}/add-album")
def api_spotify_playlist_add_album(playlist_id: str, req: AddAlbumReq) -> dict:
    """Append ONE full studio album in tracklist order to any owned Spotify playlist (duplicate-safe)."""
    global _PLAYLISTS_CACHE
    sp = _get_spotify_user()
    tracks = sp.find_album_tracks(req.artist, req.album, req.spotify_album_id)
    if not tracks:
        raise HTTPException(status_code=404, detail="Could not resolve Spotify tracks for this album")
    uris = [t["uri"] for t in tracks]
    added, skipped = _append_album_tracks_dedup(sp, playlist_id, uris)
    # Mark album as sent_to_spotify so it never resurfaces in Discover / New Releases
    ckey = req.canonical_album_key
    if not ckey and req.artist and req.album:
        ckey = ranker.make_canonical_key(req.artist, req.album) if hasattr(ranker, "make_canonical_key") else f"{ranker.norm_text(req.artist)}::{ranker.norm_text(req.album)}"
    if ckey:
        state_store.set_triage(ckey, "sent_to_spotify", req.artist or None, req.album or None)
    _PLAYLISTS_CACHE = None
    return {
        "ok": True,
        "playlist_id": playlist_id,
        "tracks_added": added,
        "skipped_dupes": skipped,
        "spotify_url": f"https://open.spotify.com/playlist/{playlist_id}",
    }


@app.post("/api/spotify/playlist/{playlist_id}/remove-album")
def api_spotify_playlist_remove_album(playlist_id: str, req: RemoveAlbumReq) -> dict:
    """Remove ALL tracks of an album from a Spotify playlist in one click."""
    global _PLAYLISTS_CACHE
    uris = [u for u in req.track_uris if u]
    if not uris:
        raise HTTPException(status_code=400, detail="No track URIs provided")
    sp = _get_spotify_user()
    for i in range(0, len(uris), 100):
        chunk = [{"uri": u} for u in uris[i : i + 100]]
        sp.req("DELETE", f"playlists/{playlist_id}/tracks", payload={"tracks": chunk})
    _PLAYLISTS_CACHE = None
    return {"ok": True, "playlist_id": playlist_id, "removed_tracks": len(uris)}


@app.post("/api/spotify/playlist/promote-album")
def api_spotify_promote_album(req: PromoteAlbumReq) -> dict:
    """Copy a full album (e.g. from a monthly playlist) into Best of <year> (duplicate-safe)."""
    return api_spotify_playlist_add_album(
        req.target_playlist_id,
        AddAlbumReq(spotify_album_id=req.spotify_album_id, artist=req.artist, album=req.album),
    )


@app.get("/api/spotify/search-albums")
def api_spotify_search_albums(q: str = Query(..., min_length=2)) -> dict:
    """Live Spotify album search for instant full-album routing from Sonic Lake (⌘K / Quick Add)."""
    sp = _get_spotify_user()
    res = sp.req("GET", "search", params={"q": q.strip(), "type": "album", "market": "US", "limit": 12})
    items = (res.get("albums") or {}).get("items") or []
    out: list[dict] = []
    for alb in items:
        if not alb:
            continue
        arts = alb.get("artists") or []
        imgs = alb.get("images") or []
        rdate = alb.get("release_date") or ""
        out.append({
            "spotify_album_id": alb["id"],
            "artist": arts[0].get("name") if arts else "Unknown",
            "album": alb.get("name") or "",
            "album_type": alb.get("album_type") or "album",
            "release_date": rdate,
            "year": rdate[:4] if len(rdate) >= 4 else "",
            "total_tracks": int(alb.get("total_tracks") or 0),
            "cover_url": imgs[1]["url"] if len(imgs) > 1 else (imgs[0]["url"] if imgs else ""),
            "spotify_url": (alb.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/album/{alb['id']}",
        })
    # Prioritize full albums over singles
    out.sort(key=lambda x: (x["album_type"] == "album", x["total_tracks"] >= 5), reverse=True)
    return {"count": len(out), "items": out}


# -------------------- Smart Rediscovery for Lab (v2.0) --------------------


@app.get("/api/rediscovery")
def api_rediscovery() -> dict:
    """Two practical rediscovery feeds replacing Scenealogy inside Lab:
      1. `mood_revisits`: Albums you ALREADY loved (15+ plays or MusicDB) untouched for 12+ months
         that are the closest 512-D CLAP audio neighbors to what you've spun in the last 90-180 days.
      2. `missed_by_favorites`: Guaranteed UNHEARD studio albums by artists you've played 40+ times.
    """
    con = get_con()
    towers = get_towers()
    triage = get_triage_map()
    clap = towers["clap"]

    # 1. Recent listening mood centroid (last 120 days, fallback 210 days)
    recent_rows = con.execute(
        """
        select canonical_album_key, artist, album, total_plays, days_since_last_play
        from main_gold.mart_album_engagement
        where days_since_last_play is not null and days_since_last_play <= 180 and total_plays >= 5
        order by (total_plays * 1.0 / (1.0 + days_since_last_play / 30.0)) desc
        limit 45
        """
    ).fetchall()

    anchors: list[tuple[str, str, np.ndarray, float]] = []
    for k, art, alb, plays, dslp in recent_rows:
        if k in clap:
            w = float(np.log1p(plays)) / (1.0 + float(dslp or 0) / 45.0)
            anchors.append((k, f"{art} — {alb}", clap[k]["vec"], w))
        if len(anchors) >= 14:
            break

    mood_revisits: list[dict] = []
    if anchors:
        centroid = np.zeros_like(anchors[0][2])
        for _, _, vec, w in anchors:
            centroid += w * vec
        norm_c = float(np.linalg.norm(centroid))
        if norm_c > 0:
            centroid /= norm_c

        dormant_rows = con.execute(
            """
            select e.canonical_album_key, e.artist, e.album, e.artist_norm, e.total_plays,
                   e.days_since_last_play, e.last_played_at, e.musicdb_year, e.in_musicdb,
                   e.spotify_album_id, p.deezer_album_id, coalesce(p.cover_big, p.cover_medium) as cover_url
            from main_gold.mart_album_engagement e
            left join main_silver.stg_album_previews p on e.canonical_album_key = p.canonical_album_key
            where (e.total_plays >= 15 or e.in_musicdb)
              and e.days_since_last_play is not null
              and e.days_since_last_play >= 365
            """
        ).fetchall()

        scored: list[tuple[float, dict]] = []
        for r in dormant_rows:
            k = r[0]
            if k not in clap:
                continue
            v = clap[k]["vec"]
            c_sim = float(np.dot(centroid, v))
            best_a_sim, best_a_label = -1.0, ""
            for _, a_lbl, a_vec, _ in anchors:
                s = float(np.dot(a_vec, v))
                if s > best_a_sim:
                    best_a_sim, best_a_label = s, a_lbl
            score = 0.72 * c_sim + 0.28 * best_a_sim
            scored.append((
                score,
                {
                    "canonical_album_key": k,
                    "artist": r[1],
                    "album": r[2],
                    "artist_norm": r[3],
                    "plays": int(r[4] or 0),
                    "days_untouched": int(r[5] or 0),
                    "last_played": str(r[6])[:10] if r[6] else "",
                    "year": int(r[7] or 0) if r[7] else None,
                    "in_musicdb": bool(r[8]),
                    "spotify_album_id": r[9],
                    "deezer_album_id": int(r[10]) if r[10] else None,
                    "cover_url": r[11],
                    "match_pct": round(max(0.0, min(1.0, (best_a_sim + 1.0) / 2.0 if best_a_sim < 0 else best_a_sim)) * 100),
                    "matched_recent": best_a_label,
                    "triage_status": triage.get(k),
                },
            ))
        scored.sort(key=lambda x: x[0], reverse=True)
        seen_art: set[str] = set()
        for _, item in scored:
            if item["artist_norm"] in seen_art:
                continue
            seen_art.add(item["artist_norm"])
            mood_revisits.append(item)
            if len(mood_revisits) >= 24:
                break

    # 2. Missed studio albums by artists you already listen to (40+ plays or 2+ MusicDB albums)
    missed_rows = con.execute(
        """
        select u.canonical_album_key, u.artist, u.album, u.artist_norm, u.release_year,
               u.popularity, u.label, u.spotify_album_id, u.best_cover_url,
               p.deezer_album_id, c.total_plays as artist_plays, c.musicdb_albums
        from main_gold.mart_unheard_candidates u
        join main_gold.mart_concerts_crossover c on u.artist_norm = c.artist_norm
        left join main_silver.stg_album_previews p on u.canonical_album_key = p.canonical_album_key
        where u.is_unheard_album
          and (c.total_plays >= 40 or c.musicdb_albums >= 2)
        order by (c.total_plays * 0.6 + coalesce(u.popularity, 20) * 2.5) desc
        limit 80
        """
    ).fetchall()
    con.close()

    missed_by_favorites: list[dict] = []
    seen_missed_art: dict[str, int] = {}
    for r in missed_rows:
        k = r[0]
        st = triage.get(k)
        if st in ("heard", "dismissed", "queued", "sent_to_spotify"):
            continue
        anorm = r[3]
        if seen_missed_art.get(anorm, 0) >= 2:
            continue
        seen_missed_art[anorm] = seen_missed_art.get(anorm, 0) + 1
        sid = r[7]
        missed_by_favorites.append({
            "canonical_album_key": k,
            "artist": r[1],
            "album": r[2],
            "year": int(r[4] or 0) if r[4] else None,
            "popularity": int(r[5] or 0) if r[5] is not None else None,
            "label": r[6] or "",
            "spotify_album_id": sid,
            "spotify_url": f"https://open.spotify.com/album/{sid}" if sid else None,
            "cover_url": r[8],
            "deezer_album_id": int(r[9]) if r[9] else None,
            "artist_plays": int(r[10] or 0),
            "musicdb_albums": int(r[11] or 0),
            "triage_status": st,
        })
        if len(missed_by_favorites) >= 24:
            break

    return {
        "recent_anchors": [a[1] for a in anchors[:5]],
        "mood_revisits": mood_revisits,
        "missed_by_favorites": missed_by_favorites,
    }


@app.post("/api/shutdown")
def api_shutdown() -> dict:
    """Gracefully stop the local Sonic Lake server (used by the macOS one-click app)."""
    def _stop() -> None:
        time.sleep(0.35)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=_stop, daemon=True).start()
    return {"ok": True, "message": "Shutting down Sonic Lake server..."}


# Serve built React frontend if present
DIST_DIR = ROOT / "frontend" / "dist"
if DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="frontend")
