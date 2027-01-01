"""Owned Local Music Vault endpoints: library listing, lossless byte-range streaming, art/booklets, scrobbling, and ownership audit."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Iterator

import duckdb
import httpx
import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import ingest_vault
import state_store
from config import get_settings
from deps import USER_AGENT, get_bandcamp_meta, get_con, get_towers, get_vault_meta
from logging_config import get_logger
from routers.discover import _extract_vibe_concepts, encode_clap_text
from schemas import (
    VaultAuditResponse,
    VaultLibraryResponse,
    VaultRescanResponse,
    VaultScrobbleResponse,
)

router = APIRouter()
logger = get_logger("vault")

AUDIO_MIME = {
    ".flac": "audio/flac",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".wav": "audio/wav",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
}


class ScrobbleRequest(BaseModel):
    track_id: str
    mode: str = "playing_now"  # "playing_now" | "single"
    listened_at: int | None = None


class VaultVibeRequest(BaseModel):
    prompt: str
    top_k: int = 40


@router.post("/api/vault/vibe")
def api_vault_vibe(req: VaultVibeRequest) -> dict:
    """Rank owned Vault albums by 512-D CLAP mood/vibe similarity + genre/tag grounding."""
    prompt = (req.prompt or "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Vibe prompt required")

    towers = get_towers()
    clap = towers["clap"]
    if not clap:
        raise HTTPException(status_code=400, detail="CLAP embeddings not built yet")

    vault = get_vault_meta()
    albums_by_id = vault["albums_by_id"]

    # Gather artist-level MusicBrainz/MusicDB tags to supplement embedded Vault genres
    tag_map: dict[str, str] = {}
    con = get_con()
    try:
        for an, tags in con.execute(
            """
            select artist_norm, string_agg(distinct lower(tag), ', ')
            from main_silver.dim_artist_tags
            where artist_norm is not null
            group by 1
            """
        ).fetchall():
            if an and tags:
                tag_map[an] = tags
    except Exception:
        pass
    finally:
        con.close()

    embedded_albums: list[tuple[str, dict, str]] = []
    for vid, a in albums_by_id.items():
        ck = a.get("canonical_album_key") or ""
        if ck not in clap:
            continue
        an = a.get("artist_norm") or ""
        tags = f"{(a.get('genre') or '').lower()}, {tag_map.get(an, '')}"
        embedded_albums.append((vid, a, tags))

    if not embedded_albums:
        return {"prompt": prompt, "count": 0, "embedded_vault_albums": 0, "items": []}

    all_vecs = np.array([clap[a["canonical_album_key"]]["vec"] for _, a, _ in embedded_albums], dtype=np.float32)
    bg_vec = all_vecs.mean(axis=0)

    concepts = _extract_vibe_concepts(prompt)
    pat_compiled: list[tuple[str, list[re.Pattern[str]], bool, np.ndarray]] = []
    for name, pats, is_genre in concepts:
        rxs = [re.compile(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])") for p in pats]
        vecs = [
            clap[a["canonical_album_key"]]["vec"]
            for _, a, tags in embedded_albums
            if any(rx.search(tags) for rx in rxs) or name == (a.get("artist_norm") or "")
        ]
        if len(vecs) >= 3:
            proto = np.mean(vecs, axis=0) - bg_vec
            proto /= max(float(np.linalg.norm(proto)), 1e-8)
            pat_compiled.append((name, rxs, is_genre, proto))

    qvec = encode_clap_text(prompt)

    scored: list[tuple[float, dict]] = []
    for vid, a, tags in embedded_albums:
        ck = a["canonical_album_key"]
        info = clap[ck]
        cv = info["vec"]
        hub = float(np.dot(cv, bg_vec))
        text_sim = float(np.dot(info["raw_vec"], qvec)) if qvec is not None else 0.0

        matched: list[str] = []
        if pat_compiled:
            sims = [float(np.dot(cv, proto)) - 0.5 * hub for _, _, _, proto in pat_compiled]
            tag_bonus = 0.0
            for name, rxs, is_genre, _ in pat_compiled:
                if any(rx.search(tags) for rx in rxs):
                    tag_bonus += 0.25 if is_genre else 0.12
                    matched.append(name)
            concept_sc = 0.5 * float(np.mean(sims)) + 0.5 * float(np.min(sims))
            score = concept_sc + (tag_bonus / len(pat_compiled)) + 0.22 * text_sim
        else:
            score = text_sim

        scored.append((
            score,
            {
                "vault_album_id": vid,
                "canonical_album_key": ck,
                "vibe_score": round(max(0.0, min(0.99, (score + 0.25) / 1.15)), 4),
                "matched": matched,
            },
        ))

    scored.sort(key=lambda x: x[0], reverse=True)
    top_k = max(1, min(100, int(req.top_k or 40)))
    items = [item for _, item in scored[:top_k]]
    return {
        "prompt": prompt,
        "count": len(items),
        "embedded_vault_albums": len(embedded_albums),
        "items": items,
    }


def _ensure_in_vault(path: Path) -> Path:
    resolved = path.resolve()
    vault_library_root = get_settings().vault_library_dir
    try:
        resolved.relative_to(vault_library_root)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Path outside Vault library") from exc
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Vault file not found")
    return resolved


def _iter_file_range(path: Path, start: int, end: int, chunk_size: int = 256 * 1024) -> Iterator[bytes]:
    with open(path, "rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            chunk = f.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.get("/api/vault/albums", response_model=VaultLibraryResponse)
def api_vault_albums() -> dict:
    """Return all owned local Vault albums enriched with DuckDB listening stats, tracks, and booklets."""
    vault = get_vault_meta()
    towers = get_towers()
    dz_extra = state_store.get_deezer_cache_map()

    eng_map: dict[str, dict] = {}
    artist_genres_map: dict[str, str] = {}
    con = get_con()
    try:
        rows = con.execute(
            """
            select
                e.canonical_album_key,
                e.total_plays,
                e.in_musicdb,
                e.is_favorite,
                e.obsession_archetype,
                cast(e.last_played_at as varchar) as last_played,
                e.seen_live_flag,
                coalesce(e.label, '') as label,
                coalesce(e.genres, '') as genres,
                coalesce(p.cover_big, p.cover_medium) as dz_cover
            from main_gold.mart_album_engagement e
            left join main_silver.stg_album_previews p on e.canonical_album_key = p.canonical_album_key
            """
        ).fetchall()
        for r in rows:
            eng_map[r[0]] = {
                "plays": int(r[1] or 0),
                "in_musicdb": bool(r[2]),
                "is_fav": bool(r[3]),
                "archetype": r[4] or "",
                "last_played": str(r[5] or "")[:10],
                "seen_live": bool(r[6]),
                "label": r[7] or "",
                "genres": r[8] or "",
                "dz_cover": r[9] or "",
            }
        # Enrich artist-level genres from MusicDB & MusicBrainz artist tags so owned albums
        # without an exact album-key hit still get clean genre filters.
        try:
            for an, g_raw in con.execute(
                """
                select artist_norm, string_agg(distinct genres, ', ')
                from main_silver.stg_musicdb_albums
                where artist_norm is not null and genres is not null and length(genres) > 0
                group by 1
                """
            ).fetchall():
                dedup = list(dict.fromkeys(x.strip() for x in (g_raw or "").split(",") if x.strip()))
                if dedup:
                    artist_genres_map[an] = ", ".join(dedup[:3])
        except Exception as exc:
            logger.debug("Skipping MusicDB artist genre fallback: %s", exc)
        try:
            for an, t_raw in con.execute(
                """
                select artist_norm, string_agg(tag, ', ' order by tag_votes desc)
                from main_silver.dim_artist_tags
                where artist_norm is not null
                  and lower(tag) not in ('seen live', 'favorites', 'usa', 'uk', 'american', 'british', 'english')
                group by 1
                """
            ).fetchall():
                if an not in artist_genres_map and t_raw:
                    dedup = list(dict.fromkeys(x.strip() for x in t_raw.split(",") if x.strip()))
                    if dedup:
                        artist_genres_map[an] = ", ".join(dedup[:3])
        except Exception as exc:
            logger.debug("Skipping dim_artist_tags genre fallback: %s", exc)
    finally:
        con.close()

    albums_out = []
    total_bytes = 0
    total_tracks = 0
    total_duration_s = 0.0
    lossless_count = 0

    for vid, a in vault["albums_by_id"].items():
        ck = a["canonical_album_key"]
        eng = eng_map.get(ck, {})
        raw_extras = json.loads(a.get("extras_json") or "[]")
        extras = []
        for idx, ex in enumerate(raw_extras):
            extras.append({
                "idx": idx,
                "name": ex["name"],
                "kind": ex["kind"],
                "size_bytes": ex["size_bytes"],
                "url": f"/api/vault/extra/{vid}/{idx}",
            })

        has_local_art = bool(a.get("cover_rel")) or bool(a.get("has_embedded_art"))
        fallback_cover = eng.get("dz_cover") or (dz_extra[ck][1] if ck in dz_extra else "")
        cover_url = f"/api/vault/art/{vid}" if has_local_art else fallback_cover

        tracks = []
        for t in vault["tracks_by_album"].get(vid, []):
            tracks.append({
                "id": t["track_id"],
                "disc_num": int(t["disc_num"] or 1),
                "track_num": int(t["track_num"] or 0),
                "title": t["title"],
                "artist": t["artist"],
                "duration_s": float(t["duration_s"] or 0),
                "codec": t["codec"],
                "bit_depth": int(t["bit_depth"] or 16),
                "sample_rate": int(t["sample_rate"] or 44100),
                "bitrate_kbps": int(t["bitrate_kbps"] or 0),
                "size_bytes": int(t["size_bytes"] or 0),
                "stream_url": f"/api/vault/stream/{t['track_id']}",
                "preview": f"/api/vault/stream/{t['track_id']}",
            })

        is_lossless = bool(a.get("is_lossless"))
        if is_lossless:
            lossless_count += 1
        total_bytes += int(a.get("total_bytes") or 0)
        total_tracks += len(tracks)
        total_duration_s += float(a.get("total_duration_s") or 0)

        albums_out.append({
            "vault_album_id": vid,
            "canonical_album_key": ck,
            "artist": a["artist"],
            "album": a["album"],
            "year": int(a["year"]) if a.get("year") else None,
            "folder_rel": a["folder_rel"],
            "track_count": len(tracks),
            "total_duration_s": float(a.get("total_duration_s") or 0),
            "total_bytes": int(a.get("total_bytes") or 0),
            "primary_format": a["primary_format"],
            "is_lossless": is_lossless,
            "bit_depth": int(a.get("bit_depth") or 16),
            "sample_rate": int(a.get("sample_rate") or 44100),
            "format_badge": a["format_badge"],
            "cover_url": cover_url,
            "extras": extras,
            "booklet_count": int(a.get("booklet_count") or 0),
            "added_at": float(a.get("added_at") or 0),
            "tracks": tracks,
            "plays": eng.get("plays", 0),
            "in_musicdb": eng.get("in_musicdb", False),
            "is_fav": eng.get("is_fav", False),
            "archetype": eng.get("archetype", ""),
            "last_played": eng.get("last_played", ""),
            "seen_live": eng.get("seen_live", False),
            "label": eng.get("label", ""),
            "genres": (
                ingest_vault.normalize_genres(eng.get("genres"), max_tags=2)
                or ingest_vault.normalize_genres(a.get("genre"), max_tags=2)
                or ingest_vault.normalize_genres(artist_genres_map.get(a.get("artist_norm") or ""), max_tags=2)
            ),
            "has_clap": ck in towers["clap"],
        })

    albums_out.sort(key=lambda x: (x["artist"].lower(), x["year"] or 0, x["album"].lower()))

    settings = get_settings()
    return {
        "summary": {
            "total_albums": len(albums_out),
            "lossless_count": lossless_count,
            "lossy_count": len(albums_out) - lossless_count,
            "total_tracks": total_tracks,
            "total_bytes": total_bytes,
            "total_duration_s": round(total_duration_s, 1),
            "vault_path": str(settings.vault_library_dir),
            "inbox_path": str(settings.vault_inbox_dir),
            "listenbrainz_scrobble_ready": bool(os.getenv("LISTENBRAINZ_TOKEN")),
        },
        "albums": albums_out,
    }


@router.post("/api/vault/rescan", response_model=VaultRescanResponse)
def api_vault_rescan() -> dict:
    """Re-index configured Vault Library into Bronze Parquet on demand."""
    n_alb, n_trk = ingest_vault.ingest_vault(get_settings().vault_dir, workers=6)
    return {"ok": True, "albums": n_alb, "tracks": n_trk}


@router.get("/api/vault/stream/{track_id}")
def api_vault_stream(track_id: str, request: Request):
    """Stream lossless FLAC or MP3 audio with HTTP 206 byte-range support for scrubbing & gapless preloading."""
    vault = get_vault_meta()
    tr = vault["tracks_by_id"].get(track_id)
    if not tr:
        raise HTTPException(status_code=404, detail="Track not found in Vault")

    file_path = _ensure_in_vault(Path(tr["file_abs"]))
    file_size = file_path.stat().st_size
    media_type = AUDIO_MIME.get(file_path.suffix.lower(), "application/octet-stream")

    range_header = request.headers.get("range")
    if range_header and range_header.startswith("bytes="):
        spec = range_header.split("=", 1)[1].split(",", 1)[0].strip()
        start_s, _, end_s = spec.partition("-")
        try:
            start = int(start_s) if start_s else 0
            end = int(end_s) if end_s else file_size - 1
        except ValueError as exc:
            raise HTTPException(status_code=416, detail="Invalid range header") from exc
        start = max(0, start)
        end = min(file_size - 1, end)
        if start > end or start >= file_size:
            raise HTTPException(status_code=416, detail="Requested range not satisfiable")
        content_len = end - start + 1
        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_len),
            "Cache-Control": "private, max-age=3600",
        }
        return StreamingResponse(
            _iter_file_range(file_path, start, end),
            status_code=206,
            media_type=media_type,
            headers=headers,
        )

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(file_size),
        "Cache-Control": "private, max-age=3600",
    }
    return StreamingResponse(
        _iter_file_range(file_path, 0, file_size - 1),
        status_code=200,
        media_type=media_type,
        headers=headers,
    )


@router.get("/api/vault/art/{vault_album_id}")
def api_vault_art(vault_album_id: str):
    """Serve album cover from disk or extract embedded cover art from track 1 on demand."""
    vault = get_vault_meta()
    alb = vault["albums_by_id"].get(vault_album_id)
    if not alb:
        raise HTTPException(status_code=404, detail="Vault album not found")

    settings = get_settings()
    if alb.get("cover_rel"):
        cover_path = _ensure_in_vault(settings.vault_library_dir / alb["cover_rel"])
        mime, _ = mimetypes.guess_type(str(cover_path))
        return FileResponse(
            cover_path,
            media_type=mime or "image/jpeg",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    # Extract embedded cover art from first track with attached_pic and cache on disk
    art_cache_dir = settings.vault_art_cache_dir
    art_cache_dir.mkdir(parents=True, exist_ok=True)
    cached = art_cache_dir / f"{vault_album_id}.jpg"
    if cached.exists() and cached.stat().st_size > 0:
        return FileResponse(cached, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})

    tracks = vault["tracks_by_album"].get(vault_album_id, [])
    src_track = next((t for t in tracks if t.get("has_attached_pic")), None)
    if not src_track:
        raise HTTPException(status_code=404, detail="No cover art found")

    src_path = _ensure_in_vault(Path(src_track["file_abs"]))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src_path), "-an", "-vframes", "1", str(cached)],
        check=False,
        capture_output=True,
    )
    if cached.exists() and cached.stat().st_size > 0:
        return FileResponse(cached, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
    raise HTTPException(status_code=404, detail="Could not extract embedded cover art")


@router.get("/api/vault/extra/{vault_album_id}/{idx}")
def api_vault_extra(vault_album_id: str, idx: int):
    """Serve PDF booklets, jacket scans, and liner notes inline."""
    vault = get_vault_meta()
    alb = vault["albums_by_id"].get(vault_album_id)
    if not alb:
        raise HTTPException(status_code=404, detail="Vault album not found")
    extras = json.loads(alb.get("extras_json") or "[]")
    if idx < 0 or idx >= len(extras):
        raise HTTPException(status_code=404, detail="Extra file index out of range")
    file_path = _ensure_in_vault(get_settings().vault_library_dir / extras[idx]["rel_path"])
    mime, _ = mimetypes.guess_type(str(file_path))
    return FileResponse(
        file_path,
        media_type=mime or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{file_path.name}"'},
    )


@router.post("/api/vault/scrobble", response_model=VaultScrobbleResponse)
def api_vault_scrobble(req: ScrobbleRequest) -> dict:
    """Submit playing_now or completed listen to ListenBrainz directly from Sonic Lake's local player."""
    token = os.getenv("LISTENBRAINZ_TOKEN", "").strip()
    if not token:
        return {"ok": False, "skipped": True, "reason": "No LISTENBRAINZ_TOKEN configured in .env"}

    vault = get_vault_meta()
    tr = vault["tracks_by_id"].get(req.track_id)
    if not tr:
        raise HTTPException(status_code=404, detail="Track not found in Vault")

    listen_type = "single" if req.mode == "single" else "playing_now"
    entry: dict = {
        "track_metadata": {
            "artist_name": tr["artist"],
            "track_name": tr["title"],
            "release_name": tr["album"],
            "additional_info": {
                "media_player": "Sonic Lake",
                "submission_client": "Sonic Lake Vault",
                "submission_client_version": "3.0",
                "duration_ms": int(round(float(tr.get("duration_s") or 0) * 1000)),
                "tracknumber": int(tr.get("track_num") or 0),
            },
        }
    }
    if listen_type == "single":
        entry["listened_at"] = int(req.listened_at or time.time())

    payload = {"listen_type": listen_type, "payload": [entry]}
    try:
        r = httpx.post(
            "https://api.listenbrainz.org/1/submit-listens",
            json=payload,
            headers={
                "Authorization": f"Token {token}",
                "User-Agent": USER_AGENT,
            },
            timeout=6.0,
        )
        return {"ok": r.status_code == 200, "status_code": r.status_code, "mode": listen_type}
    except Exception as exc:
        return {"ok": False, "reason": str(exc), "mode": listen_type}


@router.get("/api/vault/audit", response_model=VaultAuditResponse)
def api_vault_audit() -> dict:
    """'If I Quit Spotify Tomorrow' Ownership Audit: coverage scores, MP3 upgrades, Bandcamp diff, and Buy/Rip Next."""
    vault = get_vault_meta()
    bc = get_bandcamp_meta()
    dz_extra = state_store.get_deezer_cache_map()
    owned_keys = vault["owned_keys"]

    con = get_con()
    try:
        rows = con.execute(
            """
            select
                e.canonical_album_key,
                e.artist,
                e.album,
                e.total_plays,
                e.active_years,
                e.in_musicdb,
                e.is_favorite,
                e.obsession_archetype,
                coalesce(e.label, '') as label,
                coalesce(e.musicdb_year, extract(year from e.first_played_at)::int) as yr,
                coalesce(p.cover_big, p.cover_medium) as cover_url
            from main_gold.mart_album_engagement e
            left join main_silver.stg_album_previews p on e.canonical_album_key = p.canonical_album_key
            order by e.total_plays desc
            """
        ).fetchall()
    finally:
        con.close()

    mdb_total = 0
    mdb_owned = 0
    fav_total = 0
    fav_owned = 0
    ev_total = 0
    ev_owned = 0
    top100_owned = 0

    eng_by_key: dict[str, dict] = {}
    buy_rip_candidates: list[dict] = []

    for idx, r in enumerate(rows):
        ck, artist, album, plays, yrs, in_mdb, is_fav, arch, label, yr, cover = r
        plays_i = int(plays or 0)
        is_owned = ck in owned_keys
        cov = cover or (dz_extra[ck][1] if ck in dz_extra else "")
        rec = {
            "canonical_album_key": ck,
            "artist": artist,
            "album": album,
            "plays": plays_i,
            "active_years": int(yrs or 0),
            "in_musicdb": bool(in_mdb),
            "is_fav": bool(is_fav),
            "archetype": arch or "",
            "label": label or "",
            "year": int(yr) if yr else None,
            "cover_url": cov,
            "bandcamp_url": bc["url_map"].get(ck, ""),
            "in_bandcamp_collection": ck in bc["owned_keys"],
        }
        eng_by_key[ck] = rec

        if idx < 100 and is_owned:
            top100_owned += 1
        if in_mdb:
            mdb_total += 1
            if is_owned:
                mdb_owned += 1
        if is_fav:
            fav_total += 1
            if is_owned:
                fav_owned += 1
        if arch == "Evergreen Classic":
            ev_total += 1
            if is_owned:
                ev_owned += 1

        if not is_owned and (is_fav or arch == "Evergreen Classic" or plays_i >= 45):
            priority = (
                (120 if is_fav else 0)
                + (80 if arch == "Evergreen Classic" else 35 if arch == "Slow-Burn Grower" else 0)
                + (50 if ck in bc["owned_keys"] else 0)
                + min(plays_i, 300)
            )
            buy_rip_candidates.append({**rec, "priority": priority})

    buy_rip_candidates.sort(key=lambda x: x["priority"], reverse=True)

    # Bandcamp "Paid / High-Signal, Not Downloaded Yet" (filtering out unplayed NYP noise)
    bc_not_downloaded_high: list[dict] = []
    bc_nyp_quiet_count = 0
    fan_pq = get_settings().bronze_path("raw_bandcamp_fan.parquet")
    if fan_pq.exists():
        bcon = duckdb.connect()
        try:
            bc_rows = bcon.execute(
                "select canonical_album_key, artist, album, bandcamp_url from read_parquet(?) where kind = 'collection'",
                [str(fan_pq)],
            ).fetchall()
            seen_bc: set[str] = set()
            for ck, art, alb, url in bc_rows:
                if not ck or ck in owned_keys or ck in seen_bc:
                    continue
                seen_bc.add(ck)
                eng = eng_by_key.get(ck)
                if eng and (eng["in_musicdb"] or eng["is_fav"] or eng["plays"] >= 10):
                    bc_not_downloaded_high.append({
                        **eng,
                        "bandcamp_url": url or eng.get("bandcamp_url") or "",
                    })
                else:
                    bc_nyp_quiet_count += 1
        except Exception as exc:
            logger.warning("Failed reading Bandcamp fan collection for ownership audit (%s): %s", fan_pq.name, exc)
        finally:
            bcon.close()
    bc_not_downloaded_high.sort(key=lambda x: (x["is_fav"], x["in_musicdb"], x["plays"]), reverse=True)

    # MP3 albums in Vault awaiting FLAC / CD rip upgrade
    mp3_upgrades = []
    for vid, a in vault["albums_by_id"].items():
        if not a.get("is_lossless"):
            ck = a["canonical_album_key"]
            eng = eng_by_key.get(ck, {})
            has_local_art = bool(a.get("cover_rel")) or bool(a.get("has_embedded_art"))
            mp3_upgrades.append({
                "vault_album_id": vid,
                "canonical_album_key": ck,
                "artist": a["artist"],
                "album": a["album"],
                "year": int(a["year"]) if a.get("year") else None,
                "format_badge": a["format_badge"],
                "plays": eng.get("plays", 0),
                "is_fav": eng.get("is_fav", False),
                "in_musicdb": eng.get("in_musicdb", False),
                "cover_url": f"/api/vault/art/{vid}" if has_local_art else eng.get("cover_url", ""),
                "bandcamp_url": bc["url_map"].get(ck, ""),
            })
    mp3_upgrades.sort(key=lambda x: (x["is_fav"], x["plays"], x["artist"].lower()), reverse=True)

    total_vault = len(vault["albums_by_id"])
    lossless_vault = sum(1 for a in vault["albums_by_id"].values() if a.get("is_lossless"))

    def pct(num: int, den: int) -> float:
        return round((num / den) * 100, 1) if den > 0 else 0.0

    return {
        "scores": {
            "vault_albums": total_vault,
            "vault_lossless": lossless_vault,
            "vault_lossless_pct": pct(lossless_vault, total_vault),
            "musicdb_owned": mdb_owned,
            "musicdb_total": mdb_total,
            "musicdb_pct": pct(mdb_owned, mdb_total),
            "fav_owned": fav_owned,
            "fav_total": fav_total,
            "fav_pct": pct(fav_owned, fav_total),
            "top100_owned": top100_owned,
            "top100_total": min(100, len(rows)),
            "evergreen_owned": ev_owned,
            "evergreen_total": ev_total,
            "evergreen_pct": pct(ev_owned, ev_total),
        },
        "mp3_upgrades": mp3_upgrades,
        "bandcamp_missing_high_signal": bc_not_downloaded_high[:25],
        "bandcamp_quiet_nyp_count": bc_nyp_quiet_count,
        "buy_or_rip_next": buy_rip_candidates[:30],
    }
