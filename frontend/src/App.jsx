import React, { useEffect, useRef, useState } from "react";
import { Disc3, Compass, Ticket, BarChart3, Play, Pause, Volume2, ListMusic, Search, Power } from "lucide-react";
import CrateDigger from "./components/CrateDigger.jsx";
import SonicUniverse from "./components/SonicUniverse.jsx";
import ConcertsView from "./components/ConcertsView.jsx";
import ListeningLabView from "./components/ListeningLabView.jsx";
import SpotifyCockpitDrawer from "./components/SpotifyCockpitDrawer.jsx";

export default function App() {
  const [tab, setTab] = useState("discover");
  const [galaxyFocusArtist, setGalaxyFocusArtist] = useState(null);
  const [health, setHealth] = useState(null);
  const [concertBadge, setConcertBadge] = useState(null);
  const [queue, setQueue] = useState({ queued: [], staged_musicdb: [], target_playlist: null });
  const [cockpitOpen, setCockpitOpen] = useState(false);
  const [cockpitMode, setCockpitMode] = useState("queue");
  const [playlistsData, setPlaylistsData] = useState(null);

  // Global 30s Audio Preview Player
  const audioRef = useRef(null);
  const [nowPlaying, setNowPlaying] = useState(null); // { artist, album, cover, tracks, idx }
  const [isPlaying, setIsPlaying] = useState(false);

  async function refreshPlaylists(force = false) {
    try {
      const p = await fetch(`/api/spotify/playlists?refresh=${force ? "true" : "false"}`).then(r => (r.ok ? r.json() : null));
      if (p) setPlaylistsData(p);
    } catch (_) {}
  }

  async function refreshMeta() {
    try {
      const [h, q, c] = await Promise.all([
        fetch("/api/health").then(r => r.json()),
        fetch("/api/queue").then(r => r.json()),
        fetch("/api/copenhagen-tours").then(r => r.json()).catch(() => null),
      ]);
      setHealth(h);
      setQueue(q);
      if (c && typeof c.matched_count === "number") setConcertBadge(c.matched_count);
    } catch (_) {}
  }

  useEffect(() => {
    refreshMeta();
    refreshPlaylists(false);
  }, []);

  // Spacebar toggles preview play/pause; ⌘K / Ctrl+K opens Quick Album Add!
  useEffect(() => {
    function onKey(e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCockpitMode("search");
        setCockpitOpen(true);
        return;
      }
      if (e.key === "Escape" && cockpitOpen) {
        setCockpitOpen(false);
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
  }, [nowPlaying, cockpitOpen]);

  async function playAlbum(item) {
    try {
      const res = await fetch(`/api/preview?key=${encodeURIComponent(item.canonical_album_key || item.key)}`);
      if (!res.ok) return;
      const data = await res.json();
      if (!data.tracks?.length) return;
      setNowPlaying({
        key: item.canonical_album_key || item.key,
        artist: item.artist,
        album: item.album,
        cover: data.cover || item.cover_url,
        tracks: data.tracks,
        idx: 0,
      });
      setTimeout(() => {
        if (audioRef.current) {
          audioRef.current.src = data.tracks[0].preview;
          audioRef.current.play().catch(() => {});
        }
      }, 20);
    } catch (_) {}
  }

  function switchTrack(idx) {
    if (!nowPlaying || !nowPlaying.tracks[idx]) return;
    setNowPlaying({ ...nowPlaying, idx });
    if (audioRef.current) {
      audioRef.current.src = nowPlaying.tracks[idx].preview;
      audioRef.current.play().catch(() => {});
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
    { id: "galaxy", label: "Galaxy", icon: Compass },
    { id: "concerts", label: "Concerts", icon: Ticket, badge: concertBadge },
    { id: "lab", label: "Lab", icon: BarChart3 },
  ];

  return (
    <div className="min-h-screen flex flex-col bg-[#0b0e14] text-slate-100 pb-20">
      {/* Slim, Uncluttered Top Bar */}
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#0b0e14]/95 backdrop-blur px-5 py-2.5">
        <div className="max-w-[1440px] mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-lg bg-indigo-600/20 border border-indigo-500/40 flex items-center justify-center text-indigo-400">
              <Disc3 className="w-4 h-4" />
            </div>
            <h1 className="text-sm font-semibold tracking-tight">Sonic Lake</h1>
            {health && (
              <span
                className="hidden xl:inline-block text-[10px] font-mono px-2 py-0.5 rounded-full bg-slate-900/90 border border-slate-800 text-slate-500"
                title={`${health.deduped_listens.toLocaleString()} listens · ${health.unheard_albums.toLocaleString()} unheard albums · ${health.clap_embedded} CLAP 512-D embeddings`}
              >
                {Math.round(health.deduped_listens / 1000)}k listens · {health.clap_embedded.toLocaleString()} stars
              </span>
            )}
          </div>

          <nav className="flex items-center gap-1 rounded-lg bg-slate-900/80 border border-slate-800/90 p-1">
            {tabs.map(({ id, label, icon: Icon, badge }) => (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={`flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-md transition ${
                  tab === id
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/60"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {label}
                {badge > 0 && (
                  <span className={`text-[10px] font-mono px-1.5 py-0 rounded-full ${
                    tab === id ? "bg-indigo-950/70 text-indigo-100" : "bg-pink-500/15 text-pink-300"
                  }`}>
                    {badge}
                  </span>
                )}
              </button>
            ))}
          </nav>

          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                setCockpitMode("search");
                setCockpitOpen(true);
              }}
              className="hidden sm:flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-md border border-slate-800 bg-slate-900/90 text-slate-300 hover:border-emerald-500/50 hover:text-white transition"
              title="Quickly search Spotify and add any full album (⌘K)"
            >
              <Search className="w-3.5 h-3.5 text-slate-400" />
              <span>Add Album</span>
              <kbd className="text-[10px] font-mono px-1 rounded bg-slate-950 border border-slate-800 text-slate-500">⌘K</kbd>
            </button>
            <button
              onClick={() => {
                setCockpitMode(v => (cockpitOpen ? v : "queue"));
                setCockpitOpen(v => !v);
              }}
              className="flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20 transition"
            >
              <ListMusic className="w-3.5 h-3.5" />
              Spotify ({queue.queued.length})
            </button>
            <button
              onClick={async () => {
                if (window.confirm("Stop the local Sonic Lake server?")) {
                  await fetch("/api/shutdown", { method: "POST" }).catch(() => {});
                  window.close();
                }
              }}
              className="p-1.5 rounded-md border border-slate-800 bg-slate-900 text-slate-400 hover:text-rose-400 hover:border-rose-500/40 transition"
              title="Stop local Sonic Lake server"
            >
              <Power className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 max-w-[1440px] w-full mx-auto px-5 py-4">
        {tab === "discover" && (
          <CrateDigger
            onPlay={playAlbum}
            onTriage={triageAlbum}
            currentMonthPlaylist={playlistsData?.pinned?.current_month || null}
            onPlaylistMutated={() => refreshPlaylists(true)}
          />
        )}
        {tab === "galaxy" && (
          <SonicUniverse
            onPlay={playAlbum}
            onTriage={triageAlbum}
            nowPlaying={nowPlaying}
            isPlaying={isPlaying}
            focusArtist={galaxyFocusArtist}
            onFocused={() => setGalaxyFocusArtist(null)}
          />
        )}
        {tab === "concerts" && <ConcertsView />}
        {tab === "lab" && <ListeningLabView onPlay={playAlbum} onTriage={triageAlbum} />}
      </main>

      {/* Full-Album Spotify Cockpit Drawer */}
      <SpotifyCockpitDrawer
        open={cockpitOpen}
        initialMode={cockpitMode}
        onClose={() => setCockpitOpen(false)}
        queue={queue}
        onClearQueueItem={k => triageAlbum(k, "clear")}
        onQueueChanged={refreshMeta}
        playlistsData={playlistsData}
        onRefreshPlaylists={refreshPlaylists}
      />

      {/* Persistent 30s Audio Preview Player */}
      <footer className="fixed bottom-0 left-0 right-0 z-30 border-t border-slate-800 bg-[#0e131d]/95 backdrop-blur px-5 py-2.5">
        <div className="max-w-[1440px] mx-auto flex items-center justify-between gap-4">
          <audio
            ref={audioRef}
            onPlay={() => setIsPlaying(true)}
            onPause={() => setIsPlaying(false)}
            onEnded={() => setIsPlaying(false)}
          />
          {nowPlaying ? (
            <>
              <div className="flex items-center gap-3 min-w-0">
                {nowPlaying.cover && <img src={nowPlaying.cover} alt="" className="w-10 h-10 rounded object-cover border border-slate-700" />}
                <div className="min-w-0">
                  <div className="text-xs font-semibold truncate">{nowPlaying.artist} — {nowPlaying.album}</div>
                  <div className="text-xs text-indigo-300 truncate">Preview: {nowPlaying.tracks[nowPlaying.idx]?.title}</div>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => (isPlaying ? audioRef.current?.pause() : audioRef.current?.play())}
                  className="w-8 h-8 rounded-full bg-indigo-600 hover:bg-indigo-500 flex items-center justify-center text-white"
                  title="Spacebar to play/pause"
                >
                  {isPlaying ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4 ml-0.5" />}
                </button>
                <div className="hidden md:flex items-center gap-1">
                  {nowPlaying.tracks.slice(0, 4).map((t, i) => (
                    <button
                      key={t.id}
                      onClick={() => switchTrack(i)}
                      className={`text-[11px] px-2 py-1 rounded border max-w-[140px] truncate ${
                        i === nowPlaying.idx
                          ? "border-indigo-500 bg-indigo-600/20 text-indigo-200"
                          : "border-slate-800 bg-slate-900 text-slate-400 hover:text-slate-200"
                      }`}
                    >
                      {i + 1}. {t.title}
                    </button>
                  ))}
                </div>
              </div>
            </>
          ) : (
            <div className="flex items-center gap-2 text-xs text-slate-400">
              <Volume2 className="w-4 h-4" />
              Click any album's <strong className="text-slate-200">▶ Preview</strong> button to audition fresh 30-second MP3 clips (Spacebar to play/pause).
            </div>
          )}
        </div>
      </footer>
    </div>
  );
}
