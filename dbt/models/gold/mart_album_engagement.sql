-- Gold Mart: 12-year engagement metrics, album completion ratio, obsession archetypes,
-- and live-concert crossover for every canonical album.

with listen_stats as (
    select
        canonical_album_key,
        count(*) as total_plays,
        count(distinct track_norm) as unique_tracks_played,
        count(distinct session_id) as unique_sessions,
        count(distinct year_month) as active_months,
        count(distinct listen_year) as active_years,
        min(listened_ts) as first_played_at,
        max(listened_ts) as last_played_at,
        date_diff('day', max(listened_ts), current_timestamp) as days_since_last_play
    from {{ ref('int_listening_sessions') }}
    where canonical_album_key is not null
    group by canonical_album_key
),

monthly_peaks as (
    select
        canonical_album_key,
        max(month_plays) as peak_month_plays
    from (
        select
            canonical_album_key,
            year_month,
            count(*) as month_plays
        from {{ ref('int_listening_sessions') }}
        where canonical_album_key is not null
        group by canonical_album_key, year_month
    )
    group by canonical_album_key
),

joined as (
    select
        d.*,
        coalesce(ls.total_plays, 0) as total_plays,
        coalesce(ls.unique_tracks_played, 0) as unique_tracks_played,
        coalesce(ls.unique_sessions, 0) as unique_sessions,
        coalesce(ls.active_months, 0) as active_months,
        coalesce(ls.active_years, 0) as active_years,
        ls.first_played_at,
        ls.last_played_at,
        ls.days_since_last_play,
        mp.peak_month_plays,
        case
            when coalesce(ls.total_plays, 0) > 0
            then round(mp.peak_month_plays * 1.0 / ls.total_plays, 3)
            else null
        end as peak_month_share,
        case
            when d.musicdb_tracks is not null and d.musicdb_tracks > 0 and ls.unique_tracks_played is not null
            then least(1.0, round(ls.unique_tracks_played * 1.0 / d.musicdb_tracks, 3))
            else null
        end as album_completion_ratio,
        (c.artist_norm is not null) as seen_live_flag,
        coalesce(c.times_seen_live, 0) as times_seen_live
    from {{ ref('dim_canonical_albums') }} d
    left join listen_stats ls on d.canonical_album_key = ls.canonical_album_key
    left join monthly_peaks mp on d.canonical_album_key = mp.canonical_album_key
    left join {{ ref('int_artists_seen_live') }} c on d.artist_norm = c.artist_norm
)

select
    *,
    case
        when total_plays = 0 then 'Unheard'
        when total_plays >= 60 and active_years >= 4 and peak_month_share < 0.35 then 'Evergreen Classic'
        when total_plays >= 35 and active_months >= 8 and peak_month_share < 0.45 then 'Slow-Burn Grower'
        when total_plays >= 30 and peak_month_share >= 0.60 then 'Flash-in-the-Pan'
        when total_plays >= 20 and unique_tracks_played <= 2 then 'Single-Track Obsession'
        when total_plays >= 20 then 'Solid Rotation'
        else 'Casual Listen'
    end as obsession_archetype
from joined
