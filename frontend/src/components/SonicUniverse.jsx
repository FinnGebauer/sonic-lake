import React, { useEffect, useRef, useState } from "react";
import { Play, ZoomIn, ZoomOut, RotateCcw } from "lucide-react";

export default function SonicUniverse({ onPlay, onTriage }) {
  const [points, setPoints] = useState([]);
  const [proj, setProj] = useState("umap"); // 'umap' | 'thayer'
  const [filter, setFilter] = useState("all"); // 'all' | 'fav' | 'unheard' | 'live'
  const [selected, setSelected] = useState(null);
  const [hover, setHover] = useState(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef({ dragging: false, sx: 0, sy: 0, px: 0, py: 0 });
  const canvasRef = useRef(null);

  useEffect(() => {
    fetch("/api/universe").then(r => r.json()).then(d => setPoints(d.points || []));
  }, []);

  const visible = points.filter(p => {
    if (proj === "umap" && (p.umap_x == null || p.umap_y == null)) return false;
    if (proj === "thayer" && (p.valence == null || p.energy == null)) return false;
    if (filter === "fav" && !p.is_fav) return false;
    if (filter === "unheard" && !p.unheard) return false;
    if (filter === "live" && !p.seen_live) return false;
    return true;
  });

  const bounds = (() => {
    if (proj === "thayer") return { minX: 0, maxX: 1, minY: 0, maxY: 1 };
    const xs = visible.map(p => p.umap_x), ys = visible.map(p => p.umap_y);
    return {
      minX: xs.length ? Math.min(...xs) : -5,
      maxX: xs.length ? Math.max(...xs) : 5,
      minY: ys.length ? Math.min(...ys) : -5,
      maxY: ys.length ? Math.max(...ys) : 5,
    };
  })();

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

  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.parentElement.clientWidth || 720;
    const h = cv.parentElement.clientHeight || 520;
    if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr);
    if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr);
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#0d111a";
    ctx.fillRect(0, 0, w, h);

    // Subtle center grid
    ctx.strokeStyle = "#1e2638";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(w / 2 + pan.x, 0); ctx.lineTo(w / 2 + pan.x, h);
    ctx.moveTo(0, h / 2 + pan.y); ctx.lineTo(w, h / 2 + pan.y);
    ctx.stroke();

    visible.forEach(p => {
      const { x, y } = toXY(p, w, h);
      if (x < -10 || x > w + 10 || y < -10 || y > h + 10) return;
      const isSel = selected?.key === p.key;
      const isHov = hover?.key === p.key;

      if (p.unheard) {
        const r = isSel || isHov ? 7 : 4.2;
        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(Math.PI / 4);
        ctx.fillStyle = "#10b981";
        ctx.globalAlpha = isSel || isHov ? 1 : 0.72;
        ctx.fillRect(-r / 2, -r / 2, r, r);
        if (isSel || isHov) { ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.6; ctx.strokeRect(-r / 2, -r / 2, r, r); }
        ctx.restore();
      } else {
        ctx.beginPath();
        ctx.arc(x, y, isSel || isHov ? 7 : (p.is_fav ? 4.8 : 3.3), 0, Math.PI * 2);
        ctx.fillStyle = p.is_fav ? "#f59e0b" : "#3b82f6";
        ctx.globalAlpha = isSel || isHov ? 1 : 0.82;
        ctx.fill();
        if (p.seen_live || isSel || isHov) {
          ctx.strokeStyle = p.seen_live && !isSel ? "#ec4899" : "#ffffff";
          ctx.lineWidth = isSel || isHov ? 2 : 1.2;
          ctx.stroke();
        }
      }
    });
    ctx.globalAlpha = 1;
  }, [visible, proj, zoom, pan, selected, hover]);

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

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#111622] px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <button onClick={() => { setProj("umap"); setZoom(1); setPan({ x: 0, y: 0 }); }} className={`px-2.5 py-1 rounded border ${proj === "umap" ? "bg-indigo-600 border-indigo-500 text-white" : "bg-slate-900 border-slate-800 text-slate-300"}`}>
            CLAP 512-D UMAP (Audio Texture)
          </button>
          <button onClick={() => { setProj("thayer"); setZoom(1); setPan({ x: 0, y: 0 }); }} className={`px-2.5 py-1 rounded border ${proj === "thayer" ? "bg-indigo-600 border-indigo-500 text-white" : "bg-slate-900 border-slate-800 text-slate-300"}`}>
            Thayer Plane (Valence × Energy)
          </button>
          <span className="text-slate-600 mx-1">|</span>
          {[["all", "All"], ["fav", "Favorites"], ["unheard", "Unheard (0 plays)"], ["live", "Seen Live"]].map(([k, lbl]) => (
            <button key={k} onClick={() => setFilter(k)} className={`px-2 py-1 rounded border ${filter === k ? "bg-slate-700 border-slate-500 text-white" : "bg-slate-900 border-slate-800 text-slate-400"}`}>
              {lbl}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-slate-400 mr-2">{visible.length} pts</span>
          <button onClick={() => setZoom(z => Math.min(6, z * 1.3))} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600"><ZoomIn className="w-3.5 h-3.5" /></button>
          <button onClick={() => setZoom(z => Math.max(0.7, z / 1.3))} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600"><ZoomOut className="w-3.5 h-3.5" /></button>
          <button onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600"><RotateCcw className="w-3.5 h-3.5" /></button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 relative rounded-xl border border-slate-800 overflow-hidden" style={{ height: 520 }}>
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

        <div className="lg:col-span-4 rounded-xl border border-slate-800 bg-[#111622] p-4 flex flex-col justify-between">
          {selected ? (
            <div className="space-y-3">
              {selected.cover_url && <img src={selected.cover_url} alt="" className="w-28 h-28 rounded-lg object-cover border border-slate-800" />}
              <div>
                <div className="text-xs font-mono text-indigo-400">{selected.unheard ? "GUARANTEED UNHEARD (0 PLAYS)" : selected.is_fav ? "MUSICDB FAVORITE" : "MUSICDB / HEARD"}</div>
                <div className="text-base font-semibold mt-0.5">{selected.artist}</div>
                <div className="text-sm text-slate-300">{selected.album} ({selected.year || ""})</div>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs font-mono bg-slate-900/70 p-3 rounded-lg border border-slate-800">
                <div>Plays (12y): {selected.plays}</div>
                <div>Pop: {selected.popularity ?? "—"}</div>
                <div>Seen Live: {selected.seen_live ? "Yes" : "No"}</div>
                <div>Spread: {selected.sonic_spread ?? "—"}</div>
              </div>
              {selected.label && <div className="text-xs text-slate-400">Label: <span className="text-slate-200">{selected.label}</span></div>}
              {selected.genres && <div className="text-xs text-slate-400">Genres: <span className="text-slate-200">{selected.genres}</span></div>}
              <div className="flex flex-wrap gap-2 pt-2">
                {selected.deezer_album_id && (
                  <button onClick={() => onPlay(selected)} className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white font-medium">
                    <Play className="w-3.5 h-3.5" /> Play 30s Preview
                  </button>
                )}
                {selected.unheard && (
                  <button onClick={() => onTriage(selected.key, "queued", selected.artist, selected.album)} className="text-xs px-3 py-1.5 rounded border border-emerald-500/60 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20">
                    + Queue for Spotify
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div className="text-xs text-slate-400 py-16 text-center space-y-2">
              <div className="text-slate-200 font-medium">Click any point on the Sonic Universe</div>
              <div>Scroll to zoom · Drag to pan</div>
              <div className="pt-2 flex flex-col items-center gap-1">
                <span>🟡 Amber circle = MusicDB Favorite</span>
                <span>🔵 Blue circle = MusicDB / Heard</span>
                <span>🟢 Green diamond = Guaranteed Unheard</span>
                <span>🩷 Pink ring = Seen Live in Concert</span>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
