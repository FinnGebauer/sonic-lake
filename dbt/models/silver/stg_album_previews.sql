-- Cached Deezer cover art & up to 3 representative 30s MP3 preview URLs per canonical album.

select
    canonical_album_key,
    deezer_album_id,
    cover_medium,
    cover_big,
    preview_count,
    track_1_title,
    track_1_preview,
    track_2_title,
    track_2_preview,
    track_3_title,
    track_3_preview,
    status,
    (status = 'ok' and preview_count > 0) as has_previews
from read_parquet('../data/bronze/raw_album_previews.parquet')
where canonical_album_key is not null
