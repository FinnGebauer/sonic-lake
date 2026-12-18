# Sonic Lake — Future Roadmap & Idea Board

Tracked ideas, architectural hardening items (including Issue #1 review), and UX upgrades.

---

## Shipped Highlights (v0.5 – v0.6)

- [x] **Interactive Visual Scene Genealogy Graph (Force-Directed Canvas)** *(v0.5)*
- [x] **Constellation Connection Rays & Star Search on Sonic Universe** *(v0.5)*
- [x] **Active Negative Feedback from `dismissed` Records (Rocchio + Bridge Dampening)** *(v0.5)*
- [x] **2027+ Year Rollover (Dynamic Year Ceiling)** *(v0.5)*
- [x] **Cosmic Galaxy Theme for Sonic Universe** *(v0.6)*
  - Soft dynamic nebula density clouds + auto-fading genre sector labels, parallax deep-field dust starfield, spectral star blooms + gentle unheard pulsar rings, smooth cubic "Warp-to-Star" camera flight, astronomer's hover reticle + corner telemetry HUD, and one-click fullscreen **Stargaze Mode (`⛶`)**.
- [x] **Unified Unicode Normalization + Sliding 90s Dedup + dbt Integrity Tests** *(v0.6 — Issue #1)*
  - Shared `pipelines/text_norm.py` ↔ `dbt/macros/normalize.sql` (Unicode NFKD accent stripping, non-Latin preservation, identical edition-keyword regex) verified by `tests/test_core.py`, Spotify album ID cross-match in `mart_unheard_candidates`, sliding `lag()` 90-second dedup window, and singular dbt tests (`assert_unheard_guarantee`, `assert_dedup_window`).
- [x] **Isolated Durable User State Store & API Hardening** *(v0.6 — Issue #1)*
  - Moved `user_triage` & `playlist_runs` out of rebuildable `sonic_lake.duckdb` into `data/user_state.sqlite` (+ automatic `data/user_triage_backup.json` mirror and one-time DuckDB migration). FastAPI now opens DuckDB strictly `read_only=True` with localhost-only CORS.
- [x] **Real-Ranker Dual-Slice Temporal Holdout Evaluation + Doc Sync** *(v0.6 — Issue #1)*
  - `ml/graph_ppr.py` honors `max_year`, `ml/eval.py` calls the shipped `ranker.score_candidates()` and reports Overall vs. Brand-New Artists (Cold-Start) separately, and `README.md` / `docs/ARCHITECTURE.md` match the actual stack.

---

## High-Priority Next Picks

- [ ] **Second Graph-Independent Candidate Source (Cold-Start Breakthrough — Issue #1)**
  - Ingest a non-graph external pool (e.g., MusicBrainz / ListenBrainz global year-end or genre-tagged studio releases, Bandcamp / indie label RSS feeds) so CLAP audio similarity can surface *true* out-of-bubble discoveries the scene graph never reached.
- [ ] **Encode the Full 2,911-Album Preview Cache (Full 30s Audio — Issue #1)**
  - Expand CLAP 512-D coverage from the prioritized 700 albums to all ~2,911 cached Deezer previews using full 30-second clips (instead of center 10s), giving brand-new artists 100% audio-tower coverage (~15–20 min one-time pass on M1 MPS).
  - Surface download vs. decode error counts cleanly in `embed_clap.py` instead of swallowing failures.
- [ ] **Validation/Test Split Weight Calibration (`2023–2024` Tune → `2025–2026` Test — Issue #1)**
  - Tune RRF weights (and separate Cold-Start vs. Overall weights!) on a 2023–2024 validation split, then test once untouched on 2025–2026. Once ~50–100 triage ratings accumulate, evaluate a supervised LightGBM/Ridge meta-ranker.
- [ ] **Filter Disbanded Bands & Deceased Artists Out of Live Concert Wishlist**
  - Enrich top `mart_concerts_crossover` artists with MusicBrainz `life-span.ended` (`true`/`false`) and `life-span.end` dates.
  - Add an **"Active / Touring Only"** toggle on the Live Concert Wishlist so disbanded acts (*mewithoutYou, BROCKHAMPTON, Dogleg*) or deceased artists (*Elliott Smith*) don't crowd out bands you can actually go see live.

---

## Cosmic Galaxy & Workbench UX Polish

- [ ] **Listening "Time Machine" Slider (2014 → 2027)**
  - Scrub year-by-year across the Sonic Universe galaxy to watch your listening centroid drift through nebulae over time, with concert pins lighting up the year you saw each band live.
- [ ] **Starlight Audio Visualizer Halo**
  - When playing a 30s preview from the galaxy, pulse a subtle concentric ripple ring around the currently playing star in sync with playback progress.
- [ ] **One-Click "Push Staged → MusicDB Google Sheet"**
  - Wire `user_triage` (`status='staged_musicdb'`) directly into `musicdb.py add` so newly discovered albums can be logged to your sheet in one click.

---

## Underground Knowledge Graph & Automation

- [ ] **Release-Level Producer & Recording-Engineer Crawler**
  - Crawl MusicBrainz release credits for studio producers & engineers (*Jack Shirley, Will Yip, Kurt Ballou, Steve Albini, Matt Bayles*) as high-signal Scene Graph hubs.
- [ ] **Bandcamp / Underground Label Release Radar**
  - Watch RSS/feed drops from top MusicDB indie labels (*Dog Knights, Iodine, Deathwish, Big Scary Monsters, Run For Cover, Saddle Creek*).
- [ ] **Tower E: ListenBrainz "Taste Twins" (`similar-users`)**
  - Once ListenBrainz finishes its weekly similarity computation for `Yndi_`, ingest `similar-users` into DuckDB for pure human-to-human underground collaborative filtering.
- [ ] **DJ-Style Track Flow Sequencing for Exported Spotify Crates**
  - Order exported playlist tracks by solving a shortest smooth path in 512-D CLAP space (calm opener → tension build → peak catharsis → cooldown).
- [ ] **Automated Sunday "Sonic Briefing" (`/schedule`) & Live Tour Alerting**
  - Weekly incremental ListenBrainz sync → `make dbt` → report unlogged heavy-rotation albums → refresh rotating Spotify discovery playlist + match active Live Wishlist bands against local venues.
- [ ] **CI Workflow (`.github/workflows/ci.yml`) & `make publish` Shortcut**
  - Run `pytest tests/` on push and add a single `make publish` target to refresh `docs/index.html`.
