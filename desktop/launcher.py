from __future__ import annotations

import ctypes
import os
import sys
import threading
import traceback
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path

os.environ["BILI_DESKTOP"] = "1"

from app.version import APP_VERSION
from desktop.desktop_webview import create_window, start
from desktop.runtime import (
    APP_NAME,
    configure_fixed_webview,
    logs_dir,
    migrate_legacy_data,
    pending_legacy_items,
    runtime_checks,
    write_runtime_report,
)


ERROR_ALREADY_EXISTS = 183
MUTEX_NAME = r"Local\BilibiliVideoAndScriptsDownloader"

if os.name == "nt":
    KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    USER32 = ctypes.WinDLL("user32", use_last_error=True)
    ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    KERNEL32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    KERNEL32.CreateMutexW.restype = wintypes.HANDLE
    KERNEL32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    KERNEL32.ReleaseMutex.restype = wintypes.BOOL
    KERNEL32.CloseHandle.argtypes = (wintypes.HANDLE,)
    KERNEL32.CloseHandle.restype = wintypes.BOOL

    USER32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    USER32.MessageBoxW.restype = ctypes.c_int
    USER32.EnumWindows.argtypes = (ENUM_WINDOWS_PROC, wintypes.LPARAM)
    USER32.EnumWindows.restype = wintypes.BOOL
    USER32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    USER32.GetWindowTextLengthW.restype = ctypes.c_int
    USER32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    USER32.GetWindowTextW.restype = ctypes.c_int
    USER32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    USER32.ShowWindow.restype = wintypes.BOOL
    USER32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    USER32.SetForegroundWindow.restype = wintypes.BOOL


def startup_trace(stage: str, detail: str = "") -> None:
    try:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME / "logs"
        base.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).isoformat()
        with (base / "desktop-startup.log").open("a", encoding="utf-8") as stream:
            stream.write(f"{timestamp}\t{stage}\t{detail}\n")
    except OSError:
        pass


def message(text: str, title: str = APP_NAME, flags: int = 0x40) -> int:
    return USER32.MessageBoxW(None, text, title, flags) if os.name == "nt" else 0


def focus_existing_window() -> bool:
    if os.name != "nt":
        return False
    startup_trace("single_instance.focus.begin")
    found = wintypes.HWND()

    def visit(hwnd, _lparam):
        length = USER32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        USER32.GetWindowTextW(hwnd, buffer, length + 1)
        if APP_NAME in buffer.value:
            found.value = hwnd
            return False
        return True

    callback = ENUM_WINDOWS_PROC(visit)
    USER32.EnumWindows(callback, 0)
    startup_trace("single_instance.focus.enumerated", str(bool(found.value)))
    if not found.value:
        return False
    USER32.ShowWindow(found.value, 9)
    USER32.SetForegroundWindow(found.value)
    return True


def acquire_single_instance():
    if os.name != "nt":
        return object()
    startup_trace("single_instance.acquire.begin")
    ctypes.set_last_error(0)
    handle = KERNEL32.CreateMutexW(None, False, MUTEX_NAME)
    last_error = ctypes.get_last_error()
    startup_trace("single_instance.acquire.result", f"handle={bool(handle)} error={last_error}")
    if not handle:
        raise OSError("Unable to create the single-instance mutex")
    if last_error == ERROR_ALREADY_EXISTS:
        KERNEL32.CloseHandle(handle)
        if not focus_existing_window():
            message("应用已经在运行，请切换到现有窗口。", flags=0x40)
        return None
    return handle


def release_single_instance(handle) -> None:
    if os.name == "nt" and handle:
        KERNEL32.ReleaseMutex(handle)
        KERNEL32.CloseHandle(handle)


def maybe_migrate() -> None:
    if not pending_legacy_items():
        return
    answer = message(
        "发现旧版 app/data 或 app/downloads 数据。\n\n"
        "是否复制到新的本地数据目录？现有文件不会被删除或覆盖。",
        flags=0x24,
    )
    result = migrate_legacy_data(answer == 6)
    if result.get("status") == "complete":
        from app.backend.bilibili import CookieStore
        from app.backend.config import COOKIE_STORE

        CookieStore(COOKIE_STORE).migrate_plain_cookie()


def main() -> int:
    startup_trace("main.enter", f"frozen={bool(getattr(sys, 'frozen', False))}")
    mutex = acquire_single_instance()
    if mutex is None:
        return 0
    server = None
    try:
        startup_trace("migration.check.begin")
        maybe_migrate()
        startup_trace("runtime.configure.begin")
        configure_fixed_webview()
        checks = runtime_checks(require_fixed_webview=True)
        report = write_runtime_report(checks)
        startup_trace("runtime.checks.complete", f"failed={sum(not item.ok and item.required for item in checks)}")
        failed = [item for item in checks if item.required and not item.ok]
        if failed:
            details = "\n".join(f"- {item.name}: {item.detail}" for item in failed)
            message(
                f"应用完整性检查失败：\n{details}\n\n"
                f"请重新运行安装程序并选择修复。\n诊断报告：{report}",
                flags=0x10,
            )
            return 2

        from app.backend.server import TASKS, create_server

        server = create_server("127.0.0.1", 0)
        port = int(server.server_address[1])
        startup_trace("server.created", f"port={port}")
        thread = threading.Thread(target=server.serve_forever, name="bili-local-server", daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{port}"
        window = create_window(url, f"{APP_NAME} {APP_VERSION}")
        startup_trace("webview.window.created")

        def on_closing():
            active = [task for task in TASKS.tasks.values() if task.status in {"queued", "running", "paused"}]
            if not active:
                return True
            choice = message(
                "仍有下载任务。\n\n"
                "“是”：继续运行并返回应用\n"
                "“否”：暂停任务并退出（推荐）\n"
                "“取消”：取消本次退出",
                flags=0x23 | 0x100,
            )
            if choice == 6:
                return False
            if choice == 7:
                for task in active:
                    if task.status in {"queued", "running"}:
                        TASKS.pause(task.id)
                return True
            return False

        window.events.closing += on_closing
        startup_trace("webview.start.begin")
        start(window)
        startup_trace("webview.start.returned")
        return 0
    except Exception:
        logs_dir().mkdir(parents=True, exist_ok=True)
        crash = logs_dir() / "desktop-crash.log"
        crash.write_text(traceback.format_exc(), encoding="utf-8")
        startup_trace("main.exception", type(sys.exception()).__name__ if sys.exception() else "unknown")
        message(
            f"应用启动失败。\n\n请重新运行安装程序并选择修复。\n日志：{crash}",
            flags=0x10,
        )
        return 1
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        release_single_instance(mutex)


if __name__ == "__main__":
    raise SystemExit(main())
