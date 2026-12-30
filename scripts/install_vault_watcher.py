#!/usr/bin/env python3
"""Install or uninstall the macOS launchd WatchPaths agent for ~/Music/Vault/_inbox.

Zero polling, zero idle CPU: macOS wakes up `pipelines/import_vault_inbox.py` only when
files are dropped into `~/Music/Vault/_inbox/` (Bandcamp ZIPs or XLD CD rips).
"""

from __future__ import annotations

import argparse
import plistlib
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.soniclake.vault-inbox"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
INBOX_DIR = Path.home() / "Music" / "Vault" / "_inbox"
LOG_PATH = REPO_ROOT / "data" / "vault_watcher.log"


def build_plist() -> dict:
    python_bin = str(REPO_ROOT / ".venv" / "bin" / "python")
    script_path = str(REPO_ROOT / "pipelines" / "import_vault_inbox.py")
    return {
        "Label": LABEL,
        "ProgramArguments": [
            python_bin,
            script_path,
            "--watch-trigger",
            "--clean-inbox",
            "--notify",
        ],
        "WorkingDirectory": str(REPO_ROOT),
        "WatchPaths": [str(INBOX_DIR)],
        "ThrottleInterval": 8,
        "EnvironmentVariables": {
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
            "PYTHONUNBUFFERED": "1",
        },
        "StandardOutPath": str(LOG_PATH),
        "StandardErrorPath": str(LOG_PATH),
    }


def install() -> None:
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Unload first if already loaded
    subprocess.run(["launchctl", "unload", str(PLIST_PATH)], capture_output=True)

    with open(PLIST_PATH, "wb") as f:
        plistlib.dump(build_plist(), f)

    subprocess.run(["launchctl", "load", "-w", str(PLIST_PATH)], check=True)
    print(f"Installed & loaded {LABEL}")
    print(f"  Watching : {INBOX_DIR}")
    print(f"  Plist    : {PLIST_PATH}")
    print(f"  Log      : {LOG_PATH}")


def uninstall() -> None:
    if PLIST_PATH.exists():
        subprocess.run(["launchctl", "unload", "-w", str(PLIST_PATH)], capture_output=True)
        PLIST_PATH.unlink()
        print(f"Unloaded & removed {PLIST_PATH}")
    else:
        print(f"Not installed ({PLIST_PATH} does not exist)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Install/uninstall Sonic Lake Vault _inbox launchd watcher")
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    if args.uninstall:
        uninstall()
    else:
        install()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
