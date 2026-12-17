-- Aggregated MusicBrainz crowd tags & genres per artist.

select
    artist_norm,
    any_value(artist_name) as artist_name,
    any_value(artist_mbid) as artist_mbid,
    tag,
    sum(tag_count) as tag_votes
from read_parquet('../data/bronze/raw_mb_tags.parquet')
where artist_norm != '' and tag != ''
group by artist_norm, tag
