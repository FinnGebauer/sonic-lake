import React, { useEffect, useMemo, useState } from "react";
import {
  Play,
  Pause,
  Disc3,
  BookOpen,
  RefreshCw,
  Search,
  Shuffle,
  List,
  Layers,
  Sparkles,
  ExternalLink,
  X,
  HardDrive,
  ChevronDown,
  ChevronRight,
  ListPlus,
  Check,
} from "lucide-react";
import CoverFlow from "./CoverFlow.jsx";

function fmtDur(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, "0")}`;
}

function fmtAlbumDur(sec) {
  const mins = Math.round((sec || 0) / 60);
  if (mins >= 60) {
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    return `${h}h ${m}m`;
  }
  return `${mins} min`;
}

function fmtSize(bytes) {
  const gb = (bytes || 0) / (1024 ** 3);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  return `${((bytes || 0) / (1024 ** 2)).toFixed(0)} MB`;
}

function groupTracksByDisc(tracks = []) {
  const groups = [];
  const byDisc = new Map();
  tracks.forEach((tr, idx) => {
    const disc = tr.disc_num || 1;
    if (!byDisc.has(disc)) {
      const bucket = { disc, items: [] };
      byDisc.set(disc, bucket);
      groups.push(bucket);
    }
    byDisc.get(disc).items.push({ tr, idx });
  });
  return groups;
}

export default function VaultView({
  onPlayVault,
  onEnqueueVault,
  albumQueue = [],
  nowPlaying,
  isPlaying,
  onJumpToGalaxy,
  onVaultChanged,
  focusAlbumRequest = null,
}) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [rescanning, setRescanning] = useState(false);
  const [viewMode, setViewMode] = useState("coverflow"); // 'coverflow' | 'list'
  const [fmtFilter, setFmtFilter] = useState("all"); // 'all' | 'flac' | 'mp3'
  const [genreFilter, setGenreFilter] = useState("all");
  const [sortBy, setSortBy] = useState("artist"); // 'artist' | 'year' | 'plays' | 'recent'
  const [query, setQuery] = useState("");
  const [vibeResults, setVibeResults] = useState(null); // null | { prompt, scoreById: Map<string, number> }
  const [vibeLoading, setVibeLoading] = useState(false);
  const [searchFocused, setSearchFocused] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const [expandedListId, setExpandedListId] = useState(null);
  const [bookletAlbum, setBookletAlbum] = useState(null);
  const [activeExtraIdx, setActiveExtraIdx] = useState(0);
  const [toast, setToast] = useState("");
  const [didInitialSnap, setDidInitialSnap] = useState(false);
  const [pendingFocusId, setPendingFocusId] = useState(null);

  async function loadVault() {
    try {
      const r = await fetch("/api/vault/albums");
      if (r.ok) {
        const d = await r.json();
        setData(d);
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadVault();
  }, []);

  async function handleRescan() {
    setRescanning(true);
    setToast("");
    try {
      const r = await fetch("/api/vault/rescan", { method: "POST" });
      const d = await r.json();
      if (r.ok) {
        setToast(`✓ Rescanned Vault: ${d.albums} albums (${d.tracks} tracks)`);
        await loadVault();
        onVaultChanged?.();
      }
    } finally {
      setRescanning(false);
    }
  }

  const topGenres = useMemo(() => {
    const counts = new Map();
    for (const a of data?.albums || []) {
      const seen = new Set();
      for (const raw of (a.genres || "").split(",")) {
        const g = raw.trim().toLowerCase();
        if (g && !seen.has(g)) {
          seen.add(g);
          counts.set(g, (counts.get(g) || 0) + 1);
        }
      }
    }
    return [...counts.entries()]
      .filter(([, n]) => n >= 2)
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 10);
  }, [data]);

  async function runVaultVibe(promptOverride) {
    const prompt = (promptOverride ?? query).trim();
    if (!prompt) return;
    if (promptOverride !== undefined) setQuery(promptOverride);
    setVibeLoading(true);
    setToast("");
    try {
      const r = await fetch("/api/vault/vibe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, top_k: 40 }),
      });
      const d = await r.json();
      if (r.ok && d.items?.length) {
        const scoreById = new Map(d.items.map(it => [it.vault_album_id, it.vibe_score]));
        setVibeResults({ prompt, scoreById });
        setActiveIdx(0);
      } else {
        setToast(d.detail || `No CLAP matches for "${prompt}"`);
      }
    } finally {
      setVibeLoading(false);
    }
  }

  const albums = useMemo(() => {
    const raw = data?.albums || [];
    if (vibeResults) {
      const matched = raw.filter(a => {
        if (!vibeResults.scoreById.has(a.vault_album_id)) return false;
        if (fmtFilter === "flac" && !a.is_lossless) return false;
        if (fmtFilter === "mp3" && a.is_lossless) return false;
        return true;
      });
      return [...matched].sort(
        (a, b) => (vibeResults.scoreById.get(b.vault_album_id) || 0) - (vibeResults.scoreById.get(a.vault_album_id) || 0)
      );
    }
    const q = query.trim().toLowerCase();
    const filtered = raw.filter(a => {
      if (fmtFilter === "flac" && !a.is_lossless) return false;
      if (fmtFilter === "mp3" && a.is_lossless) return false;
      if (genreFilter !== "all") {
        const albGenres = (a.genres || "")
          .split(",")
          .map(g => g.trim().toLowerCase())
          .filter(Boolean);
        if (!albGenres.includes(genreFilter)) return false;
      }
      if (q && !`${a.artist} ${a.album} ${a.label || ""} ${a.genres || ""}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
    const sorted = [...filtered];
    if (sortBy === "year") {
      sorted.sort((a, b) => (b.year || 0) - (a.year || 0) || a.artist.localeCompare(b.artist));
    } else if (sortBy === "plays") {
      sorted.sort((a, b) => (b.plays || 0) - (a.plays || 0) || a.artist.localeCompare(b.artist));
    } else if (sortBy === "recent") {
      sorted.sort((a, b) => (b.added_at || 0) - (a.added_at || 0));
    } else {
      sorted.sort((a, b) => a.artist.localeCompare(b.artist) || (a.year || 0) - (b.year || 0));
    }
    return sorted;
  }, [data, fmtFilter, genreFilter, sortBy, query, vibeResults]);

  // Snap to currently playing Vault album on initial Vault open (instead of alphabetical #1)
  useEffect(() => {
    if (didInitialSnap || !albums.length) return;
    if (nowPlaying?.source === "vault" && nowPlaying.vault_album_id) {
      const idx = albums.findIndex(a => a.vault_album_id === nowPlaying.vault_album_id);
      if (idx >= 0) {
        setActiveIdx(idx);
        setExpandedListId(nowPlaying.vault_album_id);
      }
    }
    setDidInitialSnap(true);
  }, [albums, didInitialSnap, nowPlaying]);

  // Handle explicit "Jump to playing album" clicks from the bottom audio bar
  useEffect(() => {
    if (!focusAlbumRequest?.id) return;
    const idx = albums.findIndex(a => a.vault_album_id === focusAlbumRequest.id);
    if (idx >= 0) {
      setActiveIdx(idx);
      setExpandedListId(focusAlbumRequest.id);
      setPendingFocusId(null);
    } else if (data?.albums?.some(a => a.vault_album_id === focusAlbumRequest.id)) {
      // Clear active filters so the target album becomes visible, then snap on next render
      setFmtFilter("all");
      setGenreFilter("all");
      setVibeResults(null);
      setQuery("");
      setPendingFocusId(focusAlbumRequest.id);
    }
  }, [focusAlbumRequest]);

  useEffect(() => {
    if (!pendingFocusId || !albums.length) return;
    const idx = albums.findIndex(a => a.vault_album_id === pendingFocusId);
    if (idx >= 0) {
      setActiveIdx(idx);
      setExpandedListId(pendingFocusId);
      setPendingFocusId(null);
    }
  }, [pendingFocusId, albums]);

  useEffect(() => {
    if (activeIdx >= albums.length) setActiveIdx(0);
  }, [albums.length]);

  const activeAlbum = albums[Math.min(activeIdx, Math.max(0, albums.length - 1))] || null;
  const summary = data?.summary;

  function spinRandom() {
    if (!albums.length) return;
    const next = Math.floor(Math.random() * albums.length);
    setActiveIdx(next);
    onPlayVault?.(albums[next], 0);
  }

  function openBooklets(alb) {
    setBookletAlbum(alb);
    // Prefer first PDF or non-cover scan if available
    const extras = alb.extras || [];
    const firstDoc = extras.findIndex(e => e.kind === "pdf");
    const firstNonCover = extras.findIndex(e => e.name.toLowerCase() !== "cover.jpg");
    setActiveExtraIdx(firstDoc >= 0 ? firstDoc : firstNonCover >= 0 ? firstNonCover : 0);
  }

  if (loading) {
    return <div className="sl-panel py-20 text-center text-xs sl-muted">Scanning your owned Vault...</div>;
  }

  if (!data?.albums?.length) {
    return (
      <div className="sl-panel p-10 text-center space-y-3">
        <HardDrive className="w-8 h-8 mx-auto sl-muted" />
        <div className="sl-display text-lg">Your Owned Vault is empty</div>
        <p className="text-xs sl-muted max-w-md mx-auto">
          Drag &amp; drop Bandcamp ZIPs or CD rip folders anywhere onto Sonic Lake to import them automatically.
        </p>
        <button onClick={handleRescan} disabled={rescanning} className="sl-btn-accent px-4 py-1.5 text-xs">
          {rescanning ? "Scanning..." : "Rescan ~/Music/Vault"}
        </button>
      </div>
    );
  }

  const playingVaultId = nowPlaying?.source === "vault" ? nowPlaying.vault_album_id : null;

  return (
    <div className="space-y-4">
      {/* Top Vault Header & Stats Bar */}
      <div className="sl-panel px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 flex-wrap">
          <h1 className="sl-display text-lg font-semibold flex items-center gap-2">
            <HardDrive className="w-4 h-4" style={{ color: "var(--sl-accent-2)" }} />
            Owned Vault
          </h1>
          {summary && (
            <span className="sl-mono text-[11px] sl-muted">
              {summary.total_albums} albums ·{" "}
              <span style={{ color: "var(--sl-accent-2)" }}>{summary.lossless_count} FLAC</span> ·{" "}
              {summary.lossy_count} MP3 · {fmtSize(summary.total_bytes)}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button onClick={spinRandom} className="sl-btn-ghost px-2.5 py-1.5 text-xs flex items-center gap-1.5" title="Spin a random owned album">
            <Shuffle className="w-3.5 h-3.5" style={{ color: "var(--sl-accent-2)" }} /> Random
          </button>
          <button
            onClick={handleRescan}
            disabled={rescanning}
            className="sl-btn-ghost px-2.5 py-1.5 text-xs flex items-center gap-1.5"
            title="Re-scan ~/Music/Vault/Library"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${rescanning ? "animate-spin" : ""}`} />
            {rescanning ? "Scanning..." : "Rescan"}
          </button>
          <div className="sl-pill-bar flex items-center p-0.5 text-xs">
            <button
              onClick={() => setViewMode("coverflow")}
              className="px-2.5 py-1 rounded flex items-center gap-1 transition"
              style={viewMode === "coverflow" ? { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" } : { color: "var(--sl-muted)" }}
            >
              <Layers className="w-3.5 h-3.5" /> Flow
            </button>
            <button
              onClick={() => setViewMode("list")}
              className="px-2.5 py-1 rounded flex items-center gap-1 transition"
              style={viewMode === "list" ? { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" } : { color: "var(--sl-muted)" }}
            >
              <List className="w-3.5 h-3.5" /> List
            </button>
          </div>
        </div>
      </div>

      {toast && (
        <div
          className="sl-mono text-xs px-3 py-2 rounded"
          style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
        >
          {toast}
        </div>
      )}

      {/* Filter + Search + Sort Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <div className="sl-pill-bar flex items-center p-0.5">
            {[
              ["all", `All (${data.albums.length})`],
              ["flac", `FLAC (${summary?.lossless_count || 0})`],
              ["mp3", `MP3 (${summary?.lossy_count || 0})`],
            ].map(([k, lbl]) => (
              <button
                key={k}
                onClick={() => {
                  setFmtFilter(k);
                  setActiveIdx(0);
                }}
                className="px-2.5 py-1 rounded text-[11px] font-medium transition"
                style={
                  fmtFilter === k
                    ? k === "flac"
                      ? { background: "var(--sl-accent-2)", color: "#14110F" }
                      : { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" }
                    : { color: "var(--sl-muted)" }
                }
              >
                {lbl}
              </button>
            ))}
          </div>

          <form
            onSubmit={e => {
              e.preventDefault();
              runVaultVibe();
            }}
            className="flex items-center gap-1.5"
          >
            <div className="relative">
              <Search className="w-3.5 h-3.5 sl-muted absolute left-2.5 top-2" />
              <input
                value={query}
                onFocus={() => setSearchFocused(true)}
                onBlur={() => setTimeout(() => setSearchFocused(false), 160)}
                onChange={e => {
                  setQuery(e.target.value);
                  if (vibeResults) setVibeResults(null);
                  setActiveIdx(0);
                }}
                placeholder="Search or vibe (Enter)..."
                className="sl-input pl-7 pr-2.5 py-1 text-xs w-52 sm:w-60"
              />
            </div>
            <button
              type="submit"
              disabled={!query.trim() || vibeLoading}
              className="sl-btn-accent px-2.5 py-1 text-xs flex items-center gap-1 disabled:opacity-40"
              title="Search Owned Vault by 512-D CLAP audio mood/vibe"
            >
              <Sparkles className="w-3 h-3" />
              {vibeLoading ? "..." : "Vibe"}
            </button>
            {vibeResults && (
              <button
                type="button"
                onClick={() => {
                  setVibeResults(null);
                  setQuery("");
                  setActiveIdx(0);
                }}
                className="sl-btn-ghost px-2 py-1 text-xs flex items-center gap-1"
                title="Clear Vibe search"
              >
                <X className="w-3 h-3" /> Reset
              </button>
            )}
          </form>
        </div>

        {!vibeResults && (
          <div className="flex items-center gap-1.5 sl-muted">
            <select
              value={sortBy}
              onChange={e => {
                setSortBy(e.target.value);
                setActiveIdx(0);
              }}
              className="sl-input px-2 py-1 text-xs"
            >
              <option value="artist">Artist (A–Z)</option>
              <option value="year">Newest</option>
              <option value="plays">Most Played</option>
              <option value="recent">Recently Added</option>
            </select>
          </div>
        )}
      </div>

      {/* Quick CLAP Mood Chips (only when search focused & empty) */}
      {searchFocused && !query && !vibeResults && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {[
            "dreamy shoegaze reverb",
            "quiet acoustic folk",
            "heavy distorted punk",
            "late night ambient",
          ].map(mood => (
            <button
              key={mood}
              type="button"
              onMouseDown={e => {
                e.preventDefault();
                runVaultVibe(mood);
              }}
              className="sl-btn-ghost px-2.5 py-0.5 flex items-center gap-1"
            >
              <Sparkles className="w-2.5 h-2.5" style={{ color: "var(--sl-accent-2)" }} />
              {mood}
            </button>
          ))}
        </div>
      )}

      {/* Genre Browsing Pills */}
      {!vibeResults && topGenres.length > 0 && (
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 text-[11px]">
          <button
            onClick={() => {
              setGenreFilter("all");
              setActiveIdx(0);
            }}
            className="px-2.5 py-1 rounded-full border shrink-0 transition"
            style={
              genreFilter === "all"
                ? { background: "var(--sl-accent-soft)", borderColor: "var(--sl-accent-border)", color: "var(--sl-accent)" }
                : { background: "var(--sl-surface)", borderColor: "var(--sl-border)", color: "var(--sl-muted)" }
            }
          >
            All Genres
          </button>
          {topGenres.map(([g, count]) => (
            <button
              key={g}
              onClick={() => {
                setGenreFilter(prev => (prev === g ? "all" : g));
                setActiveIdx(0);
              }}
              className="px-2.5 py-1 rounded-full border shrink-0 transition capitalize flex items-center gap-1.5"
              style={
                genreFilter === g
                  ? { background: "var(--sl-accent-soft)", borderColor: "var(--sl-accent-border)", color: "var(--sl-accent)" }
                  : { background: "var(--sl-surface)", borderColor: "var(--sl-border)", color: "var(--sl-text-soft)" }
              }
            >
              <span>{g}</span>
              <span className="sl-mono text-[9px] opacity-65">{count}</span>
            </button>
          ))}
        </div>
      )}

      {/* Empty Filter State */}
      {!albums.length ? (
        <div className="sl-panel py-14 text-center text-xs sl-muted">No owned albums match that filter.</div>
      ) : viewMode === "coverflow" ? (
        <div className="space-y-4">
          <CoverFlow
            items={albums}
            activeIndex={activeIdx}
            onChangeIndex={setActiveIdx}
            onCenterClick={alb => onPlayVault?.(alb, 0)}
            playingKey={playingVaultId}
            getKey={alb => alb.vault_album_id}
            renderCornerBadge={alb => (
              <>
                <span
                  className="sl-mono text-[10px] font-semibold px-2 py-0.5 rounded shadow"
                  style={
                    alb.is_lossless
                      ? { background: "rgba(217,164,65,0.92)", color: "#14110F" }
                      : { background: "rgba(20,17,15,0.86)", color: "#CFC7BC", border: "1px solid var(--sl-border-strong)" }
                  }
                >
                  {alb.format_badge}
                </span>
                {vibeResults?.scoreById?.has(alb.vault_album_id) && (
                  <span
                    className="sl-mono text-[10px] font-semibold px-1.5 py-0.5 rounded shadow"
                    style={{ background: "rgba(0,0,0,0.72)", color: "#fff" }}
                  >
                    {Math.round((vibeResults.scoreById.get(alb.vault_album_id) || 0) * 100)}%
                  </span>
                )}
              </>
            )}
            renderBottomStrip={alb => {
              const isThisAlbum = playingVaultId === alb.vault_album_id;
              const isQueued = albumQueue.some(q => q.vault_album_id === alb.vault_album_id);
              const hasPdfBooklet = (alb.extras || []).some(e => e.kind === "pdf");
              const albGenres = (alb.genres || "")
                .split(",")
                .map(g => g.trim().toLowerCase())
                .filter(Boolean)
                .slice(0, 2);
              return (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="sl-display text-base font-semibold truncate">{alb.album}</span>
                      {alb.year && <span className="sl-mono text-xs sl-muted">({alb.year})</span>}
                    </div>
                    <div className="text-xs sl-text-soft flex flex-wrap items-center gap-2 mt-0.5">
                      <span className="font-medium">{alb.artist}</span>
                      <span className="sl-muted">·</span>
                      <span className="sl-mono text-[11px] sl-muted">
                        {alb.track_count} tracks · {fmtAlbumDur(alb.total_duration_s)} · {fmtSize(alb.total_bytes)}
                      </span>
                      {alb.plays > 0 && (
                        <>
                          <span className="sl-muted">·</span>
                          <span className="sl-mono text-[11px]" style={{ color: "var(--sl-accent)" }}>
                            {alb.plays} plays{alb.archetype ? ` · ${alb.archetype}` : ""}
                          </span>
                        </>
                      )}
                    </div>
                    {albGenres.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1 mt-1.5">
                        {albGenres.map(g => (
                          <button
                            key={g}
                            type="button"
                            onClick={() => {
                              setGenreFilter(prev => (prev === g ? "all" : g));
                              setActiveIdx(0);
                            }}
                            className="px-2 py-0.5 rounded-full border text-[10px] capitalize transition"
                            style={
                              genreFilter === g
                                ? {
                                    background: "var(--sl-accent-soft)",
                                    borderColor: "var(--sl-accent-border)",
                                    color: "var(--sl-accent)",
                                  }
                                : {
                                    background: "var(--sl-surface-2)",
                                    borderColor: "var(--sl-border)",
                                    color: "var(--sl-muted)",
                                  }
                            }
                            title={`Filter Owned Vault by ${g}`}
                          >
                            {g}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="flex items-center gap-2 flex-wrap">
                    <button
                      onClick={() => onPlayVault?.(alb, 0)}
                      className="sl-btn-accent px-3.5 py-1.5 text-xs flex items-center gap-1.5"
                    >
                      {isThisAlbum && isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                      {isThisAlbum && isPlaying ? "Pause Album" : isThisAlbum ? "Resume" : "Play Full Album"}
                    </button>
                    {onEnqueueVault && (
                      <button
                        onClick={() => onEnqueueVault(alb)}
                        disabled={isQueued}
                        className="sl-btn-ghost px-2.5 py-1.5 text-xs flex items-center gap-1 disabled:opacity-60"
                        style={isQueued ? { borderColor: "var(--sl-good-border)", color: "var(--sl-good)" } : undefined}
                        title={isQueued ? "Already in Up Next album queue" : "Queue full album to play Up Next"}
                      >
                        {isQueued ? <Check className="w-3.5 h-3.5" /> : <ListPlus className="w-3.5 h-3.5" />}
                        {isQueued ? "Queued" : "Up Next"}
                      </button>
                    )}
                    {hasPdfBooklet && (
                      <button
                        onClick={() => openBooklets(alb)}
                        className="sl-btn-ghost px-3 py-1.5 text-xs flex items-center gap-1.5"
                        title="Open PDF booklet"
                      >
                        <BookOpen className="w-3.5 h-3.5" style={{ color: "var(--sl-info)" }} />
                        Booklet
                      </button>
                    )}
                    {alb.has_clap && onJumpToGalaxy && (
                      <button
                        onClick={() => onJumpToGalaxy(alb.artist)}
                        className="sl-btn-ghost px-2.5 py-1.5 text-xs flex items-center gap-1"
                        title="Warp to this star in Observatory"
                      >
                        <Sparkles className="w-3.5 h-3.5" style={{ color: "var(--sl-accent-2)" }} /> Starfield
                      </button>
                    )}
                  </div>
                </div>
              );
            }}
          />

          {/* Full Interactive Tracklist for Center Album */}
          {activeAlbum && (() => {
            const discGroups = groupTracksByDisc(activeAlbum.tracks || []);
            const isMultiDisc = discGroups.length > 1;
            return (
              <div className="sl-panel p-4">
                <div className="flex items-center justify-between mb-2.5">
                  <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
                    Tracklist{isMultiDisc ? ` · ${discGroups.length} Discs` : ""}
                  </div>
                  <div className="sl-mono text-[10px] sl-muted">
                    {activeAlbum.track_count} tracks · {fmtAlbumDur(activeAlbum.total_duration_s)}
                  </div>
                </div>
                <div className="space-y-3">
                  {discGroups.map(group => (
                    <div key={group.disc}>
                      {isMultiDisc && (
                        <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted px-2.5 pb-1 mb-1 border-b sl-divider flex items-center justify-between">
                          <span>Disc {group.disc}</span>
                          <span>{group.items.length} tracks</span>
                        </div>
                      )}
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-0.5">
                        {group.items.map(({ tr, idx: i }) => {
                          const isCurrentTrack =
                            playingVaultId === activeAlbum.vault_album_id && nowPlaying?.idx === i;
                          return (
                            <button
                              key={tr.id}
                              onClick={() => onPlayVault?.(activeAlbum, i)}
                              className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded text-left text-xs transition hover:bg-[var(--sl-surface-2)]"
                              style={
                                isCurrentTrack
                                  ? { background: "var(--sl-accent-soft)", color: "var(--sl-accent)", border: "1px solid var(--sl-accent-border)" }
                                  : { border: "1px solid transparent" }
                              }
                            >
                              <span className="flex items-center gap-2 min-w-0">
                                <span className="sl-mono text-[10px] sl-muted w-6 shrink-0">
                                  {isCurrentTrack && isPlaying ? "▶" : String(tr.track_num || i + 1).padStart(2, "0")}
                                </span>
                                <span className="truncate font-medium">{tr.title}</span>
                              </span>
                              <span className="sl-mono text-[10px] sl-muted shrink-0">
                                {fmtDur(tr.duration_s)}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            );
          })()}
        </div>
      ) : (
        /* Clean Full-Album Table List View */
        <div className="sl-panel overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b sl-divider sl-mono text-[10px] uppercase sl-muted text-left">
                <th className="py-2.5 pl-4 pr-2">Album</th>
                <th className="py-2.5 px-2">Year</th>
                <th className="py-2.5 px-2">Format</th>
                <th className="py-2.5 px-2">Tracks</th>
                <th className="py-2.5 px-2">Size</th>
                <th className="py-2.5 px-2">12y Plays</th>
                <th className="py-2.5 pr-4 pl-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {albums.map((alb, idx) => {
                const isThis = playingVaultId === alb.vault_album_id;
                const isExpanded = expandedListId === alb.vault_album_id;
                return (
                  <React.Fragment key={alb.vault_album_id}>
                    <tr
                      onClick={() => setExpandedListId(prev => (prev === alb.vault_album_id ? null : alb.vault_album_id))}
                      className="border-b sl-divider last:border-0 hover:bg-[var(--sl-surface-2)] transition cursor-pointer"
                    >
                      <td className="py-2 pl-4 pr-2">
                        <div className="flex items-center gap-2.5">
                          <span className="sl-muted shrink-0">
                            {isExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                          </span>
                          {alb.cover_url ? (
                            <img src={alb.cover_url} alt="" className="w-9 h-9 sl-sleeve object-cover border sl-divider shrink-0" />
                          ) : (
                            <div className="w-9 h-9 sl-sleeve flex items-center justify-center sl-panel-sub shrink-0">
                              <Disc3 className="w-4 h-4 sl-muted" />
                            </div>
                          )}
                          <div className="min-w-0">
                            <div className="font-semibold truncate max-w-[280px]">{alb.album}</div>
                            <div className="text-[11px] sl-muted truncate max-w-[280px] flex items-center gap-1.5">
                              <span className="truncate">{alb.artist}</span>
                              {(alb.genres || "")
                                .split(",")
                                .map(g => g.trim().toLowerCase())
                                .filter(Boolean)
                                .slice(0, 2)
                                .map(g => (
                                  <button
                                    key={g}
                                    type="button"
                                    onClick={e => {
                                      e.stopPropagation();
                                      setGenreFilter(prev => (prev === g ? "all" : g));
                                      setActiveIdx(0);
                                    }}
                                    className="px-1.5 py-0 rounded-full border text-[9px] capitalize shrink-0 hover:border-[var(--sl-accent-border)]"
                                    style={{ borderColor: "var(--sl-border)", background: "var(--sl-surface-2)" }}
                                  >
                                    {g}
                                  </button>
                                ))}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-2 px-2 sl-mono sl-muted">{alb.year || "—"}</td>
                      <td className="py-2 px-2">
                        <span
                          className="sl-mono text-[10px] px-1.5 py-0.5 rounded"
                          style={
                            alb.is_lossless
                              ? { background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)" }
                              : { background: "var(--sl-surface-2)", color: "var(--sl-muted)" }
                          }
                        >
                          {alb.format_badge}
                        </span>
                      </td>
                      <td className="py-2 px-2 sl-mono sl-muted">
                        {alb.track_count} · {fmtAlbumDur(alb.total_duration_s)}
                      </td>
                      <td className="py-2 px-2 sl-mono sl-muted">{fmtSize(alb.total_bytes)}</td>
                      <td className="py-2 px-2 sl-mono">
                        {alb.plays > 0 ? <span style={{ color: "var(--sl-accent)" }}>{alb.plays}</span> : <span className="sl-muted">—</span>}
                      </td>
                      <td className="py-2 pr-4 pl-2 text-right" onClick={e => e.stopPropagation()}>
                        <div className="inline-flex items-center gap-1.5">
                          {(alb.extras || []).some(e => e.kind === "pdf") && (
                            <button
                              onClick={() => openBooklets(alb)}
                              className="sl-btn-ghost px-2 py-1 text-[11px]"
                              title="Open PDF booklet"
                            >
                              <BookOpen className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {onEnqueueVault && (
                            <button
                              onClick={() => onEnqueueVault(alb)}
                              disabled={albumQueue.some(q => q.vault_album_id === alb.vault_album_id)}
                              className="sl-btn-ghost px-2 py-1 text-[11px] disabled:opacity-50"
                              title="Queue full album to play Up Next"
                            >
                              {albumQueue.some(q => q.vault_album_id === alb.vault_album_id) ? (
                                <Check className="w-3.5 h-3.5" style={{ color: "var(--sl-good)" }} />
                              ) : (
                                <ListPlus className="w-3.5 h-3.5" />
                              )}
                            </button>
                          )}
                          <button
                            onClick={() => {
                              setActiveIdx(idx);
                              setExpandedListId(alb.vault_album_id);
                              onPlayVault?.(alb, 0);
                            }}
                            className="sl-btn-accent px-2.5 py-1 text-[11px] inline-flex items-center gap-1"
                          >
                            {isThis && isPlaying ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
                            {isThis && isPlaying ? "Pause" : "Play"}
                          </button>
                        </div>
                      </td>
                    </tr>
                    {isExpanded && (() => {
                      const discGroups = groupTracksByDisc(alb.tracks || []);
                      const isMultiDisc = discGroups.length > 1;
                      return (
                        <tr className="border-b sl-divider" style={{ background: "var(--sl-rail)" }}>
                          <td colSpan={7} className="px-6 py-3 space-y-2.5">
                            {discGroups.map(group => (
                              <div key={group.disc}>
                                {isMultiDisc && (
                                  <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted px-2.5 pb-1 mb-1 border-b sl-divider">
                                    Disc {group.disc}
                                  </div>
                                )}
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-0.5">
                                  {group.items.map(({ tr, idx: ti }) => {
                                    const isCurrent = isThis && nowPlaying?.idx === ti;
                                    return (
                                      <button
                                        key={tr.id}
                                        onClick={() => onPlayVault?.(alb, ti)}
                                        className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded text-left text-xs transition hover:bg-[var(--sl-surface-2)]"
                                        style={
                                          isCurrent
                                            ? { background: "var(--sl-accent-soft)", color: "var(--sl-accent)", border: "1px solid var(--sl-accent-border)" }
                                            : { border: "1px solid transparent" }
                                        }
                                      >
                                        <span className="flex items-center gap-2 min-w-0">
                                          <span className="sl-mono text-[10px] sl-muted w-6 shrink-0">
                                            {isCurrent && isPlaying ? "▶" : String(tr.track_num || ti + 1).padStart(2, "0")}
                                          </span>
                                          <span className="truncate font-medium">{tr.title}</span>
                                        </span>
                                        <span className="sl-mono text-[10px] sl-muted shrink-0">{fmtDur(tr.duration_s)}</span>
                                      </button>
                                    );
                                  })}
                                </div>
                              </div>
                            ))}
                          </td>
                        </tr>
                      );
                    })()}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Booklet / Liner Notes / Jacket Scans Modal */}
      {bookletAlbum && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          style={{ background: "rgba(10,8,6,0.82)", backdropFilter: "blur(6px)" }}
          onClick={() => setBookletAlbum(null)}
        >
          <div
            className="sl-panel w-full max-w-4xl max-h-[88vh] flex flex-col overflow-hidden"
            onClick={e => e.stopPropagation()}
          >
            <div className="px-4 py-3 border-b sl-divider flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="sl-display text-sm font-semibold truncate">
                  {bookletAlbum.artist} — {bookletAlbum.album}
                </div>
                <div className="sl-mono text-[10px] sl-muted">
                  Artwork, Jacket Scans & Liner Notes ({bookletAlbum.extras?.length || 0} files)
                </div>
              </div>
              <button onClick={() => setBookletAlbum(null)} className="sl-btn-ghost p-1.5">
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Extra File Tabs */}
            <div className="px-4 py-2 border-b sl-divider flex flex-wrap items-center gap-1.5 bg-[var(--sl-rail)]">
              {(bookletAlbum.extras || []).map((ex, i) => (
                <button
                  key={ex.idx}
                  onClick={() => setActiveExtraIdx(i)}
                  className="px-2.5 py-1 rounded text-[11px] truncate max-w-[260px] transition"
                  style={
                    i === activeExtraIdx
                      ? { background: "var(--sl-accent)", color: "var(--sl-accent-fg)", fontWeight: 600 }
                      : { background: "var(--sl-surface-2)", color: "var(--sl-text-soft)" }
                  }
                  title={ex.name}
                >
                  {ex.kind === "pdf" ? "PDF · " : ""}
                  {ex.name}
                </button>
              ))}
            </div>

            {/* Viewer Stage */}
            <div className="flex-1 overflow-auto p-4 flex flex-col items-center justify-center bg-[#0d0b09]">
              {(() => {
                const ex = (bookletAlbum.extras || [])[activeExtraIdx];
                if (!ex) return null;
                if (ex.kind === "image") {
                  return (
                    <img
                      src={ex.url}
                      alt={ex.name}
                      className="max-h-[66vh] max-w-full object-contain rounded shadow-2xl border sl-divider"
                    />
                  );
                }
                if (ex.kind === "pdf") {
                  return (
                    <iframe
                      src={ex.url}
                      title={ex.name}
                      className="w-full h-[66vh] rounded border sl-divider bg-white"
                    />
                  );
                }
                return (
                  <iframe
                    src={ex.url}
                    title={ex.name}
                    className="w-full h-[60vh] rounded border sl-divider bg-[#181512]"
                  />
                );
              })()}
            </div>

            {(bookletAlbum.extras || [])[activeExtraIdx] && (
              <div className="px-4 py-2 border-t sl-divider flex items-center justify-between text-xs bg-[var(--sl-rail)]">
                <span className="sl-mono text-[10px] sl-muted truncate">
                  {(bookletAlbum.extras || [])[activeExtraIdx].name}
                </span>
                <a
                  href={(bookletAlbum.extras || [])[activeExtraIdx].url}
                  target="_blank"
                  rel="noreferrer"
                  className="sl-btn-ghost px-2.5 py-1 text-[11px] flex items-center gap-1"
                >
                  Open Full File <ExternalLink className="w-3 h-3" />
                </a>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
