-- Unified canonical album dimension across MusicDB (990 curated albums)
-- and ListenBrainz (12-year listening universe).

with lb_albums as (
    select
        canonical_album_key,
        mode(artist) as lb_artist,
        mode(album) as lb_album,
        any_value(artist_norm) as artist_norm,
        any_value(album_norm) as album_norm,
        mode(release_group_mbid) filter (where release_group_mbid is not null) as release_group_mbid,
        mode(artist_mbid) filter (where artist_mbid is not null) as artist_mbid,
        mode(spotify_album_id) filter (where spotify_album_id is not null) as spotify_album_id
    from {{ ref('stg_listens_deduped') }}
    where canonical_album_key is not null
    group by canonical_album_key
),

mdb as (
    select * from {{ ref('stg_musicdb_albums') }}
)

select
    coalesce(m.canonical_album_key, l.canonical_album_key) as canonical_album_key,
    coalesce(m.artist, l.lb_artist) as artist,
    coalesce(m.album, l.lb_album) as album,
    coalesce(m.artist_norm, l.artist_norm) as artist_norm,
    coalesce(m.album_norm, l.album_norm) as album_norm,
    l.release_group_mbid,
    l.artist_mbid,
    l.spotify_album_id,
    (m.canonical_album_key is not null) as in_musicdb,
    m.musicdb_year,
    m.rank as musicdb_rank,
    m.rating as musicdb_rating,
    m.orig_rating_10,
    coalesce(m.is_favorite, false) as is_favorite,
    m.genres,
    m.country,
    m.label,
    m.tracks as musicdb_tracks,
    m.duration_sec,
    m.popularity,
    m.danceability,
    m.energy,
    m.speechiness,
    m.acousticness,
    m.instrumentalness,
    m.liveness,
    m.valence,
    m.loudness,
    m.tempo,
    m.energy_range,
    m.share_major
from mdb m
full outer join lb_albums l
    on m.canonical_album_key = l.canonical_album_key
