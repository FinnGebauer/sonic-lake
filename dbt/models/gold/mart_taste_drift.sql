-- Gold Mart: 12-year listening evolution (2014–2026) including discovery rate
-- (% of plays from artists heard for the very first time that year).

with first_heard as (
    select
        artist_norm,
        min(listen_year) as first_year
    from {{ ref('int_listening_sessions') }}
    group by artist_norm
),

enriched as (
    select
        s.*,
        (s.listen_year = fh.first_year) as is_new_artist_play
    from {{ ref('int_listening_sessions') }} s
    join first_heard fh on s.artist_norm = fh.artist_norm
)

select
    listen_year,
    count(*) as total_plays,
    count(distinct session_id) as sessions,
    count(distinct artist_norm) as unique_artists,
    count(distinct canonical_album_key) as unique_albums,
    count(distinct case when is_new_artist_play then artist_norm end) as new_artists_discovered,
    round(100.0 * sum(case when is_new_artist_play then 1 else 0 end) / count(*), 1) as new_artist_play_pct,
    round(count(*) * 1.0 / nullif(count(distinct session_id), 0), 1) as avg_tracks_per_session
from enriched
group by listen_year
order by listen_year
