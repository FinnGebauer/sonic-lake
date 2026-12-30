"""Human-readable rotating logging + in-memory warning/error ring buffer for Sonic Lake."""

from __future__ import annotations

import logging
import threading
from collections import deque
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from config import get_settings

ROOT_LOGGER_NAME = "sonic_lake"
LOG_FORMAT = "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB per log file
BACKUP_COUNT = 3
RECENT_ISSUES_LIMIT = 50


class RingBufferHandler(logging.Handler):
    """Thread-safe in-memory buffer of recent WARNING/ERROR log records for /api/system/status."""

    def __init__(self, capacity: int = RECENT_ISSUES_LIMIT) -> None:
        super().__init__(level=logging.WARNING)
        self._lock = threading.Lock()
        self._records: deque[dict[str, Any]] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ts = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="seconds")
            entry = {
                "timestamp": ts,
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            }
            if record.exc_info and record.exc_info[1] is not None:
                entry["error"] = f"{type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
            with self._lock:
                self._records.append(entry)
        except Exception:
            self.handleError(record)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(reversed(self._records))

    def clear(self) -> None:
        with self._lock:
            self._records.clear()


_RING_HANDLER = RingBufferHandler()
_CONFIGURED_LOG_FILE: Path | None = None
_ROOT_LOGGER = logging.getLogger(ROOT_LOGGER_NAME)
_ROOT_LOGGER.addHandler(_RING_HANDLER)


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the `sonic_lake` namespace."""
    if name == ROOT_LOGGER_NAME or name.startswith(f"{ROOT_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")


def configure_logging(level: int = logging.INFO, force: bool = False) -> Path:
    """Configure stderr + rotating file + in-memory ring-buffer logging under `sonic_lake`."""
    global _CONFIGURED_LOG_FILE
    settings = get_settings()
    log_file = settings.log_dir / "sonic_lake.log"

    root = logging.getLogger(ROOT_LOGGER_NAME)
    if _CONFIGURED_LOG_FILE == log_file and root.handlers and not force:
        return log_file

    for h in list(root.handlers):
        root.removeHandler(h)
        if h is not _RING_HANDLER:
            try:
                h.close()
            except Exception:
                pass

    settings.log_dir.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=MAX_LOG_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)

    root.setLevel(level)
    root.propagate = False
    root.addHandler(file_handler)
    root.addHandler(stream_handler)
    if _RING_HANDLER not in root.handlers:
        root.addHandler(_RING_HANDLER)

    _CONFIGURED_LOG_FILE = log_file
    return log_file


def get_recent_issues() -> list[dict[str, Any]]:
    """Return recent WARNING/ERROR events (newest first)."""
    return _RING_HANDLER.snapshot()


def clear_recent_issues() -> None:
    """Clear the in-memory issue ring buffer (primarily for tests)."""
    _RING_HANDLER.clear()
