-- Normalized MusicDB album rows (2018–2026) with canonical album keys.

with raw as (
    select
        *,
        {{ norm_text('artist') }} as artist_norm,
        {{ core_album_norm('album') }} as album_norm
    from read_parquet('../data/bronze/raw_musicdb_albums.parquet')
),

deduped as (
    select
        *,
        artist_norm || '::' || album_norm as canonical_album_key,
        row_number() over (
            partition by artist_norm || '::' || album_norm
            order by musicdb_year desc, coalesce(rank, 999) asc
        ) as rn
    from raw
    where artist_norm != '' and album_norm != ''
)

select
    canonical_album_key,
    musicdb_uid,
    musicdb_year,
    rank,
    artist,
    album,
    artist_norm,
    album_norm,
    month,
    release_date,
    rating,
    orig_rating_10,
    is_favorite,
    genres,
    country,
    label,
    notes,
    tracks,
    duration_sec,
    popularity,
    explicit_tracks,
    key_mode,
    added_date,
    danceability,
    energy,
    speechiness,
    acousticness,
    instrumentalness,
    liveness,
    valence,
    loudness,
    tempo,
    energy_range,
    share_major
from deduped
where rn = 1
