from __future__ import annotations

import webbrowser
from urllib.parse import urlparse


class DesktopApi:
    def __init__(self, local_origin: str):
        self.local_origin = local_origin.rstrip("/")

    def open_external(self, url: str) -> bool:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return False
        return bool(webbrowser.open(url))


def create_window(url: str, title: str):
    import webview

    api = DesktopApi(url)
    return webview.create_window(
        title,
        url=url,
        width=1440,
        height=900,
        min_size=(1120, 720),
        resizable=True,
        confirm_close=False,
        js_api=api,
    )


def start(window) -> None:
    import webview

    webview.start(gui="edgechromium", debug=False, private_mode=False)

