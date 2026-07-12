from __future__ import annotations

import json
import html
import subprocess
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from .bilibili import BilibiliClient, BilibiliError, CookieStore, extract_pgc_ref
from .config import DEFAULT_SETTINGS, DOWNLOADS_DIR
from .downloader import RangeDownloader, detect_ffmpeg, run_ffmpeg_merge
from .events import EventBus, now_label
from .models import StreamPlan, TaskEvent, TaskState, VideoInfo
from .output_dirs import validate_output_directory
from .safe import read_json, sanitize_filename, write_json
from .ytdlp import YtDlpEngine


class TaskManager:
    def __init__(self, cookie_store: CookieStore, bus: EventBus):
        self.cookie_store = cookie_store
        self.bus = bus
        self.tasks: dict[str, TaskState] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._stop: dict[str, threading.Event] = {}
        self._pause: dict[str, threading.Event] = {}

    def create_download_task(self, payload: dict[str, Any]) -> TaskState:
        task_id = uuid.uuid4().hex[:12]
        settings = {**DEFAULT_SETTINGS, **(payload.get("settings") or {})}
        output_check = validate_output_directory(str(settings.get("output_dir") or DOWNLOADS_DIR))
        if not output_check.get("valid"):
            raise ValueError(str(output_check.get("message") or "输出目录无效"))
        output_root = Path(str(output_check["path"]))
        settings["output_dir"] = str(output_root)
        saved = read_json(self.cookie_store.path, {})
        cookie = self.cookie_store.load_cookie()
        task = TaskState(
            id=task_id,
            status="queued",
            title="等待解析",
            output_dir=str(output_root),
            login_method=str(saved.get("method") or "none"),
            cookie_is_login=bool(cookie),
        )
        self.tasks[task_id] = task
        stop_event = threading.Event()
        pause_event = threading.Event()
        self._stop[task_id] = stop_event
        self._pause[task_id] = pause_event
        thread = threading.Thread(target=self._run, args=(task, payload, stop_event, pause_event), daemon=True)
        self._threads[task_id] = thread
        thread.start()
        return task

    def pause(self, task_id: str) -> TaskState:
        self._pause[task_id].set()
        task = self.tasks[task_id]
        task.status = "paused"
        self.emit(task, "info", "任务已暂停", "已保留断点文件，点击继续后将复用已完成数据")
        return task

    def resume(self, task_id: str) -> TaskState:
        self._pause[task_id].clear()
        task = self.tasks[task_id]
        task.status = "running"
        self.emit(task, "info", "正在继续下载", "Range 下载器已恢复断点续传")
        return task

    def cancel(self, task_id: str) -> TaskState:
        self._stop[task_id].set()
        task = self.tasks[task_id]
        task.status = "cancelled"
        self.emit(task, "warning", "任务已取消", "已保留成功文件和断点状态")
        return task

    def get(self, task_id: str) -> TaskState | None:
        return self.tasks.get(task_id)

    def emit(self, task: TaskState, kind: str, stage: str, message: str, progress: float = 0, **detail: Any) -> None:
        self.bus.publish(task, TaskEvent(kind=kind, stage=stage, message=message, progress=progress, detail=detail))

    # A task is intentionally self-contained: completed files and state survive a retry or pause.
    def _run(self, task: TaskState, payload: dict[str, Any], stop_event: threading.Event, pause_event: threading.Event) -> None:
        settings = {**DEFAULT_SETTINGS, **(payload.get("settings") or {})}
        raw_url = str(payload.get("url") or "").strip()
        if not raw_url:
            self._fail(task, "请输入 B站视频地址")
            return
        cookie = self.cookie_store.load_cookie()
        client = BilibiliClient(cookie, timeout=20, proxies=self.cookie_store.http_proxies())
        effective_url = str(payload.get("resolved_url") or "").strip()
        task.status = "running"
        task.total_progress = 0
        task.video_progress = 0
        task.audio_progress = 0
        task.subtitle_status = "等待"
        task.merge_status = "等待"
        task.speed_bps = 0
        task.eta_seconds = None
        task.chunks_done = 0
        task.chunks_total = 0
        task.retry_count = 0
        task.media_sizes = {}
        try:
            self.emit(task, "success", "下载引擎就绪", "B站官方接口解析 + Range 分段下载", 3)

            self.emit(task, "info", "正在验证登录状态", "正在调用 B站登录态接口", 6)
            login = self.cookie_store.load_state() if cookie else None
            task.cookie_is_login = bool(login and login.is_login)
            if task.cookie_is_login:
                self.emit(task, "success", "登录状态有效", f"当前账号：{login.nickname} / UID {login.uid}", 9)
            else:
                detail = login.message if login else "未提供 Cookie"
                self.emit(task, "warning", "当前未登录", f"{detail}；仍会尝试公开视频和公开字幕", 9)
            client = BilibiliClient(cookie, timeout=20, proxies=self.cookie_store.http_proxies())
            if not effective_url:
                effective_url = self._effective_download_url(client, raw_url)
            is_pgc_resource = self._is_pgc_resource(raw_url, effective_url)

            self.emit(task, "info", "正在解析视频", "正在读取视频、分 P、格式和字幕轨道", 12)
            if is_pgc_resource:
                self.emit(task, "info", "影视资源识别完成", "已识别 ep/ss/md 影视资源，使用 B站官方播放接口解析", 14)
            video = client.parse_video(effective_url)
            parse_engine = "bilibili-api"
            task.title = video.title
            task.media_sizes.update({key: int(value) for key, value in (video.raw.get("media_probe") or {}).items() if isinstance(value, int) and not isinstance(value, bool) and value > 0})
            safe_title = sanitize_filename(video.title)
            base_dir = Path(settings["output_dir"]) / safe_title
            dirs = self._make_dirs(base_dir)
            task.output_dir = str(base_dir)
            self.emit(task, "success", "视频解析完成", f"{video.title} / {len(video.pages)} 个分 P / {video.subtitle_count} 组字幕", 18)

            metadata: dict[str, Any] = {
                "task_id": task.id,
                "url": raw_url,
                "effective_url": effective_url,
                "engine": {"name": parse_engine, "download": "bilibili-api-range"},
                "cookie_is_login": task.cookie_is_login,
                "login_method": task.login_method,
                "created_at": now_label(),
                "video": video.public(),
                "settings": settings,
            }

            self.emit(task, "info", "正在下载视频和音频", "已启用断点续传、并发分片和失败重试", 20)
            output_paths = self._download_via_bilibili_api(
                client,
                effective_url,
                dirs,
                settings,
                payload.get("quality") or "best",
                payload.get("pages") or [1],
                task,
                stop_event,
                pause_event,
                video=video,
            )
            if stop_event.is_set():
                task.status = "cancelled"
                return

            outputs = self._collect_outputs(dirs, output_paths)
            task.files.update(outputs)
            self._refresh_file_sizes(task)
            task.video_progress = 100
            task.audio_progress = 100
            task.eta_seconds = 0
            if outputs.get("video") or outputs.get("audio"):
                task.merge_status = "媒体文件已生成"
                self.emit(task, "success", "媒体文件生成完成", Path(outputs.get("video") or outputs.get("audio") or "").name, 86)

            if settings.get("download_subtitle") or settings.get("generate_transcript"):
                self.emit(task, "info", "正在检查字幕", "正在读取官方字幕并生成台本", 90)
                transcript = YtDlpEngine.generate_transcript(dirs["subtitles"], video.title)
                if transcript:
                    task.files.update(transcript)
                    self._refresh_file_sizes(task)
                    task.subtitle_status = "字幕与台本已生成"
                    self.emit(task, "success", "台本生成完成", f"已生成 {Path(transcript['transcript_txt']).name} 和 Markdown 台本", 96)
                else:
                    task.subtitle_status = "未发现可用字幕"
                    if settings.get("asr_fallback"):
                        self.emit(task, "warning", "本地 ASR 不可用", "当前环境未安装本地 ASR 引擎，未生成虚假台本", 94)
                    else:
                        self.emit(task, "warning", "没有可用字幕", "视频可能无字幕，或字幕需要有效登录态", 94)

            metadata["outputs"] = task.files
            metadata["media_sizes"] = task.media_sizes
            write_json(dirs["metadata"], metadata)
            task.files["metadata"] = str(dirs["metadata"])
            task.files["log"] = str(dirs["log"])
            self._refresh_file_sizes(task)
            task.status = "done"
            task.total_progress = 100
            self.emit(task, "success", "任务完成", "视频、字幕、台本、日志和 metadata 已输出", 100)
        except Exception as exc:
            if stop_event.is_set():
                task.status = "cancelled"
                self.emit(task, "warning", "任务已取消", "已保留断点文件", task.total_progress)
            else:
                self._fail(task, str(exc))

    @staticmethod
    def _effective_download_url(client: BilibiliClient, raw_url: str) -> str:
        normalized = raw_url.strip()
        if not normalized:
            return normalized
        parsed = urllib.parse.urlparse(normalized)
        if parsed.hostname and parsed.hostname.lower().endswith("b23.tv"):
            return client.resolve_url(normalized)
        return normalized

    @staticmethod
    def _is_pgc_resource(*urls: str) -> bool:
        return any(extract_pgc_ref(url or "") for url in urls)

    @staticmethod
    def _refresh_file_sizes(task: TaskState) -> None:
        key_map = {
            "video": "media_bytes",
            "audio": "audio_bytes",
            "transcript_txt": "transcript_bytes",
            "transcript_md": "transcript_bytes",
            "subtitle_srt": "subtitle_bytes",
            "metadata": "metadata_bytes",
            "log": "log_bytes",
        }
        for file_key, size_key in key_map.items():
            value = task.files.get(file_key)
            if not value:
                continue
            path = Path(value)
            if path.is_file():
                task.media_sizes[size_key] = int(path.stat().st_size)

    # Main media path: official playurl metadata followed by resumable Range requests.
    def _download_via_bilibili_api(
        self,
        client: BilibiliClient,
        raw_url: str,
        dirs: dict[str, Path],
        settings: dict[str, Any],
        quality: str | int,
        pages: str | list[int],
        task: TaskState,
        stop_event: threading.Event,
        pause_event: threading.Event,
        video: VideoInfo | None = None,
    ) -> list[Path]:
        # Reuse the parse result from _run so a normal task does not make a second playurl request.
        video = video or client.parse_video(raw_url)
        selected_pages = video.pages
        if pages != "all":
            wanted = {int(item) for item in pages}
            selected_pages = [page for page in video.pages if page.page in wanted]
        if not selected_pages:
            raise RuntimeError("没有匹配的分 P")

        downloader = RangeDownloader(
            concurrency=int(settings.get("concurrency") or 4),
            chunk_size=int(settings.get("chunk_size") or 8 * 1024 * 1024),
            retries=4,
            proxies=client.proxies,
        )
        default_referer = str(video.raw.get("resolved_url") or raw_url)
        referer = default_referer if video.content_type == "pgc" else f"https://www.bilibili.com/video/{video.bvid}"
        outputs: list[Path] = []
        total_pages = len(selected_pages)
        task.chunks_done = 0
        task.chunks_total = 0
        task.speed_bps = 0
        task.eta_seconds = None
        last_progress_emit = 0.0

        def progress(kind: str, done: int, total: int, speed: int) -> None:
            nonlocal last_progress_emit
            ratio = done / total * 100 if total else 0
            if kind == "video":
                task.video_progress = ratio
            else:
                task.audio_progress = ratio
            if total:
                task.media_sizes[f"{kind}_bytes"] = int(total)
                video_bytes = int(task.media_sizes.get("video_bytes") or 0)
                audio_bytes = int(task.media_sizes.get("audio_bytes") or 0)
                if video_bytes or audio_bytes:
                    task.media_sizes["media_bytes"] = video_bytes + audio_bytes
            if speed > 0:
                task.speed_bps = speed
                task.eta_seconds = int(max(0, (total - done) / speed)) if total else None
            elif total and done >= total:
                task.eta_seconds = 0
            task.total_progress = 22 + ((task.video_progress + task.audio_progress) / 2) * 0.6
            # Publish progress at a human-readable cadence; chunk completion can be very bursty.
            current = time.time()
            if current - last_progress_emit >= 0.6 or (total and done >= total):
                last_progress_emit = current
                stream_label = "视频流" if kind == "video" else "音频流"
                done_mb = done / 1024 / 1024
                total_mb = total / 1024 / 1024 if total else 0
                message = f"{stream_label}已完成 {done_mb:.1f} / {total_mb:.1f} MB，分片 {task.chunks_done} / {task.chunks_total}"
                if task.speed_bps:
                    message += f"，速度 {task.speed_bps / 1024 / 1024:.2f} MB/s"
                self.emit(task, "info", f"正在下载{stream_label}", message, task.total_progress, stream_kind=kind, done=done, total=total, speed=task.speed_bps)

        for index, page in enumerate(selected_pages, 1):
            if stop_event.is_set():
                raise RuntimeError("任务已取消")
            qn = self._quality_code(quality)
            if video.content_type == "pgc" or video.raw.get("content_type") == "pgc":
                episode_meta = (video.raw.get("episodes_by_page") or {}).get(str(page.page)) or {}
                ep_id = episode_meta.get("ep_id")
                aid = episode_meta.get("aid") or video.aid
                bvid = str(episode_meta.get("bvid") or video.bvid or "")
                referer = str(episode_meta.get("referer") or default_referer)
                playurl = self._pgc_playurl_with_quality_fallback(client, aid, page.cid, ep_id, quality, referer, task, page.page, bvid)
            else:
                playurl = client.playurl_info(video.bvid, page.cid, video.aid, qn)
            task.media_sizes.update({key: int(value) for key, value in BilibiliClient.media_probe_from_playurl(playurl, page.duration).items() if isinstance(value, int) and not isinstance(value, bool) and value > 0})
            prefix = f"P{page.page}_{sanitize_filename(page.part, 48)}"
            dash = playurl.get("dash") or {}
            video_stream = self._pick_stream(dash.get("video") or [], quality)
            audio_stream = self._pick_stream(dash.get("audio") or [], "best")

            if video_stream:
                video_plan = self._stream_plan("video", video_stream, dirs["raw"] / f"{prefix}_video.m4s", dirs["state"] / f"{prefix}_video.json")
                downloader.download(video_plan, referer, client.cookie, task, progress, stop_event, pause_event)
                if audio_stream:
                    audio_plan = self._stream_plan("audio", audio_stream, dirs["raw"] / f"{prefix}_audio.m4s", dirs["state"] / f"{prefix}_audio.json")
                    downloader.download(audio_plan, referer, client.cookie, task, progress, stop_event, pause_event)
                    if str(settings.get("output_format") or "mp4") == "mp3":
                        target = dirs["output"] / f"{prefix}.mp3"
                        self._convert_audio(audio_plan.path, target)
                    else:
                        target = dirs["output"] / f"{prefix}.mp4"
                        ok, detail = run_ffmpeg_merge(video_plan.path, audio_plan.path, target)
                        if not ok:
                            raise RuntimeError(detail)
                    outputs.append(target)
                    if not settings.get("keep_raw_streams"):
                        video_plan.path.unlink(missing_ok=True)
                        audio_plan.path.unlink(missing_ok=True)
                else:
                    outputs.append(video_plan.path)
            else:
                durls = playurl.get("durl") or []
                if not durls:
                    raise RuntimeError(f"P{page.page} 未返回可下载的视频流")
                stream = max(durls, key=lambda item: int(item.get("size") or 0))
                plan = self._stream_plan("video", stream, dirs["output"] / f"{prefix}.flv", dirs["state"] / f"{prefix}_video.json")
                downloader.download(plan, referer, client.cookie, task, progress, stop_event, pause_event)
                outputs.append(plan.path)

            if settings.get("download_subtitle") or settings.get("generate_transcript"):
                self._download_official_subtitles(client, video, page.page, page.cid, dirs["subtitles"])
            self.emit(task, "success", f"P{page.page} 下载完成", f"Range 下载与合并完成（{index}/{total_pages}）", 82 + index / total_pages * 6)
        return outputs

    def _pgc_playurl_with_quality_fallback(
        self,
        client: BilibiliClient,
        aid: int | None,
        cid: int,
        ep_id: int | None,
        quality: str | int,
        referer: str,
        task: TaskState,
        page_no: int,
        bvid: str | None = None,
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        tried: set[int] = set()
        candidates = self._quality_candidates(quality)

        while candidates:
            qn = candidates.pop(0)
            if qn in tried:
                continue
            tried.add(qn)
            try:
                playurl = client.pgc_playurl_info(aid, cid, ep_id, qn, referer, bvid)
            except BilibiliError as exc:
                message = str(exc)
                if any(keyword in message for keyword in ("试看流", "DRM", "版权保护", "平台权限限制")):
                    raise
                last_error = exc
                self.emit(task, "warning", "影视清晰度回退", f"P{page_no} 清晰度 {qn} 获取失败，正在尝试较低档位", task.total_progress)
                continue

            if self._playurl_has_media(playurl):
                if len(tried) > 1:
                    self.emit(task, "warning", "影视清晰度已回退", f"P{page_no} 已切换到可用清晰度 {qn}", task.total_progress)
                return playurl

            accept_quality = [self._int_or_none(item) for item in playurl.get("accept_quality") or []]
            for item in reversed(accept_quality):
                if item and item not in tried:
                    if item in candidates:
                        candidates.remove(item)
                    candidates.insert(0, item)
            last_error = RuntimeError(f"P{page_no} 清晰度 {qn} 未返回可下载媒体流")

        if last_error:
            raise RuntimeError(str(last_error))
        raise RuntimeError(f"P{page_no} 未返回可下载的影视媒体流")

    @staticmethod
    def _playurl_has_media(playurl: dict[str, Any]) -> bool:
        dash = playurl.get("dash") or {}
        return bool((dash.get("video") or []) or (playurl.get("durl") or []))

    @classmethod
    def _quality_candidates(cls, quality: str | int) -> list[int]:
        requested = cls._quality_code(quality)
        ladder = [127, 126, 125, 120, 116, 112, 80, 64, 32, 16]
        if requested in ladder:
            start = ladder.index(requested)
            ordered = ladder[start:]
        else:
            ordered = [requested] + ladder
        result: list[int] = []
        for item in ordered:
            if item not in result:
                result.append(item)
        return result

    @staticmethod
    def _stream_plan(kind: str, stream: dict[str, Any], path: Path, state_path: Path) -> StreamPlan:
        url = str(stream.get("baseUrl") or stream.get("base_url") or stream.get("url") or "")
        backups = stream.get("backupUrl") or stream.get("backup_url") or []
        if not url:
            raise RuntimeError(f"{kind} 流地址为空")
        return StreamPlan(kind=kind, url=url, backups=[str(item) for item in backups], path=path, state_path=state_path, size=int(stream.get("size") or 0) or None)

    @staticmethod
    def _pick_stream(streams: list[dict[str, Any]], quality: str | int) -> dict[str, Any] | None:
        if not streams:
            return None
        height = None
        if str(quality) not in {"best", "auto", ""}:
            digits = "".join(char for char in str(quality) if char.isdigit())
            height = int(digits) if digits else None
        candidates = [item for item in streams if not height or int(item.get("height") or 0) <= height] or streams
        return max(candidates, key=lambda item: (int(item.get("height") or 0), int(item.get("bandwidth") or 0)))

    @staticmethod
    def _quality_code(quality: str | int) -> int:
        text = str(quality)
        if text in {"best", "auto", ""}:
            return 127
        digits = "".join(char for char in text if char.isdigit())
        value = int(digits) if digits else 80
        mapping = {2160: 120, 1080: 80, 720: 64, 480: 32, 360: 16}
        return mapping.get(value, value if value in mapping.values() else 80)

    @staticmethod
    def _int_or_none(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _download_official_subtitles(client: BilibiliClient, video: VideoInfo, page_no: int, cid: int, subtitles_dir: Path) -> None:
        try:
            player = client.player_info(video.bvid, cid, video.aid)
            tracks = ((player.get("subtitle") or {}).get("subtitles")) or []
            for index, track in enumerate(tracks):
                data = client.subtitle_json(str(track.get("subtitle_url") or ""), video.bvid)
                lang = sanitize_filename(str(track.get("lan") or track.get("lan_doc") or index), 24)
                stem = f"P{page_no}_{lang}"
                (subtitles_dir / f"{stem}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                rows = data.get("body") or []
                blocks = []
                for number, row in enumerate(rows, 1):
                    content = html.unescape(str(row.get("content") or "")).replace("\n", " ").strip()
                    blocks.append(f"{number}\n{TaskManager._srt_time(float(row.get('from') or 0))} --> {TaskManager._srt_time(float(row.get('to') or 0))}\n{content}")
                if blocks:
                    (subtitles_dir / f"{stem}.srt").write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
        except Exception:
            return

    @staticmethod
    def _srt_time(seconds: float) -> str:
        milliseconds = max(0, int(seconds * 1000))
        hours, remainder = divmod(milliseconds, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        secs, millis = divmod(remainder, 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

    @staticmethod
    def _convert_audio(source: Path, target: Path) -> None:
        ffmpeg = detect_ffmpeg()
        if not ffmpeg.get("available"):
            raise RuntimeError("未检测到 ffmpeg，无法生成 mp3")
        result = subprocess.run(
            [str(ffmpeg["path"]), "-y", "-i", str(source), "-vn", "-c:a", "libmp3lame", str(target)],
            capture_output=True,
            text=True,
            timeout=600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0 or not target.exists():
            raise RuntimeError(result.stderr[-800:] or "ffmpeg 生成 mp3 失败")

    def _fail(self, task: TaskState, message: str) -> None:
        task.status = "failed"
        task.error = message
        self.emit(task, "error", "任务失败", message, task.total_progress)

    @staticmethod
    def _make_dirs(base: Path) -> dict[str, Path]:
        dirs = {
            "base": base,
            "raw": base / "raw",
            "state": base / "state",
            "output": base / "output",
            "subtitles": base / "subtitles",
            "logs": base / "logs",
            "metadata": base / "metadata.json",
            "log": base / "logs" / "download.log",
        }
        for key in ("raw", "state", "output", "subtitles", "logs"):
            dirs[key].mkdir(parents=True, exist_ok=True)
        return dirs

    @staticmethod
    def _collect_outputs(dirs: dict[str, Path], reported: list[Path]) -> dict[str, str]:
        outputs: dict[str, str] = {}
        media_extensions = {".mp4", ".mkv", ".webm", ".flv", ".mp3", ".m4a", ".aac", ".opus"}
        media = [path for path in reported if path.exists() and path.suffix.lower() in media_extensions]
        if not media:
            media = [path for path in dirs["output"].glob("*") if path.is_file() and path.suffix.lower() in media_extensions]
        if media:
            selected = max(media, key=lambda item: item.stat().st_mtime)
            outputs["audio" if selected.suffix.lower() in {".mp3", ".m4a", ".aac", ".opus"} else "video"] = str(selected)
        info_files = list(dirs["output"].glob("*.info.json"))
        if info_files:
            outputs["source_info"] = str(max(info_files, key=lambda item: item.stat().st_mtime))
        return outputs
