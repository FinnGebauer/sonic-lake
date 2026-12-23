#!/usr/bin/env python3
"""Copenhagen Live Tour Alerter (Sonic Lake v1.4).

Primary source:
  - `https://koncerterkbh.dk/ajax/get` — open community JSON feed covering 48
    Copenhagen venues (~1,380+ upcoming concerts including VEGA, Pumpehuset,
    Loppen, ALICE, Stengade, Hotel Cecil, Amager Bio, DR Koncerthuset, KB Hallen,
    Råhuset, HUSET/Stairway, Bremen Teater, Royal Arena, Basement, Poolen, Rust,
    etc.) with exact dates, start times, support acts, ticket links, and sold-out
    status.

Fallback / deduped supplement:
  - Official VEGA Payload CMS API (`payload.vega.dk/api/events`) so newly posted
    Store VEGA / Lille VEGA / Ideal Bar shows are captured even before the
    aggregator updates.

Matches upcoming bills (headliners + support slots) against:
  1. Your Live Wishlist (high-play artists you have NEVER seen live!)
  2. Your MusicDB Favorites & 12-year ListenBrainz history
  3. Top Unheard Recommendations from Sonic Lake's Crate Digger

Outputs:
  - `data/bronze/raw_copenhagen_events.parquet`  (all upcoming CPH shows)
  - `data/bronze/raw_copenhagen_matches.parquet` (personalized taste-matched alerts)
"""

from __future__ import annotations

import datetime
import html
import re
import sys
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
USER_AGENT = "SonicLake/1.4 (https://github.com/FinnGebauer/sonic-lake)"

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
    "morning", "sunday", "monday", "friday", "saturday", "christmas", "juleshow",
    "koncert", "aften", "nat", "dag", "tid", "fri", "stor", "lille", "sort",
    "hvid", "lys", "ild", "hav", "skov", "jul", "ny", "mor", "far", "future",
    "past", "modern", "classic", "sweet", "wild", "young", "cold", "warm",
    "soft", "hard", "deep", "high", "slow", "fast", "pure", "true", "real",
    "good", "best", "first", "last", "next", "only", "just", "more", "still",
    "never", "always", "alone", "alive", "awake", "sorry", "happy", "angel",
    "angels", "devil", "heaven", "hell", "magic", "power", "blood", "money",
    "honey", "sugar", "candy", "flower", "flowers", "garden", "forest", "river",
    "ocean", "beach", "island", "mountain", "valley", "desert", "city", "street",
    "bridge", "tower", "castle", "palace", "church", "temple", "radio", "cinema",
    "theater", "theatre", "studio", "record", "records", "vinyl", "piano",
    "guitar", "drums", "voice", "voices", "songs", "story", "stories", "family",
    "friend", "friends", "people", "human", "woman", "women", "girls", "boys",
    "child", "children", "mother", "father", "sister", "brother", "king",
    "queen", "prince", "saint", "hero", "rebel", "stranger", "shadow", "shadows",
    "mirror", "window", "golden", "broken", "secret", "silent", "bitter",
    "heavy", "empty", "quiet", "strange", "sacred", "cosmic", "velvet", "crystal",
    "neon", "echo", "echoes", "pulse", "wave", "waves", "storm", "rain", "snow",
    "wind", "cloud", "clouds", "smoke", "flame", "spark", "bloom", "drift",
    "fade", "glow", "haze", "mist", "rush", "sway", "vibe", "zone", "void",
    "cult", "riot", "goth", "rave", "bass", "beat", "beats", "groove", "swing",
    "blues", "metal", "indie", "disco", "funk", "techno", "ambient", "noise",
    "drone", "roots", "karma", "lotus", "atlas", "nova", "luna", "svin", "bisse",
    "guldimund", "nothing", "vagabonds", "boundaries",
}

COUNTRY_TAG_RE = re.compile(r"\s*\((?:[A-Z]{2,3}(?:/[A-Z]{2,3})*)\)\s*")
TRAIL_COUNTRY_RE = re.compile(
    r"\s+(?:DK|UK|US|SE|NO|DE|FR|NL|BE|IE|IS|CA|AU|JP|IT|ES|PT|PL|CL|BR|MX|GH|ET|CD|EG|GE|HU|RE|PE|SD|JM|SCT)(?:/[A-Z]{2,3})*\b"
)
TRIBUTE_RE = re.compile(
    r"\b(tribute|hyldest|hyldestkoncert|på sporet af|music of|the music of|cover band|symphonic|"
    r"plays the|celebrating the|jam band|experience|revival|memorial|in concert:|rumours of|"
    r"a pink floyd show|50th anniversary)\b",
    re.I,
)


def clean_html_text(s: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def normalize_venue(venue_raw: str) -> tuple[str, str]:
    """Return (display_venue, venue_group) cleanly."""
    v = (venue_raw or "").strip()
    low = v.lower()
    if low == "alice":
        return "ALICE cph", "ALICE cph"
    if "vega" in low or "ideal bar" in low:
        return v, "VEGA"
    if "dr koncerthuset" in low or "dr koncertsalen" in low or "studie 2" in low:
        return v, "DR Koncerthuset"
    if "pumpehuset" in low or "byhaven" in low:
        return v, "Pumpehuset"
    if "huset" in low:
        return v, "HUSET"
    return v, v


def make_show_id(venue_group: str, event_date: str, artist_norm: str) -> str:
    return f"{norm_text(venue_group)}::{event_date or 'tba'}::{artist_norm}"


def split_bill_segments(title: str, support: str = "") -> list[str]:
    """Split a concert bill like 'GILLA BAND (IE) + MAKESHIFT ART BAR (UK)' into normalized artist segments.

    NOTE: Deliberately does NOT split on `&` or `and` so duo/band names like
    'Madsen & Hansen', 'Lakes & Fires', or 'Iron & Wine' stay intact!
    Also strips Preparty/Afterparty DJ mentions from support strings.
    """
    clean_sup = re.sub(r"\b(?:preparty|afterparty|natfest|dj(?:\s+set)?)\s*:[^+|/]*", " ", support or "", flags=re.I)
    raw = f"{title} + {clean_sup}" if clean_sup.strip() else title
    cleaned = re.sub(
        r"\b(SOLD OUT|UDSOLGT|FÅ BILLETTER!?|FEW TICKETS|EXTRA|EKSTRAKONCERT|EKSTRA|WAITING LIST|NEW DATE:?|"
        r"FREE ENTRY|ALBUM RELEASE|EP RELEASE|RELEASEKONCERT|PRESENTS:?|SPECIAL GUESTS?:?|"
        r"SUPPORT:?|AFTERPARTY:?|PREPARTY:?|NATFEST:?|DJ:?|LIVE:?|ADVISORY|ÅBNINGSKONCERT:?)\b",
        " ",
        raw,
        flags=re.I,
    )
    cleaned = COUNTRY_TAG_RE.sub(" ", cleaned)
    cleaned = TRAIL_COUNTRY_RE.sub(" ", cleaned)
    parts = re.split(r"\s*(?:\+|//|/|\bw/\b|\bwith\b|\bfeat\.?\b|\bft\.?\b|—|–|\||,|;|:)\s*", cleaned)
    segs: list[str] = []
    for p in parts:
        pn = norm_text(p)
        if pn and len(pn) >= 2:
            segs.append(pn)
    full = norm_text(cleaned)
    if full and full not in segs:
        segs.append(full)
    return segs


# -------------------- Venue Sources --------------------


def fetch_koncerterkbh(client: httpx.Client, today: datetime.date) -> list[dict]:
    """Primary feed: koncerterkbh.dk open JSON covering ~48 Copenhagen venues."""
    r = client.get("https://koncerterkbh.dk/ajax/get")
    r.raise_for_status()
    payload = r.json() or {}
    items = payload.get("items") or []
    events: list[dict] = []

    for it in items:
        if not isinstance(it, dict):
            continue
        status_raw = str(it.get("status") or "").strip().lower()
        if "cancel" in status_raw or "aflyst" in status_raw:
            continue

        title = clean_html_text(str(it.get("name") or ""))
        if not title:
            continue
        raw_date = str(it.get("date") or "").strip()
        ev_date = raw_date[:10] if len(raw_date) >= 10 else ""
        if ev_date and ev_date < today.isoformat():
            continue
        ev_time = str(it.get("time") or "").strip() or (raw_date[11:16] if len(raw_date) >= 16 else "")

        venue, vgroup = normalize_venue(str(it.get("venue") or ""))
        if not venue:
            continue

        sup_raw = it.get("support")
        if isinstance(sup_raw, list):
            support = " + ".join(clean_html_text(str(x)) for x in sup_raw if x)
        else:
            support = clean_html_text(str(sup_raw or ""))

        ev_url = str(it.get("url") or "").strip()
        if ev_url and not ev_url.startswith("http"):
            ev_url = f"https://koncerterkbh.dk/{ev_url.lstrip('/')}"
        ticket_url = str(it.get("tickets") or "").strip() or ev_url
        if ticket_url and not ticket_url.startswith("http"):
            ticket_url = ev_url

        genres = it.get("genres") or []
        genre_str = ", ".join(str(g) for g in genres if g) if isinstance(genres, list) else str(genres or "")

        img = str(it.get("image") or "").strip()
        if img and not img.startswith("http"):
            img = ""

        # Normalize status badge text cleanly
        ticket_status = ""
        if any(w in status_raw for w in ("sold", "udsolgt")):
            ticket_status = "sold_out"
        elif any(w in status_raw for w in ("few", "få", "low", "venteliste", "wait")):
            ticket_status = "few_tickets"

        events.append(
            {
                "venue": venue,
                "venue_group": vgroup,
                "event_date": ev_date,
                "event_time": ev_time,
                "title": title,
                "subtitle": support,
                "genre": genre_str,
                "ticket_status": ticket_status,
                "image_url": img,
                "event_url": ev_url or "https://koncerterkbh.dk/",
                "ticket_url": ticket_url or ev_url or "https://koncerterkbh.dk/",
                "source": "koncerterkbh",
            }
        )
    return events


def fetch_vega_supplement(client: httpx.Client, today: datetime.date) -> list[dict]:
    """Official VEGA Payload CMS API supplement (catches newly posted VEGA dates immediately)."""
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
        venue_raw = venue_obj.get("name") if isinstance(venue_obj, dict) else "VEGA"
        venue, vgroup = normalize_venue(venue_raw or "VEGA")
        first_date = (doc.get("firstDate") or "")
        ev_date = first_date[:10]
        slug = doc.get("slug") or ""
        event_url = f"https://www.vega.dk/en/event/{slug}" if slug else "https://www.vega.dk/en/calendar"
        genre_obj = doc.get("genre")
        genre = genre_obj.get("name") if isinstance(genre_obj, dict) else ""
        events.append(
            {
                "venue": venue,
                "venue_group": vgroup,
                "event_date": ev_date,
                "event_time": "",
                "title": title,
                "subtitle": subtitle,
                "genre": genre or "",
                "ticket_status": "",
                "image_url": "",
                "event_url": event_url,
                "ticket_url": event_url,
                "source": "vega_api",
            }
        )
    return events


# -------------------- Artist Matching --------------------


def load_taste_artists() -> list[dict]:
    """Load touring wishlist, MusicDB favorites, 12y ListenBrainz artists, and top unheard recs."""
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
    for anorm, name, _gscore in rec_rows:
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
    return sorted(artists.values(), key=lambda a: (a["priority"], -a["plays"], -len(a["artist_norm"])))


def match_events(events: list[dict], artists: list[dict]) -> list[dict]:
    """Match upcoming Copenhagen concerts against Finn's artist catalog with strict false-positive guards."""
    exact_lookup: dict[str, dict] = {a["artist_norm"]: a for a in artists}
    # Pass 2 substring matching ONLY for multi-word distinctive artist names (>= 8 chars)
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
        if TRIBUTE_RE.search(ev["title"]):
            continue
        segs = split_bill_segments(ev["title"], ev.get("subtitle", ""))
        full_norm = norm_text(f"{ev['title']} {ev.get('subtitle', '')}")
        matched_artists: list[dict] = []
        matched_norms: set[str] = set()

        for seg in segs:
            if seg in exact_lookup and seg not in matched_norms:
                if not exact_lookup[seg].get("ended"):
                    matched_artists.append(exact_lookup[seg])
                    matched_norms.add(seg)

        if full_norm:
            for pat, art in boundary_candidates:
                if art["artist_norm"] in matched_norms or art.get("ended"):
                    continue
                if pat.search(full_norm):
                    matched_artists.append(art)
                    matched_norms.add(art["artist_norm"])
                    if len(matched_artists) >= 3:
                        break

        for art in matched_artists:
            vgroup = ev.get("venue_group") or ev["venue"]
            mk = (norm_text(vgroup), ev["event_date"], art["artist_norm"])
            if mk in seen_match_keys:
                continue
            seen_match_keys.add(mk)
            matches.append(
                {
                    "show_id": make_show_id(vgroup, ev["event_date"], art["artist_norm"]),
                    "venue": ev["venue"],
                    "venue_group": vgroup,
                    "event_date": ev["event_date"],
                    "event_time": ev.get("event_time") or "",
                    "title": ev["title"],
                    "subtitle": ev.get("subtitle") or "",
                    "ticket_status": ev.get("ticket_status") or "",
                    "image_url": ev.get("image_url") or "",
                    "event_url": ev["event_url"],
                    "ticket_url": ev.get("ticket_url") or ev["event_url"],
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
    console.print(
        f"[cyan]Copenhagen Live Tour Alerter (v1.4):[/cyan] "
        f"Fetching koncerterkbh.dk (48 venues) + VEGA API from [bold]{today.isoformat()}[/bold]..."
    )

    client = httpx.Client(timeout=20.0, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    all_events: list[dict] = []
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    for label, fn in [
        ("koncerterkbh.dk (all CPH venues)", fetch_koncerterkbh),
        ("VEGA Payload API (supplement)", fetch_vega_supplement),
    ]:
        try:
            evs = fn(client, today)
            for e in evs:
                e["crawled_at"] = now_iso
            all_events.extend(evs)
            console.print(f"  [green]✓[/green] {label:<34} → [bold]{len(evs):4d}[/bold] upcoming shows")
        except Exception as exc:
            console.print(f"  [yellow]![/yellow] {label:<34} → skipped ({exc})")
    client.close()

    # Deduplicate by (venue_group_norm, event_date, norm_text(title)), preferring koncerterkbh (has time/tickets/status)
    deduped: list[dict] = []
    seen_ev: set[tuple[str, str, str]] = set()
    for e in all_events:
        k = (norm_text(e["venue_group"]), e["event_date"], norm_text(e["title"]))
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
            ("event_time", pa.string()),
            ("title", pa.string()),
            ("subtitle", pa.string()),
            ("genre", pa.string()),
            ("ticket_status", pa.string()),
            ("image_url", pa.string()),
            ("event_url", pa.string()),
            ("ticket_url", pa.string()),
            ("source", pa.string()),
            ("crawled_at", pa.string()),
        ]
    )
    pq.write_table(pa.Table.from_pylist(deduped, schema=ev_schema), EVENTS_OUT, compression="zstd")

    m_schema = pa.schema(
        [
            ("show_id", pa.string()),
            ("venue", pa.string()),
            ("venue_group", pa.string()),
            ("event_date", pa.string()),
            ("event_time", pa.string()),
            ("title", pa.string()),
            ("subtitle", pa.string()),
            ("ticket_status", pa.string()),
            ("image_url", pa.string()),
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

    venue_n = len({e["venue"] for e in deduped})
    console.print(
        f"\n[bold green]Scanned {len(deduped):,} upcoming Copenhagen shows across {venue_n} venues[/bold green] "
        f"against {len(artists):,} artists → [bold magenta]{len(matches)} taste matches![/bold magenta]"
    )

    if matches:
        t = Table(title="Matched Upcoming Shows in Copenhagen (Top 30)", show_lines=False)
        t.add_column("Date", style="cyan")
        t.add_column("Venue", style="green")
        t.add_column("Matched Artist", style="bold")
        t.add_column("Status")
        t.add_column("Why")
        for m in matches[:30]:
            if m["match_tier"] == "wishlist":
                why = f"[magenta]NEVER SEEN LIVE ({m['plays']}p)[/magenta]"
            elif m["match_tier"] == "favorite":
                why = f"[yellow]FAVORITE ({m['plays']}p)[/yellow]"
            elif m["match_tier"] == "heard":
                why = f"[blue]Heard ({m['plays']}p)[/blue]"
            else:
                why = "[green]Unheard Crate Rec![/green]"
            st = "[red]Sold out[/red]" if m["ticket_status"] == "sold_out" else ("[yellow]Few left[/yellow]" if m["ticket_status"] == "few_tickets" else "")
            t.add_row(m["event_date"] or "TBA", m["venue"], m["matched_artist"], st, why)
        console.print(t)

    return deduped, matches


if __name__ == "__main__":
    crawl_copenhagen_tours()
