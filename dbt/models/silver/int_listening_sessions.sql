-- Sessionizes deduplicated listens using a 30-minute (1800s) inactivity boundary.

with ordered as (
    select
        *,
        lag(listened_at) over (order by listened_at, listen_id) as prev_listened_at
    from {{ ref('stg_listens_deduped') }}
),

flagged as (
    select
        *,
        case
            when prev_listened_at is null or (listened_at - prev_listened_at) > 1800
            then 1
            else 0
        end as is_new_session
    from ordered
),

sessionized as (
    select
        *,
        sum(is_new_session) over (order by listened_at, listen_id rows between unbounded preceding and current row) as session_id
    from flagged
)

select
    listen_id,
    session_id,
    row_number() over (partition by session_id order by listened_at, listen_id) as session_pos,
    listened_at,
    listened_ts,
    extract(year from listened_ts)::int as listen_year,
    extract(month from listened_ts)::int as listen_month,
    extract(hour from listened_ts)::int as listen_hour_utc,
    strftime(listened_ts, '%Y-%m') as year_month,
    artist,
    album,
    track,
    artist_norm,
    album_norm,
    track_norm,
    canonical_album_key,
    release_group_mbid,
    artist_mbid,
    spotify_album_id,
    duration_ms
from sessionized
