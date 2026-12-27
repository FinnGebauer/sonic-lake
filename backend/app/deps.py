"""Shared dependencies, read-only DuckDB connection, ML tower hot-reload, and caches."""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
from dotenv import load_dotenv
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT / ".env")
for _p in (ROOT / "ml", ROOT / "pipelines", Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import ranker  # noqa: E402
import state_store  # noqa: E402

DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
USER_AGENT = "SonicLake/3.0 (https://github.com/FinnGebauer/sonic-lake)"

_TOWERS: dict | None = None
_TOWERS_MTIME: tuple[float, ...] | None = None
_BC_META_CACHE: tuple[tuple[float, float], dict] | None = None


def get_con() -> duckdb.DuckDBPyConnection:
    """Open the analytics warehouse strictly read-only to prevent DuckDB rw/ro lock races."""
    return duckdb.connect(str(DB_PATH), read_only=True)


def get_towers() -> dict:
    """Load ML towers with automatic mtime-based hot-reload when background pipelines refresh parquets."""
    global _TOWERS, _TOWERS_MTIME
    paths = (ranker.CLAP_PATH, ranker.PPR_PATH, ranker.I2V_PATH, ranker.TWINS_PATH)
    sig = tuple(p.stat().st_mtime if p.exists() else 0.0 for p in paths)
    if _TOWERS is None or _TOWERS_MTIME != sig:
        _TOWERS = ranker.load_towers()
        _TOWERS_MTIME = sig
    return _TOWERS


def get_triage_map() -> dict[str, str]:
    return state_store.get_triage_map()


def get_bandcamp_meta() -> dict:
    """Load owned Bandcamp collection keys, wishlist map, and exact Bandcamp album URLs (mtime-cached)."""
    global _BC_META_CACHE
    fan_pq = ROOT / "data" / "bronze" / "raw_bandcamp_fan.parquet"
    wc_pq = ROOT / "data" / "bronze" / "raw_bandcamp_wildcards.parquet"
    sig = (
        fan_pq.stat().st_mtime if fan_pq.exists() else 0.0,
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
                f"select kind, canonical_album_key, bandcamp_url from read_parquet('{fan_pq}')"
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
                f"select canonical_album_key, bandcamp_url from read_parquet('{wc_pq}')"
            ).fetchall():
                if ck and url and ck not in url_map:
                    url_map[ck] = url
    except Exception:
        pass
    finally:
        con.close()

    meta = {"owned_keys": owned_keys, "wishlist_map": wishlist_map, "url_map": url_map}
    _BC_META_CACHE = (sig, meta)
    return meta


def get_spotify_user():
    """Return an authenticated SpotifyUserAPI client or raise 501."""
    import refresh_forgotten_playlist as rfp  # noqa: E402

    try:
        return rfp.SpotifyUserAPI()
    except RuntimeError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
