-- Singular dbt test: guarantees zero overlap between `is_unheard_album = true`
-- and any album played in ListenBrainz or logged in MusicDB (by key OR Spotify album ID).

with heard_keys as (
    select canonical_album_key
    from {{ ref('mart_album_engagement') }}
    where total_plays > 0 or in_musicdb
),
heard_sp as (
    select distinct d.spotify_album_id
    from {{ ref('dim_canonical_albums') }} d
    join {{ ref('mart_album_engagement') }} e on d.canonical_album_key = e.canonical_album_key
    where (e.total_plays > 0 or e.in_musicdb)
      and d.spotify_album_id is not null
      and trim(d.spotify_album_id) != ''
)
select
    u.canonical_album_key,
    u.spotify_album_id,
    u.artist,
    u.album
from {{ ref('mart_unheard_candidates') }} u
left join heard_keys hk on u.canonical_album_key = hk.canonical_album_key
left join heard_sp hs on u.spotify_album_id = hs.spotify_album_id
where u.is_unheard_album
  and (hk.canonical_album_key is not null or hs.spotify_album_id is not null)
