-- Singular dbt test: verifies that no two surviving scrobbles of the same
-- (artist_norm, track_norm) occur within <= 90 seconds of each other.

with ordered as (
    select
        artist_norm,
        track_norm,
        listened_at,
        lag(listened_at) over (
            partition by artist_norm, track_norm
            order by listened_at asc
        ) as prev_listened_at
    from {{ ref('stg_listens_deduped') }}
)
select
    artist_norm,
    track_norm,
    prev_listened_at,
    listened_at,
    (listened_at - prev_listened_at) as gap_sec
from ordered
where prev_listened_at is not null
  and (listened_at - prev_listened_at) <= 90
