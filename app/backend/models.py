from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


LoginStateName = Literal[
    "unknown",
    "logged_out",
    "verifying",
    "logged_in",
    "expired",
    "failed",
    "permission_limited",
]


@dataclass
class LoginState:
    status: LoginStateName = "unknown"
    is_login: bool = False
    login_method: str = "none"
    nickname: str = ""
    uid: str = ""
    avatar_url: str = ""
    vip_label: str = ""
    login_time: str = ""
    cookie_summary: str = ""
    message: str = "尚未验证登录状态"

    def public(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class VideoPage:
    page: int
    part: str
    cid: int
    duration: int


@dataclass
class VideoInfo:
    title: str
    bvid: str
    aid: int | None
    owner: str
    cover: str
    duration: int
    pages: list[VideoPage]
    qualities: list[dict[str, Any]]
    audio_count: int
    subtitle_count: int
    need_login_hint: bool
    source_url: str = ""
    content_type: str = "ugc"
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    def public(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "bvid": self.bvid,
            "aid": self.aid,
            "owner": self.owner,
            "cover": self.cover,
            "duration": self.duration,
            "pages": [page.__dict__ for page in self.pages],
            "qualities": self.qualities,
            "audio_count": self.audio_count,
            "subtitle_count": self.subtitle_count,
            "need_login_hint": self.need_login_hint,
            "source_url": self.source_url,
            "resolved_url": self.source_url,
            "content_type": self.content_type,
            "media_probe": self.raw.get("media_probe") or {},
        }


@dataclass
class TaskEvent:
    kind: str
    stage: str
    message: str
    progress: float = 0
    detail: dict[str, Any] = field(default_factory=dict)
    at: str = ""


@dataclass
class TaskState:
    id: str
    status: str
    title: str
    output_dir: str
    login_method: str
    cookie_is_login: bool
    total_progress: float = 0
    current_stage: str = "等待开始"
    video_progress: float = 0
    audio_progress: float = 0
    subtitle_status: str = "等待"
    merge_status: str = "等待"
    speed_bps: float = 0
    eta_seconds: int | None = None
    chunks_done: int = 0
    chunks_total: int = 0
    retry_count: int = 0
    media_sizes: dict[str, int] = field(default_factory=dict)
    can_resume: bool = True
    can_pause: bool = True
    files: dict[str, str] = field(default_factory=dict)
    error: str = ""
    events: list[TaskEvent] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "title": self.title,
            "output_dir": self.output_dir,
            "login_method": self.login_method,
            "cookie_is_login": self.cookie_is_login,
            "total_progress": self.total_progress,
            "current_stage": self.current_stage,
            "video_progress": self.video_progress,
            "audio_progress": self.audio_progress,
            "subtitle_status": self.subtitle_status,
            "merge_status": self.merge_status,
            "speed_bps": self.speed_bps,
            "eta_seconds": self.eta_seconds,
            "chunks_done": self.chunks_done,
            "chunks_total": self.chunks_total,
            "retry_count": self.retry_count,
            "media_sizes": self.media_sizes,
            "can_resume": self.can_resume,
            "can_pause": self.can_pause,
            "files": self.files,
            "error": self.error,
            "events": [event.__dict__ for event in self.events[-80:]],
        }


@dataclass
class StreamPlan:
    kind: str
    url: str
    backups: list[str]
    path: Path
    state_path: Path
    size: int | None
    codec: str = ""
