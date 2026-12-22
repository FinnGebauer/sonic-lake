# Sonic Lake — Future Roadmap & Idea Board

Tracked ideas, architectural hardening items (including Issue #1 review), and UX upgrades.

---

## Shipped Highlights (v0.5 – v1.0)

- [x] **Interactive Visual Scene Genealogy Graph (Force-Directed Canvas)** *(v0.5)*
- [x] **Constellation Connection Rays & Star Search on Sonic Universe** *(v0.5)*
- [x] **Active Negative Feedback from `dismissed` Records (Rocchio + Bridge Dampening)** *(v0.5)*
- [x] **2027+ Year Rollover (Dynamic Year Ceiling)** *(v0.5)*
- [x] **Cosmic Galaxy Theme for Sonic Universe** *(v0.6)*
- [x] **Unified Unicode Normalization + Sliding 90s Dedup + 36 dbt Tests** *(v0.6 — Issue #1)*
- [x] **Isolated Durable SQLite User State Store & Read-Only DuckDB API** *(v0.6 — Issue #1)*
- [x] **Full 3,344-Album CLAP 512-D Galaxy + Cosmic Time Machine + Starlight Audio Ripple** *(v0.7–v1.0)*
- [x] **Active / Touring Only Filter on Live Concert Wishlist** *(v0.7)*
- [x] **Auto-Rotating Full-Album "Forgotten Obsessions" Spotify Playlist + Sunday Smart Graduation** *(v0.8)*
- [x] **Graph-Independent Out-of-Bubble Candidate Pool + `2023–2024` Val Calibration + GitHub Actions CI** *(v1.0 — Issue #1)*
  - Crawled `772` global albums across 20 genres × 4 eras (`pipelines/crawl_out_of_bubble.py`), 96.5% orthogonal to the Scene Graph (`685` guaranteed unheard, `556` brand-new artists), embedded `527` new Out-of-Bubble albums with CLAP on M1 MPS (`3,344` total stars), added `Pool: All / Out-of-Bubble / Scene Graph` filter in `CrateDigger.jsx`, calibrated Overall & Cold-Start weights on `2023–2024` Val (beating every individual tower on both `2025–2026` untouched test slices!), and added `.github/workflows/ci.yml`.

- [x] **Playable Scenealogy Overhaul + Studio Producer/Engineer Crawler + Clean Global Out-of-Bubble** *(v1.1)*
- [x] **Tower E: ListenBrainz "Taste Twins" + RYM Links + Galaxy Stinker Scrubber + Scenealogy "Need to Listen"** *(v1.2)*
  - Fetched top 25 ListenBrainz `similar-users` for `Yndi_` (`pipelines/crawl_taste_twins.py`, `571` twin album signals -> `data/ml/tower_e_taste_twins.parquet`) and wired **Tower E** straight into `ml/ranker.py`.
  - Scrubbed `483` stock-music / studying / chillout / sampler stinkers (`Silent Star Music`, `Lachini Media`, `EXMGE Music`, `Ravens Tree`, `pop < 6`) from `mart_unheard_candidates` and `/api/universe` (`3,145` clean galaxy stars).
  - Added 1-click **`RYM`** release-search links across Crate Digger, Sonic Universe, and Scenealogy, unlocked `+ Crate` for *any* album in Scenealogy (heard or unheard), and added **`Need to Listen`** / **`Discovery Crate`** full-album Spotify presets in the Crate drawer.

---

## High-Priority Next Picks

- [ ] **Optional Full-30s Multi-Window CLAP Re-Pass (`--full-30s --reset`)**
  - Overnight M1 MPS pass encoding all three 10-second windows per 30-second preview (3× acoustic context per track).
- [ ] **Bandcamp / Underground Label Release Radar**
  - Watch RSS/feed drops from top MusicDB indie labels (*Dog Knights, Iodine, Deathwish, Big Scary Monsters, Run For Cover, Saddle Creek*).

---

## Underground Knowledge Graph & Automation

- [ ] **Release-Level Producer & Recording-Engineer Crawler**
  - Crawl MusicBrainz release credits for studio producers & engineers (*Jack Shirley, Will Yip, Kurt Ballou, Steve Albini, Matt Bayles*) as high-signal Scene Graph hubs.
- [ ] **Bandcamp / Underground Label Release Radar**
  - Watch RSS/feed drops from top MusicDB indie labels (*Dog Knights, Iodine, Deathwish, Big Scary Monsters, Run For Cover, Saddle Creek*).
- [ ] **Live Tour Alerting (Touring Wishlist × Copenhagen / Berlin)**
  - Match active/touring artists from your Live Wishlist + MusicDB Favorites against upcoming concerts in your city.
- [ ] **CI Workflow (`.github/workflows/ci.yml`) & `make publish` Shortcut**
  - Run `pytest tests/` on push and add a single `make publish` target to refresh `docs/index.html`.
