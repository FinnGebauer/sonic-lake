import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Compass,
  Sparkles,
  BarChart3,
  Play,
  Pause,
  Send,
  Ticket,
  Disc3,
  Search,
  Star,
  HardDrive,
  ExternalLink,
  ArrowUpCircle,
  BookMarked,
} from "lucide-react";
import SonicUniverse from "./SonicUniverse.jsx";
import MusicDbViewer from "./MusicDbViewer.tsx";
import { hiResCover } from "../utils/coverUrl.js";

const ARCHETYPE_META = {
  "Evergreen Classic": {
    color: "#fbbf24",
    rgba: "251,191,36",
    hint: "60+ plays · 4+ yrs · steady love",
  },
  "Slow-Burn Grower": {
    color: "#34d399",
    rgba: "52,211,153",
    hint: "35+ plays · 8+ mos · gradual",
  },
  "Solid Rotation": {
    color: "#818cf8",
    rgba: "129,140,248",
    hint: "20+ plays · steady rotation",
  },
  "Flash-in-the-Pan": {
    color: "#fb7185",
    rgba: "251,113,133",
    hint: "30+ plays · ≥60% in 1 month",
  },
};

const ARCHETYPE_ORDER = [
  "Evergreen Classic",
  "Slow-Burn Grower",
  "Solid Rotation",
  "Flash-in-the-Pan",
];

function ArchetypeScatter({ items, activeArch, selected, hover, onHover, onSelect }) {
  const canvasRef = useRef(null);
  const maxMonths = useMemo(() => Math.max(24, ...items.map(i => i.active_months || 1)), [items]);

  function toXY(it, w, h) {
    const padL = 54;
    const padR = 20;
    const padT = 24;
    const padB = 38;
    const xNorm = Math.log1p(Math.max(1, it.active_months || 1)) / Math.log1p(maxMonths);
    const spread = Math.max(0, Math.min(100, 100 - (it.peak_month_pct || 0)));
    const yNorm = spread / 100;
    return {
      x: padL + xNorm * (w - padL - padR),
      y: padT + (1 - yNorm) * (h - padT - padB),
    };
  }

  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.parentElement.clientWidth || 680;
    const h = cv.parentElement.clientHeight || 440;
    if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr);
    if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr);
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const bg = ctx.createRadialGradient(w * 0.72, h * 0.25, 20, w * 0.5, h * 0.5, Math.max(w, h) * 0.8);
    bg.addColorStop(0, "#1c1814");
    bg.addColorStop(1, "#0d0b09");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    const padL = 54, padR = 20, padT = 24, padB = 38;
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;

    const yFlashLine = padT + (1 - 0.40) * plotH;
    const yEvergreenLine = padT + (1 - 0.65) * plotH;
    const xGrowerLine = padL + (Math.log1p(8) / Math.log1p(maxMonths)) * plotW;

    ctx.fillStyle = "rgba(251,191,36,0.045)";
    ctx.fillRect(xGrowerLine, padT, w - padR - xGrowerLine, yEvergreenLine - padT);
    ctx.fillStyle = "rgba(251,113,133,0.045)";
    ctx.fillRect(padL, yFlashLine, plotW, h - padB - yFlashLine);

    ctx.strokeStyle = "rgba(255,255,255,0.07)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(padL, yFlashLine); ctx.lineTo(w - padR, yFlashLine);
    ctx.moveTo(padL, yEvergreenLine); ctx.lineTo(w - padR, yEvergreenLine);
    ctx.moveTo(xGrowerLine, padT); ctx.lineTo(xGrowerLine, h - padB);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.strokeStyle = "rgba(255,255,255,0.14)";
    ctx.beginPath();
    ctx.moveTo(padL, padT); ctx.lineTo(padL, h - padB); ctx.lineTo(w - padR, h - padB);
    ctx.stroke();

    ctx.font = "600 10px ui-monospace, SFMono-Regular, monospace";
    ctx.fillStyle = "rgba(214,205,193,0.55)";
    ctx.textAlign = "right";
    [
      [90, "10%"],
      [65, "35%"],
      [40, "60%"],
      [0, "100%"],
    ].forEach(([sp, lbl]) => {
      const yy = padT + (1 - sp / 100) * plotH;
      ctx.fillText(lbl, padL - 7, yy + 3);
    });

    ctx.textAlign = "center";
    [1, 3, 8, 15, 30].filter(m => m <= maxMonths + 4).forEach(m => {
      const xx = padL + (Math.log1p(m) / Math.log1p(maxMonths)) * plotW;
      ctx.fillText(`${m} mo`, xx, h - padB + 15);
    });

    ctx.textAlign = "left";
    ctx.fillStyle = "rgba(251,191,36,0.58)";
    ctx.fillText("EVERGREEN CLASSICS", xGrowerLine + 8, padT + 14);
    ctx.fillStyle = "rgba(52,211,153,0.55)";
    ctx.fillText("SLOW-BURN GROWERS", xGrowerLine + 8, yEvergreenLine + 14);
    ctx.fillStyle = "rgba(251,113,133,0.58)";
    ctx.fillText("FLASH-IN-THE-PAN (≥60% OF PLAYS IN ONE MONTH)", padL + 8, h - padB - 10);

    ctx.fillStyle = "rgba(214,205,193,0.48)";
    ctx.textAlign = "right";
    ctx.fillText("DISTINCT CALENDAR MONTHS PLAYED →", w - padR, h - 6);
    ctx.save();
    ctx.translate(13, padT + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.textAlign = "center";
    ctx.fillText("BINGED IN 1 MONTH  ←  PEAK-MONTH %  →  STEADY LOVE", 0, 0);
    ctx.restore();

    const ordered = [...items].sort((a, b) => {
      const am = !activeArch || a.archetype === activeArch ? 1 : 0;
      const bm = !activeArch || b.archetype === activeArch ? 1 : 0;
      return am - bm || a.plays - b.plays;
    });

    for (const it of ordered) {
      const { x, y } = toXY(it, w, h);
      const meta = ARCHETYPE_META[it.archetype] || ARCHETYPE_META["Solid Rotation"];
      const isSel = selected?.canonical_album_key === it.canonical_album_key;
      const isHov = hover?.canonical_album_key === it.canonical_album_key;
      const inFocus = !activeArch || it.archetype === activeArch;
      const r = isSel ? 7.5 : isHov ? 6.5 : Math.min(6.2, 2.0 + Math.log1p(it.plays) * 0.62);

      if (isSel || isHov) {
        const g = ctx.createRadialGradient(x, y, 0, x, y, r * 3.4);
        g.addColorStop(0, `rgba(${meta.rgba},0.65)`);
        g.addColorStop(1, `rgba(${meta.rgba},0)`);
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(x, y, r * 3.4, 0, Math.PI * 2);
        ctx.fill();
      }

      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = isSel ? "#ffffff" : meta.color;
      ctx.globalAlpha = isSel || isHov ? 1 : inFocus ? 0.72 : 0.1;
      ctx.fill();

      if (isSel || isHov) {
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
  }, [items, activeArch, selected, hover, maxMonths]);

  function findHit(e) {
    const cv = canvasRef.current;
    const rect = cv.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    let best = null;
    let bestD = 12 * 12;
    for (const it of items) {
      if (activeArch && it.archetype !== activeArch) continue;
      const { x, y } = toXY(it, rect.width, rect.height);
      const d = (x - mx) ** 2 + (y - my) ** 2;
      if (d < bestD) {
        bestD = d;
        best = it;
      }
    }
    return best;
  }

  return (
    <div className="relative rounded-xl border sl-divider overflow-hidden" style={{ height: 440 }}>
      <canvas
        ref={canvasRef}
        className="w-full h-full cursor-crosshair"
        onMouseMove={e => onHover?.(findHit(e))}
        onMouseLeave={() => onHover?.(null)}
        onClick={e => {
          const hit = findHit(e);
          if (hit) onSelect?.(hit);
        }}
      />
      {hover && (
        <div
          className="pointer-events-none absolute top-3 right-3 px-3 py-2 rounded-lg border shadow-xl flex items-center gap-2.5 max-w-xs text-xs"
          style={{ background: "rgba(18,15,12,0.94)", borderColor: "var(--sl-border-strong)" }}
        >
          {hover.cover_url && (
            <img src={hiResCover(hover.cover_url)} alt="" className="w-10 h-10 sl-sleeve object-cover border sl-divider shrink-0" />
          )}
          <div className="min-w-0">
            <div className="font-semibold truncate">
              {hover.artist} — {hover.album}
            </div>
            <div className="sl-mono text-[10px] sl-muted truncate">
              {hover.plays} plays · {hover.active_months} distinct months ({hover.active_years}y) · {hover.peak_month_pct}% in peak mo
            </div>
            <div className="sl-mono text-[10px]" style={{ color: ARCHETYPE_META[hover.archetype]?.color }}>
              {hover.archetype}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ObservatoryView({
  initialLens = "starfield",
  onClearInitialLens,
  onPlay,
  nowPlaying,
  isPlaying,
  focusArtist,
  onFocused,
  needToListenPlaylist,
  onPlaylistMutated,
  onSeedDiscover,
}) {
  const [lens, setLens] = useState(initialLens || "starfield");
  const [obs, setObs] = useState(null);
  const [loadingObs, setLoadingObs] = useState(false);
  const [audit, setAudit] = useState(null);
  const [loadingAudit, setLoadingAudit] = useState(false);

  // Archetypes Lens state
  const [activeArch, setActiveArch] = useState("Evergreen Classic");
  const [archSearch, setArchSearch] = useState("");
  const [selectedArchItem, setSelectedArchItem] = useState(null);
  const [hoverArchItem, setHoverArchItem] = useState(null);
  const [pushingKey, setPushingKey] = useState(null);
  const [obsToast, setObsToast] = useState("");
  const [localFocusArtist, setLocalFocusArtist] = useState(null);

  // Timeline Lens state (selected year for Top 10 vs MusicDB comparison)
  const [selectedYear, setSelectedYear] = useState(null);

  useEffect(() => {
    if (initialLens) {
      setLens(initialLens);
      onClearInitialLens?.();
    }
  }, [initialLens]);

  useEffect(() => {
    if (focusArtist) setLens("starfield");
  }, [focusArtist]);

  useEffect(() => {
    if ((lens === "archetypes" || lens === "timeline") && !obs && !loadingObs) {
      setLoadingObs(true);
      fetch("/api/observatory")
        .then(r => r.json())
        .then(d => {
          setObs(d);
          const firstEv = (d.scatter || []).find(x => x.archetype === "Evergreen Classic") || (d.scatter || [])[0];
          if (firstEv) setSelectedArchItem(firstEv);
          const yrsWithData = (d.timeline || []).filter(t => t.top_albums?.length > 0);
          if (yrsWithData.length) {
            setSelectedYear(yrsWithData[yrsWithData.length - 1].year);
          }
        })
        .catch(() => {})
        .finally(() => setLoadingObs(false));
    }
  }, [lens, obs, loadingObs]);

  useEffect(() => {
    if (lens === "ownership" && !audit && !loadingAudit) {
      setLoadingAudit(true);
      fetch("/api/vault/audit")
        .then(r => r.json())
        .then(d => setAudit(d))
        .catch(() => {})
        .finally(() => setLoadingAudit(false));
    }
  }, [lens, audit, loadingAudit]);

  const filteredArchList = useMemo(() => {
    const q = archSearch.trim().toLowerCase();
    return (obs?.scatter || [])
      .filter(it => {
        if (activeArch && it.archetype !== activeArch) return false;
        if (q && !`${it.artist} ${it.album} ${it.label || ""}`.toLowerCase().includes(q)) return false;
        return true;
      })
      .slice(0, 60);
  }, [obs, activeArch, archSearch]);

  const activeYearEntry = useMemo(() => {
    if (!obs?.timeline?.length) return null;
    return obs.timeline.find(t => t.year === selectedYear) || obs.timeline.find(t => t.top_albums?.length) || null;
  }, [obs, selectedYear]);

  async function pushToBacklog(it) {
    if (!it || !needToListenPlaylist?.id) return;
    setPushingKey(it.canonical_album_key);
    setObsToast("");
    try {
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(needToListenPlaylist.id)}/add-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          canonical_album_key: it.canonical_album_key,
          artist: it.artist,
          album: it.album,
        }),
      });
      const d = await res.json();
      if (res.ok) {
        setObsToast(`✓ Added ${it.album} (${d.tracks_added} trk) → ${needToListenPlaylist.name}`);
        onPlaylistMutated?.();
      } else {
        setObsToast(d.detail || "Could not push to Spotify");
      }
    } finally {
      setPushingKey(null);
    }
  }

  function warpToStarfield(artistName) {
    setLocalFocusArtist(artistName);
    setLens("starfield");
  }

  const maxYearPlays = useMemo(
    () => Math.max(1000, ...((obs?.timeline || []).map(t => t.plays || 0))),
    [obs]
  );

  return (
    <div className="space-y-4">
      {/* Observatory 3-Lens Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="sl-pill-bar flex items-center gap-1 p-1 text-xs">
          {[
            ["starfield", "Starfield", Compass],
            ["archetypes", "Archetypes", Sparkles],
            ["timeline", "12-Year Timeline", BarChart3],
            ["ownership", "Ownership Audit", HardDrive],
            ["musicdb", "MusicDB Archive", BookMarked],
          ].map(([id, label, Icon]) => {
            const active = lens === id;
            return (
              <button
                key={id}
                onClick={() => setLens(id)}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded font-medium transition"
                style={active ? { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" } : { color: "var(--sl-muted)" }}
              >
                <Icon className="w-3.5 h-3.5" /> {label}
              </button>
            );
          })}
        </div>

        {obs?.summary && lens !== "starfield" && (
          <div className="sl-mono text-[11px] sl-muted flex flex-wrap items-center gap-3">
            <span>{obs.summary.evergreen_count} evergreens</span>
            <span>·</span>
            <span>{obs.summary.grower_count} growers</span>
            <span>·</span>
            <span>{obs.summary.total_concerts} concerts ({obs.summary.seen_live_artists} artists live)</span>
          </div>
        )}
      </div>

      {obsToast && (
        <div
          className="sl-mono text-xs px-3 py-2 rounded"
          style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
        >
          {obsToast}
        </div>
      )}

      {/* LENS 1: COSMIC CLAP STARFIELD */}
      {lens === "starfield" && (
        <SonicUniverse
          onPlay={onPlay}
          nowPlaying={nowPlaying}
          isPlaying={isPlaying}
          focusArtist={focusArtist || localFocusArtist}
          onFocused={() => {
            onFocused?.();
            setLocalFocusArtist(null);
          }}
          needToListenPlaylist={needToListenPlaylist}
          onPlaylistMutated={onPlaylistMutated}
          onSeedDiscover={onSeedDiscover}
        />
      )}

      {/* LENS 2: ARCHETYPES */}
      {lens === "archetypes" && (
        !obs ? (
          <div className="sl-panel py-20 text-center text-xs sl-muted">Charting 12 years of listening durability...</div>
        ) : (
          <div className="space-y-4">
            {/* Clean 4 Archetype Filter Cards (no weight clutter) */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              {ARCHETYPE_ORDER.map(name => {
                const meta = ARCHETYPE_META[name];
                const cnt = obs.archetype_counts?.[name] || 0;
                const isSel = activeArch === name;
                return (
                  <button
                    key={name}
                    onClick={() => setActiveArch(prev => (prev === name ? null : name))}
                    className="sl-panel p-3.5 text-left transition hover:border-[var(--sl-border-strong)]"
                    style={isSel ? { borderColor: meta.color, background: `rgba(${meta.rgba},0.09)` } : undefined}
                  >
                    <div className="text-2xl font-bold sl-mono" style={{ color: meta.color }}>
                      {cnt}
                    </div>
                    <div className="sl-display text-sm font-semibold mt-0.5">{name}</div>
                    <div className="text-[11px] sl-muted mt-0.5">{meta.hint}</div>
                  </button>
                );
              })}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
              <div className="lg:col-span-8 space-y-2">
                <ArchetypeScatter
                  items={obs.scatter || []}
                  activeArch={activeArch}
                  selected={selectedArchItem}
                  hover={hoverArchItem}
                  onHover={setHoverArchItem}
                  onSelect={setSelectedArchItem}
                />
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] sl-muted px-1">
                  <span>
                    <strong className="sl-text-soft">How to read:</strong> further right = more distinct calendar months played (2014–2026) · higher up = evenly spread instead of binged in one month · bigger dot = more total plays.
                  </span>
                  {activeArch && (
                    <button onClick={() => setActiveArch(null)} className="sl-mono hover:text-[var(--sl-text)] shrink-0">
                      Show all
                    </button>
                  )}
                </div>
              </div>

              {/* Right-Hand Album Inspector + Filtered Top List */}
              <div className="lg:col-span-4 sl-panel p-3.5 flex flex-col gap-3" style={{ height: 472 }}>
                {selectedArchItem && (
                  <div className="flex gap-3 pb-3 border-b sl-divider shrink-0">
                    {selectedArchItem.cover_url ? (
                      <img src={hiResCover(selectedArchItem.cover_url)} alt="" className="w-16 h-16 sl-sleeve object-cover border sl-divider shrink-0" />
                    ) : (
                      <div className="w-16 h-16 sl-sleeve border sl-divider shrink-0" style={{ background: "var(--sl-surface-2)" }} />
                    )}
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="sl-mono text-[10px]" style={{ color: ARCHETYPE_META[selectedArchItem.archetype]?.color }}>
                        {selectedArchItem.archetype.toUpperCase()}
                      </div>
                      <div className="sl-display text-sm font-semibold truncate">{selectedArchItem.album}</div>
                      <div className="text-xs sl-text-soft truncate">{selectedArchItem.artist}</div>
                      <div className="sl-mono text-[10px] sl-muted">
                        {selectedArchItem.plays}p · {selectedArchItem.active_months} months ({selectedArchItem.active_years}y) · {selectedArchItem.peak_month_pct}% peak
                      </div>
                      <div className="flex flex-wrap gap-1 pt-1">
                        <button onClick={() => onPlay?.(selectedArchItem)} className="sl-btn-accent px-2 py-0.5 text-[11px] flex items-center gap-1">
                          {isPlaying && nowPlaying?.key === selectedArchItem.canonical_album_key ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
                          Preview
                        </button>
                        {selectedArchItem.has_clap && onSeedDiscover && (
                          <button
                            onClick={() => onSeedDiscover({ key: selectedArchItem.canonical_album_key, label: `${selectedArchItem.artist} — ${selectedArchItem.album}` })}
                            className="px-2 py-0.5 rounded text-[11px] flex items-center gap-1"
                            style={{ background: "var(--sl-accent-2-soft)", border: "1px solid var(--sl-accent-2-border)", color: "var(--sl-accent-2)" }}
                          >
                            <Sparkles className="w-3 h-3" /> More like
                          </button>
                        )}
                        <button
                          onClick={() => warpToStarfield(selectedArchItem.artist)}
                          className="sl-btn-ghost px-2 py-0.5 text-[11px] flex items-center gap-1"
                        >
                          <Compass className="w-3 h-3" /> Star
                        </button>
                        {needToListenPlaylist && (
                          <button
                            disabled={pushingKey === selectedArchItem.canonical_album_key}
                            onClick={() => pushToBacklog(selectedArchItem)}
                            className="sl-btn-ghost px-2 py-0.5 text-[11px] flex items-center gap-1"
                          >
                            <Send className="w-3 h-3" /> Backlog
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                <div className="relative shrink-0">
                  <Search className="w-3.5 h-3.5 sl-muted absolute left-2.5 top-2" />
                  <input
                    value={archSearch}
                    onChange={e => setArchSearch(e.target.value)}
                    placeholder={`Filter ${activeArch || "all"} albums...`}
                    className="sl-input w-full pl-8 pr-2.5 py-1.5 text-xs"
                  />
                </div>

                <div className="flex-1 min-h-0 overflow-y-auto space-y-1 pr-1 text-xs">
                  {filteredArchList.map(it => {
                    const isSel = selectedArchItem?.canonical_album_key === it.canonical_album_key;
                    return (
                      <button
                        key={it.canonical_album_key}
                        onClick={() => setSelectedArchItem(it)}
                        onDoubleClick={() => onPlay?.(it)}
                        className="w-full text-left p-2 rounded flex items-center justify-between gap-2 transition hover:bg-[var(--sl-surface-2)]"
                        style={isSel ? { background: "var(--sl-surface-2)", boxShadow: "inset 3px 0 0 var(--sl-accent)" } : undefined}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="font-medium truncate">
                            {it.artist} <span className="sl-muted font-normal">— {it.album}</span>
                          </div>
                          <div className="sl-mono text-[10px] sl-muted">
                            {it.active_months} mos ({it.active_years}y) · {it.peak_month_pct}% peak
                          </div>
                        </div>
                        <span className="sl-mono text-[11px] font-semibold shrink-0" style={{ color: ARCHETYPE_META[it.archetype]?.color }}>
                          {it.plays}p
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        )
      )}

      {/* LENS 3: 12-YEAR TIMELINE + TOP 10 MOST-SPUN VS MUSICDB RATINGS */}
      {lens === "timeline" && (
        !obs ? (
          <div className="sl-panel py-20 text-center text-xs sl-muted">Loading 12-year listening river...</div>
        ) : (
          <div className="space-y-5">
            {/* Compact #1 Album of Every Year Strip (click any year to inspect its full Top 10 below!) */}
            <div className="sl-panel p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="sl-display text-base font-semibold flex items-center gap-2">
                    <Disc3 className="w-4 h-4" style={{ color: "var(--sl-accent)" }} /> #1 Most-Spun Album by Year
                  </h3>
                  <p className="text-xs sl-muted">Click any year to compare your Top 10 most-spun records against your MusicDB ratings below.</p>
                </div>
              </div>
              <div className="flex gap-3 overflow-x-auto pb-1.5">
                {(obs.timeline || [])
                  .filter(t => t.top_album)
                  .map(t => {
                    const a = t.top_album;
                    const isSelYr = activeYearEntry?.year === t.year;
                    return (
                      <button
                        key={t.year}
                        onClick={() => setSelectedYear(t.year)}
                        className="w-[126px] shrink-0 text-left space-y-1.5 group focus:outline-none"
                      >
                        <div
                          className="relative aspect-square w-full sl-sleeve overflow-hidden transition"
                          style={{
                            background: "var(--sl-surface-2)",
                            border: isSelYr ? "2px solid var(--sl-accent)" : "1px solid var(--sl-border)",
                            boxShadow: isSelYr ? "0 0 0 2px var(--sl-accent-soft)" : undefined,
                          }}
                        >
                          {a.cover_url ? (
                            <img src={hiResCover(a.cover_url)} alt="" className="w-full h-full object-cover" loading="lazy" />
                          ) : (
                            <div className="w-full h-full flex items-center justify-center sl-display text-lg sl-muted">{t.year}</div>
                          )}
                          <span
                            className="absolute top-1.5 left-1.5 sl-mono text-[10px] font-bold px-1.5 py-0.5 rounded"
                            style={{
                              background: isSelYr ? "var(--sl-accent)" : "rgba(12,10,8,0.84)",
                              color: isSelYr ? "var(--sl-accent-fg)" : "var(--sl-accent)",
                            }}
                          >
                            {t.year}
                          </span>
                        </div>
                        <div className="min-w-0">
                          <div className="text-xs font-semibold truncate" style={isSelYr ? { color: "var(--sl-accent)" } : undefined}>
                            {a.album}
                          </div>
                          <div className="text-[11px] sl-muted truncate">{a.artist}</div>
                        </div>
                      </button>
                    );
                  })}
              </div>
            </div>

            {/* Selected Year: Top 10 Most-Spun vs. MusicDB Rating Comparison */}
            {activeYearEntry?.top_albums?.length > 0 && (
              <div className="sl-panel p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="sl-display text-lg font-semibold flex items-center gap-2">
                      <span>{activeYearEntry.year} — Top 10 Most-Spun vs. Your MusicDB Rating</span>
                    </h3>
                    <p className="text-xs sl-muted">
                      {activeYearEntry.plays.toLocaleString()} total plays · {activeYearEntry.albums.toLocaleString()} albums · {activeYearEntry.concerts} gigs attended
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1">
                    {(obs.timeline || [])
                      .filter(t => t.top_albums?.length > 0)
                      .map(t => (
                        <button
                          key={t.year}
                          onClick={() => setSelectedYear(t.year)}
                          className="sl-mono text-[11px] px-2 py-0.5 rounded border transition"
                          style={
                            activeYearEntry.year === t.year
                              ? { background: "var(--sl-accent)", borderColor: "var(--sl-accent)", color: "var(--sl-accent-fg)", fontWeight: 600 }
                              : { background: "var(--sl-surface-2)", borderColor: "var(--sl-border)", color: "var(--sl-muted)" }
                          }
                        >
                          {t.year}
                        </button>
                      ))}
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
                  {activeYearEntry.top_albums.map(a => {
                    const isThisPlaying = isPlaying && nowPlaying?.key === a.canonical_album_key;
                    const ratingVal = a.musicdb_rating ?? a.orig_rating_10;
                    return (
                      <div
                        key={a.canonical_album_key}
                        className="sl-panel-sub p-2.5 flex items-center justify-between gap-3"
                      >
                        <div className="flex items-center gap-2.5 min-w-0 flex-1">
                          <span className="sl-mono text-xs font-bold w-5 text-center shrink-0" style={{ color: a.rank <= 3 ? "var(--sl-accent)" : "var(--sl-muted)" }}>
                            #{a.rank}
                          </span>
                          <button
                            onClick={() => onPlay?.(a)}
                            className="relative w-11 h-11 sl-sleeve overflow-hidden border sl-divider shrink-0 group"
                            style={{ background: "var(--sl-rail)" }}
                            title="Play 30s Preview"
                          >
                            {a.cover_url && <img src={hiResCover(a.cover_url)} alt="" className="w-full h-full object-cover" loading="lazy" />}
                            <span
                              className={`absolute inset-0 flex items-center justify-center transition ${
                                isThisPlaying ? "bg-black/45 opacity-100" : "bg-black/0 opacity-0 group-hover:bg-black/45 group-hover:opacity-100"
                              }`}
                              style={{ color: "var(--sl-accent)" }}
                            >
                              {isThisPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                            </span>
                          </button>
                          <div className="min-w-0 flex-1">
                            <div className="font-semibold truncate">{a.album}</div>
                            <div className="text-[11px] sl-muted truncate">{a.artist}</div>
                            <div className="flex flex-wrap items-center gap-1.5 mt-0.5 sl-mono text-[10px]">
                              <span style={{ color: "var(--sl-accent)" }}>{a.year_plays} plays in {activeYearEntry.year}</span>
                              {a.in_musicdb ? (
                                <span
                                  className="px-1.5 py-0 rounded inline-flex items-center gap-1"
                                  style={{
                                    background: a.is_fav ? "var(--sl-accent-2-soft)" : "var(--sl-good-soft)",
                                    color: a.is_fav ? "var(--sl-accent-2)" : "var(--sl-good)",
                                    border: `1px solid ${a.is_fav ? "var(--sl-accent-2-border)" : "var(--sl-good-border)"}`,
                                  }}
                                >
                                  {a.is_fav && <Star className="w-2.5 h-2.5" />}
                                  MusicDB
                                  {a.musicdb_rank ? ` #${a.musicdb_rank}` : ""}
                                  {ratingVal != null ? ` · ${ratingVal}` : ""}
                                  {a.musicdb_year && a.musicdb_year !== activeYearEntry.year ? ` (${a.musicdb_year})` : ""}
                                </span>
                              ) : (
                                <span className="sl-muted">· not in MusicDB</span>
                              )}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-1 shrink-0">
                          {a.has_clap && onSeedDiscover && (
                            <button
                              onClick={() => onSeedDiscover({ key: a.canonical_album_key, label: `${a.artist} — ${a.album}` })}
                              className="sl-btn-ghost p-1.5"
                              style={{ color: "var(--sl-accent-2)" }}
                              title="More like this in Discover"
                            >
                              <Sparkles className="w-3.5 h-3.5" />
                            </button>
                          )}
                          <button
                            onClick={() => warpToStarfield(a.artist)}
                            className="sl-btn-ghost p-1.5"
                            title={`Locate ${a.artist} in Starfield`}
                          >
                            <Compass className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Yearly Listening River (clean single-line alignment, clickable to select year!) */}
            <div className="sl-panel p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="sl-display text-base font-semibold flex items-center gap-2">
                  <BarChart3 className="w-4 h-4" style={{ color: "var(--sl-accent)" }} /> 12-Year Listening River
                </h3>
                <div className="flex flex-wrap items-center gap-3 sl-mono text-[10px] sl-muted">
                  <span className="flex items-center gap-1">
                    <i className="w-2.5 h-2.5 rounded-sm inline-block" style={{ background: "var(--sl-good)" }} /> New Artists
                  </span>
                  <span className="flex items-center gap-1">
                    <i className="w-2.5 h-2.5 rounded-sm inline-block" style={{ background: "var(--sl-accent)" }} /> Returning Favorites
                  </span>
                  <span className="flex items-center gap-1">
                    <Ticket className="w-3 h-3" style={{ color: "var(--sl-accent-2)" }} /> Concerts Attended
                  </span>
                </div>
              </div>

              <div className="space-y-1.5 text-xs">
                {(obs.timeline || []).map(d => {
                  const totalW = d.gap ? 0 : Math.min(100, (d.plays / maxYearPlays) * 100);
                  const newFrac = Math.max(0, Math.min(100, d.discovery_pct || 0));
                  const isSel = activeYearEntry?.year === d.year;
                  return (
                    <button
                      key={d.year}
                      disabled={d.gap}
                      onClick={() => !d.gap && setSelectedYear(d.year)}
                      className="w-full flex items-center gap-3 px-1.5 py-1 rounded transition hover:bg-[var(--sl-surface-2)] disabled:hover:bg-transparent disabled:cursor-default"
                      style={{
                        opacity: d.gap ? 0.45 : 1,
                        background: isSel ? "var(--sl-surface-2)" : undefined,
                      }}
                    >
                      <span className="w-10 sl-mono text-left shrink-0 whitespace-nowrap" style={isSel ? { color: "var(--sl-accent)", fontWeight: 700 } : undefined}>
                        {d.year}
                      </span>
                      <div className="flex-1 h-3.5 rounded overflow-hidden flex" style={{ background: "var(--sl-rail)" }}>
                        {!d.gap && (
                          <div className="h-full flex rounded overflow-hidden" style={{ width: `${totalW}%` }}>
                            <div style={{ width: `${newFrac}%`, background: "var(--sl-good)" }} />
                            <div style={{ width: `${100 - newFrac}%`, background: "var(--sl-accent)" }} />
                          </div>
                        )}
                      </div>
                      <span className="w-16 text-right sl-mono shrink-0 whitespace-nowrap">
                        {d.gap ? "—" : d.plays.toLocaleString()}
                      </span>
                      <span
                        className="w-24 text-right sl-mono shrink-0 whitespace-nowrap"
                        style={{ color: d.gap ? "var(--sl-muted)" : "var(--sl-good)" }}
                      >
                        {d.gap ? "no logs" : `${d.discovery_pct}% new`}
                      </span>
                      <span
                        className="w-16 text-right sl-mono shrink-0 whitespace-nowrap"
                        style={{ color: d.concerts > 0 ? "var(--sl-accent-2)" : "var(--sl-muted)" }}
                      >
                        {d.concerts > 0 ? `${d.concerts} gigs` : "—"}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )
      )}

      {/* LENS 4: OWNERSHIP AUDIT ("IF I QUIT SPOTIFY TOMORROW") */}
      {lens === "ownership" && (
        !audit ? (
          <div className="sl-panel py-20 text-center text-xs sl-muted">Auditing your local Vault against 12 years of listening...</div>
        ) : (
          <div className="space-y-4">
            {/* 4 Ownership Coverage Cards */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              {[
                {
                  title: "Owned Vault",
                  big: `${audit.scores.vault_albums}`,
                  sub: `${audit.scores.vault_lossless} lossless FLAC (${audit.scores.vault_lossless_pct}%)`,
                  pct: audit.scores.vault_lossless_pct,
                  color: "var(--sl-accent-2)",
                },
                {
                  title: "Evergreen Classics",
                  big: `${audit.scores.evergreen_owned} / ${audit.scores.evergreen_total}`,
                  sub: `${audit.scores.evergreen_pct}% owned on disk`,
                  pct: audit.scores.evergreen_pct,
                  color: "var(--sl-good)",
                },
                {
                  title: "All-Time Top 100",
                  big: `${audit.scores.top100_owned} / ${audit.scores.top100_total}`,
                  sub: `${audit.scores.top100_owned}% of your top 100 spins`,
                  pct: audit.scores.top100_owned,
                  color: "var(--sl-accent)",
                },
                {
                  title: "MusicDB Favorites",
                  big: `${audit.scores.fav_owned} / ${audit.scores.fav_total}`,
                  sub: `${audit.scores.fav_pct}% favs · ${audit.scores.musicdb_owned}/${audit.scores.musicdb_total} total MDB`,
                  pct: audit.scores.fav_pct,
                  color: "var(--sl-info)",
                },
              ].map(card => (
                <div key={card.title} className="sl-panel p-3.5 space-y-1.5">
                  <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted">{card.title}</div>
                  <div className="sl-mono text-2xl font-bold" style={{ color: card.color }}>
                    {card.big}
                  </div>
                  <div className="w-full h-1.5 rounded overflow-hidden" style={{ background: "var(--sl-rail)" }}>
                    <div className="h-full rounded" style={{ width: `${Math.min(100, Math.max(2, card.pct || 0))}%`, background: card.color }} />
                  </div>
                  <div className="text-[11px] sl-muted">{card.sub}</div>
                </div>
              ))}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
              {/* Left: Rip CD / Buy Next Radar */}
              <div className="lg:col-span-7 sl-panel p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h3 className="sl-display text-base font-semibold">Rip CD or Buy Next</h3>
                    <p className="text-[11px] sl-muted">
                      Your highest-signal unowned Evergreens & MusicDB favorites — prioritize ripping these CDs or grabbing FLACs on Bandcamp Friday.
                    </p>
                  </div>
                </div>
                <div className="divide-y sl-divider max-h-[520px] overflow-y-auto pr-1">
                  {(audit.buy_or_rip_next || []).map((item, idx) => {
                    const bcSearch = item.bandcamp_url || `https://bandcamp.com/search?q=${encodeURIComponent(`${item.artist} ${item.album}`)}`;
                    const discogsSearch = `https://www.discogs.com/search/?q=${encodeURIComponent(`${item.artist} ${item.album}`)}&type=release`;
                    return (
                      <div key={item.canonical_album_key} className="py-2 flex items-center justify-between gap-3 text-xs">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className="sl-mono text-[10px] sl-muted w-5 shrink-0">{idx + 1}.</span>
                          {item.cover_url ? (
                            <img src={hiResCover(item.cover_url)} alt="" className="w-9 h-9 sl-sleeve object-cover border sl-divider shrink-0" />
                          ) : (
                            <div className="w-9 h-9 sl-sleeve sl-panel-sub shrink-0" />
                          )}
                          <div className="min-w-0">
                            <div className="font-semibold truncate flex items-center gap-1.5">
                              <span className="truncate">{item.artist} — {item.album}</span>
                              {item.in_bandcamp_collection && (
                                <span
                                  className="sl-mono text-[9px] px-1.5 py-0 rounded shrink-0"
                                  style={{ background: "var(--sl-good-soft)", color: "var(--sl-good)" }}
                                >
                                  Owned on BC!
                                </span>
                              )}
                            </div>
                            <div className="sl-mono text-[10px] sl-muted truncate">
                              {item.plays} plays{item.year ? ` · ${item.year}` : ""}{item.archetype ? ` · ${item.archetype}` : ""}
                              {item.is_fav ? " · ★ Fav" : ""}
                            </div>
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <a
                            href={bcSearch}
                            target="_blank"
                            rel="noreferrer"
                            className="sl-btn-ghost sl-mono text-[10px] px-2 py-1 flex items-center gap-1"
                            title={item.bandcamp_url ? "Open on Bandcamp" : "Search on Bandcamp"}
                          >
                            BC <ExternalLink className="w-2.5 h-2.5" />
                          </a>
                          <a
                            href={discogsSearch}
                            target="_blank"
                            rel="noreferrer"
                            className="sl-btn-ghost sl-mono text-[10px] px-2 py-1"
                            title="Search CD/Vinyl on Discogs"
                          >
                            Discogs
                          </a>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Right: Bandcamp Not Downloaded + MP3s Awaiting FLAC Upgrade */}
              <div className="lg:col-span-5 space-y-4">
                {audit.bandcamp_missing_high_signal?.length > 0 && (
                  <div className="sl-panel p-4 space-y-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="sl-display text-sm font-semibold" style={{ color: "var(--sl-good)" }}>
                        Already Paid on Bandcamp (Not in Vault)
                      </h3>
                      <span className="sl-mono text-[10px] sl-muted">{audit.bandcamp_missing_high_signal.length}</span>
                    </div>
                    <div className="space-y-1.5">
                      {audit.bandcamp_missing_high_signal.map(item => (
                        <div key={item.canonical_album_key} className="flex items-center justify-between gap-2 text-xs py-1 border-b sl-divider last:border-0">
                          <div className="min-w-0">
                            <div className="font-medium truncate">{item.artist} — {item.album}</div>
                            <div className="sl-mono text-[10px] sl-muted">{item.plays} plays{item.is_fav ? " · ★ Fav" : ""}</div>
                          </div>
                          {item.bandcamp_url && (
                            <a
                              href={item.bandcamp_url}
                              target="_blank"
                              rel="noreferrer"
                              className="sl-btn-good text-[10px] px-2 py-0.5 shrink-0"
                            >
                              Download FLAC
                            </a>
                          )}
                        </div>
                      ))}
                    </div>
                    {audit.bandcamp_quiet_nyp_count > 0 && (
                      <div className="text-[10px] sl-muted sl-mono pt-1">
                        ({audit.bandcamp_quiet_nyp_count} unplayed / NYP Bandcamp items quietly filtered out)
                      </div>
                    )}
                  </div>
                )}

                <div className="sl-panel p-4 space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="sl-display text-sm font-semibold flex items-center gap-1.5">
                      <ArrowUpCircle className="w-4 h-4" style={{ color: "var(--sl-accent-2)" }} />
                      MP3s Awaiting FLAC / CD Upgrade
                    </h3>
                    <span className="sl-mono text-[10px] sl-muted">{audit.mp3_upgrades?.length || 0}</span>
                  </div>
                  <div className="divide-y sl-divider max-h-[380px] overflow-y-auto pr-1">
                    {(audit.mp3_upgrades || []).map(item => (
                      <div key={item.vault_album_id} className="py-1.5 flex items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-2 min-w-0">
                          {item.cover_url ? (
                            <img src={item.cover_url} alt="" className="w-8 h-8 sl-sleeve object-cover border sl-divider shrink-0" />
                          ) : (
                            <div className="w-8 h-8 sl-sleeve sl-panel-sub shrink-0" />
                          )}
                          <div className="min-w-0">
                            <div className="font-medium truncate">{item.artist} — {item.album}</div>
                            <div className="sl-mono text-[10px] sl-muted">
                              {item.format_badge}{item.plays > 0 ? ` · ${item.plays} plays` : ""}{item.is_fav ? " · ★ Fav" : ""}
                            </div>
                          </div>
                        </div>
                        <a
                          href={item.bandcamp_url || `https://bandcamp.com/search?q=${encodeURIComponent(`${item.artist} ${item.album}`)}`}
                          target="_blank"
                          rel="noreferrer"
                          className="sl-btn-ghost sl-mono text-[10px] px-2 py-0.5 shrink-0"
                        >
                          BC
                        </a>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </div>
        )
      )}

      {/* ==================== LENS 5: MUSICDB ARCHIVE & STAYING POWER ==================== */}
      {lens === "musicdb" && (
        <MusicDbViewer
          onPlay={onPlay}
          nowPlaying={nowPlaying}
          isPlaying={isPlaying}
          onWarpToStar={warpToStarfield}
        />
      )}
    </div>
  );
}
