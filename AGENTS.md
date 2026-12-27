# Sonic Lake — Workspace Context & Engineering Guide

This file gives every fresh agent session full context on **Sonic Lake** (`v3.0`), Finn's local-first Personal Music Intelligence Platform & Full-Album Spotify Cockpit on Apple Silicon (M1).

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
  - `queued` and `sent_to_spotify` hide albums permanently from `Discover`, `New Releases`, and `Missed by Favs` **and** feed a recency-weighted 512-D CLAP positive Rocchio pull (`+0.25 × sim`) + gentle Scene Graph bridge boost.
  - `dismissed` hides albums **and** pushes the 512-D CLAP Rocchio vector away (`-0.35 × sim`) + dampens scene bridges.
  - Bandcamp collection (`bandcamp.com/kolden` via `pipelines/sync_bandcamp.py` → `raw_bandcamp_fan.parquet`) is treated as `heard`; wishlist items show a quiet `On Bandcamp Wishlist` tag.
  - Non-studio records (live albums, compilations, greatest hits, soundtracks) and modern re-releases/archival reissues are filtered cleanly via `pipelines/album_filters.py`.
- **Concerts (Copenhagen Only for Now):**
  - Primary feed: `https://koncerterkbh.dk/ajax/get` (~48 Copenhagen venues, ~1,370+ shows) + official VEGA Payload CMS API (`payload.vega.dk/api/events`) supplement.
  - Never split concert bills on `&` or `and` (protects duo/band names like *Madsen & Hansen*, *Lakes & Fires*, *Iron & Wine*). Filter tributes and deceased/ended acts (`raw_artist_lifespans.parquet`).
  - Google Calendar conflict check covers **Personal + Family** calendars (`data/bronze/raw_gcal_events.parquet`, local/gitignored). All-day **birthdays & public holidays** are quiet FYI notes (`calendar_notes`), **never** red blockers.
  - Purchased tickets (`rsvp_status="ticket"`) and calendar-detected shows (`calendar_status="on_calendar"`) move out of **Show Radar** into **My Concert Calendar**.
- **UI Structure (Hi-Fi Analog Vinyl + Cover Flow First + Persistent Sidebar Rail):**
  - Left Sidebar Rail: `Discover · Observatory · Concerts` + live pinned Spotify playlists (`Current Month`, `Need to listen`, `Best of <year>`, `Forgotten Obsessions`) + centered `Quick Add (⌘K)` Spotlight modal + clickable `listens · stars` shortcut straight to `Observatory → Timeline`. (`Lab`, `Crate Queue`, and `SpotifyCockpitDrawer` were retired in v3.0 — every album pushes directly to Spotify in 1 click.)
  - `Discover` (Cover Flow default + `List` toggle, 3 eternal Record Bins: `New Releases`, `Backlog Dig`, `Wildcards` + vanishing `Missed by Favs` pill that hides automatically at 0 + unified CLAP Vibe / Seed bar + tucked `Tune` popover + `✦ More like`)
  - `Observatory` (3-lens deep-dive space: `Starfield` [Cosmic UMAP + K-Means nebulae + Starlight Audio Ripple + Archetype lenses (`Evergreens / Growers / Flash`) + unified CLAP/Scene rays + direct `+ Backlog` / `✦ More like`], `Archetypes` [interactive Durability vs. Intensity 2D scatter + playable inspector], and `12-Year Timeline` [New vs. Returning listening river + live concerts/yr + playable #1 Album of the Year vinyl spine + Top Labels & Geographic Footprint])
  - `Concerts` (Unified chronological monthly list view with `Mine` · `Radar Inbox` · `Hidden` · `All Venues`, Google Calendar conflict overlay, `+ Google Cal`, and post-gig `Seen Live ✓`)
  - `PlaylistView` (Cover Flow default + `List` toggle, live ListenBrainz `Spun` badges, `Best Of` promotion, 1-click sweep, and inline `Rotate 10` [Top / Weighted / Deep Cuts / CLAP Mood Revisits] inside `Forgotten Obsessions`)
  - **Best Of → MusicDB Auto-Sync:** `Best of <year>` on Spotify is the single source of truth for new-year MusicDB entries (`pipelines/sync_best_of_musicdb.py`, wrapped by `sonic.py sync-musicdb`).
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
- **Tests:** Run core unit tests cleanly via `tests/test_core.py` (7 tests covering Python/DuckDB NFKD parity, SQLite triage & concert RSVP roundtrips, pos/neg Rocchio + MMR, Copenhagen bill-splitting & tribute guards, label query cleaning, and non-studio/re-release/archival-copyright album filters).
- **Spotify Credentials:** Public API uses `SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET` (`.env` or local `musicdb` helper fallback). User playlist read/write uses `pipelines/refresh_forgotten_playlist.py::SpotifyUserAPI` (scopes: `playlist-read-private playlist-modify-private playlist-modify-public`).

---

## 4. Scheduled Automations & Roadmap

- **Fridays @ 10:00 (`Europe/Copenhagen`) — `Sonic Lake — Friday Label Radar`:** Runs `pipelines/crawl_label_radar.py` (160 active favorite artists + 28 Spotify indie labels + 16 Bandcamp indie labels + archival copyright check + Deezer preview IDs).
- **Sundays @ 09:00 (`Europe/Copenhagen`) — `Sonic Lake — Sunday Refresh`:** Runs `refresh_forgotten_playlist.py --smart-sunday --mode top --albums 10`, `crawl_copenhagen_tours.py`, `sync_bandcamp.py --user kolden`, and refreshes Personal + Family Google Calendar conflicts via `gcalendar readonly events` + `pipelines/sync_gcalendar.py`.
- **Roadmap:** See `docs/IDEAS.md` for remaining high-signal picks (`Best of 2027` & `< 2018` backlog → MusicDB Google Sheet bridge, 1-click "Add Concert to Google Calendar").
