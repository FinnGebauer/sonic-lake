# Sonic Lake

> **Live Static Showcase (GitHub Pages):** https://finngebauer.github.io/sonic-lake/

Local-first **Personal Music Intelligence Platform** built on Apple Silicon (M1) — an end-to-end Data Engineering & RecSys evolution of my 2022 bootcamp [SpotifyRecommender](https://github.com/FinnGebauer/SpotifyRecommender).

## Architecture

- **Data Lakehouse (`DuckDB` + `dbt-duckdb`):** Bronze Parquet → Silver → Gold SQL models with **36 automated `dbt test` quality gates** (sliding 90-second dedup window + zero-overlap unheard album guarantee) across **188,442 clean 12-year listens** (2014–2026), **990 curated MusicDB albums**, **161 logged concerts**, **3,760 MusicBrainz/ListenBrainz scene graph edges**, and **3,709 external studio albums** combining:
  - **Scene Graph Crawl** (`2,937` albums) + **Graph-Independent Out-of-Bubble Global Crawl** (`745` exclusive albums across 20 global genres × 4 eras, 96.5% orthogonal to the artist graph, adding `685` guaranteed unheard albums & `556` brand-new artists).
- **Unified Normalization Contract (`pipelines/text_norm.py` ↔ `dbt/macros/normalize.sql`):** Unicode NFKD accent stripping + non-Latin script preservation + identical edition-suffix stripping verified by unit parity tests (`tests/test_core.py` in GitHub Actions CI), paired with Spotify album ID cross-matching in `mart_unheard_candidates`.
- **4-Tower Hybrid RecSys (M1 MPS):**
  - **Tower A (`ml/embed_clap.py`):** 3-track mean-pooled **LAION-CLAP (`laion/clap-htsat-unfused`) 512-D** neural audio embeddings across **3,344 albums** (mean-centered for album-to-album cosine, raw for zero-shot text-to-audio vibe search) + 2D cosine UMAP.
  - **Tower B (`ml/graph_ppr.py`):** Hub-dampened **Personalized PageRank** over MusicBrainz band members, side projects, indie labels, and ListenBrainz Labs co-listening edges.
  - **Tower C (`ml/train_item2vec.py`):** Custom PyTorch SGNS **Session Item2Vec** trained on 6,469 30-minute listening sessions (192,686 artist transitions).
  - **Tower D (`ml/ranker.py`):** Log-weighted MusicBrainz/Spotify genre & tag profile overlap.
  - **Stage 2 (`ml/ranker.py` & `ml/eval.py`):** Validation-calibrated (`2023–2024` split) Overall, Cold-Start, and Out-of-Bubble **Reciprocal Rank Fusion** + live **Rocchio negative feedback** from dismissed records + **MMR diversity** re-ranking.
- **Closed-Loop Workbench (`backend/` + `frontend/`):**
  - FastAPI opens `data/sonic_lake.duckdb` strictly **read-only**, isolating durable user triage (`Queue / Heard / Dismiss / Stage`) and playlist rotation history in **`data/user_state.sqlite`** (+ auto JSON mirror `data/user_triage_backup.json`).
  - React + Vite + Tailwind workbench featuring **Crate Digger** (with `All / Out-of-Bubble / Scene Graph` pool toggle + full-album Spotify exports), the **Sonic Universe** 3,344-star deep-space galaxy explorer (nebula clusters, parallax starfield, 3-layer constellation rays, smooth warp-to-star flight, Cosmic Time Machine comet path, Starlight Audio Ripple, fullscreen Stargaze mode), **Scene Lab**, **Touring-Only Live Wishlist**, and **Auto-Rotating Full-Album Forgotten Obsessions Spotify Playlist** (`pipelines/refresh_forgotten_playlist.py`).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full architecture details and [docs/IDEAS.md](docs/IDEAS.md) for the roadmap.

## Temporal Holdout Benchmark (`2023–2024` Val Calibration → Untouched `2025–2026` Test)

Weights calibrated strictly on **`train <= 2022 → validate 2023–2024`** (`Overall: clap 0.25, ppr 0.35, tag 0.20, i2v 0.20`; `Cold-Start: clap 0.35, tag 0.55, ppr 0.10`), then evaluated **once untouched** on **`train <= 2024 → test 2025–2026`** across **3,344 CLAP-encoded albums** (including **519 Out-of-Bubble distractors**):

### Slice 1 — Overall 2025–2026 Discoveries (`n = 1,313`, `332 positives`, `519 out-of-bubble`)

| Model / Tower | Recall@20 | Recall@50 | NDCG@10 | NDCG@20 | Artists@20 | Pop-Bias $\rho$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline: Popularity Only | 0.0% | 0.3% | 0.000 | 0.000 | 15 | `+0.995` |
| Tower A: CLAP 512-D (Centered) | 2.4% | 6.0% | 0.267 | 0.251 | 20 | `+0.113` |
| Tower B: Scene Graph PPR (`<=2024`) | 6.0% | 15.1% | 0.676 | 0.718 | 20 | `+0.358` |
| Tower C: Session Item2Vec (`<=2024`) | 6.0% | 14.5% | 0.607 | 0.593 | 20 | `+0.224` |
| Tower D: Genre/Tag Profile | 4.8% | 10.2% | 0.841 | 0.727 | 18 | `-0.056` |
| Shipped 4-Tower RRF (No Pop) | 6.0% | 14.8% | 0.770 | 0.746 | 20 | `+0.221` |
| **Shipped 4-Tower RRF + MMR** | **6.0%** | **15.1%** | **0.773** | **0.759** | **20** | **`+0.085`** |

### Slice 2 — Brand-New Artists Only / Cold-Start (`n = 957`, `96 positives`)

Matches the default **Crate Digger (`brand_new_artists=true`)** view — beats every single individual tower across `Recall@20`, `Recall@50`, `NDCG@10`, `NDCG@20`, and artist diversity (`20/20`):

| Model / Tower | Recall@20 | Recall@50 | NDCG@10 | NDCG@20 | Artists@20 | Pop-Bias $\rho$ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Baseline: Popularity Only | 0.0% | 0.0% | 0.000 | 0.000 | 13 | `+0.997` |
| Tower A: CLAP 512-D (Centered) | 3.1% | 7.3% | 0.098 | 0.099 | 20 | `+0.158` |
| Tower B: Scene Graph PPR (`<=2024`) | 0.0% | 1.0% | 0.000 | 0.000 | 10 | `+0.341` |
| Tower C: Session Item2Vec (`<=2024`) | 7.3% | 14.6% | 0.445 | 0.346 | 10 | `+0.021` |
| Tower D: Genre/Tag Profile | 8.3% | 12.5% | 0.554 | 0.504 | 10 | `-0.069` |
| **Shipped Cold-Start RRF + MMR** | **10.4%** | **15.6%** | **0.581** | **0.506** | **20** | **`+0.098`** |

## Quickstart

```bash
uv sync --extra ml --extra web
make dbt                 # Build 13 Silver/Gold DuckDB models + run 36 dbt tests
make test                # Run core unit & Python<->DuckDB parity tests
make eval                # Run dual-split temporal holdout benchmark (`--calibrate` for val tune)
make dev-api             # Start FastAPI backend on http://127.0.0.1:8000
make dev-ui              # Start React + Vite UI on http://127.0.0.1:5173
make forgotten-playlist  # Smart-refresh pinned 5-full-album Forgotten Obsessions playlist
make export-static       # Refresh zero-secret docs/index.html for GitHub Pages
```
