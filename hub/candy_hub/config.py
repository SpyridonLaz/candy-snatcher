"""Fixed values and file locations."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("CANDY_PORT", "8765"))

MIN_FREE_BYTES = 10 * 1024**3
MAX_ATTEMPTS = 3
PAUSE_BETWEEN_DOWNLOADS = 10  # seconds
RETRY_DELAYS = (60, 600)  # seconds before the 2nd and 3rd try
LOGIN_RETRY_DELAYS = (3600, 6 * 3600)  # a login page is often temporary
# Seconds the whole queue waits:
RATE_LIMIT_DELAY = 1800  # the site asks us to slow down
OFFLINE_DELAY = 300  # the site can't be reached
TROUBLE_DELAY = 3600  # several downloads in a row failed
FAILURES_BEFORE_HOLD = 3
LIBRARY_COPY_EVERY = 7 * 24 * 3600


def data_dir() -> Path:
    """Settings, library and log. Outside the repo and outside AppData."""
    return Path(os.environ.get("CANDY_HOME") or Path.home() / ".candy-snatcher")


def find_ffmpeg() -> str | None:
    """The one that came with the app, else from PATH, or from winget's folder when PATH is not refreshed yet."""
    if (packed := getattr(sys, "_MEIPASS", None)) and (ours := Path(packed) / "ffmpeg.exe").is_file():
        return str(ours)
    found = shutil.which("ffmpeg")
    if found:
        return found
    packages = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if packages.is_dir():
        for exe in sorted(packages.glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe"), reverse=True):
            return str(exe)
    return None
