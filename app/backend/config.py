from __future__ import annotations

import os
import sys
from pathlib import Path

from desktop.runtime import downloads_dir, is_desktop, resource_dir, user_data_dir


APP_NAME = "Bilibili Video and Scripts Downloader"
HOST = "127.0.0.1"
PORT = 7860
DESKTOP_MODE = is_desktop()

ROOT_DIR = resource_dir()
APP_DIR = ROOT_DIR / "app"
FRONTEND_DIR = APP_DIR / "frontend"
DATA_DIR = user_data_dir() if DESKTOP_MODE else APP_DIR / "data"
DOWNLOADS_DIR = downloads_dir() if DESKTOP_MODE else APP_DIR / "downloads"
TOOLS_DIR = ROOT_DIR / "tools"

COOKIE_STORE = DATA_DIR / "cookie_store.json"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)


def system_downloads_dir() -> Path:
    """Return the user's conventional Downloads folder without creating it."""
    home = Path.home()
    if os.name == "nt" or sys.platform == "darwin":
        candidate = home / "Downloads"
    else:
        xdg_downloads = os.environ.get("XDG_DOWNLOAD_DIR", "").strip().strip('"')
        candidate = Path(xdg_downloads).expanduser() if xdg_downloads else home / "Downloads"
    return candidate if candidate.exists() else home


SYSTEM_DOWNLOADS_DIR = downloads_dir() if DESKTOP_MODE else system_downloads_dir()

DEFAULT_SETTINGS = {
    "output_dir": str(SYSTEM_DOWNLOADS_DIR),
    "output_dir_is_default": True,
    "output_dir_default_mode": "system",
    "quality": "best",
    "download_subtitle": True,
    "generate_transcript": True,
    "asr_fallback": False,
    "resume": True,
    "concurrency": 4,
    "chunk_size": 8 * 1024 * 1024,
    "output_format": "mp4",
    "keep_raw_streams": True,
    "overwrite": False,
}
