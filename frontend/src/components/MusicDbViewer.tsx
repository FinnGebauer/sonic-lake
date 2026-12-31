import { useEffect, useMemo, useState } from "react";
import { Disc3, ExternalLink, Pause, Play, Search, Sparkles } from "lucide-react";
import { getMusicDb } from "../api/client";
import type { NowPlayingState, PlayableAlbumLike } from "../hooks/useAudioPlayer";
import type { MusicDbAlbum, MusicDbResponse } from "../types/api.generated";
import { hiResCover } from "../utils/coverUrl.js";

interface MusicDbViewerProps {
  onPlay?: (item: PlayableAlbumLike, trackIdx?: number) => void;
  nowPlaying?: NowPlayingState | null;
  isPlaying?: boolean;
  onWarpToStar?: (artist: string) => void;
}

type TierFilter = "all" | "true_classic" | "sleeper" | "faded_hype" | "owned";
type SortMode = "year_rank" | "post_plays" | "total_plays" | "rating";

const TIER_META: Record<
  MusicDbAlbum["staying_power"],
  { label: string; bg: string; color: string; border: string; hint: string }
> = {
  true_classic: {
    label: "True Classic",
    bg: "var(--sl-accent-2-soft)",
    color: "var(--sl-accent-2)",
    border: "var(--sl-accent-2-border)",
    hint: "Still heavily spun years after release",
  },
  sleeper: {
    label: "Sleeper Hit",
    bg: "var(--sl-good-soft)",
    color: "var(--sl-good)",
    border: "var(--sl-good-border)",
    hint: "Ranked lower originally, endured over multiple years",
  },
  faded_hype: {
    label: "Faded Hype",
    bg: "var(--sl-bad-soft)",
    color: "var(--sl-bad)",
    border: "var(--sl-bad-border)",
    hint: "Top-15 / Fav on release, < 8 plays since",
  },
  recent: {
    label: "Recent",
    bg: "var(--sl-info-soft)",
    color: "var(--sl-info)",
    border: "var(--sl-info-border)",
    hint: "Too new to judge long-term staying power",
  },
  steady: {
    label: "Steady",
    bg: "var(--sl-surface-2)",
    color: "var(--sl-muted)",
    border: "var(--sl-border)",
    hint: "Moderate post-release rotation",
  },
};

export default function MusicDbViewer({
  onPlay,
  nowPlaying,
  isPlaying = false,
  onWarpToStar,
}: MusicDbViewerProps) {
  const [data, setData] = useState<MusicDbResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [tier, setTier] = useState<TierFilter>("all");
  const [yearFilter, setYearFilter] = useState<string>("all");
  const [genreFilter, setGenreFilter] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortMode>("year_rank");

  useEffect(() => {
    let alive = true;
    setLoading(true);
    getMusicDb()
      .then(d => {
        if (alive) setData(d);
      })
      .catch(err => {
        if (alive) setError(err instanceof Error ? err.message : "Failed to load MusicDB");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  const filtered = useMemo(() => {
    const items = data?.items || [];
    const q = query.trim().toLowerCase();
    const out = items.filter(a => {
      if (tier === "owned" && !a.owned_vault) return false;
      if (tier !== "all" && tier !== "owned" && a.staying_power !== tier) return false;
      if (yearFilter !== "all" && String(a.musicdb_year ?? "") !== yearFilter) return false;
      if (genreFilter !== "all") {
        const gs = (a.genres || "")
          .split(",")
          .map(g => g.trim().toLowerCase())
          .filter(Boolean);
        if (!gs.includes(genreFilter)) return false;
      }
      if (
        q &&
        !`${a.artist} ${a.album} ${a.label} ${a.genres} ${a.notes}`.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });

    const sorted = [...out];
    if (sortBy === "post_plays") {
      sorted.sort(
        (a, b) =>
          b.post_year_plays - a.post_year_plays ||
          b.active_years - a.active_years ||
          b.total_plays - a.total_plays
      );
    } else if (sortBy === "total_plays") {
      sorted.sort((a, b) => b.total_plays - a.total_plays || b.post_year_plays - a.post_year_plays);
    } else if (sortBy === "rating") {
      sorted.sort(
        (a, b) =>
          (b.orig_rating_10 ?? b.rating ?? 0) - (a.orig_rating_10 ?? a.rating ?? 0) ||
          b.post_year_plays - a.post_year_plays
      );
    } else {
      sorted.sort(
        (a, b) =>
          (b.musicdb_year ?? 0) - (a.musicdb_year ?? 0) ||
          (a.rank ?? 9999) - (b.rank ?? 9999) ||
          a.artist.localeCompare(b.artist)
      );
    }
    return sorted;
  }, [data, tier, yearFilter, genreFilter, query, sortBy]);

  if (loading) {
    return (
      <div className="sl-panel py-20 text-center text-xs sl-muted">
        Loading MusicDB archive &amp; post-release staying power…
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="sl-panel py-14 text-center text-xs" style={{ color: "var(--sl-bad)" }}>
        {error || "Could not load MusicDB archive."}
      </div>
    );
  }

  const { summary } = data;
  const kpis: Array<{
    id: TierFilter;
    label: string;
    value: number;
    sub: string;
    accent?: string;
  }> = [
    {
      id: "all",
      label: "All Archive",
      value: summary.total_albums,
      sub: `${summary.years[summary.years.length - 1] ?? ""}–${summary.years[0] ?? ""}`,
    },
    {
      id: "true_classic",
      label: "True Classics",
      value: summary.true_classics,
      sub: "25+ post-yr plays · 3+ yrs",
      accent: "var(--sl-accent-2)",
    },
    {
      id: "sleeper",
      label: "Sleeper Hits",
      value: summary.sleepers,
      sub: "Lower rank, lasted years",
      accent: "var(--sl-good)",
    },
    {
      id: "faded_hype",
      label: "Faded Hype",
      value: summary.faded_hype,
      sub: "Top-15/Fav, < 8 plays since",
      accent: "var(--sl-bad)",
    },
    {
      id: "owned",
      label: "Owned in Vault",
      value: summary.owned_count,
      sub: `${Math.round((summary.owned_count / Math.max(1, summary.total_albums)) * 100)}% of MusicDB`,
      accent: "var(--sl-accent)",
    },
  ];

  return (
    <div className="space-y-4">
      {/* Staying Power KPI Filter Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5">
        {kpis.map(k => {
          const active = tier === k.id;
          return (
            <button
              key={k.id}
              onClick={() => {
                setTier(prev => (prev === k.id && k.id !== "all" ? "all" : k.id));
                if (k.id === "true_classic" || k.id === "sleeper") {
                  setSortBy("post_plays");
                } else if (k.id === "faded_hype") {
                  setSortBy("year_rank");
                }
              }}
              className="sl-panel p-3 text-left transition hover:border-[var(--sl-border-strong)]"
              style={
                active
                  ? {
                      borderColor: k.accent || "var(--sl-accent-border)",
                      background: "var(--sl-surface-2)",
                    }
                  : undefined
              }
            >
              <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted">{k.label}</div>
              <div
                className="sl-display text-2xl font-semibold mt-0.5"
                style={k.accent ? { color: k.accent } : undefined}
              >
                {k.value}
              </div>
              <div className="sl-mono text-[10px] sl-muted mt-0.5 truncate">{k.sub}</div>
            </button>
          );
        })}
      </div>

      {/* Controls: Year, Search, Sort */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={yearFilter}
            onChange={e => setYearFilter(e.target.value)}
            className="sl-input px-2.5 py-1.5 text-xs"
            aria-label="Filter by MusicDB year"
          >
            <option value="all">All Years ({summary.years.length})</option>
            {summary.years.map(y => (
              <option key={y} value={String(y)}>
                {y}
              </option>
            ))}
          </select>

          <div className="relative">
            <Search className="w-3.5 h-3.5 sl-muted absolute left-2.5 top-2" />
            <input
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder="Search artist, album, label, notes…"
              className="sl-input pl-7 pr-2.5 py-1.5 text-xs w-60"
            />
          </div>

          <span className="sl-mono text-[11px] sl-muted">
            Showing {filtered.length} of {summary.total_albums}
          </span>
        </div>

        <div className="flex items-center gap-1.5 sl-muted">
          <span className="sl-mono text-[10px] uppercase">Sort</span>
          <select
            value={sortBy}
            onChange={e => setSortBy(e.target.value as SortMode)}
            className="sl-input px-2.5 py-1.5 text-xs"
          >
            <option value="year_rank">Year &amp; Rank</option>
            <option value="post_plays">Staying Power (Post-Yr Plays)</option>
            <option value="total_plays">Total Plays (12y)</option>
            <option value="rating">Rating</option>
          </select>
        </div>
      </div>

      {/* Genre Pills */}
      {summary.top_genres.length > 0 && (
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 text-[11px]">
          <button
            onClick={() => setGenreFilter("all")}
            className="px-2.5 py-1 rounded-full border shrink-0 transition"
            style={
              genreFilter === "all"
                ? {
                    background: "var(--sl-accent-soft)",
                    borderColor: "var(--sl-accent-border)",
                    color: "var(--sl-accent)",
                  }
                : {
                    background: "var(--sl-surface)",
                    borderColor: "var(--sl-border)",
                    color: "var(--sl-muted)",
                  }
            }
          >
            All Genres
          </button>
          {summary.top_genres.map(g => (
            <button
              key={g.name}
              onClick={() => setGenreFilter(prev => (prev === g.name ? "all" : g.name))}
              className="px-2.5 py-1 rounded-full border shrink-0 transition capitalize flex items-center gap-1.5"
              style={
                genreFilter === g.name
                  ? {
                      background: "var(--sl-accent-soft)",
                      borderColor: "var(--sl-accent-border)",
                      color: "var(--sl-accent)",
                    }
                  : {
                      background: "var(--sl-surface)",
                      borderColor: "var(--sl-border)",
                      color: "var(--sl-text-soft)",
                    }
              }
            >
              <span>{g.name}</span>
              <span className="sl-mono text-[9px] opacity-65">{g.count}</span>
            </button>
          ))}
        </div>
      )}

      {/* Archive Table */}
      <div className="sl-panel overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b sl-divider sl-mono text-[10px] uppercase sl-muted text-left">
              <th className="py-2.5 pl-4 pr-2">Album</th>
              <th className="py-2.5 px-2">Year / Rank</th>
              <th className="py-2.5 px-2">Rating</th>
              <th className="py-2.5 px-2 hidden md:table-cell">Genres</th>
              <th className="py-2.5 px-2 text-right" title="Plays during its release year">
                Rel Yr
              </th>
              <th className="py-2.5 px-2 text-right" title="Plays strictly after its release year">
                Post-Yr
              </th>
              <th className="py-2.5 px-2">Staying Power</th>
              <th className="py-2.5 pr-4 pl-2 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y sl-divider">
            {filtered.slice(0, 250).map(alb => {
              const tmeta = TIER_META[alb.staying_power];
              const isCurrent = nowPlaying?.key === alb.canonical_album_key;
              const ratingDisp =
                alb.orig_rating_10 != null
                  ? alb.orig_rating_10.toFixed(1)
                  : alb.rating != null
                    ? alb.rating.toFixed(1)
                    : "—";
              return (
                <tr
                  key={`${alb.musicdb_year ?? "na"}-${alb.canonical_album_key}`}
                  className="hover:bg-[var(--sl-surface-2)] transition"
                >
                  <td className="py-2 pl-4 pr-2">
                    <div className="flex items-center gap-2.5 min-w-0">
                      {alb.cover_url ? (
                        <img
                          src={hiResCover(alb.cover_url)}
                          alt=""
                          className="w-9 h-9 sl-sleeve object-cover border sl-divider shrink-0"
                        />
                      ) : (
                        <div className="w-9 h-9 sl-sleeve sl-panel-sub flex items-center justify-center shrink-0">
                          <Disc3 className="w-4 h-4 sl-muted" />
                        </div>
                      )}
                      <div className="min-w-0">
                        <div className="font-semibold truncate max-w-[260px] flex items-center gap-1.5">
                          <span className="truncate">{alb.album}</span>
                          {alb.is_favorite && (
                            <span style={{ color: "var(--sl-accent-2)" }} title="MusicDB Favorite">
                              ★
                            </span>
                          )}
                          {alb.owned_vault && (
                            <span
                              className="sl-mono text-[9px] px-1 py-0 rounded shrink-0"
                              style={
                                alb.vault_lossless
                                  ? {
                                      background: "var(--sl-accent-2-soft)",
                                      color: "var(--sl-accent-2)",
                                    }
                                  : {
                                      background: "var(--sl-surface-2)",
                                      color: "var(--sl-muted)",
                                    }
                              }
                            >
                              {alb.vault_lossless ? "FLAC" : "MP3"}
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] sl-muted truncate max-w-[260px]">
                          {alb.artist}
                          {alb.label ? ` · ${alb.label}` : ""}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td className="py-2 px-2 sl-mono whitespace-nowrap">
                    <span>{alb.musicdb_year || "—"}</span>
                    {alb.rank != null && (
                      <span className="sl-muted ml-1.5">#{alb.rank}</span>
                    )}
                  </td>
                  <td className="py-2 px-2 sl-mono sl-muted">{ratingDisp}</td>
                  <td className="py-2 px-2 hidden md:table-cell text-[11px] sl-muted max-w-[190px] truncate capitalize">
                    {alb.genres || "—"}
                  </td>
                  <td className="py-2 px-2 sl-mono text-right sl-muted">
                    {alb.release_year_plays || "—"}
                  </td>
                  <td className="py-2 px-2 sl-mono text-right font-semibold">
                    <span
                      style={{
                        color:
                          alb.post_year_plays >= 25
                            ? "var(--sl-accent-2)"
                            : alb.post_year_plays >= 10
                              ? "var(--sl-good)"
                              : "var(--sl-muted)",
                      }}
                    >
                      {alb.post_year_plays}
                    </span>
                    {alb.active_years > 0 && (
                      <span className="text-[9px] sl-muted ml-1">({alb.active_years}y)</span>
                    )}
                  </td>
                  <td className="py-2 px-2">
                    <span
                      className="sl-mono text-[10px] px-1.5 py-0.5 rounded border whitespace-nowrap"
                      style={{
                        background: tmeta.bg,
                        color: tmeta.color,
                        borderColor: tmeta.border,
                      }}
                      title={tmeta.hint}
                    >
                      {tmeta.label}
                    </span>
                  </td>
                  <td className="py-2 pr-4 pl-2 text-right">
                    <div className="inline-flex items-center gap-1">
                      <button
                        onClick={() =>
                          onPlay?.({
                            canonical_album_key: alb.canonical_album_key,
                            artist: alb.artist,
                            album: alb.album,
                            cover_url: alb.cover_url,
                            owned_vault: alb.owned_vault,
                            vault_album_id: alb.vault_album_id || undefined,
                          })
                        }
                        className="sl-btn-accent px-2 py-1 text-[11px] inline-flex items-center gap-1"
                        title={
                          alb.owned_vault
                            ? "Play full lossless album from Owned Vault"
                            : "Audition 30s preview"
                        }
                      >
                        {isCurrent && isPlaying ? (
                          <Pause className="w-3 h-3" />
                        ) : (
                          <Play className="w-3 h-3" />
                        )}
                      </button>
                      {onWarpToStar && (
                        <button
                          onClick={() => onWarpToStar(alb.artist)}
                          className="sl-btn-ghost p-1"
                          title="Locate in Observatory Starfield"
                        >
                          <Sparkles className="w-3 h-3" style={{ color: "var(--sl-accent-2)" }} />
                        </button>
                      )}
                      <a
                        href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(
                          `${alb.artist} ${alb.album}`
                        )}&searchtype=l`}
                        target="_blank"
                        rel="noreferrer"
                        className="sl-btn-ghost sl-mono text-[10px] px-1.5 py-1 inline-flex items-center gap-0.5"
                        title="Look up on RateYourMusic"
                      >
                        RYM
                        <ExternalLink className="w-2.5 h-2.5 opacity-60" />
                      </a>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {filtered.length > 250 && (
          <div className="px-4 py-2 text-[11px] sl-mono sl-muted border-t sl-divider">
            Showing top 250 matches — use Year, Genre, Staying Power, or Search to narrow down.
          </div>
        )}
        {filtered.length === 0 && (
          <div className="py-12 text-center text-xs sl-muted">
            No MusicDB albums match those filters.
          </div>
        )}
      </div>
    </div>
  );
}
