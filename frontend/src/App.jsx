import React, { useEffect, useRef, useState } from "react";
import {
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
  X,
} from "lucide-react";
import CrateDigger from "./components/CrateDigger.jsx";
import ObservatoryView from "./components/ObservatoryView.jsx";
import ConcertsView from "./components/ConcertsView.jsx";
import PlaylistView from "./components/PlaylistView.jsx";
import VaultView from "./components/VaultView.jsx";
import SpotlightModal from "./components/SpotlightModal.jsx";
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
  const [health, setHealth] = useState(null);
  const [concertsCache, setConcertsCache] = useState([]);
  const [concertBadge, setConcertBadge] = useState(null);
  const [spotlightOpen, setSpotlightOpen] = useState(false);
  const [playlistsData, setPlaylistsData] = useState(null);

  // Global Audio Player (30s Deezer previews + full-album lossless Vault playback)
  const audioRef = useRef(null);
  const preloadRef = useRef(null);
  const scrobbleRef = useRef({ trackId: null, startedAt: 0, scrobbled: false });
  const [nowPlaying, setNowPlaying] = useState(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [curTime, setCurTime] = useState(0);
  const [durTime, setDurTime] = useState(0);
  const [scrobbledTrackId, setScrobbledTrackId] = useState(null);
  const [tracklistOpen, setTracklistOpen] = useState(false);

  async function refreshPlaylists(force = false) {
    try {
      const p = await fetch(`/api/spotify/playlists?refresh=${force ? "true" : "false"}`).then(r => (r.ok ? r.json() : null));
      if (p) setPlaylistsData(p);
    } catch (_) {}
  }

  async function refreshMeta() {
    try {
      const [h, c] = await Promise.all([
        fetch("/api/health").then(r => r.json()),
        fetch("/api/copenhagen-tours").then(r => r.json()).catch(() => null),
      ]);
      setHealth(h);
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

  // macOS Media Keys / Control Center / AirPods support via Media Session API
  useEffect(() => {
    if (!("mediaSession" in navigator) || !nowPlaying) return;
    const tr = nowPlaying.tracks?.[nowPlaying.idx];
    const artUrl = nowPlaying.cover
      ? nowPlaying.cover.startsWith("http")
        ? hiResCover(nowPlaying.cover)
        : `${window.location.origin}${nowPlaying.cover}`
      : "";
    try {
      navigator.mediaSession.metadata = new window.MediaMetadata({
        title: tr?.title || nowPlaying.album,
        artist: nowPlaying.artist || "",
        album: nowPlaying.album || "",
        artwork: artUrl ? [{ src: artUrl, sizes: "512x512", type: "image/jpeg" }] : [],
      });
      navigator.mediaSession.setActionHandler("play", () => audioRef.current?.play().catch(() => {}));
      navigator.mediaSession.setActionHandler("pause", () => audioRef.current?.pause());
      navigator.mediaSession.setActionHandler(
        "previoustrack",
        nowPlaying.idx > 0 ? () => switchTrack(nowPlaying.idx - 1) : null
      );
      navigator.mediaSession.setActionHandler(
        "nexttrack",
        nowPlaying.idx + 1 < (nowPlaying.tracks?.length || 0) ? () => switchTrack(nowPlaying.idx + 1) : null
      );
    } catch (_) {}
  }, [nowPlaying]);

  // Spacebar toggles preview play/pause; ⌘K / Ctrl+K opens Spotlight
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
        if (audioRef.current && nowPlaying) {
          e.preventDefault();
          if (audioRef.current.paused) audioRef.current.play();
          else audioRef.current.pause();
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nowPlaying, spotlightOpen]);

  function fireVaultPlayingNow(track) {
    if (!track?.id) return;
    scrobbleRef.current = {
      trackId: track.id,
      startedAt: Math.floor(Date.now() / 1000),
      scrobbled: false,
    };
    setScrobbledTrackId(null);
    fetch("/api/vault/scrobble", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ track_id: track.id, mode: "playing_now" }),
    }).catch(() => {});
  }

  function preloadNextVaultTrack(tracks, idx) {
    const next = tracks?.[idx + 1];
    if (preloadRef.current) {
      preloadRef.current.src = next?.stream_url || "";
      if (next?.stream_url) preloadRef.current.load();
    }
  }

  function playVaultAlbum(alb, trackIdx = 0) {
    if (!alb?.tracks?.length) return false;
    const safeIdx = Math.max(0, Math.min(trackIdx, alb.tracks.length - 1));
    if (
      nowPlaying?.source === "vault" &&
      nowPlaying.vault_album_id === alb.vault_album_id &&
      nowPlaying.idx === safeIdx &&
      audioRef.current
    ) {
      if (audioRef.current.paused) audioRef.current.play().catch(() => {});
      else audioRef.current.pause();
      return true;
    }
    const tr = alb.tracks[safeIdx];
    const nextState = {
      source: "vault",
      vault_album_id: alb.vault_album_id,
      key: alb.canonical_album_key,
      artist: alb.artist,
      album: alb.album,
      cover: alb.cover_url,
      format_badge: alb.format_badge,
      is_lossless: alb.is_lossless,
      tracks: alb.tracks,
      idx: safeIdx,
    };
    setNowPlaying(nextState);
    setCurTime(0);
    setDurTime(tr.duration_s || 0);
    fireVaultPlayingNow(tr);
    preloadNextVaultTrack(alb.tracks, safeIdx);
    setTimeout(() => {
      if (audioRef.current) {
        audioRef.current.src = tr.stream_url;
        audioRef.current.play().catch(() => {});
      }
    }, 15);
    return true;
  }

  async function playVaultById(vaultAlbumId) {
    try {
      const r = await fetch("/api/vault/albums");
      if (!r.ok) return false;
      const d = await r.json();
      const alb = (d.albums || []).find(a => a.vault_album_id === vaultAlbumId);
      if (alb) return playVaultAlbum(alb, 0);
    } catch (_) {}
    return false;
  }

  async function playAlbum(item, trackIdx = 0) {
    try {
      if (item.owned_vault && item.vault_album_id) {
        const ok = await playVaultById(item.vault_album_id);
        if (ok) return true;
      }
      const key = item.canonical_album_key || item.key;
      if (nowPlaying && nowPlaying.source !== "vault" && nowPlaying.key === key && nowPlaying.tracks?.length) {
        if (trackIdx !== nowPlaying.idx && nowPlaying.tracks[trackIdx]) {
          switchTrack(trackIdx);
        } else if (audioRef.current) {
          if (audioRef.current.paused) audioRef.current.play().catch(() => {});
          else audioRef.current.pause();
        }
        return true;
      }
      const qs = new URLSearchParams({ key });
      if (item.artist) qs.set("artist", item.artist);
      if (item.album) qs.set("album", item.album);
      const res = await fetch(`/api/preview?${qs}`);
      if (!res.ok) return false;
      const data = await res.json();
      if (!data.tracks?.length) return false;
      const safeIdx = Math.min(trackIdx, data.tracks.length - 1);
      setNowPlaying({
        source: "preview",
        key,
        artist: item.artist,
        album: item.album,
        cover: data.cover || item.cover_url,
        tracks: data.tracks,
        idx: safeIdx,
      });
      setCurTime(0);
      setDurTime(30);
      setTimeout(() => {
        if (audioRef.current) {
          audioRef.current.src = data.tracks[safeIdx].preview;
          audioRef.current.play().catch(() => {});
        }
      }, 20);
      return true;
    } catch (_) {
      return false;
    }
  }

  function switchTrack(idx) {
    if (!nowPlaying || !nowPlaying.tracks[idx]) return;
    const tr = nowPlaying.tracks[idx];
    setNowPlaying({ ...nowPlaying, idx });
    setCurTime(0);
    setDurTime(nowPlaying.source === "vault" ? tr.duration_s || 0 : 30);
    if (nowPlaying.source === "vault") {
      fireVaultPlayingNow(tr);
      preloadNextVaultTrack(nowPlaying.tracks, idx);
    }
    if (audioRef.current) {
      audioRef.current.src = nowPlaying.source === "vault" ? tr.stream_url : tr.preview;
      audioRef.current.play().catch(() => {});
    }
  }

  function handleAudioTimeUpdate() {
    const a = audioRef.current;
    if (!a) return;
    const t = a.currentTime || 0;
    const d = (Number.isFinite(a.duration) && a.duration > 0 ? a.duration : durTime) || 0;
    setCurTime(t);
    if (Number.isFinite(a.duration) && a.duration > 0 && a.duration !== durTime) {
      setDurTime(a.duration);
    }
    if (nowPlaying?.source === "vault" && !scrobbleRef.current.scrobbled && scrobbleRef.current.trackId) {
      const threshold = d >= 30 ? Math.min(d * 0.5, 240) : Math.max(10, d * 0.8);
      if (d >= 10 && t >= threshold) {
        scrobbleRef.current.scrobbled = true;
        const tid = scrobbleRef.current.trackId;
        fetch("/api/vault/scrobble", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            track_id: tid,
            mode: "single",
            listened_at: scrobbleRef.current.startedAt,
          }),
        })
          .then(r => r.json())
          .then(res => {
            if (res?.ok) setScrobbledTrackId(tid);
          })
          .catch(() => {});
      }
    }
  }

  function handleAudioEnded() {
    if (nowPlaying?.source === "vault" && nowPlaying.idx + 1 < nowPlaying.tracks.length) {
      switchTrack(nowPlaying.idx + 1);
    } else {
      setIsPlaying(false);
    }
  }

  async function triageAlbum(key, status, artist, album) {
    await fetch("/api/triage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ canonical_album_key: key, status, artist, album }),
    });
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
      <aside className="hidden lg:flex flex-col justify-between w-[232px] shrink-0 sl-rail border-r sticky top-0 h-[calc(100vh-58px)] overflow-y-auto p-3.5 select-none">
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

        {/* Bottom Server Control */}
        <div className="pt-3 border-t sl-divider">
          <button
            onClick={async () => {
              if (window.confirm("Stop the local Sonic Lake server?")) {
                await fetch("/api/shutdown", { method: "POST" }).catch(() => {});
                window.close();
              }
            }}
            className="sl-btn-ghost w-full flex items-center justify-center gap-1.5 py-1.5 text-[11px] hover:text-[var(--sl-bad)]"
            title="Stop local Sonic Lake server"
          >
            <Power className="w-3 h-3" /> Stop Server
          </button>
        </div>
      </aside>

      {/* Main Content Stage */}
      <main className="flex-1 min-w-0 px-5 py-4 max-w-[1600px] w-full mx-auto">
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
            nowPlaying={nowPlaying}
            isPlaying={isPlaying}
            onJumpToGalaxy={jumpToStar}
            onVaultChanged={refreshMeta}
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

      {/* Context-Aware Hi-Fi Audio Bar (30s Previews + Lossless Full-Album Vault Player) */}
      {(nowPlaying || tab === "discover" || tab === "playlist" || tab === "observatory" || tab === "vault") && (
        <footer
          className="fixed bottom-0 left-0 right-0 z-30 border-t sl-divider backdrop-blur px-5 py-2"
          style={{ background: "color-mix(in srgb, var(--sl-rail) 95%, transparent)" }}
        >
          <div className="max-w-[1600px] mx-auto flex items-center justify-between gap-4">
            <audio
              ref={audioRef}
              onPlay={() => setIsPlaying(true)}
              onPause={() => setIsPlaying(false)}
              onTimeUpdate={handleAudioTimeUpdate}
              onLoadedMetadata={handleAudioTimeUpdate}
              onEnded={handleAudioEnded}
            />
            <audio ref={preloadRef} preload="auto" style={{ display: "none" }} />
            {nowPlaying ? (
              <>
                <button
                  type="button"
                  onClick={() => setTracklistOpen(v => !v)}
                  className="flex items-center gap-3 min-w-0 shrink-0 max-w-[340px] text-left rounded px-1.5 py-0.5 -ml-1.5 hover:bg-[var(--sl-surface-2)] transition"
                  title="Click to toggle full album tracklist"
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
                        onClick={() => (isPlaying ? audioRef.current?.pause() : audioRef.current?.play())}
                        className="sl-btn-accent w-8 h-8 rounded-full flex items-center justify-center shrink-0"
                        title="Spacebar to play/pause"
                      >
                        {isPlaying ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4 ml-0.5" />}
                      </button>
                      <button
                        onClick={() => switchTrack(Math.min(nowPlaying.tracks.length - 1, nowPlaying.idx + 1))}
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
                        onChange={e => {
                          const v = Number(e.target.value);
                          setCurTime(v);
                          if (audioRef.current) audioRef.current.currentTime = v;
                        }}
                        className="w-full h-1 cursor-pointer"
                        style={{ accentColor: "var(--sl-accent-2)" }}
                        aria-label="Seek track position"
                      />
                      <span className="sl-mono text-[10px] sl-muted w-9 shrink-0">{fmtPlayerTime(durTime)}</span>
                    </div>
                    <button
                      onClick={() => setTracklistOpen(v => !v)}
                      className="sl-btn-ghost px-2.5 py-1.5 text-[11px] flex items-center gap-1.5 shrink-0"
                      style={tracklistOpen ? { borderColor: "var(--sl-accent-border)", color: "var(--sl-accent)" } : undefined}
                      title="Show / hide full album tracklist"
                    >
                      <ListMusic className="w-3.5 h-3.5" />
                      <span className="hidden sm:inline sl-mono">{nowPlaying.tracks.length} tracks</span>
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => (isPlaying ? audioRef.current?.pause() : audioRef.current?.play())}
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
                {nowPlaying.tracks.map((tr, i) => {
                  const active = i === nowPlaying.idx;
                  return (
                    <button
                      key={tr.id || i}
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
                  );
                })}
              </div>
            </div>
          )}
        </footer>
      )}
      {!nowPlaying && tab !== "discover" && tab !== "playlist" && tab !== "observatory" && tab !== "vault" && (
        <audio
          ref={audioRef}
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
          onTimeUpdate={handleAudioTimeUpdate}
          onLoadedMetadata={handleAudioTimeUpdate}
          onEnded={handleAudioEnded}
        />
      )}
    </div>
  );
}
