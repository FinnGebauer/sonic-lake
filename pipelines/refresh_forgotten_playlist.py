#!/usr/bin/env python3
"""Auto-Rotating "Forgotten Obsessions" Spotify Playlist Builder.

Pulls albums you used to obsess over (`mart_forgotten_obsessions`: 35+ plays across 3+ tracks,
untouched for 2+ years), selects YOUR own historically most-played tracks on each album from
`stg_listens_deduped`, sequences them smoothly through 512-D CLAP neural audio space (DJ flow),
and creates or updates a pinned private Spotify playlist in place.

Usage:
  uv run python pipelines/refresh_forgotten_playlist.py --dry-run
  uv run python pipelines/refresh_forgotten_playlist.py --mode rotating --albums 20 --tracks 2
  uv run python pipelines/refresh_forgotten_playlist.py --sync   # incremental LB sync + dbt first!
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
import urllib.parse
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
from text_norm import norm_text  # noqa: E402

console = Console()
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
DEFAULT_PLAYLIST_NAME = "Sonic Lake — Forgotten Obsessions"


class SpotifyUserAPI:
    """Minimal Spotify Web API client supporting user OAuth refresh + PUT/POST/GET."""

    def __init__(self) -> None:
        self.client = httpx.Client(timeout=20.0)
        self._user_token: str | None = None
        self._app_token: str | None = None
        self._load_creds()

    def _load_creds(self) -> None:
        self.cid = os.environ.get("SPOTIFY_CLIENT_ID")
        self.csec = os.environ.get("SPOTIFY_CLIENT_SECRET")
        tok_env = os.environ.get("SPOTIFY_TOKEN_PATH")
        self.token_path = Path(tok_env) if tok_env else (Path.home() / ".gemini/config/skills/musicdb/scripts/spotify_token.json")

        # Optional local helper bridge if .env doesn't duplicate Spotify client creds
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
        r = self.client.request(method, url, headers=headers, json=payload, params=params)
        if r.status_code == 429:
            wait = float(r.headers.get("Retry-After", "2"))
            time.sleep(min(wait, 10.0))
            r = self.client.request(method, url, headers=headers, json=payload, params=params)
        if r.status_code in (200, 201) and r.text.strip():
            return r.json()
        if r.status_code == 204 or not r.text.strip():
            return {"ok": True}
        raise RuntimeError(f"Spotify {method} /{path} HTTP {r.status_code}: {r.text[:240]}")

    def find_album_tracks(self, artist: str, album: str, spotify_album_id: str | None = None) -> list[dict]:
        """Return album tracks (`id`, `uri`, `name`, `popularity`) via direct ID or Spotify search."""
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

        alb = self.req("GET", f"albums/{alb_id}")
        raw_tracks = (alb.get("tracks") or {}).get("items") or []
        tids = [t["id"] for t in raw_tracks if t.get("id")][:50]
        if not tids:
            return []
        full = self.req("GET", "tracks", params={"ids": ",".join(tids)}).get("tracks") or []
        return [t for t in full if t and t.get("uri")]


def select_forgotten_albums(
    con: duckdb.DuckDBPyConnection,
    mode: str = "rotating",
    album_count: int = 20,
    avoid_keys: set[str] | None = None,
    seed: int | None = None,
) -> list[dict]:
    """Select forgotten obsession albums (max 1 per artist) according to curation mode."""
    avoid_keys = avoid_keys or set()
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
        limit 300
    """).fetchall()

    # Fetch Finn's personal top tracks per candidate album from 12-year listens
    cand_keys = [r[0] for r in rows]
    top_tracks_map: dict[str, list[tuple[str, int]]] = {}
    if cand_keys:
        ph = ",".join("?" for _ in cand_keys)
        trows = con.execute(
            f"""
            select canonical_album_key, track, count(*) as plays
            from main_silver.stg_listens_deduped
            where canonical_album_key in ({ph})
            group by canonical_album_key, track
            order by canonical_album_key, plays desc
            """,
            cand_keys,
        ).fetchall()
        for ck, trk, cnt in trows:
            lst = top_tracks_map.setdefault(ck, [])
            if len(lst) < 5:
                lst.append((trk, int(cnt)))

    pool = []
    for r in rows:
        pool.append({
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
            "personal_top_tracks": top_tracks_map.get(r[0], []),
        })

    if mode == "top":
        selected = []
        seen_art = set()
        for item in pool:
            if item["artist_norm"] in seen_art:
                continue
            seen_art.add(item["artist_norm"])
            selected.append(item)
            if len(selected) >= album_count:
                break
        return selected

    # Weighted random rotation (avoids last 2 refresh batches when enough candidates remain)
    rng = random.Random(seed)
    fresh = [x for x in pool if x["canonical_album_key"] not in avoid_keys]
    if len(fresh) < album_count * 2:
        fresh = pool

    remaining = list(fresh)
    selected = []
    seen_art = set()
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
    """Order albums smoothly through 512-D CLAP space (greedy cosine nearest-neighbor DJ flow)."""
    embedded = [a for a in albums if a["canonical_album_key"] in clap_lookup]
    unembedded = [a for a in albums if a["canonical_album_key"] not in clap_lookup]
    if len(embedded) <= 2:
        return albums

    # Start from the album closest to the batch centroid for a smooth warm opener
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


def pick_spotify_tracks_for_album(
    sp_tracks: list[dict],
    personal_top_tracks: list[tuple[str, int]],
    tracks_per_album: int = 2,
) -> list[dict]:
    """Match Finn's personal top-played tracks on Spotify first, falling back to album popularity."""
    if not sp_tracks:
        return []
    by_norm = {norm_text(t["name"]): t for t in sp_tracks}
    chosen: list[dict] = []
    seen_ids: set[str] = set()

    for trk_name, plays in personal_top_tracks:
        tn = norm_text(trk_name)
        hit = by_norm.get(tn)
        if not hit and tn:
            for kn, t in by_norm.items():
                if tn in kn or kn in tn:
                    hit = t
                    break
        if hit and hit["id"] not in seen_ids:
            seen_ids.add(hit["id"])
            chosen.append({**hit, "personal_plays": plays})
            if len(chosen) >= tracks_per_album:
                return chosen

    for t in sorted(sp_tracks, key=lambda x: int(x.get("popularity") or 0), reverse=True):
        if t["id"] not in seen_ids:
            seen_ids.add(t["id"])
            chosen.append({**t, "personal_plays": None})
            if len(chosen) >= tracks_per_album:
                break
    return chosen


def run_forgotten_playlist(
    mode: str = "rotating",
    album_count: int = 20,
    tracks_per_album: int = 2,
    clap_sequence: bool = True,
    update_in_place: bool = True,
    playlist_name: str = DEFAULT_PLAYLIST_NAME,
    dry_run: bool = False,
) -> dict:
    """Core entry point shared by CLI and FastAPI `POST /api/spotify/forgotten-playlist`."""
    state_store.init_state_store(duckdb_path=DB_PATH)
    avoid = state_store.get_recent_forgotten_keys(last_n_batches=2) if mode == "rotating" else set()

    con = duckdb.connect(str(DB_PATH), read_only=True)
    albums = select_forgotten_albums(con, mode=mode, album_count=album_count, avoid_keys=avoid)
    con.close()

    if not albums:
        raise RuntimeError("No forgotten obsessions found in mart_forgotten_obsessions.")

    if clap_sequence:
        towers = ranker.load_towers()
        albums = sequence_by_clap(albums, towers["clap"])

    if dry_run:
        preview_tracks = []
        for a in albums:
            top_t = [t[0] for t in a["personal_top_tracks"][:tracks_per_album]]
            preview_tracks.append({
                "artist": a["artist"],
                "album": a["album"],
                "plays": a["total_plays"],
                "last_played": a["last_played"],
                "tracks": top_t,
            })
        return {
            "dry_run": True,
            "mode": mode,
            "clap_sequenced": clap_sequence,
            "album_count": len(albums),
            "albums": preview_tracks,
            "spotify_url": state_store.get_kv("forgotten_playlist_url"),
        }

    sp = SpotifyUserAPI()
    uris: list[str] = []
    chosen_tracks: list[str] = []
    resolved_albums: list[dict] = []

    for a in albums:
        sp_tracks = sp.find_album_tracks(a["artist"], a["album"], a.get("spotify_album_id"))
        picks = pick_spotify_tracks_for_album(sp_tracks, a["personal_top_tracks"], tracks_per_album=tracks_per_album)
        if not picks:
            continue
        resolved_albums.append(a)
        for p in picks:
            uris.append(p["uri"])
            psuffix = f" ({p['personal_plays']}p)" if p.get("personal_plays") else ""
            chosen_tracks.append(f"{a['artist']} — {p['name']}{psuffix}")

    if not uris:
        raise RuntimeError("Could not resolve any Spotify track URIs for selected forgotten albums.")

    today = datetime.date.today().isoformat()
    desc = (
        f"Auto-curated by Sonic Lake ({today}) · {len(resolved_albums)} forgotten obsessions "
        f"(35+ plays, 2y+ untouched) · mode={mode}" + (" · CLAP DJ-flow" if clap_sequence else "")
    )

    existing_id = state_store.get_kv("forgotten_playlist_id") if update_in_place else None
    existing_url = state_store.get_kv("forgotten_playlist_url") if update_in_place else None

    if existing_id:
        # Replace tracks in place so Finn can keep one pinned rotating Spotify playlist!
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

    state_store.set_kv("forgotten_playlist_updated_at", today)
    batch_id = f"{today}_{int(time.time())}"
    state_store.record_forgotten_batch(batch_id, [a["canonical_album_key"] for a in resolved_albums])
    state_store.log_playlist_run(f"forgotten_{batch_id}", playlist_name, sp_url, len(resolved_albums))

    return {
        "dry_run": False,
        "updated_existing": updated_existing,
        "mode": mode,
        "clap_sequenced": clap_sequence,
        "album_count": len(resolved_albums),
        "track_count": len(uris),
        "tracks": chosen_tracks,
        "spotify_url": sp_url,
        "updated_at": today,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or refresh Sonic Lake's auto-rotating Forgotten Obsessions Spotify playlist")
    parser.add_argument("--mode", choices=["rotating", "top", "deep_cut"], default="rotating")
    parser.add_argument("--albums", type=int, default=20, help="Number of forgotten albums (default: 20)")
    parser.add_argument("--tracks", type=int, default=2, help="Personal top tracks per album (default: 2)")
    parser.add_argument("--no-clap-sequence", action="store_true", help="Disable 512-D CLAP DJ-flow sequencing")
    parser.add_argument("--new-playlist", action="store_true", help="Create a brand-new playlist instead of updating in place")
    parser.add_argument("--name", default=DEFAULT_PLAYLIST_NAME)
    parser.add_argument("--sync", action="store_true", help="Run incremental ListenBrainz sync + dbt rebuild first")
    parser.add_argument("--dry-run", action="store_true", help="Preview selected albums & personal top tracks without calling Spotify")
    args = parser.parse_args()

    if args.sync:
        console.print("[cyan]Syncing latest ListenBrainz listens + rebuilding dbt marts...[/cyan]")
        subprocess.run([sys.executable, str(ROOT / "pipelines" / "ingest_listenbrainz.py"), "--user", "Yndi_", "--incremental"], check=True)
        subprocess.run(["dbt", "run", "--profiles-dir", "."], cwd=str(ROOT / "dbt"), check=True)

    res = run_forgotten_playlist(
        mode=args.mode,
        album_count=args.albums,
        tracks_per_album=args.tracks,
        clap_sequence=not args.no_clap_sequence,
        update_in_place=not args.new_playlist,
        playlist_name=args.name,
        dry_run=args.dry_run,
    )

    if res["dry_run"]:
        tbl = Table(title=f"Dry Run: Forgotten Obsessions ({res['mode']}, CLAP-flow={res['clap_sequenced']})")
        for col in ["#", "Plays", "Last Spun", "Artist — Album", "Your Top Tracks"]:
            tbl.add_column(col)
        for i, a in enumerate(res["albums"], 1):
            tbl.add_row(str(i), str(a["plays"]), a["last_played"], f"{a['artist']} — {a['album']}", ", ".join(a["tracks"]))
        console.print(tbl)
    else:
        verb = "Refreshed in place" if res["updated_existing"] else "Created"
        console.print(f"[green]✓[/green] {verb} [bold]{res['track_count']}[/bold] tracks across [bold]{res['album_count']}[/bold] forgotten obsessions!")
        console.print(f"  Spotify URL: [link={res['spotify_url']}]{res['spotify_url']}[/link]")


if __name__ == "__main__":
    main()
