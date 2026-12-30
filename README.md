# Sonic Lake

> **Live Static Showcase (GitHub Pages):** https://finngebauer.github.io/sonic-lake/

Local-first **Native macOS Music Intelligence App, Owned Lossless Music Vault & Full-Album RecSys Platform** built on Apple Silicon (M1) — an end-to-end Data Engineering, ML & Desktop evolution of my 2022 bootcamp [SpotifyRecommender](https://github.com/FinnGebauer/SpotifyRecommender).

## Architecture

- **Native macOS Desktop App (`src-tauri/`, Tauri v2 + Rust):**
  - ~12 MB arm64 macOS `.app` (`make install-desktop`) with instant dark vinyl boot splash, Rust FastAPI lifecycle supervisor (auto-starts `.venv` backend, polls `/api/health`, cleanly `SIGTERM`s on `⌘Q`), native macOS menu bar (`Sonic Lake`, `Edit`, `View`, `Vault`, `Window`), and drag-and-drop importing of Bandcamp ZIPs / CD rip folders straight into `~/Music/Vault/_inbox`.
- **Owned Local Music Vault & Dual-Deck Gapless Player (`backend/app/routers/vault.py`, `frontend/src/hooks/useAudioPlayer.ts`):**
  - Clean local-first library (`~/Music/Vault/Library`) with macOS `launchd` `WatchPaths` auto-import (`pipelines/import_vault_inbox.py`), HTTP `206 Partial Content` lossless byte-range streaming, dual-deck gapless track switching, full macOS Control Center / Media Keys + `seekto` scrubbing, persistent resume-on-launch & volume memory, inline Art/PDF Booklet viewer, direct ListenBrainz scrobbling, and an **"If I Quit Spotify Tomorrow" Ownership Audit**.
- **Data Lakehouse (`DuckDB` + `dbt-duckdb`):** Bronze Parquet → Silver → Gold SQL models with **36 automated `dbt test` quality gates** (sliding 90-second dedup window + zero-overlap unheard album guarantee) across **188,442 clean 12-year listens** (2014–2026), **1,021 curated MusicDB albums**, **161+ logged concerts**, **3,929 MusicBrainz/ListenBrainz scene graph edges**, and **3,709+ external studio albums**.
- **5-Tower Hybrid RecSys (M1 MPS):**
  - **Tower A (`ml/embed_clap.py`):** 3-track mean-pooled **LAION-CLAP (`laion/clap-htsat-unfused`) 512-D** neural audio embeddings (mean-centered for album-to-album cosine, raw for zero-shot text-to-audio vibe search) + 2D cosine UMAP.
  - **Tower B (`ml/graph_ppr.py`):** Hub-dampened **Personalized PageRank** over MusicBrainz band members, side projects, indie labels, studio producers, and ListenBrainz co-listening edges.
  - **Tower C (`ml/train_item2vec.py`):** Custom PyTorch SGNS **Session Item2Vec** trained on 30-minute listening sessions.
  - **Tower D (`ml/ranker.py`):** Log-weighted MusicBrainz/Spotify genre & tag profile overlap.
  - **Tower E (`pipelines/crawl_taste_twins.py`):** ListenBrainz similar-user Taste Twins.
  - **Stage 2 (`ml/ranker.py` & `ml/eval.py`):** Validation-calibrated (`2023–2024` split) Overall, Cold-Start, and Out-of-Bubble **Reciprocal Rank Fusion** + outcome-weighted **Rocchio feedback** + **MMR diversity** re-ranking.
- **Typed API, Observability & CI (`backend/` + `frontend/` + `.github/workflows/ci.yml`):**
  - Immutable `Settings` ([config.py](backend/app/config.py)), rotating logs + warning ring buffer + in-app **System Health** drawer (`/api/system/status`), strict read-only DuckDB + durable `data/user_state.sqlite`, **54 Pydantic v2 OpenAPI 3.1 response schemas** auto-compiled to TypeScript ([export_openapi.py](scripts/export_openapi.py) → `frontend/src/types/api.generated.ts`), and **18 automated tests** (11 unit/parity + 7 hermetic FastAPI HTTP integration tests covering `206` streaming & `403` path-traversal security) gated alongside `ruff` and `tsc --noEmit` in GitHub Actions CI.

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
uv sync --extra ml --extra web --extra dev
make dbt                 # Build Silver/Gold DuckDB models + run 36 dbt tests
make test                # Run all 18 unit, parity & hermetic FastAPI HTTP integration tests
make lint                # Lint backend & tests with Ruff
make gen-types           # Regenerate TypeScript interfaces from FastAPI OpenAPI 3.1 schema
make build-ui            # Run tsc --noEmit + Vite production build
make install-desktop     # Compile native macOS Tauri v2 Sonic Lake.app -> ~/Applications
make eval                # Run dual-split temporal holdout benchmark (`--calibrate` for val tune)
make dev-api             # Start FastAPI backend on http://127.0.0.1:8000
make dev-ui              # Start React + Vite dev server on http://127.0.0.1:5173
```
