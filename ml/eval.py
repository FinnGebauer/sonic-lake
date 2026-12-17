#!/usr/bin/env python3
"""Strict Temporal Holdout Evaluation Harness (Anti-Leakage Benchmark).

Trains EVERY tower strictly on history <= 2024-12-31, then evaluates predicting
Finn's 2025–2026 MusicDB Top-20 & high-engagement ListenBrainz discoveries
(strictly albums with ZERO plays before 2025!).

Benchmarks individual towers vs. the Hybrid Ensemble on:
  - Recall@20 & Recall@50
  - NDCG@10 & NDCG@20
  - Artist Coverage@20
  - Popularity-Bias Audit (Spearman correlation between predicted rank and Spotify popularity)
"""

from __future__ import annotations

import math
from pathlib import Path

import duckdb
import numpy as np
import pyarrow.parquet as pq
from rich.console import Console
from rich.table import Table
from scipy.stats import spearmanr

import graph_ppr
import train_item2vec

console = Console()

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
CLAP_PATH = ROOT / "data" / "ml" / "tower_a_clap.parquet"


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


def eval_ranking(
    name: str,
    ranked_items: list[dict],
    gt_weights: dict[str, float],
) -> dict:
    keys = [x["key"] for x in ranked_items]
    gt_set = set(gt_weights.keys())
    r20 = recall_at_k(keys, gt_set, 20)
    r50 = recall_at_k(keys, gt_set, 50)
    n10 = ndcg_at_k(keys, gt_weights, 10)
    n20 = ndcg_at_k(keys, gt_weights, 20)
    cov20 = len({x["artist_norm"] for x in ranked_items[:20]})

    # Popularity-Bias Audit: positive Spearman with (-rank) means model favors mainstream popularity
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


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)

    # 1. Ground truth: 2025–2026 MusicDB albums & high-engagement (>=20 plays) ListenBrainz discoveries
    #    STRICTLY excluding any album played before 2025-01-01!
    pre25_keys = {
        r[0] for r in con.execute("""
            select distinct canonical_album_key
            from main_silver.int_listening_sessions
            where listen_year <= 2024 and canonical_album_key is not null
        """).fetchall()
    }
    pre25_mdb = {
        r[0] for r in con.execute("""
            select canonical_album_key from main_silver.stg_musicdb_albums where musicdb_year <= 2024
        """).fetchall()
    }
    seen_before_2025 = pre25_keys | pre25_mdb

    gt_rows = con.execute("""
        select
            canonical_album_key,
            artist_norm,
            artist,
            album,
            is_favorite,
            musicdb_rank,
            musicdb_year,
            total_plays,
            popularity
        from main_gold.mart_album_engagement
        where (in_musicdb and musicdb_year >= 2025)
           or (total_plays >= 25 and extract(year from first_played_at) >= 2025)
    """).fetchall()

    gt_weights: dict[str, float] = {}
    pool_map: dict[str, dict] = {}
    for key, anorm, artist, album, is_fav, mrank, myr, plays, pop in gt_rows:
        if key in seen_before_2025:
            continue
        rel = 3.0 if (is_fav or (mrank is not None and mrank <= 10)) else (2.0 if myr and myr >= 2025 else 1.5)
        gt_weights[key] = rel
        pool_map[key] = {
            "key": key,
            "artist_norm": anorm,
            "artist": artist,
            "album": album,
            "popularity": pop,
        }

    # Add negative/distractor candidates: all 2025–2026 & unheard external catalog albums not played <= 2024
    neg_rows = con.execute("""
        select canonical_album_key, artist_norm, artist, album, popularity
        from main_gold.mart_unheard_candidates
        where is_unheard_album
    """).fetchall()
    for key, anorm, artist, album, pop in neg_rows:
        if key not in seen_before_2025 and key not in pool_map:
            pool_map[key] = {
                "key": key,
                "artist_norm": anorm,
                "artist": artist,
                "album": album,
                "popularity": pop,
            }

    # Restrict evaluation pool to albums with CLAP embeddings so every tower is compared fairly on the exact same pool!
    clap_lookup: dict[str, np.ndarray] = {}
    if CLAP_PATH.exists():
        raw_rows = pq.read_table(CLAP_PATH).to_pylist()
        raw_mat = np.array([r["clap_vec"] for r in raw_rows], dtype=np.float32)
        # Mean-center CLAP audio embeddings to remove narrow-cone anisotropy ("All-But-The-Top")
        mean_vec = raw_mat.mean(axis=0, keepdims=True)
        centered = raw_mat - mean_vec
        centered = centered / np.maximum(np.linalg.norm(centered, axis=1, keepdims=True), 1e-8)
        for r, cv in zip(raw_rows, centered):
            clap_lookup[r["canonical_album_key"]] = cv

    eval_pool = [v for k, v in pool_map.items() if k in clap_lookup]
    eval_gt = {k: v for k, v in gt_weights.items() if k in clap_lookup}
    console.rule("[bold cyan]Strict Temporal Holdout Evaluation (Train <= 2024 -> Predict 2025–2026)[/bold cyan]")
    console.print(f"  Evaluation Pool: [bold]{len(eval_pool):,}[/bold] candidate albums | Positives (2025–2026 discoveries): [bold]{len(eval_gt):,}[/bold]")

    if len(eval_gt) < 5:
        console.print("[yellow]Too few embedded 2025–2026 positives yet — run embed_clap.py first![/yellow]")
        return

    # 2. Train <= 2024 Towers (ZERO post-2024 leakage!)
    console.print("  Training <= 2024 Tower B (Degree-Normalized Scene Graph PPR)...")
    ppr_rows = graph_ppr.run_ppr(con, max_year=2024)
    ppr_map = {r["artist_norm"]: r["ppr_score"] for r in ppr_rows}

    console.print("  Training <= 2024 Tower C (Session Item2Vec)...")
    sessions_24, _ = train_item2vec.load_sessions(con, max_year=2024, min_count=4)
    vocab_24, emb_24 = train_item2vec.train_item2vec(sessions_24, dim=64, epochs=10)
    i2v_map = {a: emb_24[i] for i, a in enumerate(vocab_24)}

    # Pre-2025 favorites CLAP & Item2Vec profiles
    fav_24 = con.execute("""
        select canonical_album_key, artist_norm
        from main_gold.mart_album_engagement
        where (is_favorite and musicdb_year <= 2024)
           or (total_plays >= 50 and extract(year from first_played_at) <= 2024)
    """).fetchall()
    fav_clap_24 = np.array([clap_lookup[k] for k, _ in fav_24 if k in clap_lookup], dtype=np.float32)
    fav_i2v_24 = np.array([i2v_map[a] for _, a in fav_24 if a in i2v_map], dtype=np.float32)

    # 11D Audio baseline (<= 2024 MusicDB mean vs candidate? Compare against popularity baseline!)
    # Score every album in eval_pool across all towers
    scores_pop: dict[str, float] = {}
    scores_clap: dict[str, float] = {}
    scores_ppr: dict[str, float] = {}
    scores_i2v: dict[str, float] = {}

    for item in eval_pool:
        k = item["key"]
        an = item["artist_norm"]
        scores_pop[k] = float(item["popularity"] or 0.0)

        cv = clap_lookup[k]
        sims = fav_clap_24 @ cv
        scores_clap[k] = float(np.sort(sims)[-5:].mean())

        scores_ppr[k] = float(ppr_map.get(an, 0.0))

        if an in i2v_map and len(fav_i2v_24) > 0:
            isims = fav_i2v_24 @ i2v_map[an]
            scores_i2v[k] = float(np.sort(isims)[-5:].mean())
        else:
            scores_i2v[k] = 0.0

    def rank_by(sc_map: dict[str, float]) -> list[dict]:
        return sorted(eval_pool, key=lambda x: sc_map.get(x["key"], -1e9), reverse=True)

    # Hybrid RRF across CLAP (centered) + PPR + Item2Vec (ZERO popularity!)
    rrf_k = 30.0
    rrf = {x["key"]: 0.0 for x in eval_pool}
    for sc_map, w in [(scores_clap, 0.25), (scores_ppr, 0.45), (scores_i2v, 0.30)]:
        ordered = [x["key"] for x in rank_by(sc_map) if sc_map[x["key"]] > 0]
        for rank, key in enumerate(ordered, 1):
            rrf[key] += w / (rrf_k + rank)

    results = [
        eval_ranking("Baseline: Popularity Only", rank_by(scores_pop), eval_gt),
        eval_ranking("Tower A: CLAP 512-D (Centered k-NN)", rank_by(scores_clap), eval_gt),
        eval_ranking("Tower B: Scene Graph PPR", rank_by(scores_ppr), eval_gt),
        eval_ranking("Tower C: Session Item2Vec", rank_by(scores_i2v), eval_gt),
        eval_ranking("Hybrid Ensemble (RRF, No Pop)", rank_by(rrf), eval_gt),
    ]

    tbl = Table(title="Temporal Holdout Benchmark (Train <= 2024 -> Predict 2025–2026)")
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
    con.close()


if __name__ == "__main__":
    main()
