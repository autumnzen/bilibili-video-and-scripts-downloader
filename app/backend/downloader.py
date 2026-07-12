from __future__ import annotations

import math
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path
from typing import Callable

from .config import DEFAULT_USER_AGENT, TOOLS_DIR
from .models import StreamPlan, TaskState
from .safe import read_json, write_json


ProgressCallback = Callable[[str, int, int, int], None]


@lru_cache(maxsize=1)
def detect_ffmpeg() -> dict[str, str | bool | list[str]]:
    candidates = [
        Path(shutil.which("ffmpeg") or ""),
        TOOLS_DIR / "ffmpeg.exe",
        TOOLS_DIR / "ffmpeg" / "ffmpeg.exe",
        Path(os.environ.get("CODEX_FFMPEG", "")),
        Path.home() / ".cache" / "codex-runtimes" / "codex-primary-runtime" / "dependencies" / "bin" / "ffmpeg.exe",
    ]
    program_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
    popo_root = program_files / "Netease" / "POPO"
    if popo_root.is_dir():
        candidates.extend(sorted(popo_root.glob("*/POPORecorder/ffmpeg.exe")))
        candidates.append(popo_root / "POPORecorder" / "ffmpeg.exe")
    checked: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not str(candidate) or str(candidate) == ".":
            continue
        resolved = str(candidate)
        if resolved in seen:
            continue
        seen.add(resolved)
        if not candidate.exists():
            continue
        checked.append(resolved)
        try:
            result = subprocess.run(
                [resolved, "-version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=6,
            )
        except Exception:
            continue
        output = result.stdout or result.stderr
        if result.returncode == 0 and "ffmpeg version" in output.lower():
            if resolved == shutil.which("ffmpeg"):
                source = "PATH"
            elif str(candidate).startswith(str(TOOLS_DIR)):
                source = "tools"
            else:
                source = "local-scan"
            return {
                "available": True,
                "path": resolved,
                "source": source,
                "version": output.splitlines()[0].strip(),
                "checked": checked,
            }
    return {"available": False, "path": "", "source": "missing", "version": "", "checked": checked}


def run_ffmpeg_merge(video_path: Path, audio_path: Path, output_path: Path) -> tuple[bool, str]:
    info = detect_ffmpeg()
    if not info["available"]:
        return False, "未检测到可用 ffmpeg，已保留原始音视频流"
    command = [
        str(info["path"]),
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-c",
        "copy",
        str(output_path),
    ]
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=600)
    except Exception as exc:
        return False, f"ffmpeg 调用失败：{exc}"
    if result.returncode != 0:
        return False, result.stderr[-800:] or "ffmpeg 合并失败"
    if not output_path.exists() or output_path.stat().st_size <= 0:
        return False, "ffmpeg 未生成有效输出文件"
    return True, "合并成功"


class RangeDownloader:
    def __init__(
        self,
        concurrency: int = 4,
        chunk_size: int = 8 * 1024 * 1024,
        retries: int = 3,
        timeout: int = 25,
        proxies: dict[str, str] | None = None,
    ):
        self.concurrency = max(1, concurrency)
        self.chunk_size = max(512 * 1024, chunk_size)
        self.retries = max(1, retries)
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies)) if proxies is not None else None

    def open(self, request: urllib.request.Request):
        if self.opener:
            return self.opener.open(request, timeout=self.timeout)
        return urllib.request.urlopen(request, timeout=self.timeout)

    @staticmethod
    def _chunk_dir(plan: StreamPlan) -> Path:
        # The state filename contains both the part and stream identity.
        return plan.state_path.parent / "chunks" / plan.state_path.stem

    def _write_state(self, plan: StreamPlan, size: int, chunks: list[dict[str, int | bool]]) -> None:
        chunk_dir = self._chunk_dir(plan)
        write_json(
            plan.state_path,
            {
                "version": 2,
                "size": size,
                "chunk_size": self.chunk_size,
                "chunk_dir": chunk_dir.name,
                "chunks": chunks,
            },
        )

    def probe_size(self, plan: StreamPlan, headers: dict[str, str]) -> int | None:
        request = urllib.request.Request(plan.url, headers={**headers, "Range": "bytes=0-0"})
        try:
            with self.open(request) as response:
                content_range = response.headers.get("Content-Range", "")
                if "/" in content_range:
                    return int(content_range.rsplit("/", 1)[1])
                length = response.headers.get("Content-Length")
                return int(length) if length else None
        except Exception:
            return plan.size

    def download(
        self,
        plan: StreamPlan,
        referer: str,
        cookie: str,
        task: TaskState,
        progress: ProgressCallback,
        stop_event: threading.Event,
        pause_event: threading.Event,
    ) -> Path:
        plan.path.parent.mkdir(parents=True, exist_ok=True)
        plan.state_path.parent.mkdir(parents=True, exist_ok=True)
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": referer,
            "Origin": "https://www.bilibili.com",
        }
        if cookie:
            headers["Cookie"] = cookie
        size = plan.size or self.probe_size(plan, headers)
        if not size:
            return self._download_single(plan, headers, progress, stop_event, pause_event)
        task.media_sizes[f"{plan.kind}_bytes"] = int(size)

        chunks = self._load_or_create_chunks(plan, size)
        task.chunks_total += len(chunks)
        completed_bytes = sum(chunk["end"] - chunk["start"] + 1 for chunk in chunks if chunk.get("done"))
        task.chunks_done += sum(1 for chunk in chunks if chunk.get("done"))
        progress(plan.kind, completed_bytes, size, 0)

        with ThreadPoolExecutor(max_workers=self.concurrency) as executor:
            futures = []
            for index, chunk in enumerate(chunks):
                if chunk.get("done"):
                    continue
                futures.append(executor.submit(self._download_chunk, plan, headers, index, chunk, stop_event, pause_event))

            last_bytes = completed_bytes
            last_time = time.time()
            for future in as_completed(futures):
                if stop_event.is_set():
                    raise RuntimeError("任务已取消")
                index, part_bytes = future.result()
                chunks[index]["done"] = True
                chunks[index]["bytes"] = part_bytes
                self._write_state(plan, size, chunks)
                task.chunks_done += 1
                completed_bytes = sum(chunk["end"] - chunk["start"] + 1 for chunk in chunks if chunk.get("done"))
                now = time.time()
                speed = int((completed_bytes - last_bytes) / max(0.001, now - last_time))
                last_bytes, last_time = completed_bytes, now
                progress(plan.kind, completed_bytes, size, speed)

        self._assemble(plan, chunks, size)
        progress(plan.kind, size, size, 0)
        return plan.path

    def _load_or_create_chunks(self, plan: StreamPlan, size: int) -> list[dict[str, int | bool]]:
        chunks: list[dict[str, int | bool]] = []
        total = math.ceil(size / self.chunk_size)
        chunk_dir = self._chunk_dir(plan)
        chunk_dir.mkdir(parents=True, exist_ok=True)
        state = read_json(plan.state_path, {})
        state_compatible = (
            state.get("version") == 2
            and state.get("size") == size
            and state.get("chunk_size") == self.chunk_size
            and state.get("chunk_dir") == chunk_dir.name
        )
        for idx in range(total):
            start = idx * self.chunk_size
            end = min(size - 1, start + self.chunk_size - 1)
            part = chunk_dir / f"{idx:05d}.part"
            done = state_compatible and part.exists() and part.stat().st_size == end - start + 1
            chunks.append({"start": start, "end": end, "done": done, "bytes": part.stat().st_size if part.exists() else 0})
        self._write_state(plan, size, chunks)
        return chunks

    def _download_chunk(
        self,
        plan: StreamPlan,
        headers: dict[str, str],
        index: int,
        chunk: dict[str, int | bool],
        stop_event: threading.Event,
        pause_event: threading.Event,
    ) -> tuple[int, int]:
        chunk_dir = self._chunk_dir(plan)
        part = chunk_dir / f"{index:05d}.part"
        start = int(chunk["start"])
        end = int(chunk["end"])
        urls = [plan.url] + list(plan.backups)
        last_error: Exception | None = None
        for attempt in range(self.retries):
            for url in urls:
                if stop_event.is_set():
                    raise RuntimeError("任务已取消")
                while pause_event.is_set():
                    time.sleep(0.2)
                try:
                    req = urllib.request.Request(url, headers={**headers, "Range": f"bytes={start}-{end}"})
                    with self.open(req) as response:
                        data = response.read()
                    expected = end - start + 1
                    if len(data) != expected:
                        raise RuntimeError(f"分片大小不匹配：{len(data)} != {expected}")
                    part.write_bytes(data)
                    return index, len(data)
                except Exception as exc:
                    last_error = exc
            time.sleep(0.5 * (2**attempt))
        raise RuntimeError(f"{plan.kind} 分片 {index} 下载失败：{last_error}")

    def _assemble(self, plan: StreamPlan, chunks: list[dict[str, int | bool]], size: int) -> None:
        chunk_dir = self._chunk_dir(plan)
        tmp = plan.path.with_suffix(plan.path.suffix + ".tmp")
        with tmp.open("wb") as out:
            for index, chunk in enumerate(chunks):
                part = chunk_dir / f"{index:05d}.part"
                expected = int(chunk["end"]) - int(chunk["start"]) + 1
                actual = part.stat().st_size if part.exists() else 0
                if actual != expected:
                    raise RuntimeError(f"{plan.kind} chunk {index} size mismatch: {actual} != {expected}")
                out.write(part.read_bytes())
        if tmp.stat().st_size != size:
            raise RuntimeError(f"{plan.kind} 合并分片大小不匹配")
        tmp.replace(plan.path)

    def _download_single(
        self,
        plan: StreamPlan,
        headers: dict[str, str],
        progress: ProgressCallback,
        stop_event: threading.Event,
        pause_event: threading.Event,
    ) -> Path:
        urls = [plan.url] + list(plan.backups)
        last_error: Exception | None = None
        for attempt in range(self.retries):
            for url in urls:
                if stop_event.is_set():
                    raise RuntimeError("任务已取消")
                while pause_event.is_set():
                    time.sleep(0.2)
                try:
                    req = urllib.request.Request(url, headers=headers)
                    with self.open(req) as response, plan.path.open("wb") as out:
                        total = int(response.headers.get("Content-Length") or 0)
                        done = 0
                        last_done = 0
                        last_time = time.time()
                        while True:
                            data = response.read(1024 * 512)
                            if not data:
                                break
                            out.write(data)
                            done += len(data)
                            now = time.time()
                            speed = int((done - last_done) / max(0.001, now - last_time))
                            last_done, last_time = done, now
                            progress(plan.kind, done, total or done, speed)
                    progress(plan.kind, done, total or done, 0)
                    return plan.path
                except Exception as exc:
                    last_error = exc
            time.sleep(0.5 * (2**attempt))
        raise RuntimeError(f"{plan.kind} 下载失败：{last_error}")
