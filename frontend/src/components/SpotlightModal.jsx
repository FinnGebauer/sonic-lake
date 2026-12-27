import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Search,
  X,
  Plus,
  Compass,
  Ticket,
  ListMusic,
  FolderPlus,
  ExternalLink,
  Disc3,
} from "lucide-react";
import { hiResCover } from "../utils/coverUrl.js";

function shortPlName(name) {
  if (!name) return "";
  if (name.toLowerCase() === "need to listen") return "Backlog";
  if (name.toLowerCase().startsWith("best of")) return name;
  const m = name.match(/^([A-Za-zÄÖÜäöü]{3})[A-Za-zÄÖÜäöü&\s]*(\d{4})$/);
  if (m) return `${m[1]} ${m[2].slice(2)}`;
  return name.length > 14 ? `${name.slice(0, 12)}…` : name;
}

export default function SpotlightModal({
  open,
  onClose,
  playlistsData,
  onRefreshPlaylists,
  onOpenPlaylist,
  onJumpToGalaxy,
  onJumpToConcerts,
  concerts = [],
}) {
  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [searchBusy, setSearchBusy] = useState(false);
  const [busyKey, setBusyKey] = useState(null);
  const [statusMsg, setStatusMsg] = useState("");
  const inputRef = useRef(null);

  const pinned = playlistsData?.pinned || {};
  const allPlaylists = playlistsData?.playlists || [];
  const suggestedCreate = playlistsData?.suggested_create || [];

  const targetPlaylists = useMemo(
    () =>
      [
        pinned.current_month && { ...pinned.current_month, short: shortPlName(pinned.current_month.name), accent: "good" },
        pinned.need_to_listen && { ...pinned.need_to_listen, short: "Backlog", accent: "accent" },
        pinned.best_of && { ...pinned.best_of, short: shortPlName(pinned.best_of.name), accent: "gold" },
      ].filter(Boolean),
    [pinned]
  );

  useEffect(() => {
    if (open) {
      setStatusMsg("");
      setTimeout(() => inputRef.current?.focus(), 40);
    } else {
      setQuery("");
      setSearchResults([]);
      setStatusMsg("");
    }
  }, [open]);

  const localMatches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (q.length < 2) return { playlists: [], shows: [] };
    const playlists = allPlaylists
      .filter(p => p.name.toLowerCase().includes(q))
      .slice(0, 3);
    const shows = concerts
      .filter(
        c =>
          c.rsvp_status !== "hidden" &&
          c.rsvp_status !== "cant_go" &&
          `${c.matched_artist || ""} ${c.title || ""} ${c.venue || ""}`.toLowerCase().includes(q)
      )
      .slice(0, 3);
    return { playlists, shows };
  }, [query, allPlaylists, concerts]);

  async function runSpotifySearch(e) {
    e?.preventDefault();
    const q = query.trim();
    if (q.length < 2) return;
    setSearchBusy(true);
    setStatusMsg("");
    try {
      const res = await fetch(`/api/spotify/search-albums?q=${encodeURIComponent(q)}`).then(r => r.json());
      setSearchResults(res.items || []);
      if (!(res.items || []).length) {
        setStatusMsg(`No Spotify albums found for "${q}".`);
      }
    } catch (_) {
      setStatusMsg("Could not search Spotify right now.");
    } finally {
      setSearchBusy(false);
    }
  }

  async function addAlbumDirectly(alb, targetPl) {
    if (!targetPl?.id) return;
    setBusyKey(`${alb.spotify_album_id}:${targetPl.id}`);
    setStatusMsg("");
    try {
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(targetPl.id)}/add-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          spotify_album_id: alb.spotify_album_id,
          artist: alb.artist,
          album: alb.album,
        }),
      });
      const d = await res.json();
      if (res.ok) {
        const dupe = d.skipped_dupes ? ` (${d.skipped_dupes} already in list)` : "";
        setStatusMsg(`✓ ${alb.artist} — ${alb.album} (${d.tracks_added} trk${dupe}) → ${targetPl.name}`);
        onRefreshPlaylists?.(true);
      } else {
        setStatusMsg(d.detail || "Failed to add album");
      }
    } finally {
      setBusyKey(null);
    }
  }

  async function createSuggested(name) {
    setBusyKey(`create:${name}`);
    setStatusMsg("");
    try {
      const res = await fetch("/api/spotify/playlists/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, public: false }),
      });
      const d = await res.json();
      if (res.ok && d.playlist?.id) {
        await onRefreshPlaylists?.(true);
        setStatusMsg(`✓ Created "${d.playlist.name}" on Spotify`);
        onOpenPlaylist?.(d.playlist.id);
        onClose();
      } else {
        setStatusMsg(d.detail || "Could not create playlist");
      }
    } finally {
      setBusyKey(null);
    }
  }

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[10vh] px-4"
      style={{ background: "rgba(8, 7, 6, 0.72)", backdropFilter: "blur(6px)" }}
      onClick={onClose}
    >
      <div
        className="sl-panel w-full max-w-2xl overflow-hidden shadow-2xl"
        style={{ borderColor: "var(--sl-border-strong)" }}
        onClick={e => e.stopPropagation()}
      >
        {/* Search Bar */}
        <form onSubmit={runSpotifySearch} className="flex items-center gap-2.5 px-4 py-3 border-b sl-divider">
          <Search className="w-4 h-4 shrink-0" style={{ color: "var(--sl-accent)" }} />
          <input
            ref={inputRef}
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search Spotify full albums to drop in 1 click, or jump to artist / show / playlist..."
            className="flex-1 bg-transparent text-sm outline-none placeholder:text-[var(--sl-muted)]"
          />
          <button
            type="submit"
            disabled={searchBusy || query.trim().length < 2}
            className="sl-btn-accent px-3 py-1 text-xs shrink-0 disabled:opacity-40"
          >
            {searchBusy ? "Searching..." : "Spotify"}
          </button>
          <button type="button" onClick={onClose} className="sl-btn-ghost p-1" title="Close (Esc)">
            <X className="w-4 h-4" />
          </button>
        </form>

        <div className="max-h-[68vh] overflow-y-auto p-3.5 space-y-3 text-xs">
          {statusMsg && (
            <div
              className="sl-mono text-[11px] px-3 py-2 rounded"
              style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
            >
              {statusMsg}
            </div>
          )}

          {/* Quick Local Jumps */}
          {query.trim().length >= 2 && (
            <div className="space-y-1.5">
              <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted px-1">Quick Jump</div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  onClick={() => {
                    onJumpToGalaxy?.(query.trim());
                    onClose();
                  }}
                  className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1.5"
                >
                  <Compass className="w-3.5 h-3.5" style={{ color: "var(--sl-accent)" }} />
                  Locate &quot;{query.trim()}&quot; in Galaxy
                </button>
                {localMatches.shows.map(sh => (
                  <button
                    key={sh.show_id}
                    onClick={() => {
                      onJumpToConcerts?.(sh.matched_artist || sh.title);
                      onClose();
                    }}
                    className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1.5"
                  >
                    <Ticket className="w-3.5 h-3.5" style={{ color: "var(--sl-good)" }} />
                    {sh.matched_artist || sh.title} · {sh.venue} ({sh.event_date?.slice(5)})
                  </button>
                ))}
                {localMatches.playlists.map(pl => (
                  <button
                    key={pl.id}
                    onClick={() => {
                      onOpenPlaylist?.(pl.id);
                      onClose();
                    }}
                    className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1.5"
                  >
                    <ListMusic className="w-3.5 h-3.5" style={{ color: "var(--sl-accent-2)" }} />
                    Open {pl.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Suggested New Month / Year Playlists */}
          {suggestedCreate.length > 0 && !searchResults.length && (
            <div className="flex flex-wrap items-center gap-2 px-1">
              <span className="sl-mono text-[10px] uppercase tracking-wider sl-muted">Create Playlist:</span>
              {suggestedCreate.map(s => (
                <button
                  key={s.name}
                  disabled={busyKey === `create:${s.name}`}
                  onClick={() => createSuggested(s.name)}
                  className="flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-medium transition disabled:opacity-45"
                  style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
                >
                  <FolderPlus className="w-3 h-3" /> + Create {s.name}
                </button>
              ))}
            </div>
          )}

          {/* Spotify Full-Album Search Results */}
          {searchResults.length > 0 ? (
            <div className="space-y-1.5">
              <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted px-1">
                Spotify Full Albums ({searchResults.length})
              </div>
              {searchResults.map(alb => (
                <div key={alb.spotify_album_id} className="sl-panel-sub p-2.5 flex items-center gap-3">
                  {alb.cover_url ? (
                    <img src={hiResCover(alb.cover_url)} alt="" className="w-12 h-12 sl-sleeve object-cover border sl-divider shrink-0" />
                  ) : (
                    <div className="w-12 h-12 sl-sleeve border sl-divider shrink-0 flex items-center justify-center sl-muted" style={{ background: "var(--sl-rail)" }}>
                      <Disc3 className="w-4 h-4" />
                    </div>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="font-semibold truncate">
                      {alb.artist} — <span className="sl-display">{alb.album}</span>
                    </div>
                    <div className="sl-mono text-[10px] sl-muted">
                      {alb.release_date?.slice(0, 4) || "—"} · {alb.total_tracks} tracks
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-end gap-1 shrink-0">
                    {targetPlaylists.map(pl => {
                      const isBusy = busyKey === `${alb.spotify_album_id}:${pl.id}`;
                      return (
                        <button
                          key={pl.id}
                          disabled={isBusy}
                          onClick={() => addAlbumDirectly(alb, pl)}
                          className="px-2 py-1 rounded text-[11px] font-medium flex items-center gap-1 transition disabled:opacity-45"
                          style={
                            pl.accent === "good"
                              ? { background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }
                              : pl.accent === "gold"
                                ? { background: "var(--sl-accent-2-soft)", border: "1px solid var(--sl-accent-2-border)", color: "var(--sl-accent-2)" }
                                : { background: "var(--sl-surface-2)", border: "1px solid var(--sl-border)", color: "var(--sl-text)" }
                          }
                          title={`Append full album to ${pl.name}`}
                        >
                          <Plus className="w-3 h-3" /> {isBusy ? "..." : pl.short}
                        </button>
                      );
                    })}
                    {alb.spotify_url && (
                      <a
                        href={alb.spotify_url}
                        target="_blank"
                        rel="noreferrer"
                        className="sl-btn-ghost p-1"
                        title="Open on Spotify"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="py-5 text-center sl-muted space-y-1">
              <div>Type an artist or album and press <kbd className="sl-mono px-1.5 py-0.5 rounded" style={{ background: "var(--sl-surface-2)" }}>Enter</kbd> to drop complete studio albums onto Spotify.</div>
              <div className="sl-mono text-[10px]">Duplicate-safe · Original tracklist order · Full albums only</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
