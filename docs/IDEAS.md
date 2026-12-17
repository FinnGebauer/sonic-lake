# Sonic Lake — Future Roadmap & Idea Board

Tracked ideas for future iterations after v0.4 (Phases 1–4 complete).

---

## High-Priority Next Picks (User-Flagged)

- [x] **Interactive Visual Scene Genealogy Graph (Force-Directed Canvas)** *(Shipped in v0.5!)*
  - Interactive 60fps force-directed canvas in `SceneLab.jsx` (Artist / Scene Peer / Band Member / Indie Label / 12y Session Flow nodes; click any artist to recenter & expand).
- [x] **Constellation Connection Rays & Star Search on Sonic Universe** *(Shipped in v0.5!)*
  - Toggleable 512-D CLAP (solid indigo), Scene Graph (dashed emerald), and Session Item2Vec (dotted amber) rays + live star search & hop-to-neighbor inspector.
- [x] **Active Negative Feedback from `dismissed` Records (Rocchio Subtraction + Bridge Dampening)** *(Shipped in v0.5!)*
  - `ml/ranker.py` immediately subtracts the mean CLAP vector of dismissed albums ($\text{sim}_{\text{pos}} - 0.35\,\text{sim}_{\text{dismissed}}$) and dampens Scene Graph bridges whose neighbors you dismiss.
  - *Future upgrade:* Supervised LightGBM meta-ranker once ~50–100 triage actions accumulate.
- [ ] **Filter Disbanded Bands & Deceased Artists Out of Live Concert Wishlist**
  - Enrich top `mart_concerts_crossover` artists with MusicBrainz `life-span.ended` (`true`/`false`) and `life-span.end` dates.
  - Add an **"Active / Touring Only"** toggle on the Live Concert Wishlist so disbanded acts (*mewithoutYou, BROCKHAMPTON, Dogleg*) or deceased artists (*Elliott Smith*) don't crowd out bands you can actually go see live!
- [x] **2027+ Year Rollover (Dynamic Year Ceiling)** *(Shipped in v0.5!)*
  - `crawl_scene_graph.py` now uses `datetime.date.today().year` dynamically. *(Remaining when Jan 2027 hits: add your `Best of 2027` Spotify playlist ID to `musicdb.py`.)*

---

## ML & Audio Intelligence

- [ ] **Encode the Full 2,911-Album Preview Cache (`make clap`)**
  - Expand CLAP 512-D coverage from the prioritized 700 albums to all ~1,587 guaranteed-unheard albums + full MusicDB archive (~15 min one-time pass on M1 MPS).
- [ ] **DJ-Style Track Flow Sequencing for Exported Spotify Crates**
  - Order exported playlist tracks by solving a shortest smooth path in 512-D CLAP space (calm opener → tension build → peak catharsis → cooldown).
- [ ] **Lyric / Crowd Mood Text Fusion**
  - Combine Last.fm / RateYourMusic-style mood descriptors alongside CLAP so subtle emotional nuances (*melancholic nostalgic emo* vs. *furious hardcore*) separate even more cleanly.

---

## Underground Knowledge Graph & Scene Hunting

- [ ] **Release-Level Producer & Recording-Engineer Crawler**
  - Crawl MusicBrainz release credits for studio producers & engineers (*Jack Shirley, Will Yip, Kurt Ballou, Steve Albini, Matt Bayles*) as high-signal Scene Graph hubs.
- [ ] **Bandcamp / Underground Label Release Radar**
  - Watch RSS/feed drops from top MusicDB indie labels (*Dog Knights, Iodine, Deathwish, Big Scary Monsters, Run For Cover, Saddle Creek*).
- [ ] **Tower E: ListenBrainz "Taste Twins" (`similar-users`)**
  - Once ListenBrainz finishes its weekly similarity computation for `Yndi_`, ingest `similar-users` into DuckDB for pure human-to-human underground collaborative filtering.
- [ ] **Live Tour Alerting (Live Wishlist × Local Venues)**
  - Match active/touring artists from your Live Wishlist + MusicDB Favorites against Bandsintown / Songkick events in your city.

---

## Personal Automation & Workbench Polish

- [ ] **Automated Sunday "Sonic Briefing" (`/schedule`)**
  - Weekly job: incremental ListenBrainz sync → `make dbt` → report unlogged heavy-rotation albums → auto-refresh one rotating **"Sonic Lake Weekly Unheard"** Spotify playlist.
- [ ] **One-Click "Push Staged → MusicDB Google Sheet"**
  - Wire `app_state.user_triage` (`status='staged_musicdb'`) directly into `musicdb.py add` so newly discovered albums can be logged to your sheet in one click.
- [ ] **Listening "Time Machine" Slider (2014 → 2027)**
  - Scrub year-by-year on the 2D UMAP Sonic Universe to watch your listening centroid drift over time, with concert pins lighting up the year you saw each band live.
- [ ] **`make publish` Shortcut**
  - Single target (`make dbt && make export-static && git commit && git push`) to refresh `https://finngebauer.github.io/sonic-lake/` anytime.
