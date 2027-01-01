"""Hermetic FastAPI HTTP integration tests against a synthetic temp DuckDB, SQLite, and Vault.

Runs completely isolated from personal data (`data/`, `~/Music/Vault`) so it executes
identically locally and in GitHub Actions CI.
"""

from __future__ import annotations

import json
import os
import sys
import wave
from pathlib import Path
from typing import Iterator

import duckdb
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "backend" / "app", ROOT / "pipelines", ROOT / "ml"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import config  # noqa: E402
import deps  # noqa: E402
import logging_config  # noqa: E402
import main  # noqa: E402
import state_store  # noqa: E402


def _write_test_wav(path: Path, n_frames: int = 8820) -> bytes:
    """Create a valid 16-bit mono 44.1 kHz WAV file (~17.6 KB) and return its raw bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x10\x20" * n_frames)
    return path.read_bytes()


def _build_synthetic_warehouse(duckdb_path: Path) -> None:
    """Populate a minimal DuckDB analytics warehouse matching backend SQL expectations."""
    duckdb_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(duckdb_path))
    try:
        con.execute("CREATE SCHEMA main_silver")
        con.execute("CREATE SCHEMA main_gold")

        con.execute("""
            CREATE TABLE main_silver.stg_listens_deduped (
                canonical_album_key VARCHAR,
                listened_at TIMESTAMP,
                listened_ts TIMESTAMP WITH TIME ZONE
            )
        """)
        con.execute("""
            INSERT INTO main_silver.stg_listens_deduped VALUES
                ('test artist::synthetic lp', TIMESTAMP '2024-06-01 12:00:00', TIMESTAMPTZ '2024-06-01 12:00:00+00'),
                ('unowned fav::evergreen gem', TIMESTAMP '2024-06-02 12:00:00', TIMESTAMPTZ '2024-06-02 12:00:00+00')
        """)

        con.execute("""
            CREATE TABLE main_silver.dim_canonical_albums (
                canonical_album_key VARCHAR,
                artist VARCHAR,
                album VARCHAR
            )
        """)
        con.execute("""
            INSERT INTO main_silver.dim_canonical_albums VALUES
                ('test artist::synthetic lp', 'Test Artist', 'Synthetic LP'),
                ('unowned fav::evergreen gem', 'Unowned Fav', 'Evergreen Gem')
        """)

        con.execute("""
            CREATE TABLE main_silver.stg_musicdb_albums (
                canonical_album_key VARCHAR,
                artist_norm VARCHAR,
                musicdb_year INTEGER,
                rank INTEGER,
                artist VARCHAR,
                album VARCHAR,
                rating DOUBLE,
                orig_rating_10 DOUBLE,
                is_favorite BOOLEAN,
                genres VARCHAR,
                country VARCHAR,
                label VARCHAR,
                notes VARCHAR
            )
        """)
        con.execute("""
            INSERT INTO main_silver.stg_musicdb_albums VALUES
                ('test artist::synthetic lp', 'test artist', 2024, 3, 'Test Artist', 'Synthetic LP', 4.5, 9.0, true, 'shoegaze', 'DK', 'Sacred Bones', ''),
                ('unowned fav::evergreen gem', 'unowned fav', 2022, 5, 'Unowned Fav', 'Evergreen Gem', 4.5, 9.0, true, 'dream pop', 'UK', '4AD', '')
        """)

        con.execute("CREATE TABLE main_silver.int_artists_seen_live (artist_norm VARCHAR)")
        con.execute("INSERT INTO main_silver.int_artists_seen_live VALUES ('test artist')")

        con.execute("CREATE TABLE main_silver.dim_scene_graph_edges (src VARCHAR, dst VARCHAR)")
        con.execute("INSERT INTO main_silver.dim_scene_graph_edges VALUES ('test artist', 'unowned fav')")

        con.execute("""
            CREATE TABLE main_silver.stg_album_previews (
                canonical_album_key VARCHAR,
                deezer_album_id BIGINT,
                has_previews BOOLEAN,
                cover_big VARCHAR,
                cover_medium VARCHAR
            )
        """)
        con.execute("""
            INSERT INTO main_silver.stg_album_previews VALUES
                ('test artist::synthetic lp', 111222, true, 'https://img/big.jpg', 'https://img/med.jpg')
        """)

        con.execute("""
            CREATE TABLE main_gold.mart_unheard_candidates (
                canonical_album_key VARCHAR,
                artist VARCHAR,
                album VARCHAR,
                artist_norm VARCHAR,
                release_year INTEGER,
                popularity INTEGER,
                label VARCHAR,
                spotify_album_id VARCHAR,
                best_cover_url VARCHAR,
                is_unheard_album BOOLEAN
            )
        """)
        con.execute("""
            INSERT INTO main_gold.mart_unheard_candidates VALUES
                ('new band::fresh lp', 'New Band', 'Fresh LP', 'new band', 2025, 42, 'Indie Label', 'sp001', '', true)
        """)

        con.execute("""
            CREATE TABLE main_gold.mart_album_engagement (
                canonical_album_key VARCHAR,
                artist VARCHAR,
                album VARCHAR,
                total_plays INTEGER,
                active_years INTEGER,
                in_musicdb BOOLEAN,
                is_favorite BOOLEAN,
                obsession_archetype VARCHAR,
                last_played_at TIMESTAMP,
                first_played_at TIMESTAMP,
                seen_live_flag BOOLEAN,
                label VARCHAR,
                genres VARCHAR,
                musicdb_year INTEGER
            )
        """)
        con.execute("""
            INSERT INTO main_gold.mart_album_engagement VALUES
                ('test artist::synthetic lp', 'Test Artist', 'Synthetic LP', 85, 3, true, true, 'Evergreen Classic',
                 TIMESTAMP '2026-01-10 20:00:00', TIMESTAMP '2024-01-10 20:00:00',
                 true, 'Sacred Bones', 'shoegaze', 2024),
                ('unowned fav::evergreen gem', 'Unowned Fav', 'Evergreen Gem', 120, 4, true, true, 'Evergreen Classic',
                 TIMESTAMP '2026-01-11 20:00:00', TIMESTAMP '2022-05-01 20:00:00',
                 false, '4AD', 'dream pop', 2022)
        """)
    finally:
        con.close()


def _build_synthetic_vault_parquets(bronze_dir: Path, vault_lib: Path, outside_file: Path) -> dict:
    """Create a real WAV track, cover, booklet, and evil traversal entries in Bronze Parquet."""
    bronze_dir.mkdir(parents=True, exist_ok=True)
    album_dir = vault_lib / "Test Artist" / "2024 - Synthetic LP"
    wav_path = album_dir / "01 - Track One.wav"
    wav_bytes = _write_test_wav(wav_path)

    cover_path = album_dir / "cover.jpg"
    cover_bytes = b"\xff\xd8\xff\xe0TESTJPEG\xff\xd9"
    cover_path.write_bytes(cover_bytes)

    booklet_path = album_dir / "liner_notes.txt"
    booklet_bytes = b"Recorded in Copenhagen, 2024."
    booklet_path.write_bytes(booklet_bytes)

    outside_file.write_bytes(b"TOP_SECRET_OUTSIDE_VAULT")

    extras_json = json.dumps([
        {
            "name": "liner_notes.txt",
            "kind": "notes",
            "size_bytes": len(booklet_bytes),
            "rel_path": "Test Artist/2024 - Synthetic LP/liner_notes.txt",
        },
        {
            "name": "evil.txt",
            "kind": "notes",
            "size_bytes": 24,
            "rel_path": "../../../outside_secret.wav",
        },
    ])

    con = duckdb.connect()
    try:
        con.execute(
            """
            CREATE TABLE albums AS
            SELECT
                'alb_synth_01' AS vault_album_id,
                'test artist::synthetic lp' AS canonical_album_key,
                'Test Artist' AS artist,
                'Synthetic LP' AS album,
                2024 AS year,
                'Test Artist/2024 - Synthetic LP' AS folder_rel,
                1 AS track_count,
                0.2 AS total_duration_s,
                ? AS total_bytes,
                'WAV' AS primary_format,
                true AS is_lossless,
                16 AS bit_depth,
                44100 AS sample_rate,
                'WAV 16/44.1' AS format_badge,
                'Test Artist/2024 - Synthetic LP/cover.jpg' AS cover_rel,
                false AS has_embedded_art,
                ? AS extras_json,
                1 AS booklet_count,
                1735500000.0 AS added_at
            """,
            [len(wav_bytes), extras_json],
        )
        con.execute(f"COPY albums TO '{bronze_dir / 'raw_local_library_albums.parquet'}' (FORMAT PARQUET)")

        con.execute(
            """
            CREATE TABLE tracks (
                track_id VARCHAR,
                vault_album_id VARCHAR,
                disc_num INTEGER,
                track_num INTEGER,
                title VARCHAR,
                artist VARCHAR,
                album VARCHAR,
                duration_s DOUBLE,
                codec VARCHAR,
                bit_depth INTEGER,
                sample_rate INTEGER,
                bitrate_kbps INTEGER,
                size_bytes BIGINT,
                file_abs VARCHAR,
                has_attached_pic BOOLEAN
            )
            """
        )
        con.execute(
            """
            INSERT INTO tracks VALUES
                ('trk_01', 'alb_synth_01', 1, 1, 'Track One', 'Test Artist', 'Synthetic LP',
                 0.2, 'wav', 16, 44100, 705, ?, ?, false),
                ('trk_evil', 'alb_synth_01', 1, 2, 'Evil Escape', 'Test Artist', 'Synthetic LP',
                 0.2, 'wav', 16, 44100, 705, 24, ?, false)
            """,
            [len(wav_bytes), str(wav_path), str(outside_file)],
        )
        con.execute(f"COPY tracks TO '{bronze_dir / 'raw_local_library_tracks.parquet'}' (FORMAT PARQUET)")
    finally:
        con.close()

    return {
        "wav_bytes": wav_bytes,
        "cover_bytes": cover_bytes,
        "booklet_bytes": booklet_bytes,
    }


@pytest.fixture()
def api_env(tmp_path: Path) -> Iterator[dict]:
    data_dir = tmp_path / "data"
    vault_dir = tmp_path / "vault"
    vault_lib = vault_dir / "Library"
    cache_dir = tmp_path / "cache"
    log_dir = tmp_path / "logs"
    outside_file = tmp_path / "outside_secret.wav"

    _build_synthetic_warehouse(data_dir / "sonic_lake.duckdb")
    assets = _build_synthetic_vault_parquets(data_dir / "bronze", vault_lib, outside_file)

    env_keys = (
        "SONIC_LAKE_DATA_DIR",
        "SONIC_LAKE_VAULT_DIR",
        "SONIC_LAKE_CACHE_DIR",
        "SONIC_LAKE_LOG_DIR",
        "SONIC_LAKE_CONFIG_PATH",
    )
    saved = {k: os.environ.get(k) for k in env_keys}
    os.environ["SONIC_LAKE_DATA_DIR"] = str(data_dir)
    os.environ["SONIC_LAKE_VAULT_DIR"] = str(vault_dir)
    os.environ["SONIC_LAKE_CACHE_DIR"] = str(cache_dir)
    os.environ["SONIC_LAKE_LOG_DIR"] = str(log_dir)
    os.environ["SONIC_LAKE_CONFIG_PATH"] = str(tmp_path / "nonexistent.toml")

    config.reset_settings()
    deps.reset_caches()
    logging_config.clear_recent_issues()
    logging_config.configure_logging(force=True)

    try:
        with TestClient(main.app) as client:
            yield {"client": client, "data_dir": data_dir, "vault_dir": vault_dir, **assets}
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        config.reset_settings()
        deps.reset_caches()
        logging_config.clear_recent_issues()
        logging_config.configure_logging(force=True)


def test_health_and_system_status_endpoints(api_env: dict) -> None:
    client: TestClient = api_env["client"]

    health = client.get("/api/health")
    assert health.status_code == 200
    hdata = health.json()
    assert hdata["status"] == "ok"
    assert hdata["deduped_listens"] == 2
    assert hdata["canonical_albums"] == 2
    assert hdata["vault_albums"] == 1
    assert hdata["vault_lossless"] == 1

    status = client.get("/api/system/status")
    assert status.status_code == 200
    sdata = status.json()
    assert sdata["status"] == "ok"
    assert sdata["integrations"]["duckdb_ready"] is True
    assert sdata["integrations"]["vault_library_exists"] is True
    assert Path(sdata["config"]["data_dir"]) == api_env["data_dir"].resolve()


def test_vault_library_and_audit_endpoints(api_env: dict) -> None:
    client: TestClient = api_env["client"]

    lib = client.get("/api/vault/albums")
    assert lib.status_code == 200
    payload = lib.json()
    assert payload["summary"]["total_albums"] == 1
    assert payload["summary"]["lossless_count"] == 1
    alb = payload["albums"][0]
    assert alb["vault_album_id"] == "alb_synth_01"
    assert alb["artist"] == "Test Artist"
    assert alb["plays"] == 85
    assert alb["is_fav"] is True
    assert alb["tracks"][0]["stream_url"] == "/api/vault/stream/trk_01"

    audit = client.get("/api/vault/audit")
    assert audit.status_code == 200
    adata = audit.json()
    assert adata["scores"]["musicdb_owned"] == 1
    assert adata["scores"]["musicdb_total"] == 2
    assert adata["scores"]["musicdb_pct"] == 50.0
    assert adata["scores"]["evergreen_owned"] == 1
    assert adata["scores"]["evergreen_total"] == 2
    # Unowned evergreen favorite should surface in Buy/Rip Next
    buy_keys = [c["canonical_album_key"] for c in adata["buy_or_rip_next"]]
    assert "unowned fav::evergreen gem" in buy_keys


def test_vault_stream_full_and_byte_range_206(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    wav_bytes: bytes = api_env["wav_bytes"]
    total = len(wav_bytes)

    # Full 200 stream
    r_full = client.get("/api/vault/stream/trk_01")
    assert r_full.status_code == 200
    assert r_full.headers["accept-ranges"] == "bytes"
    assert r_full.content == wav_bytes

    # Byte-range 206 (first 1024 bytes)
    r_part = client.get("/api/vault/stream/trk_01", headers={"Range": "bytes=0-1023"})
    assert r_part.status_code == 206
    assert r_part.headers["content-range"] == f"bytes 0-1023/{total}"
    assert r_part.headers["content-length"] == "1024"
    assert r_part.content == wav_bytes[:1024]

    # Open-ended byte-range 206 (scrub to middle through EOF)
    r_tail = client.get("/api/vault/stream/trk_01", headers={"Range": "bytes=1024-"})
    assert r_tail.status_code == 206
    assert r_tail.headers["content-range"] == f"bytes 1024-{total - 1}/{total}"
    assert r_tail.content == wav_bytes[1024:]

    # Out-of-bounds range -> 416
    r_bad = client.get("/api/vault/stream/trk_01", headers={"Range": f"bytes={total + 100}-{total + 200}"})
    assert r_bad.status_code == 416

    # Missing track -> 404
    assert client.get("/api/vault/stream/does_not_exist").status_code == 404


def test_vault_path_traversal_blocked_with_403(api_env: dict) -> None:
    client: TestClient = api_env["client"]

    # Track pointing outside Vault/Library must be rejected with 403
    r_trk = client.get("/api/vault/stream/trk_evil")
    assert r_trk.status_code == 403
    assert b"TOP_SECRET_OUTSIDE_VAULT" not in r_trk.content

    # Extra booklet using ../ traversal outside Vault/Library must be rejected with 403
    r_ext = client.get("/api/vault/extra/alb_synth_01/1")
    assert r_ext.status_code == 403
    assert b"TOP_SECRET_OUTSIDE_VAULT" not in r_ext.content


def test_vault_cover_art_and_extra_inline_serving(api_env: dict) -> None:
    client: TestClient = api_env["client"]

    r_art = client.get("/api/vault/art/alb_synth_01")
    assert r_art.status_code == 200
    assert r_art.content == api_env["cover_bytes"]

    r_ext = client.get("/api/vault/extra/alb_synth_01/0")
    assert r_ext.status_code == 200
    assert r_ext.content == api_env["booklet_bytes"]
    assert "inline;" in r_ext.headers["content-disposition"]


def test_triage_and_concert_rsvp_roundtrip_http(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    data_dir: Path = api_env["data_dir"]

    r_tri = client.post(
        "/api/triage",
        json={
            "canonical_album_key": "new band::fresh lp",
            "status": "queued",
            "artist": "New Band",
            "album": "Fresh LP",
        },
    )
    assert r_tri.status_code == 200
    assert r_tri.json()["status"] == "queued"
    assert state_store.get_triage_map()["new band::fresh lp"] == "queued"
    assert (data_dir / "user_triage_backup.json").exists()

    r_rsvp = client.post(
        "/api/concerts/rsvp",
        json={
            "show_id": "vega::2026-11-20::test",
            "status": "ticket",
            "artist": "Test Artist",
            "venue": "VEGA",
            "event_date": "2026-11-20",
        },
    )
    assert r_rsvp.status_code == 200
    assert state_store.get_concert_rsvp_map()["vega::2026-11-20::test"] == "ticket"

    r_att = client.post(
        "/api/concerts/log-attended",
        json={
            "show_id": "vega::2026-11-20::test",
            "artist": "Test Artist",
            "venue": "VEGA",
            "event_date": "2026-11-20",
            "rating": 9.5,
            "notes": "Unreal sound.",
        },
    )
    assert r_att.status_code == 200
    assert r_att.json()["artist_norm"] == "test artist"
    assert "test artist" in state_store.get_seen_live_artist_norms()


def test_invalid_triage_status_rejected_with_422(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    resp = client.post(
        "/api/triage",
        json={"canonical_album_key": "foo::bar", "status": "banana"},
    )
    assert resp.status_code == 422


def test_musicdb_archive_and_staying_power_endpoint(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    resp = client.get("/api/musicdb")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["total_albums"] == 2
    assert data["summary"]["owned_count"] == 1
    by_key = {item["canonical_album_key"]: item for item in data["items"]}
    assert by_key["test artist::synthetic lp"]["owned_vault"] is True
    assert by_key["test artist::synthetic lp"]["release_year_plays"] == 1
    assert by_key["unowned fav::evergreen gem"]["post_year_plays"] == 1
    assert by_key["unowned fav::evergreen gem"]["staying_power"] == "faded_hype"


def test_open_url_rejects_non_http_schemes(api_env: dict) -> None:
    client: TestClient = api_env["client"]
    for bad in ("file:///etc/passwd", "javascript:alert(1)", "ftp://example.com", ""):
        resp = client.post("/api/system/open-url", json={"url": bad})
        assert resp.status_code == 400
