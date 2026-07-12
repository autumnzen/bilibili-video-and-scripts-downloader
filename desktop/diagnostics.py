from __future__ import annotations

import json
import platform
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

from app.backend.safe import redact_sensitive
from app.version import APP_VERSION
from desktop.runtime import APP_NAME, logs_dir, runtime_checks, user_data_dir, write_runtime_report


def _safe_task(task: Any) -> dict[str, object]:
    public = task.public()
    return {
        "id": public.get("id"),
        "status": public.get("status"),
        "current_stage": public.get("current_stage"),
        "total_progress": public.get("total_progress"),
        "error": redact_sensitive(str(public.get("error") or "")),
    }


def export_diagnostics(tasks: list[Any] | None = None) -> Path:
    logs_dir().mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    destination = logs_dir() / f"diagnostics-{stamp}.zip"
    report = write_runtime_report(runtime_checks(require_fixed_webview=False))
    summary = {
        "app": APP_NAME,
        "version": APP_VERSION,
        "python": sys.version,
        "platform": platform.platform(),
        "user_data_dir": str(user_data_dir()),
        "tasks": [_safe_task(task) for task in (tasks or [])],
    }
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("summary.json", json.dumps(summary, ensure_ascii=False, indent=2))
        archive.write(report, "runtime-health.json")
        for log in logs_dir().glob("*.log"):
            archive.writestr(f"logs/{log.name}", redact_sensitive(log.read_text(encoding="utf-8", errors="replace")))
    return destination

