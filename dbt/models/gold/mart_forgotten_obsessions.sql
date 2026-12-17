-- Gold Mart: Albums you once loved (>= 35 plays across >= 3 tracks)
-- that you haven't spun in 2+ years (730+ days).

select
    canonical_album_key,
    artist,
    album,
    total_plays,
    unique_tracks_played,
    active_months,
    active_years,
    first_played_at,
    last_played_at,
    days_since_last_play,
    obsession_archetype,
    in_musicdb,
    musicdb_year,
    musicdb_rank,
    seen_live_flag
from {{ ref('mart_album_engagement') }}
where total_plays >= 35
  and unique_tracks_played >= 3
  and days_since_last_play >= 730
order by total_plays desc
