/**
 * Audiophile Dual-Deck Gapless Audio Player hook for Sonic Lake.
 *
 * Features:
 * - True dual-deck (`deckA` / `deckB`) gapless track switching for lossless Vault albums:
 *   while Deck A plays track N, Deck B preloads track N+1 and swaps instantaneously on `ended`.
 * - Full macOS Media Session integration (Control Center, AirPods, Lock Screen metadata,
 *   play/pause/next/prev, seekto scrubbing, and live position state).
 * - Persistent Vault playback resume-on-launch & volume memory via `localStorage`.
 * - Automatic ListenBrainz `playing_now` + completed-track scrobbling.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { getPreview, getVaultAlbums, scrobbleVaultTrack } from "../api/client";
import type { VaultAlbum } from "../types/api.generated";
import { hiResCover } from "../utils/coverUrl.js";

const STORAGE_KEY = "sonic_lake_player_v1";

export interface PlayerTrack {
  id: string | number;
  title: string;
  track_num?: number;
  duration_s?: number;
  duration?: number;
  stream_url?: string;
  preview?: string;
}

export interface NowPlayingState {
  source: "vault" | "preview";
  vault_album_id?: string;
  key: string;
  artist: string;
  album: string;
  cover?: string | null;
  format_badge?: string;
  is_lossless?: boolean;
  tracks: PlayerTrack[];
  idx: number;
}

export interface PlayableAlbumLike {
  owned_vault?: boolean;
  vault_album_id?: string;
  canonical_album_key?: string;
  key?: string;
  artist: string;
  album: string;
  cover_url?: string | null;
}

interface PersistedState {
  nowPlaying?: NowPlayingState;
  curTime?: number;
  volume?: number;
  albumQueue?: VaultAlbum[];
}

function trackAudioUrl(source: "vault" | "preview", track: PlayerTrack | undefined): string {
  if (!track) return "";
  return source === "vault" ? track.stream_url || track.preview || "" : track.preview || "";
}

function trackExpectedDuration(source: "vault" | "preview", track: PlayerTrack | undefined): number {
  if (!track) return 0;
  if (source === "vault") return track.duration_s || 0;
  return track.duration || 30;
}

function loadPersistedState(): PersistedState {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    return JSON.parse(raw) as PersistedState;
  } catch {
    return {};
  }
}

function savePersistedState(state: PersistedState): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // ignore storage quota errors
  }
}

export function useAudioPlayer() {
  const persistedRef = useRef<PersistedState | null>(null);
  if (persistedRef.current === null) {
    persistedRef.current = loadPersistedState();
  }

  const initialVault =
    persistedRef.current.nowPlaying?.source === "vault" &&
    persistedRef.current.nowPlaying.tracks?.length > 0
      ? persistedRef.current.nowPlaying
      : null;
  const initialVolume =
    typeof persistedRef.current.volume === "number" &&
    persistedRef.current.volume >= 0 &&
    persistedRef.current.volume <= 1
      ? persistedRef.current.volume
      : 1;

  const initialQueue = Array.isArray(persistedRef.current.albumQueue)
    ? persistedRef.current.albumQueue
    : [];

  const [nowPlaying, setNowPlaying] = useState<NowPlayingState | null>(initialVault);
  const [albumQueue, setAlbumQueue] = useState<VaultAlbum[]>(initialQueue);
  const [isPlaying, setIsPlaying] = useState(false);
  const [curTime, setCurTime] = useState<number>(initialVault ? persistedRef.current.curTime || 0 : 0);
  const [durTime, setDurTime] = useState<number>(
    initialVault ? trackExpectedDuration("vault", initialVault.tracks[initialVault.idx]) : 0
  );
  const [volume, setVolumeState] = useState<number>(initialVolume);
  const [scrobbledTrackId, setScrobbledTrackId] = useState<string | null>(null);
  // Only claim macOS MediaSession after the user actively plays in this session
  const [sessionActivated, setSessionActivated] = useState(false);

  // Persistent dual audio decks (never unmounted on tab switches!)
  const decksRef = useRef<[HTMLAudioElement, HTMLAudioElement] | null>(null);
  const activeIdxRef = useRef<0 | 1>(0);
  const preloadedUrlRef = useRef<string>("");
  const nowPlayingRef = useRef<NowPlayingState | null>(nowPlaying);
  const albumQueueRef = useRef<VaultAlbum[]>(albumQueue);
  const volumeRef = useRef<number>(volume);
  const curTimeRef = useRef<number>(curTime);
  const durTimeRef = useRef<number>(durTime);
  const lastPersistRef = useRef<number>(0);
  const lastHiddenAtRef = useRef<number>(0);
  const suppressMediaPlayUntilRef = useRef<number>(0);
  const scrobbleRef = useRef<{ trackId: string | null; startedAt: number; scrobbled: boolean }>({
    trackId: null,
    startedAt: 0,
    scrobbled: false,
  });

  nowPlayingRef.current = nowPlaying;
  albumQueueRef.current = albumQueue;
  volumeRef.current = volume;
  curTimeRef.current = curTime;
  durTimeRef.current = durTime;

  const getDecks = useCallback((): [HTMLAudioElement, HTMLAudioElement] => {
    if (!decksRef.current) {
      const a = new Audio();
      const b = new Audio();
      a.preload = "auto";
      b.preload = "auto";
      a.volume = volumeRef.current;
      b.volume = volumeRef.current;
      decksRef.current = [a, b];
    }
    return decksRef.current;
  }, []);

  const getActiveDeck = useCallback((): HTMLAudioElement => {
    const decks = getDecks();
    return decks[activeIdxRef.current];
  }, [getDecks]);

  const getStandbyDeck = useCallback((): HTMLAudioElement => {
    const decks = getDecks();
    return decks[activeIdxRef.current === 0 ? 1 : 0];
  }, [getDecks]);

  const persistNow = useCallback(
    (np: NowPlayingState | null, timeSec: number, vol: number, queue?: VaultAlbum[]) => {
      const q = queue ?? albumQueueRef.current;
      if (np?.source === "vault") {
        savePersistedState({ nowPlaying: np, curTime: timeSec, volume: vol, albumQueue: q });
      } else {
        const prev = loadPersistedState();
        savePersistedState({ ...prev, volume: vol, albumQueue: q });
      }
      lastPersistRef.current = Date.now();
    },
    []
  );

  const fireVaultPlayingNow = useCallback((track: PlayerTrack | undefined) => {
    const tid = track?.id != null ? String(track.id) : null;
    if (!tid) return;
    scrobbleRef.current = {
      trackId: tid,
      startedAt: Math.floor(Date.now() / 1000),
      scrobbled: false,
    };
    setScrobbledTrackId(null);
    scrobbleVaultTrack({ track_id: tid, mode: "playing_now" }).catch(() => {});
  }, []);

  const preloadNextTrack = useCallback(
    (source: "vault" | "preview", tracks: PlayerTrack[], idx: number) => {
      const standby = getStandbyDeck();
      const next = tracks[idx + 1];
      let nextUrl = source === "vault" ? trackAudioUrl(source, next) : "";
      // On the final track of a Vault album, pre-buffer Track 1 of the first Up Next album!
      if (!nextUrl && source === "vault" && albumQueueRef.current.length > 0) {
        nextUrl = trackAudioUrl("vault", albumQueueRef.current[0]?.tracks?.[0]);
      }
      if (nextUrl && preloadedUrlRef.current !== nextUrl) {
        standby.pause();
        standby.src = nextUrl;
        standby.volume = volumeRef.current;
        standby.load();
        preloadedUrlRef.current = nextUrl;
      } else if (!nextUrl) {
        standby.pause();
        standby.removeAttribute("src");
        preloadedUrlRef.current = "";
      }
    },
    [getStandbyDeck]
  );

  const playUrlOnActive = useCallback(
    (url: string, startAt = 0, usePreloadedIfMatching = false) => {
      if (!url) return;
      setSessionActivated(true);
      const decks = getDecks();
      const active = decks[activeIdxRef.current];
      const standby = decks[activeIdxRef.current === 0 ? 1 : 0];

      // True gapless swap: if the standby deck already buffered this exact URL, flip decks immediately!
      if (usePreloadedIfMatching && preloadedUrlRef.current === url && standby.readyState >= 2) {
        active.pause();
        activeIdxRef.current = activeIdxRef.current === 0 ? 1 : 0;
        preloadedUrlRef.current = "";
        standby.volume = volumeRef.current;
        standby.currentTime = startAt;
        standby.play().catch(() => {});
        return;
      }

      active.pause();
      active.src = url;
      active.volume = volumeRef.current;
      if (startAt > 0) {
        const onMeta = () => {
          active.currentTime = startAt;
          active.removeEventListener("loadedmetadata", onMeta);
        };
        active.addEventListener("loadedmetadata", onMeta);
      }
      active.play().catch(() => {});
    },
    [getDecks]
  );

  const switchTrack = useCallback(
    (idx: number, gapless = false) => {
      const np = nowPlayingRef.current;
      if (!np || !np.tracks[idx]) return;
      const tr = np.tracks[idx];
      const nextState: NowPlayingState = { ...np, idx };
      setNowPlaying(nextState);
      nowPlayingRef.current = nextState;
      setCurTime(0);
      setDurTime(trackExpectedDuration(np.source, tr));

      const url = trackAudioUrl(np.source, tr);
      playUrlOnActive(url, 0, gapless && np.source === "vault");
      if (np.source === "vault") {
        fireVaultPlayingNow(tr);
        preloadNextTrack("vault", np.tracks, idx);
        persistNow(nextState, 0, volumeRef.current);
      }
    },
    [fireVaultPlayingNow, persistNow, playUrlOnActive, preloadNextTrack]
  );

  const togglePlayPause = useCallback(() => {
    const np = nowPlayingRef.current;
    if (!np) return;
    const active = getActiveDeck();
    if (!active.src) {
      // Restored from localStorage on launch: hydrate audio src at saved timestamp
      const tr = np.tracks[np.idx];
      const url = trackAudioUrl(np.source, tr);
      playUrlOnActive(url, curTimeRef.current, false);
      if (np.source === "vault") {
        fireVaultPlayingNow(tr);
        preloadNextTrack("vault", np.tracks, np.idx);
      }
      return;
    }
    if (active.paused) {
      setSessionActivated(true);
      active.play().catch(() => {});
    } else {
      active.pause();
    }
  }, [fireVaultPlayingNow, getActiveDeck, playUrlOnActive, preloadNextTrack]);

  const seekTo = useCallback(
    (sec: number) => {
      const clamped = Math.max(0, Math.min(sec, durTimeRef.current || sec));
      setCurTime(clamped);
      curTimeRef.current = clamped;
      const active = getActiveDeck();
      if (active.src) {
        active.currentTime = clamped;
      }
      persistNow(nowPlayingRef.current, clamped, volumeRef.current);
    },
    [getActiveDeck, persistNow]
  );

  const setVolume = useCallback(
    (nextVol: number) => {
      const clamped = Math.max(0, Math.min(1, nextVol));
      setVolumeState(clamped);
      volumeRef.current = clamped;
      const [a, b] = getDecks();
      a.volume = clamped;
      b.volume = clamped;
      persistNow(nowPlayingRef.current, curTimeRef.current, clamped);
    },
    [getDecks, persistNow]
  );

  const enqueueVaultAlbum = useCallback(
    (alb: VaultAlbum): boolean => {
      if (!alb?.tracks?.length) return false;
      const exists = albumQueueRef.current.some(a => a.vault_album_id === alb.vault_album_id);
      if (exists) return false;
      const nextQueue = [...albumQueueRef.current, alb];
      albumQueueRef.current = nextQueue;
      setAlbumQueue(nextQueue);
      persistNow(nowPlayingRef.current, curTimeRef.current, volumeRef.current, nextQueue);
      // If we're already on the last track of a Vault album, pre-buffer Track 1 of this queued album
      const np = nowPlayingRef.current;
      if (np?.source === "vault" && np.idx === np.tracks.length - 1 && nextQueue.length === 1) {
        preloadNextTrack("vault", np.tracks, np.idx);
      }
      return true;
    },
    [persistNow, preloadNextTrack]
  );

  const removeQueuedAlbum = useCallback(
    (vaultAlbumId: string) => {
      const nextQueue = albumQueueRef.current.filter(a => a.vault_album_id !== vaultAlbumId);
      albumQueueRef.current = nextQueue;
      setAlbumQueue(nextQueue);
      persistNow(nowPlayingRef.current, curTimeRef.current, volumeRef.current, nextQueue);
    },
    [persistNow]
  );

  const clearAlbumQueue = useCallback(() => {
    albumQueueRef.current = [];
    setAlbumQueue([]);
    persistNow(nowPlayingRef.current, curTimeRef.current, volumeRef.current, []);
  }, [persistNow]);

  const playVaultAlbum = useCallback(
    (alb: VaultAlbum, trackIdx = 0, gapless = false): boolean => {
      if (!alb?.tracks?.length) return false;
      const safeIdx = Math.max(0, Math.min(trackIdx, alb.tracks.length - 1));
      const cur = nowPlayingRef.current;
      if (!gapless && cur?.source === "vault" && cur.vault_album_id === alb.vault_album_id && cur.idx === safeIdx) {
        togglePlayPause();
        return true;
      }
      const tr = alb.tracks[safeIdx];
      const nextState: NowPlayingState = {
        source: "vault",
        vault_album_id: alb.vault_album_id,
        key: alb.canonical_album_key,
        artist: alb.artist,
        album: alb.album,
        cover: alb.cover_url,
        format_badge: alb.format_badge,
        is_lossless: alb.is_lossless,
        tracks: alb.tracks,
        idx: safeIdx,
      };
      setNowPlaying(nextState);
      nowPlayingRef.current = nextState;
      setCurTime(0);
      setDurTime(tr.duration_s || 0);
      fireVaultPlayingNow(tr);
      playUrlOnActive(tr.stream_url, 0, gapless);
      preloadNextTrack("vault", alb.tracks, safeIdx);
      persistNow(nextState, 0, volumeRef.current);
      return true;
    },
    [fireVaultPlayingNow, persistNow, playUrlOnActive, preloadNextTrack, togglePlayPause]
  );

  const playVaultById = useCallback(
    async (vaultAlbumId: string): Promise<boolean> => {
      try {
        const d = await getVaultAlbums();
        const alb = (d.albums || []).find(a => a.vault_album_id === vaultAlbumId);
        if (alb) return playVaultAlbum(alb, 0);
      } catch {
        // fallback to preview
      }
      return false;
    },
    [playVaultAlbum]
  );

  const playAlbum = useCallback(
    async (item: PlayableAlbumLike, trackIdx = 0): Promise<boolean> => {
      try {
        if (item.owned_vault && item.vault_album_id) {
          const ok = await playVaultById(item.vault_album_id);
          if (ok) return true;
        }
        const key = item.canonical_album_key || item.key || "";
        const cur = nowPlayingRef.current;
        if (cur && cur.source !== "vault" && cur.key === key && cur.tracks?.length) {
          if (trackIdx !== cur.idx && cur.tracks[trackIdx]) {
            switchTrack(trackIdx, false);
          } else {
            togglePlayPause();
          }
          return true;
        }
        const data = await getPreview(key, item.artist, item.album);
        if (!data.tracks?.length) return false;
        const safeIdx = Math.min(trackIdx, data.tracks.length - 1);
        const nextState: NowPlayingState = {
          source: "preview",
          key,
          artist: item.artist,
          album: item.album,
          cover: data.cover || item.cover_url,
          tracks: data.tracks,
          idx: safeIdx,
        };
        setNowPlaying(nextState);
        nowPlayingRef.current = nextState;
        setCurTime(0);
        setDurTime(data.tracks[safeIdx].duration || 30);
        playUrlOnActive(data.tracks[safeIdx].preview, 0, false);
        preloadNextTrack("preview", data.tracks, safeIdx);
        return true;
      } catch {
        return false;
      }
    },
    [playUrlOnActive, playVaultById, preloadNextTrack, switchTrack, togglePlayPause]
  );

  // Wire persistent event listeners on BOTH decks once
  useEffect(() => {
    const decks = getDecks();

    const makeHandlers = (deckIdx: 0 | 1) => {
      const onPlay = () => {
        if (activeIdxRef.current !== deckIdx) return;
        setIsPlaying(true);
        if ("mediaSession" in navigator) {
          try {
            navigator.mediaSession.playbackState = "playing";
          } catch {
            // ignore
          }
        }
      };

      const onPause = () => {
        if (activeIdxRef.current !== deckIdx) return;
        setIsPlaying(false);
        persistNow(nowPlayingRef.current, decks[deckIdx].currentTime || 0, volumeRef.current);
        if ("mediaSession" in navigator) {
          try {
            navigator.mediaSession.playbackState = "paused";
          } catch {
            // ignore
          }
        }
      };

      const onTimeUpdate = () => {
        if (activeIdxRef.current !== deckIdx) return;
        const a = decks[deckIdx];
        const t = a.currentTime || 0;
        const d =
          Number.isFinite(a.duration) && a.duration > 0 ? a.duration : durTimeRef.current || 0;
        setCurTime(t);
        if (Number.isFinite(a.duration) && a.duration > 0 && a.duration !== durTimeRef.current) {
          setDurTime(a.duration);
        }

        // Update macOS Control Center live scrubber
        if ("mediaSession" in navigator && typeof navigator.mediaSession.setPositionState === "function" && d > 0) {
          try {
            navigator.mediaSession.setPositionState({
              duration: d,
              playbackRate: a.playbackRate || 1,
              position: Math.min(t, d),
            });
          } catch {
            // ignore invalid position state during track switch
          }
        }

        // Throttled resume-state persistence (every 3s)
        if (nowPlayingRef.current?.source === "vault" && Date.now() - lastPersistRef.current > 3000) {
          persistNow(nowPlayingRef.current, t, volumeRef.current);
        }

        // ListenBrainz scrobble at 50% or 4 minutes (whichever comes first)
        if (
          nowPlayingRef.current?.source === "vault" &&
          !scrobbleRef.current.scrobbled &&
          scrobbleRef.current.trackId
        ) {
          const threshold = d >= 30 ? Math.min(d * 0.5, 240) : Math.max(10, d * 0.8);
          if (d >= 10 && t >= threshold) {
            scrobbleRef.current.scrobbled = true;
            const tid = scrobbleRef.current.trackId;
            scrobbleVaultTrack({
              track_id: tid,
              mode: "single",
              listened_at: scrobbleRef.current.startedAt,
            })
              .then(res => {
                if (res?.ok) setScrobbledTrackId(tid);
              })
              .catch(() => {});
          }
        }
      };

      const onEnded = () => {
        if (activeIdxRef.current !== deckIdx) return;
        const np = nowPlayingRef.current;
        if (np?.source === "vault" && np.idx + 1 < np.tracks.length) {
          switchTrack(np.idx + 1, true);
        } else if (np?.source === "vault" && albumQueueRef.current.length > 0) {
          // Advance seamlessly to the next queued full album
          const [nextAlbum, ...rest] = albumQueueRef.current;
          albumQueueRef.current = rest;
          setAlbumQueue(rest);
          playVaultAlbum(nextAlbum, 0, true);
        } else {
          setIsPlaying(false);
        }
      };

      return { onPlay, onPause, onTimeUpdate, onEnded };
    };

    const h0 = makeHandlers(0);
    const h1 = makeHandlers(1);
    const pairs: Array<[HTMLAudioElement, ReturnType<typeof makeHandlers>]> = [
      [decks[0], h0],
      [decks[1], h1],
    ];

    for (const [el, h] of pairs) {
      el.addEventListener("play", h.onPlay);
      el.addEventListener("pause", h.onPause);
      el.addEventListener("timeupdate", h.onTimeUpdate);
      el.addEventListener("loadedmetadata", h.onTimeUpdate);
      el.addEventListener("ended", h.onEnded);
    }

    const onBeforeUnload = () => {
      const a = decks[activeIdxRef.current];
      persistNow(nowPlayingRef.current, a.currentTime || curTimeRef.current, volumeRef.current);
    };
    // Guard against macOS wake/unlock + AirPods reconnect firing phantom MediaSession "play"
    const onVisibilityChange = () => {
      if (document.hidden) {
        lastHiddenAtRef.current = Date.now();
      } else if (lastHiddenAtRef.current > 0 && Date.now() - lastHiddenAtRef.current > 15000) {
        suppressMediaPlayUntilRef.current = Date.now() + 3500;
      }
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("visibilitychange", onVisibilityChange);

    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      for (const [el, h] of pairs) {
        el.removeEventListener("play", h.onPlay);
        el.removeEventListener("pause", h.onPause);
        el.removeEventListener("timeupdate", h.onTimeUpdate);
        el.removeEventListener("loadedmetadata", h.onTimeUpdate);
        el.removeEventListener("ended", h.onEnded);
      }
    };
  }, [getDecks, persistNow, playVaultAlbum, switchTrack]);

  // macOS Media Keys, Control Center, Lock Screen & AirPods metadata + seek handlers.
  // Only registered once the user actively starts playback in this session (prevents
  // restored paused sessions from hijacking Bluetooth/unlock resume events).
  useEffect(() => {
    if (!("mediaSession" in navigator) || !nowPlaying || !sessionActivated) return;
    const tr = nowPlaying.tracks[nowPlaying.idx];
    const artUrl = nowPlaying.cover
      ? nowPlaying.cover.startsWith("http")
        ? hiResCover(nowPlaying.cover)
        : `${window.location.origin}${nowPlaying.cover}`
      : "";
    try {
      navigator.mediaSession.metadata = new window.MediaMetadata({
        title: tr?.title || nowPlaying.album,
        artist: nowPlaying.artist || "",
        album: nowPlaying.album || "",
        artwork: artUrl ? [{ src: artUrl, sizes: "512x512", type: "image/jpeg" }] : [],
      });
      navigator.mediaSession.setActionHandler("play", () => {
        // Ignore stale macOS wake/AirPods reconnect play triggers right after unlock
        if (getActiveDeck().paused && Date.now() < suppressMediaPlayUntilRef.current) {
          return;
        }
        togglePlayPause();
      });
      navigator.mediaSession.setActionHandler("pause", () => getActiveDeck().pause());
      navigator.mediaSession.setActionHandler(
        "previoustrack",
        nowPlaying.idx > 0 ? () => switchTrack(nowPlaying.idx - 1, false) : null
      );
      navigator.mediaSession.setActionHandler(
        "nexttrack",
        nowPlaying.idx + 1 < nowPlaying.tracks.length ? () => switchTrack(nowPlaying.idx + 1, true) : null
      );
      navigator.mediaSession.setActionHandler("seekto", details => {
        if (typeof details.seekTime === "number") seekTo(details.seekTime);
      });
      navigator.mediaSession.setActionHandler("seekbackward", details => {
        seekTo(curTimeRef.current - (details.seekOffset || 10));
      });
      navigator.mediaSession.setActionHandler("seekforward", details => {
        seekTo(curTimeRef.current + (details.seekOffset || 10));
      });
    } catch {
      // some browsers omit optional MediaSession actions
    }
  }, [getActiveDeck, nowPlaying, seekTo, sessionActivated, switchTrack, togglePlayPause]);

  return {
    nowPlaying,
    albumQueue,
    isPlaying,
    curTime,
    durTime,
    volume,
    scrobbledTrackId,
    togglePlayPause,
    seekTo,
    setVolume,
    playVaultAlbum,
    playVaultById,
    playAlbum,
    switchTrack,
    enqueueVaultAlbum,
    removeQueuedAlbum,
    clearAlbumQueue,
  };
}
