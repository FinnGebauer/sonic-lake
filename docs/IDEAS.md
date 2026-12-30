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
  - Added 1-click **`RYM`** release-search links across Crate Digger, Sonic Universe, and Scenealogy, unlocked `+ Crate` for *any* album in Scenealogy (heard or unheard), and wired `+` / `Push to Need to listen` to append full albums (duplicate-safe) straight into your existing Spotify playlist.
- [x] **Indie Label New-Release Radar + Copenhagen Live Tour Alerting** *(v1.3)*
  - Built `pipelines/crawl_label_radar.py` watching your top 28 non-major MusicDB indie labels (*Big Scary Monsters, Domino, Sub Pop, Run For Cover, Dead Oceans, 4AD, Saddle Creek, Matador, Deathwish, Topshelf, Rough Trade, Jagjaguwar, Partisan, City Slang, Bella Union, Counter Intuitive, etc.*) over a rolling 180-day 2026–2027 window, verifying Spotify's actual `label` field via `/v1/albums`, cross-checking `is_unheard` & `artist_plays`, and attaching Deezer 30s previews (`123` verified drops, `93` unheard, `36` from artists you already listen to).
  - Built `pipelines/crawl_copenhagen_tours.py` matching upcoming Copenhagen bills against your Live Wishlist, MusicDB Favorites, 12y ListenBrainz history, and top Crate Digger unheard recs with zero-false-positive bill-segment parsing.
- [x] **48-Venue Copenhagen Concert Finder (`koncerterkbh.dk`) + Show RSVPs + Google Calendar Conflicts + 5-Tab UI Redesign + Friday/Sunday Automations** *(v1.4)*
  - Upgraded `pipelines/crawl_copenhagen_tours.py` to pull `1,371` upcoming concerts across `47–48` Copenhagen venues via `koncerterkbh.dk/ajax/get` + VEGA Payload API supplement, adding tribute/deceased-act filtering (`73` clean taste matches including support acts!).
  - Added `pipelines/sync_gcalendar.py` syncing Personal + Family Google Calendars (`data/bronze/raw_gcal_events.parquet`) so every concert card automatically flags **`On Calendar`** (e.g. *Wishy*, *Rigmor*, *Editors*), **`Calendar Conflict`** (e.g. travel/vacation/birthdays), **`Evening Free`**, and **Same-Night Venue Clashes**.
  - Added persistent concert RSVP statuses (`Ticket`, `Interested`, `Can't Go`, `Hide`) in `data/user_state.sqlite` (`POST /api/concerts/rsvp` + JSON backup).
  - Cleaned up the UI from 3 crowded tabs into **5 focused views**: **`Discover`** · **`Galaxy`** · **`Concerts`** · **`Scenealogy`** · **`Lab`**.
  - Scheduled **Friday 10:00 CPH Label Radar** and expanded **Sunday 09:00 CPH** automation to refresh Forgotten Obsessions, Copenhagen Concerts, and Google Calendar conflicts together.
- [x] **My Concert Calendar + Tighter 4-Tab Nav + Parser/Birthday Fixes** *(v1.5)*
  - Split **Concerts** into **`My Concert Calendar`** (shows marked `Ticket` or auto-detected on Google Calendar move cleanly here with days-away countdowns, month summary strip, and optional `⭐ Interested` tentative overlay) vs **`Show Radar`** (un-ticketed discovery inbox).
  - Removed `&`/`and` bill splitting & Preparty/Afterparty DJ noise + extra tribute patterns (`Madsen & Hansen`, `Lakes & Fires`, `Rumours of Fleetwood Mac`, `Preparty: Talons` eliminated).
  - Reclassified all-day birthdays & public holidays (e.g. `Geburtstag Patrick`, `Grundlovsdag`) as quiet FYI notes instead of blocking red calendar conflicts.
  - Trimmed main nav to 4 high-utility tabs (**`Discover` · `Galaxy` · `Concerts` · `Lab`**), retiring Scenealogy from the main UI while keeping Scene Graph PPR + Studio Producers powering Crate Digger under the hood.
- [x] **Full-Album Spotify Music Cockpit + Complete New Releases + Smart Rediscovery** *(v2.0)*
  - Built **Spotify Album Cockpit** drawer (`SpotifyCockpitDrawer.jsx` + `⌘K` Quick Add): live Spotify playlist router pinning **Current Month** (with 1-click `+ Create Januar 2027` / `+ Create Best of 2027`), **`Need to listen`**, and **`Best of <year>`**; instant Spotify album search to drop whole albums straight into any playlist; and an **Album-Grouped Playlist Manager** to inspect playlists by full album, **promote whole albums to `Best of <year>`**, or **remove all tracks of an album in 1 click**.
  - Upgraded **New Releases Radar** (`crawl_label_radar.py`) to sweep both your **top 160 active favorite artists** (with local `artist_spotify_ids.json` cache) AND **top 28 indie labels** (`145` verified studio drops, `106` unheard) with a 1-click **`+ Month`** button right on every drop card.
  - Replaced Scenealogy with **Smart Rediscovery** (`GET /api/rediscovery`) inside **Lab**: **Current Mood Revisits** (512-D CLAP nearest dormant favorites to your last-90d spins) + **Missed by Favorite Artists** (strictly unheard LPs by 40+ play artists).

- [x] **Hi-Fi Analog Vinyl UI Overhaul + Sidebar Spotify Rail + Compact Listening Desk + Mon–Sun Concert Calendar** *(v2.1 — GitHub Issue #2)*
  - Replaced default dark Tailwind slate/indigo with tokenized **Hi-Fi Listening Bar (Warm Analog Vinyl)** design system, promoted live Spotify playlists into a persistent left sidebar rail with a full-workspace Album-Grouped `PlaylistView`, rebuilt **Discover** into a clean sleeve **Record Bin** + zero-scroll **Listening Desk**, added a true **Mon–Sun visual Concert Calendar** + Day Broadsheet, upgraded album covers to full `640×640` / `1000×1000` HD, fixed Galaxy off-map neighbor warps, and defaulted Galaxy `Session` rays to OFF.
- [x] **Positive Rocchio Pull + `More Like This` + Min Pop Floor + Live/Re-Release Scrub** *(v2.1.5)*
  - Wired `sent_to_spotify` / `queued` saves into a recency-weighted 512-D CLAP positive Rocchio pull, added 1-click **`✦ More like this`** seed steering on the Listening Desk, added a **Min Pop** floor slider, rewrote recommendation explanations in plain English, and added shared non-studio/re-release/archival-copyright filtering across Crate, New Releases, and Missed by Favs (`pipelines/album_filters.py`).
- [x] **Live ListenBrainz Graduation on Spotify Playlists** *(v2.2)*
  - Cross-checks every album in `PlaylistView` against DuckDB history + live last-500 ListenBrainz scrobbles (`Spun 1×`, `Spun 3×`, `All / Unspun / Spun` filter, optional sweep when reviewing `Spun`).
- [x] **Bandcamp Integration (`bandcamp.com/kolden` + Indie Label Drops + Curated Tag Wildcards + `BC` Links)** *(v2.2)*
  - Syncs Finn's public Bandcamp collection (auto-marked `heard`) and wishlist (`On Bandcamp Wishlist` badge) via `pipelines/sync_bandcamp.py`, folds 16 watched indie label Bandcamp pages into **New Releases**, feeds curated Bandcamp underground tags (`screamo`, `math-rock`, `shoegaze`, `post-punk`, `slowcore`, `copenhagen`, etc.) into the **Wildcards** pool, and adds compact `BC` links alongside `RYM`.
- [x] **Speed + Closed-Loop Intelligence + UI Polish Pass** *(v2.3)*
  - Added Spotify `snapshot_id`-keyed SQLite playlist caching (`spotify_playlist_cache`) for `<15ms` playlist loads and album-first counts (`56 alb`) in the Sidebar Rail & Cockpit Drawer, plus `mtime`-aware hot-reload for `get_towers()`.
  - Added on-demand live Deezer album preview & cover backfill (`deezer_preview_cache`) unlocking 30-second auditioning inside `PlaylistView` (Grid, 3D Cover Flow, List), `Lab` (*Missed by Favs* & *Forgotten Obsessions*), and uncached *New Releases*.
  - Upgraded 512-D CLAP Rocchio feedback (`ml/ranker.py` + `album_outcomes`) from pre-listen curiosity saves to **outcome-weighted post-listen steering** (`MusicDB` 1.8× > `Best Of` 1.6× > `Spun 2×+` 1.4× > `Spun 1×` 1.0× > `Saved/Queued` 0.55×, plus `-0.45×` soft negative for early `<25%` playlist bounces).
  - Built 1-click **`+ MusicDB`** staging bridge (`POST /api/musicdb/stage` + clipboard TSV + `data/musicdb_pending.json` + `pipelines/push_musicdb_staged.py` + `MDB✓` badges), 1-click **`+ Google Cal` / `.ics`** export on ticketed shows, and a **Post-Gig `Seen Live ✓` Check-In** (`POST /api/concerts/log-attended`) that immediately updates Live Wishlist.
  - Polished UI across all views: Concerts desktop split-pane Mon–Sun Calendar + sticky Day Broadsheet + mode-switch date snapping + clickable Live Wishlist rows; unified `Space`/`P` auditioning & context-aware audio footer; release-month archive routing in New Releases; clean unobstructed album sleeves + List badge parity; Lab Top-10 Forgotten Obsessions divider + honest 2014–2026 timeline gap years + tightened live/concert/b-side studio filters; and Galaxy Thayer HUD clearance + Nebulae top-layer rendering.

---

## High-Priority Next Picks

- [ ] **Optional Full-30s Multi-Window CLAP Re-Pass (`--full-30s --reset`)**
  - Overnight M1 MPS pass encoding all three 10-second windows per 30-second preview (3× acoustic context per track + opening/closing track arc vectors for `Forgotten Obsessions` sequencing).
- [ ] **Expand Live Tour Alerting to Additional Cities (e.g. Berlin / Aarhus / Malmö)**
  - Add optional city tabs alongside Copenhagen when traveling.
- [x] **Split `backend/app/main.py` into Modular FastAPI Routers**
  - Decomposed `main.py` into `routers/{discover,galaxy,concerts,spotify,vault}.py` for faster iteration and cleaner testability.

---

## Owned Music & Local Vault (FLAC / MP3 / CDs — Spotify Independence)

Bringing Finn's actual owned music (CD rips + Bandcamp downloads) into Sonic Lake as a first-class, local-first citizen.

### Phase 1 — Clean Vault, Auto-Drop Watcher & Ownership Ledger (Shipped!)
- [x] **Dedicated Owned Music Vault + Zero-Friction Auto-Drop Pipeline (`pipelines/import_vault_inbox.py`, `pipelines/ingest_vault.py`, `scripts/install_vault_watcher.py`)**
  - Clean, app-agnostic folder layout (`~/Music/Vault/Library/<Album Artist>/<Year> - <Album>/`) decoupled from Apple Music's `Media.localized`.
  - Automatically unzips Bandcamp ZIPs or CD rips (`XLD 20261212`), downsamples hi-res `>16-bit / >48 kHz` FLACs to **16-bit / 44.1 kHz FLAC (level 8)** via `ffmpeg` + `libsoxr` (`precision=28`, triangular dither) preserving all tags & embedded cover art, and verifies every FLAC with `flac -t`.
  - Installed native macOS **`launchd` `WatchPaths`** agent (`com.soniclake.vault-inbox`) watching `~/Music/Vault/_inbox` with settle-detection, automatic cleanup, Vault Parquet re-indexing (`raw_local_library_albums.parquet` / `raw_local_library_tracks.parquet` with NFKD parity), and macOS notifications.
- [x] **Owned Vault Workspace + Lossless Full-Album Local Player (`backend/app/routers/vault.py`, `frontend/src/components/VaultView.jsx`)**
  - Dedicated **`Owned Vault`** tab in the Sidebar Rail with **3D Cover Flow & List** views, `FLAC 16/44.1` / `MP3` format badges, interactive full tracklist, **`Spin Random`** shelf roulette, and inline **Art & PDF Booklet Viewer** (jacket scans + embedded PDFs).
  - HTTP `206 Partial Content` byte-range streaming (`/api/vault/stream/{track_id}`) with next-track preloading, full-album auto-advance, scrubber, on-demand embedded cover art extraction (`/api/vault/art/{id}`), and **direct ListenBrainz scrobbling** (`playing_now` + completed `single` listens).
- [x] **"If I Quit Spotify Tomorrow" Ownership Audit & Starfield `Owned` Lens (`ObservatoryView.jsx`, `SonicUniverse.jsx`)**
  - Warm-gold **`Owned`** filter & golden star rings in `Observatory → Starfield` (clicking Play on an owned star streams the full lossless record straight from the Vault).
  - New **`Observatory → Ownership Audit`** lens showing coverage scores (`Vault % Lossless`, `Evergreen Classics`, `All-Time Top 100`, `MusicDB Favorites`), **Rip CD / Buy Next** radar with Bandcamp & Discogs links, **NYP-filtered Bandcamp "Bought, Not Downloaded"** diff, and **MP3s Awaiting FLAC/CD Upgrade** list.

### Phase 2 — Native macOS App, Engineering Foundation & Gapless Player (Shipped!)
- [x] **Engineering Foundation (`config.py`, `logging_config.py`, `schemas.py`, `routers/system.py`, `tests/test_api.py`, CI)**
  - Immutable `Settings` (`env > config.toml > defaults`), parameterized DuckDB `read_parquet(?)`, rotating logs + warning ring buffer + `/api/system/status`, 54 Pydantic v2 OpenAPI response schemas, 18 automated unit + hermetic HTTP integration tests (`206` streaming & `403` path-traversal security), and Ruff/Pytest/TypeScript/Vite CI gates.
- [x] **Native macOS Desktop App (`src-tauri/`, Tauri v2 + Rust)**
  - ~12 MB arm64 `~/Applications/Sonic Lake.app` with instant dark vinyl boot splash, Rust FastAPI lifecycle supervisor (`⌘Q` clean `SIGTERM`), native macOS menu bar (`Sonic Lake`, `Edit`, `View`, `Vault`, `Window`), and drag-and-drop Vault import straight into `~/Music/Vault/_inbox/`.
- [x] **Typed Frontend, Dual-Deck Gapless Audio Player & System Health Drawer**
  - OpenAPI-to-TypeScript codegen (`scripts/export_openapi.py` → `frontend/src/types/api.generated.ts`), dual-deck gapless `useAudioPlayer.ts` with macOS Control Center `seekto`/position state, persistent resume-on-launch & volume memory, and in-app `SystemHealthDrawer.tsx`.

### Phase 2.5 — Desktop "Nice & Fancy" Polish (Next, Before Mobile)
- [ ] **Up Next Full-Album Queue:** Queue whole owned albums behind the current record (album-only listening flow, reorder/clear in the tracklist popover).
- [ ] **Native macOS Translucent Overlay Titlebar & Frameless Window Chrome:** Sleek macOS `titleBarStyle: "Overlay"` with traffic-light clearance and native vibrancy.
- [ ] **In-App Vault Import Progress & Tag/Cover Fixer:** Live drop-zone overlay when dragging ZIPs/folders over the window, live import/rescan toast feedback, and 1-click cover art / metadata cleanup without leaving the app.
- [ ] **Keyboard-First Player & Mini-Player / Menu Bar Controls:** Global/in-app shortcuts (`←/→` seek, `⇧←/⇧→` prev/next track, `M` mute, `Q` queue) + optional macOS menu bar now-playing status.
- [ ] **Album-Mode ReplayGain & Owned-Only Rediscovery Modes:** Compute `REPLAYGAIN_ALBUM_GAIN` on import, provenance badges (`CD Rip` vs `Bandcamp FLAC` vs `Vinyl DL`), and an **Owned-Only `Forgotten Obsessions`** shelf mode.

### Phase 3 — Mobile Escape Hatch (After Desktop Polish)
- [ ] **OpenSubsonic Router (or Navidrome) + Tailscale:** Stream `~/Music/Vault/Library` losslessly (or Opus-transcoded on cellular) to native iOS players (*Amperfy* / *Arpeggi*) over Tailscale with zero port forwarding and offline album caching.
- [ ] **Trip / Flight Pack Exporter:** 1-click `ffmpeg` transcode of selected full albums to transparent Opus/AAC or FLAC for DAP/phone/SD card.

### Phase 4 — Full-Track Neural Audio ML & Preservation
- [ ] **Full-Album Sliding-Window CLAP (M1 MPS)**
  - Run CLAP across complete local tracks (eliminating 30s Deezer preview bias) to unlock **Album Arc Fingerprints** (sonic energy ribbons under Cover Flow sleeves), **Outro → Intro seamless full-album sequencing**, and **text-to-owned-shelf vibe search** down to exact tracks/timestamps.
- [ ] **Mastering Lab & Vault Integrity Health**
  - Compute true EBU R128 loudness (`LUFS`), Dynamic Range (`DR` meter), and FFT high-frequency cutoff checks (fake-FLAC detector), plus periodic `flac -t` MD5 sweeps and external-drive/NAS 3-2-1 backup freshness warnings.
