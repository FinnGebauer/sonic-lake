import React, { useEffect, useState } from "react";
import { Play, Sparkles, Plus, Check, X, ExternalLink, Search, Disc3, RefreshCw } from "lucide-react";

export default function CrateDigger({ onPlay, onTriage, currentMonthPlaylist, onPlaylistMutated }) {
  const [view, setView] = useState("crate"); // 'crate' | 'labels'
  const [era, setEra] = useState("backlog");
  const [pool, setPool] = useState("all"); // 'all' | 'out_of_bubble' | 'scene_graph'
  const [brandNew, setBrandNew] = useState(true);
  const [maxPop, setMaxPop] = useState(60);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);

  // Zero-shot CLAP Vibe Search
  const [vibePrompt, setVibePrompt] = useState("");
  const [vibeUnheardOnly, setVibeUnheardOnly] = useState(true);
  const [vibeMode, setVibeMode] = useState(false);

  // New Releases Radar (Favorite Artists + 28 Indie Labels)
  const [radarData, setRadarData] = useState(null);
  const [radarLoading, setRadarLoading] = useState(false);
  const [radarRefreshing, setRadarRefreshing] = useState(false);
  const [radarUnheardOnly, setRadarUnheardOnly] = useState(true);
  const [radarSource, setRadarSource] = useState("all"); // 'all' | 'artist' | 'label'
  const [radarLabel, setRadarLabel] = useState("");
  const [addedToMonth, setAddedToMonth] = useState(() => new Set());
  const [addingMonthKey, setAddingMonthKey] = useState(null);

  async function addDropToCurrentMonth(it) {
    if (!currentMonthPlaylist?.id) return;
    setAddingMonthKey(it.canonical_album_key);
    try {
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(currentMonthPlaylist.id)}/add-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          spotify_album_id: it.spotify_album_id,
          canonical_album_key: it.canonical_album_key,
          artist: it.artist,
          album: it.album,
        }),
      });
      if (res.ok) {
        setAddedToMonth(prev => new Set([...prev, it.canonical_album_key]));
        setRadarData(prev => prev ? { ...prev, items: prev.items.filter(x => x.canonical_album_key !== it.canonical_album_key) } : prev);
        if (onPlaylistMutated) onPlaylistMutated();
      }
    } finally {
      setAddingMonthKey(null);
    }
  }

  async function loadRecs() {
    setLoading(true);
    setVibeMode(false);
    try {
      const qs = new URLSearchParams({
        era,
        pool,
        brand_new_artists: String(brandNew),
        top: "24",
      });
      if (maxPop < 100) qs.set("max_pop", String(maxPop));
      const res = await fetch(`/api/recommendations?${qs}`).then(r => r.json());
      setItems(res.items || []);
    } finally {
      setLoading(false);
    }
  }

  async function loadLabelRadar() {
    setRadarLoading(true);
    try {
      const qs = new URLSearchParams({
        unheard_only: String(radarUnheardOnly),
        source: radarSource,
        limit: "100",
      });
      if (radarLabel) qs.set("label", radarLabel);
      const res = await fetch(`/api/label-radar?${qs}`).then(r => r.json());
      setRadarData(res);
    } finally {
      setRadarLoading(false);
    }
  }

  async function refreshLabelRadar() {
    setRadarRefreshing(true);
    try {
      await fetch("/api/label-radar/refresh", { method: "POST" });
      await loadLabelRadar();
    } finally {
      setRadarRefreshing(false);
    }
  }

  async function runVibe(e) {
    e?.preventDefault();
    if (!vibePrompt.trim()) return;
    setLoading(true);
    setVibeMode(true);
    try {
      const res = await fetch("/api/vibe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: vibePrompt, unheard_only: vibeUnheardOnly, top_k: 20 }),
      }).then(r => r.json());
      setItems(res.items || []);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadRecs(); }, [era, pool, brandNew, maxPop]);
  useEffect(() => { loadLabelRadar(); }, [radarUnheardOnly, radarSource, radarLabel]);

  async function handleAction(item, status) {
    await onTriage(item.canonical_album_key, status, item.artist, item.album);
    if (status === "heard" || status === "dismissed" || status === "queued") {
      setItems(prev => prev.filter(x => x.canonical_album_key !== item.canonical_album_key));
      setRadarData(prev => prev ? { ...prev, items: prev.items.filter(x => x.canonical_album_key !== item.canonical_album_key) } : prev);
    } else {
      setItems(prev => prev.map(x => x.canonical_album_key === item.canonical_album_key ? { ...x, triage_status: status } : x));
      setRadarData(prev => prev ? {
        ...prev,
        items: prev.items.map(x => x.canonical_album_key === item.canonical_album_key ? { ...x, triage_status: status } : x),
      } : prev);
    }
  }

  const quickVibes = [
    "heavy distorted punk rock and screaming vocals",
    "dreamy shoegaze reverb fuzzy electric guitars",
    "quiet soft acoustic folk guitar and gentle vocals",
    "energetic post-punk driving bassline and raw drums",
  ];

  return (
    <div className="space-y-4">
      {/* Mode Switcher: 4-Tower Crate vs Fresh Indie Label Drops */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 rounded-lg bg-[#111622] border border-slate-800 p-1 text-xs">
          <button
            onClick={() => setView("crate")}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md font-medium transition ${
              view === "crate" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" /> 4-Tower Crate &amp; Vibe Search
          </button>
          <button
            onClick={() => setView("labels")}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md font-medium transition ${
              view === "labels" ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Disc3 className="w-3.5 h-3.5" /> New Releases
            {radarData?.unheard_count > 0 && (
              <span className={`text-[10px] font-mono px-1.5 py-0 rounded-full ${
                view === "labels" ? "bg-emerald-950/70 text-emerald-100" : "bg-emerald-500/20 text-emerald-300"
              }`}>
                {radarData.unheard_count} new
              </span>
            )}
          </button>
        </div>

        {view === "labels" && (
          <div className="flex items-center gap-2 text-xs">
            {radarData?.updated_at && (
              <span className="text-[11px] font-mono text-slate-500">
                Scanned {radarData.updated_at.slice(0, 10)}
              </span>
            )}
            <button
              onClick={refreshLabelRadar}
              disabled={radarRefreshing}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-emerald-500/50 bg-emerald-500/10 hover:bg-emerald-500/20 disabled:opacity-50 text-emerald-200 font-medium transition"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${radarRefreshing ? "animate-spin" : ""}`} />
              {radarRefreshing ? "Scanning Artists & Labels..." : "Refresh Releases"}
            </button>
          </div>
        )}
      </div>

      {view === "labels" ? (
        <div className="space-y-3">
          {/* New Releases Filter Bar */}
          <div className="rounded-xl border border-emerald-500/25 bg-[#111622] p-3.5 space-y-2.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                {[
                  ["all", `All New (${radarData?.unheard_count || 0})`],
                  ["artist", `My Artists (${radarData?.artist_count || 0})`],
                  ["label", `My Indie Labels (${radarData?.label_count || 0})`],
                ].map(([k, lbl]) => (
                  <button
                    key={k}
                    onClick={() => {
                      setRadarSource(k);
                      if (k === "artist") setRadarLabel("");
                    }}
                    className={`px-2.5 py-1 rounded-md border transition ${
                      radarSource === k
                        ? k === "artist"
                          ? "bg-indigo-600 border-indigo-400 text-white"
                          : "bg-emerald-600 border-emerald-400 text-white"
                        : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-700"
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
                <label className="flex items-center gap-1.5 text-slate-300 cursor-pointer ml-2">
                  <input
                    type="checkbox"
                    checked={radarUnheardOnly}
                    onChange={e => setRadarUnheardOnly(e.target.checked)}
                    className="accent-emerald-500"
                  />
                  Unheard only
                </label>
              </div>
              <div className="text-[11px] font-mono text-slate-400">
                160 favorite artists + 28 indie labels · last 180 days
              </div>
            </div>

            {radarSource !== "artist" && radarData?.labels?.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <button
                  onClick={() => setRadarLabel("")}
                  className={`px-2 py-0.5 rounded-full border transition ${
                    !radarLabel
                      ? "bg-emerald-600 border-emerald-400 text-white"
                      : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-700"
                  }`}
                >
                  All Labels
                </button>
                {radarData.labels.map(lbl => (
                  <button
                    key={lbl.name}
                    onClick={() => setRadarLabel(radarLabel === lbl.name ? "" : lbl.name)}
                    className={`px-2 py-0.5 rounded-full border transition ${
                      radarLabel === lbl.name
                        ? "bg-emerald-600 border-emerald-400 text-white"
                        : "bg-slate-900 border-slate-800 text-slate-300 hover:border-emerald-500/50"
                    }`}
                  >
                    {lbl.name} <span className="opacity-65">({lbl.count})</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          {radarLoading ? (
            <div className="py-16 text-center text-xs text-slate-400">Loading new releases...</div>
          ) : !radarData?.items?.length ? (
            <div className="py-16 text-center text-xs text-slate-400">
              No releases match these filters — try clearing the filter or clicking <strong>Refresh Releases</strong>.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {radarData.items.map(it => {
                const isQueued = it.triage_status === "queued";
                const sentToMonth = addedToMonth.has(it.canonical_album_key);
                return (
                  <div key={it.canonical_album_key} className={`rounded-xl border p-3.5 bg-[#111622] flex flex-col justify-between gap-3 transition ${isQueued || sentToMonth ? "border-emerald-500/70" : "border-slate-800 hover:border-slate-700"}`}>
                    <div className="flex gap-3">
                      {it.cover_url ? (
                        <img src={it.cover_url} alt="" className="w-16 h-16 rounded-lg object-cover border border-slate-800 shrink-0" />
                      ) : (
                        <div className="w-16 h-16 rounded-lg bg-slate-900 border border-slate-800 shrink-0" />
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          <div className="text-xs font-semibold truncate">{it.artist}</div>
                          <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-900 text-slate-300 border border-slate-700 shrink-0">
                            {it.release_date}
                          </span>
                        </div>
                        <div className="text-xs text-slate-300 truncate">{it.album}</div>
                        <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                          {(it.source_kind === "artist" || it.source_kind === "both" || it.artist_plays > 0) && (
                            <span className="text-[10px] font-mono px-1.5 py-0 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/35">
                              My Artist{it.artist_plays > 0 ? ` · ${it.artist_plays}p` : ""}
                            </span>
                          )}
                          {it.watched_label && (
                            <span className="text-[10px] font-mono px-1.5 py-0 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 truncate max-w-[145px]">
                              {it.watched_label}
                            </span>
                          )}
                          <span className="text-[10px] font-mono text-slate-500">{it.total_tracks} trk</span>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center justify-between gap-1.5 pt-2 border-t border-slate-800/80 text-xs">
                      <button
                        onClick={() => onPlay(it)}
                        disabled={!it.deezer_album_id}
                        className="flex items-center gap-1 px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-35 text-white font-medium transition"
                      >
                        <Play className="w-3 h-3" /> Preview
                      </button>
                      <div className="flex items-center gap-1">
                        {currentMonthPlaylist && (
                          <button
                            disabled={addingMonthKey === it.canonical_album_key || sentToMonth}
                            onClick={() => addDropToCurrentMonth(it)}
                            className={`flex items-center gap-1 px-2 py-1 rounded border transition text-[11px] ${
                              sentToMonth
                                ? "bg-emerald-600/25 border-emerald-400 text-emerald-200"
                                : "border-emerald-500/50 bg-emerald-500/10 text-emerald-200 hover:bg-emerald-500/20"
                            }`}
                            title={`Append full album directly to ${currentMonthPlaylist.name}`}
                          >
                            {sentToMonth ? <Check className="w-3 h-3" /> : <Plus className="w-3 h-3" />}
                            {sentToMonth ? "Added" : "Month"}
                          </button>
                        )}
                        <button
                          onClick={() => handleAction(it, isQueued ? "clear" : "queued")}
                          className={`flex items-center gap-1 px-2 py-1 rounded border transition ${isQueued ? "bg-emerald-600/20 border-emerald-500 text-emerald-300" : "border-slate-700 text-slate-300 hover:border-emerald-500"}`}
                          title="Queue for Spotify Cockpit"
                        >
                          <Plus className="w-3 h-3" /> {isQueued ? "Queued" : "Queue"}
                        </button>
                        <button onClick={() => handleAction(it, "heard")} className="p-1.5 rounded border border-slate-800 text-slate-400 hover:text-amber-300 hover:border-amber-500/50" title="Already Heard">
                          <Check className="w-3 h-3" />
                        </button>
                        <button onClick={() => handleAction(it, "dismissed")} className="p-1.5 rounded border border-slate-800 text-slate-400 hover:text-rose-400 hover:border-rose-500/50" title="Dismiss">
                          <X className="w-3 h-3" />
                        </button>
                        <a
                          href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${it.artist} ${it.album}`)}&searchtype=l`}
                          target="_blank"
                          rel="noreferrer"
                          className="px-1.5 py-1 rounded border border-slate-800 text-[10px] font-mono text-slate-400 hover:text-sky-300 hover:border-sky-500/50"
                          title="Look up on RateYourMusic"
                        >
                          RYM
                        </a>
                        {it.spotify_url && (
                          <a href={it.spotify_url} target="_blank" rel="noreferrer" className="p-1.5 rounded border border-slate-800 text-slate-400 hover:text-emerald-400" title="Open on Spotify">
                            <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : (
        <>
          {/* Zero-Shot CLAP Vibe Search Bar */}
      <form onSubmit={runVibe} className="rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <Sparkles className="w-4 h-4 text-indigo-400 shrink-0" />
          <input
            value={vibePrompt}
            onChange={e => setVibePrompt(e.target.value)}
            placeholder='Zero-Shot CLAP Vibe Search — e.g. "heavy distorted punk rock with screaming vocals"...'
            className="flex-1 min-w-[260px] text-xs px-3 py-2 rounded-md bg-slate-950 border border-slate-800 text-slate-100 focus:outline-none focus:border-indigo-500"
          />
          <label className="flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
            <input type="checkbox" checked={vibeUnheardOnly} onChange={e => setVibeUnheardOnly(e.target.checked)} className="accent-indigo-500" />
            Unheard only
          </label>
          <button type="submit" className="flex items-center gap-1.5 text-xs font-medium px-3.5 py-2 rounded-md bg-indigo-600 hover:bg-indigo-500 text-white">
            <Search className="w-3.5 h-3.5" /> Search Audio
          </button>
          {vibeMode && (
            <button type="button" onClick={loadRecs} className="text-xs px-2.5 py-2 rounded-md border border-slate-700 text-slate-300 hover:text-white">
              Back to 4-Tower Feed
            </button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-slate-400">Try:</span>
          {quickVibes.map(v => (
            <button
              key={v}
              type="button"
              onClick={() => { setVibePrompt(v); }}
              className="px-2 py-0.5 rounded-full bg-slate-900/90 border border-slate-800 text-slate-300 hover:border-indigo-500"
            >
              {v}
            </button>
          ))}
        </div>
      </form>

      {/* Filters Bar */}
      {!vibeMode && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#111622] px-4 py-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-slate-400 mr-1">Era:</span>
            {["backlog", "90s", "00s", "10s", "modern", "all"].map(e => (
              <button
                key={e}
                onClick={() => setEra(e)}
                className={`px-2.5 py-1 rounded border transition ${
                  era === e ? "bg-indigo-600 border-indigo-500 text-white" : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-700"
                }`}
              >
                {e === "backlog" ? "Pre-2018 Backlog" : e === "modern" ? "2018–2026" : e.toUpperCase()}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-1">
              <span className="text-slate-400 mr-0.5">Pool:</span>
              {[
                ["all", "All"],
                ["out_of_bubble", "Out-of-Bubble"],
                ["scene_graph", "Scene Graph"],
              ].map(([k, lbl]) => (
                <button
                  key={k}
                  onClick={() => setPool(k)}
                  className={`px-2 py-1 rounded border transition ${
                    pool === k
                      ? k === "out_of_bubble"
                        ? "bg-purple-600 border-purple-400 text-white"
                        : "bg-slate-700 border-slate-500 text-white"
                      : "bg-slate-900 border-slate-800 text-slate-400 hover:border-slate-700"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <label className="flex items-center gap-1.5 text-slate-300 cursor-pointer">
              <input type="checkbox" checked={brandNew} onChange={e => setBrandNew(e.target.checked)} className="accent-indigo-500" />
              0-play brand-new artists only
            </label>
            <label className="flex items-center gap-2 text-slate-300">
              Max Pop: <span className="font-mono w-7">{maxPop >= 100 ? "All" : `≤${maxPop}`}</span>
              <input type="range" min="20" max="100" value={maxPop} onChange={e => setMaxPop(Number(e.target.value))} className="w-24 accent-indigo-500" />
            </label>
          </div>
        </div>
      )}

      {/* Album Cards Grid */}
      {loading ? (
        <div className="py-16 text-center text-xs text-slate-400">Scoring candidates across all 4 towers...</div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {items.map(it => {
            const scoreBadge = vibeMode
              ? `CLAP ${(it.vibe_score * 100).toFixed(1)}%`
              : `RRF ${(it.hybrid_score * 100).toFixed(0)}`;
            const isQueued = it.triage_status === "queued";
            return (
              <div key={it.canonical_album_key} className={`rounded-xl border p-3.5 bg-[#111622] flex flex-col justify-between gap-3 transition ${isQueued ? "border-emerald-500/70" : "border-slate-800 hover:border-slate-700"}`}>
                <div className="flex gap-3">
                  {it.cover_url ? (
                    <img src={it.cover_url} alt="" className="w-16 h-16 rounded-lg object-cover border border-slate-800 shrink-0" />
                  ) : (
                    <div className="w-16 h-16 rounded-lg bg-slate-900 border border-slate-800 shrink-0" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-start justify-between gap-2">
                      <div className="text-xs font-semibold truncate">{it.artist}</div>
                      <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 shrink-0">{scoreBadge}</span>
                    </div>
                    <div className="text-xs text-slate-300 truncate">{it.album}</div>
                    <div className="text-[11px] font-mono text-slate-400 mt-1 flex flex-wrap items-center gap-1.5">
                      <span>{it.release_year || it.year || ""} {it.popularity != null ? `· pop ${it.popularity}` : ""} {it.label ? `· ${it.label}` : ""}</span>
                      {it.candidate_pool === "out_of_bubble" && (
                        <span className="px-1.5 py-0 rounded bg-purple-500/15 text-purple-300 border border-purple-500/30 text-[10px]">
                          Out-of-Bubble
                        </span>
                      )}
                    </div>
                    {it.why && <div className="text-[11px] text-indigo-300/90 mt-1 line-clamp-2">{it.why}</div>}
                  </div>
                </div>

                <div className="flex items-center justify-between gap-1.5 pt-2 border-t border-slate-800/80 text-xs">
                  <button
                    onClick={() => onPlay(it)}
                    disabled={!it.deezer_album_id && !it.has_previews}
                    className="flex items-center gap-1 px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-35 text-white font-medium transition"
                  >
                    <Play className="w-3 h-3" /> Preview
                  </button>
                  <div className="flex items-center gap-1">
                    <button
                      onClick={() => handleAction(it, isQueued ? "clear" : "queued")}
                      className={`flex items-center gap-1 px-2 py-1 rounded border transition ${isQueued ? "bg-emerald-600/20 border-emerald-500 text-emerald-300" : "border-slate-700 text-slate-300 hover:border-emerald-500"}`}
                      title="Queue for Spotify Crate"
                    >
                      <Plus className="w-3 h-3" /> {isQueued ? "Queued" : "Crate"}
                    </button>
                    <button onClick={() => handleAction(it, "heard")} className="p-1.5 rounded border border-slate-800 text-slate-400 hover:text-amber-300 hover:border-amber-500/50" title="Already Heard (never show again)">
                      <Check className="w-3 h-3" />
                    </button>
                    <button onClick={() => handleAction(it, "dismissed")} className="p-1.5 rounded border border-slate-800 text-slate-400 hover:text-rose-400 hover:border-rose-500/50" title="Dismiss">
                      <X className="w-3 h-3" />
                    </button>
                    <a
                      href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${it.artist} ${it.album}`)}&searchtype=l`}
                      target="_blank"
                      rel="noreferrer"
                      className="px-1.5 py-1 rounded border border-slate-800 text-[10px] font-mono text-slate-400 hover:text-sky-300 hover:border-sky-500/50"
                      title="Look up on RateYourMusic"
                    >
                      RYM
                    </a>
                    {it.spotify_url && (
                      <a href={it.spotify_url} target="_blank" rel="noreferrer" className="p-1.5 rounded border border-slate-800 text-slate-400 hover:text-emerald-400" title="Open on Spotify">
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
        </>
      )}
    </div>
  );
}
