from __future__ import annotations

import argparse
import webbrowser

from app.backend.config import HOST, PORT
from app.backend.server import run


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Bilibili Video and Scripts Downloader")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    url = f"http://{args.host}:{args.port}"
    if not args.no_open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        run(args.host, args.port)
    except RuntimeError as exc:
        print(f"启动失败：{exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
