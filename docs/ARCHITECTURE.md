# Sonic Lake — Architecture & Implementation Reference

> **Target Hardware:** Apple Silicon Mac (M1, MPS acceleration for local LAION-CLAP embeddings)  
> **Core Principle:** Local-first personal data warehouse + 4-tower hybrid recommender + closed-loop crate-digging workbench, with zero secrets in git and one-click static snapshot export for GitHub Pages.

---

## 1. Key Architecture Decisions

| Area | Implementation | Rationale |
| :--- | :--- | :--- |
| **Data Warehouse** | **DuckDB + `dbt-duckdb`** (Bronze Parquet → Silver → Gold) | Embedded zero-server OLAP engine right-sized for ~190k listens & ~3k candidates; deterministic SQL lineage + 36 `dbt test` quality gates. |
| **Durable User State** | **Isolated SQLite (`data/user_state.sqlite`)** + JSON mirror (`data/user_triage_backup.json`) | Strictly separated from rebuildable `data/sonic_lake.duckdb` so `dbt run` can never wipe triage ratings and FastAPI opens DuckDB strictly `read_only=True`. |
| **Entity Resolution** | Shared Unicode NFKD contract (`pipelines/text_norm.py` ↔ `dbt/macros/normalize.sql`) + `seeds/album_aliases.csv` + Spotify Album ID cross-match | Preserves accents/non-Latin scripts (`Sigur Rós` → `sigur ros`, Japanese preserved), keeps meaningful parentheses (`Songs (Ohia)`), strips edition tags (`(Deluxe Edition)`), and matches heard albums by both key and Spotify ID. |
| **Audio Embeddings** | **LAION-CLAP (`laion/clap-htsat-unfused`)** 3-track mean pooling on Deezer 30s previews + 11D scalars | 512-D audio embeddings (mean-centered for audio-to-audio cosine, raw unit vectors for zero-shot text-to-audio vibe search); avoids `larger_clap_music`'s collapsed text encoder. |
| **Ranking & Feedback** | **4-Tower RRF** (CLAP + Hub-Dampened Scene Graph PPR + 12y Session Item2Vec + Genre/Tag Profile) + **Rocchio negative feedback** + **MMR diversity** | Zero popularity in ranking features; dismissed albums immediately subtract from CLAP similarity and dampen over-represented scene graph bridges. |
| **Evaluation Harness** | **Dual-Slice Temporal Holdout (`ml/eval.py`)** calling real `ranker.score_candidates()` | Trains PPR (`max_year=2024`) and Item2Vec (`max_year=2024`) strictly pre-2025, reporting Overall and Brand-New Artists (Cold-Start) slices separately with explicit pool-bias transparency. |
| **Local Workbench** | **FastAPI (`backend/app/`) + React/Vite/Tailwind (`frontend/src/`)** + macOS `.app` launcher + Static GitHub Pages exporter (`pipelines/export_static.py`) | Localhost-only CORS, on-demand Deezer preview URL re-signing, Cosmic Galaxy Sonic Universe, force-directed Scene Lab, and zero-secret `docs/index.html`. |

---

## 2. System Data Flow

```mermaid
flowchart TD
    subgraph Sources["External & Personal Data Sources"]
        LB["ListenBrainz Export (190k listens, 2014–2026)"]
        MDB["MusicDB Sheet (990 albums + 161 concerts)"]
        MB["MusicBrainz Graph (members, side projects, labels, tags)"]
        LBL["ListenBrainz Labs (session-based similar artists)"]
        DZ["Deezer Public API (30s MP3 previews + cover art)"]
        SP["Spotify API (studio album metadata + optional OAuth export)"]
    end

    subgraph Lake["DuckDB + dbt-duckdb Warehouse (data/sonic_lake.duckdb — Read-Only in API)"]
        BR["Bronze Parquet (data/bronze/*.parquet)"]
        SV["Silver dbt Models (sliding 90s dedup, canonical albums, 30-min sessions, scene graph)"]
        GD["Gold dbt Marts (engagement, taste_drift, forgotten_obsessions, concerts, unheard_candidates)"]
    end

    subgraph State["Isolated Durable State"]
        SQ["SQLite WAL (data/user_state.sqlite) + JSON Backup"]
    end

    subgraph ML["4-Tower Hybrid RecSys (data/ml/*.parquet)"]
        T1["Tower A: LAION-CLAP 512-D (clap-htsat-unfused) + 2D UMAP"]
        T2["Tower B: Hub-Dampened Scene Graph PPR"]
        T3["Tower C: 12-Year Session Item2Vec (PyTorch SGNS)"]
        T4["Tower D: Log-Weighted Genre/Tag Profile"]
        RK["ml/ranker.py (4-Tower RRF + Rocchio Dismiss + MMR)"]
    end

    subgraph App["Local Workbench + Static Showcase"]
        API["FastAPI Backend (127.0.0.1:8000)"]
        UI["React + Vite + Tailwind SPA"]
        EXP["Static Exporter (docs/index.html -> GitHub Pages)"]
    end

    LB & MDB & MB & LBL & SP & DZ --> BR --> SV --> GD
    GD --> T1 & T2 & T3 & T4 --> RK
    SQ --> RK
    GD --> API
    SQ <--> API
    API <--> UI
    GD --> EXP
```

---

## 3. Repository Layout (Actual)

```text
sonic-lake/
├── backend/app/
│   ├── main.py                  # FastAPI server (read-only DuckDB, localhost CORS, static SPA)
│   └── state_store.py           # Isolated SQLite user triage & playlist run store + JSON backup
├── dbt/
│   ├── macros/normalize.sql     # Unicode-safe norm_text & core_album_norm (parity with Python)
│   ├── seeds/                   # album_aliases.csv, excluded_non_music.csv
│   ├── models/silver/           # 8 staging/dimension/session/graph models
│   ├── models/gold/             # 5 engagement, taste drift, concerts, unheard marts
│   └── tests/                   # assert_unheard_guarantee.sql, assert_dedup_window.sql
├── pipelines/
│   ├── text_norm.py             # Shared Python Unicode normalizer (parity-tested with dbt)
│   ├── ingest_listenbrainz.py   # ZIP export + incremental ListenBrainz sync
│   ├── ingest_musicdb.py        # MusicDB albums & concerts ingest
│   ├── crawl_scene_graph.py     # MusicBrainz + ListenBrainz Labs + Spotify + Indie Labels
│   ├── enrich_previews.py       # Deezer album ID & 30s preview cacher
│   └── export_static.py         # Zero-secret GitHub Pages HTML snapshot generator
├── ml/
│   ├── embed_clap.py            # M1 MPS laion/clap-htsat-unfused 512-D encoder + 2D UMAP
│   ├── graph_ppr.py             # Hub-dampened Personalized PageRank (with max_year support)
│   ├── train_item2vec.py        # PyTorch SGNS 12-year session artist embeddings
│   ├── ranker.py                # Shared 4-Tower RRF + Rocchio feedback + MMR + Vibe Search
│   └── eval.py                  # Dual-slice temporal holdout evaluator calling ranker.py
├── frontend/src/
│   ├── App.jsx                  # Workbench shell + persistent 30s Deezer audio deck
│   └── components/              # CrateDigger, SonicUniverse (Galaxy), VibeSearch, SceneLab, ListeningLab
├── tests/
│   └── test_core.py             # Python↔DuckDB norm parity, SQLite state, Rocchio/MMR tests
├── scripts/
│   └── install_mac_app.py       # One-click ~/Applications/Sonic Lake.app builder
└── docs/
    ├── ARCHITECTURE.md          # This file
    ├── IDEAS.md                 # Living roadmap & backlog
    └── index.html               # Zero-secret static GitHub Pages showcase
```
