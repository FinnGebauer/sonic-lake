#!/usr/bin/env python3
"""Sonic Lake v3.0 — Modular FastAPI Backend."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import state_store  # noqa: E402
from config import get_settings  # noqa: E402
from deps import get_con, get_towers, get_vault_meta  # noqa: E402
from logging_config import configure_logging, get_logger  # noqa: E402
from routers import concerts, discover, galaxy, spotify, system, vault  # noqa: E402
from schemas import HealthResponse, ShutdownResponse  # noqa: E402

logger = get_logger("main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    log_file = configure_logging()
    logger.info(
        "Starting Sonic Lake v3.0.0 | data_dir=%s | vault_dir=%s | log_file=%s",
        settings.data_dir,
        settings.vault_dir,
        log_file,
    )
    state_store.init_state_store(duckdb_path=settings.duckdb_path)
    get_towers()
    yield
    logger.info("Stopping Sonic Lake v3.0.0")


app = FastAPI(title="Sonic Lake API", version="3.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|tauri://localhost|http://tauri\.localhost)$",
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


_EXTERNAL_SLOW_PREFIXES = (
    "/api/spotify/",
    "/api/preview",
    "/api/label-radar/refresh",
    "/api/concerts/copenhagen/refresh",
    "/api/vibe",
    "/api/vault/vibe",
)


@app.middleware("http")
async def request_logging_and_headers(request: Request, call_next):
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        logger.exception("Unhandled error on %s %s (%.1f ms)", request.method, request.url.path, elapsed_ms)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    path = request.url.path
    if path in ("/", "/index.html"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    if path.startswith("/api/"):
        slow_threshold_ms = 10000.0 if path.startswith(_EXTERNAL_SLOW_PREFIXES) else 2500.0
        if response.status_code >= 500:
            logger.error("%s %s -> %d (%.1f ms)", request.method, path, response.status_code, elapsed_ms)
        elif response.status_code >= 400:
            logger.warning("%s %s -> %d (%.1f ms)", request.method, path, response.status_code, elapsed_ms)
        elif elapsed_ms >= slow_threshold_ms:
            logger.warning("Slow request %s %s -> %d (%.1f ms)", request.method, path, response.status_code, elapsed_ms)
    return response


@app.get("/api/health", response_model=HealthResponse)
def api_health() -> dict:
    con = get_con()
    towers = get_towers()
    stats = con.execute(
        """
        select
            (select count(*) from main_silver.stg_listens_deduped),
            (select count(*) from main_silver.dim_canonical_albums),
            (select count(*) from main_silver.stg_musicdb_albums),
            (select count(*) from main_gold.mart_unheard_candidates where is_unheard_album),
            (select count(*) from main_silver.int_artists_seen_live),
            (select count(*) from main_silver.dim_scene_graph_edges)
        """
    ).fetchone()
    con.close()
    vmeta = get_vault_meta()
    return {
        "status": "ok",
        "version": "3.0.0",
        "deduped_listens": stats[0],
        "canonical_albums": stats[1],
        "musicdb_albums": stats[2],
        "unheard_albums": stats[3],
        "artists_seen_live": stats[4],
        "scene_graph_edges": stats[5],
        "clap_embedded": len(towers["clap"]),
        "ppr_artists": len(towers["ppr"]),
        "item2vec_artists": len(towers["i2v"]),
        "vault_albums": len(vmeta["albums_by_id"]),
        "vault_lossless": sum(1 for a in vmeta["albums_by_id"].values() if a.get("is_lossless")),
    }


@app.post("/api/shutdown", response_model=ShutdownResponse)
def api_shutdown() -> dict:
    """Gracefully stop the local Sonic Lake server (used by the macOS one-click app)."""
    def _stop() -> None:
        time.sleep(0.35)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=_stop, daemon=True).start()
    return {"ok": True, "message": "Shutting down Sonic Lake server..."}


app.include_router(discover.router)
app.include_router(galaxy.router)
app.include_router(concerts.router)
app.include_router(spotify.router)
app.include_router(vault.router)
app.include_router(system.router)

DIST_DIR = get_settings().frontend_dist_dir
if DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="frontend")
