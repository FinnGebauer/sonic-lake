"""Core unit and parity tests for Sonic Lake normalization, durable state store, and 4-tower ranker."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipelines"))
sys.path.insert(0, str(ROOT / "backend" / "app"))
sys.path.insert(0, str(ROOT / "ml"))

import ranker  # noqa: E402
import state_store  # noqa: E402
from text_norm import core_album_norm, make_canonical_key, norm_text  # noqa: E402


def _duckdb_norm_text(con: duckdb.DuckDBPyConnection, text: str) -> str:
    return con.execute(
        "select trim(regexp_replace(lower(strip_accents(?)), '[^\\p{L}\\p{N}]+', ' ', 'g'))",
        [text],
    ).fetchone()[0]


def _duckdb_core_album_norm(con: duckdb.DuckDBPyConnection, text: str) -> str:
    sql = """
        select trim(
            regexp_replace(
                regexp_replace(
                    regexp_replace(
                        lower(strip_accents(?)),
                        '\\s*[\\(\\[][^\\)\\]]*(deluxe|expanded|remaster|anniversary|reissue|bonus|edition|explicit|clean|version)[^\\)\\]]*[\\)\\]]',
                        ' ',
                        'g'
                    ),
                    '\\s*[-–:]\\s*(deluxe|expanded|remaster|anniversary|reissue|special|bonus).*$',
                    ' ',
                    'g'
                ),
                '[^\\p{L}\\p{N}]+',
                ' ',
                'g'
            )
        )
    """
    return con.execute(sql, [text]).fetchone()[0]


def test_python_and_duckdb_normalization_parity() -> None:
    con = duckdb.connect()
    samples = [
        ("Weezer", "Blue Album (Weezer)", "weezer", "blue album weezer"),
        ("Songs: Ohia", "Songs (Ohia)", "songs ohia", "songs ohia"),
        ("Paramore", "Brand New Eyes (Live)", "paramore", "brand new eyes live"),
        ("Radiohead", "In Rainbows (Deluxe Edition)", "radiohead", "in rainbows"),
        ("Sigur Rós", "Ágætis byrjun", "sigur ros", "agætis byrjun"),
        ("Björk", "Homogenic - Remastered", "bjork", "homogenic"),
        ("東京事変", "教育", "東京事変", "教育"),
        ("Motörhead", "Ace of Spades [40th Anniversary Edition]", "motorhead", "ace of spades"),
    ]
    for artist, album, exp_artist, exp_album in samples:
        assert norm_text(artist) == exp_artist
        assert core_album_norm(album) == exp_album
        assert norm_text(artist) == _duckdb_norm_text(con, artist)
        assert core_album_norm(album) == _duckdb_core_album_norm(con, album)
        assert make_canonical_key(artist, album) == f"{exp_artist}::{exp_album}"
    con.close()


def test_sqlite_state_store_roundtrip_and_backup(tmp_path: Path) -> None:
    db = tmp_path / "user_state.sqlite"
    bak = tmp_path / "user_triage_backup.json"
    state_store.init_state_store(duckdb_path=None, db_path=db, backup_path=bak)

    state_store.set_triage("orchid::chaos is me", "queued", "Orchid", "Chaos Is Me", db_path=db, backup_path=bak)
    state_store.set_triage("saetia::a retrospective", "sent_to_spotify", "Saetia", "A Retrospective", db_path=db, backup_path=bak)
    state_store.set_triage("paramore::riot", "dismissed", "Paramore", "Riot!", db_path=db, backup_path=bak)

    tmap = state_store.get_triage_map(db_path=db)
    assert tmap["orchid::chaos is me"] == "queued"
    assert tmap["saetia::a retrospective"] == "sent_to_spotify"
    assert tmap["paramore::riot"] == "dismissed"
    assert state_store.get_dismissed_keys(db_path=db) == ["paramore::riot"]
    assert set(state_store.get_positive_keys(db_path=db)) == {"orchid::chaos is me", "saetia::a retrospective"}

    backup_data = json.loads(bak.read_text())
    assert len(backup_data) == 3

    state_store.set_triage("paramore::riot", "clear", db_path=db, backup_path=bak)
    assert "paramore::riot" not in state_store.get_triage_map(db_path=db)
    assert state_store.get_dismissed_keys(db_path=db) == []


def test_ranker_rocchio_negative_feedback_and_mmr() -> None:
    v_screamo = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    v_poprock = np.array([0.0, 1.0, 0.0], dtype=np.float32)
    v_mix = np.array([0.7, 0.7, 0.0], dtype=np.float32)
    v_mix /= np.linalg.norm(v_mix)

    towers = {
        "clap": {
            "fav::a": {"vec": v_screamo},
            "cand::screamo1": {"vec": v_screamo},
            "cand::screamo2": {"vec": v_screamo},
            "cand::poprock": {"vec": v_poprock},
            "cand::mix": {"vec": v_mix},
        },
        "ppr": {
            "cand": {"score": 0.5, "provenance": "peer: foo", "degree": 3},
        },
        "i2v": {},
    }
    favs = {
        "clap": [("fav::a", "Orchid — Chaos Is Me", v_screamo, 5.0)],
        "i2v": [],
        "tag_profile": {"screamo": 10},
    }
    cands = [
        {"canonical_album_key": "cand::screamo1", "artist_norm": "band1", "artist": "Band1", "album": "S1", "genres": "screamo"},
        {"canonical_album_key": "cand::screamo2", "artist_norm": "band1", "artist": "Band1", "album": "S2", "genres": "screamo"},
        {"canonical_album_key": "cand::mix", "artist_norm": "band2", "artist": "Band2", "album": "M1", "genres": "rock"},
        {"canonical_album_key": "cand::poprock", "artist_norm": "band3", "artist": "Band3", "album": "P1", "genres": "rock"},
    ]

    base = ranker.score_candidates(cands, towers=towers, favs=favs)
    penalized = ranker.score_candidates(cands, towers=towers, favs=favs, neg_clap_vec=v_poprock)
    boosted = ranker.score_candidates(cands, towers=towers, favs=favs, pos_clap_vec=v_poprock)

    base_pop = next(x for x in base if x["canonical_album_key"] == "cand::mix")["clap_score"]
    pen_pop = next(x for x in penalized if x["canonical_album_key"] == "cand::mix")["clap_score"]
    boost_pop = next(x for x in boosted if x["canonical_album_key"] == "cand::mix")["clap_score"]
    assert pen_pop < base_pop
    assert boost_pop > base_pop

    mmr = ranker.mmr_select(penalized, towers["clap"], top_k=3, max_per_artist=1)
    assert len({x["artist_norm"] for x in mmr}) == len(mmr)


def test_copenhagen_tour_matcher_avoids_single_word_false_positives() -> None:
    import crawl_copenhagen_tours as cph

    artists = [
        {"artist_norm": "nothing", "artist": "Nothing", "plays": 101, "musicdb_albums": 1, "musicdb_favs": 0, "seen_live": False, "times_seen_live": 0, "ended": False, "match_tier": "wishlist", "priority": 1, "is_unheard_rec": False},
        {"artist_norm": "madsen", "artist": "Madsen", "plays": 17, "musicdb_albums": 0, "musicdb_favs": 0, "seen_live": False, "times_seen_live": 0, "ended": False, "match_tier": "wishlist", "priority": 2, "is_unheard_rec": False},
        {"artist_norm": "lakes", "artist": "Lakes", "plays": 20, "musicdb_albums": 0, "musicdb_favs": 0, "seen_live": False, "times_seen_live": 0, "ended": False, "match_tier": "wishlist", "priority": 2, "is_unheard_rec": False},
        {"artist_norm": "iron wine", "artist": "Iron & Wine", "plays": 12, "musicdb_albums": 0, "musicdb_favs": 0, "seen_live": False, "times_seen_live": 0, "ended": False, "match_tier": "heard", "priority": 3, "is_unheard_rec": False},
        {"artist_norm": "the kvb", "artist": "The KVB", "plays": 21, "musicdb_albums": 0, "musicdb_favs": 0, "seen_live": False, "times_seen_live": 0, "ended": False, "match_tier": "wishlist", "priority": 2, "is_unheard_rec": False},
        {"artist_norm": "hesse kassel", "artist": "Hesse Kassel", "plays": 59, "musicdb_albums": 1, "musicdb_favs": 0, "seen_live": False, "times_seen_live": 0, "ended": False, "match_tier": "wishlist", "priority": 1, "is_unheard_rec": False},
    ]
    events = [
        {"venue": "Loppen", "venue_group": "Loppen", "event_date": "2027-04-16", "title": "DO NOTHING", "subtitle": "", "event_url": "https://loppen.dk/1", "ticket_url": "https://loppen.dk/1"},
        {"venue": "Stengade", "venue_group": "Stengade", "event_date": "2027-01-16", "title": "He Who Saw The Abyss + Nothing Noble", "subtitle": "", "event_url": "https://stengade.dk/1", "ticket_url": "https://stengade.dk/1"},
        {"venue": "Råhuset", "venue_group": "Råhuset", "event_date": "2027-02-26", "title": "35plus-core: MADSEN & HANSEN / EKS-MÆND", "subtitle": "", "event_url": "https://raahuset.dk/1", "ticket_url": "https://raahuset.dk/1"},
        {"venue": "DR Koncerthuset", "venue_group": "DR Koncerthuset", "event_date": "2027-10-09", "title": "Lakes & Fires", "subtitle": "", "event_url": "https://dr.dk/1", "ticket_url": "https://dr.dk/1"},
        {"venue": "Store VEGA", "venue_group": "VEGA", "event_date": "2027-06-19", "title": "Iron & Wine", "subtitle": "", "event_url": "https://vega.dk/1", "ticket_url": "https://vega.dk/1"},
        {"venue": "Drop inn", "venue_group": "Drop inn", "event_date": "2027-01-10", "title": "THE KVB TRIBUTE", "subtitle": "", "event_url": "https://dropinn.dk/1", "ticket_url": "https://dropinn.dk/1"},
        {"venue": "Loppen", "venue_group": "Loppen", "event_date": "2027-03-05", "title": "BLAZE FESTIVAL + THE KVB + WINONA RYDERS", "subtitle": "", "event_url": "https://loppen.dk/2", "ticket_url": "https://loppen.dk/2"},
        {"venue": "ALICE cph", "venue_group": "ALICE cph", "event_date": "2027-03-02", "title": "Hesse Kassel CL", "subtitle": "", "event_url": "https://alicecph.com/1", "ticket_url": "https://alicecph.com/1"},
    ]
    matched = cph.match_events(events, artists)
    matched_names = [m["matched_artist"] for m in matched]
    assert "Nothing" not in matched_names
    assert "Madsen" not in matched_names
    assert "Lakes" not in matched_names
    assert "Iron & Wine" in matched_names
    assert matched_names.count("The KVB") == 1  # tribute filtered out, real bill matched
    assert "Hesse Kassel" in matched_names


def test_concert_rsvp_roundtrip(tmp_path: Path) -> None:
    db = tmp_path / "user_state.sqlite"
    bak = tmp_path / "user_concert_rsvp_backup.json"
    state_store.init_state_store(duckdb_path=None, db_path=db)
    state_store.set_concert_rsvp("loppen::2027-03-02::wishy", "ticket", "Wishy", "Loppen", "2027-03-02", db_path=db, backup_path=bak)
    assert state_store.get_concert_rsvp_map(db_path=db)["loppen::2027-03-02::wishy"] == "ticket"
    assert len(json.loads(bak.read_text())) == 1
    state_store.set_concert_rsvp("loppen::2027-03-02::wishy", "clear", db_path=db, backup_path=bak)
    assert "loppen::2027-03-02::wishy" not in state_store.get_concert_rsvp_map(db_path=db)


def test_label_radar_query_cleaning() -> None:
    import crawl_label_radar as lr

    assert lr.clean_label_query("Domino Recording Co") == "Domino"
    assert lr.clean_label_query("Sub Pop Records") == "Sub Pop"
    assert lr.clean_label_query("Big Scary Monsters") == "Big Scary Monsters"
    assert lr.clean_label_query("Anti/Epitaph") == "Anti"


def test_non_studio_and_rerelease_filters() -> None:
    from album_filters import is_archival_copyright, is_non_studio_album, is_rerelease_title

    # Live albums, concert selections, compilations -> filtered
    for bad in [
        "MTV Hard Rock Live",
        "Delicate Sound of Thunder (Live)",
        "spielerisches später – BÉ FJØRT LIVE",
        "the eternal sunshine tour live",
        "VOLUMES: ONE (SELECTIONS FROM MUSIC CONCERTS 2019-2023)",
        "The Complete Sessions",
        "LIVE DRUGS",
        "Live Versions",
        "Hidden in Pieces: Live",
        "Fatal Optimist (UN-unplugged)",
        "Greatest Hits",
        "Rome (Full Concert)",
        "Auckland, New Zealand, 2020",
        "My Love Is Cool (B-Sides)",
    ]:
        assert is_non_studio_album(bad), f"Expected non-studio: {bad}"

    # Real studio albums with the verb 'live' or normal titles -> kept
    for good in [
        "How Will I Live Without a Body?",
        "Live Through This",
        "No Love Deep Web",
        "They Mean Us",
        "The Gray In Between",
    ]:
        assert not is_non_studio_album(good), f"False positive on studio album: {good}"

    # Re-releases & archival copyrights
    assert is_rerelease_title("Four-Calendar Café (Remastered 2024)")
    assert is_rerelease_title("In Rainbows (20th Anniversary Edition)")
    assert not is_rerelease_title("In Rainbows")
    assert is_archival_copyright(2026, [{"text": "℗ 2006 Anti, Inc.", "type": "P"}])
    assert not is_archival_copyright(2026, [{"text": "℗ 2026 4AD Ltd", "type": "P"}])


def test_v23_caches_outcomes_musicdb_and_seen_live(tmp_path: Path) -> None:
    db = tmp_path / "user_state.sqlite"
    out_bak = tmp_path / "outcomes.json"
    mdb_bak = tmp_path / "musicdb_pending.json"
    live_bak = tmp_path / "seen_live.json"
    state_store.init_state_store(duckdb_path=None, db_path=db)

    # 1. Spotify playlist snapshot cache
    state_store.set_playlist_cache(
        "pl_1",
        "snap_abc",
        album_count=2,
        total_tracks=21,
        albums=[{"spotify_album_id": "a1"}, {"spotify_album_id": "a2"}],
        db_path=db,
    )
    cached = state_store.get_playlist_cache("pl_1", db_path=db)
    assert cached is not None and cached["snapshot_id"] == "snap_abc" and cached["album_count"] == 2
    assert state_store.get_all_playlist_album_counts(db_path=db)["pl_1"]["album_count"] == 2
    state_store.invalidate_playlist_cache("pl_1", db_path=db)
    assert state_store.get_playlist_cache("pl_1", db_path=db) is None

    # 2. On-demand Deezer preview cache
    state_store.set_deezer_cache("bon iver::i i", 999123, "https://img/ii.jpg", status="hit", db_path=db)
    assert state_store.get_deezer_cache("bon iver::i i", db_path=db)["deezer_album_id"] == 999123
    assert state_store.get_deezer_cache_map(db_path=db)["bon iver::i i"] == (999123, "https://img/ii.jpg")

    # 3. Outcome-weighted Rocchio signals (no automatic downgrade of higher-tier outcomes)
    state_store.record_album_outcome("orchid::chaos is me", "best_of", "Orchid", "Chaos Is Me", db_path=db, backup_path=out_bak)
    state_store.record_album_outcome("orchid::chaos is me", "spun_once", "Orchid", "Chaos Is Me", db_path=db, backup_path=out_bak)
    state_store.record_album_outcome("meh::skip", "bounced", "Meh", "Skip", db_path=db, backup_path=out_bak)
    sigs = {r["canonical_album_key"]: r for r in state_store.get_outcome_signals(db_path=db)}
    assert sigs["orchid::chaos is me"]["outcome"] == "best_of"
    assert sigs["orchid::chaos is me"]["weight"] == 1.6
    assert sigs["meh::skip"]["weight"] < 0

    # 4. MusicDB staging bridge
    state_store.stage_musicdb_album(
        "wishy::triple seven", "2026", "sp123", "Wishy", "Triple Seven",
        {"Artist": "Wishy", "Album": "Triple Seven"}, "\tWishy\tTriple Seven",
        db_path=db, pending_path=mdb_bak,
    )
    assert len(state_store.get_musicdb_staged(db_path=db)) == 1
    assert len(json.loads(mdb_bak.read_text())) == 1
    state_store.remove_musicdb_staged("wishy::triple seven", db_path=db, pending_path=mdb_bak)
    assert state_store.get_musicdb_staged(db_path=db) == []

    # 5. Post-gig Seen Live log
    state_store.log_seen_live(
        "loppen::2026-11-10::wishy", "Wishy", "wishy", "Loppen", "2026-11-10", 9.0,
        db_path=db, backup_path=live_bak,
    )
    assert "wishy" in state_store.get_seen_live_artist_norms(db_path=db)
    assert len(json.loads(live_bak.read_text())) == 1


def test_settings_precedence_and_state_store_isolation(tmp_path: Path) -> None:
    import os

    import config

    toml_file = tmp_path / "config.toml"
    toml_data_dir = tmp_path / "toml_data"
    env_data_dir = tmp_path / "env_data"
    toml_vault_dir = tmp_path / "toml_vault"
    toml_file.write_text(
        f'data_dir = "{toml_data_dir}"\n'
        f'vault_dir = "{toml_vault_dir}"\n'
        'listenbrainz_user = "toml_user"\n'
        'port = 9100\n'
    )

    keys = (
        "SONIC_LAKE_CONFIG_PATH",
        "SONIC_LAKE_DATA_DIR",
        "SONIC_LAKE_VAULT_DIR",
        "SONIC_LAKE_LISTENBRAINZ_USER",
        "SONIC_LAKE_PORT",
    )
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for k in keys:
            os.environ.pop(k, None)
        os.environ["SONIC_LAKE_CONFIG_PATH"] = str(toml_file)
        os.environ["SONIC_LAKE_DATA_DIR"] = str(env_data_dir)  # env must beat TOML
        config.reset_settings()

        s = config.get_settings()
        assert s.config_file == toml_file.resolve()
        assert s.data_dir == env_data_dir.resolve()
        assert s.vault_dir == toml_vault_dir.resolve()
        assert s.listenbrainz_user == "toml_user"
        assert s.port == 9100

        # Dynamic state_store resolution: no explicit db_path writes inside env_data_dir
        state_store.init_state_store()
        state_store.set_triage("test::isolated", "queued", "Test", "Isolated")
        assert (env_data_dir / "user_state.sqlite").exists()
        assert (env_data_dir / "user_triage_backup.json").exists()
        assert state_store.get_triage_map()["test::isolated"] == "queued"
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        config.reset_settings()


def test_logging_ring_buffer_and_system_status(tmp_path: Path) -> None:
    import os

    import config
    import logging_config
    from routers import system

    keys = (
        "SONIC_LAKE_DATA_DIR",
        "SONIC_LAKE_LOG_DIR",
        "SONIC_LAKE_VAULT_DIR",
        "SPOTIFY_CLIENT_ID",
        "SPOTIFY_CLIENT_SECRET",
        "LISTENBRAINZ_TOKEN",
    )
    saved = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["SONIC_LAKE_DATA_DIR"] = str(tmp_path)
        os.environ["SONIC_LAKE_VAULT_DIR"] = str(tmp_path / "vault")
        os.environ.pop("SONIC_LAKE_LOG_DIR", None)
        os.environ["SPOTIFY_CLIENT_ID"] = "fake-id"
        os.environ["SPOTIFY_CLIENT_SECRET"] = "super-secret-xyz"
        os.environ["LISTENBRAINZ_TOKEN"] = "lb-secret-abc"
        config.reset_settings()

        logging_config.clear_recent_issues()
        log_file = logging_config.configure_logging(force=True)
        log = logging_config.get_logger("test")
        log.info("routine startup info")
        log.warning("synthetic parquet hiccup")

        # Flush rotating file handler
        for h in logging_config.logging.getLogger(logging_config.ROOT_LOGGER_NAME).handlers:
            h.flush()

        text = log_file.read_text(encoding="utf-8")
        assert "INFO" in text and "routine startup info" in text
        assert "WARNING" in text and "synthetic parquet hiccup" in text

        issues = logging_config.get_recent_issues()
        assert len(issues) == 1
        assert issues[0]["level"] == "WARNING"
        assert "synthetic parquet hiccup" in issues[0]["message"]

        status = system.api_system_status()
        serialized = json.dumps(status)
        assert status["status"] == "degraded"  # no duckdb in empty tmp_path
        assert status["integrations"]["spotify_configured"] is True
        assert status["integrations"]["listenbrainz_token_configured"] is True
        assert "super-secret-xyz" not in serialized
        assert "lb-secret-abc" not in serialized
        assert status["recent_issue_count"] == 1
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        config.reset_settings()
        logging_config.clear_recent_issues()
        logging_config.configure_logging(force=True)


def test_openapi_exports_typed_response_schemas() -> None:
    import main

    spec = main.app.openapi()
    exported = set(spec["components"]["schemas"].keys())
    required = {
        "HealthResponse",
        "SystemStatusResponse",
        "VaultLibraryResponse",
        "VaultAuditResponse",
        "CopenhagenToursResponse",
        "RecommendationsResponse",
        "LabelRadarResponse",
        "RediscoveryResponse",
        "VibeResponse",
        "MusicDbResponse",
    }
    missing = required - exported
    assert not missing, f"Missing OpenAPI response schemas: {sorted(missing)}"


def test_vault_genre_normalization() -> None:
    import ingest_vault

    # ID3v1 junk & numeric codes are dropped cleanly
    assert ingest_vault.normalize_genres("Trop Rock") == ""
    assert ingest_vault.normalize_genres(["Other", "Unknown", "(17)", "Trop Rock"]) == ""

    # Synonyms collapse into a tight canonical taxonomy
    assert ingest_vault.normalize_genres("hip.hop") == "hip-hop"
    assert ingest_vault.normalize_genres("Rap & Hip-Hop") == "hip-hop"
    assert ingest_vault.normalize_genres("Blackened Shoegaze") == "shoegaze"
    assert ingest_vault.normalize_genres("Indie / Dream Pop") == "indie, shoegaze"
    assert ingest_vault.normalize_genres("Dance & House") == "electronic"

    # Strict max_tags=2 cap prevents genre bloat
    assert ingest_vault.normalize_genres("Indie Rock, Shoegaze, Post-Punk, Noise Rock", max_tags=2) == "indie, shoegaze"
