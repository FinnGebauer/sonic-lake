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

---

## High-Priority Next Picks

- [ ] **Visual Theme & Identity Exploration** *(tracked in GitHub Issue #2)*
  - 4 distinct visual directions beyond standard dark Tailwind: **Hi-Fi Listening Bar (Warm Analog Vinyl)**, **Indie Record Store Zine (Swiss Editorial / Paper)**, **Nocturnal Observatory (Deep Space Cartography)**, and **Nordic Audio Hardware (Studio Console)** — powered by CSS custom properties for an optional live theme switcher.
- [ ] **Optional Full-30s Multi-Window CLAP Re-Pass (`--full-30s --reset`)**
  - Overnight M1 MPS pass encoding all three 10-second windows per 30-second preview (3× acoustic context per track).
- [ ] **Bandcamp Direct Label RSS Feed Extension**
  - Supplement Spotify Label Radar with Bandcamp-exclusive underground drops (splits, tapes, small-run indie releases not on Spotify).
- [ ] **One-Click "Add Concert to Google Calendar"**
  - Optional button when marking a show `🎟️ Ticket` to create the calendar hold directly on `Finn's calendar`.
- [ ] **Expand Live Tour Alerting to Additional Cities (e.g. Berlin / Aarhus / Malmö)**
  - Add optional city tabs alongside Copenhagen when traveling.

---

## Personalized Cockpit & Discovery Tuning Ideas

- [ ] **Auto-Clean `Need to listen` via ListenBrainz Graduation**
  - Flag (or 1-click remove) any album sitting in `Need to listen` once you've played `>= 60%` of its tracks on ListenBrainz, keeping your backlog playlist lean automatically.
- [ ] **Steering & Fine-Tuning Discovery (`More Like This` + Positive Rocchio + Pop Floor)**
  - Feed `sent_to_spotify` / high-play kept albums as a positive Rocchio pull, add a 1-click **`More like this`** seed action on Discover cards, and add an optional **Min Popularity / Language** control to dial deep-cut weirdness up or down.
- [ ] **`Best of 2027` → MusicDB Google Sheet Bridge**
  - 1-click **"Send to MusicDB"** button in the Spotify Cockpit to push full-album favorites straight into your MusicDB Google Sheet with year, label, tracks, country, and Spotify popularity pre-filled.
- [ ] **Post-Gig Rating → Auto-Update Live Wishlist**
  - After a booked show in **My Concert Calendar** passes, prompt a quick `1–10` concert rating and automatically mark the artist **Seen Live ✓** in your Live Wishlist.
- [ ] **Smart Release-Month vs. Current-Month Routing on New Releases**
  - Clarify/customize the quick-add button in **New Releases** (currently always appends to today's active monthly playlist, e.g. `November & Rest 2026`): show the exact playlist name on the button (`+ Jan 27`) and optionally let older-month drops route to **Current Month** (more likely to spin), **Release Month** (strict chronological archive), or **`Need to listen`**.
