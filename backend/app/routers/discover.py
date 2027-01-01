"""Discover endpoints: 5-Tower recommendations, CLAP vibe search, Deezer previews, New Releases, Rediscovery, and Triage."""

from __future__ import annotations

import datetime
import gc
import os
import re
import threading
import time
from typing import Literal

import httpx
import numpy as np
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import ranker
import state_store
from album_filters import is_non_studio_album, is_rerelease_title
from config import get_settings
from deps import USER_AGENT, get_bandcamp_meta, get_con, get_towers, get_triage_map
from logging_config import get_logger
from schemas import (
    LabelRadarRefreshResponse,
    LabelRadarResponse,
    PreviewResponse,
    RecommendationsResponse,
    RediscoveryResponse,
    TriageResponse,
    VibeResponse,
)
from text_norm import norm_text

router = APIRouter()
logger = get_logger("discover")

_CLAP_MODEL = None
_CLAP_PROC = None
_CLAP_DEVICE = None
_CLAP_LOCK = threading.Lock()
_CLAP_UNLOAD_TIMER: threading.Timer | None = None
_CLAP_IDLE_TTL_S = 300.0  # Auto-unload ~1.2 GB CLAP weights after 5 min idle
_PREVIEW_CACHE: dict[int, tuple[float, list[dict]]] = {}


def _unload_clap_model() -> None:
    global _CLAP_MODEL, _CLAP_PROC, _CLAP_DEVICE, _CLAP_UNLOAD_TIMER
    with _CLAP_LOCK:
        if _CLAP_MODEL is None and _CLAP_PROC is None:
            return
        _CLAP_MODEL = None
        _CLAP_PROC = None
        _CLAP_DEVICE = None
        _CLAP_UNLOAD_TIMER = None
    gc.collect()
    try:
        import torch

        if hasattr(torch, "mps") and torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass
    logger.info("Unloaded idle CLAP text model from RAM after %.0fs idle", _CLAP_IDLE_TTL_S)


def _schedule_clap_unload() -> None:
    global _CLAP_UNLOAD_TIMER
    if _CLAP_UNLOAD_TIMER is not None:
        _CLAP_UNLOAD_TIMER.cancel()
    t = threading.Timer(_CLAP_IDLE_TTL_S, _unload_clap_model)
    t.daemon = True
    t.start()
    _CLAP_UNLOAD_TIMER = t


class TriageReq(BaseModel):
    canonical_album_key: str
    status: Literal["queued", "heard", "dismissed", "staged_musicdb", "sent_to_spotify", "clear"]
    artist: str | None = None
    album: str | None = None


class VibeReq(BaseModel):
    prompt: str
    unheard_only: bool = False
    top_k: int = 16


@router.post("/api/triage", response_model=TriageResponse)
def api_triage(req: TriageReq) -> dict:
    """Closed-loop write-back to isolated durable SQLite store."""
    state_store.set_triage(req.canonical_album_key, req.status, req.artist, req.album)
    return {"ok": True, "canonical_album_key": req.canonical_album_key, "status": req.status}


@router.get("/api/recommendations", response_model=RecommendationsResponse)
def api_recommendations(
    era: str = Query("all"),
    brand_new_artists: bool = Query(True),
    pool: str = Query("all"),
    min_pop: int | None = Query(None, ge=0, le=100),
    max_pop: int | None = Query(None, ge=0, le=100),
    seed: str | None = Query(None),
    seed_key: str | None = Query(None),
    top: int = Query(24, ge=1, le=60),
) -> dict:
    con = get_con()
    towers = get_towers()
    triage = get_triage_map()

    recs = ranker.recommend_unheard(
        con,
        towers,
        era=era,
        brand_new_artists=brand_new_artists,
        min_pop=min_pop,
        max_pop=max_pop,
        top_k=min(300, top + len(triage) + 25),
        max_per_artist=1,
        seed_query=seed,
        seed_key=seed_key,
        pool=pool,
    )
    dz_map = {
        r[0]: r[1]
        for r in con.execute(
            "select canonical_album_key, deezer_album_id from main_silver.stg_album_previews where has_previews"
        ).fetchall()
    }
    con.close()

    pos_count = sum(1 for st in triage.values() if st in ("sent_to_spotify", "queued"))
    dis_count = sum(1 for st in triage.values() if st == "dismissed")
    outcomes = state_store.get_outcome_signals()
    outcome_pos = sum(1 for o in outcomes if float(o.get("weight") or 0) > 0)
    outcome_neg = sum(1 for o in outcomes if float(o.get("weight") or 0) < 0)
    bc = get_bandcamp_meta()
    dz_extra = state_store.get_deezer_cache_map()

    filtered = []
    for r in recs:
        ck = r["canonical_album_key"]
        st = triage.get(ck)
        if st in ("queued", "sent_to_spotify", "heard", "dismissed") or ck in bc["owned_keys"]:
            continue
        r["triage_status"] = st
        r["deezer_album_id"] = dz_map.get(ck) or (dz_extra[ck][0] if ck in dz_extra else None)
        if not r.get("cover_url") and ck in dz_extra and dz_extra[ck][1]:
            r["cover_url"] = dz_extra[ck][1]
        r["has_clap"] = ck in towers["clap"]
        r["on_bandcamp_wishlist"] = ck in bc["wishlist_map"]
        r["bandcamp_url"] = bc["url_map"].get(ck) or None
        filtered.append(r)
        if len(filtered) >= top:
            break
    return {
        "count": len(filtered),
        "items": filtered,
        "positive_signals": pos_count + outcome_pos,
        "outcome_signals": outcome_pos,
        "dismissed_signals": dis_count + outcome_neg,
    }


def _resolve_deezer_album_live(artist: str, album: str) -> tuple[int | None, str]:
    a_clean = (artist or "").strip()
    b_clean = (album or "").strip()
    if not a_clean or not b_clean:
        return None, ""
    a_norm = norm_text(a_clean)
    b_norm = norm_text(b_clean)
    a_toks = set(a_norm.split())
    b_toks = set(b_norm.split())
    if not a_toks or not b_toks:
        return None, ""

    queries = [f'artist:"{a_clean}" album:"{b_clean}"', f"{a_clean} {b_clean}"]
    try:
        with httpx.Client(timeout=8.0, headers={"User-Agent": USER_AGENT}) as client:
            for q in queries:
                resp = client.get("https://api.deezer.com/search/album", params={"q": q, "limit": 8})
                if resp.status_code != 200:
                    continue
                for cand in resp.json().get("data") or []:
                    ca = norm_text((cand.get("artist") or {}).get("name") or "")
                    cb = norm_text(cand.get("title") or "")
                    if not ca or not cb:
                        continue
                    ca_toks = set(ca.split())
                    cb_toks = set(cb.split())
                    art_ok = (a_norm == ca) or (len(a_toks & ca_toks) / max(1, min(len(a_toks), len(ca_toks))) >= 0.75)
                    alb_ok = (b_norm == cb) or (len(b_toks & cb_toks) / max(1, min(len(b_toks), len(cb_toks))) >= 0.65)
                    if art_ok and alb_ok and cand.get("id"):
                        cover = cand.get("cover_xl") or cand.get("cover_big") or cand.get("cover_medium") or ""
                        return int(cand["id"]), cover
    except Exception as exc:
        logger.warning("Deezer live album lookup failed for %s — %s: %s", artist, album, exc)
    return None, ""


@router.get("/api/preview", response_model=PreviewResponse)
def api_preview(
    key: str = Query(...),
    artist: str | None = Query(None),
    album: str | None = Query(None),
) -> dict:
    """Re-sign fresh 30s Deezer MP3 previews with live Deezer backfill & SQLite caching."""
    con = get_con()
    row = con.execute(
        "select deezer_album_id, cover_big, cover_medium from main_silver.stg_album_previews where canonical_album_key = ?",
        [key],
    ).fetchone()
    if not row or not row[0]:
        lr_pq = get_settings().bronze_path("raw_label_radar.parquet")
        if lr_pq.exists():
            row = con.execute(
                "select deezer_album_id, cover_url, cover_url from read_parquet(?) where canonical_album_key = ? limit 1",
                [str(lr_pq), key],
            ).fetchone()

    resolved_artist = artist
    resolved_album = album
    if (not row or not row[0]) and (not resolved_artist or not resolved_album):
        meta_row = con.execute(
            """
            select artist, album from main_silver.dim_canonical_albums where canonical_album_key = ?
            union all
            select artist, album from main_gold.mart_unheard_candidates where canonical_album_key = ?
            limit 1
            """,
            [key, key],
        ).fetchone()
        if meta_row:
            resolved_artist = resolved_artist or meta_row[0]
            resolved_album = resolved_album or meta_row[1]
    con.close()

    dz_id: int | None = int(row[0]) if (row and row[0]) else None
    cover_url: str = (row[1] or row[2] or "") if row else ""

    if not dz_id:
        cached_row = state_store.get_deezer_cache(key)
        if cached_row:
            if cached_row["status"] == "hit" and cached_row.get("deezer_album_id"):
                dz_id = int(cached_row["deezer_album_id"])
                cover_url = cover_url or cached_row.get("cover_url") or ""
            elif cached_row["status"] == "miss":
                try:
                    ts = datetime.datetime.fromisoformat(cached_row["updated_at"])
                    if (datetime.datetime.now(datetime.timezone.utc) - ts).days < 7:
                        raise HTTPException(status_code=404, detail="No Deezer preview available for this album")
                except HTTPException:
                    raise
                except Exception as exc:
                    logger.warning("Invalid Deezer cache timestamp for %s: %s", key, exc)

    if not dz_id and resolved_artist and resolved_album:
        live_id, live_cover = _resolve_deezer_album_live(resolved_artist, resolved_album)
        if live_id:
            dz_id = live_id
            cover_url = cover_url or live_cover
            state_store.set_deezer_cache(key, live_id, live_cover, status="hit")
        else:
            state_store.set_deezer_cache(key, None, "", status="miss")

    if not dz_id:
        raise HTTPException(status_code=404, detail="No Deezer preview cached for this album")

    now = time.time()
    cached = _PREVIEW_CACHE.get(dz_id)
    if cached and cached[0] > now:
        return {"deezer_album_id": dz_id, "cover": cover_url, "tracks": cached[1]}

    with httpx.Client(timeout=12.0, headers={"User-Agent": USER_AGENT}) as client:
        resp = client.get(f"https://api.deezer.com/album/{dz_id}/tracks", params={"limit": 30})
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail="Deezer preview lookup failed")
        raw_tracks = [t for t in (resp.json().get("data") or []) if t.get("preview")]

    if not raw_tracks:
        raise HTTPException(status_code=404, detail="No playable 30s preview clips on Deezer for this album")

    tracks = [
        {"id": t["id"], "title": t["title"], "duration": t.get("duration", 30), "preview": t["preview"]}
        for t in raw_tracks[:6]
    ]
    _PREVIEW_CACHE[dz_id] = (now + 600.0, tracks)
    return {"deezer_album_id": dz_id, "cover": cover_url, "tracks": tracks}


_COMPOUND_GENRES = [
    "post-punk", "post punk", "post-hardcore", "post hardcore", "post-rock", "post rock",
    "math rock", "math-rock", "midwest emo", "dream pop", "dream-pop", "noise rock", "noise pop",
    "indie folk", "indie rock", "folk rock", "black metal", "post-metal", "post metal",
    "garage rock", "art punk", "synth pop", "synth-pop", "alt-country", "chamber pop",
    "shoegaze", "screamo", "skramz", "slowcore", "blackgaze", "emo", "hardcore", "punk",
    "ambient", "folk", "acoustic", "sludge", "doom", "metal", "jazz", "electronic", "krautrock",
]
_VIBE_SYNONYMS: dict[str, list[str]] = {
    "dreamy": ["dream pop", "shoegaze", "ethereal", "ambient", "slowcore"],
    "heavy": ["metal", "hardcore", "sludge", "doom", "screamo", "post-metal"],
    "raw": ["punk", "hardcore", "lo-fi", "garage", "screamo", "noise rock"],
    "quiet": ["folk", "acoustic", "slowcore", "ambient", "singer-songwriter"],
    "soft": ["folk", "acoustic", "dream pop", "slowcore", "ambient"],
    "sad": ["emo", "slowcore", "sadcore", "midwest emo"],
    "melancholic": ["slowcore", "emo", "shoegaze", "post-rock"],
    "fuzzy": ["shoegaze", "noise pop", "grunge", "noise rock"],
    "noisy": ["noise rock", "noise pop", "shoegaze", "post-hardcore"],
    "energetic": ["punk", "post-punk", "hardcore", "math rock", "garage rock"],
    "screaming": ["screamo", "post-hardcore", "hardcore", "blackgaze"],
    "distorted": ["shoegaze", "noise rock", "grunge", "punk", "screamo"],
}
_VIBE_STOP = {
    "and", "the", "with", "for", "music", "vibe", "sound", "sounding", "like",
    "very", "super", "really", "some", "rock", "pop", "guitars", "guitar", "vocals", "drums",
}


def _extract_vibe_concepts(prompt: str) -> list[tuple[str, list[str], bool]]:
    rem = prompt.lower().strip()
    concepts: list[tuple[str, list[str], bool]] = []
    for g in sorted(_COMPOUND_GENRES, key=len, reverse=True):
        pat = r"(?<![a-z0-9])" + re.escape(g) + r"(?![a-z0-9])"
        if re.search(pat, rem):
            norm_g = g.replace("-", " ")
            pats = list(dict.fromkeys([g, norm_g, g.replace(" ", "-")]))
            concepts.append((norm_g, pats, True))
            rem = re.sub(pat, " ", rem)
    for w in re.findall(r"[a-z0-9]+", rem):
        if len(w) < 3 or w in _VIBE_STOP:
            continue
        pats = list(dict.fromkeys([w] + _VIBE_SYNONYMS.get(w, [])))
        concepts.append((w, pats, False))
    return concepts


def encode_clap_text(prompt: str) -> np.ndarray | None:
    """Encode a free-text vibe prompt into 512-D LAION-CLAP space with idle auto-unload."""
    global _CLAP_MODEL, _CLAP_PROC, _CLAP_DEVICE
    import torch
    from transformers import ClapModel, ClapProcessor

    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    try:
        with _CLAP_LOCK:
            if _CLAP_MODEL is None:
                _CLAP_DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
                _CLAP_PROC = ClapProcessor.from_pretrained(ranker.MODEL_ID, local_files_only=True)
                _CLAP_MODEL = ClapModel.from_pretrained(ranker.MODEL_ID, local_files_only=True).to(_CLAP_DEVICE)
                _CLAP_MODEL.eval()
            inputs = _CLAP_PROC(text=[prompt], return_tensors="pt", padding=True)
            inputs = {k: v.to(_CLAP_DEVICE) for k, v in inputs.items()}
            with torch.no_grad():
                out = _CLAP_MODEL.get_text_features(**inputs)
                if not isinstance(out, torch.Tensor):
                    out = out.pooler_output
                qvec = out.detach().cpu().numpy().astype(np.float32)[0]
            _schedule_clap_unload()
        qvec /= max(float(np.linalg.norm(qvec)), 1e-8)
        return qvec
    except Exception as exc:
        logger.warning("CLAP text embedding unavailable for vibe search (falling back to metadata): %s", exc)
        return None


@router.post("/api/vibe", response_model=VibeResponse)
def api_vibe(req: VibeReq) -> dict:
    """Hybrid Vibe Search: hub-corrected library-grounded CLAP audio prototypes + exact genre/tag matching
    + zero-shot LAION-CLAP text fallback + gentle Scene Graph prior (max 1 album/artist, studio-only)."""
    towers = get_towers()
    clap = towers["clap"]
    if not clap:
        raise HTTPException(status_code=400, detail="CLAP embeddings not built yet")

    con = get_con()
    triage = get_triage_map()
    bc = get_bandcamp_meta()
    dz_extra = state_store.get_deezer_cache_map()
    rows = con.execute(
        """
        with art_tags as (
            select artist_norm, string_agg(distinct lower(tag), ', ') as mb_tags
            from main_silver.dim_artist_tags
            group by 1
        )
        select
            coalesce(e.canonical_album_key, u.canonical_album_key) as k,
            coalesce(e.artist, u.artist) as artist,
            coalesce(e.album, u.album) as album,
            coalesce(e.artist_norm, u.artist_norm) as anorm,
            coalesce(u.release_year, e.musicdb_year, 0) as yr,
            coalesce(e.in_musicdb, false) as in_mdb,
            coalesce(e.total_plays, 0) as plays,
            coalesce(u.is_unheard_album, false) as unheard,
            coalesce(e.label, u.label, '') as label,
            coalesce(u.popularity, e.popularity) as pop,
            coalesce(u.best_cover_url, p.cover_big, p.cover_medium) as cover,
            p.deezer_album_id,
            coalesce(u.spotify_url, '') as sp_url,
            lower(coalesce(e.genres, '') || ', ' || coalesce(u.genres, '') || ', ' || coalesce(t.mb_tags, '')) as all_tags
        from main_gold.mart_album_engagement e
        full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
        left join main_silver.stg_album_previews p on coalesce(e.canonical_album_key, u.canonical_album_key) = p.canonical_album_key
        left join art_tags t on coalesce(e.artist_norm, u.artist_norm) = t.artist_norm
        """
    ).fetchall()
    con.close()

    meta = {r[0]: r for r in rows if r[0] in clap}
    all_vecs = np.array([clap[k]["vec"] for k in meta], dtype=np.float32)
    bg_vec = all_vecs.mean(axis=0) if len(all_vecs) else np.zeros(512, dtype=np.float32)

    # 1. Build hub-corrected contrastive CLAP audio prototypes from Finn's own library for each vibe/genre concept
    concepts = _extract_vibe_concepts(req.prompt)
    term_protos: list[tuple[str, list[str], bool, np.ndarray]] = []
    for name, pats, is_genre in concepts:
        pat_res = [re.compile(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])") for p in pats]
        heard_vecs = [
            clap[k]["vec"]
            for k, m in meta.items()
            if not m[7] and (any(rx.search(m[13]) for rx in pat_res) or name == m[3])
        ]
        all_v = [
            clap[k]["vec"]
            for k, m in meta.items()
            if any(rx.search(m[13]) for rx in pat_res) or name == m[3]
        ]
        vecs = heard_vecs if len(heard_vecs) >= 4 else all_v
        if vecs:
            proto = np.mean(vecs, axis=0) - bg_vec
            proto /= max(float(np.linalg.norm(proto)), 1e-8)
            term_protos.append((name, pats, is_genre, proto))

    # 2. Zero-shot LAION-CLAP text vector (strongest for acoustic descriptions; blended gently with grounded concepts)
    qvec = encode_clap_text(req.prompt)

    ppr_max = max((v["score"] for v in towers["ppr"].values()), default=1.0) or 1.0
    pat_compiled = [
        (name, [re.compile(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])") for p in pats], is_genre, proto)
        for name, pats, is_genre, proto in term_protos
    ]

    raw_scored: list[tuple[float, dict]] = []
    for k, m in meta.items():
        if req.unheard_only and not m[7]:
            continue
        if is_non_studio_album(m[2]) or is_rerelease_title(m[2]):
            continue
        st = triage.get(k)
        if st in ("dismissed", "sent_to_spotify", "heard", "queued") or k in bc["owned_keys"]:
            continue

        info = clap[k]
        cv = info["vec"]
        hub = float(np.dot(cv, bg_vec))
        text_sim = float(np.dot(info["raw_vec"], qvec)) if qvec is not None else 0.0
        ppr_info = towers["ppr"].get(m[3])
        ppr_norm = (ppr_info["score"] / ppr_max) if ppr_info else 0.0

        matched_labels: list[str] = []
        if pat_compiled:
            sims = [float(np.dot(cv, proto)) - 0.5 * hub for _, _, _, proto in pat_compiled]
            tag_bonus = 0.0
            for name, rxs, is_genre, _ in pat_compiled:
                if any(rx.search(m[13]) for rx in rxs):
                    tag_bonus += 0.28 if is_genre else 0.14
                    matched_labels.append(name)
            concept_sc = 0.5 * float(np.mean(sims)) + 0.5 * float(np.min(sims))
            score = concept_sc + (tag_bonus / len(pat_compiled)) + 0.18 * text_sim + 0.10 * ppr_norm
            why = (
                f"Matched {', '.join(matched_labels)} tags + CLAP audio vibe"
                if matched_labels
                else f"CLAP audio intersection for '{req.prompt}'"
            )
        else:
            score = text_sim + 0.08 * ppr_norm
            why = f"CLAP text-to-audio match for '{req.prompt}'"

        dz_id = int(m[11]) if m[11] else (dz_extra[k][0] if k in dz_extra else None)
        cov = m[10] or (dz_extra[k][1] if k in dz_extra else None)
        raw_scored.append((
            score,
            {
                "canonical_album_key": k,
                "artist": m[1],
                "artist_norm": m[3],
                "album": m[2],
                "year": int(m[4] or 0),
                "in_musicdb": bool(m[5]),
                "plays": int(m[6] or 0),
                "unheard": bool(m[7]),
                "label": m[8],
                "popularity": m[9],
                "cover_url": cov,
                "deezer_album_id": dz_id,
                "spotify_url": m[12],
                "has_clap": True,
                "on_bandcamp_wishlist": k in bc["wishlist_map"],
                "bandcamp_url": bc["url_map"].get(k) or None,
                "why": why,
                "triage_status": st,
                "vibe_score": round(max(0.0, min(0.99, (score + 0.25) / 1.15)), 4),
            },
        ))

    raw_scored.sort(key=lambda x: x[0], reverse=True)
    out_items: list[dict] = []
    seen_art: set[str] = set()
    for _, item in raw_scored:
        if item["artist_norm"] in seen_art:
            continue
        seen_art.add(item["artist_norm"])
        out_items.append(item)
        if len(out_items) >= req.top_k:
            break
    return {"prompt": req.prompt, "concepts": [c[0] for c in term_protos], "items": out_items}


@router.get("/api/label-radar", response_model=LabelRadarResponse)
def api_label_radar(
    unheard_only: bool = Query(True),
    known_artists_only: bool = Query(False),
    source: str = Query("all"),
    label: str | None = Query(None),
    limit: int = Query(100, ge=1, le=250),
) -> dict:
    """New Releases Radar: studio drops from favorite artists + watched indie labels."""
    lr_pq = get_settings().bronze_path("raw_label_radar.parquet")
    if not lr_pq.exists():
        return {
            "count": 0, "total": 0, "unheard_count": 0, "known_artist_count": 0,
            "artist_count": 0, "label_count": 0,
            "labels": [], "updated_at": None, "items": [],
        }
    triage = get_triage_map()
    bc = get_bandcamp_meta()
    con = get_con()
    cols = {r[0] for r in con.execute("describe select * from read_parquet(?)", [str(lr_pq)]).fetchall()}
    src_expr = "source_kind" if "source_kind" in cols else "'label' as source_kind"
    bc_expr = "bandcamp_url" if "bandcamp_url" in cols else "'' as bandcamp_url"
    rows = con.execute(
        f"""
        select canonical_album_key, artist, album, watched_label, spotify_label,
               label_musicdb_count, release_date, release_year, total_tracks, popularity,
               spotify_album_id, spotify_url, cover_url, deezer_album_id,
               is_unheard, in_musicdb, album_plays, artist_plays, crawled_at, {src_expr}, {bc_expr}
        from read_parquet(?)
        order by release_date desc, artist_plays desc, popularity desc
        """,
        [str(lr_pq)],
    ).fetchall()
    con.close()

    label_counts: dict[str, int] = {}
    updated_at = rows[0][18] if rows else None
    unheard_total = known_art_total = artist_feed_total = label_feed_total = 0
    items: list[dict] = []

    for r in rows:
        key = r[0]
        album_title = r[2]
        if is_non_studio_album(album_title) or is_rerelease_title(album_title):
            continue
        st = triage.get(key)
        if st in ("dismissed", "queued", "sent_to_spotify"):
            continue
        is_unheard = bool(r[14]) and st != "heard" and key not in bc["owned_keys"]
        art_plays = int(r[17] or 0)
        skind = r[19] or "label"
        row_bc_url = (r[20] or "").strip() or bc["url_map"].get(key) or ""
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
            sid = (r[10] or "").strip()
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
                "spotify_album_id": sid,
                "spotify_url": r[11] or "",
                "bandcamp_url": row_bc_url or None,
                "bandcamp_only": bool(row_bc_url and not sid),
                "on_bandcamp_wishlist": key in bc["wishlist_map"],
                "cover_url": r[12],
                "deezer_album_id": int(r[13]) if r[13] else None,
                "is_unheard": is_unheard,
                "in_musicdb": bool(r[15]),
                "album_plays": int(r[16] or 0),
                "artist_plays": art_plays,
                "triage_status": st,
            })

    labels_sorted = [{"name": k, "count": v} for k, v in sorted(label_counts.items(), key=lambda x: (-x[1], x[0]))]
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


@router.post("/api/label-radar/refresh", response_model=LabelRadarRefreshResponse)
def api_label_radar_refresh(lookback_days: int = Query(180, ge=30, le=365)) -> dict:
    import crawl_label_radar

    try:
        rows = crawl_label_radar.crawl_label_radar(lookback_days=lookback_days)
        return {"ok": True, "count": len(rows), "unheard_count": sum(1 for r in rows if r["is_unheard"])}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Label radar refresh failed: {exc}") from exc


@router.get("/api/rediscovery", response_model=RediscoveryResponse)
def api_rediscovery() -> dict:
    """Missed studio albums by favorite artists (used by Discover -> Missed by Favs) + CLAP mood revisits."""
    con = get_con()
    towers = get_towers()
    triage = get_triage_map()
    clap = towers["clap"]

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

    bc = get_bandcamp_meta()
    dz_extra = state_store.get_deezer_cache_map()
    missed_by_favorites: list[dict] = []
    seen_missed_art: dict[str, int] = {}
    for r in missed_rows:
        k = r[0]
        alb_title = r[2]
        if is_non_studio_album(alb_title) or is_rerelease_title(alb_title):
            continue
        st = triage.get(k)
        if st in ("heard", "dismissed", "queued", "sent_to_spotify") or k in bc["owned_keys"]:
            continue
        anorm = r[3]
        if seen_missed_art.get(anorm, 0) >= 2:
            continue
        seen_missed_art[anorm] = seen_missed_art.get(anorm, 0) + 1
        sid = r[7]
        dz_id = int(r[9]) if r[9] else (dz_extra[k][0] if k in dz_extra else None)
        cov = r[8] or (dz_extra[k][1] if k in dz_extra else None)
        missed_by_favorites.append({
            "canonical_album_key": k,
            "artist": r[1],
            "album": r[2],
            "year": int(r[4] or 0) if r[4] else None,
            "popularity": int(r[5] or 0) if r[5] is not None else None,
            "label": r[6] or "",
            "spotify_album_id": sid,
            "spotify_url": f"https://open.spotify.com/album/{sid}" if sid else None,
            "cover_url": cov,
            "deezer_album_id": dz_id,
            "has_clap": k in clap,
            "artist_plays": int(r[10] or 0),
            "musicdb_albums": int(r[11] or 0),
            "on_bandcamp_wishlist": k in bc["wishlist_map"],
            "bandcamp_url": bc["url_map"].get(k) or None,
            "why": f"Unheard LP by an artist you've spun {int(r[10] or 0)} times.",
            "triage_status": st,
        })
        if len(missed_by_favorites) >= 24:
            break

    return {"missed_by_favorites": missed_by_favorites}
