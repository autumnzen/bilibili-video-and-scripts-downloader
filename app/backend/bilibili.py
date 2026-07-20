from __future__ import annotations

import http.cookiejar
import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import COOKIE_STORE, DEFAULT_USER_AGENT
from .models import LoginState, VideoInfo, VideoPage
from .safe import protect_secret, read_json, redact_cookie, unprotect_secret, write_json
from .ytdlp import detect_ytdlp


URL_RE = re.compile(r"https?://[^\s，。；、<>\"']+", re.IGNORECASE)
BV_RE = re.compile(r"BV[a-zA-Z0-9]{10}")
AV_RE = re.compile(r"(?:^|[^a-zA-Z0-9])(av\d+)(?:[^a-zA-Z0-9]|$)", re.IGNORECASE)
EP_RE = re.compile(r"(?:^|[/\s])ep(\d+)(?:\D|$)", re.IGNORECASE)
SS_RE = re.compile(r"(?:^|[/\s])ss(\d+)(?:\D|$)", re.IGNORECASE)
MD_RE = re.compile(r"(?:^|[/\s])md(\d+)(?:\D|$)", re.IGNORECASE)


class BilibiliError(RuntimeError):
    pass


@dataclass
class QrSession:
    qrcode_key: str
    url: str
    created_at: float
    cookie_jar: http.cookiejar.CookieJar
    proxies: dict[str, str]
    network_label: str


def normalize_input(raw: str) -> str:
    raw = raw.strip()
    match = URL_RE.search(raw)
    if match:
        return match.group(0).strip()
    match = BV_RE.search(raw)
    if match:
        return match.group(0)
    match = AV_RE.search(raw)
    if match:
        return match.group(1)
    return raw


def extract_video_id(text: str) -> str | None:
    match = BV_RE.search(text)
    if match:
        return match.group(0)
    match = AV_RE.search(text)
    if match:
        return match.group(1)
    return None


def extract_pgc_ref(text: str) -> tuple[str, str] | None:
    for kind, pattern in (("ep", EP_RE), ("ss", SS_RE), ("md", MD_RE)):
        match = pattern.search(text)
        if match:
            return kind, match.group(1)
    return None


def normalize_image_url(value: Any) -> str:
    url = str(value or "").strip()
    if url.startswith("//"):
        return "https:" + url
    if url.lower().startswith("http://"):
        return "https://" + url[7:]
    return url


def extract_assigned_json(html: str, variable: str) -> dict[str, Any] | None:
    marker = html.find(variable)
    if marker < 0:
        return None
    start = html.find("{", marker + len(variable))
    if start < 0:
        return None
    try:
        payload, _ = json.JSONDecoder().raw_decode(html[start:])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def cookie_header_from_jar(jar: http.cookiejar.CookieJar) -> str:
    return "; ".join(f"{cookie.name}={cookie.value}" for cookie in jar)


def cookie_header_from_qr_result(body: dict[str, Any], jar: http.cookiejar.CookieJar) -> str:
    cookies = {cookie.name: cookie.value for cookie in jar}
    credential_url = str(body.get("url") or "")
    if credential_url:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(credential_url).query, keep_blank_values=True)
        for name in ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid"):
            value = (query.get(name) or [""])[0]
            if value:
                cookies[name] = value
    return "; ".join(f"{name}={value}" for name, value in cookies.items())


def current_system_proxies() -> dict[str, str]:
    return {
        key.lower(): value
        for key, value in urllib.request.getproxies().items()
        if key.lower() in {"http", "https"} and value
    }


def describe_proxies(proxies: dict[str, str]) -> str:
    if not proxies:
        return "直连"
    parsed = urllib.parse.urlparse(proxies.get("https") or proxies.get("http") or "")
    return f"代理 {parsed.hostname or '已配置'}:{parsed.port or 80}"


class BilibiliClient:
    def __init__(
        self,
        cookie: str = "",
        timeout: int = 18,
        debug: bool = False,
        retries: int = 2,
        proxies: dict[str, str] | None = None,
    ):
        self.cookie = cookie.strip()
        self.timeout = timeout
        self.debug = debug
        self.retries = max(0, retries)
        self.proxies = dict(urllib.request.getproxies() if proxies is None else proxies)

    def headers(self, referer: str | None = None, accept: str = "application/json,text/plain,*/*") -> dict[str, str]:
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": accept,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Origin": "https://www.bilibili.com",
            "Referer": referer or "https://www.bilibili.com/",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie
        return headers

    def open_request(
        self,
        request: urllib.request.Request,
        cookie_jar: http.cookiejar.CookieJar | None = None,
    ):
        handlers: list[Any] = [urllib.request.ProxyHandler(self.proxies)]
        if cookie_jar:
            handlers.append(urllib.request.HTTPCookieProcessor(cookie_jar))
        opener = urllib.request.build_opener(*handlers)
        return opener.open(request, timeout=self.timeout)

    def network_error(self, reason: Any) -> str:
        if self.proxies:
            return (
                "代理连接失败，请确认 VPN/代理仍在运行，并保持获取二维码与扫码确认期间网络不变。"
                f"底层错误：{reason}"
            )
        return (
            "直连 B站登录服务失败。若当前网络无法直连，请保持 VPN 开启并选择系统代理，"
            f"或配置可用的 HTTP 代理。底层错误：{reason}"
        )

    def get_bytes(self, url: str, referer: str | None = None, accept: str = "*/*") -> tuple[bytes, str, str]:
        if self.debug:
            print("[bili] GET", url)
        request = urllib.request.Request(url, headers=self.headers(referer, accept))
        for attempt in range(self.retries + 1):
            try:
                with self.open_request(request) as response:
                    content_type = response.headers.get("Content-Type") or "application/octet-stream"
                    return response.read(), response.geturl(), content_type
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:400]
                raise BilibiliError(f"HTTP {exc.code}: {detail}") from exc
            except urllib.error.URLError as exc:
                if attempt >= self.retries:
                    raise BilibiliError(f"{self.network_error(exc.reason)}（已重试 {self.retries} 次）") from exc
                time.sleep(0.4 * (2**attempt))
        raise BilibiliError("网络请求失败")

    def get_text(
        self,
        url: str,
        referer: str | None = None,
        cookie_jar: http.cookiejar.CookieJar | None = None,
        accept: str = "application/json,text/plain,*/*",
    ) -> tuple[str, str]:
        if self.debug:
            print("[bili] GET", url)
        request = urllib.request.Request(url, headers=self.headers(referer, accept))
        for attempt in range(self.retries + 1):
            try:
                with self.open_request(request, cookie_jar) as response:
                    charset = response.headers.get_content_charset() or "utf-8"
                    return response.read().decode(charset, errors="replace"), response.geturl()
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:400]
                raise BilibiliError(f"HTTP {exc.code}: {detail}") from exc
            except urllib.error.URLError as exc:
                if attempt >= self.retries:
                    raise BilibiliError(f"{self.network_error(exc.reason)}（已重试 {self.retries} 次）") from exc
                time.sleep(0.4 * (2**attempt))
        raise BilibiliError("网络请求失败")

    def get_json(
        self,
        url: str,
        referer: str | None = None,
        cookie_jar: http.cookiejar.CookieJar | None = None,
    ) -> dict[str, Any]:
        text, _ = self.get_text(url, referer, cookie_jar)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BilibiliError(f"接口返回不是 JSON：{text[:300]}") from exc
        if not isinstance(data, dict):
            raise BilibiliError("接口返回格式异常")
        return data

    def resolve_url(self, raw: str) -> str:
        target = normalize_input(raw)
        if BV_RE.fullmatch(target) or re.fullmatch(r"av\d+", target, re.IGNORECASE):
            return target
        parsed = urllib.parse.urlparse(target)
        if not parsed.scheme and re.match(r"^(b23\.tv|www\.bilibili\.com|bilibili\.com)/", target, re.I):
            target = "https://" + target
            parsed = urllib.parse.urlparse(target)
        if not parsed.scheme:
            return target
        _, final_url = self.get_text(target, "https://www.bilibili.com/")
        return final_url

    def nav(self) -> LoginState:
        state = LoginState(status="verifying", login_method="cookie", cookie_summary=redact_cookie(self.cookie))
        try:
            data = self.get_json("https://api.bilibili.com/x/web-interface/nav")
        except BilibiliError as exc:
            state.status = "failed"
            state.message = str(exc)
            return state
        code = int(data.get("code") or 0)
        if code == -101:
            state.status = "logged_out"
            state.message = "账号未登录"
            return state
        if code != 0:
            state.status = "failed"
            state.message = data.get("message") or "登录态验证失败"
            return state
        body = data.get("data") or {}
        state.is_login = bool(body.get("isLogin"))
        if not state.is_login:
            state.status = "logged_out"
            state.message = "未检测到有效 B站登录态"
            return state
        vip = body.get("vip_label") or {}
        state.status = "logged_in"
        state.nickname = str(body.get("uname") or "")
        state.uid = str(body.get("mid") or "")
        state.avatar_url = normalize_image_url(body.get("face"))
        if not state.avatar_url and state.uid:
            state.avatar_url = self.account_avatar(state.uid)
        state.vip_label = str(vip.get("text") or body.get("vipStatus") or "普通用户")
        state.login_time = time.strftime("%Y-%m-%d %H:%M:%S")
        state.message = "登录态有效"
        return state

    def account_avatar(self, uid: str) -> str:
        endpoints = (
            "https://api.bilibili.com/x/space/myinfo",
            "https://api.bilibili.com/x/web-interface/card?" + urllib.parse.urlencode({"mid": uid, "photo": "true"}),
        )
        for endpoint in endpoints:
            try:
                payload = self.get_json(endpoint)
            except BilibiliError:
                continue
            if payload.get("code") != 0:
                continue
            data = payload.get("data") or {}
            card = data.get("card") if isinstance(data.get("card"), dict) else {}
            avatar = normalize_image_url(data.get("face") or card.get("face"))
            if avatar:
                return avatar
        return ""

    def web_initial_state(self, url: str) -> dict[str, Any]:
        text, _ = self.get_text(
            url,
            referer="https://www.bilibili.com/",
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        )
        state = extract_assigned_json(text, "window.__INITIAL_STATE__")
        if not state:
            raise BilibiliError("页面中未找到 __INITIAL_STATE__")
        return state

    def video_view(self, video_ref: str) -> dict[str, Any]:
        video_id = extract_video_id(video_ref)
        if not video_id:
            raise BilibiliError(f"无法识别 BV/av 号：{video_ref}")
        if video_id.lower().startswith("av"):
            query = urllib.parse.urlencode({"aid": video_id[2:]})
        else:
            query = urllib.parse.urlencode({"bvid": video_id})
        errors: list[str] = []
        try:
            data = self.get_json(f"https://api.bilibili.com/x/web-interface/view?{query}")
            self.ensure_ok(data, "视频信息")
            body = data.get("data")
            if isinstance(body, dict) and body.get("pages"):
                return body
            raise BilibiliError("视频信息未包含 P 列表")
        except BilibiliError as exc:
            errors.append(f"接口：{exc}")

        web_url = f"https://www.bilibili.com/video/{video_id}"
        try:
            state = self.web_initial_state(web_url)
            body = state.get("videoData") or state.get("videoInfo")
            if isinstance(body, dict) and body.get("pages"):
                return body
            raise BilibiliError("网页状态未包含 videoData/pages")
        except BilibiliError as exc:
            errors.append(f"网页：{exc}")
        raise BilibiliError("视频元数据解析失败：" + "；".join(errors))

    def player_info(self, bvid: str, cid: int, aid: int | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"cid": cid, "bvid": bvid}
        if aid:
            params["aid"] = aid
        data = self.get_json(
            "https://api.bilibili.com/x/player/v2?" + urllib.parse.urlencode(params),
            referer=f"https://www.bilibili.com/video/{bvid}",
        )
        self.ensure_ok(data, "播放器信息")
        return data["data"]

    def playurl_info(self, bvid: str, cid: int, aid: int | None = None, qn: int | str = 80) -> dict[str, Any]:
        params: dict[str, Any] = {"cid": cid, "bvid": bvid, "qn": qn, "fnval": 4048, "fourk": 1}
        if aid:
            params["avid"] = aid
        data = self.get_json(
            "https://api.bilibili.com/x/player/playurl?" + urllib.parse.urlencode(params),
            referer=f"https://www.bilibili.com/video/{bvid}",
        )
        self.ensure_ok(data, "视频信息")
        return data["data"]

    def x_player_playurl_info(
        self,
        bvid: str | None,
        cid: int,
        aid: int | None = None,
        qn: int | str = 80,
        referer: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"cid": cid, "qn": qn, "fnval": 4048, "fourk": 1}
        if bvid:
            params["bvid"] = bvid
        if aid:
            params["avid"] = aid
        data = self.get_json(
            "https://api.bilibili.com/x/player/playurl?" + urllib.parse.urlencode(params),
            referer=referer or (f"https://www.bilibili.com/video/{bvid}" if bvid else "https://www.bilibili.com/"),
        )
        self.ensure_ok(data, "播放地址")
        return data["data"]

    def pgc_season_info(self, kind: str, value: str) -> dict[str, Any]:
        if kind == "ep":
            params = {"ep_id": value}
        elif kind == "ss":
            params = {"season_id": value}
        elif kind == "md":
            params = {"media_id": value}
        else:
            raise BilibiliError(f"不支持的 PGC 类型：{kind}")
        referer = f"https://www.bilibili.com/bangumi/play/{kind}{value}"
        errors: list[str] = []
        try:
            data = self.get_json(
                "https://api.bilibili.com/pgc/view/web/season?" + urllib.parse.urlencode(params),
                referer=referer,
            )
            self.ensure_ok(data, "番剧/影视信息")
            body = data.get("result") or data.get("data") or {}
            if isinstance(body, dict) and body.get("episodes"):
                return body
            raise BilibiliError("番剧/影视信息接口返回格式异常")
        except BilibiliError as exc:
            errors.append(f"接口：{exc}")

        try:
            state = self.web_initial_state(referer)
            media = state.get("mediaInfo") if isinstance(state.get("mediaInfo"), dict) else {}
            episodes = state.get("epList") or state.get("episodes") or []
            if not isinstance(episodes, list) or not episodes:
                raise BilibiliError("网页状态未包含剧集列表")
            return {**media, "episodes": episodes}
        except BilibiliError as exc:
            errors.append(f"网页：{exc}")
        raise BilibiliError("番剧/影视信息解析失败：" + "；".join(errors))

    def pgc_playurl_info(
        self,
        aid: int | None,
        cid: int,
        ep_id: int | None,
        qn: int | str = 80,
        referer: str | None = None,
        bvid: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "cid": cid,
            "qn": qn,
            "fnver": 0,
            "fnval": 4048,
            "fourk": 1,
        }
        if aid:
            params["avid"] = aid
        if ep_id:
            params["ep_id"] = ep_id
        data = self.get_json(
            "https://api.bilibili.com/pgc/player/web/playurl?" + urllib.parse.urlencode(params),
            referer=referer or (f"https://www.bilibili.com/bangumi/play/ep{ep_id}" if ep_id else "https://www.bilibili.com/"),
        )
        self.ensure_ok(data, "番剧/影视播放地址")
        body = data.get("result") or data.get("data") or {}
        if not isinstance(body, dict):
            raise BilibiliError("番剧/影视播放地址接口返回格式异常")
        body = self.normalize_pgc_playurl_body(body)
        if body.get("is_drm") or body.get("drm_tech_type"):
            raise BilibiliError("该资源启用了 DRM 或版权保护，当前工具不能绕过平台限制下载")
        if bool(body.get("is_preview")) and not bool(body.get("has_paid")):
            v2_body = self.pgc_playurl_v2_info(params, referer or (f"https://www.bilibili.com/bangumi/play/ep{ep_id}" if ep_id else "https://www.bilibili.com/"))
            if v2_body and not (v2_body.get("is_drm") or v2_body.get("drm_tech_type")):
                if self.playurl_has_media(v2_body) and (not bool(v2_body.get("is_preview")) or bool(v2_body.get("has_paid"))):
                    v2_body["pgc_source"] = "pgc-player-web-v2"
                    return v2_body
            for fallback_qn in self.pgc_fallback_quality_candidates(qn, body.get("accept_quality") or []):
                try:
                    fallback = self.x_player_playurl_info(bvid, cid, aid, fallback_qn, referer)
                except BilibiliError:
                    continue
                if self.playurl_has_media(fallback):
                    fallback["pgc_fallback_from_preview"] = True
                    fallback["pgc_source"] = "x-player-playurl"
                    fallback["pgc_fallback_qn"] = fallback_qn
                    return fallback
        if bool(body.get("is_preview")) and not bool(body.get("has_paid")):
            raise BilibiliError(
                "该影视资源当前账号仅能获取试看流，无法下载完整正片。"
                "请确认账号已购买、具备会员/版权权限，或改用可完整播放的公开视频；本工具不会绕过平台权限限制。"
            )
        return body

    def pgc_playurl_v2_info(self, params: dict[str, Any], referer: str) -> dict[str, Any] | None:
        try:
            data = self.get_json(
                "https://api.bilibili.com/pgc/player/web/v2/playurl?" + urllib.parse.urlencode(params),
                referer=referer,
            )
            self.ensure_ok(data, "番剧/影视新版播放地址")
            body = data.get("result") or data.get("data") or {}
            if not isinstance(body, dict):
                return None
            return self.normalize_pgc_playurl_body(body)
        except BilibiliError:
            return None

    def subtitle_json(self, subtitle_url: str, bvid: str) -> dict[str, Any]:
        if subtitle_url.startswith("//"):
            subtitle_url = "https:" + subtitle_url
        return self.get_json(subtitle_url, referer=f"https://www.bilibili.com/video/{bvid}")

    @staticmethod
    def normalize_pgc_playurl_body(body: dict[str, Any]) -> dict[str, Any]:
        candidates = [
            body,
            body.get("video_info") if isinstance(body.get("video_info"), dict) else {},
            ((body.get("playurl_info") or {}).get("playurl") if isinstance(body.get("playurl_info"), dict) else {}),
            ((body.get("playurl") or {}) if isinstance(body.get("playurl"), dict) else {}),
        ]
        selected = next(
            (
                item
                for item in candidates
                if isinstance(item, dict) and ((item.get("dash") or {}).get("video") or item.get("durl") or item.get("accept_quality"))
            ),
            body,
        )
        if selected is body:
            return body
        merged = {**body, **selected}
        for key in ("is_preview", "has_paid", "is_drm", "drm_tech_type"):
            if key in body:
                merged[key] = body[key]
        return merged

    @staticmethod
    def add_transcript_probe(media_probe: dict[str, Any], subtitle_count: int, duration_seconds: int) -> dict[str, Any]:
        probe = dict(media_probe)
        if subtitle_count > 0:
            if duration_seconds > 0:
                probe["transcript_bytes"] = max(2048, int(duration_seconds * 42))
                probe["transcript_estimated"] = True
            else:
                probe["transcript_bytes"] = 2048
                probe["transcript_estimated"] = True
        return probe

    @staticmethod
    def playurl_has_media(playurl: dict[str, Any]) -> bool:
        dash = playurl.get("dash") or {}
        return bool((dash.get("video") or []) or (dash.get("audio") or []) or (playurl.get("durl") or []))

    @staticmethod
    def pgc_fallback_quality_candidates(qn: int | str, accept_quality: list[Any]) -> list[int | str]:
        candidates: list[int | str] = [qn]
        for item in accept_quality:
            parsed = BilibiliClient._int_or_none(item)
            if parsed is not None and parsed not in candidates:
                candidates.append(parsed)
        for item in (120, 112, 80, 64, 32, 16):
            if item not in candidates:
                candidates.append(item)
        return candidates

    def parse_video(self, raw_url: str) -> VideoInfo:
        resolved = self.resolve_url(raw_url)
        pgc_ref = extract_pgc_ref(resolved) or extract_pgc_ref(raw_url)
        if pgc_ref:
            return self.parse_pgc_video(resolved, pgc_ref)
        view = self.video_view(resolved)
        bvid = view["bvid"]
        aid = view.get("aid")
        pages = [
            VideoPage(
                page=int(page.get("page") or idx + 1),
                part=str(page.get("part") or f"P{idx + 1}"),
                cid=int(page["cid"]),
                duration=int(page.get("duration") or 0),
            )
            for idx, page in enumerate(view.get("pages") or [])
        ]
        if not pages:
            raise BilibiliError("视频没有返回可解析的分 P 信息")
        first = pages[0]
        subtitles: list[dict[str, Any]] = []
        try:
            player = self.player_info(bvid, first.cid, aid)
            subtitles = ((player.get("subtitle") or {}).get("subtitles")) or []
        except BilibiliError:
            player = {}
        try:
            playurl = self.playurl_info(bvid, first.cid, aid, "80")
        except BilibiliError as exc:
            playurl = {"accept_quality": [], "accept_description": [], "dash": {}, "warning": str(exc)}
        qualities = [
            {"quality": q, "description": d}
            for q, d in zip(playurl.get("accept_quality") or [], playurl.get("accept_description") or [])
        ]
        if not qualities:
            qualities = [{"quality": "best", "description": "自动最佳（下载时获取）"}]
        audio_count = len(((playurl.get("dash") or {}).get("audio")) or [])
        media_probe = self.add_transcript_probe(
            self.probe_media_from_playurl(playurl, f"https://www.bilibili.com/video/{bvid}", int(view.get("duration") or 0)),
            len(subtitles),
            int(view.get("duration") or 0),
        )
        return VideoInfo(
            title=str(view.get("title") or ""),
            bvid=bvid,
            aid=aid,
            owner=str((view.get("owner") or {}).get("name") or ""),
            cover=normalize_image_url(view.get("pic")),
            duration=int(view.get("duration") or 0),
            pages=pages,
            qualities=qualities,
            audio_count=audio_count,
            subtitle_count=len(subtitles),
            need_login_hint=len(subtitles) == 0 or any(q.get("quality") in (80, 112, 120) for q in qualities),
            source_url=resolved,
            content_type="ugc",
            raw={
                "view": view,
                "player": player,
                "playurl": playurl,
                "resolved_url": resolved,
                "content_type": "ugc",
                "media_probe": media_probe,
            },
        )

    def parse_pgc_video(self, resolved_url: str, pgc_ref: tuple[str, str]) -> VideoInfo:
        kind, value = pgc_ref
        view = self.pgc_season_info(kind, value)
        episodes = [episode for episode in (view.get("episodes") or []) if isinstance(episode, dict)]
        if not episodes:
            raise BilibiliError("番剧/影视资源没有返回可下载的剧集信息")
        selected = episodes[0]
        if kind == "ep":
            selected = next(
                (
                    episode
                    for episode in episodes
                    if str(episode.get("id") or episode.get("ep_id") or episode.get("episode_id") or "") == value
                ),
                selected,
            )
        pages: list[VideoPage] = []
        episodes_by_page: dict[str, dict[str, Any]] = {}
        for index, episode in enumerate(episodes, 1):
            cid = self._int_or_none(episode.get("cid")) or 0
            if cid <= 0:
                continue
            ep_id = self._int_or_none(episode.get("id") or episode.get("ep_id") or episode.get("episode_id"))
            aid = self._int_or_none(episode.get("aid") or episode.get("avid"))
            part = str(episode.get("long_title") or episode.get("title") or f"EP{index}")
            pages.append(
                VideoPage(
                    page=index,
                    part=part,
                    cid=cid,
                    duration=self._duration_seconds(episode.get("duration") or 0),
                )
            )
            episodes_by_page[str(index)] = {
                "ep_id": ep_id,
                "aid": aid,
                "cid": cid,
                "bvid": str(episode.get("bvid") or ""),
                "referer": f"https://www.bilibili.com/bangumi/play/ep{ep_id}" if ep_id else resolved_url,
            }
        if not pages:
            raise BilibiliError("番剧/影视资源没有返回有效 cid，无法继续下载")

        selected_ep_id = self._int_or_none(selected.get("id") or selected.get("ep_id") or selected.get("episode_id"))
        selected_aid = self._int_or_none(selected.get("aid") or selected.get("avid"))
        selected_cid = self._int_or_none(selected.get("cid")) or pages[0].cid
        selected_bvid = str(selected.get("bvid") or "")
        playurl: dict[str, Any] = {"accept_quality": [], "accept_description": [], "dash": {}}
        try:
            playurl = self.pgc_playurl_info(selected_aid, selected_cid, selected_ep_id, "80", resolved_url, selected_bvid)
        except BilibiliError as exc:
            playurl["warning"] = str(exc)
        qualities = [
            {"quality": q, "description": d}
            for q, d in zip(playurl.get("accept_quality") or [], playurl.get("accept_description") or [])
        ]
        if not qualities:
            qualities = [{"quality": "best", "description": "自动最佳（下载时获取）"}]

        season_title = str(view.get("title") or view.get("season_title") or "")
        episode_title = str(selected.get("long_title") or selected.get("title") or "").strip()
        title = season_title or episode_title or f"EP{selected_ep_id or value}"
        if season_title and episode_title and episode_title not in {"正片", season_title}:
            title = f"{season_title} - {episode_title}"
        bvid = str(selected.get("bvid") or f"EP{selected_ep_id or value}")
        owner = str(((view.get("up_info") or {}).get("uname")) or view.get("copyright_name") or view.get("type_name") or "")
        audio_count = len(((playurl.get("dash") or {}).get("audio")) or [])
        subtitle_count = len(playurl.get("subtitles") or playurl.get("subtitle") or [])
        duration_seconds = self._duration_seconds(selected.get("duration") or view.get("duration") or sum(page.duration for page in pages))
        media_probe = self.add_transcript_probe(
            self.probe_media_from_playurl(playurl, resolved_url, duration_seconds),
            subtitle_count,
            duration_seconds,
        )
        return VideoInfo(
            title=title,
            bvid=bvid,
            aid=selected_aid,
            owner=owner,
            cover=normalize_image_url(selected.get("cover") or view.get("cover")),
            duration=duration_seconds,
            pages=pages,
            qualities=qualities,
            audio_count=audio_count,
            subtitle_count=subtitle_count,
            need_login_hint=True,
            source_url=resolved_url,
            content_type="pgc",
            raw={
                "view": view,
                "playurl": playurl,
                "resolved_url": resolved_url,
                "content_type": "pgc",
                "pgc_ref": {"kind": kind, "value": value},
                "episodes_by_page": episodes_by_page,
                "media_probe": media_probe,
            },
        )

    @staticmethod
    def media_probe_from_playurl(playurl: dict[str, Any], duration_seconds: int = 0) -> dict[str, Any]:
        dash = playurl.get("dash") or {}
        video_streams = dash.get("video") or []
        audio_streams = dash.get("audio") or []
        durls = playurl.get("durl") or []

        def stream_size(stream: dict[str, Any]) -> tuple[int, bool]:
            size = BilibiliClient._int_or_none(stream.get("size")) or BilibiliClient._int_or_none(stream.get("filesize")) or 0
            if size > 0:
                return size, False
            bandwidth = BilibiliClient._int_or_none(stream.get("bandwidth")) or 0
            if bandwidth > 0 and duration_seconds > 0:
                return int(bandwidth * duration_seconds / 8), True
            return 0, False

        video_size, video_estimated = (0, False)
        if video_streams:
            video_size, video_estimated = max((stream_size(item) for item in video_streams if isinstance(item, dict)), default=(0, False), key=lambda item: item[0])
        elif durls:
            video_size, video_estimated = max((stream_size(item) for item in durls if isinstance(item, dict)), default=(0, False), key=lambda item: item[0])

        audio_size, audio_estimated = (0, False)
        if audio_streams:
            audio_size, audio_estimated = max((stream_size(item) for item in audio_streams if isinstance(item, dict)), default=(0, False), key=lambda item: item[0])

        media_size = video_size + audio_size if audio_size else video_size
        return {
            "video_bytes": video_size,
            "audio_bytes": audio_size,
            "media_bytes": media_size,
            "video_estimated": video_estimated,
            "audio_estimated": audio_estimated,
            "media_estimated": bool(video_estimated or audio_estimated),
        }

    def probe_media_from_playurl(self, playurl: dict[str, Any], referer: str, duration_seconds: int = 0) -> dict[str, Any]:
        probe = self.media_probe_from_playurl(playurl, duration_seconds)
        dash = playurl.get("dash") or {}
        video_stream = self._best_video_stream(dash.get("video") or [])
        audio_stream = self._best_audio_stream(dash.get("audio") or [])
        durl_stream = self._best_durl_stream(playurl.get("durl") or [])

        exact_video = self.probe_stream_size(video_stream or durl_stream, referer) if (video_stream or durl_stream) else 0
        exact_audio = self.probe_stream_size(audio_stream, referer) if audio_stream else 0
        if exact_video > 0:
            probe["video_bytes"] = exact_video
            probe["video_estimated"] = False
        if exact_audio > 0:
            probe["audio_bytes"] = exact_audio
            probe["audio_estimated"] = False
        video_size = int(probe.get("video_bytes") or 0)
        audio_size = int(probe.get("audio_bytes") or 0)
        probe["media_bytes"] = video_size + audio_size if audio_size else video_size
        probe["media_estimated"] = bool(probe.get("video_estimated") or probe.get("audio_estimated"))
        return probe

    def probe_stream_size(self, stream: dict[str, Any] | None, referer: str) -> int:
        if not isinstance(stream, dict):
            return 0
        urls = [
            str(stream.get("baseUrl") or stream.get("base_url") or stream.get("url") or ""),
            *[str(item) for item in (stream.get("backupUrl") or stream.get("backup_url") or [])],
        ]
        headers = self.headers(referer, "*/*")
        headers["Range"] = "bytes=0-0"
        for url in [item for item in urls if item]:
            request = urllib.request.Request(url, headers=headers)
            try:
                with self.open_request(request) as response:
                    content_range = response.headers.get("Content-Range", "")
                    if "/" in content_range:
                        return int(content_range.rsplit("/", 1)[1])
                    length = response.headers.get("Content-Length")
                    if length:
                        return int(length)
            except Exception:
                continue
        return 0

    @staticmethod
    def _best_video_stream(streams: list[dict[str, Any]]) -> dict[str, Any] | None:
        valid = [item for item in streams if isinstance(item, dict)]
        if not valid:
            return None
        return max(valid, key=lambda item: (int(item.get("height") or 0), int(item.get("bandwidth") or 0)))

    @staticmethod
    def _best_audio_stream(streams: list[dict[str, Any]]) -> dict[str, Any] | None:
        valid = [item for item in streams if isinstance(item, dict)]
        if not valid:
            return None
        return max(valid, key=lambda item: int(item.get("bandwidth") or item.get("size") or 0))

    @staticmethod
    def _best_durl_stream(streams: list[dict[str, Any]]) -> dict[str, Any] | None:
        valid = [item for item in streams if isinstance(item, dict)]
        if not valid:
            return None
        return max(valid, key=lambda item: int(item.get("size") or 0))

    @staticmethod
    def _int_or_none(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _duration_seconds(value: Any) -> int:
        try:
            duration = int(value or 0)
        except (TypeError, ValueError):
            return 0
        if duration > 24 * 3600:
            return round(duration / 1000)
        return duration

    @staticmethod
    def ensure_ok(data: dict[str, Any], label: str) -> None:
        if data.get("code") != 0:
            raise BilibiliError(f"{label}接口失败：code={data.get('code')}, message={data.get('message') or data.get('msg')}")


class CookieStore:
    def __init__(self, path: Path = COOKIE_STORE):
        self.path = path

    def load_cookie(self) -> str:
        payload = read_json(self.path, {})
        protected = str(payload.get("cookie_protected") or "")
        if protected:
            try:
                return unprotect_secret(protected)
            except Exception:
                return ""
        return str(payload.get("cookie") or "")

    def migrate_plain_cookie(self) -> bool:
        payload = read_json(self.path, {})
        cookie = str(payload.get("cookie") or "")
        if not cookie:
            return False
        payload["cookie_protected"] = protect_secret(cookie)
        payload.pop("cookie", None)
        write_json(self.path, payload)
        return True

    @staticmethod
    def verify_cookie(
        cookie: str,
        preferred_proxies: dict[str, str] | None = None,
        preferred_label: str = "",
    ) -> tuple[LoginState, dict[str, str] | None, str, list[str]]:
        routes: list[tuple[dict[str, str], str]] = []
        seen: set[tuple[tuple[str, str], ...]] = set()

        def add_route(proxies: dict[str, str], label: str) -> None:
            key = tuple(sorted(proxies.items()))
            if key not in seen:
                seen.add(key)
                routes.append((proxies, label))

        if preferred_proxies is not None:
            add_route(dict(preferred_proxies), preferred_label or describe_proxies(preferred_proxies))
        system = current_system_proxies()
        add_route(system, "当前系统代理" if system else "当前系统直连")
        add_route({}, "直连")

        attempts: list[str] = []
        last_state = LoginState(status="failed", message="没有可用的登录态验证路径")
        for proxies, label in routes:
            state = BilibiliClient(cookie, timeout=10, proxies=proxies).nav()
            attempts.append(label)
            if state.is_login or state.status == "logged_out":
                if state.is_login:
                    state.message = f"登录态有效（{label}）"
                return state, proxies, label, attempts
            last_state = state

        last_state.message = (
            f"登录态验证网络失败，已尝试：{' → '.join(attempts)}。"
            f"最后错误：{last_state.message}"
        )
        return last_state, None, "", attempts

    def save_cookie(
        self,
        cookie: str,
        method: str,
        proxies: dict[str, str] | None = None,
        network_label: str = "",
        require_login: bool = False,
    ) -> LoginState:
        state, verified_proxies, verified_label, attempts = self.verify_cookie(cookie, proxies, network_label)
        state.login_method = method
        state.cookie_summary = redact_cookie(cookie)
        if require_login and not state.is_login:
            return state
        payload = {
            "cookie_protected": protect_secret(cookie),
            "method": method,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "proxies": verified_proxies if verified_proxies is not None else (proxies or {}),
            "network": verified_label or network_label,
            "verification_routes": attempts,
            "last_state": state.public(),
        }
        write_json(self.path, payload)
        return state

    def load_state(self) -> LoginState:
        payload = read_json(self.path, {})
        cookie = self.load_cookie()
        if not cookie:
            return LoginState(status="logged_out", message="未保存 Cookie")
        proxies = payload.get("proxies") if isinstance(payload.get("proxies"), dict) else None
        network_label = str(payload.get("network") or "")
        state, verified_proxies, verified_label, attempts = self.verify_cookie(cookie, proxies, network_label)
        state.login_method = str(payload.get("method") or "cookie")
        state.cookie_summary = redact_cookie(cookie)
        if verified_proxies is not None:
            payload["proxies"] = verified_proxies
            payload["network"] = verified_label
        payload["verification_routes"] = attempts
        payload["last_state"] = state.public()
        write_json(self.path, payload)
        return state

    def cached_state(self) -> LoginState:
        payload = read_json(self.path, {})
        cached = payload.get("last_state")
        if isinstance(cached, dict):
            fields = LoginState.__dataclass_fields__
            return LoginState(**{key: value for key, value in cached.items() if key in fields})
        if self.load_cookie():
            return LoginState(
                status="unknown",
                login_method=str(payload.get("method") or "cookie"),
                message="存在本地 Cookie，但尚未完成登录态验证",
            )
        return LoginState(status="logged_out", message="未保存 Cookie")

    def storage_info(self) -> dict[str, Any]:
        payload = read_json(self.path, {})
        cookie = self.load_cookie()
        if not cookie:
            return {"has_cookie": False, "verified": False, "message": "未保存 Cookie"}
        cached = payload.get("last_state") if isinstance(payload.get("last_state"), dict) else {}
        verified = bool(cached.get("is_login"))
        method = str(payload.get("method") or "cookie")
        saved_at = str(payload.get("saved_at") or "未知时间")
        status = "验证有效" if verified else "已保存，当前未验证为有效登录"
        return {
            "has_cookie": True,
            "verified": verified,
            "message": f"{status} · {method} · {saved_at}",
        }

    def ytdlp_proxy(self) -> str | None:
        payload = read_json(self.path, {})
        if not payload.get("network"):
            return None
        proxies = payload.get("proxies") if isinstance(payload.get("proxies"), dict) else {}
        return str(proxies.get("https") or proxies.get("http") or "")

    def http_proxies(self) -> dict[str, str] | None:
        payload = read_json(self.path, {})
        if not payload.get("network"):
            return None
        proxies = payload.get("proxies") if isinstance(payload.get("proxies"), dict) else {}
        return dict(proxies)


class LoginProvider:
    def __init__(self, store: CookieStore):
        self.store = store
        self.qr_sessions: dict[str, QrSession] = {}
        self.qr_results: dict[str, tuple[float, dict[str, Any]]] = {}
        self._qr_lock = threading.Lock()

    @staticmethod
    def resolve_proxies(network_mode: str, proxy_url: str = "") -> tuple[dict[str, str], str]:
        mode = network_mode.strip().lower() or "system"
        if mode == "direct":
            return {}, "直连"
        if mode == "proxy":
            parsed = urllib.parse.urlparse(proxy_url.strip())
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise BilibiliError("代理地址无效，请填写 http://127.0.0.1:端口 格式的 HTTP 代理")
            if parsed.username or parsed.password:
                raise BilibiliError("为避免凭据出现在本地请求日志中，请使用不含账号密码的本机 HTTP 代理地址")
            proxies = {"http": proxy_url.strip(), "https": proxy_url.strip()}
            return proxies, f"自定义代理 {parsed.hostname}:{parsed.port or 80}"
        if mode != "system":
            raise BilibiliError(f"不支持的网络模式：{network_mode}")
        proxies = current_system_proxies()
        if not proxies:
            return {}, "跟随系统（当前为直连）"
        parsed = urllib.parse.urlparse(proxies.get("https") or proxies.get("http") or "")
        return proxies, f"跟随系统代理 {parsed.hostname or '已配置'}:{parsed.port or 80}"

    def start_qr(self, network_mode: str = "system", proxy_url: str = "") -> dict[str, Any]:
        jar = http.cookiejar.CookieJar()
        proxies, network_label = self.resolve_proxies(network_mode, proxy_url)
        client = BilibiliClient(proxies=proxies)
        preflight = client.nav()
        if preflight.status == "failed":
            raise BilibiliError(
                f"登录网络预检失败（{network_label}）：无法稳定访问 api.bilibili.com。{preflight.message}"
            )
        data = client.get_json(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/generate?source=main-fe-header",
            cookie_jar=jar,
        )
        BilibiliClient.ensure_ok(data, "二维码登录")
        body = data.get("data") or {}
        key = str(body.get("qrcode_key") or "")
        qr_url = str(body.get("url") or "")
        if not key or not qr_url:
            raise BilibiliError("二维码登录接口未返回 qrcode_key 或登录 URL")
        self.qr_sessions[key] = QrSession(
            qrcode_key=key,
            url=qr_url,
            created_at=time.time(),
            cookie_jar=jar,
            proxies=proxies,
            network_label=network_label,
        )
        return {
            "qrcode_key": key,
            "url": qr_url,
            "status": "waiting_scan",
            "source": "bilibili-official",
            "network": network_label,
            "network_preflight": "ok",
        }

    def poll_qr(self, qrcode_key: str) -> dict[str, Any]:
        with self._qr_lock:
            return self._poll_qr_locked(qrcode_key)

    def _poll_qr_locked(self, qrcode_key: str) -> dict[str, Any]:
        if not qrcode_key:
            raise BilibiliError("缺少 qrcode_key")
        cached = self.qr_results.get(qrcode_key)
        if cached and time.time() - cached[0] < 60:
            return cached[1]
        session = self.qr_sessions.get(qrcode_key)
        if not session:
            raise BilibiliError("QR session is missing; request a new QR code")
        if time.time() - session.created_at > 600:
            self.qr_sessions.pop(qrcode_key, None)
            result = {"status": "expired", "message": "二维码会话已超时，请重新获取", "code": 86038}
            self.qr_results[qrcode_key] = (time.time(), result)
            return result
        jar = session.cookie_jar
        url = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll?" + urllib.parse.urlencode(
            {"qrcode_key": qrcode_key, "source": "main-fe-header"}
        )
        data = BilibiliClient(proxies=session.proxies).get_json(url, cookie_jar=jar)
        body = data.get("data") or {}
        code = int(body.get("code", -1))
        status_map = {
            86101: "waiting_scan",
            86090: "scanned_waiting_confirm",
            86038: "expired",
            0: "success",
        }
        status = status_map.get(code, "failed")
        result = {
            "status": status,
            "message": body.get("message") or data.get("message") or "",
            "network": session.network_label,
            "age_seconds": int(time.time() - session.created_at),
            "code": code,
        }
        if status == "success":
            cookie = cookie_header_from_qr_result(body, jar)
            if not cookie:
                raise BilibiliError("扫码成功但未获取到 Cookie")
            login = self.store.save_cookie(cookie, "qr", session.proxies, session.network_label)
            result["login"] = login.public()
            if not login.is_login:
                result["status"] = "success_unverified"
                result["message"] = f"扫码已确认并获取 Cookie，但登录态验证未通过：{login.message}"
            self.qr_sessions.pop(qrcode_key, None)
            self.qr_results[qrcode_key] = (time.time(), result)
        elif status == "expired":
            self.qr_sessions.pop(qrcode_key, None)
            self.qr_results[qrcode_key] = (time.time(), result)
        return result

    def manual_cookie(self, cookie: str) -> LoginState:
        if not cookie.strip():
            return LoginState(status="failed", message="Cookie 不能为空")
        return self.store.save_cookie(cookie.strip(), "manual_cookie", require_login=True)

    def password_login(self, username: str, password: str, captcha: str = "", sms_code: str = "") -> dict[str, Any]:
        if not username or not password:
            return {"status": "failed", "message": "请输入账号和密码"}
        return {
            "status": "requires_verification",
            "message": "B站账号密码登录通常会触发 Geetest、短信或风控验证。当前版本已保留安全交互入口，但不会绕过官方验证流程；建议优先使用扫码登录或 Cookie。",
            "next": ["captcha", "sms", "manual_cookie", "qr"],
        }

    def import_browser_cookie(self, browser: str) -> dict[str, Any]:
        supported = {"chrome", "edge", "firefox", "brave", "opera", "vivaldi", "safari"}
        selected = browser.lower().strip()
        if selected == "auto":
            selected = "edge"
        if selected not in supported:
            return {"status": "failed", "browser": browser, "message": f"不支持的浏览器：{browser}"}
        ytdlp = detect_ytdlp()
        if not ytdlp.get("available"):
            return {"status": "failed", "browser": selected, "message": "未检测到 yt-dlp，无法安全导入浏览器 Cookie"}
        temp_path = self.store.path.with_name("browser-import.cookies.txt")
        temp_path.unlink(missing_ok=True)
        command = [
            str(ytdlp["path"]),
            "--cookies-from-browser", selected,
            "--cookies", str(temp_path),
            "--simulate",
            "--skip-download",
            "--no-warnings",
            "https://www.bilibili.com/robots.txt",
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            cookie = self._bilibili_cookie_from_netscape(temp_path)
        finally:
            temp_path.unlink(missing_ok=True)
        if not cookie:
            output = (result.stderr or result.stdout or "未找到 bilibili.com Cookie").strip().splitlines()
            detail = output[-1] if output else "未找到 bilibili.com Cookie"
            return {
                "status": "failed",
                "browser": selected,
                "message": f"浏览器 Cookie 导入失败：{detail}",
                "recover": ["qr", "manual_cookie"],
            }
        login = self.store.save_cookie(cookie, f"browser_{selected}", require_login=True)
        return {
            "status": "success" if login.is_login else "imported_not_logged_in",
            "browser": selected,
            "message": login.message,
            "login": login.public(),
        }

    @staticmethod
    def _bilibili_cookie_from_netscape(path: Path) -> str:
        if not path.exists():
            return ""
        cookies: dict[str, str] = {}
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("\t")
            if len(fields) < 7:
                continue
            domain, name, value = fields[0].removeprefix("#HttpOnly_"), fields[5], fields[6]
            if domain == "bilibili.com" or domain.endswith(".bilibili.com"):
                cookies[name] = value
        return "; ".join(f"{name}={value}" for name, value in cookies.items())
