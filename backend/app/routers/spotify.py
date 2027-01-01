"""Spotify Full-Album Cockpit endpoints: playlists, snapshot-cached albums, live ListenBrainz graduation, direct add/remove/promote, search, and Forgotten Obsessions rotation."""

from __future__ import annotations

import datetime
import time
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import state_store
from config import get_settings
from deps import USER_AGENT, get_con, get_spotify_user
from logging_config import get_logger
from text_norm import make_canonical_key, norm_text

router = APIRouter()
logger = get_logger("spotify")

_GERMAN_MONTHS = [
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]
_PLAYLISTS_CACHE: tuple[float, dict] | None = None
_LB_LIVE_CACHE: tuple[float, list[tuple[str, str, str]]] | None = None
_SPOTIFY_UID_CACHE: str | None = None


def _get_spotify_uid(sp) -> str:
    global _SPOTIFY_UID_CACHE
    if _SPOTIFY_UID_CACHE:
        return _SPOTIFY_UID_CACHE
    me = sp.req("GET", "me")
    _SPOTIFY_UID_CACHE = me["id"]
    return _SPOTIFY_UID_CACHE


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
    mark_heard_keys: list[str] = []
    bounced_keys: list[str] = []


class PromoteAlbumReq(BaseModel):
    spotify_album_id: str | None = None
    canonical_album_key: str | None = None
    target_playlist_id: str
    artist: str = ""
    album: str = ""


class ForgottenPlaylistReq(BaseModel):
    mode: Literal["top", "rotating", "deep_cut", "mood", "evergreen", "flash"] = "top"
    album_count: int = 10
    full_albums: bool = True
    tracks_per_album: int | None = None
    clap_sequence: bool = True
    update_in_place: bool = True
    smart_skip_unchanged: bool = False
    playlist_name: str = "Sonic Lake — Forgotten Obsessions"
    dry_run: bool = False


def _append_album_tracks_dedup(sp, playlist_id: str, uris: list[str]) -> tuple[int, int]:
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


def _fetch_live_lb_listens(username: str | None = None, force: bool = False) -> tuple[list[tuple[str, str, str]], bool]:
    global _LB_LIVE_CACHE
    username = username or get_settings().listenbrainz_user
    now = time.time()
    if not force and _LB_LIVE_CACHE and _LB_LIVE_CACHE[0] > now:
        return _LB_LIVE_CACHE[1], True
    try:
        with httpx.Client(timeout=6.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(f"https://api.listenbrainz.org/1/user/{username}/listens", params={"count": 500})
            if resp.status_code != 200:
                return (_LB_LIVE_CACHE[1] if _LB_LIVE_CACHE else []), False
            raw = ((resp.json() or {}).get("payload") or {}).get("listens") or []
            parsed: list[tuple[str, str, str]] = []
            for item in raw:
                meta = item.get("track_metadata") or {}
                art = meta.get("artist_name") or ""
                alb = meta.get("release_name") or ""
                trk = meta.get("track_name") or ""
                an = norm_text(art)
                tn = norm_text(trk)
                ck = make_canonical_key(art, alb) if art and alb else ""
                if an:
                    parsed.append((an, ck, tn))
            _LB_LIVE_CACHE = (now + 300.0, parsed)
            return parsed, True
    except Exception as exc:
        logger.warning("Live ListenBrainz fetch failed for user %s: %s", username, exc)
        return (_LB_LIVE_CACHE[1] if _LB_LIVE_CACHE else []), False


@router.post("/api/spotify/forgotten-playlist")
def api_forgotten_playlist(req: ForgottenPlaylistReq) -> dict:
    """Create or rotate Forgotten Obsessions (Top / Weighted / Deep Cuts / CLAP Mood Revisits)."""
    global _PLAYLISTS_CACHE
    import refresh_forgotten_playlist

    try:
        res = refresh_forgotten_playlist.run_forgotten_playlist(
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
        pl_id = state_store.get_kv("forgotten_playlist_id")
        if pl_id:
            state_store.invalidate_playlist_cache(pl_id)
        _PLAYLISTS_CACHE = None
        return res
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc


@router.get("/api/spotify/playlists")
def api_spotify_playlists(refresh: bool = Query(False)) -> dict:
    global _PLAYLISTS_CACHE
    now = time.time()
    if not refresh and _PLAYLISTS_CACHE and _PLAYLISTS_CACHE[0] > now:
        return _PLAYLISTS_CACHE[1]

    sp = get_spotify_user()
    uid = _get_spotify_uid(sp)

    cached_counts = state_store.get_all_playlist_album_counts()
    owned: list[dict] = []
    offset = 0
    while offset < 150:
        page = sp.req("GET", "me/playlists", params={"limit": 50, "offset": offset})
        items = page.get("items") or []
        for p in items:
            if not p or (p.get("owner") or {}).get("id") != uid:
                continue
            pid = p["id"]
            snap = p.get("snapshot_id") or ""
            cc = cached_counts.get(pid)
            alb_cnt = cc["album_count"] if (cc and (not snap or cc["snapshot_id"] == snap)) else None
            owned.append({
                "id": pid,
                "name": p["name"],
                "snapshot_id": snap,
                "tracks_total": int((p.get("tracks") or {}).get("total") or 0),
                "album_count": alb_cnt,
                "url": (p.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/playlist/{pid}",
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

    owned_names_low = {p["name"].strip().lower() for p in owned}
    suggested_create: list[dict] = []
    cur_mon_name = f"{cur_mon_de} {cur_yr}"
    next_mon_name = f"{next_mon_de} {next_month_date.year}"
    if cur_mon_name.lower() not in owned_names_low and today.month != 12:
        suggested_create.append({"name": cur_mon_name, "kind": "month"})
    if today.day >= 20 and next_mon_name.lower() not in owned_names_low:
        suggested_create.append({"name": next_mon_name, "kind": "month"})
    best_next_name = f"Best of {next_month_date.year}"
    if best_next_name.lower() not in owned_names_low and ((today.month == 12 and today.day >= 20) or next_month_date.year == cur_yr):
        suggested_create.append({"name": best_next_name, "kind": "best_of"})

    payload = {
        "pinned": {"current_month": current_month, "need_to_listen": need_to_listen, "best_of": best_of},
        "suggested_create": suggested_create,
        "playlists": owned,
    }
    _PLAYLISTS_CACHE = (now + 120.0, payload)
    return payload


@router.post("/api/spotify/playlists/create")
def api_spotify_create_playlist(req: CreatePlaylistReq) -> dict:
    global _PLAYLISTS_CACHE
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Playlist name required")
    sp = get_spotify_user()
    uid = _get_spotify_uid(sp)
    pl = sp.req(
        "POST",
        f"users/{uid}/playlists",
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


@router.get("/api/spotify/playlist/{playlist_id}/albums")
def api_spotify_playlist_albums(
    playlist_id: str,
    refresh_lb: bool = Query(False),
    force_spotify: bool = Query(False),
) -> dict:
    sp = get_spotify_user()

    cache_hit = False
    snap_id = ""
    raw_albums: list[dict] = []
    total_tracks = 0

    try:
        meta_hdr = sp.req("GET", f"playlists/{playlist_id}", params={"fields": "snapshot_id,tracks.total"})
        snap_id = meta_hdr.get("snapshot_id") or ""
    except Exception as exc:
        logger.warning("Failed fetching Spotify snapshot_id for playlist %s: %s", playlist_id, exc)
        snap_id = ""

    cached = None if force_spotify else state_store.get_playlist_cache(playlist_id)
    if cached and snap_id and cached["snapshot_id"] == snap_id:
        cache_hit = True
        raw_albums = [dict(a) for a in cached["albums"]]
        total_tracks = cached["total_tracks"]
    else:
        albums_order: list[str] = []
        albums_map: dict[str, dict] = {}
        offset = 0
        try:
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
                        album_name = alb.get("name") or ""
                        imgs = alb.get("images") or []
                        rdate = alb.get("release_date") or ""
                        albums_order.append(aid)
                        albums_map[aid] = {
                            "spotify_album_id": aid,
                            "canonical_album_key": make_canonical_key(artist, album_name),
                            "artist_norm": norm_text(artist),
                            "artist": artist,
                            "album": album_name,
                            "year": rdate[:4] if len(rdate) >= 4 else "",
                            "release_date": rdate,
                            "album_total_tracks": int(alb.get("total_tracks") or 0),
                            "cover_url": imgs[0]["url"] if imgs else "",
                            "spotify_url": (alb.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/album/{aid}",
                            "added_at": (row.get("added_at") or "")[:10],
                            "track_count": 0,
                            "track_uris": [],
                            "track_norms": [],
                        }
                    albums_map[aid]["track_count"] += 1
                    albums_map[aid]["track_uris"].append(uri)
                    tn = norm_text(trk.get("name") or "")
                    if tn and tn not in albums_map[aid]["track_norms"]:
                        albums_map[aid]["track_norms"].append(tn)
                if not page.get("next") or len(items) < 100:
                    break
                offset += 100
        except RuntimeError as exc:
            if cached:
                logger.warning("Spotify fetch failed for %s (%s) — serving cached snapshot", playlist_id, exc)
                cache_hit = True
                raw_albums = [dict(a) for a in cached["albums"]]
                total_tracks = cached["total_tracks"]
            else:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
        else:
            raw_albums = [albums_map[aid] for aid in reversed(albums_order)]
            if snap_id:
                state_store.set_playlist_cache(playlist_id, snap_id, len(raw_albums), total_tracks, raw_albums)

    art_norms = sorted({a.get("artist_norm") or norm_text(a["artist"]) for a in raw_albums if a.get("artist")})
    tracks_by_artist: dict[str, set[str]] = {}
    tracks_by_album: dict[str, set[str]] = {}
    plays_by_album: dict[str, int] = {}
    plays_by_artist_track: dict[tuple[str, str], int] = {}
    musicdb_keys: set[str] = set()
    dz_map: dict[str, int] = {}

    con = get_con()
    if art_norms:
        ph = ",".join("?" for _ in art_norms)
        for an, ck, tn, cnt in con.execute(
            f"select artist_norm, canonical_album_key, track_norm, count(*) from main_silver.stg_listens_deduped where artist_norm in ({ph}) group by 1, 2, 3",
            art_norms,
        ).fetchall():
            if an and tn:
                tracks_by_artist.setdefault(an, set()).add(tn)
                plays_by_artist_track[(an, tn)] = plays_by_artist_track.get((an, tn), 0) + int(cnt or 0)
            if ck and tn:
                tracks_by_album.setdefault(ck, set()).add(tn)
                plays_by_album[ck] = plays_by_album.get(ck, 0) + int(cnt or 0)

    alb_keys = [a["canonical_album_key"] for a in raw_albums if a.get("canonical_album_key")]
    if alb_keys:
        kph = ",".join("?" for _ in alb_keys)
        musicdb_keys = {
            r[0]
            for r in con.execute(
                f"select canonical_album_key from main_silver.stg_musicdb_albums where canonical_album_key in ({kph})",
                alb_keys,
            ).fetchall()
        }
        dz_map = {
            r[0]: int(r[1])
            for r in con.execute(
                f"select canonical_album_key, deezer_album_id from main_silver.stg_album_previews where has_previews and canonical_album_key in ({kph})",
                alb_keys,
            ).fetchall()
            if r[1]
        }
    con.close()

    dz_extra = state_store.get_deezer_cache_map()
    live_listens, lb_live_synced = _fetch_live_lb_listens(force=refresh_lb)
    art_set = set(art_norms)
    for an, ck, tn in live_listens:
        if an not in art_set:
            continue
        if tn:
            tracks_by_artist.setdefault(an, set()).add(tn)
            plays_by_artist_track[(an, tn)] = plays_by_artist_track.get((an, tn), 0) + 1
        if ck and tn:
            tracks_by_album.setdefault(ck, set()).add(tn)
            plays_by_album[ck] = plays_by_album.get(ck, 0) + 1

    albums = []
    graduated_count = 0
    for src in raw_albums:
        a = dict(src)
        ck = a["canonical_album_key"]
        an = a.pop("artist_norm", None) or norm_text(a["artist"])
        pl_tnorms = set(a.pop("track_norms", None) or [])

        matched_by_name = len(pl_tnorms & tracks_by_artist.get(an, set())) if pl_tnorms else 0
        matched_by_album = len(tracks_by_album.get(ck, set()))
        played_tracks = min(a["track_count"], max(matched_by_name, matched_by_album))
        name_plays = sum(plays_by_artist_track.get((an, tn), 0) for tn in pl_tnorms)
        tot_plays = max(plays_by_album.get(ck, 0), name_plays)
        pct = round(100 * min(1.0, played_tracks / max(1, a["track_count"]))) if a["track_count"] else 0
        graduated = pct >= 60
        full_spins = max(1, round(tot_plays / max(1, a["track_count"]))) if graduated else 0
        if graduated:
            graduated_count += 1
            state_store.record_album_outcome(
                ck,
                "spun_multi" if full_spins >= 2 else "spun_once",
                artist=a["artist"],
                album=a["album"],
            )
        a["played_tracks"] = played_tracks
        a["total_plays"] = tot_plays
        a["full_spins"] = full_spins
        a["completion_pct"] = pct
        a["graduated"] = graduated
        a["in_musicdb"] = ck in musicdb_keys
        a["deezer_album_id"] = dz_map.get(ck) or (dz_extra[ck][0] if ck in dz_extra else None)
        albums.append(a)

    return {
        "playlist_id": playlist_id,
        "snapshot_id": snap_id,
        "cache_hit": cache_hit,
        "total_tracks": total_tracks,
        "album_count": len(albums),
        "graduated_count": graduated_count,
        "lb_live_synced": lb_live_synced,
        "albums": albums,
    }


@router.post("/api/spotify/playlist/{playlist_id}/add-album")
def api_spotify_playlist_add_album(playlist_id: str, req: AddAlbumReq) -> dict:
    global _PLAYLISTS_CACHE
    sp = get_spotify_user()
    tracks = sp.find_album_tracks(req.artist, req.album, req.spotify_album_id)
    if not tracks:
        raise HTTPException(status_code=404, detail="Could not resolve Spotify tracks for this album")
    uris = [t["uri"] for t in tracks]
    added, skipped = _append_album_tracks_dedup(sp, playlist_id, uris)
    ckey = req.canonical_album_key or (make_canonical_key(req.artist, req.album) if req.artist and req.album else None)
    if ckey:
        state_store.set_triage(ckey, "sent_to_spotify", req.artist or None, req.album or None)
    state_store.invalidate_playlist_cache(playlist_id)
    _PLAYLISTS_CACHE = None
    return {
        "ok": True,
        "playlist_id": playlist_id,
        "tracks_added": added,
        "skipped_dupes": skipped,
        "spotify_url": f"https://open.spotify.com/playlist/{playlist_id}",
    }


@router.post("/api/spotify/playlist/{playlist_id}/remove-album")
def api_spotify_playlist_remove_album(playlist_id: str, req: RemoveAlbumReq) -> dict:
    global _PLAYLISTS_CACHE
    uris = [u for u in req.track_uris if u]
    if not uris:
        raise HTTPException(status_code=400, detail="No track URIs provided")
    sp = get_spotify_user()
    for i in range(0, len(uris), 100):
        sp.req("DELETE", f"playlists/{playlist_id}/tracks", payload={"tracks": [{"uri": u} for u in uris[i : i + 100]]})
    for ckey in req.mark_heard_keys:
        if ckey:
            state_store.set_triage(ckey, "heard")
    for ckey in req.bounced_keys:
        if ckey:
            state_store.record_album_outcome(ckey, "bounced")
    state_store.invalidate_playlist_cache(playlist_id)
    _PLAYLISTS_CACHE = None
    return {"ok": True, "playlist_id": playlist_id, "removed_tracks": len(uris)}


@router.post("/api/spotify/playlist/promote-album")
def api_spotify_promote_album(req: PromoteAlbumReq) -> dict:
    ckey = req.canonical_album_key or (make_canonical_key(req.artist, req.album) if req.artist and req.album else None)
    if ckey:
        state_store.record_album_outcome(ckey, "best_of", artist=req.artist or None, album=req.album or None)
    return api_spotify_playlist_add_album(
        req.target_playlist_id,
        AddAlbumReq(
            spotify_album_id=req.spotify_album_id,
            canonical_album_key=ckey,
            artist=req.artist,
            album=req.album,
        ),
    )


@router.get("/api/spotify/search-albums")
def api_spotify_search_albums(q: str = Query(..., min_length=2)) -> dict:
    sp = get_spotify_user()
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
            "cover_url": imgs[0]["url"] if imgs else "",
            "spotify_url": (alb.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/album/{alb['id']}",
        })
    out.sort(key=lambda x: (x["album_type"] == "album", x["total_tracks"] >= 5), reverse=True)
    return {"count": len(out), "items": out}
