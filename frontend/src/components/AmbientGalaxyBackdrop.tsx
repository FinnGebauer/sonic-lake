/**
 * Ambient Living Galaxy Backdrop — renders Finn's 512-D CLAP UMAP starfield softly behind
 * the entire app. Whenever an album plays (Vault or preview), the camera smoothly glides
 * to that record's star, illuminating its nearest sonic neighbors and pulsing gently.
 *
 * Performance: automatically stops `requestAnimationFrame` (0% CPU) once the camera
 * settles and playback is paused, and fades out when the full Starfield lens is active.
 */

import { useEffect, useRef } from "react";
import type { NowPlayingState } from "../hooks/useAudioPlayer";

interface RawUniversePoint {
  key: string;
  artist: string;
  artist_norm?: string;
  album: string;
  umap_x: number;
  umap_y: number;
  owned_vault?: boolean;
  is_fav?: boolean;
  in_musicdb?: boolean;
  plays?: number;
}

interface StarPoint {
  key: string;
  artistLower: string;
  nx: number; // normalized [-1, 1]
  ny: number; // normalized [-1, 1]
  r: number;
  color: string;
  alpha: number;
}

interface AmbientGalaxyBackdropProps {
  nowPlaying: NowPlayingState | null;
  isPlaying: boolean;
  enabled: boolean;
  dimmed?: boolean;
}

let cachedStars: StarPoint[] | null = null;
let inflightStars: Promise<StarPoint[]> | null = null;

function normalizeStars(raw: RawUniversePoint[]): StarPoint[] {
  if (!raw.length) return [];
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  for (const p of raw) {
    if (p.umap_x < minX) minX = p.umap_x;
    if (p.umap_x > maxX) maxX = p.umap_x;
    if (p.umap_y < minY) minY = p.umap_y;
    if (p.umap_y > maxY) maxY = p.umap_y;
  }
  const spanX = Math.max(0.001, maxX - minX);
  const spanY = Math.max(0.001, maxY - minY);
  const cx = (minX + maxX) / 2;
  const cy = (minY + maxY) / 2;
  const scale = Math.max(spanX, spanY) / 2;

  return raw.map(p => {
    const owned = Boolean(p.owned_vault);
    const fav = Boolean(p.is_fav);
    const mdb = Boolean(p.in_musicdb);
    let color = "#9A9288";
    let r = 1.05;
    let alpha = 0.24;
    if (owned) {
      color = "#D9A441";
      r = 1.65;
      alpha = 0.55;
    } else if (fav) {
      color = "#E07A3A";
      r = 1.5;
      alpha = 0.45;
    } else if (mdb) {
      color = "#7CB5D2";
      r = 1.25;
      alpha = 0.34;
    }
    return {
      key: p.key,
      artistLower: (p.artist_norm || p.artist || "").toLowerCase(),
      nx: (p.umap_x - cx) / scale,
      ny: (p.umap_y - cy) / scale,
      r,
      color,
      alpha,
    };
  });
}

async function loadStars(): Promise<StarPoint[]> {
  if (cachedStars) return cachedStars;
  if (!inflightStars) {
    inflightStars = fetch("/api/universe")
      .then(r => (r.ok ? r.json() : { points: [] }))
      .then((d: { points?: RawUniversePoint[] }) => {
        cachedStars = normalizeStars(d.points || []);
        return cachedStars;
      })
      .catch(() => []);
  }
  return inflightStars;
}

export default function AmbientGalaxyBackdrop({
  nowPlaying,
  isPlaying,
  enabled,
  dimmed = false,
}: AmbientGalaxyBackdropProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const starsRef = useRef<StarPoint[]>([]);
  const activeStarRef = useRef<StarPoint | null>(null);
  const neighborsRef = useRef<StarPoint[]>([]);
  const camRef = useRef({ x: 0, y: 0, zoom: 1.05 });
  const targetRef = useRef({ x: 0, y: 0, zoom: 1.05 });
  const playingRef = useRef(isPlaying);
  const rafRef = useRef<number | null>(null);
  const wakeRef = useRef<(() => void) | null>(null);

  playingRef.current = isPlaying;

  const findTargetStar = (stars: StarPoint[], np: NowPlayingState | null): StarPoint | null => {
    if (!np || !stars.length) return null;
    const exact = stars.find(s => s.key === np.key);
    if (exact) return exact;
    const artLower = (np.artist || "").toLowerCase().trim();
    if (!artLower) return null;
    return stars.find(s => s.artistLower === artLower) || null;
  };

  const updateTarget = (stars: StarPoint[], np: NowPlayingState | null) => {
    const match = findTargetStar(stars, np);
    activeStarRef.current = match;
    if (match) {
      targetRef.current = { x: match.nx, y: match.ny, zoom: 1.75 };
      // Pick 6 closest UMAP neighbors for gentle constellation threads
      const ranked = stars
        .filter(s => s !== match)
        .map(s => {
          const dx = s.nx - match.nx;
          const dy = s.ny - match.ny;
          return { s, d2: dx * dx + dy * dy };
        })
        .sort((a, b) => a.d2 - b.d2)
        .slice(0, 6)
        .map(x => x.s);
      neighborsRef.current = ranked;
    } else {
      targetRef.current = { x: 0, y: 0, zoom: 1.05 };
      neighborsRef.current = [];
    }
    wakeRef.current?.();
  };

  // Load universe points once
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    void loadStars().then(stars => {
      if (!alive) return;
      starsRef.current = stars;
      updateTarget(stars, nowPlaying);
    });
    return () => {
      alive = false;
    };
  }, [enabled]);

  // Re-target camera whenever nowPlaying changes
  useEffect(() => {
    if (!enabled) return;
    updateTarget(starsRef.current, nowPlaying);
  }, [enabled, nowPlaying?.key, nowPlaying?.artist]);

  // Wake animation loop when play/pause flips
  useEffect(() => {
    if (enabled) wakeRef.current?.();
  }, [enabled, isPlaying, dimmed]);

  // Canvas draw loop (auto-sleeps at 0% CPU when settled & paused)
  useEffect(() => {
    if (!enabled) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let width = 0;
    let height = 0;
    let dpr = 1;

    const resize = () => {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      startLoop();
    };

    const drawFrame = (ts: number) => {
      rafRef.current = null;
      const cam = camRef.current;
      const tgt = targetRef.current;

      const dx = tgt.x - cam.x;
      const dy = tgt.y - cam.y;
      const dz = tgt.zoom - cam.zoom;
      const moving = Math.abs(dx) > 0.0005 || Math.abs(dy) > 0.0005 || Math.abs(dz) > 0.0008;

      if (moving) {
        cam.x += dx * 0.045;
        cam.y += dy * 0.045;
        cam.zoom += dz * 0.045;
      } else {
        cam.x = tgt.x;
        cam.y = tgt.y;
        cam.zoom = tgt.zoom;
      }

      ctx.clearRect(0, 0, width, height);

      // Subtle warm analog cosmic glow anchored slightly right of the sidebar rail
      const centerX = width * 0.56;
      const centerY = height * 0.48;
      const baseScale = Math.min(width, height) * 0.44 * cam.zoom;

      const bgGrad = ctx.createRadialGradient(
        centerX,
        centerY,
        12,
        centerX,
        centerY,
        Math.max(width, height) * 0.65
      );
      bgGrad.addColorStop(0, "rgba(224, 122, 58, 0.055)");
      bgGrad.addColorStop(0.45, "rgba(124, 181, 210, 0.025)");
      bgGrad.addColorStop(1, "rgba(20, 18, 16, 0)");
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, width, height);

      const toScreen = (nx: number, ny: number): [number, number] => [
        centerX + (nx - cam.x) * baseScale,
        centerY + (ny - cam.y) * baseScale,
      ];

      const stars = starsRef.current;
      for (let i = 0; i < stars.length; i++) {
        const s = stars[i];
        const [sx, sy] = toScreen(s.nx, s.ny);
        if (sx < -8 || sx > width + 8 || sy < -8 || sy > height + 8) continue;
        ctx.globalAlpha = s.alpha;
        ctx.fillStyle = s.color;
        ctx.beginPath();
        ctx.arc(sx, sy, s.r, 0, Math.PI * 2);
        ctx.fill();
      }

      const active = activeStarRef.current;
      if (active) {
        const [ax, ay] = toScreen(active.nx, active.ny);
        const pulse = playingRef.current ? 0.5 + 0.5 * Math.sin(ts * 0.0024) : 0.25;

        // Soft constellation rays to nearest CLAP neighbors
        ctx.lineWidth = 0.8;
        for (const nb of neighborsRef.current) {
          const [bx, by] = toScreen(nb.nx, nb.ny);
          ctx.globalAlpha = 0.14 + pulse * 0.08;
          ctx.strokeStyle = "#D9A441";
          ctx.beginPath();
          ctx.moveTo(ax, ay);
          ctx.lineTo(bx, by);
          ctx.stroke();

          ctx.globalAlpha = 0.5;
          ctx.fillStyle = "#F3EFE6";
          ctx.beginPath();
          ctx.arc(bx, by, 1.8, 0, Math.PI * 2);
          ctx.fill();
        }

        // Expanding starlight ripple when actively playing
        const haloR = 26 + pulse * 24;
        const halo = ctx.createRadialGradient(ax, ay, 2, ax, ay, haloR);
        halo.addColorStop(0, "rgba(217, 164, 65, 0.55)");
        halo.addColorStop(0.45, "rgba(224, 122, 58, 0.18)");
        halo.addColorStop(1, "rgba(224, 122, 58, 0)");
        ctx.globalAlpha = 1;
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(ax, ay, haloR, 0, Math.PI * 2);
        ctx.fill();

        // Bright beacon core
        ctx.globalAlpha = 0.95;
        ctx.fillStyle = "#F3EFE6";
        ctx.beginPath();
        ctx.arc(ax, ay, 3.2 + pulse * 0.8, 0, Math.PI * 2);
        ctx.fill();
      }

      ctx.globalAlpha = 1;

      if (moving || (playingRef.current && active)) {
        rafRef.current = window.requestAnimationFrame(drawFrame);
      }
    };

    const startLoop = () => {
      if (rafRef.current == null) {
        rafRef.current = window.requestAnimationFrame(drawFrame);
      }
    };

    wakeRef.current = startLoop;
    resize();
    window.addEventListener("resize", resize);
    return () => {
      wakeRef.current = null;
      window.removeEventListener("resize", resize);
      if (rafRef.current != null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [enabled]);

  if (!enabled) return null;

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="fixed inset-0 pointer-events-none z-0 transition-opacity duration-500"
      style={{ opacity: dimmed ? 0 : 0.92 }}
    />
  );
}
