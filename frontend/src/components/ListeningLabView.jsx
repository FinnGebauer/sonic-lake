import React, { useEffect, useState } from "react";
import { Play, RefreshCw, ExternalLink, BarChart3, Clock, Sparkles, Plus, RotateCcw } from "lucide-react";

export default function ListeningLabView({ onPlay, onTriage }) {
  const [lab, setLab] = useState(null);
  const [rediscovery, setRediscovery] = useState(null);
  const [rediscTab, setRediscTab] = useState("mood"); // 'mood' | 'missed'
  const [queuedLocal, setQueuedLocal] = useState(() => new Set());

  const [forgMode, setForgMode] = useState("top");
  const [clapFlow, setClapFlow] = useState(true);
  const [forgBusy, setForgBusy] = useState(false);
  const [forgMsg, setForgMsg] = useState("");
  const [forgUrl, setForgUrl] = useState(null);

  useEffect(() => {
    fetch("/api/listening-lab")
      .then(r => r.json())
      .then(d => {
        setLab(d);
        if (d?.forgotten_playlist?.url) setForgUrl(d.forgotten_playlist.url);
      });
    fetch("/api/rediscovery")
      .then(r => r.json())
      .then(setRediscovery)
      .catch(() => {});
  }, []);

  async function refreshForgottenSpotify() {
    setForgBusy(true);
    setForgMsg("Curating 10 full albums & CLAP album flow...");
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
      const data = await res.json();
      if (!res.ok) {
        setForgMsg(data.detail || "Spotify refresh failed");
      } else {
        setForgUrl(data.spotify_url);
        setForgMsg(`${data.updated_existing ? "Refreshed" : "Created"} ${data.album_count} full albums (${data.track_count} tracks)!`);
      }
    } catch (_) {
      setForgMsg("Network error refreshing Spotify playlist");
    } finally {
      setForgBusy(false);
    }
  }

  function handleQueue(item) {
    if (!onTriage) return;
    const key = item.canonical_album_key || item.key;
    const isQ = item.triage_status === "queued" || queuedLocal.has(key);
    onTriage(key, isQ ? "clear" : "queued", item.artist, item.album);
    setQueuedLocal(prev => {
      const next = new Set(prev);
      if (isQ) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  if (!lab) {
    return <div className="py-16 text-center text-xs text-slate-400">Loading 12-year Listening Lab...</div>;
  }

  const rediscItems =
    rediscTab === "mood"
      ? (rediscovery?.mood_revisits || [])
      : (rediscovery?.missed_by_favorites || []);

  return (
    <div className="space-y-4">
      {/* Row 1: Smart Rediscovery + Forgotten Obsessions */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Smart Rediscovery (replaces Scenealogy!) */}
        <div className="lg:col-span-6 rounded-xl border border-indigo-500/25 bg-[#111622] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <RotateCcw className="w-4 h-4 text-indigo-400" /> Smart Rediscovery
              </h2>
              <p className="text-xs text-slate-400">
                {rediscTab === "mood"
                  ? "Dormant favorites (1y+ untouched) matched in 512-D CLAP audio space to your recent spins."
                  : "Strictly unheard studio albums by artists you've already played 40+ times."}
              </p>
            </div>
            <div className="flex items-center rounded-md border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
              <button
                onClick={() => setRediscTab("mood")}
                className={`px-2.5 py-1 rounded font-medium transition ${
                  rediscTab === "mood" ? "bg-indigo-600 text-white" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                Current Mood ({rediscovery?.mood_revisits?.length || 0})
              </button>
              <button
                onClick={() => setRediscTab("missed")}
                className={`px-2.5 py-1 rounded font-medium transition ${
                  rediscTab === "missed" ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-slate-200"
                }`}
              >
                Missed by Favs ({rediscovery?.missed_by_favorites?.length || 0})
              </button>
            </div>
          </div>

          {rediscTab === "mood" && rediscovery?.recent_anchors?.length > 0 && (
            <div className="text-[11px] px-2.5 py-1.5 rounded-lg bg-slate-950/80 border border-slate-800 text-slate-400 truncate">
              <span className="text-indigo-300 font-mono">Anchored to recent spins:</span>{" "}
              {rediscovery.recent_anchors.slice(0, 3).join(" · ")}
            </div>
          )}

          <div className="max-h-[460px] overflow-y-auto space-y-1.5 pr-1 text-xs">
            {!rediscovery ? (
              <div className="py-10 text-center text-slate-500">Computing 512-D CLAP mood revisits...</div>
            ) : !rediscItems.length ? (
              <div className="py-10 text-center text-slate-500">No rediscovery matches right now.</div>
            ) : (
              rediscItems.map(it => {
                const key = it.canonical_album_key;
                const isQ = it.triage_status === "queued" || queuedLocal.has(key);
                return (
                  <div key={key} className="p-2.5 rounded-lg bg-slate-900/75 border border-slate-800 flex items-center gap-2.5">
                    {it.cover_url ? (
                      <img src={it.cover_url} alt="" className="w-11 h-11 rounded object-cover border border-slate-800 shrink-0" />
                    ) : (
                      <div className="w-11 h-11 rounded bg-slate-950 border border-slate-800 shrink-0" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="font-medium truncate text-slate-100">
                        {it.artist} — {it.album}
                      </div>
                      {rediscTab === "mood" ? (
                        <div className="text-[11px] text-indigo-300/90 truncate">
                          {it.match_pct}% match to {it.matched_recent}
                        </div>
                      ) : (
                        <div className="text-[11px] text-emerald-300/90 truncate">
                          Unheard LP · {it.artist_plays} artist plays{it.year ? ` · ${it.year}` : ""}
                        </div>
                      )}
                      <div className="text-[10px] font-mono text-slate-500">
                        {rediscTab === "mood"
                          ? `${it.plays}p · last spun ${it.last_played}`
                          : `${it.label || "Studio album"}${it.popularity != null ? ` · pop ${it.popularity}` : ""}`}
                      </div>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      {it.deezer_album_id && onPlay && (
                        <button
                          onClick={() => onPlay(it)}
                          className="p-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white"
                          title="Play 30s Preview"
                        >
                          <Play className="w-3 h-3" />
                        </button>
                      )}
                      {onTriage && (
                        <button
                          onClick={() => handleQueue(it)}
                          className={`p-1.5 rounded border transition ${
                            isQ
                              ? "border-emerald-400 bg-emerald-600/30 text-emerald-200"
                              : "border-emerald-500/50 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20"
                          }`}
                          title="Queue full album for Spotify"
                        >
                          <Plus className="w-3 h-3" />
                        </button>
                      )}
                      <a
                        href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${it.artist} ${it.album}`)}&searchtype=l`}
                        target="_blank"
                        rel="noreferrer"
                        className="px-1.5 py-1 rounded border border-slate-800 text-[10px] font-mono text-slate-400 hover:text-sky-300 hover:border-sky-500/50"
                        title="Look up on RateYourMusic"
                      >
                        RYM
                      </a>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Forgotten Obsessions + Auto-Rotating Spotify Sync */}
        <div className="lg:col-span-6 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <Clock className="w-4 h-4 text-amber-400" /> Forgotten Obsessions
              </h2>
              <p className="text-xs text-slate-400">35+ plays · untouched for 2+ years · auto-rotates every Sunday @ 09:00</p>
            </div>
            {forgUrl && (
              <a
                href={forgUrl}
                target="_blank"
                rel="noreferrer"
                className="text-xs font-mono text-emerald-300 hover:text-emerald-200 flex items-center gap-1 shrink-0"
              >
                Spotify <ExternalLink className="w-3 h-3" />
              </a>
            )}
          </div>

          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-3 space-y-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <select
                value={forgMode}
                onChange={e => setForgMode(e.target.value)}
                className="bg-slate-950 border border-slate-800 rounded px-2.5 py-1.5 text-xs text-slate-200"
              >
                <option value="top">Top Ranked (10 full albums)</option>
                <option value="rotating">Weighted Shuffle (10 full albums)</option>
                <option value="deep_cut">4y+ Deep Cuts (10 full albums)</option>
              </select>
              <label className="flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
                <input type="checkbox" checked={clapFlow} onChange={e => setClapFlow(e.target.checked)} className="accent-indigo-500" />
                CLAP Album Flow
              </label>
              <button
                onClick={refreshForgottenSpotify}
                disabled={forgBusy}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-medium"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${forgBusy ? "animate-spin" : ""}`} />
                {forgUrl ? "Refresh Spotify" : "Push to Spotify"}
              </button>
            </div>
            {(forgMsg || lab.forgotten_playlist?.updated_at) && (
              <div className="text-[11px] font-mono text-slate-400">
                {forgMsg || `Last synced ${lab.forgotten_playlist.updated_at}`}
              </div>
            )}
          </div>

          <div className="max-h-[410px] overflow-y-auto space-y-1.5 pr-1 text-xs">
            {lab.forgotten.map((f, i) => (
              <div key={f.key} className="p-2.5 rounded-lg bg-slate-900/70 border border-slate-800 flex items-center justify-between gap-2.5">
                <span className="text-[10px] font-mono text-slate-500 w-5 shrink-0">#{i + 1}</span>
                {f.cover_url ? (
                  <img src={f.cover_url} alt="" className="w-10 h-10 rounded object-cover border border-slate-800 shrink-0" />
                ) : (
                  <div className="w-10 h-10 rounded bg-slate-950 border border-slate-800 shrink-0" />
                )}
                <div className="min-w-0 flex-1">
                  <div className="font-medium truncate text-slate-100">{f.artist} — {f.album}</div>
                  <div className="text-[11px] font-mono text-slate-400">
                    Last spun {f.last_played} · {f.active_months} mos{f.musicdb_year ? ` · ${f.musicdb_year}` : ""}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {f.deezer_album_id && onPlay && (
                    <button
                      onClick={() => onPlay(f)}
                      className="p-1.5 rounded bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white transition"
                      title="Play 30s Preview"
                    >
                      <Play className="w-3 h-3" />
                    </button>
                  )}
                  <span className="font-mono text-amber-400 w-10 text-right">{f.plays}p</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Row 2: 12-Year Listening Timeline + Obsession Archetypes */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        <div className="lg:col-span-7 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <BarChart3 className="w-4 h-4 text-indigo-400" /> 12-Year Listening Timeline (2014–2026)
            </h2>
            <span className="text-[11px] font-mono text-slate-500">Plays · New Artist %</span>
          </div>
          <div className="space-y-2 text-xs">
            {lab.drift.map(d => (
              <div key={d.year} className="flex items-center gap-3">
                <span className="w-10 font-mono text-slate-400 shrink-0 tabular-nums">{d.year}</span>
                <div className="flex-1 h-3.5 rounded bg-slate-900 overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-indigo-600 to-indigo-400 rounded"
                    style={{ width: `${Math.min(100, (d.plays / 26000) * 100)}%` }}
                  />
                </div>
                <span className="w-16 text-right font-mono text-slate-200 shrink-0 whitespace-nowrap tabular-nums">{d.plays.toLocaleString()}</span>
                <span className="w-20 text-right font-mono text-emerald-400 shrink-0 whitespace-nowrap tabular-nums">{d.discovery_pct}% new</span>
              </div>
            ))}
          </div>
        </div>

        {lab.archetypes?.length > 0 && (
          <div className="lg:col-span-5 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-3">
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-purple-400" /> Album Obsession Archetypes
            </h2>
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              {lab.archetypes.map(a => (
                <div key={a.archetype} className="p-3 rounded-lg bg-slate-900/75 border border-slate-800">
                  <div className="text-lg font-bold font-mono text-indigo-300">{a.count}</div>
                  <div className="text-[11px] text-slate-300 mt-0.5 capitalize">{a.archetype.replace(/_/g, " ")}</div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
