"""Typed Pydantic response contracts for Sonic Lake's FastAPI endpoints.

These models enforce runtime response validation, prevent accidental leakage of
internal fields, and drive FastAPI's `/openapi.json` spec for Phase 2 TypeScript
type generation (`openapi-typescript`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# =============================================================================
# Health & System Diagnostics
# =============================================================================


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    deduped_listens: int
    canonical_albums: int
    musicdb_albums: int
    unheard_albums: int
    artists_seen_live: int
    scene_graph_edges: int
    clap_embedded: int
    ppr_artists: int
    item2vec_artists: int
    vault_albums: int
    vault_lossless: int


class ShutdownResponse(BaseModel):
    ok: bool
    message: str


class SafeConfigSchema(BaseModel):
    data_dir: str
    duckdb_path: str
    state_db_path: str
    vault_dir: str
    vault_library_dir: str
    cache_dir: str
    log_dir: str
    frontend_dist_dir: str
    config_file: str | None = None
    listenbrainz_user: str
    bandcamp_user: str
    host: str
    port: int


class IntegrationsStatus(BaseModel):
    duckdb_ready: bool
    state_db_ready: bool
    vault_dir_exists: bool
    vault_library_exists: bool
    frontend_dist_exists: bool
    spotify_configured: bool
    listenbrainz_token_configured: bool


class DataFreshnessItem(BaseModel):
    name: str
    exists: bool
    size_bytes: int
    updated_at: str | None = None


class LogIssue(BaseModel):
    timestamp: str
    level: str
    logger: str
    message: str
    error: str | None = None


class SystemStatusResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    started_at: str
    uptime_s: float
    config: SafeConfigSchema
    integrations: IntegrationsStatus
    data_freshness: list[DataFreshnessItem]
    log_file: str
    recent_issue_count: int
    recent_issues: list[LogIssue]


# =============================================================================
# Owned Local Music Vault (/api/vault/*)
# =============================================================================


class VaultExtraItem(BaseModel):
    idx: int
    name: str
    kind: str
    size_bytes: int
    url: str


class VaultTrack(BaseModel):
    id: str
    disc_num: int
    track_num: int
    title: str
    artist: str
    duration_s: float
    codec: str
    bit_depth: int
    sample_rate: int
    bitrate_kbps: int
    size_bytes: int
    stream_url: str
    preview: str


class VaultAlbum(BaseModel):
    vault_album_id: str
    canonical_album_key: str
    artist: str
    album: str
    year: int | None = None
    folder_rel: str
    track_count: int
    total_duration_s: float
    total_bytes: int
    primary_format: str
    is_lossless: bool
    bit_depth: int
    sample_rate: int
    format_badge: str
    cover_url: str
    extras: list[VaultExtraItem] = Field(default_factory=list)
    booklet_count: int
    added_at: float
    tracks: list[VaultTrack] = Field(default_factory=list)
    plays: int
    in_musicdb: bool
    is_fav: bool
    archetype: str
    last_played: str
    seen_live: bool
    label: str
    genres: str
    has_clap: bool


class VaultSummary(BaseModel):
    total_albums: int
    lossless_count: int
    lossy_count: int
    total_tracks: int
    total_bytes: int
    total_duration_s: float
    vault_path: str
    inbox_path: str
    listenbrainz_scrobble_ready: bool


class VaultLibraryResponse(BaseModel):
    summary: VaultSummary
    albums: list[VaultAlbum]


class VaultRescanResponse(BaseModel):
    ok: bool
    albums: int
    tracks: int


class VaultScrobbleResponse(BaseModel):
    ok: bool
    skipped: bool = False
    status_code: int | None = None
    mode: str | None = None
    reason: str | None = None


class VaultAuditScores(BaseModel):
    vault_albums: int
    vault_lossless: int
    vault_lossless_pct: float
    musicdb_owned: int
    musicdb_total: int
    musicdb_pct: float
    fav_owned: int
    fav_total: int
    fav_pct: float
    top100_owned: int
    top100_total: int
    evergreen_owned: int
    evergreen_total: int
    evergreen_pct: float


class VaultAuditCandidate(BaseModel):
    canonical_album_key: str
    artist: str
    album: str
    plays: int
    active_years: int
    in_musicdb: bool
    is_fav: bool
    archetype: str
    label: str
    year: int | None = None
    cover_url: str
    bandcamp_url: str
    in_bandcamp_collection: bool


class VaultAuditBuyRipCandidate(VaultAuditCandidate):
    priority: int


class VaultMp3UpgradeItem(BaseModel):
    vault_album_id: str
    canonical_album_key: str
    artist: str
    album: str
    year: int | None = None
    format_badge: str
    plays: int
    is_fav: bool
    in_musicdb: bool
    cover_url: str
    bandcamp_url: str


class VaultAuditResponse(BaseModel):
    scores: VaultAuditScores
    mp3_upgrades: list[VaultMp3UpgradeItem]
    bandcamp_missing_high_signal: list[VaultAuditCandidate]
    bandcamp_quiet_nyp_count: int
    buy_or_rip_next: list[VaultAuditBuyRipCandidate]


# =============================================================================
# Copenhagen Concerts (/api/concerts/*, /api/copenhagen-tours*)
# =============================================================================


class ConcertRsvpResponse(BaseModel):
    ok: bool
    show_id: str
    status: str


class LogAttendedResponse(BaseModel):
    ok: bool
    show_id: str
    artist: str
    artist_norm: str


class CalendarSlot(BaseModel):
    calendar: str
    title: str
    title_norm: str
    location: str
    all_day: bool
    start_time: str
    end_time: str
    evening_conflict: bool


class SameNightClash(BaseModel):
    show_id: str
    matched_artist: str
    venue: str
    rsvp_status: str | None = None
    on_calendar: bool


class ConcertMatchItem(BaseModel):
    show_id: str
    venue: str
    venue_group: str
    event_date: str
    event_time: str
    title: str
    subtitle: str
    ticket_status: str
    image_url: str
    event_url: str | None = None
    ticket_url: str | None = None
    matched_artist: str
    artist_norm: str
    match_tier: str
    priority: int
    plays: int
    seen_live: bool
    times_seen_live: int
    musicdb_albums: int
    musicdb_favs: int
    is_unheard_rec: bool
    rsvp_status: str | None = None
    calendar_status: str
    calendar_conflicts: list[CalendarSlot] = Field(default_factory=list)
    calendar_notes: list[CalendarSlot] = Field(default_factory=list)
    calendar_match: CalendarSlot | None = None
    same_night_clashes: list[SameNightClash] = Field(default_factory=list)


class ConcertVenueCount(BaseModel):
    name: str
    count: int


class PastUnloggedShow(BaseModel):
    show_id: str
    artist: str
    venue: str
    event_date: str


class AllConcertEventItem(BaseModel):
    venue: str
    venue_group: str
    event_date: str
    event_time: str
    title: str
    subtitle: str
    genre: str
    ticket_status: str
    image_url: str
    event_url: str | None = None
    ticket_url: str | None = None
    calendar_status: str
    calendar_conflicts: list[CalendarSlot] = Field(default_factory=list)
    calendar_notes: list[CalendarSlot] = Field(default_factory=list)


class CopenhagenToursResponse(BaseModel):
    matched_count: int
    total_matched: int = 0
    all_count: int
    wishlist_count: int
    ticket_count: int
    interested_count: int
    clash_days: int
    venues: list[ConcertVenueCount]
    updated_at: str | None = None
    calendar_synced_at: str | None = None
    past_unlogged: list[PastUnloggedShow]
    matches: list[ConcertMatchItem]
    all_events: list[AllConcertEventItem]


class CopenhagenToursRefreshResponse(BaseModel):
    ok: bool
    all_count: int
    matched_count: int


# =============================================================================
# Discover (/api/triage, /api/recommendations, /api/preview, /api/vibe,
#           /api/label-radar*, /api/rediscovery)
# =============================================================================


class TriageResponse(BaseModel):
    ok: bool
    canonical_album_key: str
    status: str


class RecommendationItem(BaseModel):
    canonical_album_key: str
    artist_norm: str
    artist: str
    album: str
    release_year: int | None = None
    era_bucket: str | None = None
    popularity: int | None = None
    label: str | None = None
    genres: str | None = None
    discovery_sources: str | None = None
    spotify_url: str | None = None
    has_previews: bool = False
    cover_url: str | None = None
    candidate_pool: str | None = None
    clap_score: float | None = None
    closest_fav: str | None = None
    ppr_score: float | None = None
    ppr_provenance: str | None = None
    i2v_score: float | None = None
    tag_score: float | None = None
    twin_score: float | None = None
    twin_reason: str | None = None
    hybrid_score: float
    why: str
    triage_status: str | None = None
    deezer_album_id: int | None = None
    has_clap: bool = False
    on_bandcamp_wishlist: bool = False
    bandcamp_url: str | None = None


class RecommendationsResponse(BaseModel):
    count: int
    items: list[RecommendationItem]
    positive_signals: int
    outcome_signals: int
    dismissed_signals: int


class PreviewTrack(BaseModel):
    id: int
    title: str
    duration: int
    preview: str


class PreviewResponse(BaseModel):
    deezer_album_id: int
    cover: str
    tracks: list[PreviewTrack]


class VibeItem(BaseModel):
    canonical_album_key: str
    artist: str
    artist_norm: str
    album: str
    year: int
    in_musicdb: bool
    plays: int
    unheard: bool
    label: str | None = None
    popularity: int | None = None
    cover_url: str | None = None
    deezer_album_id: int | None = None
    spotify_url: str | None = None
    has_clap: bool
    on_bandcamp_wishlist: bool
    bandcamp_url: str | None = None
    why: str
    triage_status: str | None = None
    vibe_score: float


class VibeResponse(BaseModel):
    prompt: str
    concepts: list[str]
    items: list[VibeItem]


class LabelCountItem(BaseModel):
    name: str
    count: int


class LabelRadarItem(BaseModel):
    canonical_album_key: str
    artist: str
    album: str
    source_kind: str
    watched_label: str | None = None
    spotify_label: str | None = None
    label_musicdb_count: int
    release_date: str | None = None
    release_year: int
    total_tracks: int
    popularity: int
    spotify_album_id: str
    spotify_url: str
    bandcamp_url: str | None = None
    bandcamp_only: bool
    on_bandcamp_wishlist: bool
    cover_url: str | None = None
    deezer_album_id: int | None = None
    is_unheard: bool
    in_musicdb: bool
    album_plays: int
    artist_plays: int
    triage_status: str | None = None


class LabelRadarResponse(BaseModel):
    count: int
    total: int
    unheard_count: int
    known_artist_count: int
    artist_count: int
    label_count: int
    labels: list[LabelCountItem]
    updated_at: str | None = None
    items: list[LabelRadarItem]


class LabelRadarRefreshResponse(BaseModel):
    ok: bool
    count: int
    unheard_count: int


class MissedByFavoriteItem(BaseModel):
    canonical_album_key: str
    artist: str
    album: str
    year: int | None = None
    popularity: int | None = None
    label: str
    spotify_album_id: str | None = None
    spotify_url: str | None = None
    cover_url: str | None = None
    deezer_album_id: int | None = None
    has_clap: bool
    artist_plays: int
    musicdb_albums: int
    on_bandcamp_wishlist: bool
    bandcamp_url: str | None = None
    why: str
    triage_status: str | None = None


class RediscoveryResponse(BaseModel):
    missed_by_favorites: list[MissedByFavoriteItem]


# =============================================================================
# MusicDB Archive Viewer & Staying Power (/api/musicdb)
# =============================================================================


class MusicDbGenreCount(BaseModel):
    name: str
    count: int


class MusicDbAlbum(BaseModel):
    canonical_album_key: str
    musicdb_year: int | None = None
    rank: int | None = None
    artist: str
    album: str
    rating: float | None = None
    orig_rating_10: float | None = None
    is_favorite: bool
    genres: str
    country: str
    label: str
    notes: str
    total_plays: int
    release_year_plays: int
    post_year_plays: int
    active_years: int
    last_played: str
    archetype: str
    staying_power: Literal["true_classic", "sleeper", "faded_hype", "recent", "steady"]
    seen_live: bool
    owned_vault: bool
    vault_album_id: str | None = None
    vault_lossless: bool = False
    vault_format: str | None = None
    cover_url: str
    deezer_album_id: int | None = None


class MusicDbSummary(BaseModel):
    total_albums: int
    years: list[int]
    true_classics: int
    sleepers: int
    faded_hype: int
    owned_count: int
    top_genres: list[MusicDbGenreCount]


class MusicDbResponse(BaseModel):
    summary: MusicDbSummary
    items: list[MusicDbAlbum]
