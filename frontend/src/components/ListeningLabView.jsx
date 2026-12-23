import React, { useEffect, useState } from "react";
import { Play, RefreshCw, ExternalLink, BarChart3, Clock, Sparkles } from "lucide-react";

export default function ListeningLabView({ onPlay }) {
  const [lab, setLab] = useState(null);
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

  if (!lab) {
    return <div className="py-16 text-center text-xs text-slate-400">Loading 12-year Listening Lab...</div>;
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
      {/* Left Column: Forgotten Obsessions + Auto-Rotating Spotify Sync */}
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

        <div className="max-h-[540px] overflow-y-auto space-y-1.5 pr-1 text-xs">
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

      {/* Right Column: 12-Year Listening Timeline + Obsession Archetypes */}
      <div className="lg:col-span-6 space-y-4">
        <div className="rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-3">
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
          <div className="rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-3">
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-purple-400" /> Album Obsession Archetypes
            </h2>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 text-xs">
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
