"""System diagnostics & observability endpoints (/api/system/status)."""

from __future__ import annotations

import os
import platform
import subprocess
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from config import get_settings
from logging_config import get_logger, get_recent_issues
from schemas import SystemStatusResponse

router = APIRouter()
logger = get_logger("system")

_STARTED_MONO = time.monotonic()
_STARTED_ISO = datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError as exc:
        logger.warning("Cannot stat path %s: %s", path, exc)
        return False


def _file_freshness(name: str, path: Path) -> dict[str, Any]:
    try:
        if not path.exists():
            return {"name": name, "exists": False, "size_bytes": 0, "updated_at": None}
        st = path.stat()
    except OSError as exc:
        logger.warning("Cannot read freshness for %s (%s): %s", name, path, exc)
        return {"name": name, "exists": False, "size_bytes": 0, "updated_at": None}
    return {
        "name": name,
        "exists": True,
        "size_bytes": int(st.st_size),
        "updated_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
    }


@router.get("/api/system/status", response_model=SystemStatusResponse)
def api_system_status() -> dict[str, Any]:
    """Return non-secret runtime config, data freshness, integration readiness, and recent warnings/errors."""
    settings = get_settings()
    duckdb_ready = _safe_exists(settings.duckdb_path)

    freshness_targets = [
        ("warehouse_duckdb", settings.duckdb_path),
        ("user_state_sqlite", settings.state_db_path),
        ("vault_albums_parquet", settings.bronze_path("raw_local_library_albums.parquet")),
        ("label_radar_parquet", settings.bronze_path("raw_label_radar.parquet")),
        ("copenhagen_matches_parquet", settings.bronze_path("raw_copenhagen_matches.parquet")),
        ("gcal_events_parquet", settings.bronze_path("raw_gcal_events.parquet")),
        ("bandcamp_fan_parquet", settings.bronze_path("raw_bandcamp_fan.parquet")),
    ]
    data_freshness = [_file_freshness(name, path) for name, path in freshness_targets]
    integrations = {
        "duckdb_ready": duckdb_ready,
        "state_db_ready": _safe_exists(settings.state_db_path),
        "vault_dir_exists": _safe_exists(settings.vault_dir),
        "vault_library_exists": _safe_exists(settings.vault_library_dir),
        "frontend_dist_exists": _safe_exists(settings.frontend_dist_dir),
        "spotify_configured": bool(os.getenv("SPOTIFY_CLIENT_ID") and os.getenv("SPOTIFY_CLIENT_SECRET")),
        "listenbrainz_token_configured": bool(os.getenv("LISTENBRAINZ_TOKEN")),
    }
    recent_issues = get_recent_issues()

    return {
        "status": "ok" if duckdb_ready else "degraded",
        "version": "3.0.0",
        "started_at": _STARTED_ISO,
        "uptime_s": round(time.monotonic() - _STARTED_MONO, 1),
        "config": settings.to_safe_dict(),
        "integrations": integrations,
        "data_freshness": data_freshness,
        "log_file": str(settings.log_dir / "sonic_lake.log"),
        "recent_issue_count": len(recent_issues),
        "recent_issues": recent_issues,
    }


class OpenUrlReq(BaseModel):
    url: str


@router.post("/api/system/open-url")
def api_system_open_url(req: OpenUrlReq) -> dict[str, Any]:
    """Open an external http(s) URL in the OS default browser (fallback for native WKWebView)."""
    url = (req.url or "").strip()
    if not (url.startswith("https://") or url.startswith("http://")):
        raise HTTPException(status_code=400, detail="Only http(s) URLs may be opened externally")
    try:
        if platform.system() == "Darwin":
            subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            webbrowser.open(url)
    except Exception as exc:
        logger.warning("Failed opening external URL %s: %s", url, exc)
        raise HTTPException(status_code=500, detail="Could not open external URL") from exc
    return {"ok": True}
