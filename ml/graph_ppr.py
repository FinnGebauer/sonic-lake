#!/usr/bin/env python3
"""Tower B: Degree-Normalized Scene Genealogy Graph & Personalized PageRank (PPR).

Builds an undirected weighted graph over:
  - MusicBrainz band members, side projects, collaborators, producers, and indie labels
  - ListenBrainz Labs community session-based similar artists (with hub-penalty normalization!)
  - Shared indie labels across MusicDB & External Catalog

Applies inverse-degree hub dampening so mega-bands (Pink Floyd, System Of A Down)
cannot swamp niche underground scene peers (Orchid, Suis La Lune, Doomriders).
Outputs artist PPR scores + human-readable provenance paths to data/ml/tower_b_ppr.parquet.
"""

from __future__ import annotations

import argparse
import math
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import networkx as nx
import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console

console = Console()

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
ML_DIR = ROOT / "data" / "ml"
OUT_PATH = ML_DIR / "tower_b_ppr.parquet"


def build_scene_graph(con: duckdb.DuckDBPyConnection, max_year: int | None = None) -> tuple[nx.Graph, dict[str, str]]:
    """Build degree-normalized scene graph across artists, members, and indie labels.

    When `max_year` is set (strict temporal holdout evaluation), filters label edges to
    releases `<= max_year` and excludes `lb_similar_artist` / MusicBrainz edges seeded
    solely from post-cutoff artists.
    """
    G = nx.Graph()
    node_labels: dict[str, str] = {}

    allowed_src_artists: set[str] | None = None
    if max_year is not None:
        pre_lb = {
            r[0]
            for r in con.execute(
                "select distinct artist_norm from main_silver.int_listening_sessions where listen_year <= ?",
                [int(max_year)],
            ).fetchall()
        }
        pre_mdb = {
            r[0]
            for r in con.execute(
                "select distinct artist_norm from main_silver.stg_musicdb_albums where musicdb_year <= ?",
                [int(max_year)],
            ).fetchall()
        }
        allowed_src_artists = pre_lb | pre_mdb

    # 1. Load MusicBrainz + ListenBrainz Labs edges from Silver
    edges = con.execute("""
        select src_node, src_label, src_kind, dst_node, dst_label, dst_kind, edge_type, edge_weight
        from main_silver.dim_scene_graph_edges
    """).fetchall()

    if allowed_src_artists is not None:
        edges = [
            e for e in edges
            if e[2] != "artist" or e[0] in allowed_src_artists
        ]

    # Count global destination incidence across lb_similar_artist to penalize mega-hubs
    dst_freq: Counter[str] = Counter()
    for _, _, _, dst, _, _, etype, _ in edges:
        if etype == "lb_similar_artist":
            dst_freq[dst] += 1

    for src, slbl, skind, dst, dlbl, dkind, etype, weight in edges:
        u = f"{skind}:{src}"
        v = f"{dkind}:{dst}"
        node_labels[u] = slbl or src
        node_labels[v] = dlbl or dst

        w = float(weight or 1.0)
        if etype == "lb_similar_artist":
            hub_penalty = 1.0 / (1.0 + 0.35 * math.log1p(dst_freq[dst]))
            w = w * hub_penalty

        if G.has_edge(u, v):
            G[u][v]["weight"] = max(G[u][v]["weight"], w)
            G[u][v]["types"].add(etype)
        else:
            G.add_edge(u, v, weight=w, types={etype})

    # 2. Add shared indie label edges from MusicDB + External Catalog (filtered by max_year when set)
    mdb_yr = f"and musicdb_year <= {int(max_year)}" if max_year is not None else ""
    cat_yr = f"and release_year <= {int(max_year)}" if max_year is not None else ""
    label_rows = con.execute(f"""
        select artist_norm, artist, lower(trim(label)) as lbl_norm, label
        from main_silver.stg_musicdb_albums
        where label is not null and trim(label) != '' {mdb_yr}
        union all
        select artist_norm, artist, lower(trim(label)) as lbl_norm, label
        from main_gold.mart_unheard_candidates
        where label is not null and trim(label) != '' {cat_yr}
    """).fetchall()

    lbl_artists: defaultdict[str, set[str]] = defaultdict(set)
    for anorm, aname, lnorm, lname in label_rows:
        if not anorm or not lnorm:
            continue
        if any(m in lnorm for m in ("columbia", "universal", "sony", "warner", "atlantic", "interscope", "republic", "island", "capitol", "rca", "epic")):
            continue
        lbl_artists[lnorm].add(anorm)
        node_labels.setdefault(f"artist:{anorm}", aname)
        node_labels.setdefault(f"label:{lnorm}", lname)

    for lnorm, arts in lbl_artists.items():
        if len(arts) < 2 or len(arts) > 120:
            continue
        w = 1.8 / math.sqrt(len(arts))
        lnode = f"label:{lnorm}"
        for anorm in arts:
            anode = f"artist:{anorm}"
            if G.has_edge(anode, lnode):
                G[anode][lnode]["weight"] = max(G[anode][lnode]["weight"], w)
                G[anode][lnode]["types"].add("shared_indie_label")
            else:
                G.add_edge(anode, lnode, weight=w, types={"shared_indie_label"})

    # 3. Apply symmetric degree normalization (D^-0.5 * W * D^-0.5) to crush remaining hub bias
    deg = {n: sum(d["weight"] for _, _, d in G.edges(n, data=True)) for n in G.nodes()}
    for u, v, d in G.edges(data=True):
        du = max(deg.get(u, 1.0), 1e-6)
        dv = max(deg.get(v, 1.0), 1e-6)
        d["norm_weight"] = d["weight"] / math.sqrt(du * dv)

    return G, node_labels


def load_personalization_seeds(con: duckdb.DuckDBPyConnection, max_year: int | None = None) -> dict[str, float]:
    """Build personalization vector over Finn's favorite artists (respecting optional max_year for temporal eval)."""
    yr_clause = f"and listen_year <= {int(max_year)}" if max_year else ""
    mdb_clause = f"and musicdb_year <= {int(max_year)}" if max_year else ""

    rows = con.execute(f"""
        with plays as (
            select artist_norm, count(*) as plays, count(distinct canonical_album_key) as albs
            from main_silver.int_listening_sessions
            where artist_norm is not null {yr_clause}
            group by artist_norm
        ),
        mdb as (
            select artist_norm, count(*) as mdb_albs, sum(case when is_favorite then 1 else 0 end) as favs
            from main_silver.stg_musicdb_albums
            where artist_norm is not null {mdb_clause}
            group by artist_norm
        )
        select
            coalesce(p.artist_norm, m.artist_norm) as artist_norm,
            coalesce(p.plays, 0) as plays,
            coalesce(m.favs, 0) as favs,
            coalesce(m.mdb_albs, 0) as mdb_albs
        from plays p
        full outer join mdb m on p.artist_norm = m.artist_norm
        where coalesce(p.plays, 0) >= 15 or coalesce(m.favs, 0) > 0
    """).fetchall()

    weights: dict[str, float] = {}
    for anorm, plays, favs, mdb_albs in rows:
        score = math.log1p(plays) * 0.8 + favs * 3.5 + mdb_albs * 0.9
        if score > 0:
            weights[f"artist:{anorm}"] = score
    return weights


def run_ppr(
    con: duckdb.DuckDBPyConnection,
    max_year: int | None = None,
    alpha: float = 0.80,
) -> list[dict]:
    G, node_labels = build_scene_graph(con, max_year=max_year)
    raw_pers = load_personalization_seeds(con, max_year=max_year)
    pers = {n: w for n, w in raw_pers.items() if n in G}
    if not pers:
        raise RuntimeError("No personalization seeds matched graph nodes")

    total_w = sum(pers.values())
    pers = {n: w / total_w for n, w in pers.items()}

    pr = nx.pagerank(G, alpha=alpha, personalization=pers, weight="norm_weight", max_iter=150)

    # Compute top provenance reason for each artist node (strongest connected seed or shared label/member)
    seed_set = set(pers.keys())
    rows: list[dict] = []
    for node, score in pr.items():
        if not node.startswith("artist:"):
            continue
        anorm = node.split(":", 1)[1]
        reasons: list[tuple[float, str]] = []
        for nbr in G.neighbors(node):
            ed = G[node][nbr]
            etypes = sorted(ed["types"])
            if nbr in seed_set:
                reasons.append((pers[nbr] * ed["weight"] * 100.0, f"{etypes[0]} ↔ {node_labels.get(nbr, nbr)}"))
            elif nbr.startswith("label:"):
                # Find any seed artist sharing this label
                for sn in G.neighbors(nbr):
                    if sn in seed_set and sn != node:
                        reasons.append((pers[sn] * ed["weight"] * 60.0, f"label {node_labels.get(nbr, nbr)} (w/ {node_labels.get(sn, sn)})"))
                        break
            elif nbr.startswith("artist:") and "side_project_band" in etypes:
                reasons.append((ed["weight"] * 50.0, f"band member: {node_labels.get(nbr, nbr)}"))
        reasons.sort(key=lambda x: x[0], reverse=True)
        top_reason = reasons[0][1] if reasons else "2-hop scene graph"
        rows.append({
            "artist_norm": anorm,
            "artist_label": node_labels.get(node, anorm),
            "ppr_score": float(score),
            "is_seed": node in seed_set,
            "graph_degree": int(G.degree(node)),
            "provenance": top_reason,
        })

    rows.sort(key=lambda x: x["ppr_score"], reverse=True)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Tower B: Degree-Normalized Scene Graph Personalized PageRank")
    parser.add_argument("--max-year", type=int, default=None, help="Optional cutoff year for temporal evaluation")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args()

    ML_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    rows = run_ppr(con, max_year=args.max_year)

    pq.write_table(pa.Table.from_pylist(rows), args.out, compression="zstd")
    console.print(f"[green]✓[/green] Scored [bold]{len(rows):,}[/bold] artists via Degree-Normalized PPR -> {args.out}")

    # Show top 12 brand-new unheard artists from PPR!
    unheard_arts = {
        r[0] for r in con.execute(
            "select distinct artist_norm from main_gold.mart_unheard_candidates where is_brand_new_artist"
        ).fetchall()
    }
    con.close()

    console.print("\n[bold cyan]Top 12 Brand-New Unheard Artists via Degree-Normalized Scene Graph PPR:[/bold cyan]")
    shown = 0
    for r in rows:
        if r["artist_norm"] in unheard_arts:
            shown += 1
            console.print(f"  {shown:>2d}. [bold]{r['artist_label']}[/bold]  (ppr={r['ppr_score']:.5f} | deg={r['graph_degree']} | {r['provenance']})")
            if shown >= 12:
                break


if __name__ == "__main__":
    main()
