# Sonic Lake — Future Roadmap & Idea Board

Tracked ideas, architectural hardening items (including Issue #1 review), and UX upgrades.

---

## Shipped Highlights (v0.5 – v0.7)

- [x] **Interactive Visual Scene Genealogy Graph (Force-Directed Canvas)** *(v0.5)*
- [x] **Constellation Connection Rays & Star Search on Sonic Universe** *(v0.5)*
- [x] **Active Negative Feedback from `dismissed` Records (Rocchio + Bridge Dampening)** *(v0.5)*
- [x] **2027+ Year Rollover (Dynamic Year Ceiling)** *(v0.5)*
- [x] **Cosmic Galaxy Theme for Sonic Universe** *(v0.6)*
  - Soft dynamic nebula density clouds + auto-fading genre sector labels, parallax deep-field dust starfield, spectral star blooms + gentle unheard pulsar rings, smooth cubic "Warp-to-Star" camera flight, astronomer's hover reticle + corner telemetry HUD, and one-click fullscreen **Stargaze Mode (`⛶`)**.
- [x] **Unified Unicode Normalization + Sliding 90s Dedup + dbt Integrity Tests** *(v0.6 — Issue #1)*
- [x] **Isolated Durable User State Store & Read-Only DuckDB API** *(v0.6 — Issue #1)*
- [x] **Real-Ranker Dual-Slice Temporal Holdout Evaluation + Doc Sync** *(v0.6 — Issue #1)*
- [x] **Full 2,817-Album CLAP 512-D Pass + Separate Cold-Start Weights** *(v0.7 — Issue #1)*
  - Expanded M1 MPS CLAP coverage from 700 → **2,817 albums** (~2,795 stars on the Sonic Universe map) with explicit download/expired/decode error counters and optional `--full-30s` 3-window mode; raised Cold-Start `NDCG@20` 10× (`0.030 → 0.305`).
- [x] **Cosmic Time Machine (`2017 → 2026` Comet Path) + Starlight Audio Ripple** *(v0.7)*
  - Year-by-year scrubber with golden taste-drift centroid comet trail, magenta live-concert year orbit rings, and pulsing concentric light-waves radiating from the currently playing album star.
- [x] **Active / Touring Only Filter on Live Concert Wishlist** *(v0.7)*
  - Enriched top 120 never-seen-live artists via MetaBrainz/ListenBrainz `life-span` metadata (`pipelines/enrich_artist_lifespan.py`), automatically filtering disbanded bands and deceased artists behind the `Touring Only` toggle.
- [x] **Auto-Rotating "Forgotten Obsessions" Spotify Playlist + CLAP DJ-Flow Sequencing** *(v0.8)*
  - Picks your own historically most-played tracks from `stg_listens_deduped` across Forgotten Obsessions (`35+ plays`, `2y+ untouched`), sequences them smoothly through 512-D CLAP space, and updates a pinned private Spotify playlist in place (`pipelines/refresh_forgotten_playlist.py`, `make forgotten-playlist`, and 1-click UI bar in `SceneLab.jsx`).

---

## High-Priority Next Picks

- [ ] **Second Graph-Independent Candidate Source (Cold-Start Breakthrough — Issue #1)**
  - Ingest a non-graph external pool (e.g., MusicBrainz / ListenBrainz global year-end or genre-tagged studio releases, Bandcamp / indie label RSS feeds) so CLAP audio similarity can surface *true* out-of-bubble discoveries the scene graph never reached.
- [ ] **Validation/Test Split Weight Calibration (`2023–2024` Tune → `2025–2026` Test — Issue #1)**
  - Tune RRF weights on a 2023–2024 validation split, then test once untouched on 2025–2026. Once ~50–100 triage ratings accumulate, evaluate a supervised LightGBM/Ridge meta-ranker.
- [ ] **Optional Full-30s Multi-Window CLAP Re-Pass (`--full-30s --reset`)**
  - Overnight M1 MPS pass encoding all three 10-second windows per 30-second preview (3× acoustic context per track).

---

## Workbench UX & Automation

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
