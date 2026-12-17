-- Gold Mart: Guaranteed-unheard external album universe (3k–5k studio albums, 1985–2026)
-- joined against ALL 190k ListenBrainz listens + 990 MusicDB albums + Deezer 30s previews.

with catalog as (
    select
        canonical_album_key,
        spotify_album_id,
        artist,
        album,
        artist_norm,
        album_norm,
        release_date,
        release_year,
        popularity,
        label,
        tracks,
        genres,
        cover_url,
        spotify_url,
        graph_score,
        discovery_sources
    from read_parquet('../data/bronze/raw_catalog_albums.parquet')
),

dedup_cat as (
    select
        *,
        row_number() over (partition by canonical_album_key order by graph_score desc, popularity desc) as rn
    from catalog
    where canonical_album_key is not null and artist_norm != '' and album_norm != ''
),

heard_albums as (
    select
        canonical_album_key,
        total_plays,
        in_musicdb,
        is_favorite
    from {{ ref('mart_album_engagement') }}
),

heard_artists as (
    select
        artist_norm,
        total_plays as artist_12y_plays,
        seen_live
    from {{ ref('mart_concerts_crossover') }}
)

select
    c.canonical_album_key,
    c.spotify_album_id,
    c.artist,
    c.album,
    c.artist_norm,
    c.album_norm,
    c.release_date,
    c.release_year,
    case
        when c.release_year < 1990 then '80s'
        when c.release_year < 2000 then '90s'
        when c.release_year < 2010 then '00s'
        when c.release_year < 2018 then '10s'
        else 'modern'
    end as era_bucket,
    c.popularity,
    c.label,
    c.tracks,
    c.genres,
    c.cover_url,
    c.spotify_url,
    round(c.graph_score, 2) as graph_score,
    c.discovery_sources,
    coalesce(ha.total_plays, 0) as user_album_plays,
    coalesce(ha.in_musicdb, false) as in_musicdb,
    coalesce(art.artist_12y_plays, 0) as user_artist_12y_plays,
    (coalesce(ha.total_plays, 0) = 0 and not coalesce(ha.in_musicdb, false)) as is_unheard_album,
    (coalesce(art.artist_12y_plays, 0) = 0) as is_brand_new_artist,
    coalesce(p.has_previews, false) as has_previews,
    coalesce(p.preview_count, 0) as preview_count,
    coalesce(nullif(c.cover_url, ''), p.cover_big, p.cover_medium) as best_cover_url,
    p.track_1_title,
    p.track_1_preview,
    p.track_2_title,
    p.track_2_preview,
    p.track_3_title,
    p.track_3_preview
from dedup_cat c
left join heard_albums ha on c.canonical_album_key = ha.canonical_album_key
left join heard_artists art on c.artist_norm = art.artist_norm
left join {{ ref('stg_album_previews') }} p on c.canonical_album_key = p.canonical_album_key
where c.rn = 1
