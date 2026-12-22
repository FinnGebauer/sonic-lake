#!/usr/bin/env python3
"""Build and install a native one-click macOS `Sonic Lake.app` into ~/Applications.

Clicking `Sonic Lake.app` (from Spotlight, Finder, or your Dock):
  1. Reuses the local FastAPI server on port 8000 if already running, or starts it cleanly.
  2. Waits until /api/health responds OK.
  3. Opens http://127.0.0.1:8000 in your default browser.
"""

from __future__ import annotations

import math
import os
import shutil
import stat
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_PATH = Path.home() / "Applications" / "Sonic Lake.app"
PORT = 8000


def write_png(path: Path, width: int, height: int, rgba: bytearray) -> None:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def render_icon_png(path: Path, size: int = 512) -> None:
    """Render a sleek dark-indigo vinyl + cyan/emerald sonic waveform macOS app icon."""
    buf = bytearray(size * size * 4)
    cx = cy = size / 2.0
    r_outer = size * 0.44
    r_inner = size * 0.14
    corner = size * 0.22

    for y in range(size):
        for x in range(size):
            # Rounded-rect macOS squircle mask
            dx_box = max(abs(x - cx) - (size / 2.0 - corner), 0.0)
            dy_box = max(abs(y - cy) - (size / 2.0 - corner), 0.0)
            dist_box = math.hypot(dx_box, dy_box)
            if dist_box > corner:
                continue

            # Background gradient (deep midnight -> indigo)
            t = y / size
            r = int(11 + t * 18)
            g = int(15 + t * 20)
            b = int(28 + t * 52)

            # Vinyl grooves & center label
            d = math.hypot(x - cx, y - cy)
            if r_inner < d < r_outer:
                # Subtle vinyl ring sheen
                ring = math.sin(d * 0.45) * 0.5 + 0.5
                r = int(r * 0.65 + 24 + ring * 14)
                g = int(g * 0.65 + 26 + ring * 16)
                b = int(b * 0.65 + 48 + ring * 28)
            elif d <= r_inner:
                # Glowing indigo/emerald core
                r, g, b = 79, 70, 229

            # Subtle equalizer waveform bars across center
            nx = (x - cx) / (size * 0.34)
            ny = abs(y - cy) / (size * 0.34)
            if abs(nx) < 0.85:
                bar_idx = int((nx + 0.85) * 6.5)
                bar_pos = ((nx + 0.85) * 6.5) - bar_idx
                if 0.25 < bar_pos < 0.75:
                    heights = [0.22, 0.45, 0.72, 0.52, 0.86, 0.64, 0.92, 0.58, 0.74, 0.38, 0.24]
                    bh = heights[bar_idx % len(heights)] * 0.55
                    if ny < bh:
                        # Emerald-to-indigo vibrant accent
                        blend = (nx + 0.85) / 1.7
                        r = int(16 + blend * 84)
                        g = int(185 - blend * 70)
                        b = int(129 + blend * 120)

            idx = (y * size + x) * 4
            buf[idx] = max(0, min(255, r))
            buf[idx + 1] = max(0, min(255, g))
            buf[idx + 2] = max(0, min(255, b))
            buf[idx + 3] = 255

    write_png(path, size, size, buf)


def build_icns(dest_icns: Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        base_png = td_path / "icon_512.png"
        render_icon_png(base_png, 512)
        iconset = td_path / "AppIcon.iconset"
        iconset.mkdir()
        for sz in (16, 32, 64, 128, 256, 512):
            out1 = iconset / f"icon_{sz}x{sz}.png"
            subprocess.run(["sips", "-z", str(sz), str(sz), str(base_png), "--out", str(out1)], check=True, capture_output=True)
            if sz <= 256:
                out2 = iconset / f"icon_{sz}x{sz}@2x.png"
                subprocess.run(["sips", "-z", str(sz * 2), str(sz * 2), str(base_png), "--out", str(out2)], check=True, capture_output=True)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(dest_icns)], check=True, capture_output=True)


def main() -> None:
    contents = APP_PATH / "Contents"
    macos = contents / "MacOS"
    resources = contents / "Resources"
    if APP_PATH.exists():
        shutil.rmtree(APP_PATH)
    macos.mkdir(parents=True, exist_ok=True)
    resources.mkdir(parents=True, exist_ok=True)

    # 1. Info.plist
    info_plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Sonic Lake</string>
  <key>CFBundleDisplayName</key>
  <string>Sonic Lake</string>
  <key>CFBundleIdentifier</key>
  <string>com.finngebauer.sonic-lake</string>
  <key>CFBundleVersion</key>
  <string>1.2.0</string>
  <key>CFBundleShortVersionString</key>
  <string>1.2.0</string>
  <key>CFBundleExecutable</key>
  <string>SonicLake</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>LSUIElement</key>
  <true/>
</dict>
</plist>
"""
    (contents / "Info.plist").write_text(info_plist)

    # 2. Custom macOS .icns icon
    build_icns(resources / "AppIcon.icns")

    # 3. Executable launcher script
    launcher = f"""#!/bin/zsh
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
export HF_HUB_OFFLINE=1

URL="http://127.0.0.1:{PORT}"
REPO="{ROOT}"
UVICORN="$REPO/.venv/bin/uvicorn"
PID_FILE="/tmp/sonic_lake.pid"
LOG_FILE="/tmp/sonic_lake.log"

if ! curl -sf --max-time 2 "$URL/api/health" >/dev/null 2>&1; then
  # Clear any hung/zombie listener on port {PORT} before starting fresh
  STALE_PIDS=$(lsof -ti :{PORT} 2>/dev/null || true)
  if [ -n "$STALE_PIDS" ]; then
    kill -9 $STALE_PIDS 2>/dev/null || true
    sleep 0.3
  fi
  cd "$REPO"
  nohup "$UVICORN" app.main:app --app-dir "$REPO/backend" --host 127.0.0.1 --port {PORT} >"$LOG_FILE" 2>&1 &
  echo $! > "$PID_FILE"
  for _ in $(seq 1 40); do
    if curl -sf --max-time 2 "$URL/api/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.25
  done
fi

open "$URL"
"""
    launcher_path = macos / "SonicLake"
    launcher_path.write_text(launcher)
    launcher_path.chmod(launcher_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # Touch bundle so macOS Finder/Spotlight picks up the custom icon immediately
    os.utime(APP_PATH, None)
    print(f"✓ Installed macOS one-click app -> {APP_PATH}")


if __name__ == "__main__":
    main()
