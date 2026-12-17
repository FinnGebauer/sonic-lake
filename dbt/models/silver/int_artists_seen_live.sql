-- Unpacks both headliners and comma-separated support acts from Concerts
-- to create an artist-level live attendance table.

with raw_concerts as (
    select * from read_parquet('../data/bronze/raw_concerts.parquet')
),

headliners as (
    select
        concert_id,
        year,
        concert_date,
        trim(artist) as artist_raw,
        'headliner' as billing,
        venue,
        city,
        rating
    from raw_concerts
    where artist is not null and trim(artist) != ''
),

supports as (
    select
        concert_id,
        year,
        concert_date,
        trim(unnest(string_split(support, ','))) as artist_raw,
        'support' as billing,
        venue,
        city,
        rating
    from raw_concerts
    where support is not null and trim(support) != ''
),

combined as (
    select * from headliners
    union all
    select * from supports
),

normalized as (
    select
        {{ norm_text('artist_raw') }} as artist_norm,
        artist_raw,
        concert_id,
        year,
        concert_date,
        billing,
        venue,
        city,
        rating
    from combined
    where {{ norm_text('artist_raw') }} != ''
)

select
    artist_norm,
    any_value(artist_raw) as artist,
    count(distinct concert_id) as times_seen_live,
    count(distinct case when billing = 'headliner' then concert_id end) as headliner_shows,
    count(distinct case when billing = 'support' then concert_id end) as support_shows,
    min(year) as first_seen_year,
    max(year) as last_seen_year,
    round(avg(rating), 2) as avg_concert_rating
from normalized
group by artist_norm
