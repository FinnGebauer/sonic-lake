import React, { useEffect, useRef } from "react";
import { ChevronLeft, ChevronRight, Volume2 } from "lucide-react";
import { hiResCover } from "../utils/coverUrl.js";

/**
 * Reusable 3D Hi-Fi Vinyl Cover Flow stage used in both Discover and PlaylistView.
 * Pure CSS 3D transforms (perspective + rotateY + subtle vinyl reflection) — 60fps, zero extra deps.
 */
export default function CoverFlow({
  items = [],
  activeIndex = 0,
  onChangeIndex,
  onCenterClick,
  playingKey = null,
  getKey = item => item.canonical_album_key || item.spotify_album_id,
  renderCornerBadge,
  renderBottomStrip,
}) {
  const stageRef = useRef(null);
  const wheelLockRef = useRef(0);

  const safeIdx = items.length ? Math.max(0, Math.min(items.length - 1, activeIndex)) : 0;
  const activeItem = items[safeIdx] || null;

  function step(delta) {
    if (!items.length) return;
    const next = Math.max(0, Math.min(items.length - 1, safeIdx + delta));
    if (next !== safeIdx) onChangeIndex?.(next);
  }

  // Smooth horizontal/vertical wheel & trackpad swipe over the 3D stage
  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    function onWheel(e) {
      const absX = Math.abs(e.deltaX);
      const absY = Math.abs(e.deltaY);
      const delta = absX > absY ? e.deltaX : e.deltaY;
      if (Math.abs(delta) < 8) return;
      e.preventDefault();
      const now = Date.now();
      if (now - wheelLockRef.current < 150) return;
      wheelLockRef.current = now;
      step(delta > 0 ? 1 : -1);
    }
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [safeIdx, items.length]);

  // Left / Right arrow keys flip sleeves smoothly
  useEffect(() => {
    function onKey(e) {
      if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "ArrowRight") {
        e.preventDefault();
        step(1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        step(-1);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [safeIdx, items.length]);

  if (!items.length) return null;

  // Render a window of +/- 4 sleeves around the center so 100+ album playlists stay 60fps
  const start = Math.max(0, safeIdx - 4);
  const end = Math.min(items.length - 1, safeIdx + 4);
  const visibleSlice = [];
  for (let i = start; i <= end; i++) {
    visibleSlice.push({ item: items[i], index: i });
  }

  return (
    <div
      className="sl-panel overflow-hidden select-none"
      style={{
        background: "radial-gradient(ellipse at 50% 34%, #27211C 0%, var(--sl-bg) 74%)",
      }}
    >
      {/* Top subtle counter + prev/next controls */}
      <div className="flex items-center justify-between px-4 pt-3 pb-1 text-xs">
        <span className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
          Cover Flow · Scroll, click sleeve, or ← →
        </span>
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => step(-1)}
            disabled={safeIdx === 0}
            className="sl-btn-ghost p-1 disabled:opacity-30"
            title="Previous album (←)"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
          </button>
          <span className="sl-mono text-[11px] sl-muted px-1.5 min-w-[54px] text-center">
            {safeIdx + 1} / {items.length}
          </span>
          <button
            onClick={() => step(1)}
            disabled={safeIdx >= items.length - 1}
            className="sl-btn-ghost p-1 disabled:opacity-30"
            title="Next album (→)"
          >
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* 3D Perspective Stage */}
      <div
        ref={stageRef}
        className="relative h-[300px] sm:h-[330px] overflow-hidden cursor-grab active:cursor-grabbing"
        style={{ perspective: "1080px" }}
      >
        {visibleSlice.map(({ item, index }) => {
          const d = index - safeIdx;
          const abs = Math.abs(d);
          const key = getKey(item);
          const cover = hiResCover(item.cover_url);
          const isCenter = d === 0;
          const isThisPlaying = playingKey && playingKey === key;
          const sign = d > 0 ? 1 : -1;

          const transform = isCenter
            ? "translateX(0px) translateZ(85px) rotateY(0deg) scale(1.04)"
            : `translateX(${sign * (162 + (abs - 1) * 92)}px) translateZ(${-70 - (abs - 1) * 55}px) rotateY(${-sign * 48}deg) scale(${Math.max(0.72, 0.9 - (abs - 1) * 0.08)})`;

          const opacity = abs > 3 ? 0 : isCenter ? 1 : Math.max(0.22, 0.86 - (abs - 1) * 0.24);
          const brightness = isCenter ? 1 : Math.max(0.5, 0.8 - (abs - 1) * 0.12);

          return (
            <div
              key={key}
              onClick={() => {
                if (isCenter) onCenterClick?.(item);
                else onChangeIndex?.(index);
              }}
              className="absolute top-[24px] left-1/2 w-[216px] h-[216px] sm:w-[236px] sm:h-[236px] -ml-[108px] sm:-ml-[118px] cursor-pointer"
              style={{
                transformStyle: "preserve-3d",
                transform,
                zIndex: isCenter ? 30 : 20 - abs,
                opacity,
                filter: `brightness(${brightness})`,
                transition: "transform 340ms cubic-bezier(0.22, 1, 0.36, 1), opacity 260ms ease, filter 260ms ease",
                pointerEvents: abs > 3 ? "none" : "auto",
              }}
              title={isCenter ? `${item.artist} — ${item.album}` : `Flip to ${item.artist} — ${item.album}`}
            >
              {/* Main 12" Sleeve */}
              <div
                className="relative w-full h-full overflow-hidden sl-sleeve"
                style={{
                  background: "var(--sl-surface-2)",
                  border: isCenter ? "1.5px solid var(--sl-border-strong)" : "1px solid var(--sl-border)",
                  boxShadow: isCenter ? "0 22px 44px rgba(0,0,0,0.72)" : "0 14px 28px rgba(0,0,0,0.52)",
                }}
              >
                {cover ? (
                  <img src={cover} alt="" className="w-full h-full object-cover" draggable={false} />
                ) : (
                  <div className="w-full h-full flex items-center justify-center sl-display text-4xl sl-muted">
                    {(item.artist || "?").slice(0, 2).toUpperCase()}
                  </div>
                )}

                {/* Subtle vinyl sleeve sheen */}
                <div
                  className="absolute inset-0 pointer-events-none"
                  style={{
                    background: "linear-gradient(125deg, rgba(255,255,255,0.12) 0%, transparent 38%, rgba(0,0,0,0.22) 100%)",
                  }}
                />

                {/* Optional corner badge on center sleeve */}
                {isCenter && renderCornerBadge && (
                  <div className="absolute top-2.5 left-2.5 right-2.5 flex items-start justify-between pointer-events-none">
                    {renderCornerBadge(item)}
                  </div>
                )}

                {isThisPlaying && (
                  <div
                    className="absolute bottom-2.5 right-2.5 w-8 h-8 rounded-full flex items-center justify-center shadow-lg"
                    style={{ background: "var(--sl-accent)", color: "var(--sl-accent-fg)" }}
                  >
                    <Volume2 className="w-4 h-4" />
                  </div>
                )}
              </div>

              {/* Subtle glossy wood-table reflection underneath */}
              <div
                className="w-full h-[54px] mt-1.5 overflow-hidden sl-sleeve pointer-events-none"
                style={{
                  transform: "scaleY(-1)",
                  opacity: isCenter ? 0.24 : 0.14,
                  WebkitMaskImage: "linear-gradient(to top, rgba(0,0,0,0.85), transparent 88%)",
                  maskImage: "linear-gradient(to top, rgba(0,0,0,0.85), transparent 88%)",
                }}
              >
                {cover ? (
                  <img src={cover} alt="" className="w-full h-full object-cover object-bottom" draggable={false} />
                ) : (
                  <div className="w-full h-full" style={{ background: "var(--sl-surface-2)" }} />
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Subtle Scrubber for fast shelf jumping */}
      {items.length > 5 && (
        <div className="px-6 pb-2.5 flex items-center justify-center">
          <input
            type="range"
            min={0}
            max={items.length - 1}
            value={safeIdx}
            onChange={e => onChangeIndex?.(Number(e.target.value))}
            className="w-full max-w-md h-1 cursor-pointer"
            style={{ accentColor: "var(--sl-accent)" }}
            aria-label="Scrub through album shelf"
          />
        </div>
      )}

      {/* Active Record Turntable / Action Strip */}
      {activeItem && renderBottomStrip && (
        <div className="px-5 py-3.5 border-t sl-divider" style={{ background: "var(--sl-rail)" }}>
          {renderBottomStrip(activeItem)}
        </div>
      )}
    </div>
  );
}
