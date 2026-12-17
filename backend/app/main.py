#!/usr/bin/env python3
"""Sonic Lake — FastAPI Backend (DuckDB Warehouse + 4-Tower RecSys + Live Deezer Previews + Write-Back)."""

from __future__ import annotations

import os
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
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT / "ml"))

import ranker  # noqa: E402

DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
USER_AGENT = "SonicLake/0.4 (https://github.com/FinnGebauer/sonic-lake)"

app = FastAPI(title="Sonic Lake API", version="0.4.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory caches
_TOWERS: dict | None = None
_CLAP_MODEL = None
_CLAP_PROC = None
_CLAP_DEVICE = None
_PREVIEW_CACHE: dict[int, tuple[float, list[dict]]] = {}  # deezer_album_id -> (expires_at, tracks)


def get_con(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH), read_only=read_only)


def ensure_app_state_tables() -> None:
    con = get_con(read_only=False)
    con.execute("create schema if not exists app_state")
    con.execute("""
        create table if not exists app_state.user_triage (
            canonical_album_key varchar primary key,
            status varchar not null,
            artist varchar,
            album varchar,
            updated_at timestamp default current_timestamp
        )
    """)
    con.execute("""
        create table if not exists app_state.playlist_runs (
            run_id varchar primary key,
            playlist_name varchar,
            spotify_url varchar,
            album_count integer,
            created_at timestamp default current_timestamp
        )
    """)
    con.close()


def get_towers() -> dict:
    global _TOWERS
    if _TOWERS is None:
        _TOWERS = ranker.load_towers()
    return _TOWERS


def get_triage_map(con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    try:
        rows = con.execute("select canonical_album_key, status from app_state.user_triage").fetchall()
        return {r[0]: r[1] for r in rows}
    except Exception:
        return {}


@app.on_event("startup")
def _startup() -> None:
    ensure_app_state_tables()
    get_towers()


# -------------------- Request Schemas --------------------

class TriageReq(BaseModel):
    canonical_album_key: str
    status: Literal["queued", "heard", "dismissed", "staged_musicdb", "clear"]
    artist: str | None = None
    album: str | None = None


class VibeReq(BaseModel):
    prompt: str
    unheard_only: bool = False
    top_k: int = 16


class PushCrateReq(BaseModel):
    playlist_name: str = "Sonic Lake Discovery Crate"
    tracks_per_album: int = 2
    dry_run: bool = False


# -------------------- Endpoints --------------------

@app.get("/api/health")
def api_health() -> dict:
    con = get_con(read_only=True)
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
    triage = get_triage_map(con)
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
    max_pop: int | None = Query(None),
    seed: str | None = Query(None),
    top: int = Query(24, ge=1, le=60),
) -> dict:
    con = get_con(read_only=True)
    towers = get_towers()
    triage = get_triage_map(con)

    # Request extra candidates so filtering out heard/dismissed still returns `top` items
    recs = ranker.recommend_unheard(
        con,
        towers,
        era=era,
        brand_new_artists=brand_new_artists,
        max_pop=max_pop,
        top_k=top + 25,
        max_per_artist=1,
        seed_query=seed,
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
        if st in ("heard", "dismissed"):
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
    con = get_con(read_only=True)
    row = con.execute("""
        select deezer_album_id, cover_big, cover_medium
        from main_silver.stg_album_previews
        where canonical_album_key = ?
    """, [key]).fetchone()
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

    con = get_con(read_only=True)
    triage = get_triage_map(con)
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
    """Return combined 2D CLAP UMAP + Thayer Plane dataset for interactive Sonic Universe map."""
    con = get_con(read_only=True)
    towers = get_towers()
    triage = get_triage_map(con)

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
            p.deezer_album_id
        from main_gold.mart_album_engagement e
        full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
        left join main_silver.stg_album_previews p on coalesce(e.canonical_album_key, u.canonical_album_key) = p.canonical_album_key
        where coalesce(e.in_musicdb, false) or coalesce(u.is_unheard_album, false)
    """).fetchall()
    con.close()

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
    return {"count": len(points), "points": points}


@app.get("/api/neighbors")
def api_neighbors(key: str = Query(...), top_k: int = Query(10, ge=3, le=20)) -> dict:
    """Return 3-layer constellation connections for a selected Sonic Universe star:
      - clap:    Top nearest neighbors in 512-D mean-centered CLAP neural audio space
      - scene:   Connected albums via MusicBrainz / indie labels / ListenBrainz scene graph
      - session: Connected albums via 12-year Session Item2Vec listening flow
    """
    con = get_con(read_only=True)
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
def api_scene_graph(artist: str = Query("the saddest landscape")) -> dict:
    """Return MusicBrainz scene lineage + ListenBrainz edges + Session Item2Vec neighbors for an artist."""
    con = get_con(read_only=True)
    towers = get_towers()
    anorm = ranker.norm_text(artist)

    edges = con.execute("""
        select src_node, src_label, src_kind, dst_node, dst_label, dst_kind, edge_type, edge_weight
        from main_silver.dim_scene_graph_edges
        where src_node = ? or dst_node = ?
        order by edge_weight desc
        limit 45
    """, [anorm, anorm]).fetchall()

    # Session Item2Vec nearest neighbors
    i2v_nbrs = []
    if anorm in towers["i2v"]:
        qv = towers["i2v"][anorm]
        sims = []
        for other, ov in towers["i2v"].items():
            if other == anorm:
                continue
            sims.append((float(np.dot(qv, ov)), other))
        sims.sort(reverse=True)
        lbl_map = {
            r[0]: (r[1], r[2], r[3])
            for r in con.execute(
                "select artist_norm, artist, total_plays, seen_live from main_gold.mart_concerts_crossover"
            ).fetchall()
        }
        for sc, other in sims[:12]:
            info = lbl_map.get(other, (other, 0, False))
            i2v_nbrs.append({"artist_norm": other, "artist": info[0], "cosine": round(sc, 3), "plays": int(info[1]), "seen_live": bool(info[2])})

    con.close()
    return {
        "artist_norm": anorm,
        "edges": [
            {"src": e[1], "src_norm": e[0], "dst": e[4], "dst_norm": e[3], "dst_kind": e[5], "type": e[6], "weight": round(float(e[7]), 2)}
            for e in edges
        ],
        "session_neighbors": i2v_nbrs,
    }


@app.get("/api/listening-lab")
def api_listening_lab() -> dict:
    """12-Year Listening Lab analytics: Taste Drift, Archetypes, Forgotten Obsessions, Live Wishlist."""
    con = get_con(read_only=True)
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
        }
        for r in con.execute("""
            select canonical_album_key, artist, album, total_plays, unique_tracks_played,
                   active_months, last_played_at, in_musicdb, musicdb_year
            from main_gold.mart_forgotten_obsessions
            limit 30
        """).fetchall()
    ]
    wishlist = [
        {"artist": r[0], "plays": r[1], "albums": r[2], "musicdb_favs": r[3], "span": f"{r[4]}–{r[5]}"}
        for r in con.execute("""
            select artist, total_plays, albums_played, musicdb_favorites, first_year, last_year
            from main_gold.mart_concerts_crossover
            where not seen_live and total_plays > 0
            order by total_plays desc
            limit 25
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
    return {"drift": drift, "forgotten": forgotten, "live_wishlist": wishlist, "archetypes": archetypes}


@app.post("/api/triage")
def api_triage(req: TriageReq) -> dict:
    """Closed-loop write-back to DuckDB app_state.user_triage."""
    con = get_con(read_only=False)
    if req.status == "clear":
        con.execute("delete from app_state.user_triage where canonical_album_key = ?", [req.canonical_album_key])
    else:
        con.execute("""
            insert into app_state.user_triage (canonical_album_key, status, artist, album, updated_at)
            values (?, ?, ?, ?, current_timestamp)
            on conflict (canonical_album_key) do update set
                status = excluded.status,
                artist = coalesce(excluded.artist, app_state.user_triage.artist),
                album = coalesce(excluded.album, app_state.user_triage.album),
                updated_at = excluded.updated_at
        """, [req.canonical_album_key, req.status, req.artist, req.album])
    con.close()
    return {"ok": True, "canonical_album_key": req.canonical_album_key, "status": req.status}


@app.get("/api/queue")
def api_queue() -> dict:
    con = get_con(read_only=True)
    rows = con.execute("""
        select
            t.canonical_album_key,
            t.status,
            coalesce(t.artist, u.artist, e.artist) as artist,
            coalesce(t.album, u.album, e.album) as album,
            u.spotify_album_id,
            u.release_year,
            u.best_cover_url,
            t.updated_at
        from app_state.user_triage t
        left join main_gold.mart_unheard_candidates u on t.canonical_album_key = u.canonical_album_key
        left join main_gold.mart_album_engagement e on t.canonical_album_key = e.canonical_album_key
        where t.status in ('queued', 'staged_musicdb')
        order by t.updated_at desc
    """).fetchall()
    con.close()
    return {
        "queued": [
            {"key": r[0], "artist": r[2], "album": r[3], "spotify_id": r[4], "year": r[5], "cover_url": r[6]}
            for r in rows if r[1] == "queued"
        ],
        "staged_musicdb": [
            {"key": r[0], "artist": r[2], "album": r[3], "spotify_id": r[4], "year": r[5], "cover_url": r[6]}
            for r in rows if r[1] == "staged_musicdb"
        ],
    }


@app.post("/api/spotify/push-crate")
def api_push_crate(req: PushCrateReq) -> dict:
    """Push currently queued albums directly to a private Spotify playlist using saved OAuth token."""
    q = api_queue()["queued"]
    if not q:
        raise HTTPException(status_code=400, detail="No albums queued for Spotify playlist")

    sys.path.insert(0, str(Path.home() / ".gemini/config/skills/musicdb/scripts"))
    import musicdb  # reuse Finn's working SpotifyClient + OAuth token

    sp = musicdb.SpotifyClient()
    uris: list[str] = []
    chosen: list[str] = []
    for item in q:
        alb = sp.get(f"albums/{item['spotify_id']}") if item.get("spotify_id") else sp.find_album(item["artist"], item.get("year") or 0, album_hint=item["album"])
        if not alb or "id" not in alb:
            continue
        tids = [t["id"] for t in alb.get("tracks", {}).get("items", []) if t.get("id")]
        full = sp.get("tracks?ids=" + ",".join(tids[:50])).get("tracks", []) if tids else []
        full = [t for t in full if t]
        full.sort(key=lambda t: t.get("popularity", 0), reverse=True)
        for t in full[: req.tracks_per_album]:
            uris.append(t["uri"])
            chosen.append(f"{item['artist']} — {t['name']}")

    if req.dry_run or not uris:
        return {"dry_run": True, "tracks": chosen, "spotify_url": None}

    me = sp.get("me", use_user=True)
    pl = sp.post(
        f"users/{me['id']}/playlists",
        {"name": req.playlist_name, "public": False, "description": "Curated via Sonic Lake 4-Tower RecSys"},
        use_user=True,
    )
    if "id" not in pl:
        raise HTTPException(status_code=502, detail=f"Spotify playlist creation failed: {pl}")
    for i in range(0, len(uris), 100):
        sp.post(f"playlists/{pl['id']}/tracks", {"uris": uris[i : i + 100]}, use_user=True)
    sp_url = pl.get("external_urls", {}).get("spotify", f"https://open.spotify.com/playlist/{pl['id']}")

    con = get_con(read_only=False)
    con.execute(
        "insert into app_state.playlist_runs (run_id, playlist_name, spotify_url, album_count) values (?, ?, ?, ?)",
        [pl["id"], req.playlist_name, sp_url, len(q)],
    )
    con.close()
    return {"dry_run": False, "tracks": chosen, "spotify_url": sp_url, "album_count": len(q)}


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
