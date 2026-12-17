import React, { useEffect, useMemo, useRef, useState } from "react";
import { Play, ZoomIn, ZoomOut, RotateCcw, Search } from "lucide-react";

export default function SonicUniverse({ onPlay, onTriage }) {
  const [points, setPoints] = useState([]);
  const [proj, setProj] = useState("umap"); // 'umap' | 'thayer'
  const [filter, setFilter] = useState("all"); // 'all' | 'fav' | 'unheard' | 'live'
  const [selected, setSelected] = useState(null);
  const [neighbors, setNeighbors] = useState({ clap: [], scene: [], session: [] });
  const [layers, setLayers] = useState({ clap: true, scene: true, session: true });
  const [hover, setHover] = useState(null);
  const [hoverRayKey, setHoverRayKey] = useState(null);
  const [searchQ, setSearchQ] = useState("");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef({ dragging: false, sx: 0, sy: 0, px: 0, py: 0 });
  const canvasRef = useRef(null);

  useEffect(() => {
    fetch("/api/universe").then(r => r.json()).then(d => {
      const pts = d.points || [];
      setPoints(pts);
      const def = pts.find(p => p.artist.toLowerCase().includes("saddest landscape") && p.umap_x != null) || pts.find(p => p.is_fav && p.umap_x != null);
      if (def) setSelected(def);
    });
  }, []);

  useEffect(() => {
    if (!selected) { setNeighbors({ clap: [], scene: [], session: [] }); return; }
    let alive = true;
    fetch(`/api/neighbors?key=${encodeURIComponent(selected.key)}&top_k=10`)
      .then(r => r.json())
      .then(d => { if (alive) setNeighbors({ clap: d.clap || [], scene: d.scene || [], session: d.session || [] }); })
      .catch(() => {});
    return () => { alive = false; };
  }, [selected?.key]);

  const byKey = useMemo(() => {
    const m = new Map();
    points.forEach(p => m.set(p.key, p));
    return m;
  }, [points]);

  const visible = useMemo(() => points.filter(p => {
    if (proj === "umap" && (p.umap_x == null || p.umap_y == null)) return false;
    if (proj === "thayer" && (p.valence == null || p.energy == null)) return false;
    if (filter === "fav" && !p.is_fav && p.key !== selected?.key) return false;
    if (filter === "unheard" && !p.unheard && p.key !== selected?.key) return false;
    if (filter === "live" && !p.seen_live && p.key !== selected?.key) return false;
    return true;
  }), [points, proj, filter, selected?.key]);

  const searchHits = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    if (!q) return [];
    return visible.filter(p => `${p.artist} ${p.album} ${p.label || ""}`.toLowerCase().includes(q)).slice(0, 10);
  }, [searchQ, visible]);

  const bounds = useMemo(() => {
    if (proj === "thayer") return { minX: 0, maxX: 1, minY: 0, maxY: 1 };
    const xs = visible.map(p => p.umap_x), ys = visible.map(p => p.umap_y);
    return {
      minX: xs.length ? Math.min(...xs) : -5,
      maxX: xs.length ? Math.max(...xs) : 5,
      minY: ys.length ? Math.min(...ys) : -5,
      maxY: ys.length ? Math.max(...ys) : 5,
    };
  }, [visible, proj]);

  function toXY(p, w, h) {
    const pad = 34;
    const rawX = proj === "umap" ? p.umap_x : p.valence;
    const rawY = proj === "umap" ? p.umap_y : p.energy;
    const nx = (rawX - bounds.minX) / (bounds.maxX - bounds.minX || 1);
    const ny = 1 - (rawY - bounds.minY) / (bounds.maxY - bounds.minY || 1);
    const bx = pad + nx * (w - pad * 2);
    const by = pad + ny * (h - pad * 2);
    return {
      x: (bx - w / 2) * zoom + w / 2 + pan.x,
      y: (by - h / 2) * zoom + h / 2 + pan.y,
    };
  }

  const activeRays = useMemo(() => {
    const list = [];
    if (layers.clap) neighbors.clap.forEach(n => list.push(n));
    if (layers.scene) neighbors.scene.forEach(n => list.push(n));
    if (layers.session) neighbors.session.forEach(n => list.push(n));
    return list;
  }, [neighbors, layers]);

  const connectedKeys = useMemo(() => new Set(activeRays.map(r => r.key)), [activeRays]);

  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.parentElement.clientWidth || 720;
    const h = cv.parentElement.clientHeight || 540;
    if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr);
    if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr);
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#0a0e17";
    ctx.fillRect(0, 0, w, h);

    // Subtle crosshair
    ctx.strokeStyle = "#1a2234";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(w / 2 + pan.x, 0); ctx.lineTo(w / 2 + pan.x, h);
    ctx.moveTo(0, h / 2 + pan.y); ctx.lineTo(w, h / 2 + pan.y);
    ctx.stroke();

    // Draw constellation rays first (behind stars)
    const selPt = selected && byKey.get(selected.key);
    const selDrawable = selPt && (proj === "umap" ? selPt.umap_x != null : selPt.valence != null);
    if (selDrawable) {
      const orig = toXY(selPt, w, h);
      activeRays.forEach((ray, i) => {
        const tgt = byKey.get(ray.key);
        if (!tgt) return;
        if (proj === "umap" && tgt.umap_x == null) return;
        if (proj === "thayer" && tgt.valence == null) return;
        const dst = toXY(tgt, w, h);
        const isHot = hoverRayKey === ray.key || hover?.key === ray.key;

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(orig.x, orig.y);
        ctx.lineTo(dst.x, dst.y);
        if (ray.layer === "clap") {
          ctx.strokeStyle = isHot ? "#c7d2fe" : "#818cf8";
          ctx.setLineDash([]);
        } else if (ray.layer === "scene") {
          ctx.strokeStyle = isHot ? "#a7f3d0" : "#34d399";
          ctx.setLineDash([6, 4]);
        } else {
          ctx.strokeStyle = isHot ? "#fde68a" : "#fbbf24";
          ctx.setLineDash([2, 3]);
        }
        ctx.globalAlpha = isHot ? 0.98 : Math.max(0.28, 0.72 - (i % 10) * 0.04);
        ctx.lineWidth = isHot ? 2.4 : 1.35;
        ctx.stroke();
        ctx.restore();
      });
    }

    // Draw stars
    visible.forEach(p => {
      const { x, y } = toXY(p, w, h);
      if (x < -12 || x > w + 12 || y < -12 || y > h + 12) return;
      const isSel = selected?.key === p.key;
      const isHov = hover?.key === p.key || hoverRayKey === p.key;
      const isConn = connectedKeys.has(p.key);
      const dim = selected && !isSel && !isConn && !isHov;

      if (p.unheard) {
        const r = isSel ? 9 : isHov ? 7.5 : isConn ? 6 : 4;
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(Math.PI / 4);
        ctx.fillStyle = "#10b981";
        ctx.globalAlpha = dim ? 0.34 : 0.95;
        ctx.fillRect(-r / 2, -r / 2, r, r);
        if (isSel || isHov || isConn) {
          ctx.strokeStyle = isSel || isHov ? "#fff" : "#a7f3d0";
          ctx.lineWidth = isSel || isHov ? 2 : 1.2;
          ctx.strokeRect(-r / 2, -r / 2, r, r);
        }
        ctx.restore();
      } else {
        const r = isSel ? 7.5 : isHov ? 6.5 : isConn ? 5.2 : (p.is_fav ? 4.4 : 3.0);
        if (isSel) {
          ctx.beginPath();
          ctx.arc(x, y, 14, 0, Math.PI * 2);
          ctx.fillStyle = "rgba(129,140,248,0.22)";
          ctx.fill();
        }
        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fillStyle = isSel ? "#818cf8" : (p.is_fav ? "#f59e0b" : "#3b82f6");
        ctx.globalAlpha = dim ? 0.36 : 0.95;
        ctx.fill();
        if (p.seen_live || isSel || isHov || isConn) {
          ctx.strokeStyle = isSel || isHov ? "#ffffff" : (p.seen_live ? "#ec4899" : "#c7d2fe");
          ctx.lineWidth = isSel || isHov ? 2 : 1.2;
          ctx.stroke();
        }
      }
    });
    ctx.globalAlpha = 1;
  }, [visible, proj, zoom, pan, selected, hover, hoverRayKey, activeRays, connectedKeys, byKey]);

  function findHit(e) {
    const cv = canvasRef.current;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    let best = null, bestD = 12 * 12;
    for (const p of visible) {
      const xy = toXY(p, rect.width, rect.height);
      const d = (xy.x - mx) ** 2 + (xy.y - my) ** 2;
      if (d < bestD) { bestD = d; best = p; }
    }
    return best;
  }

  function jumpToStar(pt) {
    setSelected(pt);
    setSearchQ("");
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#111622] px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <button onClick={() => { setProj("umap"); setZoom(1); setPan({ x: 0, y: 0 }); }} className={`px-2.5 py-1 rounded border ${proj === "umap" ? "bg-indigo-600 border-indigo-500 text-white" : "bg-slate-900 border-slate-800 text-slate-300"}`}>
            CLAP 512-D UMAP
          </button>
          <button onClick={() => { setProj("thayer"); setZoom(1); setPan({ x: 0, y: 0 }); }} className={`px-2.5 py-1 rounded border ${proj === "thayer" ? "bg-indigo-600 border-indigo-500 text-white" : "bg-slate-900 border-slate-800 text-slate-300"}`}>
            Thayer Plane
          </button>
          <div className="relative ml-1">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
            <input
              value={searchQ}
              onChange={e => setSearchQ(e.target.value)}
              placeholder="Jump to star..."
              className="pl-7 pr-2.5 py-1 rounded bg-slate-950 border border-slate-800 text-slate-100 w-44 focus:outline-none focus:border-indigo-500"
            />
            {searchHits.length > 0 && (
              <div className="absolute left-0 top-full mt-1 w-64 max-h-60 overflow-y-auto rounded-lg border border-slate-700 bg-[#111622] shadow-xl z-30">
                {searchHits.map(h => (
                  <button key={h.key} onClick={() => jumpToStar(h)} className="w-full text-left px-2.5 py-1.5 hover:bg-slate-800 border-b border-slate-800/70 last:border-0">
                    <div className="font-medium truncate">{h.artist}</div>
                    <div className="text-[11px] text-slate-400 truncate">{h.album} ({h.year || ""})</div>
                  </button>
                ))}
              </div>
            )}
          </div>
          <span className="text-slate-700 mx-0.5">|</span>
          {[["all", "All"], ["fav", "Favs"], ["unheard", "Unheard"], ["live", "Live"]].map(([k, lbl]) => (
            <button key={k} onClick={() => setFilter(k)} className={`px-2 py-1 rounded border ${filter === k ? "bg-slate-700 border-slate-500 text-white" : "bg-slate-900 border-slate-800 text-slate-400"}`}>
              {lbl}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-slate-400 mr-1">Rays:</span>
          <button onClick={() => setLayers(l => ({ ...l, clap: !l.clap }))} className={`px-2 py-0.5 rounded border text-[11px] ${layers.clap ? "border-indigo-400 bg-indigo-500/20 text-indigo-200" : "border-slate-800 text-slate-500"}`}>— CLAP</button>
          <button onClick={() => setLayers(l => ({ ...l, scene: !l.scene }))} className={`px-2 py-0.5 rounded border text-[11px] ${layers.scene ? "border-emerald-400 bg-emerald-500/20 text-emerald-200" : "border-slate-800 text-slate-500"}`}>-- Scene</button>
          <button onClick={() => setLayers(l => ({ ...l, session: !l.session }))} className={`px-2 py-0.5 rounded border text-[11px] ${layers.session ? "border-amber-400 bg-amber-500/20 text-amber-200" : "border-slate-800 text-slate-500"}`}>·· Session</button>
          <span className="text-slate-700 mx-0.5">|</span>
          <button onClick={() => setZoom(z => Math.min(8, z * 1.3))} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600"><ZoomIn className="w-3.5 h-3.5" /></button>
          <button onClick={() => setZoom(z => Math.max(0.7, z / 1.3))} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600"><ZoomOut className="w-3.5 h-3.5" /></button>
          <button onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600"><RotateCcw className="w-3.5 h-3.5" /></button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 relative rounded-xl border border-slate-800 overflow-hidden" style={{ height: 550 }}>
          <canvas
            ref={canvasRef}
            className="w-full h-full cursor-grab active:cursor-grabbing"
            onWheel={e => { e.preventDefault(); setZoom(z => Math.max(0.7, Math.min(8, z * (e.deltaY < 0 ? 1.15 : 0.87)))); }}
            onMouseDown={e => { dragRef.current = { dragging: true, sx: e.clientX, sy: e.clientY, px: pan.x, py: pan.y }; }}
            onMouseUp={e => {
              const moved = Math.hypot(e.clientX - dragRef.current.sx, e.clientY - dragRef.current.sy);
              dragRef.current.dragging = false;
              if (moved < 5) { const h = findHit(e); if (h) setSelected(h); }
            }}
            onMouseMove={e => {
              if (dragRef.current.dragging) {
                setPan({ x: dragRef.current.px + (e.clientX - dragRef.current.sx), y: dragRef.current.py + (e.clientY - dragRef.current.sy) });
              } else {
                setHover(findHit(e));
              }
            }}
            onMouseLeave={() => { dragRef.current.dragging = false; setHover(null); }}
          />
          {hover && (
            <div className="pointer-events-none absolute top-3 left-3 px-3 py-2 rounded-lg bg-[#111622]/95 border border-slate-700 text-xs max-w-xs">
              <div className="font-semibold">{hover.artist} — {hover.album}</div>
              <div className="text-slate-400 font-mono">{hover.year || ""} · {hover.unheard ? "UNHEARD" : `${hover.plays} plays`}{hover.seen_live ? " · Seen Live" : ""}</div>
            </div>
          )}
        </div>

        <div className="lg:col-span-4 rounded-xl border border-slate-800 bg-[#111622] p-3.5 flex flex-col overflow-hidden" style={{ height: 550 }}>
          {selected ? (
            <>
              <div className="flex gap-3 pb-3 border-b border-slate-800 shrink-0">
                {selected.cover_url ? (
                  <img src={selected.cover_url} alt="" className="w-16 h-16 rounded-lg object-cover border border-slate-800 shrink-0" />
                ) : (
                  <div className="w-16 h-16 rounded-lg bg-slate-900 border border-slate-800 shrink-0" />
                )}
                <div className="min-w-0 flex-1">
                  <div className="text-[11px] font-mono text-indigo-400">{selected.unheard ? "UNHEARD (0 PLAYS)" : selected.is_fav ? "MUSICDB FAVORITE" : "MUSICDB / HEARD"}</div>
                  <div className="text-sm font-semibold truncate">{selected.artist}</div>
                  <div className="text-xs text-slate-300 truncate">{selected.album} ({selected.year || ""})</div>
                  <div className="flex flex-wrap gap-1.5 mt-2">
                    {selected.deezer_album_id && (
                      <button onClick={() => onPlay(selected)} className="flex items-center gap-1 text-[11px] px-2 py-0.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white font-medium">
                        <Play className="w-3 h-3" /> Preview
                      </button>
                    )}
                    {selected.unheard && (
                      <button onClick={() => onTriage(selected.key, "queued", selected.artist, selected.album)} className="text-[11px] px-2 py-0.5 rounded border border-emerald-500/60 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20">
                        + Crate
                      </button>
                    )}
                  </div>
                </div>
              </div>

              <div className="py-2 text-xs font-medium text-slate-300 flex items-center justify-between shrink-0">
                <span>Constellation Connections ({activeRays.length})</span>
                <span className="text-[11px] text-slate-500">Click to hop</span>
              </div>

              <div className="flex-1 min-h-0 overflow-y-auto space-y-1.5 pr-1">
                {activeRays.length === 0 ? (
                  <div className="text-xs text-slate-500 py-8 text-center">No connections on active ray layers for this star.</div>
                ) : activeRays.map((ray, idx) => {
                  const badgeCls = ray.layer === "clap"
                    ? "bg-indigo-500/15 text-indigo-300 border-indigo-500/30"
                    : ray.layer === "scene"
                    ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                    : "bg-amber-500/15 text-amber-300 border-amber-500/30";
                  const pt = byKey.get(ray.key);
                  return (
                    <div
                      key={`${ray.layer}-${ray.key}-${idx}`}
                      onMouseEnter={() => setHoverRayKey(ray.key)}
                      onMouseLeave={() => setHoverRayKey(null)}
                      onClick={() => pt && setSelected(pt)}
                      className="p-2 rounded-lg border border-slate-800/90 bg-slate-900/70 hover:border-indigo-500/70 cursor-pointer flex items-center justify-between gap-2 transition"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium truncate">
                          {ray.artist} <span className="text-slate-400 font-normal">— {ray.album}</span>
                        </div>
                        <div className="flex items-center gap-1.5 mt-0.5 text-[11px]">
                          <span className={`px-1.5 py-0 rounded border font-mono ${badgeCls}`}>{ray.reason}</span>
                          {ray.unheard && <span className="text-emerald-400 font-mono">UNHEARD</span>}
                        </div>
                      </div>
                      {pt?.deezer_album_id && (
                        <button
                          onClick={e => { e.stopPropagation(); onPlay(pt); }}
                          className="p-1.5 rounded bg-slate-800 hover:bg-indigo-600 text-slate-300 hover:text-white shrink-0"
                          title="Play 30s Preview"
                        >
                          <Play className="w-3 h-3" />
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </>
          ) : (
            <div className="text-xs text-slate-400 py-16 text-center">Click any star to reveal its constellation connections.</div>
          )}
        </div>
      </div>
    </div>
  );
}
