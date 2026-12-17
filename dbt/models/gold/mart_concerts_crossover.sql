-- Gold Mart: Artist-level crossover between 12-year ListenBrainz plays,
-- MusicDB Favorites, and 161 logged Concerts (both Seen Live & Unseen Wishlist).

with artist_plays as (
    select
        artist_norm,
        mode(artist) as artist,
        count(*) as total_plays,
        count(distinct canonical_album_key) as albums_played,
        min(listen_year) as first_year,
        max(listen_year) as last_year
    from {{ ref('int_listening_sessions') }}
    group by artist_norm
),

artist_mdb as (
    select
        artist_norm,
        count(*) as musicdb_albums,
        sum(case when is_favorite then 1 else 0 end) as musicdb_favorites
    from {{ ref('stg_musicdb_albums') }}
    group by artist_norm
)

select
    coalesce(ap.artist_norm, c.artist_norm, am.artist_norm) as artist_norm,
    coalesce(ap.artist, c.artist) as artist,
    coalesce(ap.total_plays, 0) as total_plays,
    coalesce(ap.albums_played, 0) as albums_played,
    ap.first_year,
    ap.last_year,
    coalesce(am.musicdb_albums, 0) as musicdb_albums,
    coalesce(am.musicdb_favorites, 0) as musicdb_favorites,
    (c.artist_norm is not null) as seen_live,
    coalesce(c.times_seen_live, 0) as times_seen_live,
    coalesce(c.headliner_shows, 0) as headliner_shows,
    coalesce(c.support_shows, 0) as support_shows,
    c.avg_concert_rating
from artist_plays ap
full outer join {{ ref('int_artists_seen_live') }} c on ap.artist_norm = c.artist_norm
left join artist_mdb am on coalesce(ap.artist_norm, c.artist_norm) = am.artist_norm
order by total_plays desc
