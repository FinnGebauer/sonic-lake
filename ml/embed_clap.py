#!/usr/bin/env python3
"""Tower A: Local M1 MPS LAION-CLAP 512-D 3-Track Mean-Pooled Neural Audio Embeddings.

Encodes up to 3 representative 30s Deezer MP3 previews per album using
`laion/clap-htsat-unfused` on Apple Silicon MPS (with clean CPU fallback),
computes:
  - 512-D L2-normalized mean-pooled album embedding (`clap_vec`)
  - Intra-album neural sonic spread (`sonic_spread`, 1 - avg pairwise track cosine)
  - 2D UMAP projection (`umap_x`, `umap_y`) for the Sonic Universe visualization

100% resumable and checkpointed every 40 albums into data/ml/tower_a_clap.parquet.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import subprocess
import tempfile
import time
from pathlib import Path

import duckdb
import httpx
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from rich.console import Console

console = Console()

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
ML_DIR = ROOT / "data" / "ml"
OUT_PATH = ML_DIR / "tower_a_clap.parquet"
MODEL_ID = "laion/clap-htsat-unfused"
TARGET_SR = 48000
USER_AGENT = "SonicLake/0.3 (https://github.com/FinnGebauer/sonic-lake)"


def decode_mp3_bytes(mp3_bytes: bytes, target_sr: int = TARGET_SR, full_30s: bool = False) -> list[np.ndarray]:
    """Decode MP3 bytes to 48kHz mono float32 window(s) via ffmpeg.

    Returns 1 center 10s window by default (CLAP HTSAT native receptive field) or
    up to three 10s windows (0-10s, 10-20s, 20-30s) when `full_30s=True`.
    """
    if not mp3_bytes or len(mp3_bytes) < 2000:
        return []
    arr: np.ndarray | None = None
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-nostdin", "-loglevel", "error",
                "-i", "pipe:0",
                "-f", "f32le", "-ac", "1", "-ar", str(target_sr),
                "pipe:1",
            ],
            input=mp3_bytes,
            capture_output=True,
            timeout=12,
        )
        if proc.returncode == 0 and len(proc.stdout) >= target_sr * 4 * 2:
            arr = np.frombuffer(proc.stdout, dtype=np.float32).copy()
    except Exception:
        arr = None

    if arr is None:
        try:
            import librosa
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=True) as tf:
                tf.write(mp3_bytes)
                tf.flush()
                loaded, _ = librosa.load(tf.name, sr=target_sr, mono=True)
                if len(loaded) >= target_sr * 2:
                    arr = loaded.astype(np.float32)
        except Exception:
            return []

    if arr is None:
        return []

    win = target_sr * 10
    if full_30s and len(arr) > win:
        chunks = []
        for pos in range(0, len(arr), win):
            seg = arr[pos : pos + win]
            if len(seg) >= target_sr * 3:
                chunks.append(seg)
        return chunks[:3]

    if len(arr) > win:
        start = (len(arr) - win) // 2
        arr = arr[start : start + win]
    return [arr]


def fetch_fresh_preview_urls(client: httpx.Client, deezer_album_id: int | None) -> list[str]:
    """Re-sign expired Deezer CDN preview URLs using the permanent deezer_album_id."""
    if not deezer_album_id:
        return []
    try:
        r = client.get(f"https://api.deezer.com/album/{int(deezer_album_id)}/tracks", params={"limit": 50})
        if r.status_code != 200:
            return []
        tracks = [t for t in (r.json().get("data") or []) if t.get("preview")]
        if not tracks:
            return []
        picks: list[dict] = []
        seen: set[int] = set()
        for t in (tracks[0], max(tracks, key=lambda x: int(x.get("rank") or 0)), tracks[len(tracks) // 2]):
            tid = int(t["id"])
            if tid not in seen:
                seen.add(tid)
                picks.append(t)
        return [t["preview"] for t in picks]
    except Exception:
        return []


def download_album_waveforms(
    client: httpx.Client, row: dict, full_30s: bool = False
) -> tuple[str, list[np.ndarray], str]:
    """Download & decode album preview waveforms, returning (key, waves, status_reason)."""
    urls = [u for u in (row.get("track_1_preview"), row.get("track_2_preview"), row.get("track_3_preview")) if u]
    waves: list[np.ndarray] = []
    expired = False
    http_err = False
    decode_err = False

    for u in urls:
        try:
            r = client.get(u)
            if r.status_code == 200:
                ws = decode_mp3_bytes(r.content, full_30s=full_30s)
                if ws:
                    waves.extend(ws)
                else:
                    decode_err = True
            elif r.status_code in (401, 403, 410):
                expired = True
                break
            else:
                http_err = True
        except Exception:
            http_err = True

    if not waves and (expired or http_err) and row.get("deezer_album_id"):
        fresh_urls = fetch_fresh_preview_urls(client, row["deezer_album_id"])
        for u in fresh_urls:
            try:
                r = client.get(u)
                if r.status_code == 200:
                    ws = decode_mp3_bytes(r.content, full_30s=full_30s)
                    if ws:
                        waves.extend(ws)
                    else:
                        decode_err = True
                else:
                    http_err = True
            except Exception:
                http_err = True

    if waves:
        return row["canonical_album_key"], waves, "ok"
    if decode_err:
        return row["canonical_album_key"], [], "decode_error"
    if expired:
        return row["canonical_album_key"], [], "expired_unrecovered"
    return row["canonical_album_key"], [], "download_error"


def decode_local_audio_window(
    file_path: Path,
    duration_s: float | None = None,
    target_sr: int = TARGET_SR,
) -> np.ndarray | None:
    """Decode one representative 10s mono 48kHz window directly from a local FLAC/MP3/M4A file via ffmpeg."""
    if not file_path.exists():
        return None
    dur = float(duration_s or 0.0)
    if dur > 25.0:
        offset = max(0.0, dur * 0.35)
    elif dur > 12.0:
        offset = max(0.0, (dur - 10.0) / 2.0)
    else:
        offset = 0.0
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-nostdin", "-loglevel", "error",
                "-ss", f"{offset:.2f}",
                "-t", "10",
                "-i", str(file_path),
                "-f", "f32le", "-ac", "1", "-ar", str(target_sr),
                "pipe:1",
            ],
            capture_output=True,
            timeout=15,
        )
        if proc.returncode == 0 and len(proc.stdout) >= target_sr * 4 * 2:
            arr = np.frombuffer(proc.stdout, dtype=np.float32).copy()
            win = target_sr * 10
            return arr[:win] if len(arr) > win else arr
    except Exception:
        return None
    return None


def load_vault_album_waveforms(row: dict) -> tuple[str, list[np.ndarray], str]:
    """Pick up to 3 representative tracks from a local Vault album and decode 10s windows."""
    tracks = row.get("tracks") or []
    if not tracks:
        return row["canonical_album_key"], [], "decode_error"
    # Prefer tracks >= 45s (skip brief intros/skits), then sample opener, middle, and ~75% mark
    substantive = [t for t in tracks if float(t.get("duration_s") or 0) >= 45.0]
    pool = substantive if len(substantive) >= 3 else tracks
    n = len(pool)
    if n <= 3:
        picks = pool
    else:
        idxs = sorted({0, n // 2, min(n - 1, int(n * 0.75))})
        picks = [pool[i] for i in idxs]

    waves: list[np.ndarray] = []
    for t in picks:
        fp = Path(t["file_abs"])
        w = decode_local_audio_window(fp, t.get("duration_s"))
        if w is not None:
            waves.append(w)
    if waves:
        return row["canonical_album_key"], waves, "ok"
    return row["canonical_album_key"], [], "decode_error"


def compute_umap_coords(rows: list[dict]) -> list[dict]:
    if len(rows) < 20:
        for r in rows:
            r["umap_x"] = 0.0
            r["umap_y"] = 0.0
        return rows
    import umap

    mat = np.array([r["clap_vec"] for r in rows], dtype=np.float32)
    reducer = umap.UMAP(n_neighbors=18, min_dist=0.18, metric="cosine", random_state=42)
    coords = reducer.fit_transform(mat)
    for r, (x, y) in zip(rows, coords):
        r["umap_x"] = float(x)
        r["umap_y"] = float(y)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Tower A: Local M1 MPS LAION-CLAP 512-D Audio Embeddings")
    parser.add_argument("--limit", type=int, default=3500, help="Max albums to encode in this run")
    parser.add_argument("--dl-workers", type=int, default=8, help="Concurrent download/decode threads")
    parser.add_argument("--batch-albums", type=int, default=8, help="Albums per MPS inference batch")
    parser.add_argument("--full-30s", action="store_true", help="Encode all three 10s windows per 30s preview")
    parser.add_argument("--vault", action="store_true", help="Encode owned local Vault FLAC/MP3 albums directly from disk")
    parser.add_argument("--skip-umap", action="store_true")
    parser.add_argument("--reset", action="store_true", help="Ignore existing cache and re-encode from scratch")
    args = parser.parse_args()

    ML_DIR.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

    existing: dict[str, dict] = {}
    if OUT_PATH.exists() and not args.reset:
        for r in pq.read_table(OUT_PATH).to_pylist():
            existing[r["canonical_album_key"]] = r

    if args.vault:
        alb_pq = ROOT / "data" / "bronze" / "raw_local_library_albums.parquet"
        trk_pq = ROOT / "data" / "bronze" / "raw_local_library_tracks.parquet"
        if not alb_pq.exists() or not trk_pq.exists():
            raise SystemExit(f"Vault parquets not found ({alb_pq}). Run pipelines/ingest_vault.py first.")
        tracks_by_alb: dict[str, list[dict]] = {}
        for tr in pq.read_table(trk_pq).to_pylist():
            tracks_by_alb.setdefault(tr["vault_album_id"], []).append(tr)
        for trs in tracks_by_alb.values():
            trs.sort(key=lambda t: (int(t.get("disc_num") or 1), int(t.get("track_num") or 0)))

        todo = []
        seen_keys: set[str] = set()
        for alb in pq.read_table(alb_pq).to_pylist():
            ck = alb.get("canonical_album_key") or ""
            if not ck or ck in existing or ck in seen_keys:
                continue
            trs = tracks_by_alb.get(alb["vault_album_id"]) or []
            if not trs:
                continue
            seen_keys.add(ck)
            todo.append({
                "canonical_album_key": ck,
                "artist": alb["artist"],
                "album": alb["album"],
                "tracks": trs,
            })
        todo = todo[: args.limit]
    else:
        con = duckdb.connect(str(DB_PATH), read_only=True)
        # Prioritize: MusicDB Favorites -> MusicDB Rest -> High-engagement ListenBrainz -> Unheard Catalog
        rows = con.execute("""
            with targets as (
                select
                    p.canonical_album_key,
                    coalesce(e.artist, u.artist) as artist,
                    coalesce(e.album, u.album) as album,
                    p.deezer_album_id,
                    p.track_1_preview,
                    p.track_2_preview,
                    p.track_3_preview,
                    case
                        when coalesce(e.is_favorite, false) or (coalesce(e.in_musicdb, false) and coalesce(e.musicdb_year, 0) >= 2025) then 1
                        when coalesce(u.is_unheard_album, false) then 2
                        when coalesce(e.in_musicdb, false) then 3
                        else 4
                    end as prio,
                    coalesce(e.total_plays, 0) as plays,
                    coalesce(u.graph_score, 0) as gscore
                from main_silver.stg_album_previews p
                left join main_gold.mart_album_engagement e on p.canonical_album_key = e.canonical_album_key
                left join main_gold.mart_unheard_candidates u on p.canonical_album_key = u.canonical_album_key
                where p.has_previews
            )
            select canonical_album_key, artist, album, deezer_album_id, track_1_preview, track_2_preview, track_3_preview
            from targets
            where artist is not null and album is not null
            order by prio asc, gscore desc, plays desc
        """).fetchall()
        con.close()

        todo = [
            {
                "canonical_album_key": r[0],
                "artist": r[1],
                "album": r[2],
                "deezer_album_id": r[3],
                "track_1_preview": r[4],
                "track_2_preview": r[5],
                "track_3_preview": r[6],
            }
            for r in rows
            if r[0] not in existing
        ][: args.limit]

    mode_lbl = "Local Vault" if args.vault else "Deezer Previews"
    console.print(f"[cyan]CLAP 512-D Encoder ({mode_lbl}): {len(existing):,} cached | {len(todo):,} to encode[/cyan]")

    if todo:
        from transformers import ClapModel, ClapProcessor

        device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
        console.print(f"[cyan]Loading [bold]{MODEL_ID}[/bold] on [bold]{device.type.upper()}[/bold]...[/cyan]")
        try:
            processor = ClapProcessor.from_pretrained(MODEL_ID, local_files_only=True)
            model = ClapModel.from_pretrained(MODEL_ID, local_files_only=True).to(device)
        except Exception:
            processor = ClapProcessor.from_pretrained(MODEL_ID)
            model = ClapModel.from_pretrained(MODEL_ID).to(device)
        model.eval()

        t0 = time.time()
        done = 0
        err_counts = {"download_error": 0, "expired_unrecovered": 0, "decode_error": 0}

        with httpx.Client(timeout=18.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
            for start in range(0, len(todo), args.batch_albums):
                batch_rows = todo[start : start + args.batch_albums]
                row_by_key = {r["canonical_album_key"]: r for r in batch_rows}

                # Parallel decode (local Vault files or Deezer previews) for this batch
                all_waves: list[np.ndarray] = []
                album_slices: list[tuple[str, int, int]] = []
                with concurrent.futures.ThreadPoolExecutor(max_workers=args.dl_workers) as pool:
                    worker_fn = (
                        load_vault_album_waveforms
                        if args.vault
                        else (lambda r: download_album_waveforms(client, r, full_30s=args.full_30s))
                    )
                    for key, waves, reason in pool.map(worker_fn, batch_rows):
                        if waves:
                            lo = len(all_waves)
                            all_waves.extend(waves)
                            album_slices.append((key, lo, len(all_waves)))
                        else:
                            err_counts[reason] = err_counts.get(reason, 0) + 1

                if all_waves:
                    inputs = processor(audio=all_waves, sampling_rate=TARGET_SR, return_tensors="pt", padding=True)
                    inputs = {k: v.to(device) for k, v in inputs.items()}
                    with torch.no_grad():
                        out = model.get_audio_features(**inputs)
                        if not isinstance(out, torch.Tensor):
                            out = out.pooler_output
                        vecs = out.detach().cpu().numpy().astype(np.float32)
                    del inputs, out
                    if device.type == "mps":
                        torch.mps.empty_cache()

                    # Normalize individual track embeddings then mean-pool per album
                    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
                    vecs = vecs / np.maximum(norms, 1e-8)

                    for key, lo, hi in album_slices:
                        t_vecs = vecs[lo:hi]
                        pooled = t_vecs.mean(axis=0)
                        pooled = pooled / max(float(np.linalg.norm(pooled)), 1e-8)
                        if len(t_vecs) >= 2:
                            sim_mat = t_vecs @ t_vecs.T
                            iu = np.triu_indices(len(t_vecs), k=1)
                            spread = float(1.0 - sim_mat[iu].mean())
                        else:
                            spread = 0.0
                        meta = row_by_key[key]
                        existing[key] = {
                            "canonical_album_key": key,
                            "artist": meta["artist"],
                            "album": meta["album"],
                            "tracks_encoded": int(len(t_vecs)),
                            "sonic_spread": round(spread, 4),
                            "clap_vec": pooled.tolist(),
                            "umap_x": 0.0,
                            "umap_y": 0.0,
                        }
                        done += 1

                if (start // args.batch_albums + 1) % 2 == 0 or start + args.batch_albums >= len(todo):
                    pq.write_table(pa.Table.from_pylist(list(existing.values())), OUT_PATH, compression="zstd")
                    elapsed = time.time() - t0
                    rate = done / max(elapsed, 0.1)
                    err_str = f"dl={err_counts['download_error']} exp={err_counts['expired_unrecovered']} dec={err_counts['decode_error']}"
                    console.print(
                        f"  encoded {done:>4d}/{len(todo)} ({err_str}) | total={len(existing):,} | {rate:.2f} alb/s ({device.type})"
                    )

    all_rows = list(existing.values())
    if not args.skip_umap and all_rows:
        console.print(f"[cyan]Computing 2D cosine UMAP projection across {len(all_rows):,} 512-D album embeddings...[/cyan]")
        all_rows = compute_umap_coords(all_rows)
        pq.write_table(pa.Table.from_pylist(all_rows), OUT_PATH, compression="zstd")

    console.print(f"[green]✓[/green] Saved [bold]{len(all_rows):,}[/bold] 512-D CLAP embeddings + UMAP -> {OUT_PATH}")


if __name__ == "__main__":
    main()
