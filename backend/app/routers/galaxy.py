"""Observatory endpoints: 512-D CLAP UMAP Starfield, CLAP + Scene neighbors, Archetypes scatter, and 12-Year Timeline."""

from __future__ import annotations

import datetime

import numpy as np
from fastapi import APIRouter, Query

import state_store
from config import get_settings
from deps import get_con, get_towers, get_triage_map, get_vault_meta
from schemas import MusicDbResponse

router = APIRouter()


@router.get("/api/universe")
def api_universe() -> dict:
    """Return 2D CLAP UMAP starfield enriched with obsession archetypes."""
    con = get_con()
    towers = get_towers()
    triage = get_triage_map()
    vault = get_vault_meta()

    rows = con.execute(
        """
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
            coalesce(e.label, u.label, '') as label,
            coalesce(e.genres, u.genres, '') as genres,
            coalesce(u.popularity, e.popularity) as pop,
            coalesce(u.best_cover_url, p.cover_big, p.cover_medium) as cover,
            p.deezer_album_id,
            coalesce(e.obsession_archetype, 'Unheard') as archetype
        from main_gold.mart_album_engagement e
        full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
        left join main_silver.stg_album_previews p on coalesce(e.canonical_album_key, u.canonical_album_key) = p.canonical_album_key
        where coalesce(e.in_musicdb, false)
           or coalesce(u.is_unheard_album, false)
           or (coalesce(e.total_plays, 0) >= 10 and p.has_previews)
        """
    ).fetchall()
    con.close()

    points = []
    for r in rows:
        k = r[0]
        cinfo = towers["clap"].get(k)
        if not cinfo:
            continue
        v_alb = vault["albums_by_key"].get(k)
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
            "label": r[10],
            "genres": r[11],
            "popularity": r[12],
            "cover_url": f"/api/vault/art/{v_alb['vault_album_id']}" if (v_alb and (v_alb.get("cover_rel") or v_alb.get("has_embedded_art"))) else r[13],
            "deezer_album_id": r[14],
            "archetype": r[15],
            "umap_x": round(cinfo["umap_x"], 3),
            "umap_y": round(cinfo["umap_y"], 3),
            "triage_status": triage.get(k),
            "owned_vault": v_alb is not None,
            "vault_album_id": v_alb["vault_album_id"] if v_alb else None,
            "vault_format": v_alb["format_badge"] if v_alb else None,
            "vault_lossless": bool(v_alb.get("is_lossless")) if v_alb else False,
        })
    return {"count": len(points), "points": points}


@router.get("/api/neighbors")
def api_neighbors(key: str = Query(...), top_k: int = Query(10, ge=3, le=20)) -> dict:
    """Return unified CLAP 512-D + Scene Graph constellation neighbors for a selected star."""
    con = get_con()
    towers = get_towers()
    vault = get_vault_meta()
    anorm = key.split("::", 1)[0] if "::" in key else ""

    meta_rows = con.execute(
        """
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
        """
    ).fetchall()

    by_key = {r[0]: r for r in meta_rows}
    by_artist: dict[str, list[tuple]] = {}
    for r in meta_rows:
        by_artist.setdefault(r[3], []).append(r)

    # If a local CD/Vault album isn't CLAP-embedded yet, fall back to an embedded album by the same artist
    resolved_key = key
    used_artist_proxy = False
    if resolved_key not in towers["clap"] and anorm:
        art_cands = [r for r in (by_artist.get(anorm) or []) if r[0] in towers["clap"]]
        if art_cands:
            art_cands.sort(key=lambda x: (bool(x[6]), int(x[4] or 0)), reverse=True)
            resolved_key = art_cands[0][0]
            used_artist_proxy = True

    def _enrich_vault(ck: str) -> dict:
        v_alb = vault["albums_by_key"].get(ck)
        return {
            "owned_vault": v_alb is not None,
            "vault_album_id": v_alb["vault_album_id"] if v_alb else None,
            "vault_lossless": bool(v_alb.get("is_lossless")) if v_alb else False,
        }

    clap_nbrs: list[dict] = []
    if resolved_key in towers["clap"]:
        qv = towers["clap"][resolved_key]["vec"]
        scored = []
        for ok, info in towers["clap"].items():
            if ok in (key, resolved_key) or ok not in by_key:
                continue
            scored.append((float(np.dot(qv, info["vec"])), ok))
        scored.sort(reverse=True)
        for sc, ok in scored[:top_k]:
            m = by_key[ok]
            clap_nbrs.append({
                "key": ok, "artist": m[1], "album": m[2], "year": int(m[4] or 0),
                "unheard": bool(m[5]), "score": round(sc, 3), "layer": "clap",
                "reason": f"CLAP 512-D ({sc * 100:.0f}%)",
                **_enrich_vault(ok),
            })

    scene_nbrs: list[dict] = []
    seen_scene_keys: set[str] = {key, resolved_key}
    if anorm:
        edge_rows = con.execute(
            """
            select
                case when src_node = ? then dst_node else src_node end as other_art,
                edge_type,
                edge_weight
            from main_silver.dim_scene_graph_edges
            where (src_node = ? and dst_kind = 'artist')
               or (dst_node = ? and src_kind = 'artist')
            order by edge_weight desc
            limit 30
            """,
            [anorm, anorm, anorm],
        ).fetchall()
        for other_art, etype, ew in edge_rows:
            cands = [x for x in (by_artist.get(other_art) or []) if x[0] in towers["clap"]]
            if not cands:
                cands = list(by_artist.get(other_art) or [])
            if not cands:
                continue
            cands_sorted = sorted(cands, key=lambda x: (bool(x[6]), int(x[4] or 0)), reverse=True)
            m = cands_sorted[0]
            if m[0] in seen_scene_keys:
                continue
            seen_scene_keys.add(m[0])
            pretty_edge = {
                "lb_similar_artist": "Similar artist",
                "side_project_band": "Shared band member",
                "shared_label": "Same label",
                "studio_producer": "Same producer",
            }.get(etype, etype.replace("_", " "))
            scene_nbrs.append({
                "key": m[0], "artist": m[1], "album": m[2], "year": int(m[4] or 0),
                "unheard": bool(m[5]), "score": round(float(ew), 2), "layer": "scene",
                "reason": pretty_edge,
                **_enrich_vault(m[0]),
            })
            if len(scene_nbrs) >= 8:
                break

    con.close()
    return {
        "key": key,
        "resolved_key": resolved_key if resolved_key in towers["clap"] else None,
        "used_artist_proxy": used_artist_proxy,
        "clap": clap_nbrs,
        "scene": scene_nbrs,
    }


@router.get("/api/observatory")
def api_observatory() -> dict:
    """Unified payload for Observatory's Archetypes Scatter and 12-Year Timeline + Scene Footprint."""
    con = get_con()
    towers = get_towers()
    dz_extra = state_store.get_deezer_cache_map()

    # 1. Archetype Scatter (all albums with >= 20 plays)
    arch_rows = con.execute(
        """
        select
            e.canonical_album_key, e.artist, e.album, e.total_plays,
            e.active_years, e.active_months, e.peak_month_share,
            e.obsession_archetype, e.is_favorite, e.seen_live_flag,
            coalesce(e.label, '') as label,
            coalesce(e.musicdb_year, extract(year from e.first_played_at)::int) as yr,
            cast(e.last_played_at as varchar) as last_played,
            p.deezer_album_id,
            coalesce(p.cover_big, p.cover_medium) as cover_url
        from main_gold.mart_album_engagement e
        left join main_silver.stg_album_previews p on e.canonical_album_key = p.canonical_album_key
        where e.total_plays >= 20
        order by e.total_plays desc
        """
    ).fetchall()

    archetype_counts: dict[str, int] = {}
    scatter: list[dict] = []
    for r in arch_rows:
        ck = r[0]
        arch = r[7] or "Solid Rotation"
        archetype_counts[arch] = archetype_counts.get(arch, 0) + 1
        dz_id = int(r[13]) if r[13] else (dz_extra[ck][0] if ck in dz_extra else None)
        cov = r[14] or (dz_extra[ck][1] if ck in dz_extra else None)
        scatter.append({
            "canonical_album_key": ck,
            "artist": r[1],
            "album": r[2],
            "plays": int(r[3] or 0),
            "active_years": int(r[4] or 0),
            "active_months": int(r[5] or 0),
            "peak_month_pct": round(float(r[6] or 0) * 100),
            "archetype": arch,
            "is_fav": bool(r[8]),
            "seen_live": bool(r[9]),
            "label": r[10],
            "year": int(r[11] or 0) if r[11] else None,
            "last_played": str(r[12] or "")[:10],
            "deezer_album_id": dz_id,
            "cover_url": cov,
            "has_clap": ck in towers["clap"],
        })

    # 2. 12-Year Listening Timeline + #1 Most-Played Album per Year + Live Concerts per Year
    drift_rows = con.execute("select * from main_gold.mart_taste_drift order by listen_year").fetchall()
    drift_by_yr = {
        int(r[0]): {
            "year": int(r[0]), "plays": int(r[1] or 0), "sessions": int(r[2] or 0),
            "artists": int(r[3] or 0), "albums": int(r[4] or 0),
            "new_artists": int(r[5] or 0), "discovery_pct": float(r[6] or 0),
        }
        for r in drift_rows
    }

    top_alb_rows = con.execute(
        """
        with yr_alb as (
            select
                s.listen_year as yr,
                s.canonical_album_key as ck,
                max(s.artist) as artist,
                max(s.album) as album,
                count(*) as yr_plays
            from main_silver.int_listening_sessions s
            where s.canonical_album_key is not null and s.listen_year >= 2014
            group by 1, 2
        ),
        ranked as (
            select *, row_number() over (partition by yr order by yr_plays desc) as rn
            from yr_alb
        )
        select r.yr, r.rn, r.ck, r.artist, r.album, r.yr_plays,
               p.deezer_album_id, coalesce(p.cover_big, p.cover_medium) as cover_url,
               e.in_musicdb, e.musicdb_year, e.musicdb_rank, e.musicdb_rating, e.orig_rating_10, e.is_favorite
        from ranked r
        left join main_silver.stg_album_previews p on r.ck = p.canonical_album_key
        left join main_gold.mart_album_engagement e on r.ck = e.canonical_album_key
        where r.rn <= 10
        order by r.yr, r.rn
        """
    ).fetchall()
    top_list_by_yr: dict[int, list[dict]] = {}
    for r in top_alb_rows:
        yr = int(r[0])
        ck = r[2]
        dz_id = int(r[6]) if r[6] else (dz_extra[ck][0] if ck in dz_extra else None)
        cov = r[7] or (dz_extra[ck][1] if ck in dz_extra else None)
        top_list_by_yr.setdefault(yr, []).append({
            "rank": int(r[1]),
            "canonical_album_key": ck,
            "artist": r[3],
            "album": r[4],
            "year_plays": int(r[5] or 0),
            "deezer_album_id": dz_id,
            "cover_url": cov,
            "has_clap": ck in towers["clap"],
            "in_musicdb": bool(r[8]),
            "musicdb_year": int(r[9]) if r[9] else None,
            "musicdb_rank": int(r[10]) if r[10] is not None else None,
            "musicdb_rating": float(r[11]) if r[11] is not None else None,
            "orig_rating_10": float(r[12]) if r[12] is not None else None,
            "is_fav": bool(r[13]),
        })

    concerts_by_yr: dict[int, int] = {}
    total_concerts = 0
    concerts_pq = get_settings().bronze_path("raw_concerts.parquet")
    if concerts_pq.exists():
        for yr_str, cnt in con.execute(
            "select substr(concert_date, 1, 4), count(*) from read_parquet(?) where concert_date is not null and length(concert_date) >= 4 group by 1",
            [str(concerts_pq)],
        ).fetchall():
            if yr_str and str(yr_str).isdigit():
                concerts_by_yr[int(yr_str)] = int(cnt)
                total_concerts += int(cnt)

    yrs_present = sorted(drift_by_yr.keys())
    min_yr = yrs_present[0] if yrs_present else 2014
    max_yr = yrs_present[-1] if yrs_present else 2026
    timeline = []
    for y in range(min_yr, max_yr + 1):
        d = drift_by_yr.get(y)
        top_albs = top_list_by_yr.get(y, [])
        timeline.append({
            "year": y,
            "gap": d is None,
            "plays": d["plays"] if d else 0,
            "sessions": d["sessions"] if d else 0,
            "artists": d["artists"] if d else 0,
            "albums": d["albums"] if d else 0,
            "new_artists": d["new_artists"] if d else 0,
            "discovery_pct": d["discovery_pct"] if d else 0,
            "concerts": concerts_by_yr.get(y, 0),
            "top_album": top_albs[0] if top_albs else None,
            "top_albums": top_albs,
        })

    seen_live_artists = int(con.execute("select count(*) from main_silver.int_artists_seen_live").fetchone()[0] or 0)
    con.close()

    return {
        "archetype_counts": archetype_counts,
        "scatter": scatter,
        "timeline": timeline,
        "summary": {
            "total_concerts": total_concerts,
            "seen_live_artists": seen_live_artists,
            "evergreen_count": archetype_counts.get("Evergreen Classic", 0),
            "grower_count": archetype_counts.get("Slow-Burn Grower", 0),
        },
    }


@router.get("/api/listening-lab")
def api_listening_lab() -> dict:
    """Compact drift + archetype summary (kept for backwards compatibility)."""
    con = get_con()
    drift = [
        {
            "year": r[0], "plays": r[1], "sessions": r[2], "artists": r[3],
            "albums": r[4], "new_artists": r[5], "discovery_pct": r[6], "tracks_per_session": r[7],
        }
        for r in con.execute("select * from main_gold.mart_taste_drift order by listen_year").fetchall()
    ]
    archetypes = [
        {"archetype": r[0], "count": r[1]}
        for r in con.execute(
            "select obsession_archetype, count(*) as n from main_gold.mart_album_engagement where total_plays >= 20 group by 1 order by n desc"
        ).fetchall()
    ]
    con.close()
    return {"drift": drift, "archetypes": archetypes}


@router.get("/api/archetype-albums")
def api_archetype_albums(
    archetype: str = Query(...),
    limit: int = Query(40, ge=5, le=100),
) -> dict:
    con = get_con()
    towers = get_towers()
    dz_extra = state_store.get_deezer_cache_map()
    rows = con.execute(
        """
        select
            e.canonical_album_key, e.artist, e.album, e.total_plays,
            e.active_years, e.active_months, e.peak_month_share,
            cast(e.last_played_at as varchar) as last_played,
            coalesce(e.musicdb_year, extract(year from e.first_played_at)::int) as yr,
            p.deezer_album_id,
            coalesce(p.cover_big, p.cover_medium) as cover_url
        from main_gold.mart_album_engagement e
        left join main_silver.stg_album_previews p on e.canonical_album_key = p.canonical_album_key
        where e.obsession_archetype = ?
        order by e.total_plays desc
        limit ?
        """,
        [archetype, limit],
    ).fetchall()
    con.close()

    items = []
    for r in rows:
        ck = r[0]
        dz_id = int(r[9]) if r[9] else (dz_extra[ck][0] if ck in dz_extra else None)
        cov = r[10] or (dz_extra[ck][1] if ck in dz_extra else None)
        items.append({
            "canonical_album_key": ck,
            "artist": r[1],
            "album": r[2],
            "plays": int(r[3] or 0),
            "active_years": int(r[4] or 0),
            "active_months": int(r[5] or 0),
            "peak_month_pct": round(float(r[6] or 0) * 100),
            "last_played": str(r[7] or "")[:10],
            "year": int(r[8] or 0) if r[8] else None,
            "deezer_album_id": dz_id,
            "cover_url": cov,
            "has_clap": ck in towers["clap"],
        })
    return {"archetype": archetype, "count": len(items), "items": items}


@router.get("/api/musicdb", response_model=MusicDbResponse)
def api_musicdb() -> dict:
    """Return full MusicDB archive joined with post-release Staying Power metrics & Vault ownership."""
    con = get_con()
    vault = get_vault_meta()
    dz_extra = state_store.get_deezer_cache_map()
    current_year = datetime.date.today().year

    try:
        rows = con.execute(
            """
            with listen_splits as (
                select
                    l.canonical_album_key,
                    count(*) as total_l_plays,
                    count(distinct extract(year from l.listened_ts)::int) as l_active_years,
                    max(l.listened_ts) as l_last_played,
                    sum(case when extract(year from l.listened_ts)::int = m.musicdb_year then 1 else 0 end) as rel_yr_plays,
                    sum(case when extract(year from l.listened_ts)::int > m.musicdb_year then 1 else 0 end) as post_yr_plays
                from main_silver.stg_listens_deduped l
                join main_silver.stg_musicdb_albums m
                  on l.canonical_album_key = m.canonical_album_key
                group by 1
            )
            select
                m.canonical_album_key,
                m.musicdb_year,
                m.rank,
                m.artist,
                m.album,
                m.rating,
                m.orig_rating_10,
                coalesce(m.is_favorite, false) as is_favorite,
                coalesce(m.genres, '') as genres,
                coalesce(m.country, '') as country,
                coalesce(m.label, '') as label,
                coalesce(m.notes, '') as notes,
                coalesce(e.total_plays, ls.total_l_plays, 0) as total_plays,
                coalesce(ls.rel_yr_plays, 0) as release_year_plays,
                coalesce(ls.post_yr_plays, 0) as post_year_plays,
                coalesce(e.active_years, ls.l_active_years, 0) as active_years,
                cast(coalesce(e.last_played_at, ls.l_last_played) as varchar) as last_played,
                coalesce(e.obsession_archetype, '') as archetype,
                coalesce(e.seen_live_flag, false) as seen_live,
                coalesce(p.cover_big, p.cover_medium) as dz_cover,
                p.deezer_album_id
            from main_silver.stg_musicdb_albums m
            left join listen_splits ls on m.canonical_album_key = ls.canonical_album_key
            left join main_gold.mart_album_engagement e on m.canonical_album_key = e.canonical_album_key
            left join main_silver.stg_album_previews p on m.canonical_album_key = p.canonical_album_key
            order by m.musicdb_year desc nulls last, m.rank asc nulls last, m.artist asc
            """
        ).fetchall()
    finally:
        con.close()

    items: list[dict] = []
    years_set: set[int] = set()
    genre_counts: dict[str, int] = {}
    true_classics = sleepers = faded_hype = owned_count = 0

    for r in rows:
        ck = r[0]
        yr = int(r[1]) if r[1] is not None else None
        rank = int(r[2]) if r[2] is not None else None
        is_fav = bool(r[7])
        genres = r[8] or ""
        total_plays = int(r[12] or 0)
        rel_plays = int(r[13] or 0)
        post_plays = int(r[14] or 0)
        act_yrs = int(r[15] or 0)

        if yr is not None:
            years_set.add(yr)
        seen_g: set[str] = set()
        for raw_g in genres.split(","):
            g = raw_g.strip().lower()
            if g and g not in seen_g:
                seen_g.add(g)
                genre_counts[g] = genre_counts.get(g, 0) + 1

        # Classify Staying Power strictly against post-release longevity
        if yr is None or yr >= current_year - 1:
            sp = "recent"
        elif (post_plays >= 25 and act_yrs >= 3) or post_plays >= 50:
            sp = "true_classic"
            true_classics += 1
        elif (rank is None or rank > 12) and (post_plays >= 15 or act_yrs >= 3):
            sp = "sleeper"
            sleepers += 1
        elif ((rank is not None and rank <= 15) or is_fav) and post_plays < 8:
            sp = "faded_hype"
            faded_hype += 1
        else:
            sp = "steady"

        v_alb = vault["albums_by_key"].get(ck)
        if v_alb is not None:
            owned_count += 1
        has_local_art = bool(v_alb and (v_alb.get("cover_rel") or v_alb.get("has_embedded_art")))
        fallback_cov = r[19] or (dz_extra[ck][1] if ck in dz_extra else "")
        cov = f"/api/vault/art/{v_alb['vault_album_id']}" if has_local_art else fallback_cov
        dz_id = int(r[20]) if r[20] else (dz_extra[ck][0] if ck in dz_extra else None)

        items.append({
            "canonical_album_key": ck,
            "musicdb_year": yr,
            "rank": rank,
            "artist": r[3] or "",
            "album": r[4] or "",
            "rating": float(r[5]) if r[5] is not None else None,
            "orig_rating_10": float(r[6]) if r[6] is not None else None,
            "is_favorite": is_fav,
            "genres": genres,
            "country": r[9] or "",
            "label": r[10] or "",
            "notes": r[11] or "",
            "total_plays": total_plays,
            "release_year_plays": rel_plays,
            "post_year_plays": post_plays,
            "active_years": act_yrs,
            "last_played": str(r[16] or "")[:10],
            "archetype": r[17] or "",
            "staying_power": sp,
            "seen_live": bool(r[18]),
            "owned_vault": v_alb is not None,
            "vault_album_id": v_alb["vault_album_id"] if v_alb else None,
            "vault_lossless": bool(v_alb.get("is_lossless")) if v_alb else False,
            "vault_format": v_alb["format_badge"] if v_alb else None,
            "cover_url": cov or "",
            "deezer_album_id": dz_id,
        })

    top_genres = [
        {"name": g, "count": c}
        for g, c in sorted(genre_counts.items(), key=lambda x: (-x[1], x[0]))[:18]
    ]
    return {
        "summary": {
            "total_albums": len(items),
            "years": sorted(years_set, reverse=True),
            "true_classics": true_classics,
            "sleepers": sleepers,
            "faded_hype": faded_hype,
            "owned_count": owned_count,
            "top_genres": top_genres,
        },
        "items": items,
    }
