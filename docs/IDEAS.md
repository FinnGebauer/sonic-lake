# Sonic Lake — Future Roadmap & Idea Board

Tracked ideas for future iterations after v0.4 (Phases 1–4 complete).

---

## High-Priority Next Picks (User-Flagged)

- [ ] **Interactive Visual Scene Genealogy Graph (Force-Directed Canvas / D3)**
  - Replace the edge list in `SceneLab.jsx` with a clickable force-directed network graph (nodes colored by artist / band member / producer / indie label).
  - Clicking any node expands its 2-hop musical family tree visually and lets you preview or queue albums straight from the graph.
- [ ] **Active Negative Feedback from `dismissed` Records**
  - Currently `POST /api/triage` with `status="dismissed"` writes permanently to DuckDB `app_state.user_triage` and immediately hides those albums from all future recommendations and vibe searches.
  - **Next upgrade:** Use dismissed albums/artists as **explicit negative vectors** — e.g. Rocchio vector subtraction in CLAP 512-D space ($\mathbf{q}_{\text{taste}} = \mathbf{v}_{\text{pos}} - \beta\,\mathbf{v}_{\text{neg}}$), negative personalization dampening in Scene Graph PPR (automatically demoting noisy neighborhoods like *Paramore → Hoobastank/Yellowcard*), and negative labels for a supervised LightGBM Stage 2 meta-ranker once ~50–100 triage actions accumulate.
- [ ] **Filter Disbanded Bands & Deceased Artists Out of Live Concert Wishlist**
  - Enrich top `mart_concerts_crossover` artists with MusicBrainz `life-span.ended` (`true`/`false`) and `life-span.end` dates.
  - Add an **"Active / Touring Only"** toggle on the Live Concert Wishlist so disbanded acts (*mewithoutYou, BROCKHAMPTON, Dogleg*) or deceased artists (*Elliott Smith*) don't crowd out bands you can actually go see live!
- [ ] **2027+ Year Rollover Polish**
  - `ingest_listenbrainz.py --incremental`, `ingest_musicdb.py` (all numeric tabs `k.isdigit()`), and `mart_taste_drift` already roll over into 2027 automatically.
  - Make `crawl_scene_graph.py` use `datetime.date.today().year` dynamically instead of hardcoded `max_year=2026`, update temporal holdout eval windows (`<= 2025 → predict 2026–2027`), and add the `2027` Spotify playlist ID to `musicdb.py`.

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
