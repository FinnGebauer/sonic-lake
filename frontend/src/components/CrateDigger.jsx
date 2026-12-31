import React, { useEffect, useMemo, useState } from "react";
import {
  Play,
  Pause,
  Sparkles,
  Check,
  X,
  ExternalLink,
  Search,
  Disc3,
  RefreshCw,
  List,
  GalleryHorizontalEnd,
  Send,
  SlidersHorizontal,
  Heart,
  Compass,
} from "lucide-react";
import { hiResCover } from "../utils/coverUrl.js";
import CoverFlow from "./CoverFlow.jsx";

function extractSpotifyAlbumId(item) {
  if (item?.spotify_album_id) return item.spotify_album_id;
  const url = item?.spotify_url || "";
  const m = url.match(/album\/([A-Za-z0-9]+)/);
  return m ? m[1] : null;
}

function shortPlaylistName(name) {
  if (!name) return "";
  if (name.toLowerCase() === "need to listen") return "Backlog";
  const m = name.match(/^([A-Za-zÄÖÜäöü]{3})[A-Za-zÄÖÜäöü&\s]*(\d{4})$/);
  if (m) return `${m[1]} ${m[2].slice(2)}`;
  return name.length > 14 ? `${name.slice(0, 12)}…` : name;
}

const GERMAN_MONTHS = [
  "januar", "februar", "märz", "april", "mai", "juni",
  "juli", "august", "september", "oktober", "november", "dezember",
];

function findReleaseMonthPlaylist(releaseDate, allPlaylists, currentMonthId) {
  if (!releaseDate || releaseDate.length < 7 || !allPlaylists?.length) return null;
  const yr = releaseDate.slice(0, 4);
  const monIdx = Number(releaseDate.slice(5, 7)) - 1;
  if (monIdx < 0 || monIdx > 11) return null;
  const monDe = GERMAN_MONTHS[monIdx];
  const match = allPlaylists.find(p => {
    const nl = (p.name || "").toLowerCase();
    return nl.includes(yr) && nl.includes(monDe);
  });
  return match && match.id !== currentMonthId ? match : null;
}

export default function CrateDigger({
  onPlay,
  onSwitchTrack,
  nowPlaying,
  isPlaying,
  onTriage,
  currentMonthPlaylist,
  needToListenPlaylist,
  allPlaylists = [],
  onPlaylistMutated,
  initialSeed = null,
  onClearInitialSeed,
}) {
  // 4 opinionated Record Bins: 'backlog' | 'new' | 'missed' | 'wildcards'
  const [bin, setBin] = useState("backlog");
  const [layoutMode, setLayoutMode] = useState("flow"); // 'flow' (default) | 'list'

  // Tucked Tune Popover (defaults baked into Backlog / Wildcards)
  const [tuneOpen, setTuneOpen] = useState(false);
  const [era, setEra] = useState("backlog");
  const [brandNew, setBrandNew] = useState(true);
  const [minPop, setMinPop] = useState(15);
  const [maxPop, setMaxPop] = useState(65);
  const [seedAlbum, setSeedAlbum] = useState(null); // { key, label }
  const [rocchioStats, setRocchioStats] = useState({ pos: 0, outcomes: 0, neg: 0 });

  // Unified CLAP Vibe Search
  const [vibePrompt, setVibePrompt] = useState("");
  const [vibeMode, setVibeMode] = useState(false);
  const [vibeFocused, setVibeFocused] = useState(false);

  // Feeds
  const [crateItems, setCrateItems] = useState([]);
  const [crateLoading, setCrateLoading] = useState(false);
  const [radarData, setRadarData] = useState(null);
  const [radarLoading, setRadarLoading] = useState(false);
  const [radarRefreshing, setRadarRefreshing] = useState(false);
  const [radarUnheardOnly, setRadarUnheardOnly] = useState(true);
  const [radarSource, setRadarSource] = useState("all");
  const [radarLabel, setRadarLabel] = useState("");
  const [missedItems, setMissedItems] = useState([]);
  const [missedLoading, setMissedLoading] = useState(false);

  // Selection & Direct Push Feedback
  const [selectedKey, setSelectedKey] = useState(null);
  const [pushingKey, setPushingKey] = useState(null);
  const [deskToast, setDeskToast] = useState("");

  const activeItems = useMemo(() => {
    if (bin === "new") return radarData?.items || [];
    if (bin === "missed") return missedItems;
    return crateItems;
  }, [bin, radarData, missedItems, crateItems]);

  const selectedItem = useMemo(() => {
    if (!activeItems.length) return null;
    return activeItems.find(x => x.canonical_album_key === selectedKey) || activeItems[0];
  }, [activeItems, selectedKey]);

  const selectedIndex = useMemo(() => {
    if (!activeItems.length) return 0;
    const idx = activeItems.findIndex(x => x.canonical_album_key === selectedItem?.canonical_album_key);
    return idx >= 0 ? idx : 0;
  }, [activeItems, selectedItem]);

  useEffect(() => {
    if (!activeItems.length) {
      setSelectedKey(null);
      return;
    }
    if (!selectedKey || !activeItems.some(x => x.canonical_album_key === selectedKey)) {
      setSelectedKey(activeItems[0].canonical_album_key);
    }
  }, [activeItems, selectedKey]);

  async function loadRecs(targetBin = bin, overrideSeed = undefined) {
    const activeSeed = overrideSeed === undefined ? seedAlbum : overrideSeed;
    const isWild = targetBin === "wildcards";
    setCrateLoading(true);
    setVibeMode(false);
    try {
      const qs = new URLSearchParams({
        era: isWild ? "all" : era,
        pool: isWild ? "out_of_bubble" : "scene_graph",
        brand_new_artists: String(isWild ? true : brandNew),
        top: "24",
      });
      const effMin = isWild ? 0 : minPop;
      const effMax = isWild ? Math.min(maxPop, 55) : maxPop;
      if (effMin > 0) qs.set("min_pop", String(effMin));
      if (effMax < 100) qs.set("max_pop", String(effMax));
      if (activeSeed?.key) qs.set("seed_key", activeSeed.key);
      const res = await fetch(`/api/recommendations?${qs}`).then(r => r.json());
      const nextItems = res.items || [];
      setCrateItems(nextItems);
      setSelectedKey(nextItems[0]?.canonical_album_key || null);
      setRocchioStats({
        pos: res.positive_signals || 0,
        outcomes: res.outcome_signals || 0,
        neg: res.dismissed_signals || 0,
      });
    } finally {
      setCrateLoading(false);
    }
  }

  async function loadLabelRadar() {
    setRadarLoading(true);
    try {
      const qs = new URLSearchParams({
        unheard_only: String(radarUnheardOnly),
        source: radarSource,
        limit: "100",
      });
      if (radarLabel) qs.set("label", radarLabel);
      const res = await fetch(`/api/label-radar?${qs}`).then(r => r.json());
      setRadarData(res);
    } finally {
      setRadarLoading(false);
    }
  }

  async function loadMissed() {
    setMissedLoading(true);
    try {
      const res = await fetch("/api/rediscovery").then(r => r.json());
      setMissedItems(res.missed_by_favorites || []);
    } finally {
      setMissedLoading(false);
    }
  }

  async function refreshLabelRadar() {
    setRadarRefreshing(true);
    try {
      await fetch("/api/label-radar/refresh", { method: "POST" });
      await loadLabelRadar();
    } finally {
      setRadarRefreshing(false);
    }
  }

  async function runVibe(e) {
    e?.preventDefault();
    if (!vibePrompt.trim()) return;
    if (bin !== "backlog" && bin !== "wildcards") setBin("backlog");
    setCrateLoading(true);
    setVibeMode(true);
    setSeedAlbum(null);
    try {
      const res = await fetch("/api/vibe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: vibePrompt, unheard_only: true, top_k: 20 }),
      }).then(r => r.json());
      const nextItems = res.items || [];
      setCrateItems(nextItems);
      setSelectedKey(nextItems[0]?.canonical_album_key || null);
      setDeskToast("");
    } finally {
      setCrateLoading(false);
    }
  }

  useEffect(() => {
    if (initialSeed?.key) {
      setBin("backlog");
      setVibeMode(false);
      setSeedAlbum(initialSeed);
      onClearInitialSeed?.();
    }
  }, [initialSeed]);

  useEffect(() => {
    if (bin === "backlog" || bin === "wildcards") {
      loadRecs(bin);
    }
  }, [bin, era, brandNew, minPop, maxPop, seedAlbum]);

  useEffect(() => {
    loadLabelRadar();
  }, [radarUnheardOnly, radarSource, radarLabel]);

  useEffect(() => {
    loadMissed();
  }, []);

  function advanceAfterRemoval(removedKey) {
    const idx = activeItems.findIndex(x => x.canonical_album_key === removedKey);
    if (idx === -1) return;
    const nextItem = activeItems[idx + 1] || activeItems[idx - 1] || null;
    setSelectedKey(nextItem ? nextItem.canonical_album_key : null);
  }

  function removeLocally(key) {
    setCrateItems(prev => prev.filter(x => x.canonical_album_key !== key));
    setRadarData(prev => (prev ? { ...prev, items: prev.items.filter(x => x.canonical_album_key !== key) } : prev));
    setMissedItems(prev => prev.filter(x => x.canonical_album_key !== key));
  }

  async function handleAction(item, status) {
    if (!item) return;
    const key = item.canonical_album_key;
    advanceAfterRemoval(key);
    await onTriage(key, status, item.artist, item.album);
    removeLocally(key);
    if (status === "dismissed") {
      setRocchioStats(s => ({ ...s, neg: s.neg + 1 }));
    }
    setDeskToast("");
  }

  async function pushDirectToPlaylist(item, playlist) {
    if (!item || !playlist?.id) return;
    const key = item.canonical_album_key;
    setPushingKey(`${key}:${playlist.id}`);
    setDeskToast("");
    try {
      const res = await fetch(`/api/spotify/playlist/${encodeURIComponent(playlist.id)}/add-album`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          spotify_album_id: extractSpotifyAlbumId(item),
          canonical_album_key: key,
          artist: item.artist,
          album: item.album,
        }),
      });
      const d = await res.json();
      if (res.ok) {
        advanceAfterRemoval(key);
        removeLocally(key);
        setRocchioStats(s => ({ ...s, pos: s.pos + 1 }));
        setDeskToast(`✓ Added ${item.album} (${d.tracks_added} trk) → ${playlist.name}`);
        onPlaylistMutated?.();
      } else {
        setDeskToast(d.detail || "Could not push album to Spotify");
      }
    } finally {
      setPushingKey(null);
    }
  }

  async function playWithFeedback(item) {
    if (!item || !onPlay) return;
    const ok = await onPlay(item);
    if (ok === false) {
      setDeskToast(`No 30s preview available on Deezer for "${item.album}"`);
    }
  }

  // Keyboard triage: J/K navigate, P/Space audition, A direct push, H heard, X skip
  useEffect(() => {
    function onKey(e) {
      if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (!activeItems.length) return;
      const curIdx = activeItems.findIndex(x => x.canonical_album_key === selectedItem?.canonical_album_key);
      const k = e.key.toLowerCase();
      if (k === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        const next = activeItems[Math.min(activeItems.length - 1, Math.max(0, curIdx) + 1)];
        if (next) setSelectedKey(next.canonical_album_key);
      } else if (k === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        const prev = activeItems[Math.max(0, (curIdx === -1 ? 0 : curIdx) - 1)];
        if (prev) setSelectedKey(prev.canonical_album_key);
      } else if ((k === "p" || (e.code === "Space" && !nowPlaying)) && selectedItem) {
        e.preventDefault();
        playWithFeedback(selectedItem);
      } else if (k === "a" && selectedItem) {
        e.preventDefault();
        const primary = bin === "new" ? currentMonthPlaylist : needToListenPlaylist;
        if (primary && !selectedItem.bandcamp_only) pushDirectToPlaylist(selectedItem, primary);
      } else if (k === "h" && selectedItem) {
        e.preventDefault();
        handleAction(selectedItem, "heard");
      } else if (k === "x" && selectedItem) {
        e.preventDefault();
        handleAction(selectedItem, "dismissed");
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeItems, selectedItem, bin, currentMonthPlaylist, needToListenPlaylist, nowPlaying]);

  const quickVibes = [
    "heavy distorted punk rock and screaming vocals",
    "dreamy shoegaze reverb fuzzy electric guitars",
    "quiet soft acoustic folk guitar and gentle vocals",
    "energetic post-punk driving bassline and raw drums",
  ];

  const primaryPlaylist = bin === "new" ? currentMonthPlaylist : needToListenPlaylist;
  const secondaryPlaylist = bin === "new" ? needToListenPlaylist : currentMonthPlaylist;
  const isBusy = bin === "new" ? radarLoading : bin === "missed" ? missedLoading : crateLoading;

  // Auto-snap back to Backlog Dig if you clear the very last Missed by Favs album
  useEffect(() => {
    if (bin === "missed" && !missedLoading && missedItems.length === 0) {
      setBin("backlog");
    }
  }, [bin, missedLoading, missedItems.length]);

  const bins = [
    { id: "new", label: "New Releases", icon: Disc3, count: radarData?.unheard_count || 0, tone: "good" },
    { id: "backlog", label: "Backlog Dig", icon: Sparkles, tone: "accent" },
    ...(missedItems.length > 0
      ? [{ id: "missed", label: "Missed by Favs", icon: Heart, count: missedItems.length, tone: "gold" }]
      : []),
    { id: "wildcards", label: "Wildcards", icon: Compass, tone: "accent" },
  ];

  function triggerMoreLike(item) {
    setBin("backlog");
    setVibeMode(false);
    setSeedAlbum({ key: item.canonical_album_key, label: `${item.artist} — ${item.album}` });
    setDeskToast("");
  }

  function renderActionButtons(it, compact = false) {
    const isThisLoaded = nowPlaying && nowPlaying.key === it.canonical_album_key;
    const isThisPlaying = isThisLoaded && isPlaying;
    const relPl =
      bin === "new"
        ? findReleaseMonthPlaylist(it.release_date, allPlaylists, primaryPlaylist?.id)
        : null;

    return (
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <button
          onClick={() => playWithFeedback(it)}
          className="sl-btn-accent px-3 py-1.5 flex items-center gap-1.5"
          title="Audition 30s preview (Space / P)"
        >
          {isThisPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
          {isThisPlaying ? "Pause" : "Preview"}
        </button>

        {it.bandcamp_only && it.bandcamp_url ? (
          <a
            href={it.bandcamp_url}
            target="_blank"
            rel="noreferrer"
            className="sl-btn-good px-3 py-1.5 flex items-center gap-1.5"
          >
            <ExternalLink className="w-3.5 h-3.5" /> Bandcamp
          </a>
        ) : primaryPlaylist ? (
          <button
            disabled={pushingKey === `${it.canonical_album_key}:${primaryPlaylist.id}`}
            onClick={() => pushDirectToPlaylist(it, primaryPlaylist)}
            className="sl-btn-good px-3 py-1.5 flex items-center gap-1.5 disabled:opacity-45"
            title={`Append full album to ${primaryPlaylist.name} (A)`}
          >
            <Send className="w-3.5 h-3.5" />
            {pushingKey === `${it.canonical_album_key}:${primaryPlaylist.id}`
              ? "Adding..."
              : `+ ${primaryPlaylist.name.toLowerCase() === "need to listen" ? "Backlog" : shortPlaylistName(primaryPlaylist.name)}`}
          </button>
        ) : null}

        {relPl && !it.bandcamp_only && (
          <button
            disabled={pushingKey === `${it.canonical_album_key}:${relPl.id}`}
            onClick={() => pushDirectToPlaylist(it, relPl)}
            className="sl-btn-ghost px-2.5 py-1.5 disabled:opacity-45"
            title={`Route to release-month playlist: ${relPl.name}`}
          >
            + {shortPlaylistName(relPl.name)}
          </button>
        )}

        {secondaryPlaylist && !it.bandcamp_only && !compact && (
          <button
            disabled={pushingKey === `${it.canonical_album_key}:${secondaryPlaylist.id}`}
            onClick={() => pushDirectToPlaylist(it, secondaryPlaylist)}
            className="sl-btn-ghost px-2.5 py-1.5 disabled:opacity-45"
            title={`Append full album to ${secondaryPlaylist.name}`}
          >
            + {shortPlaylistName(secondaryPlaylist.name)}
          </button>
        )}

        <button
          onClick={() => handleAction(it, "heard")}
          className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1 hover:text-[var(--sl-accent-2)]"
          title="Already Heard (H)"
        >
          <Check className="w-3.5 h-3.5" /> Heard
        </button>
        <button
          onClick={() => handleAction(it, "dismissed")}
          className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1 hover:text-[var(--sl-bad)]"
          title="Skip (X)"
        >
          <X className="w-3.5 h-3.5" /> Skip
        </button>

        {(it.has_clap || it.clap_score != null) && (
          <button
            onClick={() => triggerMoreLike(it)}
            className="px-2.5 py-1.5 rounded font-medium flex items-center gap-1 transition"
            style={{
              background: "var(--sl-accent-2-soft)",
              border: "1px solid var(--sl-accent-2-border)",
              color: "var(--sl-accent-2)",
            }}
            title="Find unheard albums closest to this sound in 512-D CLAP space"
          >
            <Sparkles className="w-3 h-3" /> More like
          </button>
        )}

        <a
          href={`https://rateyourmusic.com/search?searchterm=${encodeURIComponent(`${it.artist} ${it.album}`)}&searchtype=l`}
          target="_blank"
          rel="noreferrer"
          className="sl-btn-ghost px-2 py-1.5 sl-mono text-[11px]"
          title="RateYourMusic"
        >
          RYM
        </a>
        <a
          href={
            it.bandcamp_url ||
            `https://bandcamp.com/search?q=${encodeURIComponent(`${it.artist} ${it.album}`)}&item_type=a`
          }
          target="_blank"
          rel="noreferrer"
          className="sl-btn-ghost px-2 py-1.5 sl-mono text-[11px]"
          title="Bandcamp"
        >
          BC
        </a>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Top Bar: 4 Record Bins + Flow/List Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="sl-pill-bar flex flex-wrap items-center gap-1 p-1 text-xs">
          {bins.map(({ id, label, icon: Icon, count, tone }) => {
            const active = bin === id;
            const activeStyle =
              tone === "good"
                ? { background: "var(--sl-good)", color: "var(--sl-good-fg)" }
                : tone === "gold"
                  ? { background: "var(--sl-accent-2)", color: "#14110F" }
                  : { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" };
            return (
              <button
                key={id}
                onClick={() => {
                  setBin(id);
                  if (id !== "backlog") setSeedAlbum(null);
                  setVibeMode(false);
                }}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded font-medium transition"
                style={active ? activeStyle : { color: "var(--sl-muted)" }}
              >
                <Icon className="w-3.5 h-3.5" />
                {label}
                {count > 0 && (
                  <span
                    className="text-[10px] sl-mono px-1.5 py-0 rounded-full"
                    style={
                      active
                        ? { background: "rgba(0,0,0,0.22)" }
                        : { background: "var(--sl-surface-2)", color: "var(--sl-text-soft)" }
                    }
                  >
                    {count}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {bin === "new" && (
            <button
              onClick={refreshLabelRadar}
              disabled={radarRefreshing}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded font-medium transition disabled:opacity-50"
              style={{
                border: "1px solid var(--sl-good-border)",
                background: "var(--sl-good-soft)",
                color: "var(--sl-good)",
              }}
            >
              <RefreshCw className={`w-3.5 h-3.5 ${radarRefreshing ? "animate-spin" : ""}`} />
              {radarRefreshing ? "Scanning..." : "Refresh Releases"}
            </button>
          )}

          {/* Streamlined Flow (Default) / List Toggle */}
          <div className="sl-pill-bar flex items-center p-0.5">
            <button
              onClick={() => setLayoutMode("flow")}
              className="flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-medium transition"
              style={
                layoutMode === "flow"
                  ? { background: "var(--sl-surface-2)", color: "var(--sl-text)" }
                  : { color: "var(--sl-muted)" }
              }
              title="3D Vinyl Cover Flow (default)"
            >
              <GalleryHorizontalEnd className="w-3.5 h-3.5" /> Flow
            </button>
            <button
              onClick={() => setLayoutMode("list")}
              className="flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-medium transition"
              style={
                layoutMode === "list"
                  ? { background: "var(--sl-surface-2)", color: "var(--sl-text)" }
                  : { color: "var(--sl-muted)" }
              }
              title="Compact Keyboard Triage List (J/K, P, A, H, X)"
            >
              <List className="w-3.5 h-3.5" /> List
            </button>
          </div>
        </div>
      </div>

      {/* Contextual Secondary Strip */}
      {bin === "new" ? (
        <div className="sl-panel px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            {[
              ["all", `All New (${radarData?.unheard_count || 0})`],
              ["artist", `My Artists (${radarData?.artist_count || 0})`],
              ["label", `Indie Labels (${radarData?.label_count || 0})`],
            ].map(([k, lbl]) => (
              <button
                key={k}
                onClick={() => {
                  setRadarSource(k);
                  if (k === "artist") setRadarLabel("");
                }}
                className="px-2.5 py-1 rounded border transition"
                style={
                  radarSource === k
                    ? { background: "var(--sl-good-soft)", borderColor: "var(--sl-good-border)", color: "var(--sl-good)", fontWeight: 600 }
                    : { background: "var(--sl-surface-2)", borderColor: "var(--sl-border)", color: "var(--sl-text-soft)" }
                }
              >
                {lbl}
              </button>
            ))}
            {radarSource !== "artist" && (radarData?.labels?.length || 0) > 0 && (
              <select
                value={radarLabel}
                onChange={e => setRadarLabel(e.target.value)}
                className="sl-input text-xs px-2 py-1"
              >
                <option value="">All 28 Indie Labels</option>
                {radarData.labels.map(l => (
                  <option key={l.name} value={l.name}>
                    {l.name} ({l.count})
                  </option>
                ))}
              </select>
            )}
          </div>
          <label className="flex items-center gap-1.5 sl-muted cursor-pointer">
            <input
              type="checkbox"
              checked={radarUnheardOnly}
              onChange={e => setRadarUnheardOnly(e.target.checked)}
              style={{ accentColor: "var(--sl-good)" }}
            />
            Unheard only
          </label>
        </div>
      ) : bin === "missed" ? (
        <div className="sl-panel px-3.5 py-2 flex items-center justify-between gap-2 text-xs sl-muted">
          <span>
            Guaranteed unheard studio albums by artists you&apos;ve already played 40+ times (or archived 2+ albums in MusicDB).
          </span>
          <span className="sl-mono text-[11px] shrink-0">{missedItems.length} albums</span>
        </div>
      ) : (
        /* Unified CLAP Vibe / Seed Bar + Collapsed Tune Popover */
        <div className="sl-panel px-3.5 py-2.5 space-y-2 text-xs relative">
          <div className="flex flex-wrap items-center gap-2">
            <form onSubmit={runVibe} className="flex-1 min-w-[220px] flex items-center gap-2">
              <div className="relative flex-1">
                <Search className="w-3.5 h-3.5 sl-muted absolute left-2.5 top-2" />
                <input
                  value={vibePrompt}
                  onFocus={() => setVibeFocused(true)}
                  onBlur={() => setTimeout(() => setVibeFocused(false), 160)}
                  onChange={e => setVibePrompt(e.target.value)}
                  placeholder="Describe a vibe in 512-D CLAP space (e.g. 'raw screamo', 'dreamy shoegaze')..."
                  className="sl-input w-full pl-8 pr-3 py-1.5 text-xs"
                />
              </div>
              <button type="submit" disabled={!vibePrompt.trim()} className="sl-btn-accent px-3 py-1.5 shrink-0 disabled:opacity-40">
                Vibe
              </button>
              {vibeMode && (
                <button
                  type="button"
                  onClick={() => {
                    setVibePrompt("");
                    loadRecs(bin);
                  }}
                  className="sl-btn-ghost px-2 py-1.5 shrink-0"
                >
                  Reset
                </button>
              )}
            </form>

            {seedAlbum && (
              <span
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px]"
                style={{ background: "var(--sl-accent-2-soft)", border: "1px solid var(--sl-accent-2-border)", color: "var(--sl-accent-2)" }}
              >
                <Sparkles className="w-3 h-3" /> Like: {seedAlbum.label}
                <button onClick={() => setSeedAlbum(null)} className="hover:opacity-75" title="Clear seed">
                  <X className="w-3 h-3" />
                </button>
              </span>
            )}

            {bin === "backlog" && (
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setTuneOpen(v => !v)}
                  className="sl-btn-ghost px-2.5 py-1.5 flex items-center gap-1.5"
                  style={tuneOpen ? { borderColor: "var(--sl-accent-border)", color: "var(--sl-accent)" } : undefined}
                >
                  <SlidersHorizontal className="w-3.5 h-3.5" /> Tune
                </button>
                {tuneOpen && (
                  <div
                    className="sl-panel absolute right-0 top-full mt-2 w-72 p-3.5 space-y-3 shadow-2xl z-30"
                    style={{ borderColor: "var(--sl-border-strong)" }}
                  >
                    <div className="flex items-center justify-between">
                      <span className="sl-mono text-[10px] uppercase tracking-wider sl-muted">Crate Tuning</span>
                      {(rocchioStats.pos > 0 || rocchioStats.neg > 0) && (
                        <span className="sl-mono text-[10px] sl-muted">
                          Rocchio +{rocchioStats.pos} / −{rocchioStats.neg}
                        </span>
                      )}
                    </div>
                    <div className="space-y-1">
                      <label className="text-[11px] sl-muted">Era</label>
                      <select value={era} onChange={e => setEra(e.target.value)} className="sl-input w-full px-2 py-1 text-xs">
                        <option value="backlog">Backlog (Pre-2025)</option>
                        <option value="all">All Eras</option>
                        <option value="recent">Recent (2025+)</option>
                        <option value="classic">Pre-2018 Classics</option>
                      </select>
                    </div>
                    <label className="flex items-center gap-2 text-xs cursor-pointer">
                      <input
                        type="checkbox"
                        checked={brandNew}
                        onChange={e => setBrandNew(e.target.checked)}
                        style={{ accentColor: "var(--sl-accent)" }}
                      />
                      Brand-new artists only (0 plays)
                    </label>
                    <div className="space-y-1">
                      <div className="flex justify-between sl-mono text-[11px] sl-muted">
                        <span>Min Pop</span>
                        <span>{minPop}</span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={60}
                        step={5}
                        value={minPop}
                        onChange={e => setMinPop(Number(e.target.value))}
                        className="w-full"
                        style={{ accentColor: "var(--sl-accent)" }}
                      />
                    </div>
                    <div className="space-y-1">
                      <div className="flex justify-between sl-mono text-[11px] sl-muted">
                        <span>Max Pop</span>
                        <span>{maxPop}</span>
                      </div>
                      <input
                        type="range"
                        min={20}
                        max={100}
                        step={5}
                        value={maxPop}
                        onChange={e => setMaxPop(Number(e.target.value))}
                        className="w-full"
                        style={{ accentColor: "var(--sl-accent)" }}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {vibeFocused && !vibePrompt && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {quickVibes.map(v => (
                <button
                  key={v}
                  type="button"
                  onMouseDown={e => {
                    e.preventDefault();
                    setVibePrompt(v);
                  }}
                  className="sl-btn-ghost px-2 py-0.5 text-[11px]"
                >
                  {v}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {deskToast && (
        <div
          className="sl-mono text-xs px-3 py-2 rounded"
          style={{ background: "var(--sl-good-soft)", border: "1px solid var(--sl-good-border)", color: "var(--sl-good)" }}
        >
          {deskToast}
        </div>
      )}

      {/* Main Content: Cover Flow (Default) or Compact Keyboard Triage List */}
      {isBusy ? (
        <div className="sl-panel py-20 text-center text-xs sl-muted">
          {bin === "new"
            ? "Loading fresh artist & indie label drops..."
            : bin === "missed"
              ? "Scanning unheard albums by your favorite artists..."
              : "Scoring unheard records across all 5 towers..."}
        </div>
      ) : !activeItems.length ? (
        <div className="sl-panel py-20 text-center text-xs sl-muted">
          No unheard records match this bin right now.
        </div>
      ) : layoutMode === "flow" ? (
        <CoverFlow
          items={activeItems}
          activeIndex={selectedIndex}
          onChangeIndex={idx => {
            const it = activeItems[idx];
            if (it) setSelectedKey(it.canonical_album_key);
          }}
          playingKey={isPlaying ? nowPlaying?.key : null}
          onCenterClick={it => playWithFeedback(it)}
          renderCornerBadge={it => (
            <>
              <div className="flex items-center gap-1">
                {it.on_bandcamp_wishlist && (
                  <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded" style={{ background: "rgba(15,23,42,0.86)", color: "#7DD3FC" }}>
                    BC Wish
                  </span>
                )}
                {it.candidate_pool === "out_of_bubble" && (
                  <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded uppercase" style={{ background: "rgba(24,20,16,0.86)", color: "#D9A441" }}>
                    Wildcard
                  </span>
                )}
                {bin === "missed" && it.artist_plays > 0 && (
                  <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded" style={{ background: "rgba(13,26,18,0.86)", color: "#6BBF8E" }}>
                    {it.artist_plays}p artist
                  </span>
                )}
                {bin === "new" && (it.source_kind === "artist" || it.source_kind === "both" || it.artist_plays > 0) && (
                  <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded" style={{ background: "rgba(13,26,18,0.86)", color: "#6BBF8E" }}>
                    My Artist{it.artist_plays > 0 ? ` · ${it.artist_plays}p` : ""}
                  </span>
                )}
              </div>
              <span className="sl-mono text-[10px] px-1.5 py-0.5 rounded" style={{ background: "rgba(0,0,0,0.68)", color: "#fff" }}>
                {bin === "new"
                  ? it.release_date?.slice(5) || ""
                  : vibeMode
                    ? `${(it.vibe_score * 100).toFixed(0)}%`
                    : it.release_year || it.year || ""}
              </span>
            </>
          )}
          renderBottomStrip={it => {
            const isThisLoaded = nowPlaying && nowPlaying.key === it.canonical_album_key;
            return (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex flex-wrap items-baseline gap-2">
                      <h3 className="sl-display text-lg font-semibold truncate">{it.album}</h3>
                      <span className="text-sm sl-text-soft truncate">{it.artist}</span>
                    </div>
                    <div className="sl-mono text-[11px] sl-muted flex flex-wrap items-center gap-1.5">
                      <span>{it.release_year || it.year || it.release_date || "—"}</span>
                      {(it.watched_label || it.label) && <span>· {it.watched_label || it.label}</span>}
                      {it.popularity != null && <span>· pop {it.popularity}</span>}
                    </div>
                    {it.why && <div className="text-xs sl-text-soft pt-0.5 line-clamp-2">{it.why}</div>}
                  </div>
                  {renderActionButtons(it)}
                </div>

                {isThisLoaded && nowPlaying?.tracks?.length > 0 && (
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5 pt-2 border-t sl-divider">
                    {nowPlaying.tracks.slice(0, 4).map((tr, i) => {
                      const active = i === nowPlaying.idx;
                      return (
                        <button
                          key={tr.id}
                          onClick={() => (active ? onPlay(it) : onSwitchTrack?.(i))}
                          className="text-left px-2.5 py-1.5 rounded text-xs flex items-center justify-between gap-2 transition"
                          style={
                            active
                              ? { background: "var(--sl-accent-soft)", border: "1px solid var(--sl-accent-border)", color: "var(--sl-text)" }
                              : { background: "var(--sl-surface-2)", border: "1px solid transparent", color: "var(--sl-text-soft)" }
                          }
                        >
                          <span className="truncate">
                            <span className="sl-mono text-[10px] sl-muted mr-1">{i + 1}.</span>
                            {tr.title}
                          </span>
                          <span className="sl-mono text-[10px] shrink-0" style={{ color: active ? "var(--sl-accent)" : "var(--sl-muted)" }}>
                            {active && isPlaying ? "❚❚" : "▶"}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          }}
        />
      ) : (
        /* High-Density Keyboard Triage List + Sticky Desk */
        <div className="flex flex-col-reverse lg:flex-row gap-5 items-start">
          <div className="flex-1 min-w-0 w-full sl-panel overflow-hidden">
            <div
              className="px-4 py-2 flex flex-wrap items-center justify-between gap-2 border-b sl-divider"
              style={{ background: "var(--sl-surface-2)" }}
            >
              <span className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
                {activeItems.length} albums · keyboard triage
              </span>
              <div className="sl-mono text-[10px] flex flex-wrap items-center gap-1.5 sl-muted">
                <span>J/K move</span> · <span>P play</span> · <span>A add</span> · <span>H heard</span> · <span>X skip</span>
              </div>
            </div>
            <div className="divide-y sl-divider">
              {activeItems.map(it => {
                const key = it.canonical_album_key;
                const isSelected = selectedItem?.canonical_album_key === key;
                return (
                  <button
                    key={key}
                    onClick={() => setSelectedKey(key)}
                    onDoubleClick={() => playWithFeedback(it)}
                    className="w-full text-left grid grid-cols-12 items-center px-3.5 py-2 text-xs transition hover:bg-[var(--sl-surface-2)]"
                    style={isSelected ? { background: "var(--sl-surface-2)", boxShadow: "inset 3px 0 0 var(--sl-accent)" } : undefined}
                  >
                    <div className="col-span-6 flex items-center gap-3 min-w-0 pr-2">
                      {it.cover_url ? (
                        <img src={hiResCover(it.cover_url)} alt="" className="w-9 h-9 sl-sleeve object-cover shrink-0 border sl-divider" loading="lazy" />
                      ) : (
                        <div className="w-9 h-9 sl-sleeve shrink-0 border sl-divider" style={{ background: "var(--sl-rail)" }} />
                      )}
                      <div className="min-w-0">
                        <div className="font-semibold truncate">{it.album}</div>
                        <div className="text-[11px] sl-muted truncate">{it.artist}</div>
                      </div>
                    </div>
                    <div className="col-span-3 text-[11px] sl-muted truncate pr-2">
                      {it.watched_label || it.label || (it.artist_plays ? `${it.artist_plays}p artist` : "—")}
                    </div>
                    <div className="col-span-1 sl-mono text-[11px] sl-muted">
                      {it.release_year || it.year || it.release_date?.slice(0, 4) || ""}
                    </div>
                    <div className="col-span-2 text-right sl-mono text-[11px]" style={{ color: "var(--sl-accent)" }}>
                      {bin === "new"
                        ? it.release_date?.slice(5)
                        : vibeMode
                          ? `${(it.vibe_score * 100).toFixed(0)}%`
                          : it.popularity != null
                            ? `pop ${it.popularity}`
                            : ""}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Sticky Compact Listening Desk for List Mode */}
          {selectedItem && (
            <aside className="w-full lg:w-[360px] shrink-0 lg:sticky lg:top-4 sl-panel p-4 space-y-3">
              <div className="flex gap-3 items-start">
                <div
                  onClick={() => playWithFeedback(selectedItem)}
                  className="relative w-24 h-24 shrink-0 overflow-hidden sl-sleeve cursor-pointer group"
                  style={{ background: "var(--sl-surface-2)", border: "1px solid var(--sl-border)" }}
                >
                  {selectedItem.cover_url && (
                    <img src={hiResCover(selectedItem.cover_url)} alt="" className="w-full h-full object-cover" />
                  )}
                  <div className="absolute inset-0 bg-black/20 group-hover:bg-black/40 transition flex items-center justify-center">
                    <span className="w-9 h-9 rounded-full flex items-center justify-center" style={{ background: "var(--sl-accent)", color: "var(--sl-accent-fg)" }}>
                      {nowPlaying?.key === selectedItem.canonical_album_key && isPlaying ? (
                        <Pause className="w-4 h-4" />
                      ) : (
                        <Play className="w-4 h-4 ml-0.5" />
                      )}
                    </span>
                  </div>
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <h3 className="sl-display text-base font-semibold leading-snug line-clamp-2">{selectedItem.album}</h3>
                  <div className="text-xs sl-text-soft truncate">{selectedItem.artist}</div>
                  <div className="sl-mono text-[10px] sl-muted">
                    {selectedItem.release_year || selectedItem.year || selectedItem.release_date || "—"}
                    {selectedItem.popularity != null ? ` · pop ${selectedItem.popularity}` : ""}
                  </div>
                </div>
              </div>
              {selectedItem.why && <div className="sl-panel-sub px-3 py-2 text-xs sl-text-soft">{selectedItem.why}</div>}
              {renderActionButtons(selectedItem, true)}
            </aside>
          )}
        </div>
      )}
    </div>
  );
}
