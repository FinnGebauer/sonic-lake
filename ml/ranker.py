#!/usr/bin/env python3
"""Stage 2 Hybrid Multi-Tower Ranker, Cosine Similarity 3.0 & Zero-Shot CLAP Vibe Search.

Combines all 4 orthogonal signal towers over Finn's Sonic Lake:
  - Tower A: LAION-CLAP 512-D neural audio embeddings (3-track mean-pooled on M1 MPS)
  - Tower B: Degree-Normalized Scene Genealogy Graph Personalized PageRank (PPR)
  - Tower C: Personal 12-Year Session Item2Vec (64-D listening flow embeddings)
  - Tower D: MusicBrainz/Spotify Crowd Tag TF-IDF + 11D Audio Cosine

Supports:
  - `recommend`: 4-Tower Reciprocal Rank Fusion + Rocchio Dismiss Feedback + MMR diversity
  - `vibe`:      Zero-Shot Text-to-Audio cosine search using `laion/clap-htsat-unfused`
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from collections import Counter
from pathlib import Path

import duckdb
import numpy as np
import pyarrow.parquet as pq
from rich.console import Console
from rich.table import Table

console = Console()

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))
if str(ROOT / "backend" / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend" / "app"))

from text_norm import norm_text  # noqa: E402
import state_store  # noqa: E402

DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
ML_DIR = ROOT / "data" / "ml"
CLAP_PATH = ML_DIR / "tower_a_clap.parquet"
PPR_PATH = ML_DIR / "tower_b_ppr.parquet"
I2V_PATH = ML_DIR / "tower_c_item2vec.parquet"
TWINS_PATH = ML_DIR / "tower_e_taste_twins.parquet"
MODEL_ID = "laion/clap-htsat-unfused"
# Calibrated strictly on 2023–2024 temporal validation split (train <= 2022) in ml/eval.py --calibrate
DEFAULT_TOWER_WEIGHTS: list[tuple[str, float]] = [
    ("clap_score", 0.25),
    ("ppr_score", 0.30),
    ("tag_score", 0.15),
    ("i2v_score", 0.15),
    ("twin_score", 0.15),
]
# Brand-new artist mode (calibrated on 2023–2024 Cold-Start Val split; Session Item2Vec is naturally silent)
COLD_START_TOWER_WEIGHTS: list[tuple[str, float]] = [
    ("clap_score", 0.30),
    ("tag_score", 0.45),
    ("ppr_score", 0.10),
    ("twin_score", 0.15),
]
# Graph-independent ("Out-of-Bubble") mode: pure neural audio + tags + human Taste Twins!
OUT_OF_BUBBLE_WEIGHTS: list[tuple[str, float]] = [
    ("clap_score", 0.60),
    ("tag_score", 0.25),
    ("twin_score", 0.15),
]


def load_towers() -> dict:
    """Load precomputed CLAP (raw + centered), PPR, Item2Vec, and Tower E ListenBrainz Taste Twins."""
    data: dict = {"clap": {}, "ppr": {}, "i2v": {}, "twins_album": {}, "twins_artist": {}}
    if CLAP_PATH.exists():
        raw_rows = pq.read_table(CLAP_PATH).to_pylist()
        raw_mat = np.array([r["clap_vec"] for r in raw_rows], dtype=np.float32)
        mean_vec = raw_mat.mean(axis=0, keepdims=True)
        centered = raw_mat - mean_vec
        centered = centered / np.maximum(np.linalg.norm(centered, axis=1, keepdims=True), 1e-8)
        for r, rv, cv in zip(raw_rows, raw_mat, centered):
            data["clap"][r["canonical_album_key"]] = {
                "vec": cv,       # mean-centered for sharp audio-to-audio cosine
                "raw_vec": rv,   # raw unit vector aligned with CLAP text encoder
                "spread": float(r.get("sonic_spread") or 0.0),
                "umap_x": float(r.get("umap_x") or 0.0),
                "umap_y": float(r.get("umap_y") or 0.0),
            }
    if PPR_PATH.exists():
        for r in pq.read_table(PPR_PATH).to_pylist():
            data["ppr"][r["artist_norm"]] = {
                "score": float(r["ppr_score"]),
                "provenance": r.get("provenance") or "",
                "degree": int(r.get("graph_degree") or 0),
            }
    if I2V_PATH.exists():
        for r in pq.read_table(I2V_PATH).to_pylist():
            data["i2v"][r["artist_norm"]] = np.array(r["vec"], dtype=np.float32)
    if TWINS_PATH.exists():
        for r in pq.read_table(TWINS_PATH).to_pylist():
            data["twins_album"][r["canonical_album_key"]] = {
                "score": float(r.get("twin_score") or 0.0),
                "count": int(r.get("twin_count") or 0),
                "top_twins": r.get("top_twins") or "",
            }
            an = r["artist_norm"]
            cur = data["twins_artist"].get(an)
            asc = float(r.get("artist_twin_score") or 0.0)
            if cur is None or asc > cur["score"]:
                data["twins_artist"][an] = {
                    "score": asc,
                    "count": int(r.get("artist_twin_count") or 0),
                    "top_twins": r.get("top_twins") or "",
                }
    return data


def load_favorite_profiles(con: duckdb.DuckDBPyConnection, towers: dict, max_year: int | None = None) -> dict:
    """Extract Finn's top MusicDB Favorites + high-engagement albums for k-NN CLAP & Item2Vec queries."""
    yr_clause = f"and coalesce(musicdb_year, extract(year from first_played_at)::int) <= {int(max_year)}" if max_year else ""
    rows = con.execute(f"""
        select canonical_album_key, artist_norm, artist, album, total_plays, is_favorite, musicdb_year, genres
        from main_gold.mart_album_engagement
        where (is_favorite or total_plays >= 50) {yr_clause}
        order by is_favorite desc, total_plays desc
    """).fetchall()

    fav_clap: list[tuple[str, str, np.ndarray, float]] = []
    fav_i2v: list[tuple[str, np.ndarray, float]] = []
    seen_art = set()
    tag_counts: Counter[str] = Counter()

    for key, anorm, artist, album, plays, is_fav, mdb_yr, genres in rows:
        w = (2.5 if is_fav else 1.0) * math.log1p(max(plays, 10))
        if key in towers["clap"]:
            fav_clap.append((key, f"{artist} — {album}", towers["clap"][key]["vec"], w))
        if anorm in towers["i2v"] and anorm not in seen_art:
            seen_art.add(anorm)
            fav_i2v.append((artist, towers["i2v"][anorm], w))
        if genres:
            for g in genres.split(","):
                gt = g.strip().lower()
                if gt:
                    tag_counts[gt] += 1

    # Add MusicBrainz artist tags for top artists
    for tag, cnt in con.execute("""
        select t.tag, count(*) as n
        from main_silver.dim_artist_tags t
        join main_gold.mart_concerts_crossover c on t.artist_norm = c.artist_norm
        where c.musicdb_favorites > 0 or c.total_plays >= 60
        group by t.tag
    """).fetchall():
        tag_counts[tag.lower()] += int(cnt)

    return {"clap": fav_clap, "i2v": fav_i2v, "tag_profile": tag_counts}


def mmr_select(
    scored_items: list[dict],
    clap_lookup: dict,
    top_k: int = 15,
    lam: float = 0.78,
    max_per_artist: int = 1,
) -> list[dict]:
    """Maximal Marginal Relevance diversity re-ranking with artist cap."""
    selected: list[dict] = []
    artist_counts: Counter[str] = Counter()
    remaining = list(scored_items)

    while remaining and len(selected) < top_k:
        best_idx = -1
        best_val = -1e9
        for idx, cand in enumerate(remaining):
            anorm = cand["artist_norm"]
            if artist_counts[anorm] >= max_per_artist:
                continue
            rel = cand["hybrid_score"]
            if not selected or cand["canonical_album_key"] not in clap_lookup:
                mmr_val = rel
            else:
                cv = clap_lookup[cand["canonical_album_key"]]["vec"]
                max_sim = 0.0
                for s in selected:
                    sk = s["canonical_album_key"]
                    if sk in clap_lookup:
                        sim = float(np.dot(cv, clap_lookup[sk]["vec"]))
                        if sim > max_sim:
                            max_sim = sim
                mmr_val = lam * rel - (1.0 - lam) * max_sim
            if mmr_val > best_val:
                best_val = mmr_val
                best_idx = idx
        if best_idx < 0:
            break
        pick = remaining.pop(best_idx)
        selected.append(pick)
        artist_counts[pick["artist_norm"]] += 1
    return selected


def load_dismissed_signals(con: duckdb.DuckDBPyConnection | None, towers: dict) -> tuple[np.ndarray | None, Counter]:
    """Load dismissed albums from isolated SQLite state store (with legacy DuckDB fallback)."""
    dismissed_vecs: list[np.ndarray] = []
    dismissed_prov: Counter[str] = Counter()

    keys = state_store.get_dismissed_keys()
    if not keys and con is not None:
        try:
            keys = [
                r[0]
                for r in con.execute(
                    "select canonical_album_key from app_state.user_triage where status = 'dismissed'"
                ).fetchall()
            ]
        except Exception:
            keys = []

    for key in keys:
        if key in towers["clap"]:
            dismissed_vecs.append(towers["clap"][key]["vec"])
        anorm = key.split("::", 1)[0] if "::" in key else ""
        pinfo = towers["ppr"].get(anorm)
        if pinfo and pinfo.get("provenance"):
            dismissed_prov[pinfo["provenance"]] += 1

    if not dismissed_vecs:
        return None, dismissed_prov
    neg_centroid = np.mean(np.array(dismissed_vecs, dtype=np.float32), axis=0)
    neg_centroid /= max(float(np.linalg.norm(neg_centroid)), 1e-8)
    return neg_centroid, dismissed_prov


def score_candidates(
    candidates: list[dict],
    towers: dict,
    favs: dict,
    neg_clap_vec: np.ndarray | None = None,
    dismissed_prov: Counter | None = None,
    seed_clap_vec: np.ndarray | None = None,
    seed_label: str | None = None,
    tower_weights: list[tuple[str, float]] | None = None,
    rrf_k: float = 30.0,
) -> list[dict]:
    """Score candidate albums across all 4 towers + optional Rocchio feedback + RRF fusion.

    Shared by both production `/api/recommendations` (`recommend_unheard`) and `ml/eval.py`
    so the offline benchmark evaluates the exact shipped scoring function.
    """
    if not candidates:
        return []

    dismissed_prov = dismissed_prov or Counter()
    tower_specs = tower_weights or DEFAULT_TOWER_WEIGHTS

    fav_clap_mat = np.array([x[2] for x in favs["clap"]], dtype=np.float32) if favs.get("clap") else None
    fav_clap_names = [x[1] for x in favs.get("clap", [])]
    fav_i2v_mat = np.array([x[1] for x in favs["i2v"]], dtype=np.float32) if favs.get("i2v") else None
    tag_profile = favs.get("tag_profile") or Counter()

    items: list[dict] = []
    for c in candidates:
        key = c["canonical_album_key"]
        anorm = c["artist_norm"]
        genres = c.get("genres") or ""

        # Tower A: CLAP 512-D cosine similarity (seed or multimodal top-5 favorites k-NN)
        clap_score = None
        closest_fav = None
        if key in towers["clap"]:
            cv = towers["clap"][key]["vec"]
            if seed_clap_vec is not None:
                clap_score = float(np.dot(cv, seed_clap_vec))
                closest_fav = seed_label
            elif fav_clap_mat is not None and len(fav_clap_mat) > 0:
                sims = fav_clap_mat @ cv
                top_idx = np.argsort(-sims)[:5]
                clap_score = float(sims[top_idx].mean())
                closest_fav = fav_clap_names[int(top_idx[0])]
            if clap_score is not None and neg_clap_vec is not None:
                neg_sim = max(0.0, float(np.dot(cv, neg_clap_vec)))
                clap_score = clap_score - 0.35 * neg_sim

        # Tower B: Degree-Normalized Scene Graph PPR
        ppr_info = towers["ppr"].get(anorm)
        ppr_score = ppr_info["score"] if ppr_info else 0.0
        ppr_prov = ppr_info["provenance"] if ppr_info else ""
        if ppr_prov and dismissed_prov.get(ppr_prov, 0) > 0:
            ppr_score = ppr_score / (1.0 + 0.85 * dismissed_prov[ppr_prov])

        # Tower C: Session Item2Vec (artist-level if present in listening sessions)
        i2v_score = None
        if anorm in towers["i2v"] and fav_i2v_mat is not None and len(fav_i2v_mat) > 0:
            sims = fav_i2v_mat @ towers["i2v"][anorm]
            i2v_score = float(np.sort(sims)[-5:].mean())

        # Tower D: Tag overlap score
        tag_score = 0.0
        if genres:
            gs = [g.strip().lower() for g in genres.split(",") if g.strip()]
            if gs:
                tag_score = sum(math.log1p(tag_profile.get(g, 0)) for g in gs) / math.sqrt(len(gs))

        # Tower E: ListenBrainz Taste Twins (human-to-human collaborative filtering)
        tw_alb = (towers.get("twins_album") or {}).get(key)
        tw_art = (towers.get("twins_artist") or {}).get(anorm)
        twin_score = 0.0
        twin_reason = ""
        if tw_alb:
            twin_score = float(tw_alb["score"])
            twin_reason = f"Taste Twins ({tw_alb['count']}x: {tw_alb['top_twins']})"
        elif tw_art:
            twin_score = float(tw_art["score"]) * 0.35
            twin_reason = f"Artist loved by {tw_art['count']} Taste Twin(s)"

        item = dict(c)
        item.update({
            "clap_score": clap_score,
            "closest_fav": closest_fav,
            "ppr_score": ppr_score,
            "ppr_provenance": ppr_prov,
            "i2v_score": i2v_score,
            "tag_score": tag_score,
            "twin_score": twin_score,
            "twin_reason": twin_reason,
        })
        items.append(item)

    # Reciprocal Rank Fusion (RRF) across all configured towers
    rrf_scores = np.zeros(len(items), dtype=np.float64)
    for field, weight in tower_specs:
        valid_idxs = [i for i, it in enumerate(items) if it[field] is not None and it[field] > 0]
        if not valid_idxs:
            continue
        valid_idxs.sort(key=lambda i: items[i][field], reverse=True)
        for rank, i in enumerate(valid_idxs, 1):
            rrf_scores[i] += weight / (rrf_k + rank)

    max_rrf = float(rrf_scores.max()) if len(rrf_scores) else 1.0
    for i, it in enumerate(items):
        it["hybrid_score"] = round(float(rrf_scores[i] / max(max_rrf, 1e-9)), 4)
        reasons = []
        if it["twin_reason"]:
            reasons.append(it["twin_reason"])
        if it["clap_score"] is not None and it["closest_fav"]:
            reasons.append(f"CLAP {it['clap_score']*100:.0f}% ≈ {it['closest_fav']}")
        if it["ppr_provenance"]:
            reasons.append(it["ppr_provenance"])
        elif it.get("label"):
            reasons.append(f"label: {it['label']}")
        it["why"] = " · ".join(reasons[:2])

    items.sort(key=lambda x: x["hybrid_score"], reverse=True)
    return items


def recommend_unheard(
    con: duckdb.DuckDBPyConnection,
    towers: dict,
    era: str | None = None,
    brand_new_artists: bool = False,
    max_pop: int | None = None,
    top_k: int = 15,
    max_per_artist: int = 1,
    seed_query: str | None = None,
    pool: str = "all",
) -> list[dict]:
    """Run Multi-Tower Reciprocal Rank Fusion + Rocchio Negative Feedback + MMR over unheard albums."""
    favs = load_favorite_profiles(con, towers)
    neg_clap_vec, dismissed_prov = load_dismissed_signals(con, towers)

    seed_clap_vec = None
    seed_label = None
    if seed_query:
        q = norm_text(seed_query)
        match = con.execute("""
            select canonical_album_key, artist, album
            from main_silver.dim_canonical_albums
            where lower(artist || ' ' || album) like '%' || ? || '%'
            order by is_favorite desc, in_musicdb desc
            limit 1
        """, [q]).fetchone()
        if match and match[0] in towers["clap"]:
            seed_clap_vec = towers["clap"][match[0]]["vec"]
            seed_label = f"{match[1]} — {match[2]}"

    where = ["is_unheard_album"]
    if brand_new_artists:
        where.append("is_brand_new_artist")
    if pool == "out_of_bubble":
        where.append("candidate_pool = 'out_of_bubble'")
        if max_pop is None or max_pop >= 12:
            where.append("coalesce(popularity, 0) >= 8")
    elif pool == "scene_graph":
        where.append("candidate_pool in ('scene_graph', 'both')")
    if era and era != "all":
        if era == "backlog":
            where.append("release_year <= 2017")
        elif era in ("80s", "90s", "00s", "10s", "modern"):
            where.append(f"era_bucket = '{era}'")
        elif "-" in era:
            y0, y1 = era.split("-", 1)
            where.append(f"release_year between {int(y0)} and {int(y1)}")
    if max_pop is not None:
        where.append(f"coalesce(popularity, 0) <= {int(max_pop)}")

    cands = con.execute(f"""
        select
            canonical_album_key, artist_norm, artist, album, release_year, era_bucket,
            popularity, label, genres, discovery_sources, spotify_url, has_previews, best_cover_url,
            candidate_pool
        from main_gold.mart_unheard_candidates
        where {' and '.join(where)}
    """).fetchall()

    if not cands:
        return []

    cand_dicts = [
        {
            "canonical_album_key": row[0],
            "artist_norm": row[1],
            "artist": row[2],
            "album": row[3],
            "release_year": row[4],
            "era_bucket": row[5],
            "popularity": row[6],
            "label": row[7],
            "genres": row[8] or "",
            "discovery_sources": row[9],
            "spotify_url": row[10],
            "has_previews": bool(row[11]),
            "cover_url": row[12],
            "candidate_pool": row[13],
        }
        for row in cands
    ]

    if pool == "out_of_bubble":
        weights = OUT_OF_BUBBLE_WEIGHTS
    elif brand_new_artists:
        weights = COLD_START_TOWER_WEIGHTS
    else:
        weights = DEFAULT_TOWER_WEIGHTS

    scored = score_candidates(
        cand_dicts,
        towers=towers,
        favs=favs,
        neg_clap_vec=neg_clap_vec,
        dismissed_prov=dismissed_prov,
        seed_clap_vec=seed_clap_vec,
        seed_label=seed_label,
        tower_weights=weights,
    )
    return mmr_select(scored, towers["clap"], top_k=top_k, max_per_artist=max_per_artist)


def vibe_search(con: duckdb.DuckDBPyConnection, towers: dict, prompt: str, unheard_only: bool = False, top_k: int = 12) -> list[dict]:
    """Zero-shot natural-language text-to-audio cosine search using LAION-CLAP."""
    import torch
    from transformers import ClapModel, ClapProcessor

    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    if not towers["clap"]:
        raise RuntimeError("No CLAP embeddings found. Run `python ml/embed_clap.py` first.")

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    processor = ClapProcessor.from_pretrained(MODEL_ID)
    model = ClapModel.from_pretrained(MODEL_ID).to(device)
    model.eval()

    inputs = processor(text=[prompt], return_tensors="pt", padding=True)
    inputs = {k: v.to(device) for k, v in inputs.items()}
    with torch.no_grad():
        out = model.get_text_features(**inputs)
        if not isinstance(out, torch.Tensor):
            out = out.pooler_output
        qvec = out.detach().cpu().numpy().astype(np.float32)[0]
    qvec /= max(float(np.linalg.norm(qvec)), 1e-8)

    # Pull metadata for all embedded albums
    meta_rows = con.execute("""
        select
            coalesce(e.canonical_album_key, u.canonical_album_key) as key,
            coalesce(e.artist, u.artist) as artist,
            coalesce(e.album, u.album) as album,
            coalesce(u.release_year, e.musicdb_year) as yr,
            coalesce(e.in_musicdb, false) as in_mdb,
            coalesce(e.total_plays, 0) as plays,
            coalesce(u.is_unheard_album, false) as unheard,
            coalesce(e.label, u.label, '') as label,
            coalesce(u.popularity, e.popularity) as pop
        from main_gold.mart_album_engagement e
        full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
    """).fetchall()
    meta = {r[0]: r for r in meta_rows}

    scored = []
    for key, info in towers["clap"].items():
        m = meta.get(key)
        if not m:
            continue
        if unheard_only and not m[6]:
            continue
        sim = float(np.dot(info["raw_vec"], qvec))
        scored.append({
            "canonical_album_key": key,
            "artist": m[1],
            "album": m[2],
            "year": m[3],
            "in_musicdb": bool(m[4]),
            "plays": int(m[5] or 0),
            "unheard": bool(m[6]),
            "label": m[7],
            "popularity": m[8],
            "vibe_score": sim,
        })
    scored.sort(key=lambda x: x["vibe_score"], reverse=True)
    return scored[:top_k]


def main() -> None:
    parser = argparse.ArgumentParser(description="Sonic Lake 4-Tower Hybrid Ranker & Zero-Shot Vibe Search")
    sub = parser.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("recommend", help="Hybrid 4-Tower RRF + MMR recommendations (guaranteed unheard)")
    pr.add_argument("--era", default="all", help="all, backlog, 80s, 90s, 00s, 10s, modern, or YYYY-YYYY")
    pr.add_argument("--brand-new-artists", action="store_true", help="Only artists with 0 plays in 12 years")
    pr.add_argument("--max-pop", type=int, default=None)
    pr.add_argument("--seed", default=None, help="Optional seed artist/album for CLAP audio tower")
    pr.add_argument("--top", type=int, default=15)

    pv = sub.add_parser("vibe", help="Zero-shot natural-language text-to-audio CLAP search")
    pv.add_argument("prompt", help='e.g. "raw 90s screamo with quiet-loud dynamics and anguished vocals"')
    pv.add_argument("--unheard-only", action="store_true")
    pv.add_argument("--top", type=int, default=12)

    args = parser.parse_args()
    con = duckdb.connect(str(DB_PATH), read_only=True)
    towers = load_towers()

    if args.cmd == "recommend":
        recs = recommend_unheard(
            con, towers,
            era=args.era,
            brand_new_artists=args.brand_new_artists,
            max_pop=args.max_pop,
            top_k=args.top,
            seed_query=args.seed,
        )
        t = Table(title=f"4-Tower Hybrid Unheard Recommendations (era={args.era})")
        for c in ["#", "Score", "Year", "Pop", "Artist — Album", "Why Recommended"]:
            t.add_column(c)
        for i, r in enumerate(recs, 1):
            t.add_row(
                str(i),
                f"{r['hybrid_score']*100:.1f}",
                str(r["release_year"] or ""),
                str(r["popularity"] if r["popularity"] is not None else "-"),
                f"{r['artist']} — {r['album']}",
                r["why"],
            )
        console.print(t)

    elif args.cmd == "vibe":
        hits = vibe_search(con, towers, args.prompt, unheard_only=args.unheard_only, top_k=args.top)
        t = Table(title=f'Zero-Shot CLAP Vibe Search: "{args.prompt}"')
        for c in ["#", "Cosine", "Year", "Status", "Artist — Album", "Label"]:
            t.add_column(c)
        for i, h in enumerate(hits, 1):
            st = "UNHEARD" if h["unheard"] else (f"MusicDB ({h['plays']}p)" if h["in_musicdb"] else f"{h['plays']} plays")
            t.add_row(str(i), f"{h['vibe_score']:.3f}", str(h["year"] or ""), st, f"{h['artist']} — {h['album']}", h["label"][:28])
        console.print(t)
    con.close()


if __name__ == "__main__":
    main()
