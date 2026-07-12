# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT = Path(SPECPATH).parents[1]
APP_NAME = "Bilibili Video and Scripts Downloader"

datas = [
    (str(ROOT / "app" / "frontend"), "app/frontend"),
    (str(ROOT / "desktop" / "resources"), "desktop/resources"),
    (str(ROOT / "packaging" / "third_party" / "webview2-fixed-runtime"), "packaging/third_party/webview2-fixed-runtime"),
]
binaries = [
    (str(ROOT / "packaging" / "third_party" / "ffmpeg" / "ffmpeg.exe"), "tools"),
    (str(ROOT / "tools" / "yt-dlp.exe"), "tools"),
]
for library in (ROOT / "packaging" / "third_party" / "ffmpeg").glob("*.dll"):
    binaries.append((str(library), "tools"))
for license_file in (ROOT / "packaging" / "third_party" / "ffmpeg").glob("*LICENSE*"):
    datas.append((str(license_file), "licenses/ffmpeg"))

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["webview", "webview.platforms.edgechromium"],
    excludes=["tkinter.test", "unittest.test"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ROOT / "app" / "frontend" / "assets" / "bilibili-favicon.ico"),
    manifest=str(ROOT / "desktop" / "resources" / "app.manifest"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=APP_NAME)
