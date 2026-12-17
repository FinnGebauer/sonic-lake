# Sonic Lake

> **Live Static Showcase (GitHub Pages):** https://finngebauer.github.io/sonic-lake/

Local-first **Personal Music Intelligence Platform** built on Apple Silicon (M1) — an end-to-end Data Engineering & RecSys evolution of my 2022 bootcamp [SpotifyRecommender](https://github.com/FinnGebauer/SpotifyRecommender).

## Architecture

- **Data Lakehouse (`DuckDB` + `dbt-duckdb`):** Bronze Parquet → Silver → Gold SQL models with 34 automated `dbt test` quality gates across **188,472 clean 12-year listens** (2014–2026), **987 curated MusicDB albums** (2018–2026), **161 logged concerts**, **3,756 MusicBrainz/ListenBrainz scene graph edges**, and **2,964 external studio albums** (1,587 guaranteed 0-play unheard).
- **4-Tower Hybrid RecSys (M1 MPS):**
  - **Tower A (`ml/embed_clap.py`):** 3-track mean-pooled **LAION-CLAP (`clap-htsat-unfused`) 512-D** neural audio embeddings + cosine UMAP + zero-shot text-to-audio vibe search.
  - **Tower B (`ml/graph_ppr.py`):** Symmetric degree-normalized **Personalized PageRank** over MusicBrainz band members, side projects, indie labels, and ListenBrainz co-listening edges.
  - **Tower C (`ml/train_item2vec.py`):** Custom PyTorch SGNS **Session Item2Vec** trained on 6,469 30-minute listening sessions (192,686 artist transitions).
  - **Stage 2 (`ml/ranker.py` & `ml/eval.py`):** Benchmark-calibrated Reciprocal Rank Fusion + MMR diversity re-ranking with **strict temporal holdout evaluation** (`train <= 2024 → predict 2025–2026`).
- **Closed-Loop Workbench (`backend/` + `frontend/`):** FastAPI + React/Vite/Tailwind app featuring on-demand Deezer 30s audio preview re-signing, DuckDB triage write-back (`Queue / Heard / Dismiss`), 1-click Spotify playlist creation, interactive UMAP/Thayer Sonic Universe, Scene Genealogy Explorer, and 1-click zero-secret GitHub Pages static export (`docs/index.html`).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full design diagrams and decisions.

## Temporal Holdout Benchmark (`Train <= 2024 → Predict 2025–2026`)

| Model / Tower | Recall@20 | Recall@50 | NDCG@10 | NDCG@20 | Pop-Bias $\rho$ |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Baseline: Popularity Only | 0.9% | 7.3% | 0.044 | 0.029 | `+1.000` |
| Tower A: CLAP 512-D (Centered k-NN) | 7.3% | 11.8% | 0.196 | 0.282 | `+0.113` |
| Tower B: Scene Graph PPR | 18.2% | 40.0% | 0.791 | 0.793 | `+0.205` |
| Tower C: Session Item2Vec (12y) | 18.2% | 45.5% | 0.822 | 0.767 | `-0.037` |
| **Hybrid Ensemble (RRF, No Pop)** | **18.2%** | **45.5%** | **0.775** | **0.772** | **`+0.196`** |

## Quickstart

```bash
uv sync --extra ml --extra web
make dbt            # Build 13 Silver/Gold DuckDB models + run 34 dbt tests
make eval           # Run strict temporal holdout benchmark
make dev-api        # Start FastAPI backend on http://127.0.0.1:8000
make dev-ui         # Start React + Vite UI on http://127.0.0.1:5173
make export-static  # Refresh zero-secret docs/index.html for GitHub Pages
```
