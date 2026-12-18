"""Shared Unicode-safe text and album normalization contract for Sonic Lake.

Kept strictly identical to `dbt/macros/normalize.sql` and verified by `tests/test_core.py`
so Python pipelines, ML scripts, and dbt SQL models always compute the exact same keys.
"""

from __future__ import annotations

import re
import unicodedata

EDITION_PARENS_RE = re.compile(
    r"\s*[\(\[][^\)\]]*(deluxe|expanded|remaster|anniversary|reissue|bonus|edition|explicit|clean|version)[^\)\]]*[\)\]]",
    re.I,
)
EDITION_SUFFIX_RE = re.compile(
    r"\s*[-–:]\s*(deluxe|expanded|remaster|anniversary|reissue|special|bonus).*$",
    re.I,
)
NON_ALNUM_RE = re.compile(r"[^\w]+|_", re.UNICODE)


def strip_accents(s: str) -> str:
    """NFKD-decompose and strip combining diacritical marks (mirrors DuckDB strip_accents)."""
    decomposed = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def norm_text(s: str | None) -> str:
    """Lowercase, strip accents, and collapse non-alphanumeric Unicode runs to single spaces."""
    if not s:
        return ""
    cleaned = strip_accents(s).lower()
    return NON_ALNUM_RE.sub(" ", cleaned).strip()


def core_album_norm(s: str | None) -> str:
    """Strip edition/deluxe/remaster qualifiers while preserving meaningful parenthetical titles."""
    if not s:
        return ""
    base = strip_accents(s).lower()
    base = EDITION_PARENS_RE.sub(" ", base)
    base = EDITION_SUFFIX_RE.sub(" ", base)
    return NON_ALNUM_RE.sub(" ", base).strip()


def make_canonical_key(artist: str | None, album: str | None) -> str | None:
    """Build canonical `artist_norm::album_norm` key, returning None if either side is empty."""
    an = norm_text(artist)
    al = core_album_norm(album)
    if not an or not al:
        return None
    return f"{an}::{al}"
