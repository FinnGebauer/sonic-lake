#!/usr/bin/env python3
"""New Releases Radar Crawler: Favorite Artists + 28 Indie Labels (Sonic Lake v2.0).

Combines TWO high-signal release feeds over a rolling 180-day 2026->2027+ window:
  1. **Favorite Active Artists (`source_kind="artist"`)**:
     Dynamically loads your top ~160 active artists from ListenBrainz + MusicDB
     (excluding disbanded/deceased acts from `raw_artist_lifespans.parquet`),
     caches exact `artist_norm -> spotify_artist_id` mappings locally in
     `data/bronze/artist_spotify_ids.json`, and checks `/v1/artists/{id}/albums`
     for brand-new studio LPs.
  2. **Top 28 Indie Labels (`source_kind="label"`)**:
     Dynamically loads your top non-major MusicDB indie labels, queries Spotify
     Search (`label:"<label>" year:YYYY-YYYY`, `market=US`), and verifies the
     actual `label` field via `/v1/albums?ids=...`.
  3. Releases appearing in both are tagged `source_kind="both"`.

Every verified studio drop is cross-checked against `mart_album_engagement`
(`is_unheard`, `artist_plays`, `in_musicdb`) and matched to a permanent
`deezer_album_id` for instant 30s audio previews in Sonic Lake.

Output: `data/bronze/raw_label_radar.parquet`
"""

from __future__ import annotations

import argparse
import datetime
import json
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
LIFESPANS_PATH = ROOT / "data" / "bronze" / "raw_artist_lifespans.parquet"
ARTIST_ID_CACHE = ROOT / "data" / "bronze" / "artist_spotify_ids.json"
OUT_PATH = ROOT / "data" / "bronze" / "raw_label_radar.parquet"
USER_AGENT = "SonicLake/2.0 (https://github.com/FinnGebauer/sonic-lake)"

MAJOR_SKIP = (
    "columbia", "atlantic", "sony", "warner", "universal", "interscope",
    "capitol", "rca", "republic", "island", "geffen", "virgin", "elektra",
    "parlophone", "def jam", "epic", "self-released", "independent",
    "not on label", "various",
)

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
    r"(\(live\)|\blive\s+\d{2,4}\b|\blive\s+at\b|\blive\s+from\b|\blive\s+in\b|\blive\s+on\b|\blive\s+session\b|"
    r"\bacoustic\b|\bcommentary\b|\binstrumental\b|\bdeluxe\b|\bremaster(?:ed)?\b|\banniversary\b|\bexpanded\b)",
    re.I,
)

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
    if "/" in s:
        s = s.split("/")[0].strip()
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


def load_watched_artists(max_artists: int = 160) -> list[dict]:
    """Load top active favorite artists from ListenBrainz + MusicDB (excluding ended/deceased acts)."""
    if not DB_PATH.exists():
        return []
    con = duckdb.connect(str(DB_PATH), read_only=True)
    ended_set: set[str] = set()
    if LIFESPANS_PATH.exists():
        for an, ended in con.execute(f"SELECT artist_norm, ended FROM read_parquet('{LIFESPANS_PATH}')").fetchall():
            if ended and an:
                ended_set.add(an)
    rows = con.execute(
        """
        SELECT artist_norm, artist, COALESCE(total_plays, 0) AS plays,
               COALESCE(musicdb_albums, 0) AS mdb_alb, COALESCE(musicdb_favorites, 0) AS mdb_fav
        FROM main_gold.mart_concerts_crossover
        WHERE COALESCE(total_plays, 0) >= 40 OR COALESCE(musicdb_albums, 0) >= 2 OR COALESCE(musicdb_favorites, 0) >= 1
        ORDER BY (COALESCE(musicdb_favorites, 0) * 180 + COALESCE(musicdb_albums, 0) * 60 + COALESCE(total_plays, 0)) DESC
        LIMIT 300
        """
    ).fetchall()
    con.close()

    out: list[dict] = []
    for anorm, name, plays, mdb_alb, mdb_fav in rows:
        if not anorm or anorm in ended_set or len(anorm) < 2:
            continue
        out.append({"artist_norm": anorm, "artist": name, "plays": int(plays), "mdb_alb": int(mdb_alb), "mdb_fav": int(mdb_fav)})
        if len(out) >= max_artists:
            break
    return out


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


def resolve_artist_ids(sp: SpotifyPublicClient, artists: list[dict]) -> dict[str, str]:
    """Resolve and locally cache exact `artist_norm -> spotify_artist_id`."""
    cache: dict[str, str] = {}
    if ARTIST_ID_CACHE.exists():
        try:
            cache = json.loads(ARTIST_ID_CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    missing = [a for a in artists if a["artist_norm"] not in cache]
    if missing:
        console.print(f"[cyan]Resolving Spotify artist IDs for {len(missing)} favorite artists (cached for future runs)...[/cyan]")
        resolved = 0
        for idx, a in enumerate(missing, 1):
            res = sp.get("search", {"q": f'artist:"{a["artist"]}"', "type": "artist", "market": "US", "limit": 5})
            items = (res.get("artists") or {}).get("items") or []
            best_id = ""
            # Exact normalized match first, preferring higher followers/popularity
            exact = [it for it in items if norm_text(it.get("name") or "") == a["artist_norm"]]
            if exact:
                exact.sort(key=lambda x: int(x.get("popularity") or 0), reverse=True)
                best_id = exact[0]["id"]
            cache[a["artist_norm"]] = best_id  # cache empty string too so misses aren't retried endlessly
            if best_id:
                resolved += 1
            if idx % 30 == 0 or idx == len(missing):
                console.print(f"  [{idx:3d}/{len(missing)}] Resolved {resolved} exact artist IDs")
            time.sleep(0.05)
        ARTIST_ID_CACHE.parent.mkdir(parents=True, exist_ok=True)
        ARTIST_ID_CACHE.write_text(json.dumps(cache, indent=2, ensure_ascii=False))
    return cache


def crawl_label_radar(
    lookback_days: int = 180,
    max_labels: int = 24,
    max_artists: int = 160,
    fetch_deezer: bool = True,
) -> list[dict]:
    today = datetime.date.today()
    cutoff = today - datetime.timedelta(days=lookback_days)
    future_cap = today + datetime.timedelta(days=45)
    y_start = cutoff.year
    y_end = future_cap.year
    year_filter = f"{y_start}-{y_end}" if y_start != y_end else f"{y_end}"

    sp = SpotifyPublicClient()

    # Track candidate spotify_album_id -> {"label_meta": dict | None, "from_artist": bool}
    candidates: dict[str, dict] = {}

    # 1. Sweep Top 28 Favorite Indie Labels
    watched_labels = load_watched_labels(max_labels=max_labels)
    console.print(
        f"[cyan]New Releases Radar (1/2 — Indie Labels):[/cyan] Watching [bold]{len(watched_labels)}[/bold] labels "
        f"since [bold]{cutoff.isoformat()}[/bold]..."
    )
    for idx, wl in enumerate(watched_labels, 1):
        q = f'label:"{wl["query"]}" year:{year_filter}'
        for offset in (0, 30):
            res = sp.get("search", {"q": q, "type": "album", "market": "US", "limit": 30, "offset": offset})
            items = (res.get("albums") or {}).get("items") or []
            if not items:
                break
            for alb in items:
                if alb.get("album_type") != "album" or int(alb.get("total_tracks") or 0) < 5:
                    continue
                title = alb.get("name") or ""
                if not title or NOISE_TITLE_RE.search(title) or EXTRA_NOISE_RE.search(title):
                    continue
                arts = alb.get("artists") or []
                if not arts or (arts[0].get("name") or "").lower() in ("various artists", "various"):
                    continue
                rdate = parse_release_date(alb.get("release_date"))
                if not rdate or rdate < cutoff or rdate > future_cap:
                    continue
                sid = alb.get("id")
                if sid:
                    entry = candidates.setdefault(sid, {"label_meta": None, "from_artist": False})
                    if not entry["label_meta"]:
                        entry["label_meta"] = wl
            if len(items) < 30:
                break
        if idx % 10 == 0 or idx == len(watched_labels):
            console.print(f"  [{idx:2d}/{len(watched_labels)}] Scanned up to {wl['display_label']} ({len(candidates)} candidates)")
        time.sleep(0.06)

    # 2. Sweep Top Active Favorite Artists
    watched_artists = load_watched_artists(max_artists=max_artists)
    artist_id_map = resolve_artist_ids(sp, watched_artists)
    valid_art = [(a, artist_id_map.get(a["artist_norm"])) for a in watched_artists if artist_id_map.get(a["artist_norm"])]
    console.print(
        f"[cyan]New Releases Radar (2/2 — Favorite Artists):[/cyan] Scanning [bold]{len(valid_art)}[/bold] active favorite artists..."
    )
    art_hits = 0
    for idx, (a, aid) in enumerate(valid_art, 1):
        res = sp.get(f"artists/{aid}/albums", {"include_groups": "album", "market": "US", "limit": 6})
        for alb in res.get("items") or []:
            if alb.get("album_type") != "album" or int(alb.get("total_tracks") or 0) < 5:
                continue
            title = alb.get("name") or ""
            if not title or NOISE_TITLE_RE.search(title) or EXTRA_NOISE_RE.search(title):
                continue
            rdate = parse_release_date(alb.get("release_date"))
            if not rdate or rdate < cutoff or rdate > future_cap:
                continue
            sid = alb.get("id")
            if sid:
                entry = candidates.setdefault(sid, {"label_meta": None, "from_artist": False})
                entry["from_artist"] = True
                art_hits += 1
        if idx % 40 == 0 or idx == len(valid_art):
            console.print(f"  [{idx:3d}/{len(valid_art)}] Found {art_hits} recent studio drops from your favorite artists")
        time.sleep(0.04)

    # 3. Batch hydrate via /v1/albums?ids=... to verify labels & pull exact metadata
    console.print(f"[cyan]Hydrating {len(candidates)} candidate albums via Spotify /v1/albums...[/cyan]")
    alb_history, art_history = load_user_history()
    preview_cache = load_preview_cache()

    all_ids = list(candidates.keys())
    verified: dict[str, dict] = {}

    for i in range(0, len(all_ids), 20):
        batch = all_ids[i : i + 20]
        res = sp.get("albums", {"ids": ",".join(batch), "market": "US"})
        for alb in res.get("albums") or []:
            if not alb:
                continue
            sid = alb.get("id") or ""
            cmeta = candidates.get(sid) or {}
            wl = cmeta.get("label_meta")
            from_artist = bool(cmeta.get("from_artist"))
            actual_label = (alb.get("label") or "").strip()
            if STOCK_LABEL_RE.search(actual_label):
                continue

            # Check whether it genuinely matched a watched indie label
            label_ok = False
            if wl:
                vpat = wl.get("verify_re") or ""
                if actual_label and (not vpat or re.search(vpat, actual_label, re.I)):
                    label_ok = True

            if not label_ok and not from_artist:
                continue

            title = (alb.get("name") or "").strip()
            arts = alb.get("artists") or []
            if not title or not arts or NOISE_TITLE_RE.search(title) or EXTRA_NOISE_RE.search(title):
                continue
            artist = (arts[0].get("name") or "").strip()
            if artist.lower() in ("various artists", "various"):
                continue

            rdate = parse_release_date(alb.get("release_date"))
            if not rdate or rdate < cutoff or rdate > future_cap:
                continue

            anorm = norm_text(artist)
            alnorm = core_album_norm(title)
            if not anorm or not alnorm:
                continue
            key = f"{anorm}::{alnorm}"

            source_kind = "both" if (label_ok and from_artist) else ("artist" if from_artist else "label")
            if key in verified:
                if verified[key]["source_kind"] != source_kind:
                    verified[key]["source_kind"] = "both"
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
                "source_kind": source_kind,
                "watched_label": (wl.get("display_label") if label_ok and wl else actual_label) or "",
                "spotify_label": actual_label,
                "label_musicdb_count": int(wl.get("musicdb_count") or 0) if (label_ok and wl) else 0,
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
        time.sleep(0.06)

    rows = sorted(
        verified.values(),
        key=lambda r: (r["release_date"], r["source_kind"] in ("artist", "both"), r["artist_plays"], r["popularity"]),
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
            ("source_kind", pa.string()),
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
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), OUT_PATH, compression="zstd")

    unheard_n = sum(1 for r in rows if r["is_unheard"])
    art_n = sum(1 for r in rows if r["source_kind"] in ("artist", "both"))
    lbl_n = sum(1 for r in rows if r["source_kind"] in ("label", "both"))
    console.print(
        f"[bold green]Saved {len(rows)} verified new releases[/bold green] "
        f"({unheard_n} unheard · {art_n} from favorite artists · {lbl_n} from watched indie labels) → {OUT_PATH}"
    )

    t = Table(title=f"Newest Studio Drops (Last {lookback_days} Days)", show_lines=False)
    t.add_column("Date", style="cyan")
    t.add_column("Artist — Album", style="bold")
    t.add_column("Feed", style="magenta")
    t.add_column("Label", style="green")
    t.add_column("Status")
    for r in rows[:15]:
        st = "[green]UNHEARD[/green]" if r["is_unheard"] else "[dim]Heard[/dim]"
        t.add_row(r["release_date"], f"{r['artist']} — {r['album']}", r["source_kind"], r["watched_label"][:22], st)
    console.print(t)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Sonic Lake — New Releases Radar (Favorite Artists + Indie Labels)")
    parser.add_argument("--lookback-days", type=int, default=180)
    parser.add_argument("--max-labels", type=int, default=24)
    parser.add_argument("--max-artists", type=int, default=160)
    parser.add_argument("--no-deezer", action="store_true")
    args = parser.parse_args()
    crawl_label_radar(
        lookback_days=args.lookback_days,
        max_labels=args.max_labels,
        max_artists=args.max_artists,
        fetch_deezer=not args.no_deezer,
    )


if __name__ == "__main__":
    main()
