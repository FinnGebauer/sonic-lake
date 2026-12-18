# Sonic Lake

> **Live Static Showcase (GitHub Pages):** https://finngebauer.github.io/sonic-lake/

Local-first **Personal Music Intelligence Platform** built on Apple Silicon (M1) — an end-to-end Data Engineering & RecSys evolution of my 2022 bootcamp [SpotifyRecommender](https://github.com/FinnGebauer/SpotifyRecommender).

## Architecture

- **Data Lakehouse (`DuckDB` + `dbt-duckdb`):** Bronze Parquet → Silver → Gold SQL models with **36 automated `dbt test` quality gates** (including sliding 90-second dedup window and zero-overlap unheard album guarantees) across **188,442 clean 12-year listens** (2014–2026), **990 curated MusicDB albums** (2018–2026), **161 logged concerts**, **3,760 MusicBrainz/ListenBrainz scene graph edges**, and **2,964 external studio albums** (1,587 guaranteed 0-play unheard).
- **Unified Normalization Contract (`pipelines/text_norm.py` ↔ `dbt/macros/normalize.sql`):** Unicode NFKD accent stripping + non-Latin script preservation + identical edition-suffix stripping verified by unit parity tests (`tests/test_core.py`), paired with Spotify album ID cross-matching in `mart_unheard_candidates`.
- **4-Tower Hybrid RecSys (M1 MPS):**
  - **Tower A (`ml/embed_clap.py`):** 3-track mean-pooled **LAION-CLAP (`laion/clap-htsat-unfused`) 512-D** neural audio embeddings (mean-centered for album-to-album cosine, raw for zero-shot text-to-audio vibe search) + 2D cosine UMAP.
  - **Tower B (`ml/graph_ppr.py`):** Hub-dampened **Personalized PageRank** over MusicBrainz band members, side projects, indie labels, and ListenBrainz Labs co-listening edges.
  - **Tower C (`ml/train_item2vec.py`):** Custom PyTorch SGNS **Session Item2Vec** trained on 6,469 30-minute listening sessions (192,686 artist transitions).
  - **Tower D (`ml/ranker.py`):** Log-weighted MusicBrainz/Spotify genre & tag profile overlap.
  - **Stage 2 (`ml/ranker.py` & `ml/eval.py`):** Heuristic 4-tower **Reciprocal Rank Fusion** + live **Rocchio negative feedback** from dismissed records + **MMR diversity** re-ranking. `ml/eval.py` evaluates the real shipped `ranker.score_candidates()` function with temporal graph/session cutoffs (`<= 2024`).
- **Closed-Loop Workbench (`backend/` + `frontend/`):**
  - FastAPI opens `data/sonic_lake.duckdb` strictly **read-only**, isolating durable user triage (`Queue / Heard / Dismiss / Stage`) and playlist history in **`data/user_state.sqlite`** (+ auto JSON mirror `data/user_triage_backup.json`).
  - React + Vite + Tailwind workbench featuring on-demand Deezer 30s audio preview re-signing, the **Sonic Universe** deep-space galaxy explorer (nebula clusters, parallax starfield, 3-layer constellation rays, smooth warp-to-star flight, fullscreen Stargaze mode), force-directed **Scene Lab**, 12-Year **Listening Lab**, and zero-secret GitHub Pages static export (`docs/index.html`).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full architecture details and [docs/IDEAS.md](docs/IDEAS.md) for the roadmap.

## Temporal Holdout Benchmark (`Train <= 2024 → Predict 2025–2026`)

Evaluated directly against the shipped `ranker.score_candidates()` function with `max_year=2024` applied to Scene Graph PPR, Session Item2Vec, and favorite profiles.

> **Evaluation Caveat:** The external candidate pool (`raw_catalog_albums.parquet`) was crawled from current taste seeds, and only 700 prioritized albums currently have CLAP embeddings. This benchmark measures **ranking lift within the crawled pool** rather than unbiased global catalog recall.

### Slice 1 — Overall 2025–2026 Discoveries (`n = 571`, `109 positives`)

| Model / Tower | Recall@20 | Recall@50 | NDCG@10 | NDCG@20 | Artists@20 | Pop-Bias $\rho$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline: Popularity Only | 0.9% | 7.3% | 0.044 | 0.029 | 10 | `+1.000` |
| Tower A: CLAP 512-D (Centered) | 5.5% | 10.1% | 0.216 | 0.230 | 18 | `+0.112` |
| Tower B: Scene Graph PPR (`<=2024`) | 18.3% | 38.5% | 0.770 | 0.793 | 20 | `+0.165` |
| Tower C: Session Item2Vec (`<=2024`) | 18.3% | 45.9% | 0.740 | 0.751 | 20 | `+0.186` |
| Tower D: Genre/Tag Profile | 14.7% | 31.2% | 0.841 | 0.727 | 18 | `+0.201` |
| Shipped 4-Tower RRF (No Pop) | 18.3% | 40.4% | 0.787 | 0.779 | 20 | `+0.192` |
| **Shipped 4-Tower RRF + MMR** | **18.3%** | **44.0%** | **0.816** | **0.799** | **20** | **`+0.041`** |

### Slice 2 — Brand-New Artists Only / Cold-Start (`n = 500`, `38 positives`)

Matches the default **Crate Digger (`brand_new_artists=true`)** view, where Session Item2Vec is naturally silent because the artist has zero plays before 2025:

| Model / Tower | Recall@20 | Recall@50 | NDCG@10 | NDCG@20 | Artists@20 | Pop-Bias $\rho$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline: Popularity Only | 0.0% | 2.6% | 0.000 | 0.000 | 9 | `+1.000` |
| Tower A: CLAP 512-D (Centered) | 2.6% | 13.2% | 0.000 | 0.028 | 17 | `+0.165` |
| Tower B: Scene Graph PPR (`<=2024`) | 0.0% | 0.0% | 0.000 | 0.000 | 6 | `+0.154` |
| Tower C: Session Item2Vec (`<=2024`) | 2.6% | 5.3% | 0.000 | 0.027 | 9 | `+0.237` |
| **Tower D: Genre/Tag Profile** | **21.1%** | **50.0%** | **0.554** | **0.516** | **10** | **`+0.260`** |
| Shipped 4-Tower RRF + MMR | 2.6% | 18.4% | 0.000 | 0.030 | 20 | `-0.027` |

*(Takeaway: In pure cold-start discovery, artist-level towers are silent or biased toward crawled distractors, making full-catalog CLAP audio embeddings + a graph-independent candidate source the #1 next ML milestone — tracked in [docs/IDEAS.md](docs/IDEAS.md).)*

## Quickstart

```bash
uv sync --extra ml --extra web
make dbt            # Build 13 Silver/Gold DuckDB models + run 36 dbt tests
make eval           # Run dual-slice temporal holdout benchmark against ranker.py
make dev-api        # Start FastAPI backend on http://127.0.0.1:8000
make dev-ui         # Start React + Vite UI on http://127.0.0.1:5173
make export-static  # Refresh zero-secret docs/index.html for GitHub Pages
```
