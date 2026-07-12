from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.backend.bilibili import CookieStore
from app.backend.models import LoginState
from app.backend.safe import protect_secret, redact_sensitive, unprotect_secret
from desktop import runtime


def test_non_frozen_resource_root() -> None:
    assert (runtime.resource_dir() / "app" / "frontend" / "index.html").is_file()


def test_frozen_resource_root() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        old_frozen = getattr(sys, "frozen", None)
        old_meipass = getattr(sys, "_MEIPASS", None)
        try:
            sys.frozen = True
            sys._MEIPASS = tmp
            assert runtime.resource_dir() == Path(tmp).resolve()
        finally:
            if old_frozen is None:
                delattr(sys, "frozen")
            else:
                sys.frozen = old_frozen
            if old_meipass is None:
                delattr(sys, "_MEIPASS")
            else:
                sys._MEIPASS = old_meipass


def test_user_data_and_migration_never_overwrite() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        legacy_data = base / "legacy-data"
        legacy_downloads = base / "legacy-downloads"
        legacy_data.mkdir()
        legacy_downloads.mkdir()
        (legacy_data / "settings.json").write_text("legacy", encoding="utf-8")
        with patch.dict(os.environ, {"LOCALAPPDATA": str(base / "local")}), patch.object(
            runtime, "legacy_locations", return_value={"data": legacy_data, "downloads": legacy_downloads}
        ):
            runtime.ensure_user_directories()
            target = runtime.user_data_dir() / "settings.json"
            target.write_text("current", encoding="utf-8")
            result = runtime.migrate_legacy_data(True)
            assert result["status"] == "complete" and result["skipped"] == 1
            assert target.read_text(encoding="utf-8") == "current"


def test_dpapi_roundtrip_and_cookie_store_has_no_plain_cookie() -> None:
    secret = "SESSDATA=desktop-secret; bili_jct=csrf-secret"
    protected = protect_secret(secret)
    assert secret not in protected
    assert unprotect_secret(protected) == secret
    with tempfile.TemporaryDirectory() as tmp:
        store = CookieStore(Path(tmp) / "cookie.json")
        with patch.object(store, "verify_cookie", return_value=(LoginState(status="logged_in", is_login=True), {}, "direct", ["direct"])):
            store.save_cookie(secret, "manual_cookie")
        raw = store.path.read_text(encoding="utf-8")
        assert secret not in raw and '"cookie_protected"' in raw and '"cookie"' not in raw
        assert store.load_cookie() == secret


def test_sensitive_redaction() -> None:
    text = "password=hunter2; SESSDATA=abc123; sms_code=9988"
    redacted = redact_sensitive(text)
    assert "hunter2" not in redacted and "abc123" not in redacted and "9988" not in redacted


def test_desktop_write_api_rejects_missing_token() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        script = r'''
import json, threading, urllib.error, urllib.request
from app.backend.server import INSTANCE_TOKEN, create_server
server = create_server("127.0.0.1", 0)
thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
url = f"http://127.0.0.1:{server.server_address[1]}/api/settings"
request = urllib.request.Request(url, data=b"{}", headers={"Content-Type":"application/json"}, method="POST")
try:
    urllib.request.urlopen(request, timeout=5)
    raise AssertionError("missing token was accepted")
except urllib.error.HTTPError as exc:
    assert exc.code == 403
request = urllib.request.Request(url, data=b"{}", headers={"Content-Type":"application/json", "X-App-Token":INSTANCE_TOKEN}, method="POST")
assert urllib.request.urlopen(request, timeout=5).status == 200
server.shutdown(); server.server_close()
'''
        env = {**os.environ, "BILI_DESKTOP": "1", "LOCALAPPDATA": tmp}
        result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
