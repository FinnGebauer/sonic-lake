#!/usr/bin/env python3
"""Indie Label New-Release Radar Crawler (Sonic Lake v1.3).

Watches your top indie labels (dynamically derived from MusicDB, filtering out
major conglomerates) for recent full-length studio album drops within a rolling
window (default 180 days, automatically 2026->2027-proof via `date.today()`).

For every discovered release:
  1. Queries Spotify Search (`label:"<label>" year:YYYY-YYYY`, `type=album`, `market=US`).
  2. Batch-hydrates via `/v1/albums?ids=...` to verify the true `label` field
     (eliminating Spotify fuzzy-search bleed) and pull exact `release_date`,
     `popularity`, `total_tracks`, and artwork.
  3. Cross-checks against `main_gold.mart_album_engagement` to flag whether the
     album is `is_unheard` and whether you already know the artist (`artist_plays`).
  4. Looks up `deezer_album_id` (reusing `raw_album_previews.parquet` cache first,
     then querying Deezer's public album search) so every fresh drop is immediately
     playable with 30s previews in Sonic Lake.

Output: `data/bronze/raw_label_radar.parquet`
"""

from __future__ import annotations

import argparse
import datetime
import re
import sys
import time
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))

from crawl_out_of_bubble import NOISE_TITLE_RE, SpotifyPublicClient  # noqa: E402
from text_norm import core_album_norm, norm_text  # noqa: E402

console = Console()
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
PREVIEWS_PATH = ROOT / "data" / "bronze" / "raw_album_previews.parquet"
OUT_PATH = ROOT / "data" / "bronze" / "raw_label_radar.parquet"
USER_AGENT = "SonicLake/1.3 (https://github.com/FinnGebauer/sonic-lake)"

MAJOR_SKIP = (
    "columbia",
    "atlantic",
    "sony",
    "warner",
    "universal",
    "interscope",
    "capitol",
    "rca",
    "republic",
    "island",
    "geffen",
    "virgin",
    "elektra",
    "parlophone",
    "def jam",
    "epic",
    "self-released",
    "independent",
    "not on label",
    "various",
)

# Extra iconic indie labels to keep on radar even if MusicDB count is lower
EXTRA_INDIE_LABELS = [
    ("Sacred Bones", "Sacred Bones Records"),
    ("Sargent House", "Sargent House"),
    ("Counter Intuitive", "Counter Intuitive Records"),
    ("Triple Crown", "Triple Crown Records"),
    ("Iodine Recordings", "Iodine Recordings"),
]

STOCK_LABEL_RE = re.compile(
    r"(silent star|lachini|exmge|ravens tree|relaxing|study music|sleep|lullaby|chillout|lo-fi beats)",
    re.I,
)

EXTRA_NOISE_RE = re.compile(
    r"(\(live\)|\blive\s+\d{2,4}\b|\blive\s+at\b|\blive\s+from\b|\blive\s+in\b|\blive\s+on\b|\blive\s+session\b)",
    re.I,
)

# Short/ambiguous label stems that need a stricter Spotify query & verification token
LABEL_QUERY_OVERRIDES = {
    "domino": ("Domino Recording", r"\bdomino\b"),
    "merge": ("Merge Records", r"\bmerge\s+records?\b"),
    "anti": ("ANTI-", r"\banti[-/]|\banti\s+records?\b"),
    "ato": ("ATO Records", r"\bato\s+records?\b"),
    "xl": ("XL Recordings", r"\bxl\s+recordings?\b"),
    "sub pop": ("Sub Pop", r"\bsub\s+pop\b"),
    "4ad": ("4AD", r"\b4ad\b"),
}


def clean_label_query(raw_label: str) -> str:
    """Turn e.g. 'Domino Recording Co' or 'Sub Pop Records' into a crisp Spotify search token."""
    s = raw_label.strip()
    # Handle slash-combined labels like "Anti/Epitaph" -> take first or skip dup
    if "/" in s:
        s = s.split("/")[0].strip()
    # Strip trailing corporate suffixes for broader, cleaner Spotify matching
    s = re.sub(
        r"\b(Recording Co\.?|Recordings|Records|Productions|Music|Inc\.?|Ltd\.?|LLC)\b",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(r"\s+", " ", s).strip(" ,.-")
    return s if len(s) >= 3 else raw_label.strip()


def load_watched_labels(max_labels: int = 24) -> list[dict]:
    """Load top non-major indie labels from MusicDB, deduped by clean query token."""
    watched: list[dict] = []
    seen_q: set[str] = set()

    if DB_PATH.exists():
        con = duckdb.connect(str(DB_PATH), read_only=True)
        rows = con.execute(
            """
            SELECT label, COUNT(*) AS cnt
            FROM main_silver.stg_musicdb_albums
            WHERE label IS NOT NULL AND TRIM(label) != ''
            GROUP BY 1
            ORDER BY cnt DESC
            LIMIT 60
            """
        ).fetchall()
        con.close()
        for raw_lbl, cnt in rows:
            low = raw_lbl.lower()
            if any(m in low for m in MAJOR_SKIP):
                continue
            q = clean_label_query(raw_lbl)
            q_low = q.lower()
            if not q or len(q) < 3 or q_low in seen_q:
                continue
            override = LABEL_QUERY_OVERRIDES.get(q_low)
            search_q = override[0] if override else q
            verify_pat = override[1] if override else rf"\b{re.escape(q_low)}\b"
            seen_q.add(q_low)
            watched.append(
                {
                    "query": search_q,
                    "verify_re": verify_pat,
                    "display_label": raw_lbl.strip(),
                    "musicdb_count": int(cnt),
                }
            )
            if len(watched) >= max_labels:
                break

    for q, disp in EXTRA_INDIE_LABELS:
        if len(watched) >= max_labels + 4:
            break
        if q.lower() not in seen_q:
            seen_q.add(q.lower())
            watched.append(
                {
                    "query": q,
                    "verify_re": rf"\b{re.escape(q.lower())}\b",
                    "display_label": disp,
                    "musicdb_count": 0,
                }
            )

    return watched


def parse_release_date(date_str: str | None) -> datetime.date | None:
    if not date_str:
        return None
    s = str(date_str).strip()
    try:
        if len(s) == 10:
            return datetime.date.fromisoformat(s)
        if len(s) == 7:
            return datetime.date.fromisoformat(f"{s}-01")
        if len(s) == 4 and s.isdigit():
            return datetime.date(int(s), 1, 1)
    except ValueError:
        return None
    return None


def load_user_history() -> tuple[dict[str, tuple[int, bool]], dict[str, int]]:
    """Return (album_key -> (plays, in_musicdb), artist_norm -> total_plays)."""
    alb_map: dict[str, tuple[int, bool]] = {}
    art_map: dict[str, int] = {}
    if not DB_PATH.exists():
        return alb_map, art_map
    con = duckdb.connect(str(DB_PATH), read_only=True)
    for k, anorm, plays, in_mdb in con.execute(
        """
        SELECT canonical_album_key, artist_norm, COALESCE(total_plays, 0), COALESCE(in_musicdb, FALSE)
        FROM main_gold.mart_album_engagement
        """
    ).fetchall():
        p = int(plays or 0)
        alb_map[k] = (p, bool(in_mdb))
        if anorm:
            art_map[anorm] = art_map.get(anorm, 0) + p
    con.close()
    return alb_map, art_map


def load_preview_cache() -> dict[str, int]:
    """Reuse existing canonical_album_key -> deezer_album_id from raw_album_previews.parquet."""
    cache: dict[str, int] = {}
    if PREVIEWS_PATH.exists():
        tbl = pq.read_table(PREVIEWS_PATH, columns=["canonical_album_key", "deezer_album_id"])
        for k, did in zip(tbl.column("canonical_album_key").to_pylist(), tbl.column("deezer_album_id").to_pylist()):
            if k and did:
                cache[str(k)] = int(did)
    if OUT_PATH.exists():
        try:
            tbl = pq.read_table(OUT_PATH, columns=["canonical_album_key", "deezer_album_id"])
            for k, did in zip(tbl.column("canonical_album_key").to_pylist(), tbl.column("deezer_album_id").to_pylist()):
                if k and did and str(k) not in cache:
                    cache[str(k)] = int(did)
        except Exception:
            pass
    return cache


def lookup_deezer_album_id(client: httpx.Client, artist: str, album: str) -> int | None:
    """Fast lookup of Deezer album ID for live 30s track previews."""
    anorm = norm_text(artist)
    alnorm = core_album_norm(album)
    queries = [f'artist:"{artist}" album:"{album}"', f"{artist} {album}"]
    for q in queries:
        try:
            r = client.get("https://api.deezer.com/search/album", params={"q": q, "limit": 5})
            if r.status_code != 200:
                continue
            items = (r.json() or {}).get("data") or []
            for it in items:
                da = norm_text((it.get("artist") or {}).get("name") or "")
                dt = core_album_norm(it.get("title") or "")
                if not da or not dt:
                    continue
                if (da == anorm or anorm in da or da in anorm) and (dt == alnorm or alnorm in dt or dt in alnorm):
                    return int(it["id"])
        except Exception:
            continue
    return None


def crawl_label_radar(lookback_days: int = 180, max_labels: int = 24, fetch_deezer: bool = True) -> list[dict]:
    today = datetime.date.today()
    cutoff = today - datetime.timedelta(days=lookback_days)
    future_cap = today + datetime.timedelta(days=45)
    y_start = cutoff.year
    y_end = future_cap.year
    year_filter = f"{y_start}-{y_end}" if y_start != y_end else f"{y_end}"

    watched = load_watched_labels(max_labels=max_labels)
    console.print(
        f"[cyan]Indie Label Radar:[/cyan] Watching [bold]{len(watched)}[/bold] favorite indie labels "
        f"for studio drops since [bold]{cutoff.isoformat()}[/bold] (year:{year_filter})..."
    )

    sp = SpotifyPublicClient()
    candidate_ids: dict[str, dict] = {}  # spotify_album_id -> watched label metadata

    for idx, wl in enumerate(watched, 1):
        q_lbl = wl["query"]
        q = f'label:"{q_lbl}" year:{year_filter}'
        found_lbl = 0
        for offset in (0, 30):
            res = sp.get("search", {"q": q, "type": "album", "market": "US", "limit": 30, "offset": offset})
            items = (res.get("albums") or {}).get("items") or []
            if not items:
                break
            for alb in items:
                if alb.get("album_type") != "album":
                    continue
                if int(alb.get("total_tracks") or 0) < 5:
                    continue
                title = alb.get("name") or ""
                if not title or NOISE_TITLE_RE.search(title) or EXTRA_NOISE_RE.search(title):
                    continue
                arts = alb.get("artists") or []
                if not arts:
                    continue
                artist = arts[0].get("name") or ""
                if artist.lower() in ("various artists", "various"):
                    continue
                rdate = parse_release_date(alb.get("release_date"))
                if not rdate or rdate < cutoff or rdate > future_cap:
                    continue
                sid = alb.get("id")
                if sid and sid not in candidate_ids:
                    candidate_ids[sid] = wl
                    found_lbl += 1
            if len(items) < 30:
                break
        if idx % 6 == 0 or idx == len(watched):
            console.print(f"  [{idx:2d}/{len(watched)}] Scanned up to {wl['display_label']} ({len(candidate_ids)} candidate albums)")
        time.sleep(0.08)

    console.print(f"[cyan]Hydrating {len(candidate_ids)} candidate albums via Spotify /v1/albums to verify labels...[/cyan]")
    alb_history, art_history = load_user_history()
    preview_cache = load_preview_cache()

    all_ids = list(candidate_ids.keys())
    verified: dict[str, dict] = {}  # canonical_album_key -> row

    for i in range(0, len(all_ids), 20):
        batch = all_ids[i : i + 20]
        res = sp.get("albums", {"ids": ",".join(batch), "market": "US"})
        for alb in res.get("albums") or []:
            if not alb:
                continue
            sid = alb.get("id") or ""
            wl = candidate_ids.get(sid) or {}
            actual_label = (alb.get("label") or "").strip()
            if not actual_label or STOCK_LABEL_RE.search(actual_label):
                continue
            # Verify the actual Spotify label matches our watched label regex (word-boundary safe)
            vpat = wl.get("verify_re") or ""
            if vpat and not re.search(vpat, actual_label, re.I):
                continue

            title = (alb.get("name") or "").strip()
            arts = alb.get("artists") or []
            if not title or not arts or NOISE_TITLE_RE.search(title) or EXTRA_NOISE_RE.search(title):
                continue
            artist = (arts[0].get("name") or "").strip()
            if artist.lower() in ("various artists", "various"):
                continue

            rdate_str = alb.get("release_date") or ""
            rdate = parse_release_date(rdate_str)
            if not rdate or rdate < cutoff or rdate > future_cap:
                continue

            anorm = norm_text(artist)
            alnorm = core_album_norm(title)
            if not anorm or not alnorm:
                continue
            key = f"{anorm}::{alnorm}"
            if key in verified:
                continue

            imgs = alb.get("images") or []
            cover_url = imgs[0].get("url") if imgs else ""
            alb_plays, in_mdb = alb_history.get(key, (0, False))
            art_plays = art_history.get(anorm, 0)
            is_unheard = (not in_mdb) and (alb_plays < 2)

            verified[key] = {
                "canonical_album_key": key,
                "artist": artist,
                "album": title,
                "artist_norm": anorm,
                "album_norm": alnorm,
                "watched_label": wl.get("display_label") or actual_label,
                "spotify_label": actual_label,
                "label_musicdb_count": int(wl.get("musicdb_count") or 0),
                "release_date": rdate.isoformat(),
                "release_year": rdate.year,
                "total_tracks": int(alb.get("total_tracks") or 0),
                "popularity": int(alb.get("popularity") or 0),
                "spotify_album_id": sid,
                "spotify_url": f"https://open.spotify.com/album/{sid}",
                "cover_url": cover_url or "",
                "deezer_album_id": preview_cache.get(key),
                "is_unheard": is_unheard,
                "in_musicdb": in_mdb,
                "album_plays": alb_plays,
                "artist_plays": art_plays,
                "crawled_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }
        time.sleep(0.08)

    rows = sorted(
        verified.values(),
        key=lambda r: (r["release_date"], r["artist_plays"] > 0, r["popularity"]),
        reverse=True,
    )

    if fetch_deezer and rows:
        missing = [r for r in rows if not r["deezer_album_id"]]
        if missing:
            console.print(f"[cyan]Looking up Deezer 30s preview IDs for {len(missing)} fresh drops...[/cyan]")
            dz = httpx.Client(timeout=10.0, headers={"User-Agent": USER_AGENT})
            matched_dz = 0
            for idx, row in enumerate(missing, 1):
                did = lookup_deezer_album_id(dz, row["artist"], row["album"])
                if did:
                    row["deezer_album_id"] = did
                    matched_dz += 1
                if idx % 25 == 0:
                    time.sleep(0.2)
            dz.close()
            console.print(f"  Matched [green]{matched_dz}/{len(missing)}[/green] fresh drops on Deezer.")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("canonical_album_key", pa.string()),
            ("artist", pa.string()),
            ("album", pa.string()),
            ("artist_norm", pa.string()),
            ("album_norm", pa.string()),
            ("watched_label", pa.string()),
            ("spotify_label", pa.string()),
            ("label_musicdb_count", pa.int64()),
            ("release_date", pa.string()),
            ("release_year", pa.int64()),
            ("total_tracks", pa.int64()),
            ("popularity", pa.int64()),
            ("spotify_album_id", pa.string()),
            ("spotify_url", pa.string()),
            ("cover_url", pa.string()),
            ("deezer_album_id", pa.int64()),
            ("is_unheard", pa.bool_()),
            ("in_musicdb", pa.bool_()),
            ("album_plays", pa.int64()),
            ("artist_plays", pa.int64()),
            ("crawled_at", pa.string()),
        ]
    )
    tbl = pa.Table.from_pylist(rows, schema=schema)
    pq.write_table(tbl, OUT_PATH, compression="zstd")

    unheard_n = sum(1 for r in rows if r["is_unheard"])
    known_art_n = sum(1 for r in rows if r["is_unheard"] and r["artist_plays"] > 0)
    console.print(
        f"[bold green]Saved {len(rows)} verified indie label drops[/bold green] "
        f"({unheard_n} unheard, {known_art_n} from artists you already love) → {OUT_PATH}"
    )

    t = Table(title=f"Newest Indie Label Drops (Last {lookback_days} Days)", show_lines=False)
    t.add_column("Date", style="cyan")
    t.add_column("Artist — Album", style="bold")
    t.add_column("Label", style="green")
    t.add_column("Status")
    t.add_column("Preview")
    for r in rows[:15]:
        st = (
            "[magenta]UNHEARD (Known Artist!)[/magenta]"
            if r["is_unheard"] and r["artist_plays"] > 0
            else ("[green]UNHEARD[/green]" if r["is_unheard"] else "[dim]Heard[/dim]")
        )
        t.add_row(
            r["release_date"],
            f"{r['artist']} — {r['album']}",
            r["watched_label"],
            st,
            "▶" if r["deezer_album_id"] else "—",
        )
    console.print(t)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Sonic Lake — Indie Label New-Release Radar")
    parser.add_argument("--lookback-days", type=int, default=180, help="Rolling lookback window in days (default: 180)")
    parser.add_argument("--max-labels", type=int, default=24, help="Number of top indie labels to watch (default: 24)")
    parser.add_argument("--no-deezer", action="store_true", help="Skip Deezer preview ID lookup")
    args = parser.parse_args()
    crawl_label_radar(
        lookback_days=args.lookback_days,
        max_labels=args.max_labels,
        fetch_deezer=not args.no_deezer,
    )


if __name__ == "__main__":
    main()
