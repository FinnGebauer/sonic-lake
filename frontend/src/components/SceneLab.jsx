import React, { useEffect, useState } from "react";
import { GitBranch, Search } from "lucide-react";

export default function SceneLab() {
  const [lab, setLab] = useState(null);
  const [artistQuery, setArtistQuery] = useState("Foxing");
  const [graph, setGraph] = useState(null);

  useEffect(() => {
    fetch("/api/listening-lab").then(r => r.json()).then(setLab);
    loadGraph("Foxing");
  }, []);

  async function loadGraph(name) {
    const res = await fetch(`/api/scene-graph?artist=${encodeURIComponent(name)}`).then(r => r.json());
    setGraph(res);
  }

  return (
    <div className="space-y-4">
      {/* Interactive Scene Genealogy & Session Item2Vec Inspector */}
      <div className="rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold flex items-center gap-2"><GitBranch className="w-4 h-4 text-indigo-400" /> Scene Genealogy &amp; Personal Session Neighbors</h2>
            <p className="text-xs text-slate-400">Explore MusicBrainz band members, labels, ListenBrainz peers, and your 12-year Session Item2Vec flow.</p>
          </div>
          <form onSubmit={e => { e.preventDefault(); loadGraph(artistQuery); }} className="flex items-center gap-1.5">
            <input value={artistQuery} onChange={e => setArtistQuery(e.target.value)} className="text-xs px-2.5 py-1.5 rounded bg-slate-950 border border-slate-800 text-slate-100 w-52" placeholder="Artist name..." />
            <button type="submit" className="text-xs px-3 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white flex items-center gap-1"><Search className="w-3.5 h-3.5" /> Inspect</button>
          </form>
        </div>

        {graph && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
            <div className="space-y-1.5">
              <div className="text-xs font-medium text-indigo-300">12-Year Session Item2Vec Neighbors (Your Listening Flow)</div>
              {graph.session_neighbors.length === 0 ? (
                <div className="text-xs text-slate-500">Not enough sessions for this artist yet.</div>
              ) : (
                <div className="grid grid-cols-2 gap-1.5">
                  {graph.session_neighbors.map(n => (
                    <button key={n.artist_norm} onClick={() => { setArtistQuery(n.artist); loadGraph(n.artist); }} className="text-left p-2 rounded bg-slate-900/80 border border-slate-800 hover:border-indigo-500 text-xs flex items-center justify-between">
                      <span className="truncate font-medium">{n.artist}</span>
                      <span className="font-mono text-emerald-400 ml-2">{(n.cosine * 100).toFixed(0)}%</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-1.5">
              <div className="text-xs font-medium text-emerald-300">Scene Graph Edges ({graph.edges.length})</div>
              <div className="max-h-56 overflow-y-auto space-y-1 pr-1">
                {graph.edges.map((e, i) => (
                  <div key={i} className="text-xs px-2.5 py-1.5 rounded bg-slate-900/80 border border-slate-800 flex items-center justify-between gap-2">
                    <span className="truncate"><span className="text-slate-400">{e.src}</span> → <strong className="text-slate-100">{e.dst}</strong></span>
                    <span className="text-[11px] font-mono text-slate-400 shrink-0">{e.type}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 12-Year Listening Lab */}
      {lab && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-5 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5">
            <h3 className="text-sm font-semibold">12-Year Listening Timeline (2014–2026)</h3>
            <div className="space-y-1.5 text-xs">
              {lab.drift.map(d => (
                <div key={d.year} className="flex items-center gap-2">
                  <span className="w-10 font-mono text-slate-400">{d.year}</span>
                  <div className="flex-1 h-4 rounded bg-slate-900 overflow-hidden">
                    <div className="h-full bg-indigo-500/80 rounded" style={{ width: `${Math.min(100, (d.plays / 26000) * 100)}%` }} />
                  </div>
                  <span className="w-14 text-right font-mono">{d.plays.toLocaleString()}</span>
                  <span className="w-14 text-right font-mono text-emerald-400">{d.discovery_pct}% new</span>
                </div>
              ))}
            </div>
          </div>

          <div className="lg:col-span-4 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5">
            <h3 className="text-sm font-semibold">Forgotten Obsessions (35+ plays, 2y+ untouched)</h3>
            <div className="max-h-72 overflow-y-auto space-y-1.5 pr-1 text-xs">
              {lab.forgotten.map(f => (
                <div key={f.key} className="p-2 rounded bg-slate-900/70 border border-slate-800 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-medium truncate">{f.artist} — {f.album}</div>
                    <div className="text-[11px] font-mono text-slate-400">Last spun {f.last_played} · {f.active_months} mos</div>
                  </div>
                  <span className="font-mono text-amber-400 shrink-0">{f.plays}p</span>
                </div>
              ))}
            </div>
          </div>

          <div className="lg:col-span-3 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5">
            <h3 className="text-sm font-semibold">Live Concert Wishlist (Never Seen Live)</h3>
            <div className="max-h-72 overflow-y-auto space-y-1.5 pr-1 text-xs">
              {lab.live_wishlist.map(w => (
                <div key={w.artist} className="p-2 rounded bg-slate-900/70 border border-slate-800 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-medium truncate">{w.artist}</div>
                    <div className="text-[11px] font-mono text-slate-400">{w.span} · {w.albums} albums</div>
                  </div>
                  <span className="font-mono text-pink-400 shrink-0">{w.plays}p</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
