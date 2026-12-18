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
    state_store.set_triage("paramore::riot", "dismissed", "Paramore", "Riot!", db_path=db, backup_path=bak)

    tmap = state_store.get_triage_map(db_path=db)
    assert tmap["orchid::chaos is me"] == "queued"
    assert tmap["paramore::riot"] == "dismissed"
    assert state_store.get_dismissed_keys(db_path=db) == ["paramore::riot"]

    backup_data = json.loads(bak.read_text())
    assert len(backup_data) == 2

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

    base_pop = next(x for x in base if x["canonical_album_key"] == "cand::mix")["clap_score"]
    pen_pop = next(x for x in penalized if x["canonical_album_key"] == "cand::mix")["clap_score"]
    assert pen_pop < base_pop

    mmr = ranker.mmr_select(penalized, towers["clap"], top_k=3, max_per_artist=1)
    assert len({x["artist_norm"] for x in mmr}) == len(mmr)
