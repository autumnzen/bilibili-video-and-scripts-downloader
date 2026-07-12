from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, asdict
from pathlib import Path

from app.version import APP_VERSION


APP_NAME = "Bilibili Video and Scripts Downloader"
DESKTOP_ENV = "BILI_DESKTOP"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def is_desktop() -> bool:
    return is_frozen() or os.environ.get(DESKTOP_ENV) == "1"


def source_root() -> Path:
    return Path(__file__).resolve().parents[1]


def resource_dir() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)).resolve()
    return source_root()


def executable_dir() -> Path:
    return Path(sys.executable).resolve().parent if is_frozen() else source_root()


def user_data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return base / APP_NAME


def logs_dir() -> Path:
    return user_data_dir() / "logs"


def downloads_dir() -> Path:
    return user_data_dir() / "downloads"


def temp_dir() -> Path:
    return user_data_dir() / "temp"


def settings_file() -> Path:
    return user_data_dir() / "settings.json"


def cookie_store_file() -> Path:
    return user_data_dir() / "cookie_store.json"


def fixed_webview_dir() -> Path:
    return resource_dir() / "packaging" / "third_party" / "webview2-fixed-runtime"


def ffmpeg_path() -> Path:
    candidates = (
        resource_dir() / "tools" / "ffmpeg.exe",
        resource_dir() / "tools" / "ffmpeg" / "ffmpeg.exe",
        resource_dir() / "packaging" / "third_party" / "ffmpeg" / "ffmpeg.exe",
    )
    return next((path for path in candidates if path.is_file()), candidates[0])


def ensure_user_directories() -> None:
    for path in (user_data_dir(), logs_dir(), downloads_dir(), temp_dir()):
        path.mkdir(parents=True, exist_ok=True)


def legacy_locations() -> dict[str, Path]:
    root = source_root()
    return {"data": root / "app" / "data", "downloads": root / "app" / "downloads"}


def pending_legacy_items() -> list[tuple[Path, Path]]:
    targets = {"data": user_data_dir(), "downloads": downloads_dir()}
    items: list[tuple[Path, Path]] = []
    for name, source in legacy_locations().items():
        if source.exists() and any(source.iterdir()):
            items.append((source, targets[name]))
    return items


def migrate_legacy_data(approved: bool) -> dict[str, object]:
    items = pending_legacy_items()
    if not approved:
        return {"status": "deferred", "items": len(items)}
    ensure_user_directories()
    copied = 0
    skipped = 0
    for source_root_path, target_root in items:
        for source in source_root_path.rglob("*"):
            if not source.is_file():
                continue
            relative = source.relative_to(source_root_path)
            target = target_root / relative
            if target.exists():
                skipped += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied += 1
    marker = user_data_dir() / "migration.json"
    marker.write_text(json.dumps({"version": APP_VERSION, "at": time.time(), "copied": copied, "skipped": skipped}, indent=2), encoding="utf-8")
    return {"status": "complete", "copied": copied, "skipped": skipped, "marker": str(marker)}


@dataclass
class RuntimeCheck:
    name: str
    ok: bool
    detail: str
    required: bool = True


def runtime_checks(require_fixed_webview: bool = True) -> list[RuntimeCheck]:
    ensure_user_directories()
    frontend = resource_dir() / "app" / "frontend" / "index.html"
    webview = fixed_webview_dir()
    checks = [
        RuntimeCheck("python_runtime", bool(sys.executable), sys.version.split()[0]),
        RuntimeCheck("frontend_resources", frontend.is_file(), str(frontend)),
        RuntimeCheck("ffmpeg", ffmpeg_path().is_file(), str(ffmpeg_path())),
        RuntimeCheck("webview2_fixed_runtime", (webview / "msedgewebview2.exe").is_file(), str(webview), require_fixed_webview),
        RuntimeCheck("user_data", os.access(user_data_dir(), os.W_OK), str(user_data_dir())),
    ]
    return checks


def write_runtime_report(checks: list[RuntimeCheck]) -> Path:
    ensure_user_directories()
    path = logs_dir() / "runtime-health.json"
    path.write_text(json.dumps({"version": APP_VERSION, "checks": [asdict(item) for item in checks]}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def configure_fixed_webview() -> Path:
    runtime = fixed_webview_dir()
    if (runtime / "msedgewebview2.exe").is_file():
        os.environ["WEBVIEW2_BROWSER_EXECUTABLE_FOLDER"] = str(runtime)
    return runtime


def clear_temp() -> None:
    path = temp_dir()
    if path.exists():
        for child in path.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)

