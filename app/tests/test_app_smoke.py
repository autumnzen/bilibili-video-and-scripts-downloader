from __future__ import annotations

import importlib
import http.cookiejar
import json
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.backend.bilibili import (  # noqa: E402
    BilibiliClient,
    BilibiliError,
    CookieStore,
    LoginProvider,
    QrSession,
    extract_assigned_json,
    normalize_image_url,
)
from app.backend.downloader import RangeDownloader, detect_ffmpeg, run_ffmpeg_merge  # noqa: E402
from app.backend.events import EventBus  # noqa: E402
from app.backend.models import LoginState, StreamPlan, TaskState  # noqa: E402
from app.backend.models import VideoInfo, VideoPage  # noqa: E402
from app.backend.output_dirs import create_output_directory, validate_output_directory  # noqa: E402
from app.backend.tasks import TaskManager  # noqa: E402
from app.backend.ytdlp import YtDlpEngine, detect_ytdlp  # noqa: E402
from app.backend.server import open_task_target, resolve_task_open_path  # noqa: E402


class RangeHandler(BaseHTTPRequestHandler):
    data = b"0123456789abcdef" * 1024 * 64

    def do_GET(self):
        range_header = self.headers.get("Range", "")
        if range_header.startswith("bytes="):
            start_s, end_s = range_header.removeprefix("bytes=").split("-", 1)
            start = int(start_s)
            end = int(end_s) if end_s else len(self.data) - 1
            body = self.data[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(self.data)}")
        else:
            body = self.data
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class JsonHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"ok": True, "path": self.path}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def test_web_state_parser_and_image_urls_are_resilient():
    html = '<script>window.__INITIAL_STATE__={"videoData":{"title":"brace } in string","pages":[{"cid":1}]}};</script>'
    state = extract_assigned_json(html, "window.__INITIAL_STATE__")
    assert state and state["videoData"]["pages"][0]["cid"] == 1
    assert normalize_image_url("//i0.hdslb.com/a.jpg") == "https://i0.hdslb.com/a.jpg"
    assert normalize_image_url("http://i0.hdslb.com/a.jpg") == "https://i0.hdslb.com/a.jpg"


def test_ugc_metadata_falls_back_to_web_state_when_api_is_rejected():
    client = BilibiliClient(proxies={})
    client.get_json = lambda *_args, **_kwargs: (_ for _ in ()).throw(BilibiliError("HTTP 412"))
    client.web_initial_state = lambda _url: {
        "videoData": {
            "bvid": "BV1xx411c7mD",
            "aid": 1,
            "title": "网页回退",
            "pages": [{"page": 1, "part": "P1", "cid": 2, "duration": 3}],
        }
    }
    view = client.video_view("BV1xx411c7mD")
    assert view["title"] == "网页回退" and view["pages"][0]["cid"] == 2


def test_pgc_metadata_falls_back_to_web_state_when_api_is_rejected():
    client = BilibiliClient(proxies={})
    client.get_json = lambda *_args, **_kwargs: (_ for _ in ()).throw(BilibiliError("HTTP 412"))
    client.web_initial_state = lambda _url: {
        "mediaInfo": {"title": "番剧回退"},
        "epList": [{"id": 9, "cid": 8, "title": "1"}],
    }
    view = client.pgc_season_info("ep", "9")
    assert view["title"] == "番剧回退" and view["episodes"][0]["cid"] == 8


def test_password_login_never_succeeds_with_plain_password():
    with tempfile.TemporaryDirectory() as tmp:
        provider = LoginProvider(CookieStore(Path(tmp) / "cookies.json"))
        result = provider.password_login("user", "secret-password")
        assert result["status"] == "requires_verification"
        assert "secret-password" not in json.dumps(result, ensure_ascii=False)


def test_output_directory_requires_explicit_creation_and_rejects_file_paths():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        missing = root / "chosen" / "output"
        checked = validate_output_directory(str(missing))
        assert checked["status"] == "missing" and checked["can_create"] is True
        assert not missing.exists(), "validation must never create a directory"

        created = create_output_directory(str(missing))
        assert created["valid"] is True and missing.is_dir()

        file_path = root / "not-a-directory.txt"
        file_path.write_text("x", encoding="utf-8")
        invalid = validate_output_directory(str(file_path))
        assert invalid["valid"] is False and invalid["status"] == "invalid"


def test_task_submission_rejects_unconfirmed_missing_output_directory():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        missing = root / "must-not-be-created"
        manager = TaskManager(CookieStore(root / "cookies.json"), EventBus())
        try:
            manager.create_download_task({"url": "https://www.bilibili.com/video/BV1xx411c7mD", "settings": {"output_dir": str(missing)}})
        except ValueError as exc:
            assert "目录不存在" in str(exc)
        else:
            raise AssertionError("missing output directory must block task submission")
        assert not missing.exists()


def test_invalid_manual_cookie_does_not_overwrite_saved_login():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cookies.json"
        path.write_text(json.dumps({"cookie": "SESSDATA=existing", "method": "qr"}), encoding="utf-8")
        store = CookieStore(path)
        provider = LoginProvider(store)
        original_nav = BilibiliClient.nav
        BilibiliClient.nav = lambda _client: LoginState(status="logged_out", is_login=False, message="账号未登录")
        try:
            state = provider.manual_cookie("SESSDATA=invalid")
        finally:
            BilibiliClient.nav = original_nav
        assert state.is_login is False
        assert json.loads(path.read_text(encoding="utf-8"))["cookie"] == "SESSDATA=existing"


def test_bilibili_get_text_uses_urlopen_without_cookie_jar():
    server = ThreadingHTTPServer(("127.0.0.1", 0), JsonHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = BilibiliClient(timeout=5)
        text, final_url = client.get_text(f"http://127.0.0.1:{server.server_port}/probe")
        assert json.loads(text) == {"ok": True, "path": "/probe"}
        assert final_url.endswith("/probe")
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_bilibili_get_text_retries_transient_url_error():
    client = BilibiliClient(timeout=1, retries=2)
    original = client.open_request
    attempts = 0

    def flaky_open(request, cookie_jar=None):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise urllib.error.URLError(ConnectionRefusedError(10061, "connection refused"))
        return original(request, cookie_jar)

    server = ThreadingHTTPServer(("127.0.0.1", 0), JsonHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client.open_request = flaky_open
    try:
        text, _ = client.get_text(f"http://127.0.0.1:{server.server_port}/retry")
        assert json.loads(text)["path"] == "/retry"
        assert attempts == 3
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_nav_minus_101_means_reachable_but_logged_out():
    client = BilibiliClient()
    original = client.get_json
    client.get_json = lambda *_args, **_kwargs: {"code": -101, "message": "账号未登录", "data": {}}
    try:
        state = client.nav()
    finally:
        client.get_json = original
    assert state.status == "logged_out"
    assert state.is_login is False
    assert state.message == "账号未登录"


def test_nav_maps_bilibili_profile_avatar():
    client = BilibiliClient()
    original = client.get_json
    client.get_json = lambda *_args, **_kwargs: {
        "code": 0,
        "data": {
            "isLogin": True,
            "uname": "autumnzen",
            "mid": 172821868,
            "face": "https://i0.hdslb.com/bfs/face/example.jpg",
            "vip_label": {"text": "年度大会员"},
        },
    }
    try:
        state = client.nav()
    finally:
        client.get_json = original
    assert state.is_login is True
    assert state.avatar_url == "https://i0.hdslb.com/bfs/face/example.jpg"
    assert state.public()["avatar_url"] == state.avatar_url


def test_nav_backfills_avatar_from_account_profile():
    client = BilibiliClient()
    original = client.get_json

    def fake_get_json(url, *_args, **_kwargs):
        if url.endswith("/x/web-interface/nav"):
            return {"code": 0, "data": {"isLogin": True, "uname": "tester", "mid": 42}}
        if url.endswith("/x/space/myinfo"):
            return {"code": 0, "data": {"face": "https://i1.hdslb.com/bfs/face/fallback.jpg"}}
        raise AssertionError(url)

    client.get_json = fake_get_json
    try:
        state = client.nav()
    finally:
        client.get_json = original
    assert state.avatar_url == "https://i1.hdslb.com/bfs/face/fallback.jpg"


def test_qr_preflight_accepts_minus_101_and_generates_official_qr():
    with tempfile.TemporaryDirectory() as tmp:
        provider = LoginProvider(CookieStore(Path(tmp) / "cookies.json"))
        original_get_json = BilibiliClient.get_json

        def fake_get_json(_client, url, **_kwargs):
            if url.endswith("/x/web-interface/nav"):
                return {"code": -101, "message": "账号未登录", "data": {}}
            parsed = urllib.parse.urlparse(url)
            if parsed.path.endswith("/x/passport-login/web/qrcode/generate"):
                assert urllib.parse.parse_qs(parsed.query)["source"] == ["main-fe-header"]
                return {
                    "code": 0,
                    "data": {
                        "qrcode_key": "official-key",
                        "url": "https://account.bilibili.com/h5/account-h5/auth/scan-web?qrcode_key=official-key",
                    },
                }
            raise AssertionError(url)

        BilibiliClient.get_json = fake_get_json
        try:
            result = provider.start_qr("direct")
        finally:
            BilibiliClient.get_json = original_get_json
        assert result["status"] == "waiting_scan"
        assert result["network_preflight"] == "ok"
        assert result["source"] == "bilibili-official"
        assert result["url"].startswith("https://account.bilibili.com/")


def test_qr_success_code_zero_is_not_treated_as_failure():
    class FakeStore:
        def __init__(self):
            self.save_calls = 0

        def save_cookie(self, cookie: str, method: str, proxies=None, network_label="") -> LoginState:
            self.save_calls += 1
            assert "SESSDATA=session" in cookie
            assert proxies == {}
            assert network_label == "直连"
            return LoginState(status="logged_in", is_login=True, login_method=method, nickname="tester")

    jar = http.cookiejar.CookieJar()
    store = FakeStore()
    provider = LoginProvider(store)
    provider.qr_sessions["key"] = QrSession("key", "https://example.test", 9999999999, jar, {}, "直连")
    original = BilibiliClient.get_json
    BilibiliClient.get_json = lambda *_args, **_kwargs: {
        "code": 0,
        "data": {
            "code": 0,
            "message": "",
            "url": "https://www.bilibili.com/?SESSDATA=session&bili_jct=csrf&DedeUserID=123",
            "refresh_token": "refresh",
        },
    }
    try:
        result = provider.poll_qr("key")
        repeated = provider.poll_qr("key")
    finally:
        BilibiliClient.get_json = original
    assert result["status"] == "success"
    assert result["login"]["is_login"] is True
    assert repeated == result
    assert store.save_calls == 1


def test_cookie_store_reuses_qr_network_for_validation():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cookies.json"
        store = CookieStore(path)
        proxies = {"https": "http://127.0.0.1:7890"}
        seen = []
        original = BilibiliClient.nav

        def fake_nav(client):
            seen.append(client.proxies)
            return LoginState(status="logged_in", is_login=True, nickname="tester", uid="1", message="登录态有效")

        BilibiliClient.nav = fake_nav
        try:
            saved = store.save_cookie("SESSDATA=session", "qr", proxies, "测试代理")
            loaded = store.load_state()
        finally:
            BilibiliClient.nav = original
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert saved.is_login and loaded.is_login
        assert seen == [proxies, proxies]
        assert payload["network"] == "测试代理"
        assert payload["last_state"]["is_login"] is True


def test_cookie_validation_falls_back_from_stale_proxy_to_direct():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cookies.json"
        store = CookieStore(path)
        stale_proxy = {"https": "http://127.0.0.1:7890"}
        original_nav = BilibiliClient.nav
        original_getproxies = urllib.request.getproxies

        def route_aware_nav(client):
            if client.proxies:
                return LoginState(status="failed", message="代理 TLS 握手超时")
            return LoginState(status="logged_in", is_login=True, nickname="fallback", message="登录态有效")

        BilibiliClient.nav = route_aware_nav
        urllib.request.getproxies = lambda: {}
        try:
            state = store.save_cookie("SESSDATA=session", "qr", stale_proxy, "旧代理")
        finally:
            BilibiliClient.nav = original_nav
            urllib.request.getproxies = original_getproxies
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert state.is_login is True
        assert payload["proxies"] == {}
        assert payload["verification_routes"] == ["旧代理", "当前系统直连"]


def test_cookie_storage_checkpoint_does_not_repeat_network_error():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cookies.json"
        path.write_text(
            json.dumps(
                {
                    "cookie": "SESSDATA=session",
                    "method": "qr",
                    "saved_at": "2026-07-07 23:00:00",
                    "last_state": {"status": "failed", "is_login": False, "message": "TLS handshake timed out"},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        info = CookieStore(path).storage_info()
        assert info["has_cookie"] is True
        assert info["verified"] is False
        assert "handshake" not in info["message"]
        assert "已保存" in info["message"]


def test_saved_login_route_is_passed_to_ytdlp():
    with tempfile.TemporaryDirectory() as tmp:
        cookie_path = Path(tmp) / "cookies.json"
        proxy_url = "http://127.0.0.1:7890"
        cookie_path.write_text(
            json.dumps({"cookie": "SESSDATA=session", "network": "测试代理", "proxies": {"https": proxy_url}}),
            encoding="utf-8",
        )
        store = CookieStore(cookie_path)
        assert store.ytdlp_proxy() == proxy_url
        engine = YtDlpEngine("", store.ytdlp_proxy())
        captured = []
        original_run = subprocess.run

        class Result:
            returncode = 0
            stdout = json.dumps({"id": "BV1test", "title": "demo", "formats": []})
            stderr = ""

        def fake_run(command, **_kwargs):
            captured.append(command)
            return Result()

        subprocess.run = fake_run
        try:
            engine.probe("https://www.bilibili.com/video/BV1test", Path(tmp) / "probe")
        finally:
            subprocess.run = original_run
        assert captured
        proxy_index = captured[0].index("--proxy")
        assert captured[0][proxy_index + 1] == proxy_url


def test_qr_cookie_without_valid_nav_is_not_reported_as_logged_in():
    class UnverifiedStore:
        def save_cookie(self, *_args, **_kwargs):
            return LoginState(status="failed", is_login=False, message="登录态验证网络失败")

    jar = http.cookiejar.CookieJar()
    jar.set_cookie(http.cookiejar.Cookie(0, "SESSDATA", "session", None, False, ".bilibili.com", True, True, "/", True, False, None, True, None, None, {}, False))
    provider = LoginProvider(UnverifiedStore())
    provider.qr_sessions["unverified"] = QrSession("unverified", "https://example.test", 9999999999, jar, {}, "直连")
    original = BilibiliClient.get_json
    BilibiliClient.get_json = lambda *_args, **_kwargs: {"code": 0, "data": {"code": 0, "message": ""}}
    try:
        result = provider.poll_qr("unverified")
    finally:
        BilibiliClient.get_json = original
    assert result["status"] == "success_unverified"
    assert result["login"]["is_login"] is False
    assert "验证未通过" in result["message"]


def test_qr_session_keeps_the_selected_proxy_route():
    class FakeStore:
        pass

    provider = LoginProvider(FakeStore())
    original = BilibiliClient.get_json
    original_nav = BilibiliClient.nav

    def fake_get_json(client, url, **_kwargs):
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        if parsed.path.endswith("/generate"):
            assert params["source"] == ["main-fe-header"]
            return {"code": 0, "data": {"qrcode_key": "route-key", "url": "https://account.bilibili.com/qr"}}
        assert params["source"] == ["main-fe-header"]
        assert params["qrcode_key"] == ["route-key"]
        assert client.proxies == {
            "http": "http://127.0.0.1:7890",
            "https": "http://127.0.0.1:7890",
        }
        return {"code": 0, "data": {"code": 86101, "message": "未扫码"}}

    BilibiliClient.get_json = fake_get_json
    BilibiliClient.nav = lambda _client: LoginState(status="logged_out", is_login=False, message="未登录")
    try:
        started = provider.start_qr("proxy", "http://127.0.0.1:7890")
        polled = provider.poll_qr("route-key")
    finally:
        BilibiliClient.get_json = original
        BilibiliClient.nav = original_nav
    assert started["network"] == "自定义代理 127.0.0.1:7890"
    assert polled["status"] == "waiting_scan"
    assert polled["network"] == started["network"]
    try:
        provider.resolve_proxies("proxy", "http://user:secret@127.0.0.1:7890")
    except Exception as exc:
        assert "账号密码" in str(exc)
    else:
        raise AssertionError("credential-bearing proxy URLs must be rejected")


def test_browser_cookie_filter_keeps_only_bilibili():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cookies.txt"
        path.write_text(
            "# Netscape HTTP Cookie File\n"
            ".bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\tabc\n"
            ".example.com\tTRUE\t/\tTRUE\t0\tsecret\tshould-not-import\n",
            encoding="utf-8",
        )
        value = LoginProvider._bilibili_cookie_from_netscape(path)
        assert value == "SESSDATA=abc"
    assert "should-not-import" not in value


def test_qr_start_requires_both_login_hosts_to_be_reachable():
    with tempfile.TemporaryDirectory() as tmp:
        provider = LoginProvider(CookieStore(Path(tmp) / "cookies.json"))
        original_nav = BilibiliClient.nav
        original_get_json = BilibiliClient.get_json
        BilibiliClient.nav = lambda _client: LoginState(status="failed", message="TLS handshake timed out")
        BilibiliClient.get_json = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("QR generation must not run"))
        try:
            try:
                provider.start_qr("direct")
            except Exception as exc:
                assert "登录网络预检失败" in str(exc)
                assert "api.bilibili.com" in str(exc)
            else:
                raise AssertionError("unreachable login API must stop QR generation")
        finally:
            BilibiliClient.nav = original_nav
            BilibiliClient.get_json = original_get_json


def test_ytdlp_transcript_generation():
    with tempfile.TemporaryDirectory() as tmp:
        subtitles = Path(tmp)
        (subtitles / "demo.zh-CN.srt").write_text(
            "1\n00:00:00,000 --> 00:00:01,200\n第一句\n\n2\n00:00:01,200 --> 00:00:03,000\n第二句\n",
            encoding="utf-8",
        )
        outputs = YtDlpEngine.generate_transcript(subtitles, "演示视频")
        assert Path(outputs["transcript_txt"]).read_text(encoding="utf-8") == "第一句\n第二句\n"
        assert "`00:00:00.000` 第一句" in Path(outputs["transcript_md"]).read_text(encoding="utf-8")


def test_ytdlp_is_bundled_and_verified():
    info = detect_ytdlp()
    assert info["available"] is True
    assert info["version"] == "2026.06.09"


def test_range_downloader_writes_expected_file():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plan = StreamPlan(
                kind="video",
                url=f"http://127.0.0.1:{server.server_port}/file",
                backups=[],
                path=tmp_path / "video.m4s",
                state_path=tmp_path / "state" / "video.json",
                size=len(RangeHandler.data),
            )
            task = TaskState(
                id="t",
                status="running",
                title="demo",
                output_dir=str(tmp_path),
                login_method="none",
                cookie_is_login=False,
            )
            downloader = RangeDownloader(concurrency=3, chunk_size=128 * 1024, retries=2)
            downloader.download(plan, "http://127.0.0.1", "", task, lambda *_: None, threading.Event(), threading.Event())
            assert plan.path.read_bytes() == RangeHandler.data
            assert plan.state_path.exists()
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_range_downloader_isolates_equal_sized_streams_by_state_file():
    original_data = RangeHandler.data
    server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloader = RangeDownloader(concurrency=2, chunk_size=128 * 1024, retries=2)

            def download(name: str, payload: bytes) -> tuple[StreamPlan, bytes]:
                RangeHandler.data = payload
                plan = StreamPlan(
                    kind="video",
                    url=f"http://127.0.0.1:{server.server_port}/file",
                    backups=[],
                    path=root / "raw" / f"{name}.m4s",
                    state_path=root / "state" / f"{name}_video.json",
                    size=len(payload),
                )
                task = TaskState(name, "running", name, str(root), "none", False)
                downloader.download(plan, "http://127.0.0.1", "", task, lambda *_: None, threading.Event(), threading.Event())
                return plan, plan.path.read_bytes()

            first = b"A" * len(original_data)
            second = b"B" * len(original_data)
            first_plan, first_output = download("P1_first", first)
            second_plan, second_output = download("P2_second", second)

            assert first_output == first
            assert second_output == second
            assert downloader._chunk_dir(first_plan) != downloader._chunk_dir(second_plan)
            assert downloader._chunk_dir(first_plan).name == "P1_first_video"
            assert downloader._chunk_dir(second_plan).name == "P2_second_video"
    finally:
        RangeHandler.data = original_data
        server.shutdown()
        thread.join(timeout=5)


def test_range_downloader_does_not_trust_legacy_shared_chunk_state():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = root / "state" / "P1_demo_video.json"
        legacy_chunk = root / "state" / "chunks" / "video" / "00000.part"
        legacy_chunk.parent.mkdir(parents=True)
        legacy_chunk.write_bytes(b"x" * (512 * 1024))
        state.write_text(
            json.dumps({"size": 512 * 1024, "chunks": [{"start": 0, "end": 512 * 1024 - 1, "done": True, "bytes": 512 * 1024}]}),
            encoding="utf-8",
        )
        plan = StreamPlan("video", "https://example.invalid/video", [], root / "raw" / "video.m4s", state, 512 * 1024)
        downloader = RangeDownloader(chunk_size=512 * 1024)

        chunks = downloader._load_or_create_chunks(plan, 512 * 1024)

        assert chunks[0]["done"] is False
        assert downloader._chunk_dir(plan) == root / "state" / "chunks" / "P1_demo_video"
        saved = json.loads(state.read_text(encoding="utf-8"))
        assert saved["version"] == 2 and saved["chunk_dir"] == "P1_demo_video"


def test_result_actions_only_open_registered_task_outputs():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        video = root / "output" / "demo.mp4"
        transcript = root / "subtitles" / "transcript.md"
        log = root / "logs" / "download.log"
        for path in (video, transcript, log):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test", encoding="utf-8")
        task = TaskState(
            id="open-test",
            status="done",
            title="demo",
            output_dir=str(root),
            login_method="none",
            cookie_is_login=False,
            files={"video": str(video), "transcript_md": str(transcript), "log": str(log)},
        )
        opened = []
        assert resolve_task_open_path(task, "folder") == root
        assert resolve_task_open_path(task, "video") == video
        assert resolve_task_open_path(task, "transcript") == transcript
        assert open_task_target(task, "log", opened.append)["status"] == "success"
        assert opened == [log]

        outside = root.parent / "outside.mp4"
        outside.write_text("outside", encoding="utf-8")
        task.files["video"] = str(outside)
        try:
            resolve_task_open_path(task, "video")
        except PermissionError:
            pass
        else:
            raise AssertionError("local open must reject files outside the task output directory")


def test_http_open_task_endpoint_uses_whitelisted_path():
    server_module = importlib.import_module("app.backend.server")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        task = TaskState(
            id="http-open-test",
            status="done",
            title="demo",
            output_dir=str(root),
            login_method="none",
            cookie_is_login=False,
        )
        opened = []
        original_opener = server_module.open_local_path
        server_module.open_local_path = opened.append
        server_module.TASKS.tasks[task.id] = task
        server = server_module.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), server_module.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}/api/task/open",
                data=json.dumps({"task_id": task.id, "target": "folder"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            payload = json.loads(urllib.request.urlopen(request, timeout=5).read().decode("utf-8"))
            assert payload["status"] == "success"
            assert opened == [root]
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server_module.TASKS.tasks.pop(task.id, None)
            server_module.open_local_path = original_opener


def test_bilibili_api_download_fallback_writes_media():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = TaskManager(CookieStore(root / "cookies.json"), EventBus())
            dirs = manager._make_dirs(root / "video")
            video = VideoInfo(
                title="fallback",
                bvid="BV1fallback",
                aid=1,
                owner="tester",
                cover="",
                duration=1,
                pages=[VideoPage(page=1, part="P1", cid=2, duration=1)],
                qualities=[{"quality": 80, "description": "1080P"}],
                audio_count=0,
                subtitle_count=0,
                need_login_hint=False,
                raw={},
            )

            class FakeClient:
                cookie = ""
                proxies = {}

                def parse_video(self, _url):
                    return video

                def playurl_info(self, *_args, **_kwargs):
                    return {
                        "durl": [
                            {
                                "url": f"http://127.0.0.1:{server.server_port}/media",
                                "size": len(RangeHandler.data),
                            }
                        ]
                    }

            task = TaskState("fallback", "running", "fallback", str(root), "none", False)
            outputs = manager._download_via_bilibili_api(
                FakeClient(),
                "BV1fallback",
                dirs,
                {"concurrency": 2, "chunk_size": 128 * 1024, "download_subtitle": False, "generate_transcript": False},
                "best",
                [1],
                task,
                threading.Event(),
                threading.Event(),
            )
            assert len(outputs) == 1
            assert outputs[0].read_bytes() == RangeHandler.data
            assert task.media_sizes["video_bytes"] == len(RangeHandler.data)
            assert task.chunks_done == task.chunks_total and task.chunks_total > 0
            assert any("正在下载视频流" in event.stage for event in task.events)
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_bilibili_api_parses_pgc_episode_metadata():
    client = BilibiliClient()
    original_resolve = BilibiliClient.resolve_url
    original_get_json = BilibiliClient.get_json

    def fake_resolve(_client, _raw):
        return "https://www.bilibili.com/bangumi/play/ep289217"

    def fake_get_json(_client, url, **_kwargs):
        if "pgc/view/web/season" in url:
            assert "ep_id=289217" in url
            return {
                "code": 0,
                "result": {
                    "title": "盗梦空间",
                    "cover": "https://i0.hdslb.com/bfs/bangumi/cover.jpg",
                    "up_info": {"uname": "电影"},
                    "episodes": [
                        {
                            "id": 289217,
                            "aid": 285026,
                            "cid": 482721,
                            "bvid": "",
                            "title": "正片",
                            "long_title": "正片",
                            "duration": 8880000,
                            "cover": "https://i0.hdslb.com/bfs/bangumi/ep.jpg",
                        }
                    ],
                },
            }
        if "pgc/player/web/playurl" in url:
            assert "ep_id=289217" in url
            assert "avid=285026" in url
            return {
                "code": 0,
                "result": {
                    "accept_quality": [80, 64],
                    "accept_description": ["1080P", "720P"],
                    "dash": {"audio": [{"id": 30280}]},
                },
            }
        raise AssertionError(url)

    BilibiliClient.resolve_url = fake_resolve
    BilibiliClient.get_json = fake_get_json
    try:
        video = client.parse_video("https://b23.tv/ep289217")
    finally:
        BilibiliClient.resolve_url = original_resolve
        BilibiliClient.get_json = original_get_json

    assert video.content_type == "pgc"
    assert video.title == "盗梦空间"
    assert video.bvid == "EP289217"
    assert video.duration == 8880
    assert video.source_url.endswith("/ep289217")
    assert video.raw["episodes_by_page"]["1"]["ep_id"] == 289217


def test_bilibili_api_download_fallback_uses_pgc_playurl_for_episode():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = TaskManager(CookieStore(root / "cookies.json"), EventBus())
            dirs = manager._make_dirs(root / "pgc")
            video = VideoInfo(
                title="盗梦空间",
                bvid="EP289217",
                aid=285026,
                owner="电影",
                cover="",
                duration=8880,
                pages=[VideoPage(page=1, part="正片", cid=482721, duration=8880)],
                qualities=[{"quality": 80, "description": "1080P"}],
                audio_count=0,
                subtitle_count=0,
                need_login_hint=True,
                source_url="https://www.bilibili.com/bangumi/play/ep289217",
                content_type="pgc",
                raw={
                    "content_type": "pgc",
                    "resolved_url": "https://www.bilibili.com/bangumi/play/ep289217",
                    "episodes_by_page": {
                        "1": {
                            "ep_id": 289217,
                            "aid": 285026,
                            "cid": 482721,
                            "referer": "https://www.bilibili.com/bangumi/play/ep289217",
                        }
                    },
                },
            )
            calls = []

            class FakeClient:
                cookie = ""
                proxies = {}

                def parse_video(self, _url):
                    return video

                def pgc_playurl_info(self, aid, cid, ep_id, qn, referer, bvid=None):
                    calls.append((aid, cid, ep_id, qn, referer, bvid))
                    return {
                        "durl": [
                            {
                                "url": f"http://127.0.0.1:{server.server_port}/pgc-media",
                                "size": len(RangeHandler.data),
                            }
                        ]
                    }

            task = TaskState("pgc", "running", "盗梦空间", str(root), "none", False)
            outputs = manager._download_via_bilibili_api(
                FakeClient(),
                "https://www.bilibili.com/bangumi/play/ep289217",
                dirs,
                {"concurrency": 2, "chunk_size": 128 * 1024, "download_subtitle": False, "generate_transcript": False},
                "best",
                [1],
                task,
                threading.Event(),
                threading.Event(),
            )
            assert calls == [(285026, 482721, 289217, 127, "https://www.bilibili.com/bangumi/play/ep289217", "EP289217")]
            assert len(outputs) == 1
            assert outputs[0].read_bytes() == RangeHandler.data
            assert task.media_sizes["video_bytes"] == len(RangeHandler.data)
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_server_parse_pgc_skips_ytdlp_bangumi_412():
    server_module = importlib.import_module("app.backend.server")
    original_probe = YtDlpEngine.probe
    original_parse = BilibiliClient.parse_video
    original_load_cookie = server_module.COOKIE_STORE.load_cookie
    original_http_proxies = server_module.COOKIE_STORE.http_proxies
    original_ytdlp_proxy = server_module.COOKIE_STORE.ytdlp_proxy
    calls = {"api": 0, "ytdlp": 0}

    def fail_probe(self, url, work_dir=None):
        calls["ytdlp"] += 1
        raise AssertionError("yt-dlp must not probe PGC links")

    def fake_parse(self, url):
        calls["api"] += 1
        return VideoInfo(
            title="盗梦空间",
            bvid="EP289217",
            aid=285026,
            owner="电影",
            cover="",
            duration=8880,
            pages=[VideoPage(page=1, part="正片", cid=482721, duration=8880)],
            qualities=[{"quality": 80, "description": "1080P"}],
            audio_count=1,
            subtitle_count=0,
            need_login_hint=True,
            source_url=url,
            content_type="pgc",
            raw={"media_probe": {"video_bytes": 123456789}},
        )

    YtDlpEngine.probe = fail_probe
    BilibiliClient.parse_video = fake_parse
    server_module.COOKIE_STORE.load_cookie = lambda: ""
    server_module.COOKIE_STORE.http_proxies = lambda: {}
    server_module.COOKIE_STORE.ytdlp_proxy = lambda: None
    try:
        result = server_module.Handler.parse_video(None, "https://www.bilibili.com/bangumi/play/ep289217")
        assert result["content_type"] == "pgc"
        assert result["media_probe"]["video_bytes"] == 123456789
        assert calls == {"api": 1, "ytdlp": 0}
    finally:
        YtDlpEngine.probe = original_probe
        BilibiliClient.parse_video = original_parse
        server_module.COOKIE_STORE.load_cookie = original_load_cookie
        server_module.COOKIE_STORE.http_proxies = original_http_proxies
        server_module.COOKIE_STORE.ytdlp_proxy = original_ytdlp_proxy


def test_download_task_uses_native_range_without_ytdlp_probe_or_download():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manager = TaskManager(CookieStore(root / "cookies.json"), EventBus())
        task = TaskState("native-task", "queued", "等待解析", str(root), "none", False)
        calls = {"api_parse": 0, "native_download": 0, "ytdlp_probe": 0, "ytdlp_download": 0}
        original_parse = BilibiliClient.parse_video
        original_download_native = TaskManager._download_via_bilibili_api
        original_probe = YtDlpEngine.probe
        original_download = YtDlpEngine.download

        def fake_parse(self, url):
            calls["api_parse"] += 1
            return VideoInfo(
                title="native",
                bvid="BV1native",
                aid=1,
                owner="tester",
                cover="",
                duration=1,
                pages=[VideoPage(page=1, part="P1", cid=2, duration=1)],
                qualities=[{"quality": 80, "description": "1080P"}],
                audio_count=1,
                subtitle_count=0,
                need_login_hint=False,
                source_url=url,
                raw={"media_probe": {"media_bytes": 4096}},
            )

        def fake_native_download(self, client, raw_url, dirs, settings, quality, pages, task_state, stop_event, pause_event, video=None):
            calls["native_download"] += 1
            assert video is not None
            output = dirs["output"] / "native.mp4"
            output.write_bytes(b"native-media")
            task_state.speed_bps = 2048
            task_state.eta_seconds = 0
            task_state.chunks_done = 1
            task_state.chunks_total = 1
            return [output]

        def fail_probe(self, *_args, **_kwargs):
            calls["ytdlp_probe"] += 1
            raise AssertionError("yt-dlp probe must not be used for B站 downloads")

        def fail_download(self, *_args, **_kwargs):
            calls["ytdlp_download"] += 1
            raise AssertionError("yt-dlp download must not be used for B站 downloads")

        BilibiliClient.parse_video = fake_parse
        TaskManager._download_via_bilibili_api = fake_native_download
        YtDlpEngine.probe = fail_probe
        YtDlpEngine.download = fail_download
        try:
            manager._run(
                task,
                {"url": "https://www.bilibili.com/video/BV1native", "settings": {"output_dir": str(root), "download_subtitle": False, "generate_transcript": False}},
                threading.Event(),
                threading.Event(),
            )
        finally:
            BilibiliClient.parse_video = original_parse
            TaskManager._download_via_bilibili_api = original_download_native
            YtDlpEngine.probe = original_probe
            YtDlpEngine.download = original_download

        assert task.status == "done"
        assert calls == {"api_parse": 1, "native_download": 1, "ytdlp_probe": 0, "ytdlp_download": 0}
        assert task.speed_bps == 2048
        assert task.eta_seconds == 0
        assert task.chunks_done == 1 and task.chunks_total == 1


def test_frontend_progress_summary_uses_a_full_width_stage_and_two_secondary_cells():
    html = (ROOT / "app" / "frontend" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "app" / "frontend" / "styles.css").read_text(encoding="utf-8")

    for class_name in ("progress-phase", "progress-subtitle", "progress-merge"):
        assert f'class="{class_name}"' in html
    assert 'grid-template-areas: "phase phase" "subtitle merge"' in css
    assert "-webkit-line-clamp: 2" in css
    assert "overflow-wrap: anywhere" in css


def test_pgc_playurl_quality_falls_back_to_available_stream():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manager = TaskManager(CookieStore(root / "cookies.json"), EventBus())
        task = TaskState("pgc-fallback", "running", "pgc", str(root), "none", False)
        calls = []

        class FakeClient:
            def pgc_playurl_info(self, aid, cid, ep_id, qn, referer, bvid=None):
                calls.append(qn)
                if qn == 127:
                    return {"accept_quality": [80], "accept_description": ["1080P"], "dash": {}}
                if qn == 80:
                    return {"durl": [{"url": "https://example.test/full.mp4", "size": 1024}]}
                raise AssertionError(f"unexpected qn {qn}")

        playurl = manager._pgc_playurl_with_quality_fallback(
            FakeClient(),
            285026,
            482721,
            289217,
            "best",
            "https://www.bilibili.com/bangumi/play/ep289217",
            task,
            1,
        )
        assert calls == [127, 80]
        assert playurl["durl"][0]["url"].endswith("full.mp4")


def test_pgc_playurl_normalizes_nested_video_info_and_preserves_auth_flags():
    client = BilibiliClient()
    original_get_json = BilibiliClient.get_json

    def fake_get_json(_client, _url, **_kwargs):
        return {
            "code": 0,
            "result": {
                "is_preview": 0,
                "has_paid": True,
                "video_info": {
                    "accept_quality": [80],
                    "accept_description": ["1080P"],
                    "dash": {
                        "video": [{"baseUrl": "https://example.test/video.m4s", "bandwidth": 900000}],
                        "audio": [{"baseUrl": "https://example.test/audio.m4s", "bandwidth": 128000}],
                    },
                },
            },
        }

    BilibiliClient.get_json = fake_get_json
    try:
        playurl = client.pgc_playurl_info(285026, 482721, 289217, 80, "https://www.bilibili.com/bangumi/play/ep289217")
        assert playurl["has_paid"] is True
        assert playurl["dash"]["video"][0]["baseUrl"].endswith("video.m4s")
        probe = BilibiliClient.add_transcript_probe(BilibiliClient.media_probe_from_playurl(playurl, 120), 1, 120)
        assert probe["video_bytes"] > 0
        assert probe["transcript_bytes"] > 0
        assert probe["transcript_estimated"] is True
    finally:
        BilibiliClient.get_json = original_get_json


def test_pgc_preview_falls_back_to_x_player_playurl_when_available():
    client = BilibiliClient()
    original_get_json = BilibiliClient.get_json
    calls = []

    def fake_get_json(_client, url, **_kwargs):
        calls.append(url)
        if "/pgc/player/web/playurl" in url:
            return {"code": 0, "result": {"is_preview": 1, "has_paid": False, "durl": [{"url": "https://example.test/preview"}]}}
        if "/pgc/player/web/v2/playurl" in url:
            return {"code": -404, "message": "not available"}
        if "/x/player/playurl" in url:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if (query.get("qn") or [""])[0] != "80":
                return {"code": 0, "data": {"dash": {}}}
            return {
                "code": 0,
                "data": {
                    "dash": {
                        "video": [{"baseUrl": "https://example.test/full-video.m4s", "bandwidth": 900000}],
                        "audio": [{"baseUrl": "https://example.test/full-audio.m4s", "bandwidth": 128000}],
                    }
                },
            }
        raise AssertionError(url)

    BilibiliClient.get_json = fake_get_json
    try:
        playurl = client.pgc_playurl_info(285026, 482721, 289217, 127, "https://www.bilibili.com/bangumi/play/ep289217", "BV1NE411C7Ti")
        assert playurl["pgc_source"] == "x-player-playurl"
        assert playurl["pgc_fallback_qn"] == 80
        assert playurl["dash"]["video"][0]["baseUrl"].endswith("full-video.m4s")
        assert any("/pgc/player/web/playurl" in url for url in calls)
        assert any("/x/player/playurl" in url for url in calls)
    finally:
        BilibiliClient.get_json = original_get_json


def test_pgc_preview_tries_web_v2_playurl_before_permission_error():
    client = BilibiliClient()
    original_get_json = BilibiliClient.get_json
    calls = []

    def fake_get_json(_client, url, **_kwargs):
        calls.append(url)
        if "/pgc/player/web/playurl" in url:
            return {"code": 0, "result": {"is_preview": 1, "has_paid": False, "durl": [{"url": "https://example.test/preview"}]}}
        if "/pgc/player/web/v2/playurl" in url:
            return {
                "code": 0,
                "result": {
                    "is_preview": 0,
                    "has_paid": True,
                    "video_info": {
                        "dash": {
                            "video": [{"baseUrl": "https://example.test/full-video.m4s", "bandwidth": 900000}],
                            "audio": [{"baseUrl": "https://example.test/full-audio.m4s", "bandwidth": 128000}],
                        }
                    },
                },
            }
        raise AssertionError(url)

    BilibiliClient.get_json = fake_get_json
    try:
        playurl = client.pgc_playurl_info(285026, 482721, 289217, 127, "https://www.bilibili.com/bangumi/play/ep289217", "BV1NE411C7Ti")
        assert playurl["pgc_source"] == "pgc-player-web-v2"
        assert playurl["has_paid"] is True
        assert playurl["dash"]["video"][0]["baseUrl"].endswith("full-video.m4s")
        assert any("/pgc/player/web/playurl" in url for url in calls)
        assert any("/pgc/player/web/v2/playurl" in url for url in calls)
    finally:
        BilibiliClient.get_json = original_get_json


def test_pgc_preview_stream_is_not_reported_as_full_downloadable():
    client = BilibiliClient()
    original_get_json = BilibiliClient.get_json

    def fake_get_json(_client, url, **_kwargs):
        if "/x/player/playurl" in url:
            return {"code": 0, "data": {"dash": {}}}
        return {"code": 0, "result": {"is_preview": 1, "has_paid": False, "durl": [{"url": "https://example.test/preview"}]}}

    BilibiliClient.get_json = fake_get_json
    try:
        try:
            client.pgc_playurl_info(1, 2, 3, 16, "https://www.bilibili.com/bangumi/play/ep3")
        except Exception as exc:
            assert "试看流" in str(exc)
            assert "不会绕过平台权限限制" in str(exc)
        else:
            raise AssertionError("PGC preview streams must not be treated as complete downloadable media")
    finally:
        BilibiliClient.get_json = original_get_json


def test_ffmpeg_detection_shape():
    info = detect_ffmpeg()
    assert {"available", "path", "source", "version", "checked"}.issubset(info)
    assert isinstance(info["checked"], list)


def test_ffmpeg_merges_separate_video_and_audio_streams():
    info = detect_ffmpeg()
    assert info["available"] is True
    ffmpeg = str(info["path"])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        video = root / "video.mp4"
        audio = root / "audio.m4a"
        output = root / "merged.mp4"
        common = {"capture_output": True, "timeout": 30, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        video_result = subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=160x90:r=10", "-t", "1", "-c:v", "mpeg4", video],
            **common,
        )
        audio_result = subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1", "-c:a", "aac", audio],
            **common,
        )
        assert video_result.returncode == 0 and audio_result.returncode == 0
        ok, detail = run_ffmpeg_merge(video, audio, output)
        assert ok is True, detail
        assert output.exists() and output.stat().st_size > 0


def test_server_imports():
    module = importlib.import_module("app.backend.server")
    assert module.APP_NAME == "Bilibili Video and Scripts Downloader"


def test_http_shell_serves_index_and_app_api():
    server_module = importlib.import_module("app.backend.server")
    server = ThreadingHTTPServer(("127.0.0.1", 0), server_module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        import urllib.request

        base = f"http://127.0.0.1:{server.server_port}"
        html_response = urllib.request.urlopen(base + "/", timeout=5)
        assert html_response.headers.get_content_charset() == "utf-8"
        html = html_response.read().decode("utf-8")
        assert "Bilibili Video and Scripts Downloader" in html
        css_response = urllib.request.urlopen(base + "/assets/styles.css?v=test", timeout=5)
        assert css_response.status == 200
        assert css_response.headers.get_content_type() == "text/css"
        assert css_response.headers.get_content_charset() == "utf-8"
        assert b".topbar" in css_response.read()
        js_response = urllib.request.urlopen(base + "/assets/app.js?v=test", timeout=5)
        assert js_response.status == 200
        assert js_response.headers.get_content_type() == "text/javascript"
        assert js_response.headers.get_content_charset() == "utf-8"
        javascript = js_response.read()
        assert b"init()" in javascript
        assert b"scheduleQrPoll" in javascript
        assert b"setInterval(pollQr" not in javascript
        qr_response = urllib.request.urlopen(base + "/assets/vendor/qrcode.min.js?v=test", timeout=5)
        assert qr_response.status == 200
        assert len(qr_response.read()) > 10000
        placeholder_response = urllib.request.urlopen(base + "/assets/assets/bilibili-favicon.ico?v=test", timeout=5)
        assert placeholder_response.status == 200
        assert placeholder_response.headers.get_content_type() in {"image/x-icon", "image/vnd.microsoft.icon"}
        assert len(placeholder_response.read()) > 1000
        favicon_response = urllib.request.urlopen(base + "/favicon.ico", timeout=5)
        assert favicon_response.status == 204
        app = json.loads(urllib.request.urlopen(base + "/api/app", timeout=5).read().decode("utf-8"))
        assert app["name"] == "Bilibili Video and Scripts Downloader"
        assert app["instance_id"] and app["process_id"]
        assert app["network"]
        assert app["asr"]["available"] is False
        assert "ffmpeg" in app and app["native_engine"]["available"] is True
        assert app["native_engine"]["name"] == "bilibili-api-range"
        health = json.loads(urllib.request.urlopen(base + "/api/health", timeout=5).read().decode("utf-8"))
        assert health["ok"] is True
        check_ids = {check["id"] for check in health["checks"]}
        assert check_ids >= {"static", "settings", "cookie_store", "network", "instance", "ffmpeg", "native_engine"}
        assert "login" not in check_ids, "health must not overwrite the verified login checkpoint"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_frontend_workbench_layout_and_controls_are_wired():
    html = (ROOT / "app" / "frontend" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "app" / "frontend" / "styles.css").read_text(encoding="utf-8")
    javascript = (ROOT / "app" / "frontend" / "app.js").read_text(encoding="utf-8")

    for landmark in (
        'class="workspace"',
        'class="login-panel"',
        'class="main-stack"',
        'class="activity-stack"',
        'class="statusbar"',
        'id="loginDialog"',
    ):
        assert landmark in html

    assert "grid-template-rows: 60px minmax(0, 1fr) 36px" in css
    assert "html, body { width: 100%; height: 100%; overflow: hidden; }" in css
    assert ".feature-block::before" in css
    assert ".event-list { min-height: 0; overflow: auto" in css
    assert ".event-region { min-height: 0" in css
    assert ".log-panel" in css and 'class="log-panel"' in html
    assert "事件日志" in html and "任务日志" not in html
    assert 'class="progress-summary-card"' in html and ".progress-summary-card" in css
    assert "total-meter" not in html
    assert 'class="progress-details"' not in html and "视频流" not in html and "音频流" not in html
    assert "mask-composite: exclude" in css
    assert "bilibili-favicon.ico" in css
    assert (ROOT / "app" / "frontend" / "assets" / "bilibili-favicon.ico").stat().st_size > 1000
    assert html.count("20260710-native-range2") == 2
    assert ".checkpoint-list" in css and "overflow: auto" in css
    assert ".profile-avatar.image-ready img" in css
    assert "grid-template-columns: repeat(2,minmax(0,1fr))" in css
    assert ".checkpoint.turn-down::after" not in css
    assert ".checkpoint.running::after" in css and "@keyframes checkpointSweep" in css
    assert "padding: 14px 18px" in css
    assert "grid-template-rows: 398px minmax(208px,1fr) minmax(208px,1fr)" in css
    assert "overflow-y: auto" in css
    assert ".progress-panel { --task-progress-angle: 0deg; --task-border-angle: 0turn;" in css
    assert ".progress-panel::before, .progress-panel::after" in css
    assert "@property --task-border-angle" in css and "@keyframes taskBorderRun" in css
    assert ".progress-summary-card { width: 100%; min-width: 0; padding: 10px;" in css
    assert "@property --progress-angle" in css and "@keyframes ringSweep" in css
    assert "@property --log-border-angle" in css and "@property --log-progress-angle" in css and "@keyframes logBorderRun" in css
    assert "@property --flow-progress-angle" in css and "@keyframes flowBorderRun" in css
    assert 'aria-label="任务运行指标"' in html
    assert 'id="videoSizeText"' in html and 'id="transcriptSizeText"' in html
    assert ".meta-grid { margin-top: auto; display: grid; grid-template-columns: repeat(3,minmax(0,1fr))" in css
    assert "meta media-probe" not in javascript and "下载时嗅探" not in javascript
    assert ".metrics em" in css and "setMetric(" in javascript and "fmtSize(" in javascript
    assert "后端仍返回旧 yt-dlp 引擎字段" in javascript and "旧后端进程" in javascript
    assert 'aria-current="step"' in javascript
    assert "@media (max-width: 1080px)" in css
    assert "--row:${row + 1};--column:${column}" not in javascript
    assert "resetTaskUiForNewParse(url)" in javascript
    assert "state.video?.source_url" in javascript
    assert "grid-template-columns: repeat(5,minmax(0,1fr))" in css
    assert 'id="progressSummary"' in html and 'id="eventCount"' in html
    for label in ("下载视频", "打开输出文件夹", "打开视频文件", "打开台本文件", "查看日志"):
        assert html.count(label) == 1
    assert "metadata</button>" not in html
    assert 'api("/api/task/open"' in javascript
    assert html.index('class="progress-panel"') < html.index('class="log-panel"') < html.index('class="checkpoint-panel"')
    assert "renderStageTrack()" in javascript
    assert "login.avatar_url" in javascript
    assert "coverUrl(video.cover)" in javascript
    assert "String(url).startsWith(\"//\")" in javascript
    assert "登录可解锁高清" in javascript and "可能需要登录" not in javascript
    assert 'class="secondary cancel-action" id="cancelBtn"' in html
    assert ".cancel-action:not(:disabled):hover" in css
    assert 'id="outputDirPicker"' in html and 'id="outputDirStatus"' in html
    assert 'id="setDefaultOutputBtn"' in html and 'id="restoreOutputDefaultBtn"' in html and 'id="createOutputDirBtn"' in html
    assert 'class="directory-inline-actions"' in html
    assert ".directory-control" in css and ".directory-picker" in css and ".directory-status.valid" in css
    assert "grid-template-columns: minmax(0,.76fr) minmax(0,.76fr) minmax(280px,1.48fr)" in css
    assert ".directory-icon-action" in css and ".directory-icon-action.loading svg" in css
    assert ".directory-icon-action.is-default" in css and 'class="directory-label-row"' in html
    assert 'aria-label="设为默认输出目录"' in html and 'aria-label="恢复系统默认目录"' in html
    assert "setIconLoading(" in javascript
    assert 'defaultButton.classList.toggle("is-default", isCustomDefault)' in javascript
    assert 'restoreButton.classList.toggle("is-default", isSystemDefault)' in javascript
    assert '"output_dir_default_mode": "custom"' in (ROOT / "app" / "backend" / "server.py").read_text(encoding="utf-8")
    assert '"output_dir_default_mode": "system"' in (ROOT / "app" / "backend" / "server.py").read_text(encoding="utf-8")
    assert 'api("/api/output-directory/validate"' in javascript
    assert 'api("/api/output-directory/select"' in javascript
    assert 'api("/api/output-directory/create"' in javascript
    assert "const outputDirectory = await validateOutputDirectory();" in javascript

    direct_controls = (
        "topLoginBadge",
        "settingsBtn",
        "helpBtn",
        "parseBtn",
        "startBtn",
        "pauseBtn",
        "resumeBtn",
        "cancelBtn",
        "loginDialogClose",
        "showPasswordBtn",
        "qrStartBtn",
        "qrNetworkMode",
        "passwordLoginBtn",
        "browserImportBtn",
        "manualCookieBtn",
        "loginTabs",
        "resultActions",
    )
    for control_id in direct_controls:
        assert f'id="{control_id}"' in html
        assert f'$("#{control_id}").addEventListener' in javascript

    assert "showModal()" in javascript
    assert 'selectLoginTab("password")' not in javascript, "login mode must follow the clicked tab"


def test_server_uses_exclusive_listener():
    server_module = importlib.import_module("app.backend.server")
    first = server_module.ExclusiveThreadingHTTPServer(("127.0.0.1", 0), server_module.Handler)
    try:
        port = first.server_port
        try:
            second = server_module.ExclusiveThreadingHTTPServer(("127.0.0.1", port), server_module.Handler)
        except OSError:
            second = None
        assert second is None, "a second server must not bind to the same QR session port"
    finally:
        first.server_close()
