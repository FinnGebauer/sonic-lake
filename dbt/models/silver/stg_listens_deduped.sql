-- Deduplicates dual scrobbles (Last.fm importer + live Spotify within 90s)
-- and applies deterministic manual album aliases from seeds/album_aliases.csv.

with raw as (
    select
        listened_at,
        inserted_at,
        recording_msid,
        artist_name,
        release_name,
        track_name,
        recording_mbid,
        release_mbid,
        release_group_mbid,
        artist_mbid,
        spotify_album_id,
        spotify_track_id,
        duration_ms,
        submission_client,
        music_service,
        {{ norm_text('artist_name') }} as artist_norm,
        {{ core_album_norm('release_name') }} as raw_album_norm,
        {{ norm_text('track_name') }} as track_norm
    from read_parquet('../data/bronze/raw_listens.parquet')
    where listened_at > 0
      and artist_name is not null
      and track_name is not null
      -- Exclude Spotify audiobooks / spoken-word chapters (e.g., German Hörbücher)
      and not regexp_matches(
          lower(coalesce(release_name, '') || ' ' || coalesce(track_name, '')),
          '(ungekürzte|lesung|hörbuch|audiobook|kapitel\s+[0-9]|chapter\s+[0-9])'
      )
),

aliased as (
    select
        r.*,
        coalesce(a.canonical_artist, r.artist_name) as resolved_artist,
        coalesce(a.canonical_album, r.release_name) as resolved_album,
        {{ norm_text('coalesce(a.canonical_artist, r.artist_name)') }} as resolved_artist_norm,
        {{ core_album_norm('coalesce(a.canonical_album, r.release_name)') }} as resolved_album_norm,
        -- Prefer rows that carry richer metadata (release_group_mbid + spotify_album_id + release_name)
        (case when r.release_group_mbid is not null then 4 else 0 end
         + case when r.spotify_album_id is not null then 2 else 0 end
         + case when r.release_name is not null then 1 else 0 end) as meta_richness
    from raw r
    left join {{ ref('excluded_non_music') }} ex
        on r.artist_norm = ex.artist_norm
    left join {{ ref('album_aliases') }} a
        on r.artist_norm = a.raw_artist_norm
       and r.raw_album_norm = a.raw_album_norm
    where ex.artist_norm is null
),

-- Collapse exact-timestamp duplicates first, keeping the richest metadata row
exact_dedup as (
    select
        *,
        row_number() over (
            partition by resolved_artist_norm, track_norm, listened_at
            order by meta_richness desc, recording_msid asc
        ) as exact_rn
    from aliased
),

-- Sliding 90-second deduplication window (eliminates bucket-boundary dual scrobbles)
with_prev as (
    select
        *,
        lag(listened_at) over (
            partition by resolved_artist_norm, track_norm
            order by listened_at asc, meta_richness desc
        ) as prev_listened_at
    from exact_dedup
    where exact_rn = 1
),

deduped as (
    select *
    from with_prev
    where prev_listened_at is null
       or (listened_at - prev_listened_at) > 90
)

select
    md5(resolved_artist_norm || '|' || track_norm || '|' || cast(listened_at as varchar)) as listen_id,
    listened_at,
    to_timestamp(listened_at) as listened_ts,
    resolved_artist as artist,
    resolved_album as album,
    track_name as track,
    resolved_artist_norm as artist_norm,
    resolved_album_norm as album_norm,
    track_norm,
    case
        when resolved_album_norm != ''
        then resolved_artist_norm || '::' || resolved_album_norm
        else null
    end as canonical_album_key,
    recording_mbid,
    release_mbid,
    release_group_mbid,
    artist_mbid,
    spotify_album_id,
    spotify_track_id,
    duration_ms,
    submission_client,
    music_service
from deduped
