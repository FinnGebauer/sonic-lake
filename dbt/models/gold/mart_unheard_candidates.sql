-- Gold Mart: Guaranteed-unheard external album universe combining:
--   1. `raw_catalog_albums.parquet`   (pool_src = 'scene_graph')
--   2. `raw_unbiased_catalog.parquet` (pool_src = 'out_of_bubble' — zero personal artist seeds!)
-- Re-normalizes raw catalog text through the shared dbt normalization macros and
-- excludes heard albums by BOTH canonical_album_key and spotify_album_id.

with scene_cat as (
    select
        spotify_album_id,
        artist,
        album,
        {{ norm_text('artist') }} as artist_norm,
        {{ core_album_norm('album') }} as album_norm,
        release_date,
        release_year,
        popularity,
        label,
        tracks,
        genres,
        cover_url,
        spotify_url,
        graph_score,
        discovery_sources,
        'scene_graph' as pool_src
    from read_parquet('../data/bronze/raw_catalog_albums.parquet')
),

unbiased_cat as (
    select
        spotify_album_id,
        artist,
        album,
        {{ norm_text('artist') }} as artist_norm,
        {{ core_album_norm('album') }} as album_norm,
        release_date,
        release_year,
        popularity,
        label,
        tracks,
        genres,
        cover_url,
        spotify_url,
        graph_score,
        discovery_sources,
        'out_of_bubble' as pool_src
    from read_parquet('../data/bronze/raw_unbiased_catalog.parquet')
),

catalog as (
    select * from scene_cat
    union all
    select * from unbiased_cat
),

keyed_cat as (
    select
        artist_norm || '::' || album_norm as canonical_album_key,
        *
    from catalog
    where artist_norm != '' and album_norm != ''
      -- Evict stock/study/chillout/sampler/various-artists spam from catalog & Sonic Universe
      and not regexp_matches(
          lower(coalesce(album, '') || ' ' || coalesce(artist, '') || ' ' || coalesce(label, '')),
          '(podcast|meditation|sleep sounds|white noise|lullaby|calm and stillness|study music|studying music|music for .*studying|relaxing classics|chillout|chill out|new age piano|ballet music academy|trap beats|rap instrumentals|sampler|various artists|różni wykonawcy|background music|spa music|yoga music|silent star music|lachini media|exmge music|ravens tree)'
      )
      and not (pool_src = 'out_of_bubble' and coalesce(popularity, 0) < 6)
),

pool_flags as (
    select
        canonical_album_key,
        case
            when bool_or(pool_src = 'scene_graph') and bool_or(pool_src = 'out_of_bubble') then 'both'
            when bool_or(pool_src = 'out_of_bubble') then 'out_of_bubble'
            else 'scene_graph'
        end as candidate_pool,
        string_agg(distinct nullif(trim(genres), ''), ', ') as merged_genres
    from keyed_cat
    group by canonical_album_key
),

dedup_cat as (
    select
        *,
        row_number() over (
            partition by canonical_album_key
            order by
                (case when spotify_album_id is not null and spotify_album_id != '' then 1 else 0 end) desc,
                graph_score desc,
                popularity desc
        ) as rn
    from keyed_cat
),

heard_albums as (
    select
        canonical_album_key,
        total_plays,
        in_musicdb,
        is_favorite
    from {{ ref('mart_album_engagement') }}
),

heard_spotify_ids as (
    select
        d.spotify_album_id,
        max(e.total_plays) as sp_total_plays,
        bool_or(e.in_musicdb) as sp_in_musicdb
    from {{ ref('dim_canonical_albums') }} d
    join {{ ref('mart_album_engagement') }} e on d.canonical_album_key = e.canonical_album_key
    where d.spotify_album_id is not null and trim(d.spotify_album_id) != ''
    group by d.spotify_album_id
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
    coalesce(nullif(pf.merged_genres, ''), c.genres) as genres,
    c.cover_url,
    c.spotify_url,
    round(c.graph_score, 2) as graph_score,
    c.discovery_sources,
    pf.candidate_pool,
    greatest(coalesce(ha.total_plays, 0), coalesce(hs.sp_total_plays, 0)) as user_album_plays,
    (coalesce(ha.in_musicdb, false) or coalesce(hs.sp_in_musicdb, false)) as in_musicdb,
    coalesce(art.artist_12y_plays, 0) as user_artist_12y_plays,
    (
        greatest(coalesce(ha.total_plays, 0), coalesce(hs.sp_total_plays, 0)) = 0
        and not (coalesce(ha.in_musicdb, false) or coalesce(hs.sp_in_musicdb, false))
    ) as is_unheard_album,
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
join pool_flags pf on c.canonical_album_key = pf.canonical_album_key
left join heard_albums ha on c.canonical_album_key = ha.canonical_album_key
left join heard_spotify_ids hs on c.spotify_album_id = hs.spotify_album_id
left join heard_artists art on c.artist_norm = art.artist_norm
left join {{ ref('stg_album_previews') }} p on c.canonical_album_key = p.canonical_album_key
where c.rn = 1
