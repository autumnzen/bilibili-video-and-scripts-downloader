from __future__ import annotations

import os
from pathlib import Path


def _nearest_existing_parent(path: Path) -> Path:
    current = path
    while current != current.parent and not current.exists():
        current = current.parent
    return current


def validate_output_directory(raw_path: str) -> dict[str, object]:
    """Validate a user-supplied output root without creating anything."""
    value = str(raw_path or "").strip()
    if not value:
        return {"status": "invalid", "valid": False, "message": "请输入输出目录", "path": "", "can_create": False}
    try:
        path = Path(value).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError) as exc:
        return {"status": "invalid", "valid": False, "message": f"目录路径格式无效：{exc}", "path": value, "can_create": False}
    if path.exists():
        if not path.is_dir():
            return {"status": "invalid", "valid": False, "message": "该路径指向文件，请选择文件夹", "path": str(path), "can_create": False}
        if not os.access(path, os.W_OK):
            return {"status": "not_writable", "valid": False, "message": "当前目录不可写，请选择其他文件夹", "path": str(path), "can_create": False}
        return {"status": "valid", "valid": True, "message": "目录有效", "path": str(path), "can_create": False}
    parent = _nearest_existing_parent(path.parent)
    if not parent.exists() or not parent.is_dir():
        return {"status": "invalid", "valid": False, "message": "无法定位可用的父目录", "path": str(path), "can_create": False}
    if not os.access(parent, os.W_OK):
        return {"status": "not_writable", "valid": False, "message": "父目录不可写，无法创建该文件夹", "path": str(path), "can_create": False}
    return {"status": "missing", "valid": False, "message": "目录不存在，可确认后创建", "path": str(path), "can_create": True}


def create_output_directory(raw_path: str) -> dict[str, object]:
    """Create only a directory the user has explicitly approved in the UI."""
    result = validate_output_directory(raw_path)
    if result["status"] == "valid":
        return result
    if not result.get("can_create"):
        return result
    try:
        Path(str(result["path"])).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {**result, "status": "invalid", "message": f"创建文件夹失败：{exc}", "can_create": False}
    verified = validate_output_directory(str(result["path"]))
    if verified.get("valid"):
        return {**verified, "message": "文件夹已创建，可以开始下载"}
    return verified
