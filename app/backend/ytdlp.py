from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.parse
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from .config import DEFAULT_USER_AGENT, TOOLS_DIR
from .downloader import detect_ffmpeg
from .models import VideoInfo, VideoPage
from .safe import sanitize_filename


class YtDlpError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def detect_ytdlp() -> dict[str, Any]:
    candidates = [TOOLS_DIR / "yt-dlp.exe", TOOLS_DIR / "yt-dlp", Path(os.environ.get("YTDLP_PATH", ""))]
    path_from_env = os.environ.get("PATH", "")
    for directory in path_from_env.split(os.pathsep):
        if directory:
            candidates.extend([Path(directory) / "yt-dlp.exe", Path(directory) / "yt-dlp"])
    checked: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        raw = str(candidate)
        if not raw or raw == "." or raw in seen:
            continue
        seen.add(raw)
        if not candidate.is_file():
            continue
        checked.append(raw)
        try:
            result = subprocess.run(
                [raw, "--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            continue
        if result.returncode == 0 and (result.stdout or "").strip():
            return {"available": True, "path": raw, "version": result.stdout.strip(), "checked": checked}
    return {"available": False, "path": "", "version": "", "checked": checked}


def write_netscape_cookies(cookie_header: str, path: Path) -> Path | None:
    pairs: list[tuple[str, str]] = []
    for part in cookie_header.split(";"):
        if "=" not in part:
            continue
        name, value = part.strip().split("=", 1)
        if name and value:
            pairs.append((name, value))
    if not pairs:
        return None
    lines = ["# Netscape HTTP Cookie File", "# Generated locally for bilibili.com only"]
    expiry = str(int(time.time()) + 365 * 24 * 3600)
    for name, value in pairs:
        lines.append(f".bilibili.com\tTRUE\t/\tTRUE\t{expiry}\t{name}\t{value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


class YtDlpEngine:
    def __init__(self, cookie: str = "", proxy_url: str | None = None):
        info = detect_ytdlp()
        if not info["available"]:
            raise YtDlpError("未检测到 yt-dlp，请将 yt-dlp.exe 放到 tools 目录")
        self.executable = str(info["path"])
        self.version = str(info["version"])
        self.cookie = cookie
        self.proxy_url = proxy_url

    def _apply_network(self, command: list[str]) -> None:
        if self.proxy_url is not None:
            command[1:1] = ["--proxy", self.proxy_url]

    @staticmethod
    def _referer_for_url(url: str) -> str:
        parsed = urllib.parse.urlparse(url)
        if "bangumi/play/" in parsed.path:
            return urllib.parse.urlunparse((parsed.scheme or "https", parsed.netloc or "www.bilibili.com", parsed.path, "", "", ""))
        match = re.search(r"BV[a-zA-Z0-9]{10}", url)
        if match:
            return f"https://www.bilibili.com/video/{match.group(0)}"
        return "https://www.bilibili.com/"

    def probe(self, url: str, work_dir: Path | None = None) -> VideoInfo:
        work_dir = work_dir or (TOOLS_DIR / ".probe")
        work_dir.mkdir(parents=True, exist_ok=True)
        cookie_file = write_netscape_cookies(self.cookie, work_dir / "cookies.txt")
        referer = self._referer_for_url(url)
        command = [
            self.executable,
            "--dump-single-json",
            "--skip-download",
            "--no-warnings",
            "--no-call-home",
            "--socket-timeout", "20",
            "--extractor-retries", "3",
            "--impersonate", "chrome",
            "--add-header", f"Referer:{referer}",
            "--add-header", "Origin:https://www.bilibili.com",
            "--add-header", "Accept-Language:zh-CN,zh;q=0.9,en;q=0.8",
            url,
        ]
        if cookie_file:
            command[1:1] = ["--cookies", str(cookie_file)]
        self._apply_network(command)
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise YtDlpError("视频解析超时，请检查网络、代理或 B站访问状态") from exc
        finally:
            if cookie_file:
                cookie_file.unlink(missing_ok=True)
        if result.returncode != 0:
            detail = self._clean_error(result.stderr or result.stdout)
            raise YtDlpError(f"yt-dlp 解析失败：{detail}")
        try:
            info = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise YtDlpError("yt-dlp 未返回有效 JSON") from exc
        return self._video_info(info)

    def _video_info(self, info: dict[str, Any]) -> VideoInfo:
        entries = [entry for entry in (info.get("entries") or []) if isinstance(entry, dict)]
        representative = entries[0] if entries else info
        bvid = str(representative.get("id") or info.get("id") or "")
        pages: list[VideoPage] = []
        source_entries = entries or [representative]
        for index, entry in enumerate(source_entries, 1):
            pages.append(
                VideoPage(
                    page=index,
                    part=str(entry.get("title") or entry.get("fulltitle") or f"P{index}"),
                    cid=int(entry.get("cid") or 0),
                    duration=int(entry.get("duration") or 0),
                )
            )
        formats = representative.get("formats") or []
        heights = sorted({int(item.get("height") or 0) for item in formats if int(item.get("height") or 0) > 0}, reverse=True)
        qualities = [{"quality": height, "description": f"{height}P"} for height in heights]
        if not qualities:
            qualities = [{"quality": "best", "description": "自动最佳"}]
        subtitles = representative.get("subtitles") or {}
        automatic = representative.get("automatic_captions") or {}
        audio_count = sum(1 for item in formats if item.get("acodec") not in (None, "none") and item.get("vcodec") == "none")
        return VideoInfo(
            title=str(info.get("title") or representative.get("title") or ""),
            bvid=bvid,
            aid=self._int_or_none(representative.get("aid")),
            owner=str(info.get("uploader") or representative.get("uploader") or ""),
            cover=str(info.get("thumbnail") or representative.get("thumbnail") or ""),
            duration=int(info.get("duration") or representative.get("duration") or sum(page.duration for page in pages)),
            pages=pages,
            qualities=qualities,
            audio_count=audio_count,
            subtitle_count=len(set(subtitles) | set(automatic)),
            need_login_hint=not self.cookie,
            source_url=str(info.get("webpage_url") or representative.get("webpage_url") or ""),
            content_type="pgc" if "Bangumi" in str(info.get("extractor_key") or representative.get("extractor_key") or "") else "ugc",
            raw={"engine": "yt-dlp", "info": info},
        )

    def download(
        self,
        url: str,
        output_dir: Path,
        subtitles_dir: Path,
        state_dir: Path,
        log_path: Path,
        settings: dict[str, Any],
        quality: str | int,
        pages: str | list[int],
        stop_event,
        pause_event,
        on_progress: Callable[[dict[str, Any]], None],
    ) -> list[Path]:
        output_dir.mkdir(parents=True, exist_ok=True)
        subtitles_dir.mkdir(parents=True, exist_ok=True)
        state_dir.mkdir(parents=True, exist_ok=True)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        cookie_file = write_netscape_cookies(self.cookie, state_dir / "cookies.txt")
        ffmpeg = detect_ffmpeg()
        output_template = str(output_dir / "%(title).180B [%(id)s].%(ext)s")
        referer = self._referer_for_url(url)
        command = [
            self.executable,
            "--newline",
            "--no-colors",
            "--continue",
            "--part",
            "--retries", "4",
            "--fragment-retries", "4",
            "--retry-sleep", "fragment:exp=1:8",
            "--socket-timeout", "20",
            "--concurrent-fragments", str(max(1, int(settings.get("concurrency") or 4))),
            "--impersonate", "chrome",
            "--add-header", f"Referer:{referer}",
            "--add-header", "Origin:https://www.bilibili.com",
            "--add-header", "Accept-Language:zh-CN,zh;q=0.9,en;q=0.8",
            "--progress-template", "download:PROGRESS|%(progress.downloaded_bytes)s|%(progress.total_bytes)s|%(progress.total_bytes_estimate)s|%(progress.speed)s|%(progress.eta)s",
            "--print", "after_move:OUTPUT:%(filepath)s",
            "--write-info-json",
            "--output", output_template,
        ]
        if cookie_file:
            command.extend(["--cookies", str(cookie_file)])
        self._apply_network(command)
        if ffmpeg.get("available"):
            command.extend(["--ffmpeg-location", str(ffmpeg["path"])])
        if pages != "all" and pages:
            command.extend(["--playlist-items", ",".join(str(item) for item in pages)])
        output_format = str(settings.get("output_format") or "mp4")
        if output_format == "mp3":
            command.extend(["--extract-audio", "--audio-format", "mp3"])
        else:
            height = self._quality_height(quality)
            selector = "bv*+ba/b" if not height else f"bv*[height<={height}]+ba/b[height<={height}]"
            command.extend(["--format", selector, "--merge-output-format", "mp4"])
        if settings.get("keep_raw_streams"):
            command.append("--keep-video")
        if settings.get("download_subtitle") or settings.get("generate_transcript"):
            command.extend([
                "--write-subs",
                "--write-auto-subs",
                "--sub-langs", "all,-danmaku",
                "--sub-format", "srt/best",
                "--convert-subs", "srt",
                "--paths", f"subtitle:{subtitles_dir}",
            ])
        command.append(url)

        outputs: list[Path] = []
        try:
            while True:
                restart = False
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                assert process.stdout is not None
                recent_lines: list[str] = []
                with log_path.open("a", encoding="utf-8") as log:
                    for raw_line in process.stdout:
                        line = raw_line.rstrip()
                        safe_line = self._redact(line)
                        recent_lines.append(safe_line)
                        recent_lines = recent_lines[-20:]
                        log.write(safe_line + "\n")
                        log.flush()
                        if stop_event.is_set():
                            process.terminate()
                            raise YtDlpError("任务已取消，已保留断点文件")
                        if pause_event.is_set():
                            process.terminate()
                            process.wait(timeout=10)
                            while pause_event.is_set() and not stop_event.is_set():
                                time.sleep(0.2)
                            if stop_event.is_set():
                                raise YtDlpError("任务已取消，已保留断点文件")
                            restart = True
                            break
                        if line.startswith("PROGRESS|"):
                            on_progress(self._parse_progress(line))
                        elif line.startswith("OUTPUT:"):
                            outputs.append(Path(line.removeprefix("OUTPUT:").strip()))
                    if restart:
                        continue
                    return_code = process.wait()
                    if return_code != 0:
                        detail = self._clean_error("\n".join(recent_lines))
                        raise YtDlpError(f"yt-dlp 下载失败，退出码 {return_code}：{detail}")
                    break
        finally:
            if cookie_file:
                cookie_file.unlink(missing_ok=True)
        return outputs

    @staticmethod
    def generate_transcript(subtitles_dir: Path, title: str) -> dict[str, str]:
        candidates = sorted(subtitles_dir.glob("*.srt"), key=lambda item: item.stat().st_mtime, reverse=True)
        if not candidates:
            return {}
        source = candidates[0]
        text = source.read_text(encoding="utf-8-sig", errors="replace")
        blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
        rows: list[tuple[str, str]] = []
        for block in blocks:
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            if not lines:
                continue
            time_index = next((i for i, line in enumerate(lines) if "-->" in line), -1)
            if time_index < 0:
                continue
            timestamp = lines[time_index].split("-->", 1)[0].strip().replace(",", ".")
            content = " ".join(re.sub(r"<[^>]+>", "", line) for line in lines[time_index + 1:]).strip()
            if content and (not rows or rows[-1][1] != content):
                rows.append((timestamp, content))
        if not rows:
            return {}
        txt_path = subtitles_dir / "transcript.txt"
        md_path = subtitles_dir / "transcript.md"
        json_path = subtitles_dir / "transcript.json"
        txt_path.write_text("\n".join(content for _, content in rows) + "\n", encoding="utf-8")
        md_path.write_text("\n".join([f"# {title}", ""] + [f"- `{stamp}` {content}" for stamp, content in rows]) + "\n", encoding="utf-8")
        json_path.write_text(json.dumps([{"start": stamp, "text": content} for stamp, content in rows], ensure_ascii=False, indent=2), encoding="utf-8")
        return {"subtitle_srt": str(source), "transcript_txt": str(txt_path), "transcript_md": str(md_path), "transcript_json": str(json_path)}

    @staticmethod
    def _parse_progress(line: str) -> dict[str, Any]:
        parts = line.split("|") + [""] * 6
        return {
            "downloaded": YtDlpEngine._number(parts[1]),
            "total": YtDlpEngine._number(parts[2]) or YtDlpEngine._number(parts[3]),
            "speed": YtDlpEngine._number(parts[4]),
            "eta": int(YtDlpEngine._number(parts[5]) or 0),
        }

    @staticmethod
    def _number(value: Any) -> float:
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _quality_height(quality: str | int) -> int | None:
        if str(quality) in {"best", "auto", ""}:
            return None
        match = re.search(r"\d+", str(quality))
        return int(match.group()) if match else None

    @staticmethod
    def _int_or_none(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _clean_error(text: str) -> str:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return (lines[-1] if lines else "未知错误")[-1000:]

    @staticmethod
    def _redact(text: str) -> str:
        return re.sub(r"(?i)(SESSDATA|bili_jct|DedeUserID|buvid\w*)=[^;\s]+", r"\1=***", text)
