import React, { useEffect, useRef, useState } from "react";
import {
  X,
  Send,
  Search,
  Plus,
  Trash2,
  Star,
  ExternalLink,
  RefreshCw,
  FolderPlus,
  ListMusic,
  Check,
} from "lucide-react";

export default function SpotifyCockpitDrawer({
  open,
  initialMode = "queue", // 'queue' | 'search' | 'manage'
  onClose,
  queue,
  onClearQueueItem,
  onQueueChanged,
  playlistsData,
  onRefreshPlaylists,
}) {
  const [mode, setMode] = useState(initialMode);
  const [selectedTargetId, setSelectedTargetId] = useState("");
  const [pushStatus, setPushStatus] = useState("");
  const [pushBusy, setPushBusy] = useState(false);

  // Quick Add Search
  const [searchQ, setSearchQ] = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [searchBusy, setSearchBusy] = useState(false);
  const [actionMsg, setActionMsg] = useState("");
  const [busyKey, setBusyKey] = useState(null);
  const searchInputRef = useRef(null);

  // Manage Playlists (Album-grouped view)
  const [manageId, setManageId] = useState("");
  const [manageData, setManageData] = useState(null);
  const [manageLoading, setManageLoading] = useState(false);
  const [manageFilter, setManageFilter] = useState("");

  useEffect(() => {
    if (open) {
      setMode(initialMode);
      setPushStatus("");
      setActionMsg("");
    }
  }, [open, initialMode]);

  useEffect(() => {
    if (open && mode === "search") {
      setTimeout(() => searchInputRef.current?.focus(), 60);
    }
  }, [open, mode]);

  const pinned = playlistsData?.pinned || {};
  const allPlaylists = playlistsData?.playlists || [];
  const suggestedCreate = playlistsData?.suggested_create || [];

  // Default target selections once playlists load
  useEffect(() => {
    if (!selectedTargetId && pinned.need_to_listen?.id) {
      setSelectedTargetId(pinned.need_to_listen.id);
    } else if (!selectedTargetId && pinned.current_month?.id) {
      setSelectedTargetId(pinned.current_month.id);
    }
    if (!manageId && (pinned.current_month?.id || pinned.need_to_listen?.id)) {
      setManageId(pinned.current_month?.id || pinned.need_to_listen?.id);
    }
  }, [playlistsData]);

  useEffect(() => {
    if (open && mode === "manage" && manageId) {
      loadPlaylistAlbums(manageId);
    }
  }, [open, mode, manageId]);

  async function loadPlaylistAlbums(pid) {
    if (!pid) return;
    setManageLoading(true);
    try {
      const d = await fetch(`/api/spotify/playlist/${encodeURIComponent(pid)}/albums`).then(r => r.json());
      setManageData(d);
    } finally {
      setManageLoading(false);
    }
  }

  async function pushQueued() {
    if (!selectedTargetId || !queue.queued.length) return;
    setPushBusy(true);
    const targetPl = allPlaylists.find(p => p.id === selectedTargetId);
    setPushStatus(`Appending ${queue.queued.length} full album(s) to ${targetPl?.name || "playlist"}...`);
    try {
      const res = await fetch("/api/spotify/push-crate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          playlist_name: targetPl?.name || "Need to listen",
          target_playlist_id: selectedTargetId,
          append_existing: true,
          full_albums: true,
          clear_queue_after: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setPushStatus(data.detail || "Push failed");
      } else {
        const dupeNote = data.skipped_dupes ? ` (${data.skipped_dupes} dupes skipped)` : "";
        setPushStatus(`Added ${data.album_count} full album(s) (${data.tracks_added} trk)${dupeNote} → ${targetPl?.name || "Spotify"}!`);
        onQueueChanged();
        onRefreshPlaylists(true);
      }
    } catch (_) {
      setPushStatus("Network error pushing to Spotify");
    } finally {
      setPushBusy(false);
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
      const data = await res.json();
      if (res.ok && data.playlist?.id) {
        await onRefreshPlaylists(true);
        setSelectedTargetId(data.playlist.id);
        setManageId(data.playlist.id);
        setActionMsg(`Created "${data.playlist.name}" on Spotify!`);
      }
    } finally {
      setBusyKey(null);
    }
  }

  async function runAlbumSearch(e) {
    e?.preventDefault();
    if (searchQ.trim().length < 2) return;
    setSearchBusy(true);
    setActionMsg("");
    try {
      const res = await fetch(`/api/spotify/search-albums?q=${encodeURIComponent(searchQ.trim())}`).then(r => r.json());
      setSearchResults(res.items || []);
    } finally {
      setSearchBusy(false);
    }
  }

  async function addAlbumDirectly(alb, targetPl) {
    if (!targetPl?.id) return;
    setBusyKey(`${alb.spotify_album_id}:${targetPl.id}`);
    setActionMsg("");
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
        setActionMsg(`✓ ${alb.artist} — ${alb.album} (${d.tracks_added} trk${dupe}) → ${targetPl.name}`);
        onRefreshPlaylists(true);
      } else {
        setActionMsg(d.detail || "Failed to add album");
      }
    } finally {
      setBusyKey(null);
    }
  }

  async function removeAlbumFromPlaylist(alb) {
    if (!manageId) return;
    setBusyKey(`rm:${alb.spotify_album_id}`);
    try {
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(manageId)}/remove-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ track_uris: alb.track_uris }),
      });
      if (res.ok) {
        setManageData(prev =>
          prev
            ? {
                ...prev,
                album_count: prev.album_count - 1,
                total_tracks: prev.total_tracks - alb.track_count,
                albums: prev.albums.filter(x => x.spotify_album_id !== alb.spotify_album_id),
              }
            : prev
        );
        setActionMsg(`Removed ${alb.artist} — ${alb.album} (${alb.track_count} trk)`);
        onRefreshPlaylists(true);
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
          target_playlist_id: pinned.best_of.id,
          artist: alb.artist,
          album: alb.album,
        }),
      });
      const d = await res.json();
      if (res.ok) {
        setActionMsg(`★ Promoted ${alb.artist} — ${alb.album} (${d.tracks_added} trk) → ${pinned.best_of.name}`);
        onRefreshPlaylists(true);
      }
    } finally {
      setBusyKey(null);
    }
  }

  if (!open) return null;

  const pinnedList = [
    pinned.current_month && { ...pinned.current_month, badge: "Month" },
    pinned.need_to_listen && { ...pinned.need_to_listen, badge: "Backlog" },
    pinned.best_of && { ...pinned.best_of, badge: "Best Of" },
  ].filter(Boolean);

  const selectedTargetPl = allPlaylists.find(p => p.id === selectedTargetId);
  const managedPl = allPlaylists.find(p => p.id === manageId);

  const visibleManagedAlbums = (manageData?.albums || []).filter(a => {
    const q = manageFilter.trim().toLowerCase();
    return !q || `${a.artist} ${a.album}`.toLowerCase().includes(q);
  });

  return (
    <div className="fixed right-4 top-14 bottom-20 w-[480px] max-w-[calc(100vw-2rem)] z-40 rounded-xl border border-slate-700/90 bg-[#0f1420] shadow-2xl flex flex-col overflow-hidden">
      {/* Header */}
      <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between gap-2 bg-[#111726]">
        <div className="flex items-center gap-2">
          <ListMusic className="w-4 h-4 text-emerald-400" />
          <span className="text-sm font-semibold">Spotify Album Cockpit</span>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => onRefreshPlaylists(true)}
            className="p-1 rounded text-slate-400 hover:text-white"
            title="Refresh Spotify playlists"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
          <button onClick={onClose} className="p-1 rounded text-slate-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Mode Switcher Tabs */}
      <div className="px-4 pt-3 pb-2 border-b border-slate-800/80 space-y-2">
        <div className="grid grid-cols-3 gap-1 rounded-lg bg-slate-950 border border-slate-800 p-1 text-xs">
          {[
            ["queue", `Queue (${queue.queued.length})`],
            ["search", "Quick Add (⌘K)"],
            ["manage", "Manage Lists"],
          ].map(([k, lbl]) => (
            <button
              key={k}
              onClick={() => setMode(k)}
              className={`py-1.5 rounded-md font-medium transition ${
                mode === k ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>

        {/* One-click New Month / New Best-Of suggestions */}
        {suggestedCreate.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-slate-500">Ready to start:</span>
            {suggestedCreate.map(s => (
              <button
                key={s.name}
                disabled={busyKey === `create:${s.name}`}
                onClick={() => createSuggested(s.name)}
                className="flex items-center gap-1 px-2 py-0.5 rounded-full border border-emerald-500/40 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
              >
                <FolderPlus className="w-3 h-3" /> + Create &quot;{s.name}&quot;
              </button>
            ))}
          </div>
        )}

        {actionMsg && (
          <div className="text-[11px] font-mono px-2.5 py-1.5 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-emerald-200 truncate">
            {actionMsg}
          </div>
        )}
      </div>

      {/* TAB 1: QUEUE ROUTER */}
      {mode === "queue" && (
        <div className="flex-1 flex flex-col min-h-0 p-4 gap-3">
          <div className="flex-1 overflow-y-auto space-y-2 pr-1">
            {queue.queued.length === 0 ? (
              <div className="text-xs text-slate-400 text-center py-12 space-y-1.5">
                <p>No albums queued yet.</p>
                <p className="text-slate-500">
                  Click <strong>+ Crate</strong> on any album across Discover, Galaxy, or Lab — or switch to <strong>Quick Add (⌘K)</strong> to search Spotify directly.
                </p>
              </div>
            ) : (
              queue.queued.map(q => (
                <div key={q.key} className="flex items-center gap-2.5 p-2 rounded-lg bg-slate-900/80 border border-slate-800 text-xs">
                  {q.cover_url ? (
                    <img src={q.cover_url} alt="" className="w-9 h-9 rounded object-cover border border-slate-800 shrink-0" />
                  ) : (
                    <div className="w-9 h-9 rounded bg-slate-950 border border-slate-800 shrink-0" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="font-medium truncate text-slate-100">{q.artist}</div>
                    <div className="text-slate-400 truncate">{q.album} {q.year ? `(${q.year})` : ""}</div>
                  </div>
                  <button
                    onClick={() => onClearQueueItem(q.key)}
                    className="text-slate-500 hover:text-rose-400 px-1.5"
                    title="Remove from queue"
                  >
                    ×
                  </button>
                </div>
              ))
            )}
          </div>

          <div className="pt-3 border-t border-slate-800 space-y-2.5 shrink-0">
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-[11px] text-slate-400">
                <span>Route full albums to:</span>
                {selectedTargetPl?.url && (
                  <a href={selectedTargetPl.url} target="_blank" rel="noreferrer" className="text-emerald-300 hover:text-emerald-200 font-mono flex items-center gap-0.5">
                    Open <ExternalLink className="w-2.5 h-2.5" />
                  </a>
                )}
              </div>
              <div className="flex flex-wrap gap-1.5 text-[11px]">
                {pinnedList.map(pl => (
                  <button
                    key={pl.id}
                    onClick={() => setSelectedTargetId(pl.id)}
                    className={`px-2.5 py-1 rounded-md border transition ${
                      selectedTargetId === pl.id
                        ? "border-emerald-400 bg-emerald-500/20 text-emerald-100 font-medium"
                        : "border-slate-800 bg-slate-900 text-slate-300 hover:border-slate-700"
                    }`}
                  >
                    {pl.name} <span className="opacity-60 font-mono">({pl.tracks_total})</span>
                  </button>
                ))}
              </div>
              {allPlaylists.length > 0 && (
                <select
                  value={selectedTargetId}
                  onChange={e => setSelectedTargetId(e.target.value)}
                  className="w-full text-xs px-2.5 py-1.5 rounded-md bg-slate-950 border border-slate-800 text-slate-200"
                >
                  {allPlaylists.map(pl => (
                    <option key={pl.id} value={pl.id}>
                      {pl.name} ({pl.tracks_total} trk)
                    </option>
                  ))}
                </select>
              )}
            </div>

            <button
              disabled={queue.queued.length === 0 || !selectedTargetId || pushBusy}
              onClick={pushQueued}
              className="w-full flex items-center justify-center gap-1.5 text-xs font-medium py-2.5 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-white transition"
            >
              <Send className="w-3.5 h-3.5" />
              {pushBusy ? "Pushing Full Albums..." : `Append ${queue.queued.length} Full Album(s) → ${selectedTargetPl?.name || "Spotify"}`}
            </button>
            {pushStatus && <p className="text-[11px] font-mono text-emerald-300 break-words">{pushStatus}</p>}
          </div>
        </div>
      )}

      {/* TAB 2: QUICK ALBUM SEARCH (⌘K) */}
      {mode === "search" && (
        <div className="flex-1 flex flex-col min-h-0 p-4 gap-3">
          <form onSubmit={runAlbumSearch} className="flex items-center gap-2 shrink-0">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
              <input
                ref={searchInputRef}
                value={searchQ}
                onChange={e => setSearchQ(e.target.value)}
                placeholder="Search any album on Spotify (artist or title)..."
                className="w-full text-xs pl-8 pr-3 py-2 rounded-md bg-slate-950 border border-slate-800 text-slate-100 focus:outline-none focus:border-emerald-500"
              />
            </div>
            <button
              type="submit"
              disabled={searchBusy}
              className="text-xs font-medium px-3 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white"
            >
              {searchBusy ? "..." : "Search"}
            </button>
          </form>

          <div className="flex-1 overflow-y-auto space-y-2 pr-1">
            {!searchResults.length ? (
              <div className="text-xs text-slate-500 text-center py-12">
                Type any artist or album to drop the entire record straight into your monthly playlist or <strong>Need to listen</strong> in 1 click.
              </div>
            ) : (
              searchResults.map(alb => (
                <div key={alb.spotify_album_id} className="p-2.5 rounded-lg bg-slate-900/80 border border-slate-800 space-y-2 text-xs">
                  <div className="flex items-center gap-2.5">
                    {alb.cover_url ? (
                      <img src={alb.cover_url} alt="" className="w-11 h-11 rounded object-cover border border-slate-800 shrink-0" />
                    ) : (
                      <div className="w-11 h-11 rounded bg-slate-950 border border-slate-800 shrink-0" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="font-semibold truncate text-slate-100">{alb.artist}</div>
                      <div className="text-slate-300 truncate">{alb.album}</div>
                      <div className="text-[10px] font-mono text-slate-500">
                        {alb.year} · {alb.total_tracks} trk · {alb.album_type}
                      </div>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                    {pinned.current_month && (
                      <button
                        disabled={busyKey === `${alb.spotify_album_id}:${pinned.current_month.id}`}
                        onClick={() => addAlbumDirectly(alb, pinned.current_month)}
                        className="flex items-center gap-1 px-2 py-1 rounded border border-emerald-500/50 bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-200"
                      >
                        <Plus className="w-3 h-3" /> {pinned.current_month.name}
                      </button>
                    )}
                    {pinned.need_to_listen && (
                      <button
                        disabled={busyKey === `${alb.spotify_album_id}:${pinned.need_to_listen.id}`}
                        onClick={() => addAlbumDirectly(alb, pinned.need_to_listen)}
                        className="flex items-center gap-1 px-2 py-1 rounded border border-indigo-500/50 bg-indigo-500/10 hover:bg-indigo-500/20 text-indigo-200"
                      >
                        <Plus className="w-3 h-3" /> Need to listen
                      </button>
                    )}
                    {pinned.best_of && (
                      <button
                        disabled={busyKey === `${alb.spotify_album_id}:${pinned.best_of.id}`}
                        onClick={() => addAlbumDirectly(alb, pinned.best_of)}
                        className="flex items-center gap-1 px-2 py-1 rounded border border-amber-500/50 bg-amber-500/10 hover:bg-amber-500/20 text-amber-200"
                      >
                        <Star className="w-3 h-3" /> {pinned.best_of.name}
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 3: ALBUM-GROUPED PLAYLIST MANAGER */}
      {mode === "manage" && (
        <div className="flex-1 flex flex-col min-h-0 p-4 gap-3">
          <div className="space-y-2 shrink-0">
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              {pinnedList.map(pl => (
                <button
                  key={pl.id}
                  onClick={() => setManageId(pl.id)}
                  className={`px-2.5 py-1 rounded-md border transition ${
                    manageId === pl.id
                      ? "border-emerald-400 bg-emerald-500/20 text-emerald-100 font-medium"
                      : "border-slate-800 bg-slate-900 text-slate-300 hover:border-slate-700"
                  }`}
                >
                  {pl.name}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <select
                value={manageId}
                onChange={e => setManageId(e.target.value)}
                className="flex-1 text-xs px-2.5 py-1.5 rounded-md bg-slate-950 border border-slate-800 text-slate-200"
              >
                {allPlaylists.map(pl => (
                  <option key={pl.id} value={pl.id}>
                    {pl.name} ({pl.tracks_total} trk)
                  </option>
                ))}
              </select>
              {managedPl?.url && (
                <a
                  href={managedPl.url}
                  target="_blank"
                  rel="noreferrer"
                  className="p-1.5 rounded-md border border-slate-800 text-slate-400 hover:text-emerald-300"
                  title="Open playlist on Spotify"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}
            </div>
            <div className="flex items-center justify-between gap-2 text-[11px]">
              <input
                value={manageFilter}
                onChange={e => setManageFilter(e.target.value)}
                placeholder="Filter albums in playlist..."
                className="flex-1 text-xs px-2.5 py-1 rounded bg-slate-950 border border-slate-800 text-slate-200"
              />
              {manageData && (
                <span className="font-mono text-slate-400 shrink-0">
                  {manageData.album_count} albums · {manageData.total_tracks} trk
                </span>
              )}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
            {manageLoading ? (
              <div className="py-12 text-center text-xs text-slate-400">Grouping playlist tracks by full album...</div>
            ) : !visibleManagedAlbums.length ? (
              <div className="py-12 text-center text-xs text-slate-500">No albums found in this playlist.</div>
            ) : (
              visibleManagedAlbums.map(alb => {
                const showPromote = pinned.best_of && pinned.best_of.id !== manageId;
                return (
                  <div key={alb.spotify_album_id} className="p-2 rounded-lg bg-slate-900/75 border border-slate-800 flex items-center gap-2.5 text-xs">
                    {alb.cover_url ? (
                      <img src={alb.cover_url} alt="" className="w-10 h-10 rounded object-cover border border-slate-800 shrink-0" />
                    ) : (
                      <div className="w-10 h-10 rounded bg-slate-950 border border-slate-800 shrink-0" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="font-medium truncate text-slate-100">{alb.artist}</div>
                      <div className="text-[11px] text-slate-300 truncate">{alb.album}</div>
                      <div className="text-[10px] font-mono text-slate-500">
                        {alb.year} · {alb.track_count} trk{alb.added_at ? ` · added ${alb.added_at}` : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      {showPromote && (
                        <button
                          disabled={busyKey === `prom:${alb.spotify_album_id}`}
                          onClick={() => promoteToBestOf(alb)}
                          className="p-1.5 rounded border border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20 disabled:opacity-40"
                          title={`Promote full album → ${pinned.best_of.name}`}
                        >
                          <Star className="w-3.5 h-3.5" />
                        </button>
                      )}
                      <button
                        disabled={busyKey === `rm:${alb.spotify_album_id}`}
                        onClick={() => removeAlbumFromPlaylist(alb)}
                        className="p-1.5 rounded border border-slate-800 text-slate-400 hover:text-rose-400 hover:border-rose-500/50 disabled:opacity-40"
                        title={`Remove entire album (${alb.track_count} tracks)`}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
