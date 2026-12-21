import React, { useEffect, useRef, useState } from "react";
import { GitBranch, Search, Play, RefreshCw, ExternalLink } from "lucide-react";

function ForceGraphCanvas({ graph, onSelectArtist }) {
  const cvRef = useRef(null);
  const nodesRef = useRef([]);
  const edgesRef = useRef([]);
  const hoverRef = useRef(null);

  useEffect(() => {
    if (!graph) return;
    const centerNorm = graph.artist_norm;
    const nodeMap = new Map();
    const edges = [];

    nodeMap.set(centerNorm, { id: centerNorm, label: centerNorm, kind: "center", x: 0, y: 0, vx: 0, vy: 0, r: 16 });

    (graph.edges || []).slice(0, 26).forEach(e => {
      const isSrcCenter = e.src_norm === centerNorm;
      const otherId = isSrcCenter ? e.dst_norm : e.src_norm;
      const otherLbl = isSrcCenter ? e.dst : e.src;
      const centerLbl = isSrcCenter ? e.src : e.dst;
      if (nodeMap.get(centerNorm)) nodeMap.get(centerNorm).label = centerLbl;
      if (!otherId || otherId === centerNorm) return;

      let kind = "artist";
      if (e.dst_kind === "label" || e.type.includes("label")) kind = "label";
      else if (e.type.includes("member") || e.type.includes("side_project")) kind = "member";

      if (!nodeMap.has(otherId)) {
        const ang = (nodeMap.size * 2.39996) % (Math.PI * 2);
        const rad = 110 + (nodeMap.size % 3) * 35;
        nodeMap.set(otherId, {
          id: otherId, label: otherLbl, kind,
          x: Math.cos(ang) * rad, y: Math.sin(ang) * rad, vx: 0, vy: 0,
          r: kind === "label" ? 11 : 10,
        });
      }
      edges.push({ src: centerNorm, dst: otherId, type: e.type, kind });
    });

    (graph.session_neighbors || []).slice(0, 8).forEach(sn => {
      if (!nodeMap.has(sn.artist_norm)) {
        const ang = (nodeMap.size * 2.39996) % (Math.PI * 2);
        nodeMap.set(sn.artist_norm, {
          id: sn.artist_norm, label: sn.artist, kind: "session",
          x: Math.cos(ang) * 145, y: Math.sin(ang) * 145, vx: 0, vy: 0, r: 10,
        });
      }
      edges.push({ src: centerNorm, dst: sn.artist_norm, type: `session ${(sn.cosine * 100).toFixed(0)}%`, kind: "session" });
    });

    const nodes = Array.from(nodeMap.values());
    nodesRef.current = nodes;
    edgesRef.current = edges;

    let rafId;
    let tick = 0;

    function stepAndDraw() {
      const cv = cvRef.current;
      if (!cv) return;
      const dpr = window.devicePixelRatio || 1;
      const w = cv.parentElement.clientWidth || 720;
      const h = cv.parentElement.clientHeight || 340;
      if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr);
      if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr);

      // Lightweight spring-repulsion physics (settles cleanly within ~120 frames)
      if (tick < 140) {
        for (let i = 0; i < nodes.length; i++) {
          const a = nodes[i];
          if (a.kind === "center") { a.x = 0; a.y = 0; continue; }
          // Repulsion
          for (let j = 0; j < nodes.length; j++) {
            if (i === j) continue;
            const b = nodes[j];
            const dx = a.x - b.x, dy = a.y - b.y;
            const dist = Math.hypot(dx, dy) || 1;
            const rep = 1900 / (dist * dist);
            a.vx += (dx / dist) * rep;
            a.vy += (dy / dist) * rep;
          }
          // Spring to center
          const targetR = a.kind === "member" ? 95 : a.kind === "label" ? 120 : 145;
          const dc = Math.hypot(a.x, a.y) || 1;
          const pull = (dc - targetR) * 0.04;
          a.vx -= (a.x / dc) * pull;
          a.vy -= (a.y / dc) * pull;
          // Keep inside viewport vertically
          a.vy -= a.y * 0.012;
        }
        for (const n of nodes) {
          if (n.kind === "center") continue;
          n.vx *= 0.82; n.vy *= 0.82;
          n.x = Math.max(-w / 2 + 55, Math.min(w / 2 - 55, n.x + n.vx));
          n.y = Math.max(-h / 2 + 26, Math.min(h / 2 - 26, n.y + n.vy));
        }
        tick++;
      }

      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#0a0e17";
      ctx.fillRect(0, 0, w, h);

      const cx = w / 2, cy = h / 2;
      const byId = new Map(nodes.map(n => [n.id, n]));

      // Edges
      for (const e of edges) {
        const u = byId.get(e.src), v = byId.get(e.dst);
        if (!u || !v) continue;
        const isHot = hoverRef.current === v.id;
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(cx + u.x, cy + u.y);
        ctx.lineTo(cx + v.x, cy + v.y);
        if (e.kind === "label") { ctx.strokeStyle = "#10b981"; ctx.setLineDash([5, 4]); }
        else if (e.kind === "member") { ctx.strokeStyle = "#a855f7"; ctx.setLineDash([]); }
        else if (e.kind === "session") { ctx.strokeStyle = "#f59e0b"; ctx.setLineDash([2, 3]); }
        else { ctx.strokeStyle = "#3b82f6"; ctx.setLineDash([]); }
        ctx.globalAlpha = isHot ? 0.95 : 0.42;
        ctx.lineWidth = isHot ? 2.2 : 1.2;
        ctx.stroke();
        ctx.restore();
      }

      // Nodes & labels
      ctx.font = "11px -apple-system, system-ui, sans-serif";
      ctx.textAlign = "center";
      for (const n of nodes) {
        const x = cx + n.x, y = cy + n.y;
        const isH = hoverRef.current === n.id;
        const col = n.kind === "center" ? "#6366f1" : n.kind === "label" ? "#10b981" : n.kind === "member" ? "#a855f7" : n.kind === "session" ? "#f59e0b" : "#3b82f6";

        if (n.kind === "center") {
          ctx.beginPath(); ctx.arc(x, y, 22, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(99,102,241,0.22)"; ctx.fill();
        }
        ctx.beginPath();
        ctx.arc(x, y, isH ? n.r + 2 : n.r, 0, Math.PI * 2);
        ctx.fillStyle = col;
        ctx.fill();
        ctx.strokeStyle = isH || n.kind === "center" ? "#ffffff" : "#0b0e14";
        ctx.lineWidth = isH || n.kind === "center" ? 2 : 1.2;
        ctx.stroke();

        ctx.fillStyle = isH || n.kind === "center" ? "#ffffff" : "#cbd5e1";
        ctx.fillText(n.label.length > 22 ? n.label.slice(0, 20) + "…" : n.label, x, y + n.r + 13);
      }

      if (tick < 140) rafId = requestAnimationFrame(stepAndDraw);
    }

    const cvEl = cvRef.current;
    const onRedraw = () => stepAndDraw();
    if (cvEl) cvEl.addEventListener("redraw", onRedraw);
    rafId = requestAnimationFrame(stepAndDraw);
    return () => {
      cancelAnimationFrame(rafId);
      if (cvEl) cvEl.removeEventListener("redraw", onRedraw);
    };
  }, [graph]);

  function findNode(e) {
    const cv = cvRef.current;
    const r = cv.getBoundingClientRect();
    const mx = e.clientX - r.left - r.width / 2;
    const my = e.clientY - r.top - r.height / 2;
    for (const n of nodesRef.current) {
      if (Math.hypot(n.x - mx, n.y - my) <= n.r + 6) return n;
    }
    return null;
  }

  return (
    <div className="relative rounded-lg border border-slate-800 overflow-hidden" style={{ height: 340 }}>
      <canvas
        ref={cvRef}
        className="w-full h-full cursor-pointer"
        onMouseMove={e => {
          const hit = findNode(e);
          const next = hit ? hit.id : null;
          if (hoverRef.current !== next) {
            hoverRef.current = next;
            // Quick static redraw on hover
            const cv = cvRef.current;
            if (cv) cv.dispatchEvent(new Event("redraw"));
          }
        }}
        onClick={e => {
          const hit = findNode(e);
          if (hit && hit.kind !== "center" && hit.kind !== "label") {
            onSelectArtist(hit.label);
          }
        }}
      />
      <div className="pointer-events-none absolute bottom-2 left-3 flex flex-wrap gap-3 text-[11px] text-slate-400 bg-slate-950/80 px-2.5 py-1 rounded border border-slate-800">
        <span>🟣 Center Artist</span>
        <span>🔵 Scene Peer</span>
        <span>🟪 Band Member</span>
        <span>🟢 Indie Label</span>
        <span>🟡 12y Session Flow</span>
        <span className="text-slate-300">· Click any artist node to recenter</span>
      </div>
    </div>
  );
}

export default function SceneLab({ onPlay }) {
  const [lab, setLab] = useState(null);
  const [artistQuery, setArtistQuery] = useState("Foxing");
  const [graph, setGraph] = useState(null);
  const [activeOnly, setActiveOnly] = useState(true);
  const [forgMode, setForgMode] = useState("rotating");
  const [clapFlow, setClapFlow] = useState(true);
  const [forgBusy, setForgBusy] = useState(false);
  const [forgMsg, setForgMsg] = useState("");
  const [forgUrl, setForgUrl] = useState(null);

  useEffect(() => {
    fetch("/api/listening-lab").then(r => r.json()).then(d => {
      setLab(d);
      if (d?.forgotten_playlist?.url) setForgUrl(d.forgotten_playlist.url);
    });
    loadGraph("Foxing");
  }, []);

  async function refreshForgottenSpotify() {
    setForgBusy(true);
    setForgMsg("Curating 5 full albums & CLAP album flow...");
    try {
      const res = await fetch("/api/spotify/forgotten-playlist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: forgMode,
          album_count: 5,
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

  async function loadGraph(name) {
    setArtistQuery(name);
    const res = await fetch(`/api/scene-graph?artist=${encodeURIComponent(name)}`).then(r => r.json());
    setGraph(res);
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold flex items-center gap-2"><GitBranch className="w-4 h-4 text-indigo-400" /> Visual Scene Genealogy &amp; Session Flow</h2>
            <p className="text-xs text-slate-400">Interactive force-directed graph of MusicBrainz members/labels, ListenBrainz peers, and your 12-year Session Item2Vec neighbors.</p>
          </div>
          <form onSubmit={e => { e.preventDefault(); loadGraph(artistQuery); }} className="flex items-center gap-1.5">
            <input value={artistQuery} onChange={e => setArtistQuery(e.target.value)} className="text-xs px-2.5 py-1.5 rounded bg-slate-950 border border-slate-800 text-slate-100 w-52" placeholder="Artist name..." />
            <button type="submit" className="text-xs px-3 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white flex items-center gap-1"><Search className="w-3.5 h-3.5" /> Inspect</button>
          </form>
        </div>

        {graph && <ForceGraphCanvas graph={graph} onSelectArtist={loadGraph} />}

        {graph && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
            <div className="space-y-1.5">
              <div className="text-xs font-medium text-amber-300">12-Year Session Item2Vec Neighbors (Your Listening Flow)</div>
              {graph.session_neighbors.length === 0 ? (
                <div className="text-xs text-slate-500">Not enough sessions for this artist yet.</div>
              ) : (
                <div className="grid grid-cols-2 gap-1.5">
                  {graph.session_neighbors.map(n => (
                    <button key={n.artist_norm} onClick={() => loadGraph(n.artist)} className="text-left p-2 rounded bg-slate-900/80 border border-slate-800 hover:border-amber-500 text-xs flex items-center justify-between">
                      <span className="truncate font-medium">{n.artist}</span>
                      <span className="font-mono text-amber-400 ml-2">{(n.cosine * 100).toFixed(0)}%</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="space-y-1.5">
              <div className="text-xs font-medium text-emerald-300">Scene Graph Edges ({graph.edges.length})</div>
              <div className="max-h-48 overflow-y-auto space-y-1 pr-1">
                {graph.edges.map((e, i) => (
                  <button
                    key={i}
                    onClick={() => e.dst_kind !== "label" && loadGraph(e.dst)}
                    className="w-full text-left text-xs px-2.5 py-1.5 rounded bg-slate-900/80 border border-slate-800 hover:border-emerald-500/60 flex items-center justify-between gap-2"
                  >
                    <span className="truncate"><span className="text-slate-400">{e.src}</span> → <strong className="text-slate-100">{e.dst}</strong></span>
                    <span className="text-[11px] font-mono text-slate-400 shrink-0">{e.type}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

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
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">Forgotten Obsessions</h3>
              <span className="text-[10px] font-mono text-slate-400">35+ plays · 2y+ untouched</span>
            </div>

            {/* Auto-Rotating Spotify Playlist Bar */}
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-2.5 space-y-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <select
                  value={forgMode}
                  onChange={e => setForgMode(e.target.value)}
                  className="bg-slate-950 border border-slate-800 rounded px-2 py-1 text-[11px] text-slate-200"
                >
                  <option value="rotating">Fresh Rotation (5 full albums)</option>
                  <option value="top">All-Time Top (5 full albums)</option>
                  <option value="deep_cut">4y+ Deep Cuts (5 full albums)</option>
                </select>
                <label className="flex items-center gap-1 text-[11px] text-slate-300 cursor-pointer">
                  <input type="checkbox" checked={clapFlow} onChange={e => setClapFlow(e.target.checked)} className="accent-indigo-500" />
                  CLAP Flow
                </label>
                <button
                  onClick={refreshForgottenSpotify}
                  disabled={forgBusy}
                  className="flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-[11px] font-medium"
                >
                  <RefreshCw className={`w-3 h-3 ${forgBusy ? "animate-spin" : ""}`} />
                  {forgUrl ? "Refresh Spotify" : "Push to Spotify"}
                </button>
              </div>
              {(forgMsg || forgUrl) && (
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="text-slate-300 truncate">{forgMsg || (lab.forgotten_playlist?.updated_at ? `Last synced ${lab.forgotten_playlist.updated_at}` : "Pinned playlist ready")}</span>
                  {forgUrl && (
                    <a href={forgUrl} target="_blank" rel="noreferrer" className="text-emerald-300 hover:text-emerald-200 font-mono flex items-center gap-0.5 shrink-0">
                      Open <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                </div>
              )}
            </div>

            <div className="max-h-60 overflow-y-auto space-y-1.5 pr-1 text-xs">
              {lab.forgotten.map(f => (
                <div key={f.key} className="p-2 rounded bg-slate-900/70 border border-slate-800 flex items-center justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="font-medium truncate">{f.artist} — {f.album}</div>
                    <div className="text-[11px] font-mono text-slate-400">Last spun {f.last_played} · {f.active_months} mos</div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {f.deezer_album_id && onPlay && (
                      <button
                        onClick={() => onPlay(f)}
                        className="p-1 rounded bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white"
                        title="Play 30s Preview"
                      >
                        <Play className="w-3 h-3" />
                      </button>
                    )}
                    <span className="font-mono text-amber-400">{f.plays}p</span>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="lg:col-span-3 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">Live Concert Wishlist</h3>
              <button
                onClick={() => setActiveOnly(v => !v)}
                className={`text-[10px] font-mono px-2 py-0.5 rounded border transition ${
                  activeOnly
                    ? "border-emerald-500/60 bg-emerald-500/15 text-emerald-300"
                    : "border-slate-700 bg-slate-900 text-slate-400"
                }`}
                title="Hide disbanded bands & deceased artists (via MusicBrainz life-span)"
              >
                {activeOnly ? "Touring Only" : "All Acts"}
              </button>
            </div>
            {(() => {
              const endedCount = lab.live_wishlist.filter(w => w.ended).length;
              const rows = activeOnly ? lab.live_wishlist.filter(w => !w.ended) : lab.live_wishlist;
              return (
                <>
                  {endedCount > 0 && (
                    <div className="text-[11px] text-slate-400">
                      {activeOnly
                        ? `Hiding ${endedCount} disbanded / deceased acts`
                        : `Showing all ${lab.live_wishlist.length} (${endedCount} ended)`}
                    </div>
                  )}
                  <div className="max-h-64 overflow-y-auto space-y-1.5 pr-1 text-xs">
                    {rows.slice(0, 35).map(w => (
                      <div key={w.artist} className={`p-2 rounded border flex items-center justify-between gap-2 ${w.ended ? "bg-slate-950/60 border-slate-800/60 opacity-65" : "bg-slate-900/70 border-slate-800"}`}>
                        <div className="min-w-0">
                          <div className="font-medium truncate flex items-center gap-1.5">
                            <span className="truncate">{w.artist}</span>
                            {w.ended && (
                              <span className="text-[9px] font-mono px-1 py-0 rounded bg-slate-800 text-slate-400 shrink-0">
                                {w.artist_type === "Person" ? "Deceased" : "Ended"}{w.end_date ? ` ${w.end_date.slice(0, 4)}` : ""}
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] font-mono text-slate-400">{w.span} · {w.albums} albums</div>
                        </div>
                        <span className="font-mono text-pink-400 shrink-0">{w.plays}p</span>
                      </div>
                    ))}
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}
    </div>
  );
}
