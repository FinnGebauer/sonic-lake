"""Shared non-studio album & re-release filters for Sonic Lake.

Used across:
  - `ml/ranker.py` (Discover 5-Tower Crate)
  - `backend/app/main.py` (`/api/label-radar`, `/api/rediscovery`)
  - `pipelines/crawl_label_radar.py` (Friday New Releases Radar)

Carefully avoids false positives on real studio titles containing the verb
"live" (e.g. "How Will I Live Without a Body?", "Live Through This").
"""

from __future__ import annotations

import re

# Live albums, concert recordings, sessions, compilations, greatest hits, soundtracks
NON_STUDIO_RE = re.compile(
    r"("
    # Explicit live/concert/session markers in parens/brackets or after punctuation or at end of title
    r"[\(\[][^\)\]]*\b(live|unplugged|concerts?|sessions?|demos?|instrumentals?|karaoke|commentary|remixes|bootleg|b-?sides?|rarities)\b[^\)\]]*[\)\]]"
    r"|[:\-–—]\s*live\b"
    r"|\btour\s+live\b"
    r"|\blive\s*(?:\d{2,4}|'\d{2})\b"
    r"|\blive\s+(?:at|in|from|on|versions?|drugs?|sessions?|album|concert|recording|bootleg|wcoz|bbc|kexp)\b"
    r"|^(?:live\b\s+(?:at|in|from|on|versions?|drugs?|sessions?|album|concert|recording|bootleg|wcoz))"
    r"|\blive\s*$"
    r"|\bmtv\s+.*\blive\b"
    r"|\bun-?unplugged\b"
    r"|\bunplugged\b"
    r"|\bin\s+concert\b"
    r"|\bfull\s+concert\b"
    r"|\bmusic\s+concerts?\b"
    r"|\bselections\s+from\b"
    r"|\b(bbc|peel|radio\s*1|kexp|daytrotter|audiotree|tiny\s+desk)\s+sessions?\b"
    r"|\b(audiotree|daytrotter|tiny\s+desk)\b"
    # City, Country/State, Year live release titles (e.g. "Auckland, New Zealand, 2020")
    r"|^[A-Za-zÀ-ÿ\s.\-']+,\s+[A-Za-zÀ-ÿ\s.\-']+,\s+(?:19\d{2}|20\d{2})$"
    # Compilations, anthologies, box sets, b-sides, soundtracks, instrumentals, holiday/christmas
    r"|\b(greatest\s+hits|best\s+of|the\s+very\s+best|anthology|box\s*set|b-?sides?|rarities|singles\s+collection|compilation)\b"
    r"|\bcomplete\s+(sessions|recordings|collection|discography|works)\b"
    r"|\b(original\s+motion\s+picture|motion\s+picture\s+soundtrack|original\s+soundtrack|original\s+score|soundtrack)\b"
    r"|\b(karaoke|commentary|instrumental\s+version|instrumentals|demos?\s*&\s*rarities)\b"
    r"|\b(christmas\s+album|holiday\s+edition|holiday\s+sessions?)\b"
    r")",
    re.I,
)

# Re-releases, remasters, deluxe/anniversary/expanded/reissue editions
RERELEASE_RE = re.compile(
    r"("
    r"\b(remaster(?:ed)?|reissue|re-?issue|re-?recorded|redux|revisited|anniversary|super\s+deluxe|deluxe|expanded|"
    r"bonus\s+tracks?|special\s+edition|collector'?s?\s+edition|tour\s+edition|stripped|acoustic\s+version|acoustic\s+sessions?|"
    r"mono\s+edition|stereo\s+edition|mono\s+mix|remix(?:es)?\s+edition)\b"
    r"|\b\d+(?:th|st|nd|rd)\s+anniversary\b"
    r")",
    re.I,
)

_COPYRIGHT_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


def is_non_studio_album(title: str | None) -> bool:
    """True for live albums, compilations, greatest hits, soundtracks, sessions, karaoke/instrumentals."""
    if not title:
        return False
    return bool(NON_STUDIO_RE.search(title.strip()))


def is_rerelease_title(title: str | None) -> bool:
    """True for remasters, deluxe/expanded/anniversary reissues, and stripped/remix re-editions."""
    if not title:
        return False
    return bool(RERELEASE_RE.search(title.strip()))


def is_archival_copyright(release_year: int | None, copyrights: list[dict] | None, max_gap_years: int = 2) -> bool:
    """Detect unlabeled Spotify re-releases where ℗/© copyright year is >=2y older than release_date."""
    if not release_year or not copyrights:
        return False
    years: list[int] = []
    for c in copyrights:
        txt = (c.get("text") or "") if isinstance(c, dict) else str(c)
        for m in _COPYRIGHT_YEAR_RE.findall(txt):
            y = int(m)
            if 1950 <= y <= release_year:
                years.append(y)
    if not years:
        return False
    earliest = min(years)
    return (release_year - earliest) >= max_gap_years
