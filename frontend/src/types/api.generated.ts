/*
 * AUTO-GENERATED from FastAPI OpenAPI 3.1 schema — DO NOT EDIT BY HAND.
 * Regenerate with: make gen-types
 */

export interface AddAlbumReq {
  spotify_album_id?: string | null;
  canonical_album_key?: string | null;
  artist?: string;
  album?: string;
}

export interface AllConcertEventItem {
  venue: string;
  venue_group: string;
  event_date: string;
  event_time: string;
  title: string;
  subtitle: string;
  genre: string;
  ticket_status: string;
  image_url: string;
  event_url?: string | null;
  ticket_url?: string | null;
  calendar_status: string;
  calendar_conflicts?: CalendarSlot[];
  calendar_notes?: CalendarSlot[];
}

export interface CalendarSlot {
  calendar: string;
  title: string;
  title_norm: string;
  location: string;
  all_day: boolean;
  start_time: string;
  end_time: string;
  evening_conflict: boolean;
}

export interface ConcertMatchItem {
  show_id: string;
  venue: string;
  venue_group: string;
  event_date: string;
  event_time: string;
  title: string;
  subtitle: string;
  ticket_status: string;
  image_url: string;
  event_url?: string | null;
  ticket_url?: string | null;
  matched_artist: string;
  artist_norm: string;
  match_tier: string;
  priority: number;
  plays: number;
  seen_live: boolean;
  times_seen_live: number;
  musicdb_albums: number;
  musicdb_favs: number;
  is_unheard_rec: boolean;
  rsvp_status?: string | null;
  calendar_status: string;
  calendar_conflicts?: CalendarSlot[];
  calendar_notes?: CalendarSlot[];
  calendar_match?: CalendarSlot | null;
  same_night_clashes?: SameNightClash[];
}

export interface ConcertRsvpReq {
  show_id: string;
  status: "ticket" | "interested" | "cant_go" | "hidden" | "clear";
  artist?: string | null;
  venue?: string | null;
  event_date?: string | null;
}

export interface ConcertRsvpResponse {
  ok: boolean;
  show_id: string;
  status: string;
}

export interface ConcertVenueCount {
  name: string;
  count: number;
}

export interface CopenhagenToursRefreshResponse {
  ok: boolean;
  all_count: number;
  matched_count: number;
}

export interface CopenhagenToursResponse {
  matched_count: number;
  total_matched?: number;
  all_count: number;
  wishlist_count: number;
  ticket_count: number;
  interested_count: number;
  clash_days: number;
  venues: ConcertVenueCount[];
  updated_at?: string | null;
  calendar_synced_at?: string | null;
  past_unlogged: PastUnloggedShow[];
  matches: ConcertMatchItem[];
  all_events: AllConcertEventItem[];
}

export interface CreatePlaylistReq {
  name: string;
  description?: string;
  public?: boolean;
}

export interface DataFreshnessItem {
  name: string;
  exists: boolean;
  size_bytes: number;
  updated_at?: string | null;
}

export interface ForgottenPlaylistReq {
  mode?: "top" | "rotating" | "deep_cut" | "mood" | "evergreen" | "flash";
  album_count?: number;
  full_albums?: boolean;
  tracks_per_album?: number | null;
  clap_sequence?: boolean;
  update_in_place?: boolean;
  smart_skip_unchanged?: boolean;
  playlist_name?: string;
  dry_run?: boolean;
}

export interface HTTPValidationError {
  detail?: ValidationError[];
}

export interface HealthResponse {
  status: "ok";
  version: string;
  deduped_listens: number;
  canonical_albums: number;
  musicdb_albums: number;
  unheard_albums: number;
  artists_seen_live: number;
  scene_graph_edges: number;
  clap_embedded: number;
  ppr_artists: number;
  item2vec_artists: number;
  vault_albums: number;
  vault_lossless: number;
}

export interface IntegrationsStatus {
  duckdb_ready: boolean;
  state_db_ready: boolean;
  vault_dir_exists: boolean;
  vault_library_exists: boolean;
  frontend_dist_exists: boolean;
  spotify_configured: boolean;
  listenbrainz_token_configured: boolean;
}

export interface LabelCountItem {
  name: string;
  count: number;
}

export interface LabelRadarItem {
  canonical_album_key: string;
  artist: string;
  album: string;
  source_kind: string;
  watched_label?: string | null;
  spotify_label?: string | null;
  label_musicdb_count: number;
  release_date?: string | null;
  release_year: number;
  total_tracks: number;
  popularity: number;
  spotify_album_id: string;
  spotify_url: string;
  bandcamp_url?: string | null;
  bandcamp_only: boolean;
  on_bandcamp_wishlist: boolean;
  cover_url?: string | null;
  deezer_album_id?: number | null;
  is_unheard: boolean;
  in_musicdb: boolean;
  album_plays: number;
  artist_plays: number;
  triage_status?: string | null;
}

export interface LabelRadarRefreshResponse {
  ok: boolean;
  count: number;
  unheard_count: number;
}

export interface LabelRadarResponse {
  count: number;
  total: number;
  unheard_count: number;
  known_artist_count: number;
  artist_count: number;
  label_count: number;
  labels: LabelCountItem[];
  updated_at?: string | null;
  items: LabelRadarItem[];
}

export interface LogAttendedReq {
  show_id: string;
  artist: string;
  venue?: string;
  event_date?: string;
  rating?: number | null;
  notes?: string;
}

export interface LogAttendedResponse {
  ok: boolean;
  show_id: string;
  artist: string;
  artist_norm: string;
}

export interface LogIssue {
  timestamp: string;
  level: string;
  logger: string;
  message: string;
  error?: string | null;
}

export interface MissedByFavoriteItem {
  canonical_album_key: string;
  artist: string;
  album: string;
  year?: number | null;
  popularity?: number | null;
  label: string;
  spotify_album_id?: string | null;
  spotify_url?: string | null;
  cover_url?: string | null;
  deezer_album_id?: number | null;
  has_clap: boolean;
  artist_plays: number;
  musicdb_albums: number;
  on_bandcamp_wishlist: boolean;
  bandcamp_url?: string | null;
  why: string;
  triage_status?: string | null;
}

export interface MusicDbAlbum {
  canonical_album_key: string;
  musicdb_year?: number | null;
  rank?: number | null;
  artist: string;
  album: string;
  rating?: number | null;
  orig_rating_10?: number | null;
  is_favorite: boolean;
  genres: string;
  country: string;
  label: string;
  notes: string;
  total_plays: number;
  release_year_plays: number;
  post_year_plays: number;
  active_years: number;
  last_played: string;
  archetype: string;
  staying_power: "true_classic" | "sleeper" | "faded_hype" | "recent" | "steady";
  seen_live: boolean;
  owned_vault: boolean;
  vault_album_id?: string | null;
  vault_lossless?: boolean;
  vault_format?: string | null;
  cover_url: string;
  deezer_album_id?: number | null;
}

export interface MusicDbGenreCount {
  name: string;
  count: number;
}

export interface MusicDbResponse {
  summary: MusicDbSummary;
  items: MusicDbAlbum[];
}

export interface MusicDbSummary {
  total_albums: number;
  years: number[];
  true_classics: number;
  sleepers: number;
  faded_hype: number;
  owned_count: number;
  top_genres: MusicDbGenreCount[];
}

export interface OpenUrlReq {
  url: string;
}

export interface PastUnloggedShow {
  show_id: string;
  artist: string;
  venue: string;
  event_date: string;
}

export interface PreviewResponse {
  deezer_album_id: number;
  cover: string;
  tracks: PreviewTrack[];
}

export interface PreviewTrack {
  id: number;
  title: string;
  duration: number;
  preview: string;
}

export interface PromoteAlbumReq {
  spotify_album_id?: string | null;
  canonical_album_key?: string | null;
  target_playlist_id: string;
  artist?: string;
  album?: string;
}

export interface RecommendationItem {
  canonical_album_key: string;
  artist_norm: string;
  artist: string;
  album: string;
  release_year?: number | null;
  era_bucket?: string | null;
  popularity?: number | null;
  label?: string | null;
  genres?: string | null;
  discovery_sources?: string | null;
  spotify_url?: string | null;
  has_previews?: boolean;
  cover_url?: string | null;
  candidate_pool?: string | null;
  clap_score?: number | null;
  closest_fav?: string | null;
  ppr_score?: number | null;
  ppr_provenance?: string | null;
  i2v_score?: number | null;
  tag_score?: number | null;
  twin_score?: number | null;
  twin_reason?: string | null;
  hybrid_score: number;
  why: string;
  triage_status?: string | null;
  deezer_album_id?: number | null;
  has_clap?: boolean;
  on_bandcamp_wishlist?: boolean;
  bandcamp_url?: string | null;
}

export interface RecommendationsResponse {
  count: number;
  items: RecommendationItem[];
  positive_signals: number;
  outcome_signals: number;
  dismissed_signals: number;
}

export interface RediscoveryResponse {
  missed_by_favorites: MissedByFavoriteItem[];
}

export interface RemoveAlbumReq {
  track_uris: string[];
  mark_heard_keys?: string[];
  bounced_keys?: string[];
}

export interface SafeConfigSchema {
  data_dir: string;
  duckdb_path: string;
  state_db_path: string;
  vault_dir: string;
  vault_library_dir: string;
  cache_dir: string;
  log_dir: string;
  frontend_dist_dir: string;
  config_file?: string | null;
  listenbrainz_user: string;
  bandcamp_user: string;
  host: string;
  port: number;
}

export interface SameNightClash {
  show_id: string;
  matched_artist: string;
  venue: string;
  rsvp_status?: string | null;
  on_calendar: boolean;
}

export interface ScrobbleRequest {
  track_id: string;
  mode?: string;
  listened_at?: number | null;
}

export interface ShutdownResponse {
  ok: boolean;
  message: string;
}

export interface SystemStatusResponse {
  status: "ok" | "degraded";
  version: string;
  started_at: string;
  uptime_s: number;
  config: SafeConfigSchema;
  integrations: IntegrationsStatus;
  data_freshness: DataFreshnessItem[];
  log_file: string;
  recent_issue_count: number;
  recent_issues: LogIssue[];
}

export interface TriageReq {
  canonical_album_key: string;
  status: "queued" | "heard" | "dismissed" | "staged_musicdb" | "sent_to_spotify" | "clear";
  artist?: string | null;
  album?: string | null;
}

export interface TriageResponse {
  ok: boolean;
  canonical_album_key: string;
  status: string;
}

export interface ValidationError {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}

export interface VaultAlbum {
  vault_album_id: string;
  canonical_album_key: string;
  artist: string;
  album: string;
  year?: number | null;
  folder_rel: string;
  track_count: number;
  total_duration_s: number;
  total_bytes: number;
  primary_format: string;
  is_lossless: boolean;
  bit_depth: number;
  sample_rate: number;
  format_badge: string;
  cover_url: string;
  extras?: VaultExtraItem[];
  booklet_count: number;
  added_at: number;
  tracks?: VaultTrack[];
  plays: number;
  in_musicdb: boolean;
  is_fav: boolean;
  archetype: string;
  last_played: string;
  seen_live: boolean;
  label: string;
  genres: string;
  has_clap: boolean;
}

export interface VaultAuditBuyRipCandidate {
  canonical_album_key: string;
  artist: string;
  album: string;
  plays: number;
  active_years: number;
  in_musicdb: boolean;
  is_fav: boolean;
  archetype: string;
  label: string;
  year?: number | null;
  cover_url: string;
  bandcamp_url: string;
  in_bandcamp_collection: boolean;
  priority: number;
}

export interface VaultAuditCandidate {
  canonical_album_key: string;
  artist: string;
  album: string;
  plays: number;
  active_years: number;
  in_musicdb: boolean;
  is_fav: boolean;
  archetype: string;
  label: string;
  year?: number | null;
  cover_url: string;
  bandcamp_url: string;
  in_bandcamp_collection: boolean;
}

export interface VaultAuditResponse {
  scores: VaultAuditScores;
  mp3_upgrades: VaultMp3UpgradeItem[];
  bandcamp_missing_high_signal: VaultAuditCandidate[];
  bandcamp_quiet_nyp_count: number;
  buy_or_rip_next: VaultAuditBuyRipCandidate[];
}

export interface VaultAuditScores {
  vault_albums: number;
  vault_lossless: number;
  vault_lossless_pct: number;
  musicdb_owned: number;
  musicdb_total: number;
  musicdb_pct: number;
  fav_owned: number;
  fav_total: number;
  fav_pct: number;
  top100_owned: number;
  top100_total: number;
  evergreen_owned: number;
  evergreen_total: number;
  evergreen_pct: number;
}

export interface VaultExtraItem {
  idx: number;
  name: string;
  kind: string;
  size_bytes: number;
  url: string;
}

export interface VaultLibraryResponse {
  summary: VaultSummary;
  albums: VaultAlbum[];
}

export interface VaultMp3UpgradeItem {
  vault_album_id: string;
  canonical_album_key: string;
  artist: string;
  album: string;
  year?: number | null;
  format_badge: string;
  plays: number;
  is_fav: boolean;
  in_musicdb: boolean;
  cover_url: string;
  bandcamp_url: string;
}

export interface VaultRescanResponse {
  ok: boolean;
  albums: number;
  tracks: number;
}

export interface VaultScrobbleResponse {
  ok: boolean;
  skipped?: boolean;
  status_code?: number | null;
  mode?: string | null;
  reason?: string | null;
}

export interface VaultSummary {
  total_albums: number;
  lossless_count: number;
  lossy_count: number;
  total_tracks: number;
  total_bytes: number;
  total_duration_s: number;
  vault_path: string;
  inbox_path: string;
  listenbrainz_scrobble_ready: boolean;
}

export interface VaultTrack {
  id: string;
  disc_num: number;
  track_num: number;
  title: string;
  artist: string;
  duration_s: number;
  codec: string;
  bit_depth: number;
  sample_rate: number;
  bitrate_kbps: number;
  size_bytes: number;
  stream_url: string;
  preview: string;
}

export interface VaultVibeRequest {
  prompt: string;
  top_k?: number;
}

export interface VibeItem {
  canonical_album_key: string;
  artist: string;
  artist_norm: string;
  album: string;
  year: number;
  in_musicdb: boolean;
  plays: number;
  unheard: boolean;
  label?: string | null;
  popularity?: number | null;
  cover_url?: string | null;
  deezer_album_id?: number | null;
  spotify_url?: string | null;
  has_clap: boolean;
  on_bandcamp_wishlist: boolean;
  bandcamp_url?: string | null;
  why: string;
  triage_status?: string | null;
  vibe_score: number;
}

export interface VibeReq {
  prompt: string;
  unheard_only?: boolean;
  top_k?: number;
}

export interface VibeResponse {
  prompt: string;
  concepts: string[];
  items: VibeItem[];
}
