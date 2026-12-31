import React, { useEffect, useState } from "react";
import {
  Activity,
  Disc3,
  Compass,
  Ticket,
  Play,
  Pause,
  SkipBack,
  SkipForward,
  Volume2,
  Search,
  Power,
  RefreshCw,
  FolderPlus,
  BarChart3,
  HardDrive,
  ListMusic,
  Sparkles,
  X,
} from "lucide-react";
import CrateDigger from "./components/CrateDigger.jsx";
import ObservatoryView from "./components/ObservatoryView.jsx";
import ConcertsView from "./components/ConcertsView.jsx";
import PlaylistView from "./components/PlaylistView.jsx";
import VaultView from "./components/VaultView.jsx";
import SpotlightModal from "./components/SpotlightModal.jsx";
import SystemHealthDrawer from "./components/SystemHealthDrawer.tsx";
import NowPlayingStarDrawer from "./components/NowPlayingStarDrawer.tsx";
import {
  getCopenhagenTours,
  getHealth,
  getSystemStatus,
  postShutdown,
  postTriage,
} from "./api/client.ts";
import { useAudioPlayer } from "./hooks/useAudioPlayer.ts";
import { hiResCover } from "./utils/coverUrl.js";

function fmtPlayerTime(sec) {
  if (!sec || !Number.isFinite(sec)) return "0:00";
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, "0")}`;
}

export default function App() {
  const [tab, setTab] = useState("discover"); // 'discover' | 'observatory' | 'concerts' | 'playlist'
  const [activePlaylistId, setActivePlaylistId] = useState(null);
  const [observatoryLens, setObservatoryLens] = useState(null);
  const [galaxyFocusArtist, setGalaxyFocusArtist] = useState(null);
  const [discoverSeed, setDiscoverSeed] = useState(null);
  const [concertFocusQuery, setConcertFocusQuery] = useState("");
  const [vaultFocusRequest, setVaultFocusRequest] = useState(null);
  const [health, setHealth] = useState(null);
  const [systemStatus, setSystemStatus] = useState(null);
  const [healthDrawerOpen, setHealthDrawerOpen] = useState(false);
  const [concertsCache, setConcertsCache] = useState([]);
  const [concertBadge, setConcertBadge] = useState(null);
  const [spotlightOpen, setSpotlightOpen] = useState(false);
  const [playlistsData, setPlaylistsData] = useState(null);
  const [tracklistOpen, setTracklistOpen] = useState(false);
  const [starDrawerOpen, setStarDrawerOpen] = useState(false);

  const isDesktopApp = typeof window !== "undefined" && Boolean(window.__TAURI_INTERNALS__);

  // Dual-deck gapless audio player (lossless Vault + Up Next album queue + macOS Media Keys + resume)
  const {
    nowPlaying,
    albumQueue,
    isPlaying,
    curTime,
    durTime,
    volume,
    scrobbledTrackId,
    togglePlayPause,
    seekTo,
    setVolume,
    playVaultAlbum,
    playAlbum,
    switchTrack,
    enqueueVaultAlbum,
    removeQueuedAlbum,
    clearAlbumQueue,
  } = useAudioPlayer();

  async function refreshPlaylists(force = false) {
    try {
      const p = await fetch(`/api/spotify/playlists?refresh=${force ? "true" : "false"}`).then(r => (r.ok ? r.json() : null));
      if (p) setPlaylistsData(p);
    } catch (_) {}
  }

  async function refreshMeta() {
    try {
      const [h, c, s] = await Promise.all([
        getHealth(),
        getCopenhagenTours(false).catch(() => null),
        getSystemStatus().catch(() => null),
      ]);
      setHealth(h);
      if (s) setSystemStatus(s);
      if (c?.matches) {
        setConcertsCache(c.matches);
        const visibleCount = c.matches.filter(m => m.rsvp_status !== "hidden" && m.rsvp_status !== "cant_go").length;
        setConcertBadge(visibleCount);
      } else if (c && typeof c.matched_count === "number") {
        setConcertBadge(c.matched_count);
      }
    } catch (_) {}
  }

  useEffect(() => {
    refreshMeta();
    refreshPlaylists(false);
  }, []);

  // Spacebar toggles play/pause; ⌘K / Ctrl+K opens Spotlight
  useEffect(() => {
    function onKey(e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSpotlightOpen(v => !v);
        return;
      }
      if (e.key === "Escape" && spotlightOpen) {
        setSpotlightOpen(false);
        return;
      }
      if (e.code === "Space" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
        if (nowPlaying) {
          e.preventDefault();
          togglePlayPause();
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nowPlaying, spotlightOpen, togglePlayPause]);

  async function triageAlbum(key, status, artist, album) {
    await postTriage({ canonical_album_key: key, status, artist, album });
    refreshMeta();
  }

  const tabs = [
    { id: "discover", label: "Discover", icon: Disc3 },
    { id: "vault", label: "Owned Vault", icon: HardDrive, badge: health?.vault_albums || null },
    { id: "observatory", label: "Observatory", icon: Compass },
    { id: "concerts", label: "Concerts", icon: Ticket, badge: concertBadge },
  ];

  const pinned = playlistsData?.pinned || {};
  const forgottenPl = (playlistsData?.playlists || []).find(p =>
    p.name.toLowerCase().includes("forgotten obsessions")
  );
  const railPlaylists = [
    pinned.current_month && { ...pinned.current_month, label: pinned.current_month.name, role: "Month" },
    pinned.need_to_listen && { ...pinned.need_to_listen, label: pinned.need_to_listen.name, role: "Backlog" },
    pinned.best_of && { ...pinned.best_of, label: pinned.best_of.name, role: "Year" },
    forgottenPl && { ...forgottenPl, label: "Forgotten Obsessions", role: "Auto" },
  ].filter(Boolean);

  function openPlaylistView(pid) {
    setActivePlaylistId(pid);
    setTab("playlist");
  }

  function jumpToStar(artistName) {
    setGalaxyFocusArtist(artistName);
    setObservatoryLens("starfield");
    setTab("observatory");
  }

  function seedDiscover(seed) {
    setDiscoverSeed(seed);
    setTab("discover");
  }

  function jumpToNowPlaying() {
    if (nowPlaying?.source === "vault" && nowPlaying.vault_album_id) {
      setTracklistOpen(false);
      setTab("vault");
      setVaultFocusRequest({ id: nowPlaying.vault_album_id, nonce: Date.now() });
    } else {
      setTracklistOpen(v => !v);
    }
  }

  async function createSuggestedPlaylist(name) {
    const res = await fetch("/api/spotify/playlists/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, public: false }),
    });
    const d = await res.json();
    if (res.ok && d.playlist?.id) {
      await refreshPlaylists(true);
      openPlaylistView(d.playlist.id);
    }
  }

  return (
    <div className="min-h-screen flex flex-col lg:flex-row pb-16" style={{ background: "var(--sl-bg)", color: "var(--sl-text)" }}>
      {isDesktopApp && (
        <div
          data-tauri-drag-region
          className="fixed top-0 left-0 right-0 h-7 z-40 select-none"
          aria-hidden="true"
        />
      )}
      {/* Mobile / Tablet Compact Top Bar */}
      <header className="lg:hidden sticky top-0 z-30 border-b sl-divider px-4 py-2.5 flex flex-wrap items-center justify-between gap-2" style={{ background: "var(--sl-rail)" }}>
        <div className="flex items-center gap-2">
          <span className="w-2.5 h-2.5 rounded-full" style={{ background: "var(--sl-accent)" }} />
          <span className="sl-display font-semibold text-sm">Sonic Lake</span>
        </div>
        <nav className="sl-pill-bar flex items-center gap-1 p-0.5">
          {tabs.map(({ id, label, icon: Icon, badge }) => (
            <button
              key={id}
              onClick={() => setTab(id)}
              className="flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded transition"
              style={
                tab === id
                  ? { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" }
                  : { color: "var(--sl-muted)" }
              }
            >
              <Icon className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">{label}</span>
              {badge > 0 && <span className="sl-mono text-[10px] opacity-80">{badge}</span>}
            </button>
          ))}
        </nav>
        <button
          onClick={() => setSpotlightOpen(true)}
          className="sl-btn-ghost flex items-center gap-1.5 px-2.5 py-1 text-xs"
          title="Spotlight Quick Add (⌘K)"
        >
          <Search className="w-3.5 h-3.5" /> <span className="sl-mono text-[10px]">⌘K</span>
        </button>
      </header>

      {/* Desktop Slim Persistent Left Sidebar Rail */}
      <aside
        className={`relative z-20 hidden lg:flex flex-col justify-between w-[232px] shrink-0 sl-rail border-r sticky top-0 h-[calc(100vh-58px)] overflow-y-auto px-3.5 pb-3.5 select-none ${
          isDesktopApp ? "pt-8" : "pt-3.5"
        }`}
      >
        <div className="space-y-5">
          {/* Brand Header + Direct Shortcut into Observatory Timeline */}
          <div className="px-1.5 space-y-1">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div
                  className="w-7 h-7 rounded-lg flex items-center justify-center"
                  style={{ background: "var(--sl-accent-soft)", border: "1px solid var(--sl-accent-border)", color: "var(--sl-accent)" }}
                >
                  <Disc3 className="w-4 h-4" />
                </div>
                <span className="sl-display font-semibold text-base tracking-tight">Sonic Lake</span>
              </div>
              <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded sl-muted" style={{ background: "var(--sl-surface-2)" }}>
                v3.0
              </span>
            </div>
            {health && (
              <button
                onClick={() => {
                  setObservatoryLens("timeline");
                  setTab("observatory");
                }}
                className="w-full text-left sl-mono text-[10px] sl-muted hover:text-[var(--sl-accent)] pl-0.5 flex items-center gap-1 transition"
                title="Open 12-Year Timeline in Observatory"
              >
                <BarChart3 className="w-3 h-3 shrink-0 opacity-75" />
                <span>
                  {Math.round(health.deduped_listens / 1000)}k listens · {health.clap_embedded.toLocaleString()} stars
                </span>
              </button>
            )}
          </div>

          {/* Primary Workspace Nav (3 Focused Tabs) */}
          <div className="space-y-1">
            <div className="sl-mono text-[10px] uppercase tracking-wider px-2 pb-1 sl-muted">Workspace</div>
            {tabs.map(({ id, label, icon: Icon, badge }) => {
              const active = tab === id;
              return (
                <button
                  key={id}
                  onClick={() => setTab(id)}
                  className="w-full flex items-center justify-between px-2.5 py-2 rounded text-xs font-medium transition"
                  style={
                    active
                      ? {
                          background: "var(--sl-surface-2)",
                          color: "var(--sl-text)",
                          border: "1px solid var(--sl-border-strong)",
                          boxShadow: "inset 3px 0 0 var(--sl-accent)",
                        }
                      : {
                          color: "var(--sl-muted)",
                          border: "1px solid transparent",
                        }
                  }
                >
                  <span className="flex items-center gap-2">
                    <Icon className="w-3.5 h-3.5" style={active ? { color: "var(--sl-accent)" } : undefined} />
                    {label}
                  </span>
                  {badge > 0 && (
                    <span
                      className="sl-mono text-[10px] px-1.5 py-0 rounded-full"
                      style={
                        active
                          ? { background: "var(--sl-accent-soft)", color: "var(--sl-accent)" }
                          : { background: "var(--sl-surface-2)", color: "var(--sl-text-soft)" }
                      }
                    >
                      {badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {/* Live Spotify Playlists Rail */}
          <div className="space-y-1.5 pt-2 border-t sl-divider">
            <div className="flex items-center justify-between px-2">
              <span className="sl-mono text-[10px] uppercase tracking-wider sl-muted">Spotify Rail</span>
              <button
                onClick={() => refreshPlaylists(true)}
                className="sl-muted hover:text-[var(--sl-text)] p-0.5"
                title="Refresh Spotify playlists"
              >
                <RefreshCw className="w-3 h-3" />
              </button>
            </div>

            <button
              onClick={() => setSpotlightOpen(true)}
              className="sl-btn-ghost w-full flex items-center justify-between px-2.5 py-1.5 text-xs"
              title="Spotlight: search Spotify albums, Observatory stars, or Concerts (⌘K)"
            >
              <span className="flex items-center gap-1.5">
                <Search className="w-3.5 h-3.5 sl-muted" /> Quick Add
              </span>
              <kbd className="sl-mono text-[10px] px-1 rounded sl-muted" style={{ background: "var(--sl-rail)", border: "1px solid var(--sl-border)" }}>
                ⌘K
              </kbd>
            </button>

            <div className="space-y-0.5 pt-1">
              {railPlaylists.map(pl => {
                const isActive = tab === "playlist" && activePlaylistId === pl.id;
                return (
                  <button
                    key={pl.id}
                    onClick={() => openPlaylistView(pl.id)}
                    className="w-full text-left px-2.5 py-1.5 rounded text-xs flex items-center justify-between gap-2 transition"
                    style={
                      isActive
                        ? {
                            background: "var(--sl-surface-2)",
                            color: "var(--sl-text)",
                            border: "1px solid var(--sl-good-border)",
                          }
                        : {
                            color: "var(--sl-text-soft)",
                            border: "1px solid transparent",
                          }
                    }
                    title={
                      pl.album_count != null
                        ? `${pl.name} · ${pl.album_count} albums (${pl.tracks_total} tracks)`
                        : `Open album manager for ${pl.name} (${pl.tracks_total} tracks)`
                    }
                  >
                    <span className="truncate">{pl.label || pl.name}</span>
                    <span className="sl-mono text-[10px] sl-muted shrink-0">
                      {pl.album_count != null ? `${pl.album_count} alb` : `${pl.tracks_total} trk`}
                    </span>
                  </button>
                );
              })}

              {(playlistsData?.suggested_create || []).slice(0, 1).map(s => (
                <button
                  key={s.name}
                  onClick={() => createSuggestedPlaylist(s.name)}
                  className="w-full text-left px-2.5 py-1.5 rounded text-[11px] flex items-center gap-1.5 transition hover:opacity-90"
                  style={{ color: "var(--sl-good)" }}
                >
                  <FolderPlus className="w-3 h-3 shrink-0" /> + Create {s.name}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Bottom System Health & Server Controls */}
        <div className="pt-3 border-t sl-divider space-y-1.5">
          <button
            onClick={() => setHealthDrawerOpen(true)}
            className="sl-btn-ghost w-full flex items-center justify-between px-2.5 py-1.5 text-[11px]"
            title="Inspect engine diagnostics, data freshness, and logs"
          >
            <span className="flex items-center gap-1.5">
              <Activity className="w-3 h-3" style={{ color: systemStatus?.recent_issue_count ? "#fbbf24" : "var(--sl-good)" }} />
              <span>System Health</span>
            </span>
            <span
              className="sl-mono text-[10px] px-1.5 py-0 rounded"
              style={
                systemStatus?.recent_issue_count
                  ? { background: "rgba(245, 158, 11, 0.16)", color: "#fbbf24" }
                  : { background: "var(--sl-good-soft)", color: "var(--sl-good)" }
              }
            >
              {systemStatus?.recent_issue_count ? `${systemStatus.recent_issue_count} warn` : "OK"}
            </span>
          </button>

          {!isDesktopApp && (
            <button
              onClick={async () => {
                if (window.confirm("Stop the local Sonic Lake server?")) {
                  await postShutdown().catch(() => {});
                  window.close();
                }
              }}
              className="sl-btn-ghost w-full flex items-center justify-center gap-1.5 py-1.5 text-[11px] hover:text-[var(--sl-bad)]"
              title="Stop local Sonic Lake server"
            >
              <Power className="w-3 h-3" /> Stop Server
            </button>
          )}
        </div>
      </aside>

      {/* Main Content Stage */}
      <main
        className={`relative z-10 flex-1 min-w-0 px-5 pb-4 max-w-[1600px] w-full mx-auto ${
          isDesktopApp ? "pt-7" : "pt-4"
        }`}
      >
        {tab === "discover" && (
          <CrateDigger
            onPlay={playAlbum}
            onSwitchTrack={switchTrack}
            nowPlaying={nowPlaying}
            isPlaying={isPlaying}
            onTriage={triageAlbum}
            currentMonthPlaylist={playlistsData?.pinned?.current_month || null}
            needToListenPlaylist={playlistsData?.pinned?.need_to_listen || null}
            allPlaylists={playlistsData?.playlists || []}
            initialSeed={discoverSeed}
            onClearInitialSeed={() => setDiscoverSeed(null)}
            onPlaylistMutated={() => {
              refreshPlaylists(true);
              refreshMeta();
            }}
          />
        )}
        {tab === "vault" && (
          <VaultView
            onPlayVault={playVaultAlbum}
            onEnqueueVault={enqueueVaultAlbum}
            albumQueue={albumQueue}
            nowPlaying={nowPlaying}
            isPlaying={isPlaying}
            onJumpToGalaxy={jumpToStar}
            onVaultChanged={refreshMeta}
            focusAlbumRequest={vaultFocusRequest}
          />
        )}
        {tab === "observatory" && (
          <ObservatoryView
            initialLens={observatoryLens}
            onClearInitialLens={() => setObservatoryLens(null)}
            onPlay={playAlbum}
            nowPlaying={nowPlaying}
            isPlaying={isPlaying}
            focusArtist={galaxyFocusArtist}
            onFocused={() => setGalaxyFocusArtist(null)}
            needToListenPlaylist={playlistsData?.pinned?.need_to_listen || null}
            onSeedDiscover={seedDiscover}
            onPlaylistMutated={() => {
              refreshPlaylists(true);
              refreshMeta();
            }}
          />
        )}
        {tab === "concerts" && (
          <ConcertsView
            initialQuery={concertFocusQuery}
            onClearInitialQuery={() => setConcertFocusQuery("")}
            onJumpToGalaxy={jumpToStar}
          />
        )}
        {tab === "playlist" && (
          <PlaylistView
            playlistId={activePlaylistId || pinned.current_month?.id || pinned.need_to_listen?.id}
            onSelectPlaylist={pid => setActivePlaylistId(pid)}
            playlistsData={playlistsData}
            onRefreshPlaylists={refreshPlaylists}
            onPlay={playAlbum}
            nowPlaying={nowPlaying}
            isPlaying={isPlaying}
          />
        )}
      </main>

      {/* Centered Spotlight Modal (⌘K Quick Add + Jump) */}
      <SpotlightModal
        open={spotlightOpen}
        onClose={() => setSpotlightOpen(false)}
        playlistsData={playlistsData}
        onRefreshPlaylists={refreshPlaylists}
        onOpenPlaylist={openPlaylistView}
        concerts={concertsCache}
        onJumpToGalaxy={jumpToStar}
        onJumpToConcerts={q => {
          setConcertFocusQuery(q);
          setTab("concerts");
        }}
      />

      {/* System Health Diagnostics Drawer */}
      <SystemHealthDrawer
        open={healthDrawerOpen}
        onClose={() => setHealthDrawerOpen(false)}
        onStatusLoaded={s => setSystemStatus(s)}
      />

      {/* Now-Playing Star & Connections Slide-In Drawer */}
      <NowPlayingStarDrawer
        open={starDrawerOpen}
        onClose={() => setStarDrawerOpen(false)}
        nowPlaying={nowPlaying}
        isPlaying={isPlaying}
        onPlay={playAlbum}
        onOpenFullStarfield={jumpToStar}
      />

      {/* Context-Aware Hi-Fi Audio Bar (30s Previews + Lossless Full-Album Vault Player) */}
      {(nowPlaying || tab === "discover" || tab === "playlist" || tab === "observatory" || tab === "vault") && (
        <footer
          className="fixed bottom-0 left-0 right-0 z-30 border-t sl-divider backdrop-blur px-5 py-2"
          style={{ background: "color-mix(in srgb, var(--sl-rail) 95%, transparent)" }}
        >
          <div className="max-w-[1600px] mx-auto flex items-center justify-between gap-4">
            {nowPlaying ? (
              <>
                <button
                  type="button"
                  onClick={jumpToNowPlaying}
                  className="flex items-center gap-3 min-w-0 shrink-0 max-w-[340px] text-left rounded px-1.5 py-0.5 -ml-1.5 hover:bg-[var(--sl-surface-2)] transition"
                  title={
                    nowPlaying.source === "vault"
                      ? "Jump to this album in Owned Vault"
                      : "Click to toggle tracklist"
                  }
                >
                  {nowPlaying.cover && (
                    <img src={hiResCover(nowPlaying.cover)} alt="" className="w-10 h-10 sl-sleeve object-cover border sl-divider shrink-0" />
                  )}
                  <div className="min-w-0">
                    <div className="text-xs font-semibold truncate flex items-center gap-1.5">
                      <span className="truncate">
                        {nowPlaying.artist} — <span className="sl-display">{nowPlaying.album}</span>
                      </span>
                      {nowPlaying.source === "vault" && nowPlaying.format_badge && (
                        <span
                          className="sl-mono text-[9px] px-1.5 py-0 rounded shrink-0"
                          style={
                            nowPlaying.is_lossless
                              ? { background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)", border: "1px solid var(--sl-accent-2-border)" }
                              : { background: "var(--sl-surface-2)", color: "var(--sl-muted)" }
                          }
                        >
                          {nowPlaying.format_badge}
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] sl-mono truncate flex items-center gap-1.5" style={{ color: "var(--sl-accent)" }}>
                      <span className="truncate">
                        {isPlaying ? "▶ " : "❚❚ "}
                        {nowPlaying.source === "vault" ? `${nowPlaying.idx + 1}/${nowPlaying.tracks.length} · ` : ""}
                        {nowPlaying.tracks[nowPlaying.idx]?.title}
                      </span>
                      {nowPlaying.source === "vault" && scrobbledTrackId === nowPlaying.tracks[nowPlaying.idx]?.id && (
                        <span className="text-[9px] px-1 rounded shrink-0" style={{ background: "var(--sl-good-soft)", color: "var(--sl-good)" }}>
                          ✓ LB
                        </span>
                      )}
                    </div>
                  </div>
                </button>

                {nowPlaying.source === "vault" ? (
                  <div className="flex items-center gap-3 flex-1 max-w-2xl">
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        onClick={() => switchTrack(Math.max(0, nowPlaying.idx - 1))}
                        disabled={nowPlaying.idx <= 0}
                        className="sl-btn-ghost p-1.5 disabled:opacity-30"
                        title="Previous track"
                      >
                        <SkipBack className="w-3.5 h-3.5" />
                      </button>
                      <button
                        onClick={togglePlayPause}
                        className="sl-btn-accent w-8 h-8 rounded-full flex items-center justify-center shrink-0"
                        title="Spacebar to play/pause"
                      >
                        {isPlaying ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4 ml-0.5" />}
                      </button>
                      <button
                        onClick={() => switchTrack(Math.min(nowPlaying.tracks.length - 1, nowPlaying.idx + 1), true)}
                        disabled={nowPlaying.idx >= nowPlaying.tracks.length - 1}
                        className="sl-btn-ghost p-1.5 disabled:opacity-30"
                        title="Next track"
                      >
                        <SkipForward className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    <div className="flex items-center gap-2 flex-1 min-w-[120px]">
                      <span className="sl-mono text-[10px] sl-muted w-9 text-right shrink-0">{fmtPlayerTime(curTime)}</span>
                      <input
                        type="range"
                        min={0}
                        max={Math.max(1, durTime || 1)}
                        step={0.5}
                        value={Math.min(curTime, durTime || 1)}
                        onChange={e => seekTo(Number(e.target.value))}
                        className="w-full h-1 cursor-pointer"
                        style={{ accentColor: "var(--sl-accent-2)" }}
                        aria-label="Seek track position"
                      />
                      <span className="sl-mono text-[10px] sl-muted w-9 shrink-0">{fmtPlayerTime(durTime)}</span>
                    </div>
                    <div className="hidden lg:flex items-center gap-1.5 w-24 shrink-0" title={`Volume ${Math.round(volume * 100)}%`}>
                      <Volume2 className="w-3.5 h-3.5 sl-muted shrink-0" />
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.02}
                        value={volume}
                        onChange={e => setVolume(Number(e.target.value))}
                        className="w-full h-1 cursor-pointer"
                        style={{ accentColor: "var(--sl-accent)" }}
                        aria-label="Volume"
                      />
                    </div>
                    <button
                      onClick={() => setStarDrawerOpen(v => !v)}
                      className="sl-btn-ghost px-2 py-1.5 text-[11px] flex items-center gap-1 shrink-0"
                      style={starDrawerOpen ? { borderColor: "var(--sl-accent-2-border)", color: "var(--sl-accent-2)" } : undefined}
                      title="Inspect current star & sonic/scene connections"
                    >
                      <Sparkles className="w-3.5 h-3.5" style={{ color: "var(--sl-accent-2)" }} />
                    </button>
                    <button
                      onClick={() => setTracklistOpen(v => !v)}
                      className="sl-btn-ghost px-2.5 py-1.5 text-[11px] flex items-center gap-1.5 shrink-0"
                      style={tracklistOpen ? { borderColor: "var(--sl-accent-border)", color: "var(--sl-accent)" } : undefined}
                      title="Show / hide tracklist & Up Next album queue"
                    >
                      <ListMusic className="w-3.5 h-3.5" />
                      <span className="hidden sm:inline sl-mono">
                        {nowPlaying.tracks.length} trk{albumQueue.length > 0 ? ` · +${albumQueue.length}` : ""}
                      </span>
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <button
                      onClick={togglePlayPause}
                      className="sl-btn-accent w-8 h-8 rounded-full flex items-center justify-center shrink-0"
                      title="Spacebar to play/pause"
                    >
                      {isPlaying ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4 ml-0.5" />}
                    </button>
                    <div className="hidden md:flex items-center gap-1">
                      {nowPlaying.tracks.slice(0, 4).map((t, i) => (
                        <button
                          key={t.id}
                          onClick={() => switchTrack(i)}
                          className="text-[11px] px-2 py-1 rounded border max-w-[150px] truncate transition"
                          style={
                            i === nowPlaying.idx
                              ? { borderColor: "var(--sl-accent-border)", background: "var(--sl-accent-soft)", color: "var(--sl-accent)" }
                              : { borderColor: "var(--sl-border)", background: "var(--sl-surface)", color: "var(--sl-muted)" }
                          }
                        >
                          {i + 1}. {t.title}
                        </button>
                      ))}
                    </div>
                    <button
                      onClick={() => setStarDrawerOpen(v => !v)}
                      className="sl-btn-ghost px-2 py-1.5 text-[11px] flex items-center gap-1 shrink-0"
                      style={starDrawerOpen ? { borderColor: "var(--sl-accent-2-border)", color: "var(--sl-accent-2)" } : undefined}
                      title="Inspect current star & sonic/scene connections"
                    >
                      <Sparkles className="w-3.5 h-3.5" style={{ color: "var(--sl-accent-2)" }} />
                    </button>
                  </div>
                )}
              </>
            ) : (
              <div className="flex items-center gap-2 text-xs sl-muted">
                <Volume2 className="w-4 h-4 shrink-0" style={{ color: "var(--sl-accent)" }} />
                {tab === "vault" ? (
                  <span>
                    Lossless local playback · Click any sleeve or track to play the full album gaplessly with automatic ListenBrainz scrobbling.
                  </span>
                ) : tab === "discover" ? (
                  <span>
                    Flip sleeves with <kbd className="sl-mono px-1 rounded" style={{ background: "var(--sl-surface-2)" }}>←/→</kbd> or{" "}
                    <kbd className="sl-mono px-1 rounded" style={{ background: "var(--sl-surface-2)" }}>J/K</kbd> ·{" "}
                    <kbd className="sl-mono px-1 rounded" style={{ background: "var(--sl-surface-2)" }}>Space</kbd>/<kbd className="sl-mono px-1 rounded" style={{ background: "var(--sl-surface-2)" }}>P</kbd> audition ·{" "}
                    <span className="sl-mono text-[11px]">A add · H heard · X skip</span>
                  </span>
                ) : tab === "observatory" ? (
                  <span>Click any star, scatter dot, or yearly vinyl sleeve to audition (owned Vault stars play full lossless tracks).</span>
                ) : (
                  <span>Flip sleeves with ←/→ or click the center sleeve to audition 30-second previews.</span>
                )}
              </div>
            )}
          </div>

          {/* Floating Now-Playing Tracklist Popover (accessible from any tab) */}
          {tracklistOpen && nowPlaying?.tracks?.length > 0 && (
            <div
              className="sl-panel fixed bottom-[64px] right-5 w-[360px] max-w-[calc(100vw-2.5rem)] max-h-[60vh] flex flex-col overflow-hidden shadow-2xl z-40"
              style={{ borderColor: "var(--sl-border-strong)" }}
            >
              <div className="px-3.5 py-2.5 border-b sl-divider flex items-center justify-between gap-2" style={{ background: "var(--sl-rail)" }}>
                <div className="min-w-0">
                  <div className="sl-display text-xs font-semibold truncate">{nowPlaying.album}</div>
                  <div className="text-[10px] sl-mono sl-muted truncate">
                    {nowPlaying.artist} · {nowPlaying.tracks.length} tracks
                  </div>
                </div>
                <button onClick={() => setTracklistOpen(false)} className="sl-btn-ghost p-1">
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
              <div className="overflow-y-auto p-1.5 space-y-0.5">
                {(() => {
                  const hasMultiDisc = new Set(nowPlaying.tracks.map(t => t.disc_num || 1)).size > 1;
                  return nowPlaying.tracks.map((tr, i) => {
                    const active = i === nowPlaying.idx;
                    const disc = tr.disc_num || 1;
                    const prevDisc = i > 0 ? nowPlaying.tracks[i - 1].disc_num || 1 : null;
                    const showDiscHeader = hasMultiDisc && disc !== prevDisc;
                    return (
                      <React.Fragment key={tr.id || i}>
                        {showDiscHeader && (
                          <div className="sl-mono text-[9px] uppercase tracking-wider sl-muted px-2.5 pt-2 pb-1 border-b sl-divider">
                            Disc {disc}
                          </div>
                        )}
                        <button
                          onClick={() => switchTrack(i)}
                          className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded text-left text-xs transition hover:bg-[var(--sl-surface-2)]"
                          style={
                            active
                              ? { background: "var(--sl-accent-soft)", color: "var(--sl-accent)", border: "1px solid var(--sl-accent-border)" }
                              : { border: "1px solid transparent" }
                          }
                        >
                          <span className="flex items-center gap-2 min-w-0">
                            <span className="sl-mono text-[10px] sl-muted w-5 shrink-0">
                              {active && isPlaying ? "▶" : String(tr.track_num || i + 1).padStart(2, "0")}
                            </span>
                            <span className="truncate font-medium">{tr.title}</span>
                          </span>
                          {tr.duration_s > 0 && (
                            <span className="sl-mono text-[10px] sl-muted shrink-0">{fmtPlayerTime(tr.duration_s)}</span>
                          )}
                        </button>
                      </React.Fragment>
                    );
                  });
                })()}

                {albumQueue.length > 0 && (
                  <div className="mt-2 pt-2 border-t sl-divider space-y-1 px-1">
                    <div className="flex items-center justify-between px-1.5">
                      <span className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
                        Up Next ({albumQueue.length} {albumQueue.length === 1 ? "album" : "albums"})
                      </span>
                      <button
                        onClick={clearAlbumQueue}
                        className="sl-mono text-[10px] sl-muted hover:text-[var(--sl-bad)]"
                      >
                        Clear
                      </button>
                    </div>
                    {albumQueue.map(alb => (
                      <div
                        key={alb.vault_album_id}
                        className="flex items-center justify-between gap-2 px-2 py-1.5 rounded hover:bg-[var(--sl-surface-2)] text-xs"
                      >
                        <button
                          onClick={() => {
                            removeQueuedAlbum(alb.vault_album_id);
                            playVaultAlbum(alb, 0);
                          }}
                          className="flex items-center gap-2 min-w-0 text-left"
                          title="Play now"
                        >
                          {alb.cover_url && (
                            <img src={hiResCover(alb.cover_url)} alt="" className="w-7 h-7 sl-sleeve object-cover shrink-0" />
                          )}
                          <div className="min-w-0">
                            <div className="font-medium truncate">{alb.album}</div>
                            <div className="text-[10px] sl-muted truncate">{alb.artist}</div>
                          </div>
                        </button>
                        <button
                          onClick={() => removeQueuedAlbum(alb.vault_album_id)}
                          className="sl-btn-ghost p-1 shrink-0"
                          title="Remove from queue"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </footer>
      )}
    </div>
  );
}
