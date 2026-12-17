#!/usr/bin/env python3
"""Print Finn's 12-Year Sonic Lake SQL insights from the Gold DuckDB marts."""

from __future__ import annotations

from pathlib import Path
import duckdb
from rich.console import Console
from rich.table import Table

console = Console()
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "sonic_lake.duckdb"


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)

    # 1. Warehouse Summary
    summary = con.execute("""
        select
            (select count(*) from read_parquet('data/bronze/raw_listens.parquet')) as raw_listens,
            (select count(*) from main_silver.stg_listens_deduped) as deduped_listens,
            (select count(distinct session_id) from main_silver.int_listening_sessions) as total_sessions,
            (select count(*) from main_silver.dim_canonical_albums) as total_albums,
            (select count(distinct artist_norm) from main_silver.stg_listens_deduped) as unique_artists,
            (select count(*) from main_silver.int_artists_seen_live) as artists_seen_live
    """).fetchone()

    console.rule("[bold cyan]Sonic Lake — Phase 1 Warehouse Summary[/bold cyan]")
    console.print(
        f"  Raw ListenBrainz listens : [bold]{summary[0]:,}[/bold]\n"
        f"  Deduplicated listens     : [bold]{summary[1]:,}[/bold] (removed {summary[0] - summary[1]:,} dual-scrobbles)\n"
        f"  30-min Listening Sessions: [bold]{summary[2]:,}[/bold]\n"
        f"  Canonical Albums (total) : [bold]{summary[3]:,}[/bold]\n"
        f"  Unique Artists Heard     : [bold]{summary[4]:,}[/bold]\n"
        f"  Artists Seen Live        : [bold]{summary[5]:,}[/bold] (headliners + support)"
    )

    # 2. 12-Year Listening Evolution
    t1 = Table(title="12-Year Listening Evolution & Artist Discovery Rate")
    for col in ["Year", "Plays", "Sessions", "Artists", "Albums", "New Artists", "Discovery %", "Tracks/Sess"]:
        t1.add_column(col, justify="right")
    for row in con.execute("select * from main_gold.mart_taste_drift order by listen_year").fetchall():
        t1.add_row(str(row[0]), f"{row[1]:,}", f"{row[2]:,}", f"{row[3]:,}", f"{row[4]:,}", f"{row[5]:,}", f"{row[6]:.1f}%", f"{row[7]:.1f}")
    console.print(t1)

    # 3. Obsession Archetype Breakdown
    t2 = Table(title="Album Obsession Archetypes (Albums with >= 20 plays)")
    for col in ["Archetype", "Albums", "Example Top Albums"]:
        t2.add_column(col)
    for row in con.execute("""
        with ranked as (
            select
                obsession_archetype,
                artist,
                album,
                total_plays,
                count(*) over (partition by obsession_archetype) as archetype_total,
                row_number() over (partition by obsession_archetype order by total_plays desc) as rn
            from main_gold.mart_album_engagement
            where total_plays >= 20
        )
        select
            obsession_archetype,
            any_value(archetype_total) as n,
            string_agg(artist || ' — ' || album || ' (' || total_plays || ')', '  |  ' order by total_plays desc) as ex
        from ranked
        where rn <= 2
        group by obsession_archetype
        order by n desc
    """).fetchall():
        t2.add_row(row[0], str(row[1]), row[2] or "")
    console.print(t2)

    # 4. Forgotten Obsessions (35+ plays, untouched 2+ years)
    t3 = Table(title="Top 12 Forgotten Obsessions (35+ plays, untouched 2+ years)")
    for col in ["Artist — Album", "Plays", "Tracks", "Active Mos", "Last Played", "In MusicDB"]:
        t3.add_column(col)
    for row in con.execute("""
        select artist || ' — ' || album, total_plays, unique_tracks_played, active_months,
               strftime(last_played_at, '%Y-%m-%d'), case when in_musicdb then 'Yes (' || musicdb_year || ')' else 'No' end
        from main_gold.mart_forgotten_obsessions
        limit 12
    """).fetchall():
        t3.add_row(row[0], str(row[1]), str(row[2]), str(row[3]), row[4], row[5])
    console.print(t3)

    # 5. Top Evergreen Classics (all-time)
    t4 = Table(title="Top 12 All-Time Most-Played Albums (12 Years)")
    for col in ["Artist — Album", "Plays", "Years", "Archetype", "Seen Live", "MusicDB"]:
        t4.add_column(col)
    for row in con.execute("""
        select artist || ' — ' || album, total_plays, active_years, obsession_archetype,
               case when seen_live_flag then 'Yes (' || times_seen_live || 'x)' else 'No' end,
               case when in_musicdb then cast(musicdb_year as varchar) || coalesce(' #' || cast(musicdb_rank as varchar), '') else '—' end
        from main_gold.mart_album_engagement
        where album != ''
        order by total_plays desc
        limit 12
    """).fetchall():
        t4.add_row(row[0], f"{row[1]:,}", str(row[2]), row[3], row[4], row[5])
    console.print(t4)

    # 6. Concerts Crossover: Most-Played Artists You Have NEVER Seen Live
    t5 = Table(title="Live Wishlist: Top 12 Most-Played Artists You've NEVER Seen Live")
    for col in ["Artist", "12y Plays", "Albums", "MusicDB Favs", "Active Span"]:
        t5.add_column(col)
    for row in con.execute("""
        select artist, total_plays, albums_played, musicdb_favorites,
               cast(first_year as varchar) || '–' || cast(last_year as varchar)
        from main_gold.mart_concerts_crossover
        where not seen_live and total_plays > 0
        order by total_plays desc
        limit 12
    """).fetchall():
        t5.add_row(row[0], f"{row[1]:,}", str(row[2]), str(row[3]), row[4])
    console.print(t5)


if __name__ == "__main__":
    main()
