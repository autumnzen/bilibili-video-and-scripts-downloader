from __future__ import annotations

import json
import hashlib
import mimetypes
import os
import secrets
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .bilibili import BilibiliClient, CookieStore, LoginProvider
from .config import APP_NAME, DATA_DIR, DEFAULT_SETTINGS, DESKTOP_MODE, FRONTEND_DIR, HOST, PORT, SETTINGS_FILE, SYSTEM_DOWNLOADS_DIR
from .downloader import detect_ffmpeg
from .events import EventBus, heartbeat_packet, sse_packet
from .output_dirs import create_output_directory, validate_output_directory
from .safe import read_json, write_json
from .tasks import TaskManager
from desktop.diagnostics import export_diagnostics
from desktop.runtime import logs_dir


COOKIE_STORE = CookieStore()
LOGIN = LoginProvider(COOKIE_STORE)
BUS = EventBus()
TASKS = TaskManager(COOKIE_STORE, BUS)
INSTANCE_ID = uuid.uuid4().hex[:8]
INSTANCE_TOKEN = secrets.token_urlsafe(32)
IMAGE_CACHE_DIR = DATA_DIR / "image-cache"
FFMPEG_INFO = detect_ffmpeg()
NATIVE_ENGINE_INFO = {
    "available": True,
    "name": "bilibili-api-range",
    "version": "native",
    "message": "Bilibili API + Range downloader",
}


def current_settings() -> dict[str, Any]:
    saved = read_json(SETTINGS_FILE, {})
    saved_settings = saved if isinstance(saved, dict) else {}
    settings = {**DEFAULT_SETTINGS, **saved_settings}
    if "output_dir_is_default" not in saved_settings:
        try:
            settings["output_dir_is_default"] = Path(str(settings.get("output_dir") or "")).expanduser().resolve(strict=False) == SYSTEM_DOWNLOADS_DIR.resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            settings["output_dir_is_default"] = False
    if "output_dir_default_mode" not in saved_settings:
        try:
            is_system = Path(str(settings.get("output_dir") or "")).expanduser().resolve(strict=False) == SYSTEM_DOWNLOADS_DIR.resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            is_system = False
        settings["output_dir_default_mode"] = "system" if is_system else "custom"
    return settings


def save_settings(changes: dict[str, Any]) -> dict[str, Any]:
    settings = current_settings()
    settings.update(changes)
    write_json(SETTINGS_FILE, settings)
    return settings


def directory_payload(result: dict[str, object], settings: dict[str, Any] | None = None) -> dict[str, object]:
    active_settings = settings or current_settings()
    selected = str(result.get("path") or "")
    default_dir = str(active_settings.get("output_dir") or "")
    matches_default = bool(active_settings.get("output_dir_is_default") and selected and selected == default_dir)
    default_mode = str(active_settings.get("output_dir_default_mode") or "system")
    return {
        **result,
        "system_default": str(SYSTEM_DOWNLOADS_DIR),
        "is_default": matches_default,
        "is_custom_default": bool(matches_default and default_mode == "custom"),
        "is_system_default": bool(matches_default and default_mode == "system"),
    }


def choose_output_directory(initial_dir: str = "") -> dict[str, object]:
    """Open the local system folder chooser. This is never invoked silently."""
    initial = validate_output_directory(initial_dir)
    initial_path = str(initial.get("path") or SYSTEM_DOWNLOADS_DIR)
    if not initial.get("valid"):
        initial_path = str(SYSTEM_DOWNLOADS_DIR)
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(parent=root, initialdir=initial_path, title="选择输出文件夹", mustexist=True)
        root.destroy()
    except Exception as exc:
        return {"status": "failed", "valid": False, "message": f"无法打开系统文件夹选择器：{exc}", "path": "", "can_create": False}
    if not selected:
        return {"status": "cancelled", "valid": False, "message": "未选择文件夹", "path": "", "can_create": False}
    return validate_output_directory(selected)


def resolve_task_open_path(task, target: str) -> Path:
    target = target.strip().lower()
    output_dir = Path(task.output_dir).expanduser().resolve()
    if target == "folder":
        candidate = output_dir
    else:
        file_keys = {
            "video": ("video", "audio"),
            "transcript": ("transcript_md", "transcript_txt"),
            "log": ("log",),
        }
        if target not in file_keys:
            raise ValueError("不支持的本地打开目标")
        candidate_value = next((task.files.get(key) for key in file_keys[target] if task.files.get(key)), "")
        if not candidate_value:
            raise FileNotFoundError("任务尚未生成对应文件")
        candidate = Path(candidate_value).expanduser().resolve()

    if not candidate.is_relative_to(output_dir):
        raise PermissionError("目标路径不在当前任务输出目录中")
    if target == "folder" and not candidate.is_dir():
        raise FileNotFoundError("任务输出目录尚未生成")
    if target != "folder" and not candidate.is_file():
        raise FileNotFoundError("任务文件不存在或尚未生成")
    return candidate


def open_local_path(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))
        return
    command = ["open", str(path)] if sys.platform == "darwin" else ["xdg-open", str(path)]
    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def open_task_target(task, target: str, opener=None) -> dict[str, str]:
    path = resolve_task_open_path(task, target)
    (opener or open_local_path)(path)
    labels = {"folder": "输出文件夹", "video": "视频文件", "transcript": "台本文件", "log": "任务日志"}
    return {"status": "success", "message": f"已打开{labels[target]}", "target": target}


def json_response(handler: BaseHTTPRequestHandler, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("X-App-Instance", INSTANCE_ID)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def read_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length") or "0")
    if not length:
        return {}
    return json.loads(handler.rfile.read(length).decode("utf-8"))


class Handler(BaseHTTPRequestHandler):
    server_version = "BiliDownloader/1.1"

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/":
            self.serve_file(FRONTEND_DIR / "index.html")
            return
        if path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/assets/"):
            self.serve_file(FRONTEND_DIR / path.removeprefix("/assets/"))
            return
        if path == "/api/app":
            settings = current_settings()
            _, network_label = LoginProvider.resolve_proxies("system")
            json_response(
                self,
                {
                    "name": APP_NAME,
                    "settings": settings,
                    "output_directory": {
                        "system_default": str(SYSTEM_DOWNLOADS_DIR),
                        "is_default": bool(settings.get("output_dir_is_default")),
                        "default_mode": str(settings.get("output_dir_default_mode") or "system"),
                    },
                    "ffmpeg": FFMPEG_INFO,
                    "native_engine": NATIVE_ENGINE_INFO,
                    "instance_id": INSTANCE_ID,
                    "instance_token": INSTANCE_TOKEN,
                    "process_id": os.getpid(),
                    "network": network_label,
                    "asr": {"available": False, "message": "未安装本地 ASR 引擎"},
                },
            )
            return
        if path == "/api/health":
            self.serve_health()
            return
        if path == "/api/login/status":
            json_response(self, COOKIE_STORE.load_state().public())
            return
        if path == "/api/login/qr/start":
            params = urllib.parse.parse_qs(parsed.query)
            mode = (params.get("network_mode") or ["system"])[0]
            proxy_url = (params.get("proxy_url") or [""])[0]
            self.safe_json(lambda: LOGIN.start_qr(mode, proxy_url))
            return
        if path == "/api/login/qr/poll":
            key = (urllib.parse.parse_qs(parsed.query).get("qrcode_key") or [""])[0]
            self.safe_json(lambda: LOGIN.poll_qr(key))
            return
        if path == "/api/task/events":
            task_id = (urllib.parse.parse_qs(parsed.query).get("id") or [""])[0]
            self.serve_events(task_id)
            return
        if path == "/api/task":
            task_id = (urllib.parse.parse_qs(parsed.query).get("id") or [""])[0]
            task = TASKS.get(task_id)
            if not task:
                json_response(self, {"error": "task not found"}, HTTPStatus.NOT_FOUND)
                return
            json_response(self, task.public())
            return
        if path == "/api/file":
            self.serve_task_file(parsed.query)
            return
        if path == "/api/proxy/image":
            self.serve_proxy_image(parsed.query)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if DESKTOP_MODE and not self.authorize_write():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/api/settings":
            payload = save_settings(read_body(self))
            json_response(self, payload)
            return
        if path == "/api/login/manual-cookie":
            payload = read_body(self)
            self.safe_json(lambda: LOGIN.manual_cookie(str(payload.get("cookie") or "")).public())
            return
        if path == "/api/login/password":
            payload = read_body(self)
            self.safe_json(
                lambda: LOGIN.password_login(
                    str(payload.get("username") or ""),
                    str(payload.get("password") or ""),
                    str(payload.get("captcha") or ""),
                    str(payload.get("sms_code") or ""),
                )
            )
            return
        if path == "/api/login/import-browser":
            payload = read_body(self)
            self.safe_json(lambda: LOGIN.import_browser_cookie(str(payload.get("browser") or "auto")))
            return
        if path == "/api/output-directory/validate":
            payload = read_body(self)
            self.safe_json(lambda: directory_payload(validate_output_directory(str(payload.get("path") or ""))))
            return
        if path == "/api/output-directory/create":
            payload = read_body(self)
            self.safe_json(lambda: directory_payload(create_output_directory(str(payload.get("path") or ""))))
            return
        if path == "/api/output-directory/select":
            payload = read_body(self)
            self.safe_json(lambda: directory_payload(choose_output_directory(str(payload.get("initial_dir") or ""))))
            return
        if path == "/api/output-directory/set-default":
            payload = read_body(self)

            def set_default_output_directory() -> dict[str, object]:
                result = validate_output_directory(str(payload.get("path") or ""))
                if not result.get("valid"):
                    return directory_payload(result)
                settings = save_settings({"output_dir": result["path"], "output_dir_is_default": True, "output_dir_default_mode": "custom"})
                return directory_payload({**result, "message": "已设为默认输出目录"}, settings)

            self.safe_json(set_default_output_directory)
            return
        if path == "/api/output-directory/reset-default":
            def reset_output_directory() -> dict[str, object]:
                result = validate_output_directory(str(SYSTEM_DOWNLOADS_DIR))
                if not result.get("valid"):
                    return directory_payload(result)
                settings = save_settings({"output_dir": result["path"], "output_dir_is_default": True, "output_dir_default_mode": "system"})
                return directory_payload({**result, "message": "已恢复系统默认下载目录"}, settings)

            self.safe_json(reset_output_directory)
            return
        if path == "/api/parse":
            payload = read_body(self)
            self.safe_json(lambda: self.parse_video(str(payload.get("url") or "")))
            return
        if path == "/api/task/start":
            payload = read_body(self)
            task = TASKS.create_download_task(payload)
            json_response(self, task.public(), HTTPStatus.ACCEPTED)
            return
        if path == "/api/desktop/open-logs":
            logs_dir().mkdir(parents=True, exist_ok=True)
            self.safe_json(lambda: ({"status": "success", "path": str(logs_dir())} if not open_local_path(logs_dir()) else {}))
            return
        if path == "/api/desktop/export-diagnostics":
            self.safe_json(lambda: {"status": "success", "path": str(export_diagnostics(list(TASKS.tasks.values())))})
            return
        if path == "/api/task/open":
            payload = read_body(self)
            task = TASKS.get(str(payload.get("task_id") or ""))
            if not task:
                json_response(self, {"error": "task not found"}, HTTPStatus.NOT_FOUND)
                return
            self.safe_json(lambda: open_task_target(task, str(payload.get("target") or "")))
            return
        if path.startswith("/api/task/"):
            task_id = path.split("/")[-2] if path.endswith(("/pause", "/resume", "/cancel")) else ""
            action = path.rsplit("/", 1)[-1]
            if not TASKS.get(task_id):
                json_response(self, {"error": "task not found"}, HTTPStatus.NOT_FOUND)
                return
            if action == "pause":
                json_response(self, TASKS.pause(task_id).public())
            elif action == "resume":
                json_response(self, TASKS.resume(task_id).public())
            elif action == "cancel":
                json_response(self, TASKS.cancel(task_id).public())
            else:
                json_response(self, {"error": "unknown action"}, HTTPStatus.NOT_FOUND)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def authorize_write(self) -> bool:
        if self.headers.get("X-App-Token", "") != INSTANCE_TOKEN:
            json_response(self, {"error": "invalid instance token", "message": "本地实例令牌无效，请刷新应用窗口"}, HTTPStatus.FORBIDDEN)
            return False
        origin = self.headers.get("Origin", "")
        expected = f"http://{self.headers.get('Host', '')}"
        if origin and origin.rstrip("/") != expected.rstrip("/"):
            json_response(self, {"error": "cross-origin request rejected", "message": "已拒绝非本地应用来源的写操作"}, HTTPStatus.FORBIDDEN)
            return False
        return True

    def safe_json(self, fn) -> None:
        try:
            json_response(self, fn())
        except Exception as exc:
            json_response(self, {"status": "failed", "error": str(exc), "message": str(exc)}, HTTPStatus.BAD_REQUEST)

    def serve_health(self) -> None:
        settings = current_settings()
        storage = COOKIE_STORE.storage_info()
        ffmpeg = FFMPEG_INFO
        _, network_label = LoginProvider.resolve_proxies("system")
        json_response(
            self,
            {
                "ok": True,
                "app": APP_NAME,
                "checks": [
                    {"id": "static", "label": "静态资源", "status": "ok", "detail": "HTML/CSS/JS"},
                    {"id": "settings", "label": "本地设置", "status": "ok", "detail": settings.get("output_dir")},
                    {
                        "id": "cookie_store",
                        "label": "Cookie 存储",
                        "status": "ok" if storage["verified"] else "warning",
                        "detail": storage["message"],
                    },
                    {"id": "network", "label": "登录网络", "status": "ok", "detail": network_label},
                    {"id": "instance", "label": "服务实例", "status": "ok", "detail": f"PID {os.getpid()} / {INSTANCE_ID}"},
                    {"id": "ffmpeg", "label": "ffmpeg", "status": "ok" if ffmpeg.get("available") else "warning", "detail": ffmpeg.get("version") or "未检测到"},
                    {"id": "native_engine", "label": "B站 API / Range", "status": "ok", "detail": NATIVE_ENGINE_INFO["message"]},
                ],
            },
        )

    def parse_video(self, url: str) -> dict[str, Any]:
        if not url.strip():
            raise ValueError("请输入 B站视频地址")
        cookie = COOKIE_STORE.load_cookie()
        target_url = url.strip()
        saved_proxies = COOKIE_STORE.http_proxies()
        api_routes: list[dict[str, str] | None] = []
        for route in (saved_proxies, {}):
            if route not in api_routes:
                api_routes.append(route)
        parsed_input = urllib.parse.urlparse(target_url)
        if parsed_input.hostname and parsed_input.hostname.lower().endswith("b23.tv"):
            for route in api_routes:
                try:
                    target_url = BilibiliClient(cookie, proxies=route).resolve_url(target_url)
                    break
                except Exception:
                    target_url = url.strip()
        errors: list[str] = []
        for candidate_cookie in ([cookie, ""] if cookie else [""]):
            for route in api_routes:
                try:
                    return BilibiliClient(candidate_cookie, proxies=route).parse_video(target_url).public()
                except Exception as exc:
                    route_label = "direct" if route == {} else "saved-route"
                    errors.append(f"api/{route_label}({'cookie' if candidate_cookie else 'public'}): {exc}")
        if any("412" in error for error in errors):
            raise RuntimeError("B站拒绝了当前匿名或失效会话（HTTP 412）。请先扫码登录，或从已登录浏览器导入 Cookie，然后重新解析。")
        raise RuntimeError("视频解析失败：" + "；".join(errors))

    def serve_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", self.content_type_for(path))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def serve_events(self, task_id: str) -> None:
        task = TASKS.get(task_id)
        if not task:
            json_response(self, {"error": "task not found"}, HTTPStatus.NOT_FOUND)
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = BUS.subscribe(task_id)
        self.wfile.write(sse_packet({"task": task.public(), "event": {"stage": "已连接", "message": "实时状态通道已建立"}}))
        try:
            while True:
                try:
                    payload = q.get(timeout=8)
                    self.wfile.write(sse_packet(payload))
                except queue.Empty:
                    self.wfile.write(heartbeat_packet())
                self.wfile.flush()
                current = TASKS.get(task_id)
                if current and current.status in ("done", "failed", "cancelled"):
                    time.sleep(0.5)
                    break
        except Exception:
            pass
        finally:
            BUS.unsubscribe(task_id, q)

    def serve_task_file(self, query: str) -> None:
        params = urllib.parse.parse_qs(query)
        task_id = (params.get("task") or [""])[0]
        key = (params.get("key") or [""])[0]
        task = TASKS.get(task_id)
        if not task or key not in task.files:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        path = Path(task.files[key])
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", self.content_type_for(path))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(path.name)}")
        self.end_headers()
        self.wfile.write(data)

    def serve_proxy_image(self, query: str) -> None:
        params = urllib.parse.parse_qs(query)
        raw_url = (params.get("url") or [""])[0]
        if not raw_url:
            self.send_error(HTTPStatus.BAD_REQUEST, "missing url")
            return
        url = urllib.parse.unquote(raw_url)
        if url.startswith("//"):
            url = f"https:{url}"
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            self.send_error(HTTPStatus.BAD_REQUEST, "invalid url")
            return
        allowed_hosts = ("biliimg.com", "hdslb.com", "bilibili.com")
        if not any((parsed.hostname or "").endswith(host) for host in allowed_hosts):
            self.send_error(HTTPStatus.FORBIDDEN, "image host is not allowed")
            return
        cache_key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        cache_path = IMAGE_CACHE_DIR / f"{cache_key}.img"
        cache_meta_path = IMAGE_CACHE_DIR / f"{cache_key}.json"
        if cache_path.exists() and cache_meta_path.exists():
            try:
                meta = read_json(cache_meta_path, {})
                data = cache_path.read_bytes()
                if data:
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", str(meta.get("content_type") or "image/jpeg"))
                    self.send_header("Cache-Control", "public, max-age=3600")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            except OSError:
                pass
        client = BilibiliClient(COOKIE_STORE.load_cookie(), timeout=20)
        try:
            data, _final_url, content_type = client.get_bytes(
                url,
                referer="https://www.bilibili.com/",
                accept="image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            )
            if not data:
                raise RuntimeError("图片服务器返回了空内容")
            IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_path.write_bytes(data)
            write_json(cache_meta_path, {"content_type": content_type, "source": url, "cached_at": time.time()})
        except Exception as exc:
            json_response(self, {"error": f"封面代理失败：{exc}"}, HTTPStatus.BAD_GATEWAY)
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @staticmethod
    def content_type_for(path: Path) -> str:
        guessed = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if guessed.startswith("text/") or path.suffix in {".js", ".json", ".srt", ".md"}:
            return f"{guessed}; charset=utf-8"
        return guessed

    def log_message(self, fmt: str, *args: Any) -> None:
        try:
            print(f"[{time.strftime('%H:%M:%S')}] {fmt % args}", flush=True)
        except Exception:
            pass


class ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def create_server(host: str = HOST, port: int = PORT) -> ExclusiveThreadingHTTPServer:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        return ExclusiveThreadingHTTPServer((host, port), Handler)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 10048 or exc.errno in {48, 98, 10048}:
            raise RuntimeError(
                f"端口 {host}:{port} 已被另一个实例占用。请关闭旧窗口后再启动，避免登录会话连接到不同进程。"
            ) from exc
        raise


def run(host: str = HOST, port: int = PORT) -> None:
    server = create_server(host, port)
    try:
        print(f"{APP_NAME} running at http://{host}:{port}")
    except Exception:
        pass
    server.serve_forever()
