-- Unified weighted Scene Genealogy Graph edges across:
--   1. MusicBrainz band members, side projects, collaborators, and labels
--   2. Release-level MusicBrainz studio producers, recording engineers, and mixers
--   3. ListenBrainz Labs community session-based similar artists

with mb_rels as (
    select
        {{ norm_text('src_name') }} as src_node,
        src_name as src_label,
        'artist' as src_kind,
        {{ norm_text('target_name') }} as dst_node,
        target_name as dst_label,
        target_kind as dst_kind,
        rel_type as edge_type,
        case
            when rel_type = 'side_project_band' then 3.5
            when rel_type = 'member of band' then 3.0
            when rel_type = 'producer' then 3.5
            when rel_type = 'collaboration' then 2.5
            when rel_type = 'subgroup' then 2.5
            when target_kind = 'label' then 1.5
            else 1.2
        end as edge_weight,
        'musicbrainz' as source
    from read_parquet('../data/bronze/raw_mb_relations.parquet')
    where {{ norm_text('src_name') }} != '' and {{ norm_text('target_name') }} != ''
      and {{ norm_text('src_name') }} != {{ norm_text('target_name') }}
),

mb_prods as (
    select
        {{ norm_text('artist_name') }} as src_node,
        artist_name as src_label,
        'artist' as src_kind,
        {{ norm_text('producer_name') }} as dst_node,
        producer_name as dst_label,
        'producer' as dst_kind,
        case
            when role in ('producer', 'co-producer') then 'produced_by'
            else 'engineered_by'
        end as edge_type,
        case
            when role in ('producer', 'co-producer') then 3.8
            else 3.1
        end as edge_weight,
        'musicbrainz_credits' as source
    from read_parquet('../data/bronze/raw_mb_producers.parquet')
    where {{ norm_text('artist_name') }} != '' and {{ norm_text('producer_name') }} != ''
      and {{ norm_text('artist_name') }} != {{ norm_text('producer_name') }}
),

lb_sim as (
    select
        {{ norm_text('seed_artist') }} as src_node,
        seed_artist as src_label,
        'artist' as src_kind,
        {{ norm_text('similar_artist') }} as dst_node,
        similar_artist as dst_label,
        'artist' as dst_kind,
        'lb_similar_artist' as edge_type,
        least(4.0, round(ln(1 + greatest(score, 1)) * 0.65, 3)) as edge_weight,
        'listenbrainz_labs' as source
    from read_parquet('../data/bronze/raw_lb_similar_artists.parquet')
    where {{ norm_text('similar_artist') }} != '' and {{ norm_text('seed_artist') }} != ''
      and {{ norm_text('seed_artist') }} != {{ norm_text('similar_artist') }}
),

unioned as (
    select * from mb_rels
    union all
    select * from mb_prods
    union all
    select * from lb_sim
)

select
    md5(src_node || '|' || dst_node || '|' || edge_type) as edge_id,
    src_node,
    any_value(src_label) as src_label,
    any_value(src_kind) as src_kind,
    dst_node,
    any_value(dst_label) as dst_label,
    any_value(dst_kind) as dst_kind,
    edge_type,
    max(edge_weight) as edge_weight,
    any_value(source) as source
from unioned
group by src_node, dst_node, edge_type
