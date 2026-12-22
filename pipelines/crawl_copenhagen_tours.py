#!/usr/bin/env python3
"""Copenhagen Live Tour Alerter (Sonic Lake v1.3).

Fetches upcoming concerts directly from Copenhagen's open public indie venue
calendars (zero anti-bot circumvention, zero paid API keys):
  - VEGA (Store VEGA, Lille VEGA, Ideal Bar) — official Payload CMS JSON API
  - Loppen (Christiania) — public calendar HTML
  - Spillestedet Stengade — structured Google Calendar links in public HTML
  - ALICE cph — public English program HTML
  - Hotel Cecil — public Webflow calendar HTML
  - Pumpehuset — public RSS concert announcements feed
  - Rust — public WordPress event JSON API

Matches upcoming bills (including multi-artist support lineups) against:
  1. Your Live Wishlist (high-play artists you have NEVER seen live!)
  2. Your MusicDB Favorites & 12-year ListenBrainz history
  3. Top Unheard Recommendations from Sonic Lake's Crate Digger

Outputs:
  - `data/bronze/raw_copenhagen_events.parquet`  (all parsed upcoming CPH shows)
  - `data/bronze/raw_copenhagen_matches.parquet` (personalized taste-matched alerts)
"""

from __future__ import annotations

import datetime
import html
import re
import sys
import urllib.parse
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))

from text_norm import norm_text  # noqa: E402

console = Console()
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
EVENTS_OUT = ROOT / "data" / "bronze" / "raw_copenhagen_events.parquet"
MATCHES_OUT = ROOT / "data" / "bronze" / "raw_copenhagen_matches.parquet"
USER_AGENT = "SonicLake/1.3 (https://github.com/FinnGebauer/sonic-lake)"

MONTH_MAP = {
    "jan": 1, "januar": 1, "january": 1,
    "feb": 2, "februar": 2, "february": 2,
    "mar": 3, "marts": 3, "march": 3,
    "apr": 4, "april": 4,
    "maj": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oct": 10, "oktober": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# Common words / short band names that MUST match an entire bill segment (not a substring!)
STRICT_SEGMENT_ONLY = {
    "low", "air", "can", "yes", "sun", "ice", "new", "all", "one", "day", "two",
    "red", "blue", "dark", "live", "band", "club", "night", "show", "free",
    "open", "love", "home", "time", "life", "soul", "jazz", "rock", "folk",
    "punk", "pop", "dub", "fest", "extra", "special", "guest", "guests",
    "support", "presents", "release", "album", "tour", "europe", "summer",
    "winter", "spring", "autumn", "world", "music", "sound", "sounds", "house",
    "party", "dance", "choir", "trio", "quartet", "ensemble", "project",
    "collective", "orchestra", "solo", "acoustic", "electric", "black", "white",
    "green", "gold", "silver", "dream", "dreams", "ghost", "ghosts", "heart",
    "light", "lights", "water", "fire", "earth", "space", "stars", "moon",
    "night", "morning", "sunday", "monday", "friday", "saturday", "christmas",
    "juleshow", "koncert", "aften", "nat", "dag", "tid", "fri", "stor", "lille",
    "sort", "hvid", "lys", "ild", "hav", "skov", "jul", "ny", "mor", "far",
    "future", "past", "modern", "classic", "sweet", "wild", "young", "cold",
    "warm", "soft", "hard", "deep", "high", "slow", "fast", "pure", "true",
    "real", "good", "best", "first", "last", "next", "only", "just", "more",
    "still", "never", "always", "alone", "alive", "awake", "sorry", "happy",
    "angel", "angels", "devil", "heaven", "hell", "magic", "power", "blood",
    "money", "honey", "sugar", "candy", "flower", "flowers", "garden", "forest",
    "river", "ocean", "beach", "island", "mountain", "valley", "desert", "city",
    "street", "bridge", "tower", "castle", "palace", "church", "temple", "radio",
    "cinema", "theater", "theatre", "studio", "record", "records", "vinyl",
    "piano", "guitar", "drums", "voice", "voices", "songs", "story", "stories",
    "family", "friend", "friends", "people", "human", "woman", "women", "girls",
    "boys", "child", "children", "mother", "father", "sister", "brother", "king",
    "queen", "prince", "saint", "hero", "rebel", "stranger", "shadow", "shadows",
    "mirror", "window", "golden", "broken", "secret", "silent", "bitter",
    "heavy", "empty", "quiet", "strange", "sacred", "cosmic", "velvet", "crystal",
    "neon", "echo", "echoes", "pulse", "wave", "waves", "storm", "rain", "snow",
    "wind", "cloud", "clouds", "smoke", "flame", "spark", "bloom", "drift",
    "fade", "glow", "haze", "mist", "rush", "sway", "vibe", "zone", "void",
    "cult", "riot", "punk", "goth", "rave", "bass", "beat", "beats", "groove",
    "swing", "blues", "metal", "indie", "disco", "funk", "techno", "ambient",
    "noise", "drone", "roots", "karma", "lotus", "atlas", "nova", "luna",
    "solis", "aura", "aria", "iris", "maya", "cleo", "alma", "nora", "vera",
    "mira", "lana", "lila", "rosa", "stella", "flora", "fauna", "terra",
    "svin", "bisse", "guldimund",  # keep Danish words/short names safe unless exact
}

COUNTRY_TAG_RE = re.compile(r"\s*\((?:[A-Z]{2,3}(?:/[A-Z]{2,3})*)\)\s*")
TRAIL_COUNTRY_RE = re.compile(r"\s+(?:DK|UK|US|SE|NO|DE|FR|NL|BE|IE|IS|CA|AU|JP|IT|ES|PT|PL|CL|BR|MX|GH|ET|CD|EG|GE|HU|RE|PE|SD|JM|SCT)(?:/[A-Z]{2,3})*\b")


def clean_html_text(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def split_bill_segments(title: str, subtitle: str = "") -> list[str]:
    """Split a concert bill like 'GILLA BAND (IE) + MAKESHIFT ART BAR (UK)' into normalized artist segments."""
    raw = f"{title} + {subtitle}" if subtitle else title
    # Strip common event noise prefixes/suffixes
    cleaned = re.sub(
        r"\b(SOLD OUT|FÅ BILLETTER!?|EXTRA|EKSTRAKONCERT|EKSTRA|WAITING LIST|NEW DATE:?|"
        r"FREE ENTRY|ALBUM RELEASE|EP RELEASE|RELEASEKONCERT|PRESENTS:?|SPECIAL GUESTS?:?|"
        r"SUPPORT:?|AFTERPARTY:?|NATFEST:?|DJ:?|LIVE:?|ADVISORY|ÅBNINGSKONCERT:?)\b",
        " ",
        raw,
        flags=re.I,
    )
    cleaned = COUNTRY_TAG_RE.sub(" ", cleaned)
    cleaned = TRAIL_COUNTRY_RE.sub(" ", cleaned)
    parts = re.split(r"\s*(?:\+|//|/|&|\band\b|\bw/\b|\bwith\b|\bfeat\.?\b|\bft\.?\b|—|–|\||,|;|:)\s*", cleaned)
    segs: list[str] = []
    for p in parts:
        pn = norm_text(p)
        if pn and len(pn) >= 2:
            segs.append(pn)
    full = norm_text(cleaned)
    if full and full not in segs:
        segs.append(full)
    return segs


# -------------------- Venue Parsers --------------------


def fetch_vega(client: httpx.Client, today: datetime.date) -> list[dict]:
    """VEGA (Store VEGA, Lille VEGA, Ideal Bar) via official open Payload CMS API."""
    url = (
        f"https://payload.vega.dk/api/events?limit=250"
        f"&where[lastDate][greater_than_equal]={today.isoformat()}&sort=firstDate&depth=1"
    )
    r = client.get(url)
    r.raise_for_status()
    docs = (r.json() or {}).get("docs") or []
    events: list[dict] = []
    for doc in docs:
        if doc.get("expired"):
            continue
        title = (doc.get("title") or "").strip()
        if not title:
            continue
        subtitle = (doc.get("subtitle") or "").strip()
        venue_obj = doc.get("venue")
        venue = venue_obj.get("name") if isinstance(venue_obj, dict) else "VEGA"
        venue = venue or "VEGA"
        first_date = (doc.get("firstDate") or "")[:10]
        slug = doc.get("slug") or ""
        event_url = f"https://www.vega.dk/en/event/{slug}" if slug else "https://www.vega.dk/en/calendar"
        genre_obj = doc.get("genre")
        genre = genre_obj.get("name") if isinstance(genre_obj, dict) else ""
        events.append(
            {
                "venue": venue,
                "venue_group": "VEGA",
                "event_date": first_date,
                "title": title,
                "subtitle": subtitle,
                "genre": genre or "",
                "event_url": event_url,
                "ticket_url": event_url,
                "source": "vega_api",
            }
        )
    return events


def fetch_loppen(client: httpx.Client, today: datetime.date) -> list[dict]:
    """Loppen (Christiania) public concert calendar."""
    r = client.get("https://loppen.dk/kalender")
    r.raise_for_status()
    events: list[dict] = []
    blocks = re.split(r'<div class="event teaser ', r.text)[1:]
    for blk in blocks:
        blk = blk[:3500]
        dm = re.search(r'<div class="date">(.*?)</div>', blk, re.S)
        ev_date = ""
        if dm:
            dtxt = clean_html_text(dm.group(1)).lower()
            m = re.search(r"(\d{1,2})\.\s*([a-zæøå]+)\s*(\d{4})", dtxt)
            if m:
                day, mon_s, yr = int(m.group(1)), m.group(2), int(m.group(3))
                mon = MONTH_MAP.get(mon_s[:3])
                if mon:
                    ev_date = f"{yr:04d}-{mon:02d}-{day:02d}"
        if ev_date and ev_date < today.isoformat():
            continue
        um = re.search(r'<a href="(https://loppen\.dk/kalender/[^"]+)" class="event-link"', blk)
        ev_url = um.group(1) if um else "https://loppen.dk/kalender"
        tm = re.search(r'<a href="(https://[^"]*eventim[^"]*)"', blk)
        ticket_url = tm.group(1) if tm else ev_url

        h1 = [clean_html_text(x) for x in re.findall(r'<span class="header-1">(.*?)</span>', blk, re.S)]
        h2 = [clean_html_text(x) for x in re.findall(r'<span class="header-2">(.*?)</span>', blk, re.S)]
        h1 = [x for x in h1 if x]
        h2 = [x for x in h2 if x]
        if not h1 and not h2:
            continue
        title = " + ".join(h1) if h1 else " + ".join(h2)
        subtitle = " + ".join(h2) if (h1 and h2) else ""
        events.append(
            {
                "venue": "Loppen",
                "venue_group": "Loppen",
                "event_date": ev_date,
                "title": title,
                "subtitle": subtitle,
                "genre": "",
                "event_url": ev_url,
                "ticket_url": ticket_url,
                "source": "loppen_html",
            }
        )
    return events


def fetch_stengade(client: httpx.Client, today: datetime.date) -> list[dict]:
    """Spillestedet Stengade (Nørrebro) via structured Google Calendar links embedded on homepage."""
    r = client.get("https://www.stengade.dk/")
    r.raise_for_status()
    events: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for m in re.finditer(r'https?://(?:www\.)?google\.com/calendar/event\?([^"\']+)', r.text):
        qs = urllib.parse.parse_qs(html.unescape(m.group(1)))
        title = (qs.get("text") or [""])[0].strip()
        dates = (qs.get("dates") or [""])[0].strip()
        if not title or len(dates) < 8:
            continue
        ev_date = f"{dates[0:4]}-{dates[4:6]}-{dates[6:8]}"
        if ev_date < today.isoformat():
            continue
        k = (ev_date, title.lower())
        if k in seen:
            continue
        seen.add(k)
        # Try to locate nearest Stengade concert link just before the gcal link
        window = r.text[max(0, m.start() - 1200) : m.start()]
        lm = re.findall(r'href="(/(?:concerts|events)/[^"]+)"', window)
        ev_url = f"https://www.stengade.dk{lm[-1]}" if lm else "https://www.stengade.dk/"
        events.append(
            {
                "venue": "Stengade",
                "venue_group": "Stengade",
                "event_date": ev_date,
                "title": title,
                "subtitle": "",
                "genre": "",
                "event_url": ev_url,
                "ticket_url": ev_url,
                "source": "stengade_gcal",
            }
        )
    return events


def fetch_alice(client: httpx.Client, today: datetime.date) -> list[dict]:
    """ALICE cph (Nørrebro) public English calendar."""
    r = client.get("https://alicecph.com/en/")
    r.raise_for_status()
    events: list[dict] = []
    seen_urls: set[str] = set()
    for m in re.finditer(r'href="(https://alicecph\.com/en/event/[^"]+)"[^>]*>(.*?)</a>', r.text, re.S):
        url = m.group(1)
        if url in seen_urls:
            continue
        inner = m.group(2)
        txt = clean_html_text(inner)
        dm = re.search(r"_(\d{2})\.(\d{2})\.(\d{2})", txt)
        if not dm:
            continue
        ev_date = f"20{dm.group(3)}-{dm.group(2)}-{dm.group(1)}"
        if ev_date < today.isoformat():
            continue
        # Extract the title after the date token (and optional '· Advisory' or date range)
        after = txt[dm.end() :].strip()
        after = re.sub(r"^[–-]\s*\d{2}\.\d{2}\.\d{2}\s*", "", after)
        after = re.sub(r"^·\s*Advisory\s*", "", after, flags=re.I)
        # Try extracting heading tag directly from inner HTML for crispest title!
        hm = re.search(r"<h[1-4][^>]*>(.*?)</h[1-4]>", inner, re.S)
        if hm:
            title = clean_html_text(hm.group(1))
        else:
            # Fallback: split before the blurb (usually after country code like 'DK', 'UK/IT', 'CL')
            cm = re.search(r"\b[A-Z]{2,3}(?:/[A-Z]{2,3})*\b", after)
            title = after[: cm.start()].strip() if cm and cm.start() > 2 else after[:90].strip()
        if not title:
            continue
        seen_urls.add(url)
        events.append(
            {
                "venue": "ALICE cph",
                "venue_group": "ALICE cph",
                "event_date": ev_date,
                "title": title,
                "subtitle": "",
                "genre": "",
                "event_url": url,
                "ticket_url": url,
                "source": "alice_html",
            }
        )
    return events


def fetch_hotel_cecil(client: httpx.Client, today: datetime.date) -> list[dict]:
    """Hotel Cecil (Indre By) public Webflow calendar."""
    r = client.get("https://hotelcecil.dk/")
    r.raise_for_status()
    events: list[dict] = []
    seen: set[tuple[str, str]] = set()
    blocks = re.split(r'class="forside-kalender-item w-dyn-item"', r.text)[1:]
    for blk in blocks:
        blk = blk[:3000]
        dm = re.search(r'class="event-tag-dato">(\d{2})\.(\d{2})\.(\d{4})</p>', blk)
        if not dm:
            continue
        ev_date = f"{dm.group(3)}-{dm.group(2)}-{dm.group(1)}"
        if ev_date < today.isoformat():
            continue
        nm = re.search(r'fs-cmsfilter-field="name"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not nm:
            continue
        href, title = nm.group(1), clean_html_text(nm.group(2))
        if not title:
            continue
        sm = re.search(r'fs-cmsfilter-field="title"[^>]*>(.*?)</a>', blk, re.S)
        subtitle = clean_html_text(sm.group(1)) if sm else ""
        tm = re.search(r'href="(https?://[^"]*billet[^"]*)"', blk, re.I)
        ev_url = f"https://hotelcecil.dk{href}" if href.startswith("/") else href
        ticket_url = tm.group(1) if tm else ev_url
        k = (ev_date, title.lower())
        if k in seen:
            continue
        seen.add(k)
        events.append(
            {
                "venue": "Hotel Cecil",
                "venue_group": "Hotel Cecil",
                "event_date": ev_date,
                "title": title,
                "subtitle": subtitle,
                "genre": "",
                "event_url": ev_url,
                "ticket_url": ticket_url,
                "source": "hotel_cecil_html",
            }
        )
    return events


def fetch_pumpehuset(client: httpx.Client, today: datetime.date) -> list[dict]:
    """Pumpehuset (Vesterbro) recently announced shows via public RSS feed."""
    r = client.get("https://pumpehuset.dk/koncerter/feed/")
    r.raise_for_status()
    events: list[dict] = []
    for item in re.findall(r"<item>(.*?)</item>", r.text, re.S):
        tm = re.search(r"<title>(.*?)</title>", item, re.S)
        lm = re.search(r"<link>(.*?)</link>", item, re.S)
        if not tm or not lm:
            continue
        title = clean_html_text(tm.group(1))
        link = clean_html_text(lm.group(1))
        if not title:
            continue
        events.append(
            {
                "venue": "Pumpehuset",
                "venue_group": "Pumpehuset",
                "event_date": "",  # RSS pubDate is announcement date; UI displays 'See venue'
                "title": title,
                "subtitle": "Recently announced",
                "genre": "",
                "event_url": link,
                "ticket_url": link,
                "source": "pumpehuset_rss",
            }
        )
    return events


def fetch_rust(client: httpx.Client, today: datetime.date) -> list[dict]:
    """Rust (Nørrebro) recent events via WordPress JSON API."""
    r = client.get("https://rust.dk/wp-json/wp/v2/event", params={"per_page": 40})
    r.raise_for_status()
    cutoff = (today - datetime.timedelta(days=90)).isoformat()
    events: list[dict] = []
    for item in r.json() or []:
        pub = (item.get("date") or "")[:10]
        if pub and pub < cutoff:
            continue
        title = clean_html_text((item.get("title") or {}).get("rendered") or "")
        link = item.get("link") or "https://rust.dk/"
        if not title:
            continue
        events.append(
            {
                "venue": "Rust",
                "venue_group": "Rust",
                "event_date": "",
                "title": title,
                "subtitle": "Recently listed",
                "genre": "",
                "event_url": link,
                "ticket_url": link,
                "source": "rust_wp",
            }
        )
    return events


# -------------------- Artist Matching --------------------


def load_taste_artists() -> list[dict]:
    """Load user's touring wishlist, MusicDB favorites, 12y ListenBrainz artists, and top unheard recs."""
    if not DB_PATH.exists():
        return []
    con = duckdb.connect(str(DB_PATH), read_only=True)

    lifespan_ended: set[str] = set()
    ls_pq = ROOT / "data" / "bronze" / "raw_artist_lifespans.parquet"
    if ls_pq.exists():
        for an, ended in con.execute(f"SELECT artist_norm, ended FROM read_parquet('{ls_pq}')").fetchall():
            if ended and an:
                lifespan_ended.add(an)

    artists: dict[str, dict] = {}
    # 1. All heard / MusicDB artists from mart_concerts_crossover
    rows = con.execute(
        """
        SELECT artist_norm, artist, COALESCE(total_plays, 0), COALESCE(musicdb_albums, 0),
               COALESCE(musicdb_favorites, 0), COALESCE(seen_live, FALSE), COALESCE(times_seen_live, 0)
        FROM main_gold.mart_concerts_crossover
        WHERE COALESCE(total_plays, 0) >= 8 OR COALESCE(musicdb_albums, 0) >= 1
        ORDER BY total_plays DESC
        """
    ).fetchall()
    for anorm, name, plays, mdb_alb, mdb_fav, seen_live, times_seen in rows:
        if not anorm or len(anorm) < 2:
            continue
        plays, mdb_alb, mdb_fav, times_seen = int(plays), int(mdb_alb), int(mdb_fav), int(times_seen)
        seen_live = bool(seen_live)
        if not seen_live and (plays >= 40 or mdb_fav >= 1):
            tier, prio = "wishlist", 1
        elif mdb_fav >= 1 or mdb_alb >= 2 or plays >= 100:
            tier, prio = "favorite", 2
        elif not seen_live and plays >= 15:
            tier, prio = "wishlist", 2
        else:
            tier, prio = "heard", 3
        artists[anorm] = {
            "artist_norm": anorm,
            "artist": name,
            "plays": plays,
            "musicdb_albums": mdb_alb,
            "musicdb_favs": mdb_fav,
            "seen_live": seen_live,
            "times_seen_live": times_seen,
            "ended": anorm in lifespan_ended,
            "match_tier": tier,
            "priority": prio,
            "is_unheard_rec": False,
        }

    # 2. Top unheard recommendations from Sonic Lake Crate Digger (PPR / ML candidates)
    rec_rows = con.execute(
        """
        SELECT artist_norm, ANY_VALUE(artist) AS artist, MAX(COALESCE(graph_score, 0)) AS gscore
        FROM main_gold.mart_unheard_candidates
        WHERE artist_norm IS NOT NULL AND LENGTH(artist_norm) >= 4
        GROUP BY artist_norm
        ORDER BY gscore DESC
        LIMIT 400
        """
    ).fetchall()
    for anorm, name, _ppr in rec_rows:
        if anorm in artists or not anorm:
            continue
        artists[anorm] = {
            "artist_norm": anorm,
            "artist": name,
            "plays": 0,
            "musicdb_albums": 0,
            "musicdb_favs": 0,
            "seen_live": False,
            "times_seen_live": 0,
            "ended": anorm in lifespan_ended,
            "match_tier": "unheard_rec",
            "priority": 4,
            "is_unheard_rec": True,
        }

    con.close()
    # Sort so highest-priority / highest-play artist wins if multiple match
    return sorted(artists.values(), key=lambda a: (a["priority"], -a["plays"], -len(a["artist_norm"])))


def match_events(events: list[dict], artists: list[dict]) -> list[dict]:
    """Match upcoming Copenhagen concerts against Finn's artist catalog with strict false-positive guards."""
    exact_lookup: dict[str, dict] = {a["artist_norm"]: a for a in artists}
    # Only allow word-boundary substring search for multi-word distinctive names (>= 8 chars)
    # Single-word bands (like 'Nothing', 'Vagabonds', 'Low', 'Iceage', 'Codeine') are matched
    # strictly as exact bill segments in Pass 1 to guarantee zero false positives!
    boundary_candidates: list[tuple[re.Pattern, dict]] = []
    for a in artists:
        an = a["artist_norm"]
        if " " in an and len(an) >= 8 and an not in STRICT_SEGMENT_ONLY:
            pat = re.compile(rf"(?:^|\s){re.escape(an)}(?:\s|$)")
            boundary_candidates.append((pat, a))

    matches: list[dict] = []
    seen_match_keys: set[tuple[str, str, str]] = set()
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    for ev in events:
        segs = split_bill_segments(ev["title"], ev.get("subtitle", ""))
        full_norm = norm_text(f"{ev['title']} {ev.get('subtitle', '')}")
        matched_artists: list[dict] = []
        matched_norms: set[str] = set()

        # Pass 1: Exact bill-segment matches (works safely for short names like 'Low', 'Air', 'SVIN', 'Sufjan')
        for seg in segs:
            if seg in exact_lookup and seg not in matched_norms:
                matched_artists.append(exact_lookup[seg])
                matched_norms.add(seg)

        # Pass 2: Word-boundary substring matches for distinctive multi-word / 6+ char artists
        if full_norm:
            for pat, art in boundary_candidates:
                if art["artist_norm"] in matched_norms:
                    continue
                if pat.search(full_norm):
                    matched_artists.append(art)
                    matched_norms.add(art["artist_norm"])
                    if len(matched_artists) >= 3:
                        break

        for art in matched_artists:
            mk = (ev["venue"], ev["event_date"], art["artist_norm"])
            if mk in seen_match_keys:
                continue
            seen_match_keys.add(mk)
            matches.append(
                {
                    "venue": ev["venue"],
                    "venue_group": ev["venue_group"],
                    "event_date": ev["event_date"],
                    "title": ev["title"],
                    "subtitle": ev.get("subtitle") or "",
                    "event_url": ev["event_url"],
                    "ticket_url": ev["ticket_url"],
                    "matched_artist": art["artist"],
                    "artist_norm": art["artist_norm"],
                    "match_tier": art["match_tier"],
                    "priority": art["priority"],
                    "plays": art["plays"],
                    "seen_live": art["seen_live"],
                    "times_seen_live": art["times_seen_live"],
                    "musicdb_albums": art["musicdb_albums"],
                    "musicdb_favs": art["musicdb_favs"],
                    "is_unheard_rec": art["is_unheard_rec"],
                    "crawled_at": now_iso,
                }
            )

    # Sort: dated upcoming shows first by tier & date, undated announcements after
    matches.sort(
        key=lambda m: (
            0 if m["event_date"] else 1,
            m["event_date"] or "9999-99-99",
            m["priority"],
            -m["plays"],
        )
    )
    return matches


def crawl_copenhagen_tours() -> tuple[list[dict], list[dict]]:
    today = datetime.date.today()
    console.print(f"[cyan]Copenhagen Live Tour Alerter:[/cyan] Scanning 7 CPH indie venues from [bold]{today.isoformat()}[/bold]...")

    client = httpx.Client(timeout=18.0, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    fetchers = [
        ("VEGA (Store/Lille/Ideal Bar)", fetch_vega),
        ("Hotel Cecil", fetch_hotel_cecil),
        ("Stengade", fetch_stengade),
        ("Loppen", fetch_loppen),
        ("ALICE cph", fetch_alice),
        ("Pumpehuset", fetch_pumpehuset),
        ("Rust", fetch_rust),
    ]

    all_events: list[dict] = []
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for label, fn in fetchers:
        try:
            evs = fn(client, today)
            for e in evs:
                e["crawled_at"] = now_iso
            all_events.extend(evs)
            console.print(f"  [green]✓[/green] {label:<28} → [bold]{len(evs):3d}[/bold] upcoming shows")
        except Exception as exc:
            console.print(f"  [yellow]![/yellow] {label:<28} → skipped ({exc})")
    client.close()

    # Deduplicate events by (venue, event_date, norm_text(title))
    deduped: list[dict] = []
    seen_ev: set[tuple[str, str, str]] = set()
    for e in all_events:
        k = (e["venue"], e["event_date"], norm_text(e["title"]))
        if k not in seen_ev:
            seen_ev.add(k)
            deduped.append(e)
    deduped.sort(key=lambda e: (0 if e["event_date"] else 1, e["event_date"] or "9999-99-99", e["venue"]))

    artists = load_taste_artists()
    matches = match_events(deduped, artists)

    EVENTS_OUT.parent.mkdir(parents=True, exist_ok=True)
    ev_schema = pa.schema(
        [
            ("venue", pa.string()),
            ("venue_group", pa.string()),
            ("event_date", pa.string()),
            ("title", pa.string()),
            ("subtitle", pa.string()),
            ("genre", pa.string()),
            ("event_url", pa.string()),
            ("ticket_url", pa.string()),
            ("source", pa.string()),
            ("crawled_at", pa.string()),
        ]
    )
    pq.write_table(pa.Table.from_pylist(deduped, schema=ev_schema), EVENTS_OUT, compression="zstd")

    m_schema = pa.schema(
        [
            ("venue", pa.string()),
            ("venue_group", pa.string()),
            ("event_date", pa.string()),
            ("title", pa.string()),
            ("subtitle", pa.string()),
            ("event_url", pa.string()),
            ("ticket_url", pa.string()),
            ("matched_artist", pa.string()),
            ("artist_norm", pa.string()),
            ("match_tier", pa.string()),
            ("priority", pa.int64()),
            ("plays", pa.int64()),
            ("seen_live", pa.bool_()),
            ("times_seen_live", pa.int64()),
            ("musicdb_albums", pa.int64()),
            ("musicdb_favs", pa.int64()),
            ("is_unheard_rec", pa.bool_()),
            ("crawled_at", pa.string()),
        ]
    )
    pq.write_table(pa.Table.from_pylist(matches, schema=m_schema), MATCHES_OUT, compression="zstd")

    console.print(
        f"\n[bold green]Scanned {len(deduped)} upcoming Copenhagen shows[/bold green] "
        f"against {len(artists):,} artists → [bold magenta]{len(matches)} taste matches![/bold magenta]"
    )

    if matches:
        t = Table(title="Matched Upcoming Shows in Copenhagen", show_lines=False)
        t.add_column("Date", style="cyan")
        t.add_column("Venue", style="green")
        t.add_column("Matched Artist", style="bold")
        t.add_column("Show Bill")
        t.add_column("Why")
        for m in matches[:25]:
            if m["match_tier"] == "wishlist":
                why = f"[magenta]NEVER SEEN LIVE ({m['plays']}p)[/magenta]"
            elif m["match_tier"] == "favorite":
                why = f"[yellow]MUSICDB FAV ({m['plays']}p)[/yellow]"
            elif m["match_tier"] == "heard":
                why = f"[blue]Heard ({m['plays']}p)[/blue]"
            else:
                why = "[green]Unheard Crate Rec![/green]"
            t.add_row(
                m["event_date"] or "TBA",
                m["venue"],
                m["matched_artist"],
                m["title"][:42],
                why,
            )
        console.print(t)

    return deduped, matches


if __name__ == "__main__":
    crawl_copenhagen_tours()
