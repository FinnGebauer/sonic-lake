"""Typed, immutable application configuration for Sonic Lake.

Precedence (highest to lowest):
  1. Environment variables (`SONIC_LAKE_*`)
  2. Optional TOML config file (`$SONIC_LAKE_CONFIG_PATH` or
     `~/Library/Application Support/Sonic Lake/config.toml`)
  3. Repo-local defaults (preserves existing cron/launchd behavior)

Secrets (Spotify, ListenBrainz tokens) stay in environment / `.env` (and later
macOS Keychain) and are never serialized by `Settings.to_safe_dict()`.
"""

from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_TOML_PATH = Path.home() / "Library" / "Application Support" / "Sonic Lake" / "config.toml"


def _expand_path(value: str | Path) -> Path:
    return Path(value).expanduser().resolve()


def _read_toml_file(path: Path) -> dict[str, Any]:
    if not path.exists() or not path.is_file():
        return {}
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    # Support flat keys or grouped [paths] / [integrations] / [server] sections
    merged: dict[str, Any] = {}
    for key, val in data.items():
        if isinstance(val, dict):
            merged.update(val)
        else:
            merged[key] = val
    return merged


class Settings(BaseModel):
    """Immutable runtime settings for the Sonic Lake backend and tools."""

    model_config = ConfigDict(frozen=True)

    repo_root: Path = REPO_ROOT
    data_dir: Path = REPO_ROOT / "data"
    vault_dir: Path = Path.home() / "Music" / "Vault"
    cache_dir: Path = REPO_ROOT / "data" / "cache"
    log_dir: Path = REPO_ROOT / "data" / "logs"
    frontend_dist_dir: Path = REPO_ROOT / "frontend" / "dist"

    listenbrainz_user: str = "Yndi_"
    bandcamp_user: str = "kolden"

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    config_file: Path | None = None

    @property
    def duckdb_path(self) -> Path:
        return self.data_dir / "sonic_lake.duckdb"

    @property
    def bronze_dir(self) -> Path:
        return self.data_dir / "bronze"

    @property
    def ml_dir(self) -> Path:
        return self.data_dir / "ml"

    @property
    def state_db_path(self) -> Path:
        return self.data_dir / "user_state.sqlite"

    @property
    def triage_backup_path(self) -> Path:
        return self.data_dir / "user_triage_backup.json"

    @property
    def concert_rsvp_backup_path(self) -> Path:
        return self.data_dir / "user_concert_rsvp_backup.json"

    @property
    def outcomes_backup_path(self) -> Path:
        return self.data_dir / "user_outcomes_backup.json"

    @property
    def seen_live_backup_path(self) -> Path:
        return self.data_dir / "user_seen_live_backup.json"

    @property
    def musicdb_pending_path(self) -> Path:
        return self.data_dir / "musicdb_pending.json"

    @property
    def vault_library_dir(self) -> Path:
        return (self.vault_dir / "Library").resolve()

    @property
    def vault_inbox_dir(self) -> Path:
        return self.vault_dir / "_inbox"

    @property
    def vault_art_cache_dir(self) -> Path:
        return self.cache_dir / "vault_art"

    def bronze_path(self, filename: str) -> Path:
        return self.bronze_dir / filename

    def to_safe_dict(self) -> dict[str, Any]:
        """Return non-secret settings suitable for health/diagnostics endpoints."""
        return {
            "data_dir": str(self.data_dir),
            "duckdb_path": str(self.duckdb_path),
            "state_db_path": str(self.state_db_path),
            "vault_dir": str(self.vault_dir),
            "vault_library_dir": str(self.vault_library_dir),
            "cache_dir": str(self.cache_dir),
            "log_dir": str(self.log_dir),
            "frontend_dist_dir": str(self.frontend_dist_dir),
            "config_file": str(self.config_file) if self.config_file else None,
            "listenbrainz_user": self.listenbrainz_user,
            "bandcamp_user": self.bandcamp_user,
            "host": self.host,
            "port": self.port,
        }


def load_settings() -> Settings:
    """Resolve settings from defaults -> optional config.toml -> SONIC_LAKE_* env vars."""
    load_dotenv(REPO_ROOT / ".env", override=False)

    env_cfg = os.getenv("SONIC_LAKE_CONFIG_PATH")
    cfg_path = _expand_path(env_cfg) if env_cfg else DEFAULT_TOML_PATH
    toml_values = _read_toml_file(cfg_path)
    active_cfg_file = cfg_path if cfg_path.exists() and cfg_path.is_file() else None

    def pick(name: str, env_key: str, default: Any) -> Any:
        env_val = os.getenv(env_key)
        if env_val is not None and env_val != "":
            return env_val
        if name in toml_values and toml_values[name] is not None:
            return toml_values[name]
        return default

    data_dir = _expand_path(pick("data_dir", "SONIC_LAKE_DATA_DIR", REPO_ROOT / "data"))
    vault_dir = _expand_path(pick("vault_dir", "SONIC_LAKE_VAULT_DIR", Path.home() / "Music" / "Vault"))
    cache_dir = _expand_path(pick("cache_dir", "SONIC_LAKE_CACHE_DIR", data_dir / "cache"))
    log_dir = _expand_path(pick("log_dir", "SONIC_LAKE_LOG_DIR", data_dir / "logs"))
    frontend_dist_dir = _expand_path(
        pick("frontend_dist_dir", "SONIC_LAKE_FRONTEND_DIST_DIR", REPO_ROOT / "frontend" / "dist")
    )

    return Settings(
        repo_root=REPO_ROOT,
        data_dir=data_dir,
        vault_dir=vault_dir,
        cache_dir=cache_dir,
        log_dir=log_dir,
        frontend_dist_dir=frontend_dist_dir,
        listenbrainz_user=str(pick("listenbrainz_user", "SONIC_LAKE_LISTENBRAINZ_USER", "Yndi_")),
        bandcamp_user=str(pick("bandcamp_user", "SONIC_LAKE_BANDCAMP_USER", "kolden")),
        host=str(pick("host", "SONIC_LAKE_HOST", "127.0.0.1")),
        port=int(pick("port", "SONIC_LAKE_PORT", 8000)),
        config_file=active_cfg_file,
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide cached Settings instance."""
    return load_settings()


def reset_settings() -> None:
    """Clear the cached Settings instance (primarily for tests)."""
    get_settings.cache_clear()
