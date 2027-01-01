#!/usr/bin/env python3
"""Auto-Rotating Full-Album "Forgotten Obsessions" Spotify Playlist Builder.

Built for album listeners:
  - Pulls albums you once obsessed over (`mart_forgotten_obsessions`: 35+ plays across 3+ tracks,
    untouched for 2+ years) and pushes **ENTIRE ALBUMS in original tracklist order** (default: 5 full albums).
  - Sequences the albums smoothly through 512-D CLAP neural audio space so album-to-album transitions feel natural.
  - Updates ONE pinned private Spotify playlist (`Sonic Lake — Forgotten Obsessions`) in place.
  - Smart Sunday mode (`--smart-sunday`):
      1. Syncs latest ListenBrainz listens + rebuilds dbt marts.
      2. Checks if you listened to ANY album currently in the playlist (or had any new listens).
      3. If NO changes (you didn't listen to any of the current albums yet), leaves Spotify 100% untouched!
      4. If you rediscovered k of the 5 albums, graduates those k albums out and replaces ONLY those k slots
         with fresh Forgotten Obsessions (keeping the ones you haven't spun yet waiting for you!).

Usage:
  uv run python pipelines/refresh_forgotten_playlist.py --dry-run
  uv run python pipelines/refresh_forgotten_playlist.py --mode rotating --albums 5
  uv run python pipelines/refresh_forgotten_playlist.py --smart-sunday   # scheduled Sunday run
"""

from __future__ import annotations

import argparse
import base64
import datetime
import json
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import duckdb
import httpx
import numpy as np
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
for p in (ROOT / "pipelines", ROOT / "backend" / "app", ROOT / "ml"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ranker  # noqa: E402
import state_store  # noqa: E402
from text_norm import make_canonical_key, norm_text  # noqa: E402

console = Console()
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
DEFAULT_PLAYLIST_NAME = "Sonic Lake — Forgotten Obsessions"


class SpotifyUserAPI:
    """Minimal Spotify Web API client supporting user OAuth refresh + PUT/POST/GET."""

    def __init__(self) -> None:
        self.client = httpx.Client(timeout=20.0)
        self._user_token: str | None = None
        self._load_creds()

    def _load_creds(self) -> None:
        self.cid = os.environ.get("SPOTIFY_CLIENT_ID")
        self.csec = os.environ.get("SPOTIFY_CLIENT_SECRET")
        tok_env = os.environ.get("SPOTIFY_TOKEN_PATH")
        self.token_path = Path(tok_env) if tok_env else (Path.home() / ".gemini/config/skills/musicdb/scripts/spotify_token.json")

        if not (self.cid and self.csec):
            helper_dir = Path(os.environ.get("MUSICDB_SCRIPTS_DIR", str(Path.home() / ".gemini/config/skills/musicdb/scripts")))
            if (helper_dir / "musicdb.py").exists():
                if str(helper_dir) not in sys.path:
                    sys.path.insert(0, str(helper_dir))
                import musicdb  # type: ignore
                self.cid = getattr(musicdb, "SPOTIFY_CLIENT_ID", None)
                self.csec = getattr(musicdb, "SPOTIFY_CLIENT_SECRET", None)
                if not tok_env:
                    self.token_path = Path(getattr(musicdb, "SPOTIFY_TOKEN_PATH", str(self.token_path)))

        if not (self.cid and self.csec):
            raise RuntimeError(
                "Spotify credentials not configured. Set SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, "
                "and SPOTIFY_TOKEN_PATH in .env (or configure MUSICDB_SCRIPTS_DIR)."
            )

    def _auth_header(self) -> str:
        return "Basic " + base64.b64encode(f"{self.cid}:{self.csec}".encode()).decode()

    @property
    def user_token(self) -> str:
        if self._user_token:
            return self._user_token
        if not self.token_path.exists():
            raise RuntimeError(f"Spotify OAuth user token not found at {self.token_path}")
        tok = json.loads(self.token_path.read_text())
        if tok.get("expires_at", 0) > time.time() + 60 and tok.get("access_token"):
            self._user_token = tok["access_token"]
            return self._user_token
        r = self.client.post(
            "https://accounts.spotify.com/api/token",
            headers={"Authorization": self._auth_header()},
            data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]},
        )
        data = r.json()
        if "access_token" not in data:
            raise RuntimeError(f"Spotify token refresh failed: {data}")
        tok["access_token"] = data["access_token"]
        tok["expires_at"] = time.time() + int(data.get("expires_in", 3600))
        if data.get("refresh_token"):
            tok["refresh_token"] = data["refresh_token"]
        self.token_path.write_text(json.dumps(tok, indent=2))
        self._user_token = tok["access_token"]
        return self._user_token

    def req(self, method: str, path: str, payload: dict | None = None, params: dict | None = None) -> dict:
        url = f"https://api.spotify.com/v1/{path.lstrip('/')}"
        headers = {"Authorization": f"Bearer {self.user_token}"}
        last_resp = None
        for attempt in range(3):
            r = self.client.request(method, url, headers=headers, json=payload, params=params)
            last_resp = r
            if r.status_code == 429:
                wait = min(float(r.headers.get("Retry-After", "2")), 10.0)
                time.sleep(wait)
                continue
            if r.status_code in (500, 502, 503, 504) and attempt < 2:
                time.sleep(0.75 * (attempt + 1))
                continue
            break
        assert last_resp is not None
        if last_resp.status_code in (200, 201) and last_resp.text.strip():
            return last_resp.json()
        if last_resp.status_code == 204 or not last_resp.text.strip():
            return {"ok": True}
        raise RuntimeError(f"Spotify {method} /{path} HTTP {last_resp.status_code}: {last_resp.text[:240]}")

    def find_album_tracks(self, artist: str, album: str, spotify_album_id: str | None = None) -> list[dict]:
        """Return ALL album tracks in original disc/tracklist order (`id`, `uri`, `name`)."""
        alb_id = spotify_album_id
        if not alb_id:
            q = f'album:"{album}" artist:"{artist}"'
            res = self.req("GET", "search", params={"q": q, "type": "album", "limit": 3})
            items = (res.get("albums") or {}).get("items") or []
            if not items:
                res = self.req("GET", "search", params={"q": f"{artist} {album}", "type": "album", "limit": 3})
                items = (res.get("albums") or {}).get("items") or []
            if items:
                alb_id = items[0]["id"]
        if not alb_id:
            return []

        tracks: list[dict] = []
        offset = 0
        while True:
            page = self.req("GET", f"albums/{alb_id}/tracks", params={"limit": 50, "offset": offset})
            items = page.get("items") or []
            tracks.extend(t for t in items if t and t.get("uri"))
            if not page.get("next") or len(items) < 50 or len(tracks) >= 100:
                break
            offset += 50
        return tracks


def load_forgotten_pool(con: duckdb.DuckDBPyConnection, mode: str = "rotating") -> list[dict]:
    if mode == "mood":
        towers = ranker.load_towers()
        clap = towers["clap"]
        recent_rows = con.execute(
            """
            select canonical_album_key, total_plays, days_since_last_play
            from main_gold.mart_album_engagement
            where days_since_last_play is not null and days_since_last_play <= 180 and total_plays >= 5
            order by (total_plays * 1.0 / (1.0 + days_since_last_play / 30.0)) desc
            limit 45
            """
        ).fetchall()
        anchors = []
        for k, plays, dslp in recent_rows:
            if k in clap:
                w = float(np.log1p(plays)) / (1.0 + float(dslp or 0) / 45.0)
                anchors.append((clap[k]["vec"], w))
            if len(anchors) >= 14:
                break
        if anchors:
            centroid = np.zeros_like(anchors[0][0])
            for vec, w in anchors:
                centroid += w * vec
            norm_c = float(np.linalg.norm(centroid))
            if norm_c > 0:
                centroid /= norm_c
            dormant_rows = con.execute(
                """
                select e.canonical_album_key, e.artist_norm, e.artist, e.album, e.total_plays,
                       e.unique_tracks_played, e.active_months, cast(e.last_played_at as varchar),
                       e.days_since_last_play, e.in_musicdb, e.musicdb_year, e.spotify_album_id
                from main_gold.mart_album_engagement e
                where (e.total_plays >= 15 or e.in_musicdb)
                  and e.days_since_last_play is not null
                  and e.days_since_last_play >= 365
                """
            ).fetchall()
            scored = []
            for r in dormant_rows:
                ck = r[0]
                if ck not in clap:
                    continue
                v = clap[ck]["vec"]
                c_sim = float(np.dot(centroid, v))
                best_a = max(float(np.dot(av, v)) for av, _ in anchors)
                scored.append((
                    0.72 * c_sim + 0.28 * best_a,
                    {
                        "canonical_album_key": ck,
                        "artist_norm": r[1] or norm_text(r[2]),
                        "artist": r[2],
                        "album": r[3],
                        "total_plays": int(r[4] or 0),
                        "unique_tracks_played": int(r[5] or 0),
                        "active_months": int(r[6] or 0),
                        "last_played": str(r[7] or "")[:10],
                        "days_since_last_play": int(r[8] or 0),
                        "in_musicdb": bool(r[9]),
                        "musicdb_year": r[10],
                        "spotify_album_id": r[11],
                    },
                ))
            scored.sort(key=lambda x: x[0], reverse=True)
            return [item for _, item in scored[:120]]

    if mode in ("evergreen", "flash"):
        if mode == "evergreen":
            where_sql = "e.obsession_archetype in ('Evergreen Classic', 'Slow-Burn Grower') and e.days_since_last_play >= 365"
            order_sql = "case when e.obsession_archetype = 'Evergreen Classic' then 0 else 1 end, e.active_years desc, e.total_plays desc"
        else:
            where_sql = "e.obsession_archetype = 'Flash-in-the-Pan' and e.days_since_last_play >= 730"
            order_sql = "e.peak_month_share desc, e.total_plays desc"
        rows = con.execute(f"""
            select
                e.canonical_album_key,
                e.artist_norm,
                e.artist,
                e.album,
                e.total_plays,
                e.unique_tracks_played,
                e.active_months,
                cast(e.last_played_at as varchar) as last_played,
                e.days_since_last_play,
                e.in_musicdb,
                e.musicdb_year,
                e.spotify_album_id
            from main_gold.mart_album_engagement e
            where {where_sql}
            order by {order_sql}
            limit 250
        """).fetchall()
        return [
            {
                "canonical_album_key": r[0],
                "artist_norm": r[1] or norm_text(r[2]),
                "artist": r[2],
                "album": r[3],
                "total_plays": int(r[4] or 0),
                "unique_tracks_played": int(r[5] or 0),
                "active_months": int(r[6] or 0),
                "last_played": str(r[7] or "")[:10],
                "days_since_last_play": int(r[8] or 0),
                "in_musicdb": bool(r[9]),
                "musicdb_year": r[10],
                "spotify_album_id": r[11],
            }
            for r in rows
        ]

    extra_where = "and f.days_since_last_play >= 1460" if mode == "deep_cut" else ""
    rows = con.execute(f"""
        select
            f.canonical_album_key,
            d.artist_norm,
            f.artist,
            f.album,
            f.total_plays,
            f.unique_tracks_played,
            f.active_months,
            cast(f.last_played_at as varchar) as last_played,
            f.days_since_last_play,
            f.in_musicdb,
            f.musicdb_year,
            d.spotify_album_id
        from main_gold.mart_forgotten_obsessions f
        left join main_silver.dim_canonical_albums d on f.canonical_album_key = d.canonical_album_key
        where 1 = 1 {extra_where}
        order by f.total_plays desc
        limit 400
    """).fetchall()

    return [
        {
            "canonical_album_key": r[0],
            "artist_norm": r[1] or norm_text(r[2]),
            "artist": r[2],
            "album": r[3],
            "total_plays": int(r[4]),
            "unique_tracks_played": int(r[5]),
            "active_months": int(r[6]),
            "last_played": str(r[7])[:10],
            "days_since_last_play": int(r[8]),
            "in_musicdb": bool(r[9]),
            "musicdb_year": r[10],
            "spotify_album_id": r[11],
        }
        for r in rows
    ]


def select_forgotten_albums(
    pool: list[dict],
    mode: str = "rotating",
    album_count: int = 5,
    avoid_keys: set[str] | None = None,
    avoid_artists: set[str] | None = None,
    seed: int | None = None,
) -> list[dict]:
    """Select forgotten obsession albums (max 1 per artist) according to curation mode."""
    avoid_keys = avoid_keys or set()
    avoid_artists = set(avoid_artists or set())

    if mode in ("top", "mood", "evergreen", "flash"):
        selected = []
        seen_art = set(avoid_artists)
        for item in pool:
            if item["canonical_album_key"] in avoid_keys or item["artist_norm"] in seen_art:
                continue
            seen_art.add(item["artist_norm"])
            selected.append(item)
            if len(selected) >= album_count:
                break
        return selected

    rng = random.Random(seed)
    fresh = [
        x for x in pool
        if x["canonical_album_key"] not in avoid_keys and x["artist_norm"] not in avoid_artists
    ]
    if len(fresh) < album_count * 2:
        fresh = [x for x in pool if x["artist_norm"] not in avoid_artists]

    remaining = list(fresh)
    selected = []
    seen_art = set(avoid_artists)
    while remaining and len(selected) < album_count:
        weights = [math.log1p(x["total_plays"]) ** 1.4 for x in remaining]
        pick = rng.choices(remaining, weights=weights, k=1)[0]
        remaining.remove(pick)
        if pick["artist_norm"] in seen_art:
            continue
        seen_art.add(pick["artist_norm"])
        selected.append(pick)
    return selected


def sequence_by_clap(albums: list[dict], clap_lookup: dict) -> list[dict]:
    """Order full albums smoothly through 512-D CLAP space (greedy cosine nearest-neighbor)."""
    embedded = [a for a in albums if a["canonical_album_key"] in clap_lookup]
    unembedded = [a for a in albums if a["canonical_album_key"] not in clap_lookup]
    if len(embedded) <= 2:
        return albums

    mat = np.array([clap_lookup[a["canonical_album_key"]]["vec"] for a in embedded], dtype=np.float32)
    centroid = mat.mean(axis=0)
    centroid /= max(float(np.linalg.norm(centroid)), 1e-8)
    start_idx = int(np.argmax(mat @ centroid))

    ordered = [embedded[start_idx]]
    used = {start_idx}
    cur_idx = start_idx
    while len(ordered) < len(embedded):
        cur_vec = mat[cur_idx]
        best_j = -1
        best_sim = -2.0
        for j in range(len(embedded)):
            if j in used:
                continue
            sim = float(np.dot(cur_vec, mat[j]))
            if sim > best_sim:
                best_sim = sim
                best_j = j
        used.add(best_j)
        ordered.append(embedded[best_j])
        cur_idx = best_j

    return ordered + unembedded


def _fetch_live_lb_recent_albums(min_listened_at: int = 0) -> set[str]:
    """Fetch recent ListenBrainz listens (up to 500) to catch albums spun since the last DuckDB build."""
    username = os.environ.get("LISTENBRAINZ_USER", "Yndi_")
    try:
        with httpx.Client(timeout=6.0) as client:
            resp = client.get(
                f"https://api.listenbrainz.org/1/user/{username}/listens",
                params={"count": 500},
                headers={"User-Agent": "SonicLake/3.0"},
            )
            if resp.status_code != 200:
                return set()
            listens = ((resp.json() or {}).get("payload") or {}).get("listens") or []
    except Exception:
        return set()

    counts: dict[str, int] = {}
    for item in listens:
        ts = int(item.get("listened_at") or 0)
        if min_listened_at and ts <= min_listened_at:
            continue
        meta = item.get("track_metadata") or {}
        art = meta.get("artist_name") or ""
        alb = meta.get("release_name") or ""
        if art and alb:
            ck = make_canonical_key(art, alb)
            counts[ck] = counts.get(ck, 0) + 1
    # Any album with at least 2 recent listens counts as recently revisited
    return {ck for ck, n in counts.items() if n >= 2}


def run_forgotten_playlist(
    mode: str = "top",
    album_count: int = 10,
    full_albums: bool = True,
    tracks_per_album: int | None = None,
    clap_sequence: bool = True,
    update_in_place: bool = True,
    smart_skip_unchanged: bool = False,
    playlist_name: str = DEFAULT_PLAYLIST_NAME,
    dry_run: bool = False,
) -> dict:
    """Core entry point shared by CLI, Sunday schedule, and FastAPI."""
    state_store.init_state_store(duckdb_path=DB_PATH)
    con = duckdb.connect(str(DB_PATH), read_only=True)

    max_listened_at = int(
        con.execute("select coalesce(max(listened_at), 0) from main_silver.stg_listens_deduped").fetchone()[0] or 0
    )
    last_listened_at = int(state_store.get_kv("forgotten_playlist_last_listened_at") or 0)
    existing_id = state_store.get_kv("forgotten_playlist_id") if update_in_place else None
    existing_url = state_store.get_kv("forgotten_playlist_url") if update_in_place else None
    active_keys_raw = state_store.get_kv("forgotten_playlist_active_keys")
    active_keys: list[str] = json.loads(active_keys_raw) if active_keys_raw else []

    pool = load_forgotten_pool(con, mode=mode)
    pool_by_key = {a["canonical_album_key"]: a for a in pool}
    live_played_keys = _fetch_live_lb_recent_albums(min_listened_at=0)

    # Smart Sunday check: if no new listens at all OR none of the currently active albums were spun,
    # leave the Spotify playlist untouched! If some were spun, graduate ONLY those and top back up.
    kept_albums: list[dict] = []
    graduated_keys: list[str] = []
    if smart_skip_unchanged and existing_id and active_keys:
        if max_listened_at <= last_listened_at and not (set(active_keys) & live_played_keys):
            con.close()
            return {
                "skipped": True,
                "reason": "No new ListenBrainz listens since last refresh — Spotify playlist left untouched.",
                "spotify_url": existing_url,
                "active_albums": len(active_keys),
            }
        # Check which active albums received any listen after `last_listened_at` (DuckDB + live LB)
        ph = ",".join("?" for _ in active_keys)
        played_since = {
            r[0]
            for r in con.execute(
                f"""
                select distinct canonical_album_key
                from main_silver.stg_listens_deduped
                where canonical_album_key in ({ph})
                  and listened_at > ?
                """,
                [*active_keys, last_listened_at],
            ).fetchall()
        } | (set(active_keys) & live_played_keys)
        for k in active_keys:
            if k in played_since or k not in pool_by_key:
                graduated_keys.append(k)
            else:
                kept_albums.append(pool_by_key[k])

        if not graduated_keys and len(kept_albums) >= album_count:
            con.close()
            return {
                "skipped": True,
                "reason": "None of the current Forgotten Obsessions albums were listened to yet — keeping playlist as-is.",
                "spotify_url": existing_url,
                "active_albums": len(kept_albums),
            }

    con.close()

    if not pool:
        raise RuntimeError("No forgotten obsessions found in mart_forgotten_obsessions.")

    # Always exclude currently active albums, recently spun live LB albums, and the last 3 rotated batches
    # across ALL modes so manual Rotate 10 always delivers fresh records instead of repeating the same top 10.
    recent_history_keys = state_store.get_recent_forgotten_keys(last_n_batches=3)
    hard_avoid_keys = (
        {a["canonical_album_key"] for a in kept_albums}
        | set(graduated_keys)
        | (set() if smart_skip_unchanged else set(active_keys))
        | live_played_keys
    )
    avoid_keys = hard_avoid_keys | recent_history_keys
    avoid_artists = {a["artist_norm"] for a in kept_albums}
    needed = max(0, album_count - len(kept_albums))
    new_picks = select_forgotten_albums(
        pool,
        mode=mode,
        album_count=needed,
        avoid_keys=avoid_keys,
        avoid_artists=avoid_artists,
    ) if needed > 0 else []
    # If strict 3-batch cooldown leaves fewer than `needed` albums, relax history while still blocking active + live-played
    if len(new_picks) < needed:
        already_picked = {a["canonical_album_key"] for a in new_picks}
        picked_artists = avoid_artists | {a["artist_norm"] for a in new_picks}
        top_up = select_forgotten_albums(
            pool,
            mode=mode,
            album_count=needed - len(new_picks),
            avoid_keys=hard_avoid_keys | already_picked,
            avoid_artists=picked_artists,
        )
        new_picks.extend(top_up)
    albums = kept_albums + new_picks

    if clap_sequence:
        towers = ranker.load_towers()
        albums = sequence_by_clap(albums, towers["clap"])

    if dry_run:
        return {
            "dry_run": True,
            "skipped": False,
            "mode": mode,
            "full_albums": full_albums,
            "clap_sequenced": clap_sequence,
            "album_count": len(albums),
            "graduated": graduated_keys,
            "albums": [
                {
                    "artist": a["artist"],
                    "album": a["album"],
                    "plays": a["total_plays"],
                    "last_played": a["last_played"],
                    "kept": a["canonical_album_key"] in {x["canonical_album_key"] for x in kept_albums},
                }
                for a in albums
            ],
            "spotify_url": existing_url,
        }

    sp = SpotifyUserAPI()
    uris: list[str] = []
    resolved_albums: list[dict] = []
    album_summaries: list[str] = []

    for a in albums:
        sp_tracks = sp.find_album_tracks(a["artist"], a["album"], a.get("spotify_album_id"))
        if not sp_tracks:
            continue
        picks = sp_tracks if full_albums else sp_tracks[: (tracks_per_album or 2)]
        resolved_albums.append(a)
        album_summaries.append(f"{a['artist']} — {a['album']} ({len(picks)} tracks)")
        for t in picks:
            uris.append(t["uri"])

    if not uris:
        raise RuntimeError("Could not resolve any Spotify track URIs for selected forgotten albums.")

    today = datetime.date.today().isoformat()
    names_preview = " · ".join(f"{a['artist']} ({a['album']})" for a in resolved_albums[:5])
    desc = f"Sonic Lake Forgotten Obsessions ({today}) — {len(resolved_albums)} full albums: {names_preview}"[:295]

    if existing_id:
        sp.req("PUT", f"playlists/{existing_id}/tracks", payload={"uris": uris[:100]})
        for i in range(100, len(uris), 100):
            sp.req("POST", f"playlists/{existing_id}/tracks", payload={"uris": uris[i : i + 100]})
        try:
            sp.req("PUT", f"playlists/{existing_id}", payload={"name": playlist_name, "description": desc})
        except Exception:
            pass
        pl_id = existing_id
        sp_url = existing_url or f"https://open.spotify.com/playlist/{pl_id}"
        updated_existing = True
    else:
        me = sp.req("GET", "me")
        pl = sp.req(
            "POST",
            f"users/{me['id']}/playlists",
            payload={"name": playlist_name, "public": False, "description": desc},
        )
        pl_id = pl["id"]
        sp_url = (pl.get("external_urls") or {}).get("spotify") or f"https://open.spotify.com/playlist/{pl_id}"
        for i in range(0, len(uris), 100):
            sp.req("POST", f"playlists/{pl_id}/tracks", payload={"uris": uris[i : i + 100]})
        if update_in_place:
            state_store.set_kv("forgotten_playlist_id", pl_id)
            state_store.set_kv("forgotten_playlist_url", sp_url)
        updated_existing = False

    active_out_keys = [a["canonical_album_key"] for a in resolved_albums]
    state_store.set_kv("forgotten_playlist_updated_at", today)
    state_store.set_kv("forgotten_playlist_last_listened_at", str(max_listened_at))
    state_store.set_kv("forgotten_playlist_active_keys", json.dumps(active_out_keys))

    batch_id = f"{today}_{int(time.time())}"
    state_store.record_forgotten_batch(batch_id, active_out_keys)
    state_store.log_playlist_run(f"forgotten_{batch_id}", playlist_name, sp_url, len(resolved_albums))

    return {
        "dry_run": False,
        "skipped": False,
        "updated_existing": updated_existing,
        "mode": mode,
        "full_albums": full_albums,
        "clap_sequenced": clap_sequence,
        "album_count": len(resolved_albums),
        "track_count": len(uris),
        "graduated_count": len(graduated_keys),
        "albums": album_summaries,
        "spotify_url": sp_url,
        "updated_at": today,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or refresh Sonic Lake's Full-Album Forgotten Obsessions Spotify playlist")
    parser.add_argument("--mode", choices=["top", "rotating", "deep_cut", "mood", "evergreen", "flash"], default="top")
    parser.add_argument("--albums", type=int, default=10, help="Number of full forgotten albums (default: 10)")
    parser.add_argument("--highlights-tracks", type=int, default=None, help="If set, push N tracks/album instead of full albums")
    parser.add_argument("--no-clap-sequence", action="store_true", help="Disable 512-D CLAP album-to-album flow ordering")
    parser.add_argument("--new-playlist", action="store_true", help="Create a brand-new playlist instead of updating in place")
    parser.add_argument("--name", default=DEFAULT_PLAYLIST_NAME)
    parser.add_argument("--sync", action="store_true", help="Run incremental ListenBrainz sync + dbt rebuild first")
    parser.add_argument("--smart-sunday", action="store_true", help="Sync + leave playlist untouched if none of the current albums were listened to")
    parser.add_argument("--dry-run", action="store_true", help="Preview selected full albums without calling Spotify")
    args = parser.parse_args()

    if args.sync or args.smart_sunday:
        console.print("[cyan]Syncing latest ListenBrainz listens + rebuilding dbt marts...[/cyan]")
        subprocess.run([sys.executable, str(ROOT / "pipelines" / "ingest_listenbrainz.py"), "--user", "Yndi_", "--incremental"], check=True)
        dbt_bin = Path(sys.executable).parent / "dbt"
        subprocess.run([str(dbt_bin if dbt_bin.exists() else "dbt"), "run", "--profiles-dir", "."], cwd=str(ROOT / "dbt"), check=True)

    res = run_forgotten_playlist(
        mode=args.mode,
        album_count=args.albums,
        full_albums=args.highlights_tracks is None,
        tracks_per_album=args.highlights_tracks,
        clap_sequence=not args.no_clap_sequence,
        update_in_place=not args.new_playlist,
        smart_skip_unchanged=args.smart_sunday,
        playlist_name=args.name,
        dry_run=args.dry_run,
    )

    if res.get("skipped"):
        console.print(f"[yellow]⏭ Skipped:[/yellow] {res['reason']}")
        if res.get("spotify_url"):
            console.print(f"  Current playlist: {res['spotify_url']}")
        return

    if res["dry_run"]:
        tbl = Table(title=f"Dry Run: {res['album_count']} Full Forgotten Obsession Albums (CLAP-flow={res['clap_sequenced']})")
        for col in ["#", "Plays", "Last Spun", "Artist — Album", "Status"]:
            tbl.add_column(col)
        for i, a in enumerate(res["albums"], 1):
            tbl.add_row(str(i), str(a["plays"]), a["last_played"], f"{a['artist']} — {a['album']}", "Kept" if a["kept"] else "Fresh pick")
        console.print(tbl)
    else:
        verb = "Refreshed in place" if res["updated_existing"] else "Created"
        console.print(
            f"[green]✓[/green] {verb} [bold]{res['album_count']} full albums[/bold] ([bold]{res['track_count']}[/bold] tracks)!"
        )
        for line in res["albums"]:
            console.print(f"  • {line}")
        console.print(f"  Spotify URL: [link={res['spotify_url']}]{res['spotify_url']}[/link]")


if __name__ == "__main__":
    main()
