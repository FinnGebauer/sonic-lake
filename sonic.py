#!/usr/bin/env python3
"""Sonic Lake unified CLI — single entry point for sync, radar, MusicDB sync, ML training, and local server.

Usage:
  .venv/bin/python sonic.py sync          # ListenBrainz + Bandcamp + dbt + Forgotten Obsessions smart Sunday
  .venv/bin/python sonic.py radar         # New Releases (Fav Artists + Indie Labels) + Copenhagen Concerts
  .venv/bin/python sonic.py sync-musicdb  # Auto-sync Best of <year> -> MusicDB Google Sheet
  .venv/bin/python sonic.py train         # CLAP embeddings + Scene Graph PPR + Item2Vec + eval
  .venv/bin/python sonic.py serve         # Launch local FastAPI server on 127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable
DBT = str(ROOT / ".venv" / "bin" / "dbt")


def _run(cmd: list[str], cwd: Path = ROOT) -> None:
    print(f"\n>>> {' '.join(cmd)}", flush=True)
    subprocess.check_call(cmd, cwd=str(cwd))


def cmd_sync(args: argparse.Namespace) -> None:
    _run([PY, "pipelines/ingest_listenbrainz.py", "--incremental"])
    _run([PY, "pipelines/sync_bandcamp.py", "--user", args.bandcamp_user])
    _run([DBT, "run", "--profiles-dir", "."], cwd=ROOT / "dbt")
    if not args.skip_forgotten:
        _run([PY, "pipelines/refresh_forgotten_playlist.py", "--smart-sunday", "--mode", "top", "--albums", "10"])


def cmd_radar(args: argparse.Namespace) -> None:
    _run([PY, "pipelines/crawl_label_radar.py"])
    _run([PY, "pipelines/crawl_copenhagen_tours.py"])


def cmd_sync_musicdb(args: argparse.Namespace) -> None:
    cmd = [PY, "pipelines/sync_best_of_musicdb.py"]
    if args.year:
        cmd.extend(["--year", str(args.year)])
    if args.apply:
        cmd.append("--apply")
    if args.dry_run:
        cmd.append("--dry-run")
    _run(cmd)


def cmd_train(args: argparse.Namespace) -> None:
    _run([PY, "ml/embed_clap.py"])
    _run([PY, "ml/graph_ppr.py"])
    _run([PY, "ml/train_item2vec.py"])
    if args.eval:
        _run([PY, "ml/eval.py"])


def cmd_serve(args: argparse.Namespace) -> None:
    _run([
        str(ROOT / ".venv" / "bin" / "uvicorn"),
        "app.main:app",
        "--app-dir", "backend",
        "--host", args.host,
        "--port", str(args.port),
    ])


def main() -> None:
    parser = argparse.ArgumentParser(prog="sonic.py", description="Sonic Lake unified CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Incremental ListenBrainz + Bandcamp + dbt + smart Sunday Forgotten refresh")
    p_sync.add_argument("--bandcamp-user", default="kolden")
    p_sync.add_argument("--skip-forgotten", action="store_true")
    p_sync.set_defaults(func=cmd_sync)

    p_radar = sub.add_parser("radar", help="Refresh New Releases Radar + Copenhagen Concerts")
    p_radar.set_defaults(func=cmd_radar)

    p_mdb = sub.add_parser("sync-musicdb", help="Auto-sync Spotify Best of <year> playlist to MusicDB Google Sheet")
    p_mdb.add_argument("--year", type=int, default=None)
    p_mdb.add_argument("--apply", action="store_true")
    p_mdb.add_argument("--dry-run", action="store_true")
    p_mdb.set_defaults(func=cmd_sync_musicdb)

    p_train = sub.add_parser("train", help="Re-run CLAP embeddings + PPR + Item2Vec")
    p_train.add_argument("--eval", action="store_true", help="Also run untouched temporal evaluation")
    p_train.set_defaults(func=cmd_train)

    p_serve = sub.add_parser("serve", help="Run the local Sonic Lake server")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
