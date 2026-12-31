import { useEffect, useMemo, useRef, useState } from "react";
import { Compass, Disc3, Pause, Play, Sparkles, X } from "lucide-react";
import type { NowPlayingState, PlayableAlbumLike } from "../hooks/useAudioPlayer";
import { hiResCover } from "../utils/coverUrl.js";

interface UniverseStar {
  key: string;
  artist: string;
  artist_norm?: string;
  album: string;
  umap_x: number;
  umap_y: number;
  owned_vault?: boolean;
  is_fav?: boolean;
  in_musicdb?: boolean;
}

interface NeighborItem {
  key: string;
  artist: string;
  album: string;
  year: number;
  unheard: boolean;
  score: number;
  layer: "clap" | "scene";
  reason: string;
  owned_vault?: boolean;
  vault_album_id?: string | null;
  vault_lossless?: boolean;
}

interface NeighborsResponse {
  key: string;
  resolved_key?: string | null;
  used_artist_proxy?: boolean;
  clap: NeighborItem[];
  scene: NeighborItem[];
}

interface NowPlayingStarDrawerProps {
  open: boolean;
  onClose: () => void;
  nowPlaying: NowPlayingState | null;
  isPlaying: boolean;
  onPlay?: (item: PlayableAlbumLike, trackIdx?: number) => void;
  onOpenFullStarfield?: (artist: string) => void;
}

let cachedUniverse: UniverseStar[] | null = null;
let inflightUniverse: Promise<UniverseStar[]> | null = null;

function loadUniverse(): Promise<UniverseStar[]> {
  if (cachedUniverse) return Promise.resolve(cachedUniverse);
  if (!inflightUniverse) {
    inflightUniverse = fetch("/api/universe")
      .then(r => (r.ok ? r.json() : { points: [] }))
      .then((d: { points?: UniverseStar[] }) => {
        cachedUniverse = d.points || [];
        return cachedUniverse;
      })
      .catch(() => []);
  }
  return inflightUniverse;
}

export default function NowPlayingStarDrawer({
  open,
  onClose,
  nowPlaying,
  isPlaying,
  onPlay,
  onOpenFullStarfield,
}: NowPlayingStarDrawerProps) {
  const [stars, setStars] = useState<UniverseStar[]>(cachedUniverse || []);
  const [neighbors, setNeighbors] = useState<NeighborsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [hoveredKey, setHoveredKey] = useState<string | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) return;
    if (!stars.length) {
      void loadUniverse().then(setStars);
    }
  }, [open, stars.length]);

  useEffect(() => {
    if (!open || !nowPlaying?.key) {
      setNeighbors(null);
      return;
    }
    let alive = true;
    setLoading(true);
    fetch(`/api/neighbors?key=${encodeURIComponent(nowPlaying.key)}&top_k=8`)
      .then(r => (r.ok ? r.json() : null))
      .then((d: NeighborsResponse | null) => {
        if (alive) setNeighbors(d);
      })
      .catch(() => {
        if (alive) setNeighbors(null);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open, nowPlaying?.key]);

  const starByKey = useMemo(() => {
    const map = new Map<string, UniverseStar>();
    for (const s of stars) map.set(s.key, s);
    return map;
  }, [stars]);

  const centerStar = useMemo(() => {
    if (!nowPlaying) return null;
    if (neighbors?.resolved_key && starByKey.has(neighbors.resolved_key)) {
      return starByKey.get(neighbors.resolved_key) || null;
    }
    if (starByKey.has(nowPlaying.key)) {
      return starByKey.get(nowPlaying.key) || null;
    }
    const artLower = (nowPlaying.artist || "").toLowerCase().trim();
    return stars.find(s => (s.artist_norm || s.artist || "").toLowerCase() === artLower) || null;
  }, [neighbors?.resolved_key, nowPlaying, starByKey, stars]);

  // Draw zoomed mini-constellation canvas centered on the playing star
  useEffect(() => {
    if (!open) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = canvas.clientWidth || 412;
    const height = canvas.clientHeight || 220;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    let rafId: number | null = null;

    const clapList = neighbors?.clap || [];
    const sceneList = neighbors?.scene || [];
    const connected = [...clapList, ...sceneList];

    // Compute local viewport span covering centerStar + its connected neighbors
    let cx = centerStar?.umap_x ?? 0;
    let cy = centerStar?.umap_y ?? 0;
    let maxDist = 1.6;
    if (centerStar) {
      for (const nb of connected) {
        const pt = starByKey.get(nb.key);
        if (!pt) continue;
        const d = Math.hypot(pt.umap_x - cx, pt.umap_y - cy);
        if (d > maxDist) maxDist = d;
      }
      maxDist = Math.min(maxDist * 1.28, 7.5);
    }

    const toXY = (ux: number, uy: number): [number, number] => {
      const scale = Math.min(width, height) * 0.43 / Math.max(0.5, maxDist);
      return [width / 2 + (ux - cx) * scale, height / 2 + (uy - cy) * scale];
    };

    const render = (ts: number) => {
      ctx.clearRect(0, 0, width, height);

      // Deep warm cosmic backdrop
      const grad = ctx.createRadialGradient(width / 2, height / 2, 6, width / 2, height / 2, width * 0.65);
      grad.addColorStop(0, "rgba(217, 164, 65, 0.14)");
      grad.addColorStop(0.55, "rgba(20, 18, 16, 0.85)");
      grad.addColorStop(1, "#0E0C0A");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, width, height);

      if (!centerStar) {
        ctx.fillStyle = "#9A9288";
        ctx.font = '12px ui-monospace, "SF Mono", Menlo, monospace';
        ctx.textAlign = "center";
        ctx.fillText("Not yet CLAP-embedded — showing Scene links below", width / 2, height / 2);
        return;
      }

      // Background stars in local field
      for (const s of stars) {
        const [sx, sy] = toXY(s.umap_x, s.umap_y);
        if (sx < -4 || sx > width + 4 || sy < -4 || sy > height + 4) continue;
        ctx.globalAlpha = s.owned_vault ? 0.42 : 0.18;
        ctx.fillStyle = s.owned_vault ? "#D9A441" : "#9A9288";
        ctx.beginPath();
        ctx.arc(sx, sy, s.owned_vault ? 1.5 : 1.0, 0, Math.PI * 2);
        ctx.fill();
      }

      const [ax, ay] = toXY(centerStar.umap_x, centerStar.umap_y);
      const pulse = isPlaying ? 0.5 + 0.5 * Math.sin(ts * 0.0032) : 0.25;

      // Connection rays + neighbor stars
      for (const nb of connected) {
        const pt = starByKey.get(nb.key);
        if (!pt) continue;
        const [bx, by] = toXY(pt.umap_x, pt.umap_y);
        const isHover = hoveredKey === nb.key;
        const isClap = nb.layer === "clap";
        const stroke = isClap ? "#E07A3A" : "#7CB5D2";

        ctx.globalAlpha = isHover ? 0.95 : hoveredKey ? 0.16 : 0.42;
        ctx.strokeStyle = stroke;
        ctx.lineWidth = isHover ? 2 : 1;
        ctx.beginPath();
        ctx.moveTo(ax, ay);
        ctx.lineTo(bx, by);
        ctx.stroke();

        ctx.globalAlpha = isHover ? 1 : 0.85;
        ctx.fillStyle = nb.owned_vault ? "#D9A441" : stroke;
        ctx.beginPath();
        ctx.arc(bx, by, isHover ? 4.2 : 2.8, 0, Math.PI * 2);
        ctx.fill();

        if (isHover) {
          ctx.globalAlpha = 0.98;
          ctx.fillStyle = "#F3EFE6";
          ctx.font = '11px -apple-system, BlinkMacSystemFont, sans-serif';
          ctx.textAlign = bx > width * 0.62 ? "right" : "left";
          const labelX = bx > width * 0.62 ? bx - 8 : bx + 8;
          ctx.fillText(`${nb.artist} — ${nb.album}`, labelX, Math.max(16, Math.min(height - 10, by + 3)));
        }
      }

      // Active star glow + core
      const halo = ctx.createRadialGradient(ax, ay, 2, ax, ay, 22 + pulse * 14);
      halo.addColorStop(0, "rgba(217, 164, 65, 0.75)");
      halo.addColorStop(0.5, "rgba(224, 122, 58, 0.22)");
      halo.addColorStop(1, "rgba(224, 122, 58, 0)");
      ctx.globalAlpha = 1;
      ctx.fillStyle = halo;
      ctx.beginPath();
      ctx.arc(ax, ay, 22 + pulse * 14, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#F3EFE6";
      ctx.beginPath();
      ctx.arc(ax, ay, 4 + pulse * 0.8, 0, Math.PI * 2);
      ctx.fill();

      if (isPlaying) {
        rafId = window.requestAnimationFrame(render);
      }
    };

    render(performance.now());
    return () => {
      if (rafId != null) window.cancelAnimationFrame(rafId);
    };
  }, [open, centerStar, stars, neighbors, hoveredKey, isPlaying, starByKey]);

  if (!open) return null;

  const renderNeighborRow = (nb: NeighborItem) => {
    const isCurrent = nowPlaying?.key === nb.key;
    const isClap = nb.layer === "clap";
    return (
      <div
        key={`${nb.layer}-${nb.key}`}
        onMouseEnter={() => setHoveredKey(nb.key)}
        onMouseLeave={() => setHoveredKey(null)}
        className="px-2.5 py-2 rounded border sl-divider flex items-center justify-between gap-2 transition hover:border-[var(--sl-border-strong)]"
        style={{ background: hoveredKey === nb.key ? "var(--sl-surface-2)" : "var(--sl-surface)" }}
      >
        <div className="min-w-0">
          <div className="text-xs font-medium truncate flex items-center gap-1.5">
            <span className="truncate">{nb.album}</span>
            {nb.year > 0 && <span className="sl-mono text-[10px] sl-muted shrink-0">({nb.year})</span>}
            {nb.owned_vault && (
              <span
                className="sl-mono text-[9px] px-1 py-0 rounded shrink-0"
                style={{ background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)" }}
              >
                {nb.vault_lossless ? "FLAC" : "Vault"}
              </span>
            )}
          </div>
          <div className="text-[11px] sl-muted truncate flex items-center gap-1.5">
            <span className="truncate">{nb.artist}</span>
            <span>·</span>
            <span
              className="sl-mono text-[10px] shrink-0"
              style={{ color: isClap ? "var(--sl-accent)" : "var(--sl-info)" }}
            >
              {nb.reason}
            </span>
          </div>
        </div>
        <button
          onClick={() =>
            onPlay?.({
              canonical_album_key: nb.key,
              artist: nb.artist,
              album: nb.album,
              owned_vault: nb.owned_vault,
              vault_album_id: nb.vault_album_id || undefined,
            })
          }
          className="sl-btn-accent p-1.5 shrink-0"
          title={nb.owned_vault ? "Play full lossless album from Vault" : "Audition 30s preview"}
        >
          {isCurrent && isPlaying ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
        </button>
      </div>
    );
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end"
      style={{ background: "rgba(4, 6, 12, 0.55)" }}
      onClick={onClose}
    >
      <div
        className="w-full max-w-[440px] h-full flex flex-col border-l sl-divider shadow-2xl overflow-hidden"
        style={{ background: "var(--sl-rail)" }}
        onClick={e => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-4 py-3.5 border-b sl-divider flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            {nowPlaying?.cover ? (
              <img
                src={hiResCover(nowPlaying.cover)}
                alt=""
                className="w-9 h-9 sl-sleeve object-cover border sl-divider shrink-0"
              />
            ) : (
              <div className="w-9 h-9 sl-sleeve sl-panel-sub flex items-center justify-center shrink-0">
                <Disc3 className="w-4 h-4 sl-muted" />
              </div>
            )}
            <div className="min-w-0">
              <div className="sl-display text-sm font-semibold truncate flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 shrink-0" style={{ color: "var(--sl-accent-2)" }} />
                <span className="truncate">{nowPlaying?.album || "Current Star"}</span>
              </div>
              <div className="text-[11px] sl-muted truncate">
                {nowPlaying?.artist || "Play an album to inspect its sonic neighborhood"}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {nowPlaying?.artist && onOpenFullStarfield && (
              <button
                onClick={() => {
                  onOpenFullStarfield(nowPlaying.artist);
                  onClose();
                }}
                className="sl-btn-ghost px-2 py-1 text-[11px] flex items-center gap-1"
                title="Open full interactive Observatory Starfield"
              >
                <Compass className="w-3 h-3" /> Full Map
              </button>
            )}
            <button onClick={onClose} className="sl-btn-ghost p-1.5" title="Close (Esc)">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {!nowPlaying ? (
            <div className="sl-panel p-8 text-center text-xs sl-muted">
              Play any album to see its star and sonic / scene connections here.
            </div>
          ) : (
            <>
              {/* Zoomed Mini-Constellation Canvas */}
              <div className="rounded-lg overflow-hidden border sl-divider relative">
                <canvas ref={canvasRef} className="w-full h-[220px] block" />
                {neighbors?.used_artist_proxy && centerStar && (
                  <div
                    className="absolute bottom-2 left-2 px-2 py-0.5 rounded sl-mono text-[10px]"
                    style={{ background: "rgba(16,14,12,0.85)", color: "var(--sl-muted)" }}
                  >
                    Using artist star: {centerStar.album}
                  </div>
                )}
              </div>

              {loading ? (
                <div className="text-center py-8 text-xs sl-muted">Mapping CLAP &amp; Scene connections…</div>
              ) : (
                <>
                  {/* 512-D CLAP Sonic Twins */}
                  <section className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="sl-mono text-[10px] uppercase tracking-wider" style={{ color: "var(--sl-accent)" }}>
                        Sonic Twins (CLAP 512-D)
                      </span>
                      <span className="sl-mono text-[10px] sl-muted">{neighbors?.clap?.length || 0}</span>
                    </div>
                    {neighbors?.clap?.length ? (
                      <div className="space-y-1.5">{neighbors.clap.map(renderNeighborRow)}</div>
                    ) : (
                      <div className="sl-panel-sub px-3 py-2 text-[11px] sl-muted">
                        No CLAP audio embedding for this album yet.
                      </div>
                    )}
                  </section>

                  {/* Scene Graph Connections */}
                  <section className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="sl-mono text-[10px] uppercase tracking-wider" style={{ color: "var(--sl-info)" }}>
                        Scene Connections (Labels · Bandmates · Producers)
                      </span>
                      <span className="sl-mono text-[10px] sl-muted">{neighbors?.scene?.length || 0}</span>
                    </div>
                    {neighbors?.scene?.length ? (
                      <div className="space-y-1.5">{neighbors.scene.map(renderNeighborRow)}</div>
                    ) : (
                      <div className="sl-panel-sub px-3 py-2 text-[11px] sl-muted">
                        No Scene Graph links indexed for {nowPlaying.artist}.
                      </div>
                    )}
                  </section>
                </>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
