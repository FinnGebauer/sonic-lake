import React, { useEffect, useMemo, useRef, useState } from "react";
import { GitBranch, Search, Play, RefreshCw, ExternalLink, Compass, Plus, Expand, Sliders, MapPin, Ticket } from "lucide-react";

const LENS_META = {
  producer: { label: "Studio Producers", color: "#22d3ee", badge: "border-cyan-400/60 bg-cyan-500/15 text-cyan-200" },
  member: { label: "Band Members", color: "#c084fc", badge: "border-purple-400/60 bg-purple-500/15 text-purple-200" },
  label: { label: "Indie Labels", color: "#34d399", badge: "border-emerald-400/60 bg-emerald-500/15 text-emerald-200" },
  session: { label: "12y Session Flow", color: "#fbbf24", badge: "border-amber-400/60 bg-amber-500/15 text-amber-200" },
  peer: { label: "Scene Peers", color: "#60a5fa", badge: "border-blue-400/60 bg-blue-500/15 text-blue-200" },
};

function drawHexagon(ctx, x, y, r) {
  ctx.beginPath();
  for (let i = 0; i < 6; i++) {
    const a = (Math.PI / 3) * i - Math.PI / 6;
    const px = x + r * Math.cos(a);
    const py = y + r * Math.sin(a);
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }
  ctx.closePath();
}

function ForceGraphCanvas({ graph, lenses, activeNodeNorm, onSelectNode, onExpandNode }) {
  const cvRef = useRef(null);
  const nodesRef = useRef([]);
  const edgesRef = useRef([]);
  const hoverRef = useRef(null);

  useEffect(() => {
    if (!graph) return;
    const centerNorm = graph.artist_norm;
    const centerName = graph.center?.name || centerNorm;
    const centerKind = graph.center?.kind || "artist";

    const nodeMap = new Map();
    const links = [];

    nodeMap.set(centerNorm, {
      id: centerNorm,
      label: centerName,
      kind: centerKind === "producer" ? "center_producer" : "center",
      isUnheard: Boolean(graph.center?.is_unheard),
      plays: graph.center?.plays || 0,
      reason: centerKind === "producer" ? "Studio Producer / Engineer Hub" : "Center Artist",
      x: 0,
      y: 0,
      vx: 0,
      vy: 0,
      r: 15,
      fixed: true,
    });

    const filteredEdges = (graph.edges || []).filter(e => lenses[e.lens]);
    const filteredSession = lenses.session ? (graph.session_neighbors || []) : [];
    const total = Math.max(1, filteredEdges.length + filteredSession.length);
    let idx = 0;

    filteredEdges.slice(0, 34).forEach(e => {
      const id = e.dst_norm;
      if (!id || id === centerNorm) return;
      if (!nodeMap.has(id)) {
        const angle = (idx / total) * Math.PI * 2;
        const dist = e.lens === "producer" ? 115 : e.lens === "member" ? 120 : e.lens === "label" ? 135 : 155;
        idx++;
        nodeMap.set(id, {
          id,
          label: e.dst,
          kind: e.lens,
          dstKind: e.dst_kind,
          isUnheard: Boolean(e.dst_is_unheard),
          plays: e.dst_plays || 0,
          reason: e.type.replace(/_/g, " "),
          x: Math.cos(angle) * dist + (Math.random() - 0.5) * 14,
          y: Math.sin(angle) * dist + (Math.random() - 0.5) * 14,
          vx: 0,
          vy: 0,
          r: e.dst_is_unheard ? 10 : e.lens === "producer" ? 11 : e.lens === "member" ? 9 : 7.5,
          fixed: false,
        });
      }
      links.push({
        src: centerNorm,
        dst: id,
        lens: e.lens,
        w: e.weight || 1.5,
      });
    });

    filteredSession.slice(0, 9).forEach(n => {
      const id = n.artist_norm;
      if (!id || id === centerNorm) return;
      if (!nodeMap.has(id)) {
        const angle = (idx / total) * Math.PI * 2 + 0.25;
        idx++;
        nodeMap.set(id, {
          id,
          label: n.artist,
          kind: "session",
          dstKind: "artist",
          isUnheard: n.plays === 0,
          plays: n.plays || 0,
          reason: `12y Session Flow (${(n.cosine * 100).toFixed(0)}%)`,
          x: Math.cos(angle) * 140,
          y: Math.sin(angle) * 140,
          vx: 0,
          vy: 0,
          r: 8.5,
          fixed: false,
        });
      }
      links.push({
        src: centerNorm,
        dst: id,
        lens: "session",
        w: n.cosine * 3,
      });
    });

    nodesRef.current = Array.from(nodeMap.values());
    edgesRef.current = links;

    let rafId = 0;
    let tick = 0;

    function draw() {
      const cv = cvRef.current;
      if (!cv) return;
      const dpr = window.devicePixelRatio || 1;
      const w = cv.parentElement.clientWidth || 720;
      const h = cv.parentElement.clientHeight || 420;
      if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr);
      if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr);
      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Deep space backdrop
      const bg = ctx.createRadialGradient(w / 2, h / 2, 10, w / 2, h / 2, Math.max(w, h) * 0.7);
      bg.addColorStop(0, "#0e1526");
      bg.addColorStop(1, "#060912");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, w, h);

      const cx = w / 2, cy = h / 2;
      const nodes = nodesRef.current;
      const byId = new Map(nodes.map(n => [n.id, n]));

      // Edges
      edgesRef.current.forEach(l => {
        const a = byId.get(l.src), b = byId.get(l.dst);
        if (!a || !b) return;
        const hot = hoverRef.current === b.id || activeNodeNorm === b.id;
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(cx + a.x, cy + a.y);
        ctx.lineTo(cx + b.x, cy + b.y);
        ctx.strokeStyle = LENS_META[l.lens]?.color || "#60a5fa";
        if (l.lens === "session") ctx.setLineDash([4, 3]);
        else if (l.lens === "label") ctx.setLineDash([2, 3]);
        ctx.globalAlpha = hot ? 0.95 : 0.32;
        ctx.lineWidth = hot ? 2.2 : 1.15;
        ctx.stroke();
        ctx.restore();
      });

      // Nodes
      nodes.forEach(n => {
        const x = cx + n.x, y = cy + n.y;
        const isHov = hoverRef.current === n.id;
        const isAct = activeNodeNorm === n.id;
        const isCenter = n.kind === "center" || n.kind === "center_producer";

        // Soft halo for center, active, or unheard discovery nodes
        if (isCenter || isAct || n.isUnheard) {
          const haloRgb = isCenter
            ? (n.kind === "center_producer" ? "34,211,238" : "129,140,248")
            : n.isUnheard
            ? "16,185,129"
            : "129,140,248";
          const gr = n.r * (isCenter ? 2.6 : 2.5);
          const g = ctx.createRadialGradient(x, y, 0, x, y, gr);
          g.addColorStop(0, `rgba(${haloRgb},${isAct || isCenter ? 0.48 : 0.32})`);
          g.addColorStop(1, `rgba(${haloRgb},0)`);
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(x, y, gr, 0, Math.PI * 2);
          ctx.fill();
        }

        ctx.save();
        if (n.kind === "producer" || n.kind === "center_producer") {
          drawHexagon(ctx, x, y, n.r);
          ctx.fillStyle = n.kind === "center_producer" ? "#06b6d4" : "#22d3ee";
          ctx.fill();
          ctx.strokeStyle = isHov || isAct || isCenter ? "#ffffff" : "#cffafe";
          ctx.lineWidth = isHov || isAct || isCenter ? 2 : 1;
          ctx.stroke();
        } else if (n.isUnheard && !isCenter) {
          // Glowing Emerald Diamond for Unheard Discovery Artists!
          ctx.translate(x, y);
          ctx.rotate(Math.PI / 4);
          const s = n.r * 1.45;
          ctx.fillStyle = "#10b981";
          ctx.fillRect(-s / 2, -s / 2, s, s);
          ctx.strokeStyle = isHov || isAct ? "#ffffff" : "#a7f3d0";
          ctx.lineWidth = isHov || isAct ? 2 : 1.2;
          ctx.strokeRect(-s / 2, -s / 2, s, s);
        } else {
          ctx.beginPath();
          ctx.arc(x, y, n.r, 0, Math.PI * 2);
          ctx.fillStyle = isCenter ? "#6366f1" : (LENS_META[n.kind]?.color || "#60a5fa");
          ctx.fill();
          if (isCenter || isHov || isAct) {
            ctx.strokeStyle = "#ffffff";
            ctx.lineWidth = isAct || isCenter ? 2 : 1.5;
            ctx.stroke();
          }
        }
        ctx.restore();

        // Crisp readable label
        ctx.font = isCenter || isHov || isAct ? "600 11px ui-sans-serif, system-ui, sans-serif" : "10px ui-sans-serif, system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillStyle = isCenter || isHov || isAct ? "#f8fafc" : n.isUnheard ? "#a7f3d0" : "#cbd5e1";
        ctx.fillText(n.label, x, y + n.r + 12);
      });
    }

    function step() {
      const nodes = nodesRef.current;
      const byId = new Map(nodes.map(n => [n.id, n]));
      for (let i = 0; i < nodes.length; i++) {
        const a = nodes[i];
        if (a.fixed) continue;
        for (let j = 0; j < nodes.length; j++) {
          if (i === j) continue;
          const b = nodes[j];
          const dx = a.x - b.x, dy = a.y - b.y;
          const d2 = dx * dx + dy * dy + 28;
          const f = 1450 / d2;
          a.vx += (dx / Math.sqrt(d2)) * f;
          a.vy += (dy / Math.sqrt(d2)) * f;
        }
      }
      edgesRef.current.forEach(l => {
        const a = byId.get(l.src), b = byId.get(l.dst);
        if (!a || !b || b.fixed) return;
        const target = l.lens === "producer" ? 112 : l.lens === "member" ? 120 : l.lens === "label" ? 132 : 148;
        const dx = b.x - a.x, dy = b.y - a.y;
        const d = Math.hypot(dx, dy) || 1;
        const force = (d - target) * 0.045;
        b.vx -= (dx / d) * force;
        b.vy -= (dy / d) * force;
      });
      const maxX = ((cvRef.current?.parentElement?.clientWidth || 720) / 2) - 56;
      const maxY = ((cvRef.current?.parentElement?.clientHeight || 420) / 2) - 34;
      nodes.forEach(n => {
        if (n.fixed) return;
        n.vx *= 0.80;
        n.vy *= 0.80;
        n.x = Math.max(-maxX, Math.min(maxX, n.x + n.vx));
        n.y = Math.max(-maxY, Math.min(maxY, n.y + n.vy));
      });
      draw();
      tick++;
      if (tick < 110) rafId = requestAnimationFrame(step);
    }

    const cvEl = cvRef.current;
    const onRedraw = () => draw();
    if (cvEl) cvEl.addEventListener("redraw", onRedraw);
    rafId = requestAnimationFrame(step);
    return () => {
      cancelAnimationFrame(rafId);
      if (cvEl) cvEl.removeEventListener("redraw", onRedraw);
    };
  }, [graph, lenses, activeNodeNorm]);

  function findNode(e) {
    const cv = cvRef.current;
    const r = cv.getBoundingClientRect();
    const mx = e.clientX - r.left - r.width / 2;
    const my = e.clientY - r.top - r.height / 2;
    for (const n of nodesRef.current) {
      if (Math.hypot(n.x - mx, n.y - my) <= n.r + 7) return n;
    }
    return null;
  }

  return (
    <div className="relative rounded-xl border border-slate-800 overflow-hidden" style={{ height: 430 }}>
      <canvas
        ref={cvRef}
        className="w-full h-full cursor-pointer"
        onMouseMove={e => {
          const hit = findNode(e);
          const next = hit ? hit.id : null;
          if (hoverRef.current !== next) {
            hoverRef.current = next;
            if (cvRef.current) cvRef.current.dispatchEvent(new Event("redraw"));
          }
        }}
        onClick={e => {
          const hit = findNode(e);
          if (hit) onSelectNode(hit.id, hit.reason);
        }}
        onDoubleClick={e => {
          const hit = findNode(e);
          if (hit && hit.kind !== "center" && hit.kind !== "center_producer" && hit.dstKind !== "label") {
            onExpandNode(hit.label);
          }
        }}
      />
      <div className="pointer-events-none absolute bottom-2.5 left-3 flex flex-wrap gap-2.5 text-[10px] font-mono text-slate-400 bg-[#070b14]/88 backdrop-blur px-2.5 py-1 rounded border border-slate-800">
        <span className="text-emerald-300">◆ Unheard Discovery</span>
        <span className="text-cyan-300">⬡ Studio Producer</span>
        <span className="text-purple-300">● Member</span>
        <span className="text-amber-300">● 12y Flow</span>
        <span className="text-slate-300">· Click to audition · Double-click to expand</span>
      </div>
    </div>
  );
}

export default function SceneLab({ onPlay, onTriage, onOpenInGalaxy }) {
  const [lab, setLab] = useState(null);
  const [artistQuery, setArtistQuery] = useState("Foxing");
  const [graph, setGraph] = useState(null);
  const [selectedNodeNorm, setSelectedNodeNorm] = useState(null);
  const [selectedReason, setSelectedReason] = useState("");
  const [queuedLocal, setQueuedLocal] = useState(() => new Set());
  const [lenses, setLenses] = useState({
    producer: true,
    member: true,
    label: true,
    session: true,
    peer: true,
  });

  const [activeOnly, setActiveOnly] = useState(true);
  const [forgMode, setForgMode] = useState("top");
  const [clapFlow, setClapFlow] = useState(true);
  const [forgBusy, setForgBusy] = useState(false);
  const [forgMsg, setForgMsg] = useState("");
  const [forgUrl, setForgUrl] = useState(null);

  // Copenhagen Live Tour Alerting
  const [cphData, setCphData] = useState(null);
  const [cphMode, setCphMode] = useState("matched"); // 'matched' | 'all'
  const [cphVenue, setCphVenue] = useState("");
  const [cphRefreshing, setCphRefreshing] = useState(false);

  async function loadCphTours(includeAll = false) {
    const qs = new URLSearchParams({ include_all: String(includeAll) });
    const d = await fetch(`/api/copenhagen-tours?${qs}`).then(r => r.json());
    setCphData(d);
  }

  async function refreshCphTours() {
    setCphRefreshing(true);
    try {
      await fetch("/api/copenhagen-tours/refresh", { method: "POST" });
      await loadCphTours(cphMode === "all");
    } finally {
      setCphRefreshing(false);
    }
  }

  useEffect(() => {
    fetch("/api/listening-lab").then(r => r.json()).then(d => {
      setLab(d);
      if (d?.forgotten_playlist?.url) setForgUrl(d.forgotten_playlist.url);
    });
    loadGraph("Foxing");
    loadCphTours(false);
  }, []);

  useEffect(() => {
    if (cphMode === "all" && cphData && !(cphData.all_events?.length)) {
      loadCphTours(true);
    }
  }, [cphMode]);

  async function loadGraph(name) {
    setArtistQuery(name);
    const res = await fetch(`/api/scene-graph?artist=${encodeURIComponent(name)}`).then(r => r.json());
    setGraph(res);
    // Default drawer selection: first unheard discovery neighbor if one exists, otherwise center!
    const firstUnheard = (res.edges || []).find(e => e.dst_is_unheard && (res.nodes_meta?.[e.dst_norm]?.albums?.length > 0));
    if (firstUnheard) {
      setSelectedNodeNorm(firstUnheard.dst_norm);
      setSelectedReason(firstUnheard.type.replace(/_/g, " "));
    } else {
      setSelectedNodeNorm(res.artist_norm);
      setSelectedReason(res.center?.kind === "producer" ? "Studio Producer / Engineer" : "Center Artist");
    }
  }

  const lensCounts = useMemo(() => {
    const c = { producer: 0, member: 0, label: 0, peer: 0, session: graph?.session_neighbors?.length || 0 };
    (graph?.edges || []).forEach(e => {
      if (c[e.lens] != null) c[e.lens]++;
    });
    return c;
  }, [graph]);

  const activeMeta = graph?.nodes_meta?.[selectedNodeNorm] || graph?.center || null;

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

  return (
    <div className="space-y-4">
      {/* Playable Scenealogy Studio */}
      <div className="rounded-xl border border-slate-800 bg-[#0d1220] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <GitBranch className="w-4 h-4 text-indigo-400" /> Playable Scenealogy &amp; Studio Producer Web
            </h2>
            <p className="text-xs text-slate-400">
              Explore studio producers, band members, indie labels, and 12-year session flow — click any node to audition albums or expand its web.
            </p>
          </div>
          <form onSubmit={e => { e.preventDefault(); loadGraph(artistQuery); }} className="flex items-center gap-1.5">
            <input
              value={artistQuery}
              onChange={e => setArtistQuery(e.target.value)}
              className="text-xs px-2.5 py-1.5 rounded bg-slate-950 border border-slate-800 text-slate-100 w-52 focus:outline-none focus:border-indigo-500"
              placeholder="Artist or studio producer..."
            />
            <button type="submit" className="text-xs px-3 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white flex items-center gap-1">
              <Search className="w-3.5 h-3.5" /> Explore
            </button>
          </form>
        </div>

        {/* DNA Lens Toggles + Top Studio Producer Quick-Jump Pills */}
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-slate-400 flex items-center gap-1 mr-0.5"><Sliders className="w-3 h-3" /> DNA Lenses:</span>
            {Object.entries(LENS_META).map(([k, m]) => (
              <button
                key={k}
                onClick={() => setLenses(prev => ({ ...prev, [k]: !prev[k] }))}
                className={`px-2 py-0.5 rounded border transition ${
                  lenses[k] ? m.badge : "border-slate-800 bg-slate-950 text-slate-500"
                }`}
              >
                {m.label} ({lensCounts[k] || 0})
              </button>
            ))}
          </div>
        </div>

        {graph?.top_producers?.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-cyan-300/90 font-mono">Studio Hubs:</span>
            {graph.top_producers.slice(0, 9).map(p => (
              <button
                key={p.norm}
                onClick={() => loadGraph(p.name)}
                className={`px-2 py-0.5 rounded-full border transition ${
                  graph.artist_norm === p.norm
                    ? "border-cyan-400 bg-cyan-500/20 text-cyan-100"
                    : "border-slate-800 bg-slate-900/90 text-slate-300 hover:border-cyan-500/60"
                }`}
              >
                {p.name} <span className="text-slate-500">({p.artist_count})</span>
              </button>
            ))}
          </div>
        )}

        {/* 2-Column Interactive Force Graph + Playable Node Drawer */}
        {graph && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-8">
              <ForceGraphCanvas
                graph={graph}
                lenses={lenses}
                activeNodeNorm={selectedNodeNorm}
                onSelectNode={(norm, reason) => {
                  setSelectedNodeNorm(norm);
                  setSelectedReason(reason || "");
                }}
                onExpandNode={loadGraph}
              />
            </div>

            <div className="lg:col-span-4 rounded-xl border border-slate-800 bg-[#111622] p-3.5 flex flex-col overflow-hidden" style={{ height: 430 }}>
              {activeMeta ? (
                <>
                  <div className="pb-3 border-b border-slate-800 space-y-2 shrink-0">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 text-[10px] font-mono">
                          {activeMeta.kind === "producer" ? (
                            <span className="text-cyan-300">STUDIO PRODUCER / ENGINEER</span>
                          ) : activeMeta.kind === "label" ? (
                            <span className="text-emerald-300">INDIE LABEL</span>
                          ) : activeMeta.is_unheard ? (
                            <span className="text-emerald-400">UNHEARD DISCOVERY (0 PLAYS)</span>
                          ) : (
                            <span className="text-indigo-300">{activeMeta.plays.toLocaleString()} PLAYS{activeMeta.seen_live ? " · SEEN LIVE" : ""}</span>
                          )}
                        </div>
                        <div className="text-sm font-semibold truncate text-slate-100 mt-0.5">{activeMeta.name}</div>
                        {selectedReason && (
                          <div className="text-[11px] text-slate-400 truncate">Link: {selectedReason}</div>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {activeMeta.norm !== graph.artist_norm && activeMeta.kind !== "label" && (
                        <button
                          onClick={() => loadGraph(activeMeta.name)}
                          className="flex items-center gap-1 text-[11px] px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 text-white font-medium"
                        >
                          <Expand className="w-3 h-3" /> Expand Web
                        </button>
                      )}
                      {activeMeta.kind === "artist" && onOpenInGalaxy && (
                        <button
                          onClick={() => onOpenInGalaxy(activeMeta.name)}
                          className="flex items-center gap-1 text-[11px] px-2.5 py-1 rounded border border-indigo-500/50 bg-indigo-500/10 text-indigo-200 hover:bg-indigo-500/20"
                        >
                          <Compass className="w-3 h-3" /> Warp to Galaxy
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="py-2 text-xs font-medium text-slate-300 flex items-center justify-between shrink-0">
                    <span>
                      {activeMeta.kind === "producer" ? "Albums Produced / Engineered" : "Audition Albums"} ({activeMeta.albums?.length || 0})
                    </span>
                    <span className="text-[10px] font-mono text-slate-500">Unheard first</span>
                  </div>

                  <div className="flex-1 min-h-0 overflow-y-auto space-y-2 pr-1">
                    {!activeMeta.albums?.length ? (
                      <div className="text-xs text-slate-500 py-10 text-center">
                        No cached catalog albums for this node yet — click <strong>Expand Web</strong> to trace its neighbors.
                      </div>
                    ) : activeMeta.albums.map(alb => (
                      <div key={alb.key} className="p-2 rounded-lg border border-slate-800/90 bg-slate-900/75 flex items-center gap-2.5">
                        {alb.cover_url ? (
                          <img src={alb.cover_url} alt="" className="w-11 h-11 rounded object-cover border border-slate-800 shrink-0" />
                        ) : (
                          <div className="w-11 h-11 rounded bg-slate-950 border border-slate-800 shrink-0" />
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium truncate text-slate-100">{alb.album}</div>
                          <div className="text-[11px] text-slate-400 truncate">
                            {activeMeta.kind === "producer" ? `${alb.artist} · ` : ""}{alb.year || ""}{alb.unheard ? " · " : ` · ${alb.plays}p`}
                            {alb.unheard && <span className="text-emerald-400 font-mono">UNHEARD</span>}
                          </div>
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          {alb.deezer_album_id && onPlay && (
                            <button
                              onClick={() => onPlay(alb)}
                              className="p-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white"
                              title="Play 30s Preview"
                            >
                              <Play className="w-3 h-3" />
                            </button>
                          )}
                          {onTriage && (
                            <button
                              onClick={() => {
                                const isQ = alb.triage_status === "queued" || queuedLocal.has(alb.key);
                                onTriage(alb.key, isQ ? "clear" : "queued", alb.artist, alb.album);
                                setQueuedLocal(prev => {
                                  const next = new Set(prev);
                                  if (isQ) next.delete(alb.key);
                                  else next.add(alb.key);
                                  return next;
                                });
                              }}
                              className={`p-1.5 rounded border transition ${
                                alb.triage_status === "queued" || queuedLocal.has(alb.key)
                                  ? "border-emerald-400 bg-emerald-600/30 text-emerald-200"
                                  : "border-emerald-500/60 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20"
                              }`}
                              title="Add to Spotify Crate / Need to Listen"
                            >
                              <Plus className="w-3 h-3" />
                            </button>
                          )}
                          <a
                            href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${alb.artist} ${alb.album}`)}&searchtype=l`}
                            target="_blank"
                            rel="noreferrer"
                            className="px-1.5 py-1 rounded border border-slate-800 text-[10px] font-mono text-slate-400 hover:text-sky-300 hover:border-sky-500/50"
                            title="Look up on RateYourMusic"
                          >
                            RYM
                          </a>
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              ) : (
                <div className="text-xs text-slate-500 py-16 text-center">Click any node on the graph to audition its records.</div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Upcoming Shows in Copenhagen (Live Tour Alerting) */}
      {cphData && (
        <div className="rounded-xl border border-pink-500/25 bg-[#111622] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold flex items-center gap-2">
                <MapPin className="w-4 h-4 text-pink-400" /> Upcoming Shows in Copenhagen
                <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-pink-500/15 text-pink-300 border border-pink-500/30">
                  {cphData.matched_count} taste matches · {cphData.wishlist_count} never seen live
                </span>
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Live scan across VEGA, Loppen, Stengade, ALICE cph, Rust, Pumpehuset &amp; Hotel Cecil ({cphData.all_count} upcoming bills) matched against your wishlist, favorites &amp; Crate recs.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <div className="flex items-center rounded-md border border-slate-800 bg-slate-950 p-0.5">
                <button
                  onClick={() => setCphMode("matched")}
                  className={`px-2.5 py-1 rounded text-[11px] font-medium transition ${
                    cphMode === "matched" ? "bg-pink-600 text-white" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  My Taste ({cphData.matched_count})
                </button>
                <button
                  onClick={() => setCphMode("all")}
                  className={`px-2.5 py-1 rounded text-[11px] font-medium transition ${
                    cphMode === "all" ? "bg-slate-700 text-white" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  All CPH ({cphData.all_count})
                </button>
              </div>
              <button
                onClick={refreshCphTours}
                disabled={cphRefreshing}
                className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-pink-500/40 bg-pink-500/10 hover:bg-pink-500/20 disabled:opacity-50 text-pink-200 text-[11px] font-medium transition"
              >
                <RefreshCw className={`w-3 h-3 ${cphRefreshing ? "animate-spin" : ""}`} />
                {cphRefreshing ? "Scanning..." : "Refresh Venues"}
              </button>
            </div>
          </div>

          {cphData.venues?.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <button
                onClick={() => setCphVenue("")}
                className={`px-2 py-0.5 rounded-full border transition ${
                  !cphVenue ? "bg-pink-600 border-pink-400 text-white" : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-700"
                }`}
              >
                All Venues
              </button>
              {cphData.venues.map(v => (
                <button
                  key={v.name}
                  onClick={() => setCphVenue(cphVenue === v.name ? "" : v.name)}
                  className={`px-2 py-0.5 rounded-full border transition ${
                    cphVenue === v.name
                      ? "bg-pink-600 border-pink-400 text-white"
                      : "bg-slate-900 border-slate-800 text-slate-300 hover:border-pink-500/50"
                  }`}
                >
                  {v.name} <span className="opacity-60">({v.count})</span>
                </button>
              ))}
            </div>
          )}

          {(() => {
            const rawList = cphMode === "matched" ? (cphData.matches || []) : (cphData.all_events || []);
            const rows = cphVenue
              ? rawList.filter(r => r.venue_group === cphVenue || r.venue === cphVenue)
              : rawList;
            if (!rows.length) {
              return <div className="py-8 text-center text-xs text-slate-500">No upcoming shows match this venue filter.</div>;
            }
            return (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5 max-h-[380px] overflow-y-auto pr-1">
                {rows.map((ev, idx) => {
                  const tierBadge =
                    ev.match_tier === "wishlist"
                      ? { label: `NEVER SEEN LIVE · ${ev.plays}p`, cls: "bg-pink-500/15 text-pink-300 border-pink-500/40" }
                      : ev.match_tier === "favorite"
                        ? { label: `FAVORITE · ${ev.plays}p`, cls: "bg-amber-500/15 text-amber-300 border-amber-500/40" }
                        : ev.match_tier === "unheard_rec"
                          ? { label: "UNHEARD CRATE REC", cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40" }
                          : ev.match_tier === "heard"
                            ? { label: `HEARD · ${ev.plays}p`, cls: "bg-indigo-500/15 text-indigo-300 border-indigo-500/40" }
                            : null;
                  return (
                    <div key={`${ev.venue}-${ev.event_date}-${ev.title}-${idx}`} className="p-2.5 rounded-lg bg-slate-900/75 border border-slate-800 hover:border-slate-700 flex flex-col justify-between gap-2 text-xs">
                      <div className="space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-[11px] text-cyan-300">{ev.event_date || "TBA"}</span>
                          <span className="font-mono text-[10px] px-1.5 py-0 rounded bg-slate-800 text-slate-200 border border-slate-700 truncate max-w-[130px]">
                            {ev.venue}
                          </span>
                        </div>
                        <div className="font-semibold text-slate-100 truncate" title={ev.title}>
                          {ev.matched_artist || ev.title}
                        </div>
                        {ev.matched_artist && ev.title.toLowerCase() !== ev.matched_artist.toLowerCase() && (
                          <div className="text-[11px] text-slate-400 truncate" title={ev.title}>{ev.title}</div>
                        )}
                        {!ev.matched_artist && ev.subtitle && (
                          <div className="text-[11px] text-slate-400 truncate">{ev.subtitle}</div>
                        )}
                        {tierBadge && (
                          <span className={`inline-block text-[10px] font-mono px-1.5 py-0 rounded border ${tierBadge.cls}`}>
                            {tierBadge.label}
                          </span>
                        )}
                      </div>
                      <div className="flex items-center justify-between gap-1.5 pt-1.5 border-t border-slate-800/70 text-[11px]">
                        <a
                          href={ev.ticket_url || ev.event_url}
                          target="_blank"
                          rel="noreferrer"
                          className="flex items-center gap-1 text-pink-300 hover:text-pink-200 font-medium"
                        >
                          <Ticket className="w-3 h-3" /> Show / Tickets <ExternalLink className="w-2.5 h-2.5" />
                        </a>
                        {ev.matched_artist && (
                          <button
                            onClick={() => loadGraph(ev.matched_artist)}
                            className="text-[10px] font-mono px-1.5 py-0.5 rounded border border-slate-800 text-slate-400 hover:text-indigo-300 hover:border-indigo-500/50"
                            title="Explore artist in Scenealogy above"
                          >
                            Scene ↑
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            );
          })()}
        </div>
      )}

      {/* 12-Year Listening Lab Row */}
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

            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-2.5 space-y-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <select
                  value={forgMode}
                  onChange={e => setForgMode(e.target.value)}
                  className="bg-slate-950 border border-slate-800 rounded px-2 py-1 text-[11px] text-slate-200"
                >
                  <option value="top">Top Ranked (10 full albums)</option>
                  <option value="rotating">Weighted Shuffle (10 full albums)</option>
                  <option value="deep_cut">4y+ Deep Cuts (10 full albums)</option>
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
