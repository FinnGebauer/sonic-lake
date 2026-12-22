import React, { useEffect, useMemo, useRef, useState } from "react";
import { Play, Pause, ZoomIn, ZoomOut, RotateCcw, Search, Maximize2, Minimize2, Sparkles, Clock } from "lucide-react";

const NEBULA_PALETTE = [
  { rgb: "99,102,241", label: "#a5b4fc" },  // Indigo
  { rgb: "168,85,247", label: "#d8b4fe" },  // Violet
  { rgb: "16,185,129", label: "#6ee7b7" },  // Emerald Teal
  { rgb: "245,158,11", label: "#fcd34d" },  // Warm Amber
  { rgb: "236,72,153", label: "#f9a8d4" },  // Cosmic Rose
];

const GENERIC_TAGS = new Set(["rock", "indie", "alternative", "pop", "music", "seen live", "favorites"]);

// Deterministic pseudo-random deep-field dust stars (zero re-allocation on render)
const DUST_STARS = Array.from({ length: 170 }, (_, i) => {
  const s1 = Math.sin(i * 12.9898) * 43758.5453;
  const s2 = Math.sin(i * 78.233 + 1.3) * 24634.6345;
  const s3 = Math.sin(i * 45.164 + 7.1) * 19283.1234;
  const fx = s1 - Math.floor(s1);
  const fy = s2 - Math.floor(s2);
  const fz = s3 - Math.floor(s3);
  const tint = fz > 0.82 ? "254,243,199" : fz > 0.55 ? "199,210,254" : "226,232,240";
  return {
    fx,
    fy,
    r: 0.55 + fz * 1.1,
    alpha: 0.14 + fz * 0.32,
    tint,
    twinklePhase: fz * Math.PI * 2,
  };
});

function computeNebulae(pts, proj) {
  if (proj !== "umap" || pts.length < 25) return [];
  const k = 5;
  // Deterministic evenly-spaced seeds sorted by angle around centroid
  const meanX = pts.reduce((a, p) => a + p.umap_x, 0) / pts.length;
  const meanY = pts.reduce((a, p) => a + p.umap_y, 0) / pts.length;
  const byAngle = [...pts].sort(
    (a, b) => Math.atan2(a.umap_y - meanY, a.umap_x - meanX) - Math.atan2(b.umap_y - meanY, b.umap_x - meanX)
  );
  let centers = Array.from({ length: k }, (_, i) => {
    const p = byAngle[Math.floor(((i + 0.5) / k) * byAngle.length)];
    return { x: p.umap_x, y: p.umap_y };
  });

  const assign = new Int32Array(pts.length);
  for (let iter = 0; iter < 8; iter++) {
    for (let i = 0; i < pts.length; i++) {
      let best = 0, bestD = Infinity;
      for (let c = 0; c < k; c++) {
        const dx = pts[i].umap_x - centers[c].x;
        const dy = pts[i].umap_y - centers[c].y;
        const d = dx * dx + dy * dy;
        if (d < bestD) { bestD = d; best = c; }
      }
      assign[i] = best;
    }
    const sx = new Float64Array(k), sy = new Float64Array(k), cnt = new Int32Array(k);
    for (let i = 0; i < pts.length; i++) {
      const c = assign[i];
      sx[c] += pts[i].umap_x;
      sy[c] += pts[i].umap_y;
      cnt[c]++;
    }
    centers = centers.map((old, c) => (cnt[c] > 0 ? { x: sx[c] / cnt[c], y: sy[c] / cnt[c] } : old));
  }

  return centers.map((ctr, c) => {
    const members = [];
    const tagCounts = new Map();
    for (let i = 0; i < pts.length; i++) {
      if (assign[i] !== c) continue;
      const p = pts[i];
      members.push(p);
      if (p.genres) {
        p.genres.split(",").forEach(raw => {
          const g = raw.trim().toLowerCase();
          if (!g || g.length < 3) return;
          const w = GENERIC_TAGS.has(g) ? 0.35 : 1.0;
          tagCounts.set(g, (tagCounts.get(g) || 0) + w);
        });
      }
    }
    if (members.length < 6) return null;
    const dists = members.map(p => Math.hypot(p.umap_x - ctr.x, p.umap_y - ctr.y)).sort((a, b) => a - b);
    const radiusData = dists[Math.floor(dists.length * 0.78)] || 1.2;
    const topTags = [...tagCounts.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 2)
      .map(([t]) => t.toUpperCase());
    const name = topTags.length ? topTags.join(" / ") : `SECTOR ${c + 1}`;
    const pal = NEBULA_PALETTE[c % NEBULA_PALETTE.length];
    return { id: c, x: ctr.x, y: ctr.y, radiusData, count: members.length, name, ...pal };
  }).filter(Boolean);
}

export default function SonicUniverse({ onPlay, onTriage, nowPlaying, isPlaying, focusArtist, onFocused }) {
  const [points, setPoints] = useState([]);
  const [yearlyCentroids, setYearlyCentroids] = useState([]);
  const [proj, setProj] = useState("umap"); // 'umap' | 'thayer'
  const [filter, setFilter] = useState("all"); // 'all' | 'fav' | 'unheard' | 'live'
  const [selected, setSelected] = useState(null);
  const [neighbors, setNeighbors] = useState({ clap: [], scene: [], session: [] });
  const [layers, setLayers] = useState({ clap: true, scene: true, session: true });
  const [nebulaOn, setNebulaOn] = useState(true);
  const [stargaze, setStargaze] = useState(false);
  const [timeMachine, setTimeMachine] = useState(false);
  const [tmYear, setTmYear] = useState(2026);
  const [tmPlaying, setTmPlaying] = useState(false);
  const [hover, setHover] = useState(null);
  const [hoverRayKey, setHoverRayKey] = useState(null);
  const [searchQ, setSearchQ] = useState("");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [pulsePhase, setPulsePhase] = useState(0);

  const dragRef = useRef({ dragging: false, sx: 0, sy: 0, px: 0, py: 0 });
  const flyRef = useRef(null);
  const canvasRef = useRef(null);

  useEffect(() => {
    fetch("/api/universe").then(r => r.json()).then(d => {
      const pts = d.points || [];
      setPoints(pts);
      setYearlyCentroids(d.yearly_centroids || []);
      const def = pts.find(p => p.artist.toLowerCase().includes("saddest landscape") && p.umap_x != null) || pts.find(p => p.is_fav && p.umap_x != null);
      if (def) setSelected(def);
    });
  }, []);

  // Gentle animation loop when zoomed in (undiscovered pulsars) OR playing audio (Starlight Audio Ripple)
  const animateCanvas = zoom >= 1.35 || (isPlaying && Boolean(nowPlaying?.key));
  useEffect(() => {
    if (!animateCanvas) return;
    let frameId;
    let last = 0;
    const tick = now => {
      if (now - last > 50) {
        last = now;
        setPulsePhase((now * 0.0026) % (Math.PI * 2));
      }
      frameId = requestAnimationFrame(tick);
    };
    frameId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frameId);
  }, [animateCanvas]);

  const tmMinYear = yearlyCentroids.length ? yearlyCentroids[0].year : 2014;
  const tmMaxYear = yearlyCentroids.length ? yearlyCentroids[yearlyCentroids.length - 1].year : 2026;

  // Time Machine auto-play timer (1.1s per year)
  useEffect(() => {
    if (!timeMachine || !tmPlaying) return;
    const id = setInterval(() => {
      setTmYear(y => (y >= tmMaxYear ? tmMinYear : y + 1));
    }, 1150);
    return () => clearInterval(id);
  }, [timeMachine, tmPlaying, tmMinYear, tmMaxYear]);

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

  const nebulae = useMemo(() => computeNebulae(visible, proj), [visible, proj]);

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

  function dataToBaseXY(rawX, rawY, w, h) {
    const pad = 42;
    const nx = (rawX - bounds.minX) / (bounds.maxX - bounds.minX || 1);
    const ny = 1 - (rawY - bounds.minY) / (bounds.maxY - bounds.minY || 1);
    return {
      bx: pad + nx * (w - pad * 2),
      by: pad + ny * (h - pad * 2),
    };
  }

  function toXY(p, w, h, z = zoom, curPan = pan) {
    const rawX = proj === "umap" ? p.umap_x : p.valence;
    const rawY = proj === "umap" ? p.umap_y : p.energy;
    const { bx, by } = dataToBaseXY(rawX, rawY, w, h);
    return {
      x: (bx - w / 2) * z + w / 2 + curPan.x,
      y: (by - h / 2) * z + h / 2 + curPan.y,
    };
  }

  // Smooth cubic ease-out camera flight ("warp-to-star")
  function warpToStar(pt, targetZoom = null) {
    setSelected(pt);
    setSearchQ("");
    const cv = canvasRef.current;
    if (!cv) return;
    const w = cv.parentElement.clientWidth || 720;
    const h = cv.parentElement.clientHeight || 550;
    const rawX = proj === "umap" ? pt.umap_x : pt.valence;
    const rawY = proj === "umap" ? pt.umap_y : pt.energy;
    if (rawX == null || rawY == null) return;

    const { bx, by } = dataToBaseXY(rawX, rawY, w, h);
    const z0 = zoom;
    const z1 = targetZoom ?? Math.max(zoom, 2.15);
    const p0 = { ...pan };
    const p1 = { x: -(bx - w / 2) * z1, y: -(by - h / 2) * z1 };

    if (flyRef.current) cancelAnimationFrame(flyRef.current);
    const start = performance.now();
    const dur = 520;
    const step = now => {
      const t = Math.min(1, (now - start) / dur);
      const ease = 1 - Math.pow(1 - t, 3);
      setZoom(z0 + (z1 - z0) * ease);
      setPan({ x: p0.x + (p1.x - p0.x) * ease, y: p0.y + (p1.y - p0.y) * ease });
      if (t < 1) {
        flyRef.current = requestAnimationFrame(step);
      } else {
        flyRef.current = null;
      }
    };
    flyRef.current = requestAnimationFrame(step);
  }

  useEffect(() => () => { if (flyRef.current) cancelAnimationFrame(flyRef.current); }, []);

  // Support jumping straight from Scenealogy -> Galaxy star!
  useEffect(() => {
    if (!focusArtist || !visible.length) return;
    const q = focusArtist.trim().toLowerCase();
    const hit = visible.find(p => p.artist.toLowerCase() === q) || visible.find(p => p.artist.toLowerCase().includes(q));
    if (hit) {
      warpToStar(hit, 2.5);
    }
    if (onFocused) onFocused();
  }, [focusArtist, visible.length]);

  const activeRays = useMemo(() => {
    const list = [];
    if (layers.clap) neighbors.clap.forEach(n => list.push(n));
    if (layers.scene) neighbors.scene.forEach(n => list.push(n));
    if (layers.session) neighbors.session.forEach(n => list.push(n));
    return list;
  }, [neighbors, layers]);

  const connectedKeys = useMemo(() => new Set(activeRays.map(r => r.key)), [activeRays]);

  // Nearest nebula sector for subtle HUD readout
  const activeSectorName = useMemo(() => {
    if (proj !== "umap" || !nebulae.length) return proj === "thayer" ? "THAYER MOOD PLANE" : "DEEP SPACE";
    const refPt = hover || selected;
    if (!refPt || refPt.umap_x == null) return "CLAP 512-D GALAXY";
    let best = nebulae[0], bestD = Infinity;
    for (const n of nebulae) {
      const d = Math.hypot(refPt.umap_x - n.x, refPt.umap_y - n.y);
      if (d < bestD) { bestD = d; best = n; }
    }
    return best.name;
  }, [hover, selected, nebulae, proj]);

  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.parentElement.clientWidth || 720;
    const h = cv.parentElement.clientHeight || 550;
    if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr);
    if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr);
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // 1. Deep-space obsidian radial backdrop
    const bg = ctx.createRadialGradient(w * 0.5, h * 0.45, 20, w * 0.5, h * 0.5, Math.max(w, h) * 0.78);
    bg.addColorStop(0, "#0b1122");
    bg.addColorStop(0.55, "#070b16");
    bg.addColorStop(1, "#03050b");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    // 2. Parallax deep-field dust stars (0.22x camera speed -> effortless 3D depth)
    for (let i = 0; i < DUST_STARS.length; i++) {
      const ds = DUST_STARS[i];
      const px = (((ds.fx * w + pan.x * 0.22) % w) + w) % w;
      const py = (((ds.fy * h + pan.y * 0.22) % h) + h) % h;
      ctx.beginPath();
      ctx.arc(px, py, ds.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${ds.tint},${ds.alpha})`;
      ctx.fill();
    }

    // 3. Soft translucent Nebula density clouds (behind stars)
    if (nebulaOn && proj === "umap" && nebulae.length) {
      const spanX = bounds.maxX - bounds.minX || 1;
      const pxPerUnit = ((w - 84) / spanX) * zoom;
      nebulae.forEach(n => {
        const { bx, by } = dataToBaseXY(n.x, n.y, w, h);
        const cx = (bx - w / 2) * zoom + w / 2 + pan.x;
        const cy = (by - h / 2) * zoom + h / 2 + pan.y;
        const rad = Math.max(85, Math.min(w * 0.65, n.radiusData * pxPerUnit * 1.45));
        if (cx + rad < 0 || cx - rad > w || cy + rad < 0 || cy - rad > h) return;
        const grad = ctx.createRadialGradient(cx, cy, rad * 0.06, cx, cy, rad);
        grad.addColorStop(0, `rgba(${n.rgb},0.135)`);
        grad.addColorStop(0.5, `rgba(${n.rgb},0.05)`);
        grad.addColorStop(1, `rgba(${n.rgb},0)`);
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.fill();
      });
    }

    // 4. Ultra-subtle celestial reticle crosshairs
    ctx.strokeStyle = "rgba(148,163,184,0.065)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(w / 2 + pan.x, 0); ctx.lineTo(w / 2 + pan.x, h);
    ctx.moveTo(0, h / 2 + pan.y); ctx.lineTo(w, h / 2 + pan.y);
    ctx.stroke();

    // Subtle Thayer quadrant guides when in Thayer mode
    if (proj === "thayer") {
      ctx.fillStyle = "rgba(148,163,184,0.28)";
      ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
      ctx.fillText("INTENSE / CATHARTIC", 16, 22);
      ctx.fillText("EUPHORIC / ANTHEMIC", w - 142, 22);
      ctx.fillText("MELANCHOLIC / SPARSE", 16, h - 14);
      ctx.fillText("WARM / ACOUSTIC", w - 118, h - 14);
    }

    // 5. Auto-fading Nebula Sector Labels (visible zoomed out, fade out as you dive deep)
    if (nebulaOn && proj === "umap" && zoom < 2.5) {
      const labelAlpha = Math.max(0, Math.min(0.42, (2.45 - zoom) * 0.32));
      if (labelAlpha > 0.02) {
        ctx.save();
        ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
        ctx.textAlign = "center";
        nebulae.forEach(n => {
          const { bx, by } = dataToBaseXY(n.x, n.y, w, h);
          const cx = (bx - w / 2) * zoom + w / 2 + pan.x;
          const cy = (by - h / 2) * zoom + h / 2 + pan.y;
          if (cx < 30 || cx > w - 30 || cy < 20 || cy > h - 20) return;
          ctx.fillStyle = n.label;
          ctx.globalAlpha = labelAlpha;
          ctx.fillText(n.name, cx, cy);
        });
        ctx.restore();
      }
    }

    // 6. Constellation Connection Rays (behind stars)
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
          ctx.strokeStyle = isHot ? "#e0e7ff" : "#818cf8";
          ctx.setLineDash([]);
        } else if (ray.layer === "scene") {
          ctx.strokeStyle = isHot ? "#d1fae5" : "#34d399";
          ctx.setLineDash([6, 4]);
        } else {
          ctx.strokeStyle = isHot ? "#fef3c7" : "#fbbf24";
          ctx.setLineDash([2, 3]);
        }
        ctx.globalAlpha = isHot ? 0.96 : Math.max(0.24, 0.66 - (i % 10) * 0.04);
        ctx.lineWidth = isHot ? 2.2 : 1.25;
        ctx.stroke();
        ctx.restore();
      });
    }

    // 7. Spectral Stars + Soft Atmospheric Blooms + Undiscovered Pulsars + Time Machine States
    const deepLabels = [];
    const pulseWave = 0.5 + 0.5 * Math.sin(pulsePhase);
    const rippleNorm = (pulsePhase / (Math.PI * 2)) % 1;

    visible.forEach(p => {
      const { x, y } = toXY(p, w, h);
      if (x < -18 || x > w + 18 || y < -18 || y > h + 18) return;
      const isSel = selected?.key === p.key;
      const isHov = hover?.key === p.key || hoverRayKey === p.key;
      const isConn = connectedKeys.has(p.key);
      const isPlayingStar = Boolean(isPlaying && nowPlaying?.key === p.key);

      // Time Machine temporal visibility
      let tmDim = false;
      let tmBornThisYear = false;
      let tmLiveThisYear = false;
      if (timeMachine) {
        const fy = p.first_year || p.year || 9999;
        if (p.unheard || fy > tmYear) {
          tmDim = true;
        } else if (fy === tmYear) {
          tmBornThisYear = true;
        }
        if (p.concert_years && p.concert_years.includes(tmYear)) {
          tmLiveThisYear = true;
        }
      }

      const dim = tmDim || (!timeMachine && selected && !isSel && !isConn && !isHov && !isPlayingStar);

      const baseScale = Math.min(1.45, 0.92 + Math.log1p(zoom) * 0.25);
      const giantBoost = p.plays >= 120 ? 1.35 : p.plays >= 40 ? 1.12 : 1.0;

      // Starlight Audio Ripple around the currently playing album star
      if (isPlayingStar) {
        for (let k = 0; k < 3; k++) {
          const ph = (rippleNorm + k / 3) % 1;
          const rr = 8 + ph * 34;
          ctx.beginPath();
          ctx.arc(x, y, rr, 0, Math.PI * 2);
          ctx.strokeStyle = `rgba(129,140,248,${(1 - ph) * 0.78})`;
          ctx.lineWidth = 1.6 * (1 - ph * 0.4);
          ctx.stroke();
        }
      }

      // Time Machine live concert orbit ring for bands seen live in `tmYear`
      if (tmLiveThisYear) {
        ctx.beginPath();
        ctx.arc(x, y, 10 + pulseWave * 3.5, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(244,114,182,0.88)";
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }

      if (p.unheard) {
        const r = (isSel ? 7.5 : isHov ? 6.5 : isConn ? 5.2 : 3.2) * baseScale;
        const glowR = r * (isSel ? 3.8 : isConn || isHov ? 3.0 : 2.3);
        const g = ctx.createRadialGradient(x, y, 0, x, y, glowR);
        g.addColorStop(0, `rgba(16,185,129,${tmDim ? 0.04 : dim ? 0.14 : 0.45})`);
        g.addColorStop(1, "rgba(16,185,129,0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(x, y, glowR, 0, Math.PI * 2);
        ctx.fill();

        if ((zoom >= 1.55 || isConn || isSel) && !dim) {
          ctx.beginPath();
          ctx.arc(x, y, r + 2.5 + pulseWave * 3.8, 0, Math.PI * 2);
          ctx.strokeStyle = `rgba(52,211,153,${0.14 + (1 - pulseWave) * 0.24})`;
          ctx.lineWidth = 1;
          ctx.stroke();
        }

        ctx.save();
        ctx.translate(x, y);
        ctx.rotate(Math.PI / 4);
        ctx.fillStyle = isSel || isHov ? "#ecfdf5" : "#10b981";
        ctx.globalAlpha = tmDim ? 0.08 : dim ? 0.32 : 0.96;
        ctx.fillRect(-r / 2, -r / 2, r, r);
        if ((isSel || isHov || isConn) && !tmDim) {
          ctx.strokeStyle = isSel || isHov ? "#ffffff" : "#6ee7b7";
          ctx.lineWidth = isSel || isHov ? 1.6 : 1.1;
          ctx.strokeRect(-r / 2, -r / 2, r, r);
        }
        ctx.restore();
      } else {
        const r = (isSel ? 6.2 : isHov ? 5.4 : tmBornThisYear ? 5.0 : isConn ? 4.4 : (p.is_fav ? 3.6 : 2.5)) * baseScale * giantBoost;
        const glowRgb = isPlayingStar
          ? "56,189,248"
          : tmBornThisYear
          ? "251,191,36"
          : isSel
          ? "129,140,248"
          : p.is_fav
          ? "245,158,11"
          : "96,165,250";
        const glowR = r * (isSel || isPlayingStar ? 4.4 : tmBornThisYear ? 3.8 : p.is_fav ? 3.2 : 2.5);
        const g = ctx.createRadialGradient(x, y, 0, x, y, glowR);
        g.addColorStop(0, `rgba(${glowRgb},${tmDim ? 0.04 : dim ? 0.14 : isSel || tmBornThisYear ? 0.62 : 0.42})`);
        g.addColorStop(1, `rgba(${glowRgb},0)`);
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(x, y, glowR, 0, Math.PI * 2);
        ctx.fill();

        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fillStyle = isPlayingStar ? "#38bdf8" : tmBornThisYear ? "#fde68a" : isSel ? "#c7d2fe" : (p.is_fav ? "#fbbf24" : "#60a5fa");
        ctx.globalAlpha = tmDim ? 0.08 : dim ? 0.34 : 0.96;
        ctx.fill();

        if (!dim && (p.is_fav || isSel || isHov || isConn || tmBornThisYear || isPlayingStar)) {
          ctx.beginPath();
          ctx.arc(x, y, Math.max(1.1, r * 0.42), 0, Math.PI * 2);
          ctx.fillStyle = "#ffffff";
          ctx.globalAlpha = 0.92;
          ctx.fill();
        }

        if ((p.seen_live || isSel || isHov || isConn) && !tmDim) {
          ctx.beginPath();
          ctx.arc(x, y, r + 0.8, 0, Math.PI * 2);
          ctx.strokeStyle = isSel || isHov ? "#ffffff" : (p.seen_live ? "#f472b6" : "#c7d2fe");
          ctx.lineWidth = isSel || isHov ? 1.6 : 1.1;
          ctx.globalAlpha = dim ? 0.25 : 0.85;
          ctx.stroke();
        }
      }

      if ((zoom >= 2.8 || tmLiveThisYear) && !tmDim && (isSel || isHov || isConn || p.is_fav || p.unheard || tmLiveThisYear)) {
        deepLabels.push({ x, y, text: p.artist, priority: tmLiveThisYear ? 4 : isSel ? 3 : isConn ? 2 : 1, unheard: p.unheard });
      }
    });

    // 7b. Cosmic Taste-Drift Comet Trajectory (2014 -> tmYear) when Time Machine is ON in UMAP mode
    if (timeMachine && proj === "umap" && yearlyCentroids.length > 1) {
      const trail = yearlyCentroids.filter(c => c.year <= tmYear);
      if (trail.length > 0) {
        const ptsXY = trail.map(c => {
          const { bx, by } = dataToBaseXY(c.x, c.y, w, h);
          return {
            year: c.year,
            x: (bx - w / 2) * zoom + w / 2 + pan.x,
            y: (by - h / 2) * zoom + h / 2 + pan.y,
          };
        });
        ctx.save();
        for (let i = 1; i < ptsXY.length; i++) {
          const a = ptsXY[i - 1], b = ptsXY[i];
          const frac = i / Math.max(1, ptsXY.length - 1);
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.strokeStyle = `rgba(251,191,36,${0.25 + frac * 0.65})`;
          ctx.lineWidth = 1.4 + frac * 2.2;
          ctx.stroke();
        }
        ptsXY.forEach((pt, idx) => {
          const isHead = idx === ptsXY.length - 1;
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, isHead ? 5.5 : 2.6, 0, Math.PI * 2);
          ctx.fillStyle = isHead ? "#fef3c7" : "#f59e0b";
          ctx.fill();
          if (isHead) {
            const hg = ctx.createRadialGradient(pt.x, pt.y, 0, pt.x, pt.y, 24);
            hg.addColorStop(0, "rgba(251,191,36,0.75)");
            hg.addColorStop(1, "rgba(251,191,36,0)");
            ctx.fillStyle = hg;
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, 24, 0, Math.PI * 2);
            ctx.fill();
          }
          if (isHead || idx === 0 || pt.year % 3 === 0) {
            ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
            ctx.fillStyle = isHead ? "#fef3c7" : "rgba(252,211,77,0.75)";
            ctx.fillText(String(pt.year), pt.x + 8, pt.y - 6);
          }
        });
        ctx.restore();
      }
    }

    // 8. Delicate deep-zoom star labels (collision-culled so zero clutter!)
    if (deepLabels.length) {
      deepLabels.sort((a, b) => b.priority - a.priority);
      const placed = [];
      ctx.save();
      ctx.font = "500 10px ui-sans-serif, system-ui, sans-serif";
      ctx.textAlign = "left";
      for (const lbl of deepLabels) {
        if (placed.length >= 16) break;
        const collides = placed.some(o => Math.abs(o.x - lbl.x) < 76 && Math.abs(o.y - lbl.y) < 16);
        if (collides) continue;
        placed.push(lbl);
        ctx.fillStyle = lbl.unheard ? "rgba(167,243,208,0.82)" : "rgba(226,232,240,0.78)";
        ctx.fillText(lbl.text, lbl.x + 9, lbl.y + 3);
      }
      ctx.restore();
    }

    // 9. Astronomer's Hover Reticle
    const retPt = hover || (hoverRayKey && byKey.get(hoverRayKey));
    if (retPt && (proj === "umap" ? retPt.umap_x != null : retPt.valence != null)) {
      const { x, y } = toXY(retPt, w, h);
      const rr = 14;
      ctx.save();
      ctx.strokeStyle = "rgba(224,231,255,0.75)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(x, y, rr, 0, Math.PI * 2);
      ctx.stroke();
      // 4 crisp reticle ticks
      ctx.beginPath();
      ctx.moveTo(x - rr - 4, y); ctx.lineTo(x - rr + 3, y);
      ctx.moveTo(x + rr - 3, y); ctx.lineTo(x + rr + 4, y);
      ctx.moveTo(x, y - rr - 4); ctx.lineTo(x, y - rr + 3);
      ctx.moveTo(x, y + rr - 3); ctx.lineTo(x, y + rr + 4);
      ctx.stroke();
      ctx.restore();
    }

    ctx.globalAlpha = 1;
  }, [visible, proj, zoom, pan, selected, hover, hoverRayKey, activeRays, connectedKeys, byKey, nebulae, nebulaOn, pulsePhase, stargaze, timeMachine, tmYear, yearlyCentroids, nowPlaying, isPlaying]);

  function findHit(e) {
    const cv = canvasRef.current;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    let best = null, bestD = 13 * 13;
    for (const p of visible) {
      const xy = toXY(p, rect.width, rect.height);
      const d = (xy.x - mx) ** 2 + (xy.y - my) ** 2;
      if (d < bestD) { bestD = d; best = p; }
    }
    return best;
  }

  const canvasHeight = stargaze ? "calc(100vh - 175px)" : 560;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#0d1220] px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-1.5">
          <button onClick={() => { setProj("umap"); setZoom(1); setPan({ x: 0, y: 0 }); }} className={`px-2.5 py-1 rounded border ${proj === "umap" ? "bg-indigo-600 border-indigo-500 text-white" : "bg-slate-900 border-slate-800 text-slate-300"}`}>
            CLAP Galaxy
          </button>
          <button onClick={() => { setProj("thayer"); setZoom(1); setPan({ x: 0, y: 0 }); }} className={`px-2.5 py-1 rounded border ${proj === "thayer" ? "bg-indigo-600 border-indigo-500 text-white" : "bg-slate-900 border-slate-800 text-slate-300"}`}>
            Thayer Plane
          </button>
          <div className="relative ml-1">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
            <input
              value={searchQ}
              onChange={e => setSearchQ(e.target.value)}
              placeholder="Warp to star..."
              className="pl-7 pr-2.5 py-1 rounded bg-slate-950 border border-slate-800 text-slate-100 w-44 focus:outline-none focus:border-indigo-500"
            />
            {searchHits.length > 0 && (
              <div className="absolute left-0 top-full mt-1 w-64 max-h-60 overflow-y-auto rounded-lg border border-slate-700 bg-[#111622] shadow-xl z-30">
                {searchHits.map(h => (
                  <button key={h.key} onClick={() => warpToStar(h)} className="w-full text-left px-2.5 py-1.5 hover:bg-slate-800 border-b border-slate-800/70 last:border-0">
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
          <span className="text-slate-400 mr-0.5">Rays:</span>
          <button onClick={() => setLayers(l => ({ ...l, clap: !l.clap }))} className={`px-2 py-0.5 rounded border text-[11px] ${layers.clap ? "border-indigo-400 bg-indigo-500/20 text-indigo-200" : "border-slate-800 text-slate-500"}`}>— CLAP</button>
          <button onClick={() => setLayers(l => ({ ...l, scene: !l.scene }))} className={`px-2 py-0.5 rounded border text-[11px] ${layers.scene ? "border-emerald-400 bg-emerald-500/20 text-emerald-200" : "border-slate-800 text-slate-500"}`}>-- Scene</button>
          <button onClick={() => setLayers(l => ({ ...l, session: !l.session }))} className={`px-2 py-0.5 rounded border text-[11px] ${layers.session ? "border-amber-400 bg-amber-500/20 text-amber-200" : "border-slate-800 text-slate-500"}`}>·· Session</button>
          <span className="text-slate-700 mx-0.5">|</span>
          {proj === "umap" && (
            <button
              onClick={() => setNebulaOn(v => !v)}
              className={`px-2 py-0.5 rounded border text-[11px] flex items-center gap-1 ${nebulaOn ? "border-purple-400/70 bg-purple-500/15 text-purple-200" : "border-slate-800 text-slate-500"}`}
              title="Toggle Nebula Density Clouds"
            >
              <Sparkles className="w-3 h-3" /> Nebulae
            </button>
          )}
          <button
            onClick={() => {
              setTimeMachine(v => {
                if (!v) setTmYear(tmMinYear);
                else setTmPlaying(false);
                return !v;
              });
            }}
            className={`px-2 py-0.5 rounded border text-[11px] flex items-center gap-1 ${timeMachine ? "border-amber-400/80 bg-amber-500/20 text-amber-200" : "border-slate-800 text-slate-400 hover:border-slate-600"}`}
            title="Listening Time Machine (2014 -> 2026 Taste-Drift Comet & Live Concert Years)"
          >
            <Clock className="w-3 h-3" /> Time Machine
          </button>
          <button onClick={() => setZoom(z => Math.min(8, z * 1.3))} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600" title="Zoom In"><ZoomIn className="w-3.5 h-3.5" /></button>
          <button onClick={() => setZoom(z => Math.max(0.7, z / 1.3))} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600" title="Zoom Out"><ZoomOut className="w-3.5 h-3.5" /></button>
          <button onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }} className="p-1 rounded bg-slate-900 border border-slate-800 hover:border-slate-600" title="Reset View"><RotateCcw className="w-3.5 h-3.5" /></button>
          <button
            onClick={() => setStargaze(s => !s)}
            className={`p-1 rounded border ${stargaze ? "bg-indigo-600 border-indigo-400 text-white" : "bg-slate-900 border-slate-800 hover:border-slate-600 text-slate-300"}`}
            title={stargaze ? "Exit Stargaze Mode" : "Stargaze Mode (Fullscreen Telescope)"}
          >
            {stargaze ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
        </div>
      </div>

      {timeMachine && (
        <div className="rounded-xl border border-amber-500/30 bg-[#0d1220] px-4 py-2 flex flex-wrap items-center gap-3 text-xs">
          <button
            onClick={() => setTmPlaying(p => !p)}
            className="flex items-center gap-1 px-2.5 py-1 rounded bg-amber-500/20 border border-amber-400/50 text-amber-200 hover:bg-amber-500/30 font-medium"
          >
            {tmPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            {tmPlaying ? "Pause" : "Drift"}
          </button>
          <span className="font-mono text-base font-bold text-amber-300 w-12">{tmYear}</span>
          <input
            type="range"
            min={tmMinYear}
            max={tmMaxYear}
            step={1}
            value={tmYear}
            onChange={e => { setTmPlaying(false); setTmYear(Number(e.target.value)); }}
            className="flex-1 min-w-[160px] accent-amber-400 cursor-pointer"
          />
          <div className="text-[11px] font-mono text-slate-400 flex items-center gap-3">
            <span><span className="text-amber-200">{visible.filter(p => !p.unheard && (p.first_year || p.year) === tmYear).length}</span> new albums</span>
            <span><span className="text-pink-300">{new Set(visible.filter(p => p.concert_years?.includes(tmYear)).map(p => p.artist_norm)).size}</span> artists seen live</span>
            <span className="text-amber-300/80">✦ golden comet = taste centroid</span>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div
          className={`${stargaze ? "lg:col-span-12" : "lg:col-span-8"} relative rounded-xl border border-slate-800/90 overflow-hidden shadow-2xl`}
          style={{ height: canvasHeight, minHeight: 520 }}
        >
          <canvas
            ref={canvasRef}
            className="w-full h-full cursor-grab active:cursor-grabbing"
            onWheel={e => { e.preventDefault(); setZoom(z => Math.max(0.7, Math.min(8, z * (e.deltaY < 0 ? 1.15 : 0.87)))); }}
            onMouseDown={e => {
              if (flyRef.current) { cancelAnimationFrame(flyRef.current); flyRef.current = null; }
              dragRef.current = { dragging: true, sx: e.clientX, sy: e.clientY, px: pan.x, py: pan.y };
            }}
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

          {/* Floating Telescope Hover Card (only appears on hover -> zero idle clutter) */}
          {hover && (
            <div className="pointer-events-none absolute top-3 left-3 px-3 py-2 rounded-lg bg-[#0b101d]/92 backdrop-blur-md border border-indigo-500/30 text-xs max-w-xs flex items-center gap-2.5 shadow-xl">
              {hover.cover_url && (
                <img src={hover.cover_url} alt="" className="w-10 h-10 rounded object-cover border border-slate-700 shrink-0" />
              )}
              <div className="min-w-0">
                <div className="font-semibold truncate text-slate-100">{hover.artist} — {hover.album}</div>
                <div className="text-slate-400 font-mono text-[11px] truncate">
                  {hover.year || ""} · {hover.unheard ? "UNHEARD PULSAR" : `${hover.plays} plays`}{hover.seen_live ? " · Seen Live" : ""}
                </div>
              </div>
            </div>
          )}

          {/* Subtle Astronomer's Corner Telemetry HUD */}
          <div className="pointer-events-none absolute bottom-3 left-3 px-2.5 py-1 rounded-md bg-[#060913]/80 backdrop-blur-sm border border-slate-800/80 text-[10px] font-mono tracking-wider text-slate-400 flex items-center gap-2.5">
            <span className="text-indigo-300">MAG {zoom.toFixed(1)}×</span>
            <span className="text-slate-600">·</span>
            <span>{visible.length} STARS</span>
            <span className="text-slate-600">·</span>
            <span className="text-slate-300">{activeSectorName}</span>
          </div>

          {/* Compact Selected Star Floating Pill in Stargaze Mode */}
          {stargaze && selected && (
            <div className="absolute bottom-3 right-3 px-3 py-2 rounded-lg bg-[#0b101d]/90 backdrop-blur-md border border-slate-700/80 flex items-center gap-2.5 max-w-sm shadow-xl">
              {selected.cover_url && (
                <img src={selected.cover_url} alt="" className="w-9 h-9 rounded object-cover border border-slate-700 shrink-0" />
              )}
              <div className="min-w-0 flex-1 text-xs">
                <div className="font-semibold truncate">{selected.artist}</div>
                <div className="text-[11px] text-slate-400 truncate">{selected.album} ({selected.year || ""})</div>
              </div>
              {selected.deezer_album_id && (
                <button onClick={() => onPlay(selected)} className="p-1.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white shrink-0" title="Play 30s Preview">
                  <Play className="w-3.5 h-3.5" />
                </button>
              )}
              {selected.unheard && (
                <button onClick={() => onTriage(selected.key, "queued", selected.artist, selected.album)} className="text-[11px] px-2 py-1 rounded border border-emerald-500/60 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25 shrink-0">
                  + Crate
                </button>
              )}
            </div>
          )}
        </div>

        {!stargaze && (
          <div className="lg:col-span-4 rounded-xl border border-slate-800 bg-[#0d1220] p-3.5 flex flex-col overflow-hidden" style={{ height: 560 }}>
            {selected ? (
              <>
                <div className="flex gap-3 pb-3 border-b border-slate-800 shrink-0">
                  {selected.cover_url ? (
                    <img src={selected.cover_url} alt="" className="w-16 h-16 rounded-lg object-cover border border-slate-800 shrink-0" />
                  ) : (
                    <div className="w-16 h-16 rounded-lg bg-slate-900 border border-slate-800 shrink-0" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="text-[11px] font-mono text-indigo-400">{selected.unheard ? "UNHEARD PULSAR (0 PLAYS)" : selected.is_fav ? "GIANT STAR · FAVORITE" : "MUSICDB / HEARD"}</div>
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
                      {!selected.unheard && (
                        <button onClick={() => onTriage(selected.key, "queued", selected.artist, selected.album)} className="text-[11px] px-2 py-0.5 rounded border border-slate-700 bg-slate-900 text-slate-300 hover:border-emerald-500/60 hover:text-emerald-300">
                          + Need to Listen
                        </button>
                      )}
                      <a
                        href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${selected.artist} ${selected.album}`)}&searchtype=l`}
                        target="_blank"
                        rel="noreferrer"
                        className="text-[11px] font-mono px-2 py-0.5 rounded border border-slate-800 text-slate-400 hover:text-sky-300 hover:border-sky-500/50"
                        title="Look up on RateYourMusic"
                      >
                        RYM
                      </a>
                    </div>
                  </div>
                </div>

                <div className="py-2 text-xs font-medium text-slate-300 flex items-center justify-between shrink-0">
                  <span>Constellation Connections ({activeRays.length})</span>
                  <span className="text-[11px] text-slate-500">Click to warp</span>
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
                        onClick={() => pt && warpToStar(pt)}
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
        )}
      </div>
    </div>
  );
}
