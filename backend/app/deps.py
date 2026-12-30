"""Shared dependencies, read-only DuckDB connection, ML tower hot-reload, and caches."""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (ROOT / "ml", ROOT / "pipelines", Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import ranker  # noqa: E402
import state_store  # noqa: E402
from config import Settings, get_settings  # noqa: E402
from logging_config import get_logger  # noqa: E402

logger = get_logger("deps")

DB_PATH = get_settings().duckdb_path
USER_AGENT = "SonicLake/3.0 (https://github.com/FinnGebauer/sonic-lake)"

_TOWERS: dict | None = None
_TOWERS_MTIME: tuple[float, ...] | None = None
_BC_META_CACHE: tuple[tuple[str, float, str, float], dict] | None = None
_VAULT_META_CACHE: tuple[tuple[str, float, str, float], dict] | None = None


def reset_caches() -> None:
    """Clear in-memory parquet/ML caches (used after config changes or in tests)."""
    global _TOWERS, _TOWERS_MTIME, _BC_META_CACHE, _VAULT_META_CACHE
    _TOWERS = None
    _TOWERS_MTIME = None
    _BC_META_CACHE = None
    _VAULT_META_CACHE = None


def get_con() -> duckdb.DuckDBPyConnection:
    """Open the analytics warehouse strictly read-only to prevent DuckDB rw/ro lock races."""
    return duckdb.connect(str(get_settings().duckdb_path), read_only=True)


def get_towers() -> dict:
    """Load ML towers with automatic mtime-based hot-reload when background pipelines refresh parquets."""
    global _TOWERS, _TOWERS_MTIME
    ml_dir = get_settings().ml_dir
    paths = (
        ml_dir / "tower_a_clap.parquet",
        ml_dir / "tower_b_ppr.parquet",
        ml_dir / "tower_c_item2vec.parquet",
        ml_dir / "tower_e_taste_twins.parquet",
    )
    sig = (str(ml_dir),) + tuple(p.stat().st_mtime if p.exists() else 0.0 for p in paths)
    if _TOWERS is None or _TOWERS_MTIME != sig:
        _TOWERS = ranker.load_towers(ml_dir=ml_dir)
        _TOWERS_MTIME = sig
    return _TOWERS


def get_triage_map() -> dict[str, str]:
    return state_store.get_triage_map()


def get_bandcamp_meta() -> dict:
    """Load owned Bandcamp collection keys, wishlist map, and exact Bandcamp album URLs (mtime-cached)."""
    global _BC_META_CACHE
    settings: Settings = get_settings()
    fan_pq = settings.bronze_path("raw_bandcamp_fan.parquet")
    wc_pq = settings.bronze_path("raw_bandcamp_wildcards.parquet")
    sig = (
        str(fan_pq),
        fan_pq.stat().st_mtime if fan_pq.exists() else 0.0,
        str(wc_pq),
        wc_pq.stat().st_mtime if wc_pq.exists() else 0.0,
    )
    if _BC_META_CACHE and _BC_META_CACHE[0] == sig:
        return _BC_META_CACHE[1]

    owned_keys: set[str] = set()
    wishlist_map: dict[str, str] = {}
    url_map: dict[str, str] = {}

    con = duckdb.connect()
    try:
        if fan_pq.exists():
            for kind, ck, url in con.execute(
                "select kind, canonical_album_key, bandcamp_url from read_parquet(?)",
                [str(fan_pq)],
            ).fetchall():
                if not ck:
                    continue
                if kind == "collection":
                    owned_keys.add(ck)
                elif kind == "wishlist":
                    wishlist_map[ck] = url or ""
                if url:
                    url_map[ck] = url
        if wc_pq.exists():
            for ck, url in con.execute(
                "select canonical_album_key, bandcamp_url from read_parquet(?)",
                [str(wc_pq)],
            ).fetchall():
                if ck and url and ck not in url_map:
                    url_map[ck] = url
    except Exception as exc:
        logger.warning("Failed reading Bandcamp parquet cache (%s, %s): %s", fan_pq.name, wc_pq.name, exc)
    finally:
        con.close()

    meta = {"owned_keys": owned_keys, "wishlist_map": wishlist_map, "url_map": url_map}
    _BC_META_CACHE = (sig, meta)
    return meta


def get_vault_meta() -> dict:
    """Load locally owned Vault albums & tracks from Bronze Parquet with mtime hot-reload."""
    global _VAULT_META_CACHE
    settings: Settings = get_settings()
    alb_pq = settings.bronze_path("raw_local_library_albums.parquet")
    trk_pq = settings.bronze_path("raw_local_library_tracks.parquet")
    sig = (
        str(alb_pq),
        alb_pq.stat().st_mtime if alb_pq.exists() else 0.0,
        str(trk_pq),
        trk_pq.stat().st_mtime if trk_pq.exists() else 0.0,
    )
    if _VAULT_META_CACHE and _VAULT_META_CACHE[0] == sig:
        return _VAULT_META_CACHE[1]

    albums_by_id: dict[str, dict] = {}
    albums_by_key: dict[str, dict] = {}
    tracks_by_album: dict[str, list[dict]] = {}
    tracks_by_id: dict[str, dict] = {}

    if alb_pq.exists():
        con = duckdb.connect()
        try:
            cols = [c[0] for c in con.execute("describe select * from read_parquet(?)", [str(alb_pq)]).fetchall()]
            for row in con.execute("select * from read_parquet(?)", [str(alb_pq)]).fetchall():
                item = dict(zip(cols, row))
                vid = item["vault_album_id"]
                ck = item["canonical_album_key"]
                albums_by_id[vid] = item
                if ck:
                    # Prefer lossless entry if duplicate keys ever exist
                    prev = albums_by_key.get(ck)
                    if prev is None or (item.get("is_lossless") and not prev.get("is_lossless")):
                        albums_by_key[ck] = item
            if trk_pq.exists():
                tcols = [c[0] for c in con.execute("describe select * from read_parquet(?)", [str(trk_pq)]).fetchall()]
                for row in con.execute(
                    "select * from read_parquet(?) order by vault_album_id, disc_num, track_num",
                    [str(trk_pq)],
                ).fetchall():
                    tr = dict(zip(tcols, row))
                    tracks_by_id[tr["track_id"]] = tr
                    tracks_by_album.setdefault(tr["vault_album_id"], []).append(tr)
        except Exception as exc:
            logger.warning("Failed reading Vault parquet cache (%s, %s): %s", alb_pq.name, trk_pq.name, exc)
        finally:
            con.close()

    meta = {
        "owned_keys": set(albums_by_key.keys()),
        "albums_by_id": albums_by_id,
        "albums_by_key": albums_by_key,
        "tracks_by_album": tracks_by_album,
        "tracks_by_id": tracks_by_id,
    }
    _VAULT_META_CACHE = (sig, meta)
    return meta


def get_spotify_user():
    """Return an authenticated SpotifyUserAPI client or raise 501."""
    import refresh_forgotten_playlist as rfp  # noqa: E402

    try:
        return rfp.SpotifyUserAPI()
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
