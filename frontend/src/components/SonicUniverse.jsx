import React, { useEffect, useMemo, useRef, useState } from "react";
import { Play, ZoomIn, ZoomOut, RotateCcw, Search, Sparkles, Send } from "lucide-react";
import { hiResCover } from "../utils/coverUrl.js";

const NEBULA_PALETTE = [
  { rgb: "99,102,241", label: "#a5b4fc" },
  { rgb: "168,85,247", label: "#d8b4fe" },
  { rgb: "16,185,129", label: "#6ee7b7" },
  { rgb: "245,158,11", label: "#fcd34d" },
  { rgb: "236,72,153", label: "#f9a8d4" },
];

const GENERIC_TAGS = new Set(["rock", "indie", "alternative", "pop", "music", "seen live", "favorites"]);

// Deterministic deep-field parallax dust stars
const DUST_STARS = Array.from({ length: 170 }, (_, i) => {
  const s1 = Math.sin(i * 12.9898) * 43758.5453;
  const s2 = Math.sin(i * 78.233 + 1.3) * 24634.6345;
  const s3 = Math.sin(i * 45.164 + 7.1) * 19283.1234;
  const fx = s1 - Math.floor(s1);
  const fy = s2 - Math.floor(s2);
  const fz = s3 - Math.floor(s3);
  const tint = fz > 0.82 ? "254,243,199" : fz > 0.55 ? "199,210,254" : "226,232,240";
  return { fx, fy, r: 0.55 + fz * 1.1, alpha: 0.14 + fz * 0.32, tint };
});

function computeNebulae(pts) {
  if (pts.length < 25) return [];
  const k = 5;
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
      let best = 0;
      let bestD = Infinity;
      for (let c = 0; c < k; c++) {
        const dx = pts[i].umap_x - centers[c].x;
        const dy = pts[i].umap_y - centers[c].y;
        const d = dx * dx + dy * dy;
        if (d < bestD) {
          bestD = d;
          best = c;
        }
      }
      assign[i] = best;
    }
    const sx = new Float64Array(k);
    const sy = new Float64Array(k);
    const cnt = new Int32Array(k);
    for (let i = 0; i < pts.length; i++) {
      const c = assign[i];
      sx[c] += pts[i].umap_x;
      sy[c] += pts[i].umap_y;
      cnt[c]++;
    }
    centers = centers.map((old, c) => (cnt[c] > 0 ? { x: sx[c] / cnt[c], y: sy[c] / cnt[c] } : old));
  }

  return centers
    .map((ctr, c) => {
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
    })
    .filter(Boolean);
}

export default function SonicUniverse({
  onPlay,
  nowPlaying,
  isPlaying,
  focusArtist,
  onFocused,
  needToListenPlaylist,
  onPlaylistMutated,
  onSeedDiscover,
}) {
  const [points, setPoints] = useState([]);
  const [filter, setFilter] = useState("all"); // 'all' | 'fav' | 'unheard' | 'live' | 'evergreen' | 'grower' | 'flash'
  const [selected, setSelected] = useState(null);
  const [neighbors, setNeighbors] = useState({ clap: [], scene: [] });
  const [nebulaOn, setNebulaOn] = useState(true);
  const [hover, setHover] = useState(null);
  const [hoverRayKey, setHoverRayKey] = useState(null);
  const [searchQ, setSearchQ] = useState("");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [pulsePhase, setPulsePhase] = useState(0);
  const [pushing, setPushing] = useState(false);
  const [starToast, setStarToast] = useState("");

  const dragRef = useRef({ dragging: false, sx: 0, sy: 0, px: 0, py: 0 });
  const flyRef = useRef(null);
  const canvasRef = useRef(null);

  useEffect(() => {
    fetch("/api/universe")
      .then(r => r.json())
      .then(d => {
        const pts = (d.points || []).filter(p => p.umap_x != null && p.umap_y != null);
        setPoints(pts);
        const def =
          pts.find(p => p.artist.toLowerCase().includes("saddest landscape")) ||
          pts.find(p => p.is_fav) ||
          pts[0];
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

  useEffect(() => {
    setStarToast("");
    if (!selected) {
      setNeighbors({ clap: [], scene: [] });
      return;
    }
    let alive = true;
    fetch(`/api/neighbors?key=${encodeURIComponent(selected.key)}&top_k=10`)
      .then(r => r.json())
      .then(d => {
        if (alive) setNeighbors({ clap: d.clap || [], scene: d.scene || [] });
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [selected?.key]);

  const byKey = useMemo(() => {
    const m = new Map();
    points.forEach(p => m.set(p.key, p));
    return m;
  }, [points]);

  const visible = useMemo(
    () =>
      points.filter(p => {
        if (filter === "owned" && !p.owned_vault && p.key !== selected?.key) return false;
        if (filter === "fav" && !p.is_fav && p.key !== selected?.key) return false;
        if (filter === "unheard" && !p.unheard && p.key !== selected?.key) return false;
        if (filter === "live" && !p.seen_live && p.key !== selected?.key) return false;
        if (filter === "evergreen" && p.archetype !== "Evergreen Classic" && p.key !== selected?.key) return false;
        if (filter === "grower" && p.archetype !== "Slow-Burn Grower" && p.key !== selected?.key) return false;
        if (filter === "flash" && p.archetype !== "Flash-in-the-Pan" && p.key !== selected?.key) return false;
        return true;
      }),
    [points, filter, selected?.key]
  );

  // Anchor nebulae & coordinate bounds on the full starfield so archetype lenses glow IN PLACE across the same nebulae!
  const nebulae = useMemo(() => computeNebulae(points), [points]);

  const searchHits = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    if (!q) return [];
    return visible.filter(p => `${p.artist} ${p.album} ${p.label || ""}`.toLowerCase().includes(q)).slice(0, 10);
  }, [searchQ, visible]);

  const bounds = useMemo(() => {
    const src = points.length ? points : visible;
    const xs = src.map(p => p.umap_x);
    const ys = src.map(p => p.umap_y);
    return {
      minX: xs.length ? Math.min(...xs) : -5,
      maxX: xs.length ? Math.max(...xs) : 5,
      minY: ys.length ? Math.min(...ys) : -5,
      maxY: ys.length ? Math.max(...ys) : 5,
    };
  }, [points, visible]);

  function dataToBaseXY(rawX, rawY, w, h) {
    const pad = 42;
    const nx = (rawX - bounds.minX) / (bounds.maxX - bounds.minX || 1);
    const ny = 1 - (rawY - bounds.minY) / (bounds.maxY - bounds.minY || 1);
    return { bx: pad + nx * (w - pad * 2), by: pad + ny * (h - pad * 2) };
  }

  function toXY(p, w, h, z = zoom, curPan = pan) {
    const { bx, by } = dataToBaseXY(p.umap_x, p.umap_y, w, h);
    return { x: (bx - w / 2) * z + w / 2 + curPan.x, y: (by - h / 2) * z + h / 2 + curPan.y };
  }

  function warpToStar(pt, targetZoom = null) {
    setSelected(pt);
    setSearchQ("");
    const cv = canvasRef.current;
    if (!cv) return;
    const w = cv.parentElement.clientWidth || 720;
    const h = cv.parentElement.clientHeight || 550;
    const { bx, by } = dataToBaseXY(pt.umap_x, pt.umap_y, w, h);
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
      if (t < 1) flyRef.current = requestAnimationFrame(step);
      else flyRef.current = null;
    };
    flyRef.current = requestAnimationFrame(step);
  }

  useEffect(() => () => { if (flyRef.current) cancelAnimationFrame(flyRef.current); }, []);

  useEffect(() => {
    if (!focusArtist || !visible.length) return;
    const q = focusArtist.trim().toLowerCase();
    const hit =
      visible.find(p => p.artist.toLowerCase() === q) ||
      visible.find(p => `${p.artist} ${p.album}`.toLowerCase().includes(q));
    if (hit) warpToStar(hit, 2.5);
    onFocused?.();
  }, [focusArtist, visible.length]);

  // Unified CLAP + Scene neighbor rays automatically shown for the selected star
  const activeRays = useMemo(() => {
    const list = [];
    const seen = new Set();
    const pushUnique = n => {
      if (!seen.has(n.key)) {
        seen.add(n.key);
        list.push(n);
      }
    };
    neighbors.clap.forEach(pushUnique);
    neighbors.scene.forEach(pushUnique);
    return list;
  }, [neighbors]);

  const connectedKeys = useMemo(() => new Set(activeRays.map(r => r.key)), [activeRays]);

  const activeSectorName = useMemo(() => {
    if (!nebulae.length) return "CLAP 512-D GALAXY";
    const refPt = hover || selected;
    if (!refPt) return "CLAP 512-D GALAXY";
    let best = nebulae[0];
    let bestD = Infinity;
    for (const n of nebulae) {
      const d = Math.hypot(refPt.umap_x - n.x, refPt.umap_y - n.y);
      if (d < bestD) {
        bestD = d;
        best = n;
      }
    }
    return best.name;
  }, [hover, selected, nebulae]);

  async function pushStarToBacklog(star) {
    if (!star || !needToListenPlaylist?.id) return;
    setPushing(true);
    setStarToast("");
    try {
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(needToListenPlaylist.id)}/add-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          canonical_album_key: star.key,
          artist: star.artist,
          album: star.album,
        }),
      });
      const d = await res.json();
      if (res.ok) {
        setStarToast(`✓ Added ${star.album} (${d.tracks_added} trk) → ${needToListenPlaylist.name}`);
        onPlaylistMutated?.();
      } else {
        setStarToast(d.detail || "Could not add album to Spotify");
      }
    } finally {
      setPushing(false);
    }
  }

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

    // 2. Parallax deep-field dust stars
    for (let i = 0; i < DUST_STARS.length; i++) {
      const ds = DUST_STARS[i];
      const px = (((ds.fx * w + pan.x * 0.22) % w) + w) % w;
      const py = (((ds.fy * h + pan.y * 0.22) % h) + h) % h;
      ctx.beginPath();
      ctx.arc(px, py, ds.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${ds.tint},${ds.alpha})`;
      ctx.fill();
    }

    // 3. Translucent Nebula density clouds
    if (nebulaOn && nebulae.length) {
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

    // 4. Subtle celestial crosshairs
    ctx.strokeStyle = "rgba(148,163,184,0.065)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(w / 2 + pan.x, 0);
    ctx.lineTo(w / 2 + pan.x, h);
    ctx.moveTo(0, h / 2 + pan.y);
    ctx.lineTo(w, h / 2 + pan.y);
    ctx.stroke();

    // 5. Constellation Connection Rays (CLAP solid indigo, Scene dashed emerald)
    const selPt = selected && byKey.get(selected.key);
    if (selPt) {
      const orig = toXY(selPt, w, h);
      activeRays.forEach((ray, i) => {
        const tgt = byKey.get(ray.key);
        if (!tgt) return;
        const dst = toXY(tgt, w, h);
        const isHot = hoverRayKey === ray.key || hover?.key === ray.key;
        ctx.save();
        ctx.beginPath();
        ctx.moveTo(orig.x, orig.y);
        ctx.lineTo(dst.x, dst.y);
        if (ray.layer === "clap") {
          ctx.strokeStyle = isHot ? "#e0e7ff" : "#818cf8";
          ctx.setLineDash([]);
        } else {
          ctx.strokeStyle = isHot ? "#d1fae5" : "#34d399";
          ctx.setLineDash([6, 4]);
        }
        ctx.globalAlpha = isHot ? 0.96 : Math.max(0.24, 0.66 - (i % 10) * 0.04);
        ctx.lineWidth = isHot ? 2.2 : 1.25;
        ctx.stroke();
        ctx.restore();
      });
    }

    // 6. Spectral Stars + Undiscovered Pulsars + Starlight Audio Ripple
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
      const dim = Boolean(selected && !isSel && !isConn && !isHov && !isPlayingStar);

      const baseScale = Math.min(1.45, 0.92 + Math.log1p(zoom) * 0.25);
      const giantBoost = p.plays >= 120 ? 1.35 : p.plays >= 40 ? 1.12 : 1.0;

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

      if (p.unheard) {
        const r = (isSel ? 7.5 : isHov ? 6.5 : isConn ? 5.2 : 3.2) * baseScale;
        const glowR = r * (isSel ? 3.8 : isConn || isHov ? 3.0 : 2.3);
        const g = ctx.createRadialGradient(x, y, 0, x, y, glowR);
        g.addColorStop(0, `rgba(16,185,129,${dim ? 0.14 : 0.45})`);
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
        ctx.globalAlpha = dim ? 0.32 : 0.96;
        ctx.fillRect(-r / 2, -r / 2, r, r);
        if (isSel || isHov || isConn) {
          ctx.strokeStyle = isSel || isHov ? "#ffffff" : "#6ee7b7";
          ctx.lineWidth = isSel || isHov ? 1.6 : 1.1;
          ctx.strokeRect(-r / 2, -r / 2, r, r);
        }
        ctx.restore();
      } else {
        const r = (isSel ? 6.2 : isHov ? 5.4 : isConn ? 4.4 : p.is_fav ? 3.6 : 2.5) * baseScale * giantBoost;
        const glowRgb = isPlayingStar
          ? "56,189,248"
          : isSel
            ? "129,140,248"
            : p.is_fav
              ? "245,158,11"
              : "96,165,250";
        const glowR = r * (isSel || isPlayingStar ? 4.4 : p.is_fav ? 3.2 : 2.5);
        const g = ctx.createRadialGradient(x, y, 0, x, y, glowR);
        g.addColorStop(0, `rgba(${glowRgb},${dim ? 0.14 : isSel ? 0.62 : 0.42})`);
        g.addColorStop(1, `rgba(${glowRgb},0)`);
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(x, y, glowR, 0, Math.PI * 2);
        ctx.fill();

        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fillStyle = isPlayingStar ? "#38bdf8" : isSel ? "#c7d2fe" : p.is_fav ? "#fbbf24" : "#60a5fa";
        ctx.globalAlpha = dim ? 0.34 : 0.96;
        ctx.fill();

        if (!dim && (p.is_fav || isSel || isHov || isConn || isPlayingStar)) {
          ctx.beginPath();
          ctx.arc(x, y, Math.max(1.1, r * 0.42), 0, Math.PI * 2);
          ctx.fillStyle = "#ffffff";
          ctx.globalAlpha = 0.92;
          ctx.fill();
        }

        if (p.owned_vault || p.seen_live || isSel || isHov || isConn) {
          ctx.beginPath();
          ctx.arc(x, y, r + (p.owned_vault ? 1.8 : 0.8), 0, Math.PI * 2);
          ctx.strokeStyle = isSel || isHov ? "#ffffff" : p.owned_vault ? "#fbbf24" : p.seen_live ? "#f472b6" : "#c7d2fe";
          ctx.lineWidth = isSel || isHov ? 1.6 : p.owned_vault ? 1.5 : 1.1;
          ctx.globalAlpha = dim ? 0.25 : 0.92;
          ctx.stroke();
        }
      }

      if ((filter === "owned" && p.owned_vault) || (zoom >= 2.8 && (isSel || isHov || isConn || p.is_fav || p.unheard || p.owned_vault))) {
        deepLabels.push({ x, y, text: p.artist, priority: isSel ? 3 : p.owned_vault ? 2.5 : isConn ? 2 : 1, unheard: p.unheard });
      }
    });

    // 7. Crisp Nebula Sector Labels drawn ABOVE star halos
    if (nebulaOn && zoom < 2.5) {
      const labelAlpha = Math.max(0, Math.min(0.68, (2.45 - zoom) * 0.48));
      if (labelAlpha > 0.03) {
        ctx.save();
        ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
        ctx.textAlign = "center";
        ctx.shadowColor = "rgba(6,9,19,0.92)";
        ctx.shadowBlur = 6;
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

    // 8. Collision-culled deep zoom star labels
    if (deepLabels.length) {
      deepLabels.sort((a, b) => b.priority - a.priority);
      const placed = [];
      ctx.save();
      ctx.font = "500 10px ui-sans-serif, system-ui, sans-serif";
      ctx.textAlign = "left";
      for (const lbl of deepLabels) {
        if (placed.length >= 16) break;
        if (placed.some(o => Math.abs(o.x - lbl.x) < 76 && Math.abs(o.y - lbl.y) < 16)) continue;
        placed.push(lbl);
        ctx.fillStyle = lbl.unheard ? "rgba(167,243,208,0.82)" : "rgba(226,232,240,0.78)";
        ctx.fillText(lbl.text, lbl.x + 9, lbl.y + 3);
      }
      ctx.restore();
    }

    // 9. Astronomer's Hover Reticle
    const retPt = hover || (hoverRayKey && byKey.get(hoverRayKey));
    if (retPt) {
      const { x, y } = toXY(retPt, w, h);
      const rr = 14;
      ctx.save();
      ctx.strokeStyle = "rgba(224,231,255,0.75)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(x, y, rr, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(x - rr - 4, y); ctx.lineTo(x - rr + 3, y);
      ctx.moveTo(x + rr - 3, y); ctx.lineTo(x + rr + 4, y);
      ctx.moveTo(x, y - rr - 4); ctx.lineTo(x, y - rr + 3);
      ctx.moveTo(x, y + rr - 3); ctx.lineTo(x, y + rr + 4);
      ctx.stroke();
      ctx.restore();
    }

    ctx.globalAlpha = 1;
  }, [visible, zoom, pan, selected, hover, hoverRayKey, activeRays, connectedKeys, byKey, nebulae, nebulaOn, pulsePhase, nowPlaying, isPlaying]);

  function findHit(e) {
    const cv = canvasRef.current;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    let best = null;
    let bestD = 13 * 13;
    for (const p of visible) {
      const xy = toXY(p, rect.width, rect.height);
      const d = (xy.x - mx) ** 2 + (xy.y - my) ** 2;
      if (d < bestD) {
        bestD = d;
        best = p;
      }
    }
    return best;
  }

  return (
    <div className="space-y-3">
      {/* Lean Top Bar: Warp Search + Star Filter + Nebulae & Zoom */}
      <div className="sl-panel flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 sl-muted absolute left-2.5 top-2" />
            <input
              value={searchQ}
              onChange={e => setSearchQ(e.target.value)}
              placeholder="Warp to star..."
              className="sl-input pl-7 pr-2.5 py-1 w-52"
            />
            {searchHits.length > 0 && (
              <div className="sl-panel absolute left-0 top-full mt-1 w-64 max-h-60 overflow-y-auto shadow-xl z-30">
                {searchHits.map(h => (
                  <button
                    key={h.key}
                    onClick={() => warpToStar(h)}
                    className="w-full text-left px-2.5 py-1.5 hover:bg-[var(--sl-surface-2)] border-b sl-divider last:border-0"
                  >
                    <div className="font-medium truncate">{h.artist}</div>
                    <div className="text-[11px] sl-muted truncate">
                      {h.album} ({h.year || ""})
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="sl-pill-bar flex flex-wrap items-center p-0.5">
            {[
              ["all", "All"],
              ["owned", "Owned"],
              ["fav", "Favs"],
              ["unheard", "Unheard"],
              ["live", "Live"],
              ["evergreen", "Evergreens"],
              ["grower", "Growers"],
              ["flash", "Flash"],
            ].map(([k, lbl]) => (
              <button
                key={k}
                onClick={() => setFilter(k)}
                className="px-2.5 py-1 rounded text-[11px] font-medium transition"
                style={
                  filter === k
                    ? k === "evergreen" || k === "owned"
                      ? { background: "var(--sl-accent-2)", color: "#14110F" }
                      : k === "grower"
                        ? { background: "var(--sl-good)", color: "var(--sl-good-fg)" }
                        : k === "flash"
                          ? { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" }
                          : { background: "var(--sl-surface-2)", color: "var(--sl-text)" }
                    : { color: "var(--sl-muted)" }
                }
              >
                {lbl}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            onClick={() => setNebulaOn(v => !v)}
            className="px-2 py-1 rounded border text-[11px] flex items-center gap-1 transition"
            style={
              nebulaOn
                ? { borderColor: "var(--sl-accent-border)", background: "var(--sl-accent-soft)", color: "var(--sl-accent)" }
                : { borderColor: "var(--sl-border)", color: "var(--sl-muted)" }
            }
          >
            <Sparkles className="w-3 h-3" /> Nebulae
          </button>
          <button onClick={() => setZoom(z => Math.min(8, z * 1.3))} className="sl-btn-ghost p-1" title="Zoom In">
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button onClick={() => setZoom(z => Math.max(0.7, z / 1.3))} className="sl-btn-ghost p-1" title="Zoom Out">
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => {
              setZoom(1);
              setPan({ x: 0, y: 0 });
            }}
            className="sl-btn-ghost p-1"
            title="Reset Camera"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Cosmic Canvas */}
        <div
          className="lg:col-span-8 relative rounded-xl border border-slate-800/90 overflow-hidden shadow-2xl"
          style={{ height: 580 }}
        >
          <canvas
            ref={canvasRef}
            className="w-full h-full cursor-grab active:cursor-grabbing"
            onWheel={e => {
              e.preventDefault();
              setZoom(z => Math.max(0.7, Math.min(8, z * (e.deltaY < 0 ? 1.15 : 0.87))));
            }}
            onMouseDown={e => {
              if (flyRef.current) {
                cancelAnimationFrame(flyRef.current);
                flyRef.current = null;
              }
              dragRef.current = { dragging: true, sx: e.clientX, sy: e.clientY, px: pan.x, py: pan.y };
            }}
            onMouseUp={e => {
              const moved = Math.hypot(e.clientX - dragRef.current.sx, e.clientY - dragRef.current.sy);
              dragRef.current.dragging = false;
              if (moved < 5) {
                const h = findHit(e);
                if (h) setSelected(h);
              }
            }}
            onMouseMove={e => {
              if (dragRef.current.dragging) {
                setPan({
                  x: dragRef.current.px + (e.clientX - dragRef.current.sx),
                  y: dragRef.current.py + (e.clientY - dragRef.current.sy),
                });
              } else {
                setHover(findHit(e));
              }
            }}
            onMouseLeave={() => {
              dragRef.current.dragging = false;
              setHover(null);
            }}
          />

          {hover && (
            <div className="pointer-events-none absolute top-3 left-3 px-3 py-2 rounded-lg bg-[#0b101d]/92 backdrop-blur-md border border-indigo-500/30 text-xs max-w-xs flex items-center gap-2.5 shadow-xl">
              {hover.cover_url && (
                <img src={hover.cover_url} alt="" className="w-10 h-10 rounded object-cover border border-slate-700 shrink-0" />
              )}
              <div className="min-w-0">
                <div className="font-semibold truncate text-slate-100">
                  {hover.artist} — {hover.album}
                </div>
                <div className="text-slate-400 font-mono text-[11px] truncate">
                  {hover.year || ""} · {hover.unheard ? "UNHEARD PULSAR" : `${hover.plays} plays`}
                  {hover.owned_vault ? ` · OWNED (${hover.vault_format || "Vault"})` : ""}
                  {hover.seen_live ? " · Seen Live" : ""}
                </div>
              </div>
            </div>
          )}

          <div className="pointer-events-none absolute bottom-3 left-3 px-2.5 py-1 rounded-md bg-[#060913]/80 backdrop-blur-sm border border-slate-800/80 text-[10px] font-mono tracking-wider text-slate-400 flex items-center gap-2.5">
            <span className="text-indigo-300">MAG {zoom.toFixed(1)}×</span>
            <span className="text-slate-600">·</span>
            <span>{visible.length} STARS</span>
            <span className="text-slate-600">·</span>
            <span className="text-slate-300">{activeSectorName}</span>
          </div>
        </div>

        {/* Selected Star & Constellation Inspector */}
        <div className="lg:col-span-4 sl-panel p-3.5 flex flex-col overflow-hidden" style={{ height: 580 }}>
          {selected ? (
            <>
              <div className="flex gap-3 pb-3 border-b sl-divider shrink-0">
                {selected.cover_url ? (
                  <img src={hiResCover(selected.cover_url)} alt="" className="w-16 h-16 sl-sleeve object-cover border sl-divider shrink-0" />
                ) : (
                  <div className="w-16 h-16 sl-sleeve border sl-divider shrink-0" style={{ background: "var(--sl-surface-2)" }} />
                )}
                <div className="min-w-0 flex-1">
                  <div className="text-[11px] sl-mono flex items-center gap-1.5 flex-wrap" style={{ color: "var(--sl-accent)" }}>
                    <span>
                      {selected.unheard
                        ? "UNHEARD PULSAR (0 PLAYS)"
                        : selected.archetype && selected.archetype !== "Unheard"
                          ? `${selected.archetype.toUpperCase()} · ${selected.plays}P`
                          : selected.is_fav
                            ? "GIANT STAR · FAVORITE"
                            : "HEARD"}
                    </span>
                    {selected.owned_vault && (
                      <span
                        className="px-1.5 py-0 rounded text-[10px]"
                        style={{ background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)", border: "1px solid var(--sl-accent-2-border)" }}
                      >
                        OWNED · {selected.vault_format || "VAULT"}
                      </span>
                    )}
                  </div>
                  <div className="sl-display text-sm font-semibold truncate">{selected.artist}</div>
                  <div className="text-xs sl-text-soft truncate">
                    {selected.album} ({selected.year || ""})
                  </div>
                  <div className="flex flex-wrap gap-1.5 mt-2">
                    <button onClick={() => onPlay?.(selected)} className="sl-btn-accent flex items-center gap-1 text-[11px] px-2 py-0.5">
                      <Play className="w-3 h-3" /> {selected.owned_vault ? "Play Vault" : "Preview"}
                    </button>
                    {needToListenPlaylist && (
                      <button
                        disabled={pushing}
                        onClick={() => pushStarToBacklog(selected)}
                        className="flex items-center gap-1 text-[11px] px-2 py-0.5 rounded border disabled:opacity-45"
                        style={{ borderColor: "var(--sl-good-border)", background: "var(--sl-good-soft)", color: "var(--sl-good)" }}
                        title={`Append full album to ${needToListenPlaylist.name}`}
                      >
                        <Send className="w-3 h-3" /> {pushing ? "Adding..." : "+ Backlog"}
                      </button>
                    )}
                    {onSeedDiscover && (
                      <button
                        onClick={() => onSeedDiscover({ key: selected.key, label: `${selected.artist} — ${selected.album}` })}
                        className="flex items-center gap-1 text-[11px] px-2 py-0.5 rounded border"
                        style={{ borderColor: "var(--sl-accent-2-border)", background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)" }}
                        title="Find unheard albums closest to this sound in Discover"
                      >
                        <Sparkles className="w-3 h-3" /> More like
                      </button>
                    )}
                    <a
                      href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${selected.artist} ${selected.album}`)}&searchtype=l`}
                      target="_blank"
                      rel="noreferrer"
                      className="sl-btn-ghost sl-mono text-[11px] px-2 py-0.5"
                    >
                      RYM
                    </a>
                    <a
                      href={`https://bandcamp.com/search?q=${encodeURIComponent(`${selected.artist} ${selected.album}`)}&item_type=a`}
                      target="_blank"
                      rel="noreferrer"
                      className="sl-btn-ghost sl-mono text-[11px] px-2 py-0.5"
                    >
                      BC
                    </a>
                  </div>
                </div>
              </div>

              {starToast && (
                <div
                  className="mt-2 sl-mono text-[11px] px-2.5 py-1.5 rounded shrink-0"
                  style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
                >
                  {starToast}
                </div>
              )}

              <div className="py-2 text-xs font-medium sl-text-soft flex items-center justify-between shrink-0">
                <span>CLAP &amp; Scene Neighbors ({activeRays.length})</span>
                <span className="text-[11px] sl-muted">Click to warp</span>
              </div>

              <div className="flex-1 min-h-0 overflow-y-auto space-y-1.5 pr-1 pb-2">
                {activeRays.length === 0 ? (
                  <div className="text-xs sl-muted py-8 text-center">No constellation neighbors for this star.</div>
                ) : (
                  activeRays.map((ray, idx) => {
                    const badgeStyle =
                      ray.layer === "clap"
                        ? { background: "var(--sl-info-soft)", color: "var(--sl-info)", borderColor: "var(--sl-info-border)" }
                        : { background: "var(--sl-good-soft)", color: "var(--sl-good)", borderColor: "var(--sl-good-border)" };
                    const pt = byKey.get(ray.key);
                    return (
                      <div
                        key={`${ray.layer}-${ray.key}-${idx}`}
                        onMouseEnter={() => setHoverRayKey(ray.key)}
                        onMouseLeave={() => setHoverRayKey(null)}
                        onClick={() => pt && warpToStar(pt)}
                        className="sl-panel-sub p-2 hover:border-[var(--sl-accent)] cursor-pointer flex items-center justify-between gap-2 transition"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium truncate">
                            {ray.artist} <span className="sl-muted font-normal">— {ray.album}</span>
                          </div>
                          <div className="flex items-center gap-1.5 mt-0.5 text-[11px]">
                            <span className="px-1.5 py-0 rounded border sl-mono" style={badgeStyle}>
                              {ray.reason}
                            </span>
                            {ray.unheard && (
                              <span className="sl-mono" style={{ color: "var(--sl-good)" }}>
                                UNHEARD
                              </span>
                            )}
                          </div>
                        </div>
                        {pt && (
                          <button
                            onClick={e => {
                              e.stopPropagation();
                              onPlay?.(pt);
                            }}
                            className="sl-btn-ghost p-1.5 hover:text-[var(--sl-accent)] shrink-0"
                            title="Play 30s Preview"
                          >
                            <Play className="w-3 h-3" />
                          </button>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </>
          ) : (
            <div className="text-xs sl-muted py-16 text-center">Click any star to reveal its constellation neighbors.</div>
          )}
        </div>
      </div>
    </div>
  );
}
