# Windows Desktop Build

The release target is Windows 10 22H2 / Windows 11 x64. The desktop host uses pywebview with Edge Chromium, a random `127.0.0.1` port, a per-instance API token, and a Fixed Version WebView2 Runtime.

## Required offline payloads

1. Extract the complete Microsoft Fixed Version WebView2 x64 CAB with `expand.exe` into `packaging/third_party/webview2-fixed-runtime`.
2. Place a redistributable static x64 FFmpeg build at `packaging/third_party/ffmpeg/ffmpeg.exe` and include its license/source-offer files.
3. Keep `tools/yt-dlp.exe` at its existing location.

Microsoft documents that Fixed Version binaries add more than 250 MB and that Windows 10 requires App Container read/execute ACLs for runtime versions 120 and newer:

- https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution
- https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/evergreen-vs-fixed-version

## Build

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\scripts\build_desktop.ps1
```

The build is intentionally blocked if FFmpeg, Fixed WebView2, PyInstaller, pywebview, or WiX is unavailable. A successful build creates an onedir application under `app-dist`, an MSI and SHA-256 file under `release`, and a build manifest beside the executable.

The build script first checks `BILI_BUILD_TOOLS_ROOT`, then searches ancestor directories for `.build-tools/dotnet/dotnet.exe`. This supports a project-private .NET/WiX toolchain without changing the machine-wide PATH.

## Signing

Pass an Authenticode certificate thumbprint at build time. No private key or certificate password belongs in the repository.

```powershell
.\packaging\scripts\build_desktop.ps1 -CertificateThumbprint YOUR_THUMBPRINT
```

For Azure Artifact Signing through GitHub Actions and the free SignPath Foundation option for eligible public open-source projects, see `AUTHENTICODE_SIGNING.md`.

## Verification

```powershell
python app\tests\run_tests.py
python tests\run_desktop_tests.py
.\packaging\scripts\verify_installer.ps1 -Msi .\release\Bilibili*.msi
```

Complete `WINDOWS_SANDBOX_ACCEPTANCE.md` on clean Windows 10 22H2 x64 and Windows 11 x64 VMs before signing off a release.
