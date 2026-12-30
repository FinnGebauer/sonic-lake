"""Durable, isolated SQLite state store for Sonic Lake user triage & playlist runs.

Stored separately from the rebuildable DuckDB analytics warehouse (`data/sonic_lake.duckdb`)
so `dbt run` or full warehouse rebuilds can never overwrite user ratings, and so the FastAPI
server opens DuckDB strictly `read_only=True` (eliminating DuckDB single-process rw/ro races).

Every triage mutation also mirrors a human-readable snapshot to `data/user_triage_backup.json`.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from config import get_settings
from logging_config import get_logger

logger = get_logger("state_store")

_INITIAL_SETTINGS = get_settings()
ROOT = _INITIAL_SETTINGS.repo_root
DATA_DIR = _INITIAL_SETTINGS.data_dir
STATE_DB_PATH = _INITIAL_SETTINGS.state_db_path
BACKUP_JSON_PATH = _INITIAL_SETTINGS.triage_backup_path
CONCERT_RSVP_BACKUP_PATH = _INITIAL_SETTINGS.concert_rsvp_backup_path
OUTCOMES_BACKUP_PATH = _INITIAL_SETTINGS.outcomes_backup_path
SEEN_LIVE_BACKUP_PATH = _INITIAL_SETTINGS.seen_live_backup_path
MUSICDB_PENDING_PATH = _INITIAL_SETTINGS.musicdb_pending_path


def _db(db_path: Path | None) -> Path:
    return db_path if db_path is not None else get_settings().state_db_path


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    resolved = _db(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(resolved), timeout=10.0)
    con.execute("PRAGMA journal_mode=WAL")
    con.row_factory = sqlite3.Row
    return con


def init_state_store(
    duckdb_path: Path | None = None,
    db_path: Path | None = None,
    backup_path: Path | None = None,
) -> None:
    """Create SQLite state tables and perform one-time migration from legacy DuckDB app_state."""
    resolved_db = _db(db_path)
    resolved_backup = backup_path if backup_path is not None else get_settings().triage_backup_path
    with _connect(resolved_db) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS user_triage (
                canonical_album_key TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                artist TEXT,
                album TEXT,
                updated_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS playlist_runs (
                run_id TEXT PRIMARY KEY,
                playlist_name TEXT,
                spotify_url TEXT,
                album_count INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS app_kv (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS forgotten_playlist_history (
                batch_id TEXT NOT NULL,
                canonical_album_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (batch_id, canonical_album_key)
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS concert_rsvp (
                show_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                artist TEXT,
                venue TEXT,
                event_date TEXT,
                updated_at TEXT NOT NULL
            )
        """)
        _ensure_v23_tables(con)

        existing = con.execute("SELECT COUNT(*) FROM user_triage").fetchone()[0]
        if existing == 0 and duckdb_path and duckdb_path.exists():
            _migrate_from_duckdb(con, duckdb_path)
            _write_backup(con, resolved_backup)


def _migrate_from_duckdb(sqlite_con: sqlite3.Connection, duckdb_path: Path) -> None:
    try:
        import duckdb

        dcon = duckdb.connect(str(duckdb_path), read_only=True)
        try:
            rows = dcon.execute("""
                select canonical_album_key, status, artist, album, cast(updated_at as varchar)
                from app_state.user_triage
            """).fetchall()
            for r in rows:
                sqlite_con.execute(
                    """
                    INSERT OR IGNORE INTO user_triage (canonical_album_key, status, artist, album, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (r[0], r[1], r[2], r[3], r[4] or _now_iso()),
                )
        except Exception as exc:
            logger.debug("Skipping legacy DuckDB user_triage migration: %s", exc)
        try:
            runs = dcon.execute("""
                select run_id, playlist_name, spotify_url, album_count, cast(created_at as varchar)
                from app_state.playlist_runs
            """).fetchall()
            for r in runs:
                sqlite_con.execute(
                    """
                    INSERT OR IGNORE INTO playlist_runs (run_id, playlist_name, spotify_url, album_count, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (r[0], r[1], r[2], r[3], r[4] or _now_iso()),
                )
        except Exception as exc:
            logger.debug("Skipping legacy DuckDB playlist_runs migration: %s", exc)
        dcon.close()
    except Exception as exc:
        logger.warning("Legacy DuckDB state migration failed for %s: %s", duckdb_path, exc)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_backup(con: sqlite3.Connection, backup_path: Path | None = None) -> None:
    target = backup_path if backup_path is not None else get_settings().triage_backup_path
    rows = con.execute(
        "SELECT canonical_album_key, status, artist, album, updated_at FROM user_triage ORDER BY updated_at DESC"
    ).fetchall()
    payload = [dict(r) for r in rows]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False))


def get_triage_map(db_path: Path | None = None) -> dict[str, str]:
    db_path = _db(db_path)
    if not db_path.exists():
        return {}
    with _connect(db_path) as con:
        rows = con.execute("SELECT canonical_album_key, status FROM user_triage").fetchall()
        return {r["canonical_album_key"]: r["status"] for r in rows}


def get_dismissed_keys(db_path: Path | None = None) -> list[str]:
    db_path = _db(db_path)
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        rows = con.execute("SELECT canonical_album_key FROM user_triage WHERE status = 'dismissed'").fetchall()
        return [r["canonical_album_key"] for r in rows]


def get_positive_keys(limit: int = 30, db_path: Path | None = None) -> list[str]:
    """Return recently saved/queued album keys (most recent first) for positive Rocchio steering."""
    db_path = _db(db_path)
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        rows = con.execute(
            """
            SELECT canonical_album_key
            FROM user_triage
            WHERE status IN ('sent_to_spotify', 'queued')
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        return [r["canonical_album_key"] for r in rows]


def get_triage_rows(
    statuses: Iterable[str] | None = None,
    db_path: Path | None = None,
) -> list[dict]:
    db_path = _db(db_path)
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        if statuses:
            st_list = list(statuses)
            ph = ",".join("?" for _ in st_list)
            rows = con.execute(
                f"SELECT canonical_album_key, status, artist, album, updated_at FROM user_triage WHERE status IN ({ph}) ORDER BY updated_at DESC",
                st_list,
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT canonical_album_key, status, artist, album, updated_at FROM user_triage ORDER BY updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]


def set_triage(
    canonical_album_key: str,
    status: str,
    artist: str | None = None,
    album: str | None = None,
    db_path: Path | None = None,
    backup_path: Path | None = None,
) -> None:
    db_path = _db(db_path)
    now = _now_iso()
    with _connect(db_path) as con:
        if status == "clear":
            con.execute("DELETE FROM user_triage WHERE canonical_album_key = ?", (canonical_album_key,))
        else:
            con.execute(
                """
                INSERT INTO user_triage (canonical_album_key, status, artist, album, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(canonical_album_key) DO UPDATE SET
                    status = excluded.status,
                    artist = COALESCE(excluded.artist, user_triage.artist),
                    album = COALESCE(excluded.album, user_triage.album),
                    updated_at = excluded.updated_at
                """,
                (canonical_album_key, status, artist, album, now),
            )
        _write_backup(con, backup_path)


def log_playlist_run(
    run_id: str,
    playlist_name: str,
    spotify_url: str,
    album_count: int,
    db_path: Path | None = None,
) -> None:
    with _connect(_db(db_path)) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO playlist_runs (run_id, playlist_name, spotify_url, album_count, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (run_id, playlist_name, spotify_url, album_count, _now_iso()),
        )


def get_kv(key: str, default: str | None = None, db_path: Path | None = None) -> str | None:
    db_path = _db(db_path)
    if not db_path.exists():
        return default
    with _connect(db_path) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS app_kv (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        row = con.execute("SELECT v FROM app_kv WHERE k = ?", (key,)).fetchone()
        return row["v"] if row else default


def set_kv(key: str, value: str, db_path: Path | None = None) -> None:
    with _connect(_db(db_path)) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS app_kv (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        con.execute(
            "INSERT OR REPLACE INTO app_kv (k, v, updated_at) VALUES (?, ?, ?)",
            (key, value, _now_iso()),
        )


def get_recent_forgotten_keys(last_n_batches: int = 2, db_path: Path | None = None) -> set[str]:
    db_path = _db(db_path)
    if not db_path.exists():
        return set()
    with _connect(db_path) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS forgotten_playlist_history (
                batch_id TEXT NOT NULL,
                canonical_album_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (batch_id, canonical_album_key)
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS concert_rsvp (
                show_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                artist TEXT,
                venue TEXT,
                event_date TEXT,
                updated_at TEXT NOT NULL
            )
        """)
        _ensure_v23_tables(con)
        batches = [
            r["batch_id"]
            for r in con.execute(
                "SELECT DISTINCT batch_id FROM forgotten_playlist_history ORDER BY created_at DESC LIMIT ?",
                (int(last_n_batches),),
            ).fetchall()
        ]
        if not batches:
            return set()
        ph = ",".join("?" for _ in batches)
        rows = con.execute(
            f"SELECT DISTINCT canonical_album_key FROM forgotten_playlist_history WHERE batch_id IN ({ph})",
            batches,
        ).fetchall()
        return {r["canonical_album_key"] for r in rows}


def record_forgotten_batch(batch_id: str, album_keys: Iterable[str], db_path: Path | None = None) -> None:
    now = _now_iso()
    with _connect(_db(db_path)) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS forgotten_playlist_history (
                batch_id TEXT NOT NULL,
                canonical_album_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (batch_id, canonical_album_key)
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS concert_rsvp (
                show_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                artist TEXT,
                venue TEXT,
                event_date TEXT,
                updated_at TEXT NOT NULL
            )
        """)
        _ensure_v23_tables(con)
        for k in album_keys:
            con.execute(
                "INSERT OR IGNORE INTO forgotten_playlist_history (batch_id, canonical_album_key, created_at) VALUES (?, ?, ?)",
                (batch_id, k, now),
            )


def _ensure_concert_rsvp_table(con: sqlite3.Connection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS concert_rsvp (
            show_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            artist TEXT,
            venue TEXT,
            event_date TEXT,
            updated_at TEXT NOT NULL
        )
    """)


def get_concert_rsvp_map(db_path: Path | None = None) -> dict[str, str]:
    db_path = _db(db_path)
    if not db_path.exists():
        return {}
    with _connect(db_path) as con:
        _ensure_concert_rsvp_table(con)
        rows = con.execute("SELECT show_id, status FROM concert_rsvp").fetchall()
        return {r["show_id"]: r["status"] for r in rows}


def set_concert_rsvp(
    show_id: str,
    status: str,
    artist: str | None = None,
    venue: str | None = None,
    event_date: str | None = None,
    db_path: Path | None = None,
    backup_path: Path | None = None,
) -> None:
    db_path = _db(db_path)
    resolved_backup = backup_path if backup_path is not None else get_settings().concert_rsvp_backup_path
    with _connect(db_path) as con:
        _ensure_concert_rsvp_table(con)
        if status == "clear":
            con.execute("DELETE FROM concert_rsvp WHERE show_id = ?", (show_id,))
        else:
            con.execute(
                """
                INSERT INTO concert_rsvp (show_id, status, artist, venue, event_date, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(show_id) DO UPDATE SET
                    status = excluded.status,
                    artist = COALESCE(excluded.artist, concert_rsvp.artist),
                    venue = COALESCE(excluded.venue, concert_rsvp.venue),
                    event_date = COALESCE(excluded.event_date, concert_rsvp.event_date),
                    updated_at = excluded.updated_at
                """,
                (show_id, status, artist, venue, event_date, _now_iso()),
            )
        rows = con.execute(
            "SELECT show_id, status, artist, venue, event_date, updated_at FROM concert_rsvp ORDER BY event_date, artist"
        ).fetchall()
        resolved_backup.parent.mkdir(parents=True, exist_ok=True)
        resolved_backup.write_text(json.dumps([dict(r) for r in rows], indent=2, ensure_ascii=False))


# -------------------- v2.3 Tables: Snapshot Cache, Deezer Cache, Outcomes, MusicDB Staging, Seen Live --------------------


def _ensure_v23_tables(con: sqlite3.Connection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS spotify_playlist_cache (
            playlist_id TEXT PRIMARY KEY,
            snapshot_id TEXT NOT NULL,
            album_count INTEGER NOT NULL,
            total_tracks INTEGER NOT NULL,
            albums_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS deezer_preview_cache (
            canonical_album_key TEXT PRIMARY KEY,
            deezer_album_id INTEGER,
            cover_url TEXT,
            status TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS album_outcomes (
            canonical_album_key TEXT PRIMARY KEY,
            outcome TEXT NOT NULL,
            weight REAL NOT NULL,
            artist TEXT,
            album TEXT,
            updated_at TEXT NOT NULL
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS musicdb_staging (
            canonical_album_key TEXT PRIMARY KEY,
            target_tab TEXT NOT NULL,
            spotify_album_id TEXT,
            artist TEXT NOT NULL,
            album TEXT NOT NULL,
            row_json TEXT NOT NULL,
            tsv_row TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS seen_live_log (
            show_id TEXT PRIMARY KEY,
            artist TEXT NOT NULL,
            artist_norm TEXT NOT NULL,
            venue TEXT,
            event_date TEXT,
            rating REAL,
            notes TEXT,
            created_at TEXT NOT NULL
        )
    """)


# --- Spotify Playlist Snapshot Cache ---


def get_playlist_cache(playlist_id: str, db_path: Path | None = None) -> dict | None:
    db_path = _db(db_path)
    if not db_path.exists():
        return None
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        row = con.execute(
            "SELECT playlist_id, snapshot_id, album_count, total_tracks, albums_json, updated_at FROM spotify_playlist_cache WHERE playlist_id = ?",
            (playlist_id,),
        ).fetchone()
        if not row:
            return None
        try:
            albums = json.loads(row["albums_json"])
        except Exception as exc:
            logger.warning("Corrupt playlist cache JSON for %s: %s", playlist_id, exc)
            return None
        return {
            "playlist_id": row["playlist_id"],
            "snapshot_id": row["snapshot_id"],
            "album_count": int(row["album_count"]),
            "total_tracks": int(row["total_tracks"]),
            "albums": albums,
            "updated_at": row["updated_at"],
        }


def set_playlist_cache(
    playlist_id: str,
    snapshot_id: str,
    album_count: int,
    total_tracks: int,
    albums: list[dict],
    db_path: Path | None = None,
) -> None:
    with _connect(_db(db_path)) as con:
        _ensure_v23_tables(con)
        con.execute(
            """
            INSERT OR REPLACE INTO spotify_playlist_cache
                (playlist_id, snapshot_id, album_count, total_tracks, albums_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                playlist_id,
                snapshot_id,
                int(album_count),
                int(total_tracks),
                json.dumps(albums, ensure_ascii=False),
                _now_iso(),
            ),
        )


def invalidate_playlist_cache(playlist_id: str, db_path: Path | None = None) -> None:
    db_path = _db(db_path)
    if not db_path.exists():
        return
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        con.execute("DELETE FROM spotify_playlist_cache WHERE playlist_id = ?", (playlist_id,))


def get_all_playlist_album_counts(db_path: Path | None = None) -> dict[str, dict]:
    """Return {playlist_id: {snapshot_id, album_count, total_tracks}} for instant Sidebar album counts."""
    db_path = _db(db_path)
    if not db_path.exists():
        return {}
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        rows = con.execute(
            "SELECT playlist_id, snapshot_id, album_count, total_tracks FROM spotify_playlist_cache"
        ).fetchall()
        return {
            r["playlist_id"]: {
                "snapshot_id": r["snapshot_id"],
                "album_count": int(r["album_count"]),
                "total_tracks": int(r["total_tracks"]),
            }
            for r in rows
        }


# --- On-Demand Deezer Preview Cache ---


def get_deezer_cache(canonical_album_key: str, db_path: Path | None = None) -> dict | None:
    db_path = _db(db_path)
    if not db_path.exists():
        return None
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        row = con.execute(
            "SELECT canonical_album_key, deezer_album_id, cover_url, status, updated_at FROM deezer_preview_cache WHERE canonical_album_key = ?",
            (canonical_album_key,),
        ).fetchone()
        return dict(row) if row else None


def set_deezer_cache(
    canonical_album_key: str,
    deezer_album_id: int | None,
    cover_url: str | None = None,
    status: str = "hit",
    db_path: Path | None = None,
) -> None:
    with _connect(_db(db_path)) as con:
        _ensure_v23_tables(con)
        con.execute(
            """
            INSERT OR REPLACE INTO deezer_preview_cache
                (canonical_album_key, deezer_album_id, cover_url, status, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (canonical_album_key, deezer_album_id, cover_url or "", status, _now_iso()),
        )


def get_deezer_cache_map(db_path: Path | None = None) -> dict[str, tuple[int, str]]:
    """Return {canonical_album_key: (deezer_album_id, cover_url)} for all cached hits."""
    db_path = _db(db_path)
    if not db_path.exists():
        return {}
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        rows = con.execute(
            "SELECT canonical_album_key, deezer_album_id, cover_url FROM deezer_preview_cache WHERE status = 'hit' AND deezer_album_id IS NOT NULL"
        ).fetchall()
        return {r["canonical_album_key"]: (int(r["deezer_album_id"]), r["cover_url"] or "") for r in rows}


# --- Outcome-Weighted Rocchio Signals ---

OUTCOME_WEIGHTS: dict[str, float] = {
    "musicdb": 1.8,
    "best_of": 1.6,
    "spun_multi": 1.4,
    "spun_once": 1.0,
    "bounced": -0.45,
}

# Higher-confidence positive outcomes shouldn't be downgraded by weaker automated detections
_OUTCOME_RANK: dict[str, int] = {
    "bounced": 1,
    "spun_once": 2,
    "spun_multi": 3,
    "best_of": 4,
    "musicdb": 5,
}


def record_album_outcome(
    canonical_album_key: str,
    outcome: str,
    artist: str | None = None,
    album: str | None = None,
    allow_downgrade: bool = False,
    db_path: Path | None = None,
    backup_path: Path | None = None,
) -> None:
    if not canonical_album_key or outcome not in OUTCOME_WEIGHTS:
        return
    db_path = _db(db_path)
    resolved_backup = backup_path if backup_path is not None else get_settings().outcomes_backup_path
    weight = OUTCOME_WEIGHTS[outcome]
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        if not allow_downgrade:
            cur = con.execute(
                "SELECT outcome FROM album_outcomes WHERE canonical_album_key = ?",
                (canonical_album_key,),
            ).fetchone()
            if cur and _OUTCOME_RANK.get(cur["outcome"], 0) > _OUTCOME_RANK.get(outcome, 0):
                return
        con.execute(
            """
            INSERT INTO album_outcomes (canonical_album_key, outcome, weight, artist, album, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(canonical_album_key) DO UPDATE SET
                outcome = excluded.outcome,
                weight = excluded.weight,
                artist = COALESCE(excluded.artist, album_outcomes.artist),
                album = COALESCE(excluded.album, album_outcomes.album),
                updated_at = excluded.updated_at
            """,
            (canonical_album_key, outcome, weight, artist, album, _now_iso()),
        )
        rows = con.execute(
            "SELECT canonical_album_key, outcome, weight, artist, album, updated_at FROM album_outcomes ORDER BY updated_at DESC"
        ).fetchall()
        resolved_backup.parent.mkdir(parents=True, exist_ok=True)
        resolved_backup.write_text(json.dumps([dict(r) for r in rows], indent=2, ensure_ascii=False))


def get_outcome_signals(db_path: Path | None = None) -> list[dict]:
    db_path = _db(db_path)
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        rows = con.execute(
            "SELECT canonical_album_key, outcome, weight, artist, album, updated_at FROM album_outcomes ORDER BY updated_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]


# --- MusicDB Google Sheet Staging Bridge ---


def stage_musicdb_album(
    canonical_album_key: str,
    target_tab: str,
    spotify_album_id: str | None,
    artist: str,
    album: str,
    row_dict: dict,
    tsv_row: str,
    db_path: Path | None = None,
    pending_path: Path | None = None,
) -> None:
    db_path = _db(db_path)
    resolved_pending = pending_path if pending_path is not None else get_settings().musicdb_pending_path
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        con.execute(
            """
            INSERT OR REPLACE INTO musicdb_staging
                (canonical_album_key, target_tab, spotify_album_id, artist, album, row_json, tsv_row, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                canonical_album_key,
                target_tab,
                spotify_album_id or "",
                artist,
                album,
                json.dumps(row_dict, ensure_ascii=False),
                tsv_row,
                _now_iso(),
            ),
        )
        _write_musicdb_pending(con, resolved_pending)


def remove_musicdb_staged(
    canonical_album_key: str,
    db_path: Path | None = None,
    pending_path: Path | None = None,
) -> None:
    db_path = _db(db_path)
    resolved_pending = pending_path if pending_path is not None else get_settings().musicdb_pending_path
    if not db_path.exists():
        return
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        con.execute("DELETE FROM musicdb_staging WHERE canonical_album_key = ?", (canonical_album_key,))
        _write_musicdb_pending(con, resolved_pending)


def get_musicdb_staged(db_path: Path | None = None) -> list[dict]:
    db_path = _db(db_path)
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        rows = con.execute(
            "SELECT canonical_album_key, target_tab, spotify_album_id, artist, album, row_json, tsv_row, created_at FROM musicdb_staging ORDER BY created_at DESC"
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["row"] = json.loads(d.pop("row_json"))
            except Exception as exc:
                logger.warning("Corrupt musicdb_staging JSON for %s: %s", d.get("canonical_album_key"), exc)
                d["row"] = {}
            out.append(d)
        return out


def _write_musicdb_pending(con: sqlite3.Connection, pending_path: Path) -> None:
    rows = con.execute(
        "SELECT canonical_album_key, target_tab, spotify_album_id, artist, album, row_json, tsv_row, created_at FROM musicdb_staging ORDER BY created_at DESC"
    ).fetchall()
    payload = []
    for r in rows:
        d = dict(r)
        try:
            d["row"] = json.loads(d.pop("row_json"))
        except Exception as exc:
            logger.warning("Corrupt musicdb_staging JSON while exporting pending file: %s", exc)
            d["row"] = {}
        payload.append(d)
    pending_path.parent.mkdir(parents=True, exist_ok=True)
    pending_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))


# --- Post-Gig Seen Live Log ---


def log_seen_live(
    show_id: str,
    artist: str,
    artist_norm: str,
    venue: str = "",
    event_date: str = "",
    rating: float | None = None,
    notes: str = "",
    db_path: Path | None = None,
    backup_path: Path | None = None,
) -> None:
    db_path = _db(db_path)
    resolved_backup = backup_path if backup_path is not None else get_settings().seen_live_backup_path
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        con.execute(
            """
            INSERT OR REPLACE INTO seen_live_log
                (show_id, artist, artist_norm, venue, event_date, rating, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (show_id, artist, artist_norm, venue, event_date, rating, notes, _now_iso()),
        )
        rows = con.execute(
            "SELECT show_id, artist, artist_norm, venue, event_date, rating, notes, created_at FROM seen_live_log ORDER BY event_date DESC"
        ).fetchall()
        resolved_backup.parent.mkdir(parents=True, exist_ok=True)
        resolved_backup.write_text(json.dumps([dict(r) for r in rows], indent=2, ensure_ascii=False))


def get_seen_live_rows(db_path: Path | None = None) -> list[dict]:
    db_path = _db(db_path)
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        _ensure_v23_tables(con)
        rows = con.execute(
            "SELECT show_id, artist, artist_norm, venue, event_date, rating, notes, created_at FROM seen_live_log ORDER BY event_date DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_seen_live_artist_norms(db_path: Path | None = None) -> set[str]:
    return {r["artist_norm"] for r in get_seen_live_rows(db_path=db_path) if r.get("artist_norm")}


def get_concert_rsvp_rows(db_path: Path | None = None) -> list[dict]:
    db_path = _db(db_path)
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        _ensure_concert_rsvp_table(con)
        rows = con.execute(
            "SELECT show_id, status, artist, venue, event_date, updated_at FROM concert_rsvp ORDER BY event_date DESC"
        ).fetchall()
        return [dict(r) for r in rows]
