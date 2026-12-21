#!/usr/bin/env python3
"""Dual-Split Temporal Holdout Evaluation & Validation Calibration Harness (v1.0).

Addresses Issue #1 cleanly:
  1. Evaluates the EXACT shipped `ranker.score_candidates()` function (zero code divergence).
  2. Applies `max_year` cutoff to Scene Graph PPR, Session Item2Vec, and favorite profiles.
  3. Supports `--calibrate` to grid-search Overall & Cold-Start weights strictly on a
     `train <= 2022 -> validate 2023–2024` split, then evaluates untouched ONCE on
     `train <= 2024 -> test 2025–2026`.
  4. Reports BOTH Overall and Brand-New Artists (Cold-Start) slices, plus an explicit
     Out-of-Bubble distractor check once `raw_unbiased_catalog.parquet` is embedded.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import duckdb
from rich.console import Console
from rich.table import Table
from scipy.stats import spearmanr

import graph_ppr
import ranker
import train_item2vec

console = Console()
ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"


def dcg_at_k(relevances: list[float], k: int) -> float:
    return sum(rel / math.log2(i + 2) for i, rel in enumerate(relevances[:k]))


def ndcg_at_k(ranked_keys: list[str], ground_truth: dict[str, float], k: int) -> float:
    rels = [ground_truth.get(key, 0.0) for key in ranked_keys[:k]]
    ideal = sorted(ground_truth.values(), reverse=True)[:k]
    idcg = dcg_at_k(ideal, k)
    return dcg_at_k(rels, k) / idcg if idcg > 0 else 0.0


def recall_at_k(ranked_keys: list[str], gt_set: set[str], k: int) -> float:
    if not gt_set:
        return 0.0
    hits = sum(1 for key in ranked_keys[:k] if key in gt_set)
    return hits / len(gt_set)


def eval_ranking(name: str, ranked_items: list[dict], gt_weights: dict[str, float]) -> dict:
    keys = [x["canonical_album_key"] for x in ranked_items]
    gt_set = set(gt_weights.keys())
    r20 = recall_at_k(keys, gt_set, 20)
    r50 = recall_at_k(keys, gt_set, 50)
    n10 = ndcg_at_k(keys, gt_weights, 10)
    n20 = ndcg_at_k(keys, gt_weights, 20)
    cov20 = len({x["artist_norm"] for x in ranked_items[:20]})

    pops = [x["popularity"] for x in ranked_items if x.get("popularity") is not None]
    ranks = [-i for i, x in enumerate(ranked_items) if x.get("popularity") is not None]
    pop_rho = float(spearmanr(ranks, pops).statistic) if len(pops) >= 10 else 0.0
    if math.isnan(pop_rho):
        pop_rho = 0.0

    return {
        "tower": name,
        "recall_20": r20,
        "recall_50": r50,
        "ndcg_10": n10,
        "ndcg_20": n20,
        "coverage_20": cov20,
        "pop_bias_rho": pop_rho,
    }


def build_temporal_split(
    con: duckdb.DuckDBPyConnection,
    clap_lookup: dict,
    train_max_year: int,
    eval_min_year: int,
    eval_max_year: int,
) -> tuple[list[dict], dict[str, float], list[dict], dict[str, float], dict, dict]:
    """Construct zero-leakage train <= train_max_year towers and eval [eval_min_year..eval_max_year] pool."""
    pre_keys = {
        r[0]
        for r in con.execute(
            """
            select distinct canonical_album_key from main_silver.int_listening_sessions
            where listen_year <= ? and canonical_album_key is not null
            union
            select canonical_album_key from main_silver.stg_musicdb_albums where musicdb_year <= ?
            """,
            [train_max_year, train_max_year],
        ).fetchall()
    }
    pre_artists = {
        r[0]
        for r in con.execute(
            """
            select distinct artist_norm from main_silver.int_listening_sessions where listen_year <= ?
            union
            select distinct artist_norm from main_silver.stg_musicdb_albums where musicdb_year <= ?
            """,
            [train_max_year, train_max_year],
        ).fetchall()
    }

    gt_rows = con.execute(
        """
        select
            canonical_album_key, artist_norm, artist, album,
            is_favorite, musicdb_rank, musicdb_year, total_plays, popularity, genres, label
        from main_gold.mart_album_engagement
        where (in_musicdb and musicdb_year between ? and ?)
           or (total_plays >= 25 and extract(year from first_played_at) between ? and ?)
        """,
        [eval_min_year, eval_max_year, eval_min_year, eval_max_year],
    ).fetchall()

    gt_weights: dict[str, float] = {}
    pool_map: dict[str, dict] = {}
    for key, anorm, artist, album, is_fav, mrank, myr, plays, pop, genres, label in gt_rows:
        if key in pre_keys:
            continue
        rel = 3.0 if (is_fav or (mrank is not None and mrank <= 10)) else (2.0 if myr and eval_min_year <= myr <= eval_max_year else 1.5)
        gt_weights[key] = rel
        pool_map[key] = {
            "canonical_album_key": key,
            "artist_norm": anorm,
            "artist": artist,
            "album": album,
            "popularity": pop,
            "genres": genres or "",
            "label": label or "",
            "is_brand_new": anorm not in pre_artists,
            "candidate_pool": "positive",
        }

    neg_rows = con.execute(
        """
        select canonical_album_key, artist_norm, artist, album, popularity, genres, label, candidate_pool
        from main_gold.mart_unheard_candidates
        where is_unheard_album
          and (release_year is null or release_year <= ?)
        """,
        [eval_max_year],
    ).fetchall()
    for key, anorm, artist, album, pop, genres, label, cpool in neg_rows:
        if key not in pre_keys and key not in pool_map:
            pool_map[key] = {
                "canonical_album_key": key,
                "artist_norm": anorm,
                "artist": artist,
                "album": album,
                "popularity": pop,
                "genres": genres or "",
                "label": label or "",
                "is_brand_new": anorm not in pre_artists,
                "candidate_pool": cpool,
            }

    eval_pool = [v for k, v in pool_map.items() if k in clap_lookup]
    eval_gt = {k: v for k, v in gt_weights.items() if k in clap_lookup}
    cold_pool = [v for v in eval_pool if v["is_brand_new"]]
    cold_gt = {k: v for k, v in eval_gt.items() if pool_map[k]["is_brand_new"]}

    ppr_rows = graph_ppr.run_ppr(con, max_year=train_max_year)
    ppr_cut = {
        r["artist_norm"]: {
            "score": float(r["ppr_score"]),
            "provenance": r.get("provenance") or "",
            "degree": int(r.get("graph_degree") or 0),
        }
        for r in ppr_rows
    }
    sessions_cut, _ = train_item2vec.load_sessions(con, max_year=train_max_year, min_count=4)
    vocab_cut, emb_cut = train_item2vec.train_item2vec(sessions_cut, dim=64, epochs=10)
    i2v_cut = {a: emb_cut[i] for i, a in enumerate(vocab_cut)}

    towers_cut = {"clap": clap_lookup, "ppr": ppr_cut, "i2v": i2v_cut}
    favs_cut = ranker.load_favorite_profiles(con, towers_cut, max_year=train_max_year)
    return eval_pool, eval_gt, cold_pool, cold_gt, towers_cut, favs_cut


def calibrate_weights(
    val_pool: list[dict],
    val_gt: dict[str, float],
    towers: dict,
    favs: dict,
    clap_lookup: dict,
    candidates_grid: list[list[tuple[str, float]]],
    label: str,
) -> list[tuple[str, float]]:
    best_w = candidates_grid[0]
    best_score = -1.0
    for w in candidates_grid:
        scored = ranker.score_candidates(val_pool, towers=towers, favs=favs, tower_weights=w)
        mmr = ranker.mmr_select(scored, clap_lookup, top_k=60, max_per_artist=1)
        m = eval_ranking("cand", mmr, val_gt)
        if m["ndcg_20"] > best_score:
            best_score = m["ndcg_20"]
            best_w = w
    w_str = ", ".join(f"{k.replace('_score','')}={v:.2f}" for k, v in best_w)
    console.print(f"  [green]Calibrated {label} on 2023–2024 Val[/green] -> {w_str} (Val NDCG@20={best_score:.3f})")
    return best_w


def print_slice_table(title: str, scored_items: list[dict], gt_weights: dict[str, float], clap_lookup: dict) -> None:
    def rank_by(field: str) -> list[dict]:
        return sorted(scored_items, key=lambda x: (x.get(field) if x.get(field) is not None else -1e9), reverse=True)

    mmr_ranked = ranker.mmr_select(list(scored_items), clap_lookup, top_k=min(100, len(scored_items)), max_per_artist=1)

    results = [
        eval_ranking("Baseline: Popularity Only", rank_by("popularity"), gt_weights),
        eval_ranking("Tower A: CLAP 512-D (Centered)", rank_by("clap_score"), gt_weights),
        eval_ranking("Tower B: Scene Graph PPR", rank_by("ppr_score"), gt_weights),
        eval_ranking("Tower C: Session Item2Vec", rank_by("i2v_score"), gt_weights),
        eval_ranking("Tower D: Genre/Tag Profile", rank_by("tag_score"), gt_weights),
        eval_ranking("Shipped 4-Tower RRF (No Pop)", scored_items, gt_weights),
        eval_ranking("Shipped 4-Tower RRF + MMR", mmr_ranked, gt_weights),
    ]

    tbl = Table(title=title)
    for col in ["Model / Tower", "Recall@20", "Recall@50", "NDCG@10", "NDCG@20", "Artists@20", "Pop-Bias ρ"]:
        tbl.add_column(col, justify="right" if col != "Model / Tower" else "left")
    for r in results:
        tbl.add_row(
            r["tower"],
            f"{r['recall_20']*100:.1f}%",
            f"{r['recall_50']*100:.1f}%",
            f"{r['ndcg_10']:.3f}",
            f"{r['ndcg_20']:.3f}",
            str(r["coverage_20"]),
            f"{r['pop_bias_rho']:+.3f}",
        )
    console.print(tbl)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sonic Lake Dual-Split Temporal Holdout Benchmark")
    parser.add_argument("--calibrate", action="store_true", help="Tune weights on 2023–2024 validation split before testing once on 2025–2026")
    args = parser.parse_args()

    con = duckdb.connect(str(DB_PATH), read_only=True)
    full_towers = ranker.load_towers()
    clap_lookup = full_towers["clap"]

    overall_weights = ranker.DEFAULT_TOWER_WEIGHTS
    cold_weights = ranker.COLD_START_TOWER_WEIGHTS

    if args.calibrate:
        console.rule("[bold magenta]Step 1: Validation Split Calibration (Train <= 2022 -> Validate 2023–2024)[/bold magenta]")
        val_pool, val_gt, val_cold, val_cold_gt, val_towers, val_favs = build_temporal_split(
            con, clap_lookup, train_max_year=2022, eval_min_year=2023, eval_max_year=2024
        )
        console.print(
            f"  Validation Pool: [bold]{len(val_pool):,}[/bold] (pos={len(val_gt)}) | Cold-Start Val: [bold]{len(val_cold):,}[/bold] (pos={len(val_cold_gt)})"
        )
        overall_grid = [
            [("clap_score", 0.30), ("ppr_score", 0.40), ("tag_score", 0.15), ("i2v_score", 0.15)],
            [("clap_score", 0.25), ("ppr_score", 0.35), ("tag_score", 0.20), ("i2v_score", 0.20)],
            [("clap_score", 0.20), ("ppr_score", 0.35), ("tag_score", 0.25), ("i2v_score", 0.20)],
            [("clap_score", 0.35), ("ppr_score", 0.30), ("tag_score", 0.20), ("i2v_score", 0.15)],
            [("clap_score", 0.25), ("ppr_score", 0.30), ("tag_score", 0.30), ("i2v_score", 0.15)],
        ]
        cold_grid = [
            [("clap_score", 0.45), ("tag_score", 0.30), ("ppr_score", 0.25)],
            [("clap_score", 0.50), ("tag_score", 0.40), ("ppr_score", 0.10)],
            [("clap_score", 0.40), ("tag_score", 0.50), ("ppr_score", 0.10)],
            [("clap_score", 0.60), ("tag_score", 0.40)],
            [("clap_score", 0.35), ("tag_score", 0.55), ("ppr_score", 0.10)],
        ]
        if len(val_gt) >= 5:
            overall_weights = calibrate_weights(val_pool, val_gt, val_towers, val_favs, clap_lookup, overall_grid, "Overall")
        if len(val_cold_gt) >= 5:
            cold_weights = calibrate_weights(val_cold, val_cold_gt, val_towers, val_favs, clap_lookup, cold_grid, "Cold-Start")

    console.rule("[bold cyan]Untouched Temporal Test Split (Train <= 2024 -> Predict 2025–2026)[/bold cyan]")
    eval_pool, eval_gt, cold_pool, cold_gt, towers_24, favs_24 = build_temporal_split(
        con, clap_lookup, train_max_year=2024, eval_min_year=2025, eval_max_year=2026
    )
    oob_cnt = sum(1 for x in eval_pool if x.get("candidate_pool") == "out_of_bubble")
    console.print(
        f"  Overall Pool: [bold]{len(eval_pool):,}[/bold] albums ({oob_cnt:,} out-of-bubble distractors) | Positives: [bold]{len(eval_gt):,}[/bold]"
    )
    console.print(
        f"  Brand-New Artists Slice (0 plays <=2024): [bold]{len(cold_pool):,}[/bold] albums | Positives: [bold]{len(cold_gt):,}[/bold]"
    )

    if len(eval_gt) < 5:
        console.print("[yellow]Too few embedded 2025–2026 positives — run embed_clap.py first![/yellow]")
        con.close()
        return

    scored_all = ranker.score_candidates(eval_pool, towers=towers_24, favs=favs_24, tower_weights=overall_weights)
    print_slice_table(
        f"Slice 1: Overall 2025–2026 Discoveries (n={len(eval_pool)}, pos={len(eval_gt)})",
        scored_all,
        eval_gt,
        clap_lookup,
    )

    if len(cold_gt) >= 3:
        scored_cold = ranker.score_candidates(cold_pool, towers=towers_24, favs=favs_24, tower_weights=cold_weights)
        print_slice_table(
            f"Slice 2: Brand-New Artists Only / Cold-Start (n={len(cold_pool)}, pos={len(cold_gt)})",
            scored_cold,
            cold_gt,
            clap_lookup,
        )

    con.close()


if __name__ == "__main__":
    main()
