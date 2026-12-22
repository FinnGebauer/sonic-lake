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

ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT / "data"
STATE_DB_PATH = DATA_DIR / "user_state.sqlite"
BACKUP_JSON_PATH = DATA_DIR / "user_triage_backup.json"
CONCERT_RSVP_BACKUP_PATH = DATA_DIR / "user_concert_rsvp_backup.json"


def _connect(db_path: Path = STATE_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=10.0)
    con.execute("PRAGMA journal_mode=WAL")
    con.row_factory = sqlite3.Row
    return con


def init_state_store(
    duckdb_path: Path | None = None,
    db_path: Path = STATE_DB_PATH,
    backup_path: Path = BACKUP_JSON_PATH,
) -> None:
    """Create SQLite state tables and perform one-time migration from legacy DuckDB app_state."""
    with _connect(db_path) as con:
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

        existing = con.execute("SELECT COUNT(*) FROM user_triage").fetchone()[0]
        if existing == 0 and duckdb_path and duckdb_path.exists():
            _migrate_from_duckdb(con, duckdb_path)
            _write_backup(con, backup_path)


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
        except Exception:
            pass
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
        except Exception:
            pass
        dcon.close()
    except Exception:
        pass


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_backup(con: sqlite3.Connection, backup_path: Path = BACKUP_JSON_PATH) -> None:
    rows = con.execute(
        "SELECT canonical_album_key, status, artist, album, updated_at FROM user_triage ORDER BY updated_at DESC"
    ).fetchall()
    payload = [dict(r) for r in rows]
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))


def get_triage_map(db_path: Path = STATE_DB_PATH) -> dict[str, str]:
    if not db_path.exists():
        return {}
    with _connect(db_path) as con:
        rows = con.execute("SELECT canonical_album_key, status FROM user_triage").fetchall()
        return {r["canonical_album_key"]: r["status"] for r in rows}


def get_dismissed_keys(db_path: Path = STATE_DB_PATH) -> list[str]:
    if not db_path.exists():
        return []
    with _connect(db_path) as con:
        rows = con.execute("SELECT canonical_album_key FROM user_triage WHERE status = 'dismissed'").fetchall()
        return [r["canonical_album_key"] for r in rows]


def get_triage_rows(
    statuses: Iterable[str] | None = None,
    db_path: Path = STATE_DB_PATH,
) -> list[dict]:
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
    db_path: Path = STATE_DB_PATH,
    backup_path: Path = BACKUP_JSON_PATH,
) -> None:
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
    db_path: Path = STATE_DB_PATH,
) -> None:
    with _connect(db_path) as con:
        con.execute(
            """
            INSERT OR REPLACE INTO playlist_runs (run_id, playlist_name, spotify_url, album_count, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (run_id, playlist_name, spotify_url, album_count, _now_iso()),
        )


def get_kv(key: str, default: str | None = None, db_path: Path = STATE_DB_PATH) -> str | None:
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


def set_kv(key: str, value: str, db_path: Path = STATE_DB_PATH) -> None:
    with _connect(db_path) as con:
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


def get_recent_forgotten_keys(last_n_batches: int = 2, db_path: Path = STATE_DB_PATH) -> set[str]:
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


def record_forgotten_batch(batch_id: str, album_keys: Iterable[str], db_path: Path = STATE_DB_PATH) -> None:
    now = _now_iso()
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


def get_concert_rsvp_map(db_path: Path = STATE_DB_PATH) -> dict[str, str]:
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
    db_path: Path = STATE_DB_PATH,
    backup_path: Path = CONCERT_RSVP_BACKUP_PATH,
) -> None:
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
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        backup_path.write_text(json.dumps([dict(r) for r in rows], indent=2, ensure_ascii=False))
