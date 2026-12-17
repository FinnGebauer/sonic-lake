# Sonic Lake — Personal Music Intelligence Platform

> **Repo Path:** `/Users/finngebauer/Code/sonic-lake`  
> **Target Hardware:** Apple Silicon Mac (M1, MPS acceleration for local CLAP embeddings)  
> **Core Principle:** Local-first personal data warehouse + multi-tower hybrid recommender + closed-loop crate-digging workbench, with zero secrets in git and one-click static snapshot export for GitHub Pages.

---

## 1. Architecture Decisions (From Grill-Me)

| Area | Decision | Rationale |
| :--- | :--- | :--- |
| **Repo Location** | `/Users/finngebauer/Code/sonic-lake` | Standard `~/Code` root, outside iCloud/Desktop sync so `.git` and DuckDB WAL files stay clean. |
| **Data Warehouse** | **DuckDB + `dbt-duckdb`** (Bronze → Silver → Gold) | Embedded zero-server OLAP engine, real SQL staging/mart models, built-in `dbt test` data quality gates, lineage DAG. |
| **Entity Resolution** | **MBID-first** + normalized `(artist, core_album)` fallback + `seeds/album_aliases.csv` | Deduplicates Last.fm importer + live Spotify dual-scrobbles, strips `(Deluxe)` / `(Remaster)` noise, and gives deterministic manual overrides in version control. |
| **Catalog Universe** | **Deep Scene Graph (~3,000–5,000 albums, 1985–2026)** | 2-hop crawl from top 150 artists via MusicBrainz producers/members/labels + ListenBrainz similar artists + indie label vaults; embeds locally on M1 in ~10–15 min and caches permanently. |
| **Audio Embeddings** | **LAION-CLAP (`larger_clap_music`) 3-track mean pooling** on 30s Deezer previews + retain 11D scalars | 512-D neural timbre/texture embeddings + zero-shot text-to-audio search, while keeping 11D audio scalars for interpretable Thayer plane plots. |
| **Evaluation Harness** | **Strict temporal holdout** (train `<= 2024`, evaluate on `2025–2026` favorites & high-engagement listens) | Measures `Recall@20`, `NDCG@10`, and popularity-bias correlation — directly preventing the 2022 self-distillation leakage & popularity shortcut traps. |
| **App & Write-Back** | **FastAPI + React/Vite/Tailwind** (+ Static HTML export for GitHub Pages) | Live DuckDB queries, 30s audio preview deck, closed-loop write-back (DuckDB triage + Spotify playlist creation + MusicDB staging), all secrets isolated in gitignored `.env`. |

---

## 2. System Architecture

```mermaid
flowchart TD
    subgraph Sources["External & Personal Data Sources"]
        LB["ListenBrainz (Yndi_: 190,381 listens, 2014–2026)"]
        MDB["MusicDB Google Sheet (990 albums + 162 concerts)"]
        MB["MusicBrainz Graph (MBIDs, producers, members, labels, tags)"]
        LBL["ListenBrainz Labs (session-based similar artists)"]
        DZ["Deezer Public API (30s MP3 previews + cover art)"]
        SP["Spotify API (album metadata + user OAuth playlists)"]
    end

    subgraph Lake["DuckDB + dbt-duckdb Warehouse (data/sonic_lake.duckdb)"]
        BR["Bronze Parquet (raw_listens, raw_musicdb, raw_concerts, raw_mb_graph, raw_catalog)"]
        SV["Silver dbt Models (deduped listens, MBID entity resolution, 30-min sessions)"]
        GD["Gold dbt Marts (album_engagement, obsession_curves, forgotten_classics, unheard_candidates)"]
        FB["App State Tables (user_triage, staged_musicdb_adds, playlist_runs)"]
    end

    subgraph ML["4-Tower Hybrid RecSys (Python + PyTorch MPS on M1)"]
        T1["Tower A: LAION-CLAP 512-D Audio + Text Search"]
        T2["Tower B: Scene Graph Personalized PageRank"]
        T3["Tower C: Personal Session Item2Vec + LB Co-Listening"]
        T4["Tower D: 11D Audio + Crowd Tag TF-IDF Cosine"]
        RK["Stage 2 Ranker (RRF / LightGBM + MMR Diversity + Temporal Eval)"]
    end

    subgraph App["Local Workbench + Sharing"]
        API["FastAPI Backend (localhost:8000)"]
        UI["React + Vite + Tailwind UI (localhost:5173)"]
        EXP["Static Snapshot Exporter (GitHub Pages index.html)"]
    end

    LB --> BR
    MDB --> BR
    MB --> BR
    LBL --> BR
    SP --> BR
    BR --> SV --> GD
    DZ --> T1
    GD --> T1 & T2 & T3 & T4
    T1 & T2 & T3 & T4 --> RK --> GD
    GD --> API
    FB <--> API
    API <--> UI
    API --> SP
    GD --> EXP
```

---

## 3. DuckDB + `dbt-duckdb` Data Model

### Layer 1: Bronze (Immutable Raw Parquet in `data/bronze/`)
- `raw_listens.parquet`: Full paginated dump of `Yndi_` (`listened_at`, `artist_name`, `release_name`, `track_name`, `recording_mbid`, `release_group_mbid`, `artist_mbids`, `spotify_album_id`, `submission_client`). Incremental sync appends only `listened_at > max(listened_at)`.
- `raw_musicdb_albums.parquet`: All year tabs (`2018`–`2026`) exported via `gsheets`.
- `raw_concerts.parquet`: All 162 rows from `Concerts` tab.
- `raw_mb_artists.parquet`, `raw_mb_relations.parquet`, `raw_mb_release_groups.parquet`: Band members, producers/engineers, labels, tags, and studio albums.
- `raw_catalog_albums.parquet`: 3,000–5,000 external albums with Spotify IDs, Deezer preview URLs, cover art URLs, and 11D audio features.
- `raw_clap_embeddings.parquet`: Track-level and 3-track-pooled 512-D float32 vectors (cached permanently by `release_group_key` so re-runs never re-download previews).

### Layer 2: Silver (`dbt/models/silver/`)
- `stg_listens_deduped.sql`: Eliminates dual-scrobble artifacts (Last.fm importer + live Spotify within a 90-second window on identical normalized `(artist, track)`).
- `dim_canonical_albums.sql`: Entity resolution backbone joining MusicBrainz `release_group_mbid` -> alias seed `seeds/album_aliases.csv` -> normalized `(artist, core_album_title)` with parenthetical `(Deluxe / Remaster / Anniversary)` stripping.
- `int_listening_sessions.sql`: Sessionizes 190k listens using a **30-minute inactivity gap** (`session_id`, `session_pos`, `time_of_day_bucket`, `season`).

### Layer 3: Gold (`dbt/models/gold/`)
- `mart_album_engagement.sql`: Joins canonical albums with `stg_listens_deduped`, `raw_musicdb_albums`, and `raw_concerts` — computes `total_plays`, `unique_tracks_played`, `album_completion_ratio`, `first_played`, `last_played`, `active_months`, `obsession_archetype` (*Flash-in-the-Pan* vs. *Slow-Burn Grower* vs. *Evergreen Classic*), `seen_live_flag`, and `is_unheard` (`total_plays = 0` across 12 years AND not in MusicDB).
- `mart_forgotten_obsessions.sql`: Albums with `total_plays >= 35` and `last_played < current_date - interval '24 months'`.
- `mart_taste_drift.sql`: Monthly and yearly listening + audio + genre + label evolution across 2014–2026 (extending MusicDB's 2018–2026 view by 4 full years!).
- `mart_unheard_candidates.sql`: The 3,000–5,000 album external universe filtered strictly to `is_unheard = true` and excluding dismissed items from `user_triage`.

### Data Quality Tests (`dbt test`)
- Uniqueness & non-null keys on `dim_canonical_albums`, `mart_album_engagement`, and `raw_clap_embeddings`.
- Dedup sanity test verifying zero duplicate `(artist_norm, track_norm, ts_bucket)` pairs survive into Silver.
- Referential integrity between `user_triage` and `dim_canonical_albums`.

---

## 4. The 4-Tower Hybrid Recommender & Anti-Leakage Eval

### Retrieval & Feature Towers
1. **Tower A — Neural Audio (`CLAP 512-D` on M1 MPS):**
   - Pull up to 3 tracks per album (opener, highest-popularity track, midpoint) via Deezer 30s MP3 previews.
   - Encode with `laion/larger_clap_music` on PyTorch `mps` (~0.1s/track; ~10–15 min one-time pass for 4,000 albums, cached in Parquet).
   - Mean-pool + L2-normalize to a 512-D album vector; also keep track vectors for intra-album variance ("sonic range").
   - Powers both **Album-to-Album Cosine Similarity 3.0** and **Zero-Shot Text-to-Audio Search** (*"lo-fi 90s midwest emo with twinkling guitars and raw shouted vocals"*).
2. **Tower B — Underground Scene Graph (MusicBrainz + Labels):**
   - Weighted undirected graph over artists, producers/engineers, band members, and indie labels (higher edge weights for shared band members and niche producers/labels, inverse-degree weighted to prevent mega-labels from dominating).
   - **Personalized PageRank (PPR)** seeded by your top MusicDB favorites + highest-engagement ListenBrainz artists.
3. **Tower C — Personal Session Item2Vec + ListenBrainz Graph:**
   - Train Skip-Gram Word2Vec (`gensim` or lightweight PyTorch) on your own 12-year session sequences to capture *your* contextual listening transitions, blended with ListenBrainz Labs `similar-artists`.
4. **Tower D — Interpretable Audio + Crowd Tags:**
   - 11D standardized audio features (zero popularity) + IDF-weighted MusicBrainz/Spotify genre & mood tags.

### Stage 2 Ranking & Diversity
- **Cold / Interpretable Default:** Weighted **Reciprocal Rank Fusion (RRF)** across Towers A–D with per-recommendation provenance (*"91% CLAP match to Chalk Hands · Produced by Jack Shirley · 0 plays since 2014"*).
- **Supervised Personal Taste Model:** LightGBM / Ridge ranker trained strictly on **engagement targets** (`log1p(plays) * completion_ratio + musicdb_rank_bonus + concert_bonus`) **excluding Spotify popularity from model features** (popularity kept only as an optional post-filter slider!).
- **Diversity Re-Rank:** **Maximal Marginal Relevance (MMR)** with artist-cap (`max 1–2 albums per artist`) so crates stay varied.

### Offline Evaluation Harness (`ml/eval.py`)
- **Temporal Split:** Train Item2Vec, PPR seeds, and Taste Ranker strictly on data `<= 2024-12-31`.
- **Holdout Ground Truth:** `2025–2026` MusicDB Top-20 albums + `2025–2026` high-engagement ListenBrainz discoveries (`>= 20 plays`, `completion_ratio >= 0.6`).
- **Metrics Reported per Tower & Ensemble:** `Recall@20`, `NDCG@10`, `Coverage` (distinct artists/labels), and **Popularity-Bias Audit** (Spearman correlation between predicted rank and Spotify popularity — goal: near `0`).

---

## 5. Local Web Workbench (FastAPI + React/Vite/Tailwind)

1. **Crate Digger (Audition Deck):** Guaranteed-unheard albums (`0` plays in 190k listens) with **inline 30-second audio player** (spacebar play/pause, arrow keys to navigate), cover art, multi-tower "Why Recommended" badges, and write-back buttons:
   - `Queue for Spotify` -> adds to active crate -> 1-click **Push to Spotify Playlist**
   - `Already Know` -> logs into `user_triage` so it never resurfaces
   - `Dismiss` -> negative signal stored in DuckDB
   - `Stage for MusicDB` -> queues album for MusicDB enrichment
2. **Sonic Universe (Interactive 2D Map):** Switchable between **2D UMAP of 512-D CLAP embeddings** and classic **Thayer Plane (`Valence × Energy`)**, with smooth zoom/pan, text-to-audio vibe search bar, concert "Seen Live" badges, and unheard discovery diamonds overlaid alongside your MusicDB.
3. **Scene Genealogy Explorer:** Click any artist/album to explore interactive producer, band-member, side-project, and label neighborhoods.
4. **12-Year Listening Lab:** Obsession curves, album completion leaderboards, Forgotten Obsessions resurfacer, 2014→2026 Taste Drift, and Concert × Listening crossover.
5. **Static Showcase Exporter:** One-click `POST /api/export-static` (or CLI) generates a zero-secret, self-contained `index.html` ready for GitHub Pages.

---

## 6. Repository Layout

```text
/Users/finngebauer/Code/sonic-lake/
├── docs/
│   └── ARCHITECTURE.md          # Living copy of this blueprint
├── .env.example                 # Template (real .env is gitignored!)
├── .gitignore
├── pyproject.toml               # uv / pip dependencies
├── Makefile                     # make sync, make dbt, make crawl, make embed, make eval, make dev
├── data/                        # Gitignored local DuckDB + Parquet lake
│   ├── bronze/
│   ├── sonic_lake.duckdb
│   └── exports/
├── pipelines/                   # Ingestion & external crawlers
│   ├── ingest_listenbrainz.py   # Full 190k + incremental Yndi_ sync
│   ├── ingest_musicdb.py        # MusicDB albums + 162 concerts
│   ├── crawl_scene_graph.py     # MusicBrainz producers/members/labels + 3k–5k catalog
│   └── enrich_previews.py       # Deezer 30s preview & cover art cache
├── dbt/                         # dbt-duckdb project
│   ├── dbt_project.yml
│   ├── profiles.yml
│   ├── seeds/album_aliases.csv
│   └── models/{bronze,silver,gold}/
├── ml/                          # 4-Tower RecSys + Evaluation
│   ├── embed_clap.py            # Local M1 MPS 3-track CLAP 512-D encoder
│   ├── graph_ppr.py             # Scene Graph Personalized PageRank
│   ├── train_item2vec.py        # 12-year session Item2Vec
│   ├── ranker.py                # RRF / LightGBM + MMR + text-to-audio search
│   └── eval.py                  # Strict temporal holdout (Recall@20, NDCG@10, pop-bias)
├── backend/                     # FastAPI server (DuckDB + Spotify write-back)
│   └── app/{main.py,routers/,services/}
└── frontend/                    # React + Vite + Tailwind app
    └── src/{pages/,components/,hooks/}
```

---

## 7. Phased Build Plan

- **Phase 1 — Data Lake Foundation (First):** Scaffold `/Users/finngebauer/Code/sonic-lake`, commit `docs/ARCHITECTURE.md`, pull all **190,381 ListenBrainz listens** (`Yndi_`) + MusicDB + 162 Concerts into Bronze Parquet, set up `dbt-duckdb` Silver/Gold models + tests, and run your first 12-year SQL insights (Forgotten Obsessions, Obsession Curves, Completion Rates).
- **Phase 2 — Deep Scene Graph & Unheard Catalog (3,000–5,000 Albums):** Crawl MusicBrainz producer/band-member/label relationships + ListenBrainz similar artists + indie label vaults, join against your 190k listens to guarantee `0-play` unheard status, and cache Deezer 30s previews & cover art.
- **Phase 3 — Local M1 CLAP Embeddings + 4-Tower RecSys + Eval:** Run local M1 MPS 3-track LAION-CLAP embeddings, build Personalized PageRank + Session Item2Vec + RRF/LightGBM + MMR ranker, and benchmark every tower on the `<= 2024` vs. `2025–2026` temporal holdout harness.
- **Phase 4 — FastAPI + React/Vite/Tailwind Workbench + Static Export:** Build the live Crate Digger (30s audio preview deck + write-back to DuckDB & Spotify), UMAP Sonic Universe, Scene Graph Explorer, 12-Year Listening Lab, and GitHub Pages static snapshot exporter.

---

> [!IMPORTANT]
> **Ready for Phase 1?** Click **Proceed** (or tell me any tweaks you want first) and I'll scaffold `/Users/finngebauer/Code/sonic-lake`, write `docs/ARCHITECTURE.md`, verify your Python/uv/dbt/DuckDB environment, and start ingesting all **190,381 listens** from `Yndi_` into your Bronze → Silver → Gold DuckDB lake!
