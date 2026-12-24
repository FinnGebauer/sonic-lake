# Sonic Lake — Workspace Context & Engineering Guide

This file gives every fresh agent session full context on **Sonic Lake** (`v2.0.1`), Finn's local-first Personal Music Intelligence Platform & Full-Album Spotify Cockpit on Apple Silicon (M1).

---

## 1. Product Philosophy & User Preferences

- **Album-only listener:** Always treat music at the **full-album** level. Any Spotify playlist push must append **complete studio albums in original tracklist order** (duplicate-safe) — never single-track playlists.
- **Spotify Playlist Workflow:**
  - **Monthly playlists** (`Januar 2027`, `Februar 2027`, `November & Rest 2026`, etc.) → for **new releases**.
  - **`Need to listen`** (pinned ID stored locally in `data/user_state.sqlite`) → for **older / backlog discoveries**.
  - **`Best of <year>`** (`Best of 2026`, `Best of 2027`) → for promoting favorite full albums collected from monthly playlists.
  - **`Sonic Lake — Forgotten Obsessions`** → auto-rotating top 10 full albums (CLAP-sequenced), smart-refreshed Sundays.
  - Skip `Konzertvorbereitung` in UI flows — keep things lean.
- **Discovery Triage Semantics:**
  - `queued` and `sent_to_spotify` hide albums permanently from `Discover`, `New Releases`, and `Missed by Favs` **without** applying negative Rocchio feedback.
  - `dismissed` hides albums **and** pushes the 512-D CLAP Rocchio vector away + dampens scene bridges.
- **Concerts (Copenhagen Only for Now):**
  - Primary feed: `https://koncerterkbh.dk/ajax/get` (~48 Copenhagen venues, ~1,370+ shows) + official VEGA Payload CMS API (`payload.vega.dk/api/events`) supplement.
  - Never split concert bills on `&` or `and` (protects duo/band names like *Madsen & Hansen*, *Lakes & Fires*, *Iron & Wine*). Filter tributes and deceased/ended acts (`raw_artist_lifespans.parquet`).
  - Google Calendar conflict check covers **Personal + Family** calendars (`data/bronze/raw_gcal_events.parquet`, local/gitignored). All-day **birthdays & public holidays** are quiet FYI notes (`calendar_notes`), **never** red blockers.
  - Purchased tickets (`rsvp_status="ticket"`) and calendar-detected shows (`calendar_status="on_calendar"`) move out of **Show Radar** into **My Concert Calendar**.
- **UI Structure (4 Clean Tabs):**
  - `Discover` (4-Tower Crate + CLAP Vibe Search + New Releases [160 favorite artists + 28 indie labels])
  - `Galaxy` (3,145-star Cosmic UMAP / Thayer map + Time Machine + Constellation Rays)
  - `Concerts` (`My Concert Calendar` + `Show Radar` + Touring-Only Live Wishlist)
  - `Lab` (`Smart Rediscovery` [Current Mood CLAP revisits + Missed by Favs] + `Forgotten Obsessions` + 12-Year Listening Timeline + Archetypes)
  - `Scenealogy` was intentionally retired from the main UI (Scene Graph PPR + Studio Producers still power Crate Digger under the hood).
- **Communication Style:** Finn enjoys concise, nerdy under-the-hood explanations of what we are building and how the pipelines/ML work.

---

## 2. Architecture & Data Contracts

- **Analytics Warehouse:** DuckDB (`data/sonic_lake.duckdb`), built via dbt (`dbt/` — 36 tests including `assert_unheard_guarantee.sql` & `assert_dedup_window.sql`).
  - **CRITICAL:** FastAPI (`backend/app/main.py`) MUST open DuckDB strictly `read_only=True` to prevent DuckDB single-process rw/ro lock races.
- **Durable User State:** Isolated SQLite (`data/user_state.sqlite` via `backend/app/state_store.py`) holding `user_triage`, `concert_rsvp`, `app_kv`, `playlist_runs`, and `forgotten_playlist_history` + automatic JSON backups (`data/user_triage_backup.json`, `data/user_concert_rsvp_backup.json`). Warehouse rebuilds never touch user state.
- **Normalization Parity:** `pipelines/text_norm.py` (`norm_text`, `core_album_norm`) MUST stay in strict Unicode NFKD parity with `dbt/macros/normalize.sql` (verified by `tests/test_core.py`).
- **5-Tower RecSys (`ml/ranker.py`):**
  - Tower A: 512-D LAION-CLAP neural audio similarity (`data/ml/clap_embeddings.parquet`)
  - Tower B: Scene Graph Personalized PageRank + Studio Producers (`data/ml/ppr_scores.parquet`)
  - Tower C: 12-Year Listening Session Item2Vec (`data/ml/item2vec.parquet`)
  - Tower D: Tag / Genre Affinity
  - Tower E: ListenBrainz Taste Twins (`data/ml/tower_e_taste_twins.parquet`)
  - Calibrated on `2023–2024` validation split, verified on untouched `2025–2026` test (`ml/eval.py`).
- **Privacy & Secrets Hygiene:** `data/`, `.env`, `*.duckdb`, `*.parquet`, and `*.sqlite` are strictly gitignored. Never commit personal playlist IDs, calendar events, or tokens.

---

## 3. Local Toolchain & Build Gotchas

- **Python venv:** `.venv/bin/python` (and `.venv/bin/dbt`).
- **Node.js for Frontend Build (IMPORTANT):** System `/usr/local/bin/node` is v16 (breaks Vite 5). Always prepend Homebrew Node:
  ```bash
  PATH="/opt/homebrew/bin:$PATH" npm --prefix frontend run build
  ```
- **Running Local Server & macOS App:**
  - Live server: `.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000`
  - One-click macOS launcher: `/Users/finngebauer/Applications/Sonic Lake.app` (generated via `scripts/install_mac_app.py`).
  - `backend/app/main.py` sets `Cache-Control: no-store, no-cache, must-revalidate` on `/` and `/index.html` so `⌘R` always loads fresh builds.
- **Tests:** Run core unit tests cleanly via `tests/test_core.py` (6 tests covering Python/DuckDB NFKD parity, SQLite triage & concert RSVP roundtrips, Rocchio/MMR, Copenhagen bill-splitting & tribute guards, and label query cleaning).
- **Spotify Credentials:** Public API uses `SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET` (`.env` or local `musicdb` helper fallback). User playlist read/write uses `pipelines/refresh_forgotten_playlist.py::SpotifyUserAPI` (scopes: `playlist-read-private playlist-modify-private playlist-modify-public`).

---

## 4. Scheduled Automations & Roadmap

- **Fridays @ 10:00 (`Europe/Copenhagen`) — `Sonic Lake — Friday Label Radar`:** Runs `pipelines/crawl_label_radar.py` (160 active favorite artists + 28 indie labels + Deezer preview IDs).
- **Sundays @ 09:00 (`Europe/Copenhagen`) — `Sonic Lake — Sunday Refresh`:** Runs `refresh_forgotten_playlist.py --smart-sunday --mode top --albums 10`, `crawl_copenhagen_tours.py`, and refreshes Personal + Family Google Calendar conflicts via `gcalendar readonly events` + `pipelines/sync_gcalendar.py`.
- **Roadmap & Open Design Exploration:**
  - See `docs/IDEAS.md` for next features (Auto-clean `Need to listen` via ListenBrainz graduation, Positive Rocchio + `More like this` discovery steering, `Best of 2027` → MusicDB Google Sheet bridge, Smart release-month vs. current-month routing, Bandcamp RSS, Full-30s CLAP pass).
  - See **GitHub Issue #2** (`FinnGebauer/sonic-lake#2`) for the visual theme & structural UI overhaul concepts (Record Bin & Listening Desk, Linear-style Sidebar Spotify Playlists, Visual Mon–Sun Concert Calendar).
