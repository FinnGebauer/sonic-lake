import React, { useEffect, useRef, useState } from "react";
import { Disc3, Compass, GitBranch, Ticket, BarChart3, Play, Pause, Volume2, ListMusic, Send, X, Power } from "lucide-react";
import CrateDigger from "./components/CrateDigger.jsx";
import SonicUniverse from "./components/SonicUniverse.jsx";
import ConcertsView from "./components/ConcertsView.jsx";
import SceneLab from "./components/SceneLab.jsx";
import ListeningLabView from "./components/ListeningLabView.jsx";

export default function App() {
  const [tab, setTab] = useState("discover");
  const [galaxyFocusArtist, setGalaxyFocusArtist] = useState(null);
  const [sceneFocusArtist, setSceneFocusArtist] = useState(null);
  const [health, setHealth] = useState(null);
  const [concertBadge, setConcertBadge] = useState(null);
  const [queue, setQueue] = useState({ queued: [], staged_musicdb: [], target_playlist: null });
  const [showQueue, setShowQueue] = useState(false);
  const [appendExisting, setAppendExisting] = useState(true);
  const [playlistName, setPlaylistName] = useState("Need to listen");
  const [pushStatus, setPushStatus] = useState("");

  // Global 30s Audio Preview Player
  const audioRef = useRef(null);
  const [nowPlaying, setNowPlaying] = useState(null); // { artist, album, cover, tracks, idx }
  const [isPlaying, setIsPlaying] = useState(false);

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

  useEffect(() => { refreshMeta(); }, []);

  // Spacebar toggles preview play/pause when not typing in an input
  useEffect(() => {
    function onKey(e) {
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
  }, [nowPlaying]);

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

  async function pushCrateToSpotify() {
    setPushStatus(appendExisting ? "Appending full albums to Need to listen..." : "Creating new Spotify playlist...");
    try {
      const res = await fetch("/api/spotify/push-crate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          playlist_name: playlistName,
          append_existing: appendExisting,
          full_albums: true,
          clear_queue_after: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setPushStatus(data.detail || "Failed");
      } else {
        const verb = data.appended ? "Appended" : "Created";
        const dupeNote = data.skipped_dupes ? ` (${data.skipped_dupes} already on playlist)` : "";
        setPushStatus(`${verb} ${data.album_count} full album(s) (${data.tracks_added} tracks)${dupeNote}!`);
        refreshMeta();
      }
    } catch (e) {
      setPushStatus("Error pushing playlist");
    }
  }

  const tabs = [
    { id: "discover", label: "Discover", icon: Disc3 },
    { id: "galaxy", label: "Galaxy", icon: Compass },
    { id: "concerts", label: "Concerts", icon: Ticket, badge: concertBadge },
    { id: "scenealogy", label: "Scenealogy", icon: GitBranch },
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
              onClick={() => setShowQueue(v => !v)}
              className="flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-md border border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20 transition"
            >
              <ListMusic className="w-3.5 h-3.5" />
              Crate ({queue.queued.length})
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
        {tab === "discover" && <CrateDigger onPlay={playAlbum} onTriage={triageAlbum} />}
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
        {tab === "concerts" && (
          <ConcertsView
            onOpenScenealogy={artistName => {
              setSceneFocusArtist(artistName);
              setTab("scenealogy");
            }}
          />
        )}
        {tab === "scenealogy" && (
          <SceneLab
            onPlay={playAlbum}
            onTriage={triageAlbum}
            focusArtist={sceneFocusArtist}
            onFocused={() => setSceneFocusArtist(null)}
            onOpenInGalaxy={artistName => {
              setGalaxyFocusArtist(artistName);
              setTab("galaxy");
            }}
          />
        )}
        {tab === "lab" && <ListeningLabView onPlay={playAlbum} />}
      </main>

      {/* Queued Crate Slide-over */}
      {showQueue && (
        <div className="fixed right-4 top-16 bottom-20 w-96 z-40 rounded-xl border border-slate-800 bg-[#111622] shadow-2xl flex flex-col p-4">
          <div className="flex items-center justify-between pb-3 border-b border-slate-800">
            <span className="text-sm font-semibold">Spotify Discovery Crate ({queue.queued.length})</span>
            <button onClick={() => setShowQueue(false)} className="text-slate-400 hover:text-white"><X className="w-4 h-4" /></button>
          </div>
          <div className="flex-1 overflow-y-auto py-3 space-y-2">
            {queue.queued.length === 0 ? (
              <p className="text-xs text-slate-400 text-center py-8">Click "+ Crate" on any album to queue it for Spotify.</p>
            ) : queue.queued.map(q => (
              <div key={q.key} className="flex items-center justify-between gap-2 p-2 rounded-lg bg-slate-900/80 border border-slate-800 text-xs">
                <div className="min-w-0">
                  <div className="font-medium truncate">{q.artist}</div>
                  <div className="text-slate-400 truncate">{q.album} {q.year ? `(${q.year})` : ""}</div>
                </div>
                <button onClick={() => triageAlbum(q.key, "clear")} className="text-slate-500 hover:text-rose-400 px-1.5">×</button>
              </div>
            ))}
          </div>
          <div className="pt-3 border-t border-slate-800 space-y-2">
            <div className="flex items-center justify-between gap-1.5 text-[11px]">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setAppendExisting(true);
                    setPlaylistName(queue.target_playlist?.name || "Need to listen");
                  }}
                  className={`px-2 py-0.5 rounded border transition ${
                    appendExisting
                      ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                      : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-600"
                  }`}
                >
                  Append to "{queue.target_playlist?.name || "Need to listen"}"
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAppendExisting(false);
                    setPlaylistName("Sonic Lake Discovery Crate");
                  }}
                  className={`px-2 py-0.5 rounded border transition ${
                    !appendExisting
                      ? "border-indigo-400 bg-indigo-500/20 text-indigo-200"
                      : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-600"
                  }`}
                >
                  New Playlist
                </button>
              </div>
              {appendExisting && queue.target_playlist?.url && (
                <a href={queue.target_playlist.url} target="_blank" rel="noreferrer" className="text-emerald-300 hover:text-emerald-200 font-mono">
                  Open ↗
                </a>
              )}
            </div>
            {!appendExisting && (
              <input
                value={playlistName}
                onChange={e => setPlaylistName(e.target.value)}
                className="w-full text-xs px-2.5 py-1.5 rounded bg-slate-900 border border-slate-700 text-slate-100"
                placeholder="New playlist name..."
              />
            )}
            <button
              disabled={queue.queued.length === 0}
              onClick={pushCrateToSpotify}
              className="w-full flex items-center justify-center gap-1.5 text-xs font-medium py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white transition"
            >
              <Send className="w-3.5 h-3.5" /> {appendExisting ? `Append Full Albums → ${queue.target_playlist?.name || "Need to listen"}` : "Create New Full-Album Playlist"}
            </button>
            {pushStatus && <p className="text-[11px] text-emerald-300 break-all">{pushStatus}</p>}
          </div>
        </div>
      )}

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
