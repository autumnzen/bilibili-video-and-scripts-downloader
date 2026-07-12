from __future__ import annotations

import json
import base64
import ctypes
import os
import re
import stat
from pathlib import Path
from typing import Any


COOKIE_KEYS = ("SESSDATA", "bili_jct", "DedeUserID", "sid", "buvid3")
SENSITIVE_PATTERNS = (
    re.compile(r"(?i)(password|sms_code|captcha)\s*[=:]\s*[^\s,;&]+"),
    re.compile(r"(?i)(SESSDATA|bili_jct|DedeUserID|sid|buvid3)=([^;\s]+)"),
)


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _blob(data: bytes) -> tuple[_DataBlob, object]:
    buffer = ctypes.create_string_buffer(data)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


def protect_secret(value: str) -> str:
    if not value:
        return ""
    raw = value.encode("utf-8")
    if os.name != "nt":
        return "plain:" + base64.b64encode(raw).decode("ascii")
    source, source_buffer = _blob(raw)
    output = _DataBlob()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(source), "Bilibili Downloader", None, None, None, 0, ctypes.byref(output)):
        raise ctypes.WinError()
    try:
        encrypted = ctypes.string_at(output.pbData, output.cbData)
        return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)
        del source_buffer


def unprotect_secret(value: str) -> str:
    if not value:
        return ""
    if value.startswith("plain:"):
        return base64.b64decode(value[6:]).decode("utf-8")
    if not value.startswith("dpapi:"):
        raise ValueError("unsupported protected secret format")
    if os.name != "nt":
        raise OSError("DPAPI secrets can only be decrypted by the Windows user who created them")
    encrypted = base64.b64decode(value[6:])
    source, source_buffer = _blob(encrypted)
    output = _DataBlob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(output)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)
        del source_buffer


def redact_sensitive(text: str) -> str:
    value = str(text or "")
    for pattern in SENSITIVE_PATTERNS:
        value = pattern.sub(lambda match: f"{match.group(1)}=***", value)
    return value


def ensure_private_file(path: Path) -> None:
    if os.name != "nt" and path.exists():
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    ensure_private_file(path)


def redact_cookie(cookie: str) -> str:
    if not cookie:
        return ""
    parts: list[str] = []
    for key in COOKIE_KEYS:
        match = re.search(rf"(?:^|;\s*){re.escape(key)}=([^;]+)", cookie)
        if match:
            value = match.group(1)
            shown = value[:4] + "..." + value[-4:] if len(value) > 10 else "***"
            parts.append(f"{key}={shown}")
    return "; ".join(parts) if parts else f"{len(cookie)} chars"


def sanitize_filename(name: str, max_len: int = 110) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "bilibili_video")[:max_len].rstrip(" .")


def assert_no_plain_password(text: str, password: str | None) -> None:
    if password and password in text:
        raise ValueError("plain password leaked into log or payload")
