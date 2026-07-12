from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_required_desktop_files_exist() -> None:
    required = (
        "desktop/launcher.py",
        "desktop/runtime.py",
        "desktop/desktop_webview.py",
        "desktop/resources/app.manifest",
        "packaging/pyinstaller/bili_desktop.spec",
        "packaging/wix/Product.wxs",
        "packaging/wix/Bundle.wxs",
        "packaging/wix/License.rtf",
        "packaging/scripts/build_desktop.ps1",
        "packaging/scripts/verify_installer.ps1",
        ".github/workflows/sign-msi-azure.yml",
        "AUTHENTICODE_SIGNING.md",
    )
    assert all((ROOT / path).is_file() for path in required)


def test_pyinstaller_contract() -> None:
    spec = read("packaging/pyinstaller/bili_desktop.spec")
    assert "exclude_binaries=True" in spec and "COLLECT(" in spec
    assert "app/frontend" in spec and "webview2-fixed-runtime" in spec and "ffmpeg.exe" in spec
    assert "app/data" not in spec and "app/downloads" not in spec
    manifest = read("desktop/resources/app.manifest")
    assert ">true/pm</dpiAware>" in manifest
    assert ">PerMonitorV2, PerMonitor</dpiAwareness>" in manifest
    assert ">PerMonitorV2</dpiAware>" not in manifest


def test_msi_contract() -> None:
    wxs = read("packaging/wix/Product.wxs")
    assert 'Scope="perUserOrMachine"' in wxs
    assert "MajorUpgrade" in wxs and "VersionNT64" in wxs
    assert "StartMenuShortcut" in wxs and "DesktopShortcutFeature" in wxs
    assert "UpgradeCode=" in wxs and "WixUI_FeatureTree" in wxs
    generator = read("packaging/scripts/generate_wix_files.py")
    assert "PermissionEx" in generator and "S-1-15-2-1" in generator and "S-1-15-2-2" in generator


def test_security_and_release_gates() -> None:
    server = read("app/backend/server.py")
    frontend = read("app/frontend/app.js")
    build = read("packaging/scripts/build_desktop.ps1")
    assert "X-App-Token" in server and "authorize_write" in server and "Origin" in server
    assert "X-App-Token" in frontend
    assert "missing Fixed WebView2 Runtime" in build and "missing offline ffmpeg" in build
    assert "CertificateThumbprint" in build and "Get-FileHash" in build
    assert "Find-SignTool" in build
    assert "verify /pa /all /v" in build and "Get-AuthenticodeSignature" in build
    assert 'Where-Object { $_.FullName -ne $ChecksumFile }' in build
    assert "export_diagnostics" in server and "redact_sensitive" in read("desktop/diagnostics.py")
    launcher = read("desktop/launcher.py")
    assert "focus_existing_window" in launcher and "window.events.closing" in launcher and "TASKS.pause" in launcher


def test_github_artifact_signing_contract() -> None:
    workflow = read(".github/workflows/sign-msi-azure.yml")
    assert "permissions:" in workflow and "id-token: write" in workflow and "contents: write" in workflow
    assert "azure/login@v3" in workflow and "azure/artifact-signing-action@v2" in workflow
    assert "files-folder-filter: msi" in workflow and "file-digest: SHA256" in workflow
    assert "timestamp-rfc3161: http://timestamp.acs.microsoft.com" in workflow
    assert "Get-AuthenticodeSignature" in workflow and "verify /pa /all /v" in workflow
    assert "gh release upload" in workflow and "--clobber" in workflow


def test_desktop_prompts_have_no_mojibake_markers() -> None:
    content = read("desktop/launcher.py") + read("packaging/wix/Product.wxs") + read("app/backend/server.py")
    for marker in ("銆", "鈥", "俓", "宸插", "搴旂"):
        assert marker not in content


def test_windows_abi_uses_native_bool_and_handle_types() -> None:
    launcher = read("desktop/launcher.py")
    assert "WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)" in launcher
    assert "CreateMutexW.restype = wintypes.HANDLE" in launcher
    assert "ctypes.c_bool" not in launcher


def test_wix_generator_handles_deep_webview_tree() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        dist = Path(tmp) / "dist"
        webview = dist / "_internal" / "packaging" / "third_party" / "webview2-fixed-runtime"
        webview.mkdir(parents=True)
        (dist / "Bilibili Video and Scripts Downloader.exe").write_bytes(b"MZ")
        (webview / "msedgewebview2.exe").write_bytes(b"MZ")
        output = Path(tmp) / "AppFiles.wxs"
        subprocess.run([sys.executable, str(ROOT / "packaging" / "scripts" / "generate_wix_files.py"), str(dist), str(output)], check=True)
        ET.parse(output)
        content = output.read_text(encoding="utf-8")
        assert "WebView2RuntimeAcl" in content and "MainExecutable" in content
