import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ListMusic,
  RefreshCw,
  ExternalLink,
  Star,
  Trash2,
  Search,
  FolderPlus,
  List,
  GalleryHorizontalEnd,
  CheckCircle2,
  Sparkles,
  Play,
  Pause,
  RotateCcw,
} from "lucide-react";
import { hiResCover } from "../utils/coverUrl.js";
import CoverFlow from "./CoverFlow.jsx";

export default function PlaylistView({
  playlistId,
  onSelectPlaylist,
  playlistsData,
  onRefreshPlaylists,
  onPlay,
  nowPlaying,
  isPlaying,
}) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState("");
  const [spinFilter, setSpinFilter] = useState("all"); // 'all' | 'unspun' | 'graduated'
  const [viewMode, setViewMode] = useState("flow"); // 'flow' (default) | 'list'
  const [flowIdx, setFlowIdx] = useState(0);
  const [busyKey, setBusyKey] = useState(null);
  const [statusMsg, setStatusMsg] = useState("");

  // Forgotten Obsessions Rotation Controls (graduated from retired Lab tab)
  const [forgMode, setForgMode] = useState("top");
  const [clapFlow, setClapFlow] = useState(true);
  const [forgBusy, setForgBusy] = useState(false);

  const pinned = playlistsData?.pinned || {};
  const allPlaylists = playlistsData?.playlists || [];
  const suggestedCreate = playlistsData?.suggested_create || [];
  const currentPl = allPlaylists.find(p => p.id === playlistId);

  const isBestOfList = Boolean(pinned.best_of && pinned.best_of.id === playlistId);
  const isForgottenList = Boolean(currentPl?.name?.toLowerCase().includes("forgotten obsessions"));
  const showPromote = Boolean(pinned.best_of && pinned.best_of.id !== playlistId);

  const activeReqRef = useRef({ seq: 0, ctrl: null });

  async function loadAlbums(pid, refreshLb = false, forceSpotify = false) {
    if (!pid) return;
    if (activeReqRef.current.ctrl) {
      activeReqRef.current.ctrl.abort();
    }
    const ctrl = new AbortController();
    const seq = activeReqRef.current.seq + 1;
    activeReqRef.current = { seq, ctrl };

    setLoading(true);
    setStatusMsg("");
    try {
      const params = new URLSearchParams();
      if (refreshLb) params.set("refresh_lb", "true");
      if (forceSpotify) params.set("force_spotify", "true");
      const qs = params.toString() ? `?${params}` : "";
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(pid)}/albums${qs}`, {
        signal: ctrl.signal,
      });
      if (activeReqRef.current.seq !== seq) return;
      if (res.ok) {
        const d = await res.json();
        if (activeReqRef.current.seq !== seq) return;
        setData(d);
        if (!d.cache_hit) {
          onRefreshPlaylists?.(true);
        }
      } else {
        setData(null);
      }
    } catch (err) {
      if (err?.name === "AbortError") return;
      if (activeReqRef.current.seq === seq) setData(null);
    } finally {
      if (activeReqRef.current.seq === seq) setLoading(false);
    }
  }

  useEffect(() => {
    setData(null);
    setSpinFilter("all");
    setFlowIdx(0);
    if (playlistId) loadAlbums(playlistId, false, false);
    return () => {
      if (activeReqRef.current.ctrl) {
        activeReqRef.current.ctrl.abort();
      }
    };
  }, [playlistId]);

  async function rotateForgotten() {
    setForgBusy(true);
    setStatusMsg("Curating 10 full albums & sequencing CLAP album flow...");
    try {
      const res = await fetch("/api/spotify/forgotten-playlist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: forgMode,
          album_count: 10,
          full_albums: true,
          clap_sequence: clapFlow,
          update_in_place: true,
        }),
      });
      const d = await res.json();
      if (!res.ok) {
        setStatusMsg(d.detail || "Rotation failed");
      } else {
        setStatusMsg(`✓ Rotated ${d.album_count} full albums (${d.track_count} tracks) in Spotify!`);
        await loadAlbums(playlistId, true, true);
      }
    } finally {
      setForgBusy(false);
    }
  }

  async function removeAlbum(alb) {
    if (!playlistId) return;
    setBusyKey(`rm:${alb.spotify_album_id}`);
    const isBounced = !isBestOfList && alb.played_tracks > 0 && alb.completion_pct < 25;
    try {
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(playlistId)}/remove-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          track_uris: alb.track_uris,
          mark_heard_keys: alb.graduated && alb.canonical_album_key ? [alb.canonical_album_key] : [],
          bounced_keys: isBounced && alb.canonical_album_key ? [alb.canonical_album_key] : [],
        }),
      });
      if (res.ok) {
        setData(prev =>
          prev
            ? {
                ...prev,
                album_count: Math.max(0, (prev.album_count || 1) - 1),
                total_tracks: Math.max(0, (prev.total_tracks || 0) - alb.track_count),
                graduated_count: Math.max(0, (prev.graduated_count || 0) - (alb.graduated ? 1 : 0)),
                albums: prev.albums.filter(x => x.spotify_album_id !== alb.spotify_album_id),
              }
            : prev
        );
        setStatusMsg(
          `Removed ${alb.artist} — ${alb.album} (${alb.track_count} tracks)${isBounced ? " · noted early bounce for Rocchio" : ""}`
        );
        onRefreshPlaylists?.(true);
      }
    } finally {
      setBusyKey(null);
    }
  }

  async function sweepGraduated() {
    if (!playlistId || !data?.albums?.length) return;
    const grads = data.albums.filter(a => a.graduated);
    if (!grads.length) return;
    if (!window.confirm(`Remove ${grads.length} already-spun album(s) from "${currentPl?.name || "this playlist"}"?`)) {
      return;
    }
    setBusyKey("sweep");
    try {
      const allUris = grads.flatMap(a => a.track_uris || []);
      const heardKeys = grads.map(a => a.canonical_album_key).filter(Boolean);
      const gradIds = new Set(grads.map(a => a.spotify_album_id));
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(playlistId)}/remove-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ track_uris: allUris, mark_heard_keys: heardKeys }),
      });
      if (res.ok) {
        setData(prev =>
          prev
            ? {
                ...prev,
                album_count: prev.albums.filter(x => !gradIds.has(x.spotify_album_id)).length,
                total_tracks: Math.max(0, (prev.total_tracks || 0) - allUris.length),
                graduated_count: 0,
                albums: prev.albums.filter(x => !gradIds.has(x.spotify_album_id)),
              }
            : prev
        );
        setStatusMsg(`✓ Swept ${grads.length} finished album(s) (${allUris.length} tracks)`);
        onRefreshPlaylists?.(true);
      }
    } finally {
      setBusyKey(null);
    }
  }

  async function promoteToBestOf(alb) {
    if (!pinned.best_of?.id) return;
    setBusyKey(`prom:${alb.spotify_album_id}`);
    try {
      const res = await fetch("/api/spotify/playlist/promote-album", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          spotify_album_id: alb.spotify_album_id,
          canonical_album_key: alb.canonical_album_key,
          target_playlist_id: pinned.best_of.id,
          artist: alb.artist,
          album: alb.album,
        }),
      });
      const d = await res.json();
      if (res.ok) {
        setStatusMsg(`★ Promoted ${alb.artist} — ${alb.album} (${d.tracks_added} trk) → ${pinned.best_of.name}`);
        onRefreshPlaylists?.(true);
      }
    } finally {
      setBusyKey(null);
    }
  }

  async function handlePlay(alb) {
    if (!onPlay) return;
    const ok = await onPlay(alb);
    if (ok === false) {
      setStatusMsg(`No 30s Deezer preview found for ${alb.artist} — ${alb.album}`);
    }
  }

  async function createSuggested(name) {
    setBusyKey(`create:${name}`);
    try {
      const res = await fetch("/api/spotify/playlists/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, public: false }),
      });
      const d = await res.json();
      if (res.ok && d.playlist?.id) {
        await onRefreshPlaylists?.(true);
        onSelectPlaylist?.(d.playlist.id);
        setStatusMsg(`Created "${d.playlist.name}" on Spotify`);
      }
    } finally {
      setBusyKey(null);
    }
  }

  const graduatedCount = data?.graduated_count || 0;
  const unspunCount = Math.max(0, (data?.album_count || 0) - graduatedCount);

  const visibleAlbums = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return (data?.albums || []).filter(a => {
      if (spinFilter === "unspun" && a.graduated) return false;
      if (spinFilter === "graduated" && !a.graduated) return false;
      return !q || `${a.artist} ${a.album} ${a.year || ""}`.toLowerCase().includes(q);
    });
  }, [data, filter, spinFilter]);

  return (
    <div className="space-y-4">
      {/* Header Bar */}
      <div className="sl-panel p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className="sl-mono text-[10px] uppercase tracking-wider px-2 py-0.5 rounded"
                style={{ background: "var(--sl-good-soft)", color: "var(--sl-good)", border: "1px solid var(--sl-good-border)" }}
              >
                Spotify Playlist · Full Albums
              </span>
              {isBestOfList && (
                <span
                  className="sl-mono text-[10px] px-2 py-0.5 rounded"
                  style={{ background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)", border: "1px solid var(--sl-accent-2-border)" }}
                  title="New Best Of albums auto-sync into your MusicDB Google Sheet on Sunday refresh"
                >
                  Auto-syncs → MusicDB
                </span>
              )}
              {data && (
                <span className="sl-mono text-xs sl-muted">
                  {data.album_count} albums · {data.total_tracks} tracks
                  {data.cache_hit ? " · instant cache" : ""}
                  {data.lb_live_synced ? " · ListenBrainz live" : ""}
                </span>
              )}
            </div>
            <h2 className="sl-display text-2xl font-semibold truncate">{currentPl?.name || "Spotify Playlist"}</h2>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {allPlaylists.length > 1 && (
              <select
                value={playlistId || ""}
                onChange={e => onSelectPlaylist?.(e.target.value)}
                className="sl-input text-xs px-2.5 py-1.5 max-w-[200px]"
              >
                {allPlaylists.map(pl => (
                  <option key={pl.id} value={pl.id}>
                    {pl.name} ({pl.album_count != null ? `${pl.album_count} alb` : `${pl.tracks_total} trk`})
                  </option>
                ))}
              </select>
            )}
            <button
              onClick={() => {
                onRefreshPlaylists?.(true);
                loadAlbums(playlistId, true, true);
              }}
              className="sl-btn-ghost flex items-center gap-1.5 text-xs px-2.5 py-1.5"
              title="Refresh Spotify playlist & live ListenBrainz plays"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Sync Plays
            </button>
            {currentPl?.url && (
              <a href={currentPl.url} target="_blank" rel="noreferrer" className="sl-btn-ghost flex items-center gap-1.5 text-xs px-2.5 py-1.5">
                Spotify <ExternalLink className="w-3.5 h-3.5" />
              </a>
            )}
          </div>
        </div>

        {/* Inline Rotation Strip for Forgotten Obsessions */}
        {isForgottenList && (
          <div
            className="rounded-lg px-3 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
            style={{ background: "var(--sl-surface-2)", border: "1px solid var(--sl-good-border)" }}
          >
            <div className="flex flex-wrap items-center gap-2">
              <RotateCcw className="w-3.5 h-3.5" style={{ color: "var(--sl-good)" }} />
              <span className="font-medium">Auto-Rotate 10 Full Albums:</span>
              <select value={forgMode} onChange={e => setForgMode(e.target.value)} className="sl-input px-2 py-1 text-xs">
                <option value="top">Top Forgotten (2y+)</option>
                <option value="evergreen">Forgotten Evergreens (1y+)</option>
                <option value="flash">Flash-in-the-Pan Check-In (2y+)</option>
                <option value="mood">Current Mood Revisits (CLAP)</option>
                <option value="rotating">Weighted Shuffle (2y+)</option>
                <option value="deep_cut">4y+ Deep Cuts</option>
              </select>
              <label className="flex items-center gap-1.5 sl-text-soft cursor-pointer">
                <input
                  type="checkbox"
                  checked={clapFlow}
                  onChange={e => setClapFlow(e.target.checked)}
                  style={{ accentColor: "var(--sl-accent)" }}
                />
                CLAP Flow
              </label>
            </div>
            <button
              onClick={rotateForgotten}
              disabled={forgBusy}
              className="sl-btn-good flex items-center gap-1.5 px-3 py-1.5 text-xs disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${forgBusy ? "animate-spin" : ""}`} />
              {forgBusy ? "Rotating..." : "Rotate 10"}
            </button>
          </div>
        )}
      </div>

      {/* ListenBrainz Graduation Banner when viewing Spun */}
      {!isBestOfList && spinFilter === "graduated" && graduatedCount > 0 && (
        <div
          className="sl-panel px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs"
          style={{ borderColor: "var(--sl-good-border)", background: "var(--sl-good-soft)" }}
        >
          <div className="flex items-center gap-2.5">
            <CheckCircle2 className="w-4 h-4 shrink-0" style={{ color: "var(--sl-good)" }} />
            <span>
              <strong style={{ color: "var(--sl-good)" }}>{graduatedCount} album(s)</strong> with ≥60% of tracks played on ListenBrainz.
            </span>
          </div>
          <button
            disabled={busyKey === "sweep"}
            onClick={sweepGraduated}
            className="sl-btn-good px-3 py-1 text-[11px] flex items-center gap-1.5 disabled:opacity-50"
          >
            <Sparkles className="w-3 h-3" />
            {busyKey === "sweep" ? "Sweeping..." : `Sweep All ${graduatedCount}`}
          </button>
        </div>
      )}

      {/* Search, Spin Filter & Flow/List Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[240px]">
          <div className="relative flex-1 min-w-[200px] max-w-sm">
            <Search className="w-3.5 h-3.5 sl-muted absolute left-3 top-2.5" />
            <input
              value={filter}
              onChange={e => setFilter(e.target.value)}
              placeholder="Filter albums in this playlist..."
              className="sl-input w-full text-xs pl-8 pr-3 py-2"
            />
          </div>

          {!isBestOfList && (
            <div className="sl-pill-bar flex items-center p-0.5 text-[11px]">
              {[
                ["all", `All (${data?.album_count || 0})`],
                ["unspun", `Unspun (${unspunCount})`],
                ["graduated", `Spun ✓ (${graduatedCount})`],
              ].map(([k, lbl]) => (
                <button
                  key={k}
                  onClick={() => setSpinFilter(k)}
                  className="px-2.5 py-1 rounded font-medium transition"
                  style={
                    spinFilter === k
                      ? { background: "var(--sl-surface-2)", color: "var(--sl-text)" }
                      : { color: "var(--sl-muted)" }
                  }
                >
                  {lbl}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {suggestedCreate.map(s => (
            <button
              key={s.name}
              disabled={busyKey === `create:${s.name}`}
              onClick={() => createSuggested(s.name)}
              className="flex items-center gap-1 text-xs px-2.5 py-1.5 rounded transition disabled:opacity-50"
              style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
            >
              <FolderPlus className="w-3.5 h-3.5" /> + Create &quot;{s.name}&quot;
            </button>
          ))}
          <div className="sl-pill-bar flex items-center p-0.5">
            <button
              onClick={() => setViewMode("flow")}
              className="flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-medium transition"
              style={viewMode === "flow" ? { background: "var(--sl-surface-2)", color: "var(--sl-text)" } : { color: "var(--sl-muted)" }}
              title="3D Vinyl Cover Flow (default)"
            >
              <GalleryHorizontalEnd className="w-3.5 h-3.5" /> Flow
            </button>
            <button
              onClick={() => setViewMode("list")}
              className="flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-medium transition"
              style={viewMode === "list" ? { background: "var(--sl-surface-2)", color: "var(--sl-text)" } : { color: "var(--sl-muted)" }}
              title="Compact Album List"
            >
              <List className="w-3.5 h-3.5" /> List
            </button>
          </div>
        </div>
      </div>

      {statusMsg && (
        <div
          className="sl-mono text-xs px-3 py-2 rounded"
          style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
        >
          {statusMsg}
        </div>
      )}

      {/* Albums Content: Cover Flow (Default) or Compact List */}
      {loading ? (
        <div className="sl-panel py-20 text-center text-xs sl-muted">Loading full albums from Spotify...</div>
      ) : !visibleAlbums.length ? (
        <div className="sl-panel py-16 text-center space-y-2">
          <ListMusic className="w-6 h-6 mx-auto sl-muted" />
          <div className="text-sm">No albums in this view.</div>
          <div className="text-xs sl-muted">
            Press <strong>⌘K</strong> or push from <strong>Discover</strong> to drop complete studio albums here.
          </div>
        </div>
      ) : viewMode === "flow" ? (
        <CoverFlow
          items={visibleAlbums}
          activeIndex={Math.min(flowIdx, Math.max(0, visibleAlbums.length - 1))}
          onChangeIndex={setFlowIdx}
          getKey={alb => alb.spotify_album_id}
          playingKey={isPlaying ? nowPlaying?.key : null}
          onCenterClick={alb => handlePlay(alb)}
          renderCornerBadge={alb => (
            <>
              {alb.graduated ? (
                <span
                  className="sl-mono text-[10px] font-medium px-1.5 py-0.5 rounded"
                  style={{ background: "rgba(13,26,18,0.86)", color: "#6BBF8E", border: "1px solid rgba(107,191,142,0.45)" }}
                >
                  {alb.full_spins > 1 ? `Spun ${alb.full_spins}×` : "Spun 1×"}
                </span>
              ) : alb.played_tracks > 0 ? (
                <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded" style={{ background: "rgba(0,0,0,0.68)", color: "#D9A441" }}>
                  {alb.played_tracks}/{alb.track_count} trk
                </span>
              ) : (
                <span />
              )}
              <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded" style={{ background: "rgba(0,0,0,0.68)", color: "#fff" }}>
                {alb.track_count} trk
              </span>
            </>
          )}
          renderBottomStrip={alb => {
            const isThisPlaying = isPlaying && nowPlaying?.key === alb.canonical_album_key;
            return (
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex flex-wrap items-baseline gap-2">
                    <h3 className="sl-display text-lg font-semibold truncate">{alb.album}</h3>
                    <span className="text-sm sl-text-soft truncate">{alb.artist}</span>
                    {alb.in_musicdb && (
                      <span className="sl-mono text-[10px] px-1.5 py-0 rounded" style={{ background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)" }}>
                        In MusicDB ✓
                      </span>
                    )}
                  </div>
                  <div className="sl-mono text-[11px] sl-muted">
                    {alb.year || "—"} · {alb.track_count} tracks{alb.added_at ? ` · added ${alb.added_at}` : ""}
                    {alb.graduated ? ` · ${alb.full_spins > 1 ? `Spun ${alb.full_spins}×` : "Spun 1×"} on ListenBrainz` : ""}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 text-xs shrink-0">
                  {onPlay && (
                    <button onClick={() => handlePlay(alb)} className="sl-btn-accent px-2.5 py-1.5 flex items-center gap-1">
                      {isThisPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                      {isThisPlaying ? "Pause" : "Preview"}
                    </button>
                  )}
                  {showPromote && (
                    <button
                      disabled={busyKey === `prom:${alb.spotify_album_id}`}
                      onClick={() => promoteToBestOf(alb)}
                      className="flex items-center gap-1 px-2.5 py-1.5 rounded font-medium transition disabled:opacity-40"
                      style={{ background: "var(--sl-accent-2-soft)", border: "1px solid var(--sl-accent-2-border)", color: "var(--sl-accent-2)" }}
                      title={`Promote full album → ${pinned.best_of.name}`}
                    >
                      <Star className="w-3.5 h-3.5" /> Best Of
                    </button>
                  )}
                  <a
                    href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${alb.artist} ${alb.album}`)}&searchtype=l`}
                    target="_blank"
                    rel="noreferrer"
                    className="sl-btn-ghost sl-mono text-[11px] px-2 py-1.5"
                  >
                    RYM
                  </a>
                  <a
                    href={`https://bandcamp.com/search?q=${encodeURIComponent(`${alb.artist} ${alb.album}`)}&item_type=a`}
                    target="_blank"
                    rel="noreferrer"
                    className="sl-btn-ghost sl-mono text-[11px] px-2 py-1.5"
                  >
                    BC
                  </a>
                  {alb.spotify_url && (
                    <a href={alb.spotify_url} target="_blank" rel="noreferrer" className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1">
                      Spotify <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                  <button
                    disabled={busyKey === `rm:${alb.spotify_album_id}`}
                    onClick={() => removeAlbum(alb)}
                    className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1 hover:text-[var(--sl-bad)] disabled:opacity-40"
                    title={`Remove entire album (${alb.track_count} tracks)`}
                  >
                    <Trash2 className="w-3.5 h-3.5" /> Remove
                  </button>
                </div>
              </div>
            );
          }}
        />
      ) : (
        <div className="sl-panel overflow-hidden">
          <div
            className="grid grid-cols-12 px-4 py-2 sl-mono text-[10px] uppercase tracking-wider sl-muted border-b sl-divider"
            style={{ background: "var(--sl-surface-2)" }}
          >
            <span className="col-span-5">Album / Artist</span>
            <span className="col-span-2">ListenBrainz</span>
            <span className="col-span-2">Year · Tracks</span>
            <span className="col-span-1">Added</span>
            <span className="col-span-2 text-right">Actions</span>
          </div>
          <div className="divide-y sl-divider">
            {visibleAlbums.map(alb => {
              const isThisPlaying = isPlaying && nowPlaying?.key === alb.canonical_album_key;
              return (
                <div key={alb.spotify_album_id} className="grid grid-cols-12 items-center px-4 py-2.5 text-xs hover:bg-[var(--sl-surface-2)] transition">
                  <div className="col-span-5 flex items-center gap-3 min-w-0 pr-3">
                    <button
                      onClick={() => handlePlay(alb)}
                      className="relative w-10 h-10 sl-sleeve overflow-hidden shrink-0 border sl-divider group"
                      style={{ background: "var(--sl-surface-2)" }}
                      title="Play 30s preview"
                    >
                      {alb.cover_url ? (
                        <img src={hiResCover(alb.cover_url)} alt="" className="w-full h-full object-cover" loading="lazy" />
                      ) : (
                        <div className="w-full h-full" />
                      )}
                      <span
                        className={`absolute inset-0 flex items-center justify-center transition ${
                          isThisPlaying ? "bg-black/45 opacity-100" : "bg-black/0 opacity-0 group-hover:bg-black/45 group-hover:opacity-100"
                        }`}
                        style={{ color: "var(--sl-accent)" }}
                      >
                        {isThisPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                      </span>
                    </button>
                    <div className="min-w-0">
                      <div className="font-semibold truncate flex items-center gap-1.5">
                        <span className="truncate">{alb.album}</span>
                        {alb.in_musicdb && (
                          <span className="sl-mono text-[9px] px-1 rounded shrink-0" style={{ background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)" }}>
                            MDB✓
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] sl-muted truncate">{alb.artist}</div>
                    </div>
                  </div>
                  <div className="col-span-2 sl-mono text-[11px]">
                    {alb.graduated ? (
                      <span style={{ color: "var(--sl-good)" }}>
                        {alb.full_spins > 1 ? `Spun ${alb.full_spins}×` : "Spun 1×"}
                      </span>
                    ) : alb.played_tracks > 0 ? (
                      <span style={{ color: "var(--sl-accent-2)" }}>{alb.played_tracks}/{alb.track_count} trk</span>
                    ) : (
                      <span className="sl-muted">Unspun</span>
                    )}
                  </div>
                  <div className="col-span-2 sl-mono text-[11px] sl-muted">
                    {alb.year || "—"} · {alb.track_count} trk
                  </div>
                  <div className="col-span-1 sl-mono text-[11px] sl-muted">
                    {alb.added_at?.slice(5) || "—"}
                  </div>
                  <div className="col-span-2 flex items-center justify-end gap-1.5">
                    {showPromote && (
                      <button
                        disabled={busyKey === `prom:${alb.spotify_album_id}`}
                        onClick={() => promoteToBestOf(alb)}
                        className="p-1.5 rounded transition disabled:opacity-40"
                        style={{
                          background: "var(--sl-accent-2-soft)",
                          border: "1px solid var(--sl-accent-2-border)",
                          color: "var(--sl-accent-2)",
                        }}
                        title={`Promote full album → ${pinned.best_of.name}`}
                      >
                        <Star className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button
                      disabled={busyKey === `rm:${alb.spotify_album_id}`}
                      onClick={() => removeAlbum(alb)}
                      className="sl-btn-ghost p-1.5 disabled:opacity-40 hover:text-[var(--sl-bad)]"
                      title={`Remove entire album (${alb.track_count} tracks)`}
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
