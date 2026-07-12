# Release Readiness

## Passed

- Desktop runtime path model and `%LOCALAPPDATA%` user-data separation are implemented.
- Single-instance mutex, random loopback port, graceful server shutdown, and fixed minimum window sizing are implemented.
- DPAPI Cookie storage and desktop write-API instance token are implemented.
- Microsoft Fixed WebView2 Runtime 150.0.4078.65 x64 is bundled as a complete 260-file tree; its executable has a valid Microsoft Authenticode signature.
- FFmpeg 8.1.2 essentials x64 and its GPL license are bundled; the packaged executable runs successfully.
- Python 3.14.5, PyInstaller 6.21.0, pywebview 6.2.1, .NET SDK 8.0.422, and WiX 6.0.2 completed a full build.
- The 44-test application smoke suite and 13 desktop/runtime/installer tests pass.
- PyInstaller onedir and the offline WiX MSI build successfully.
- Final MSI: `release/Bilibili Video and Scripts Downloader-1.0.1-x64.msi` (306,828,012 bytes).
- Final MSI SHA-256: `74DE935E39D85A61CC09DD8E5FBFF9A6F88A1EA479037B3E08A6A7BD894F5EA8`.
- Duplicate-launch focus, active-task close confirmation, and mojibake regression checks are implemented.
- The final onedir executable opens, renders the WebView UI, passes seven runtime health checks, enforces a single instance, and releases its random loopback port on close.
- The final MSI completed a real per-user install, launched successfully from `%LOCALAPPDATA%\Programs`, created its Start menu shortcut, and completed a silent uninstall.
- Uninstall removed program files and shortcuts while preserving settings, image cache, and runtime logs under `%LOCALAPPDATA%\Bilibili Video and Scripts Downloader`.

## Blocking

- The MSI is not Authenticode-signed because no release certificate was supplied. Signing is parameterized; no private key is stored in the repository.
- Clean Windows 10 22H2 and Windows 11 x64 VM install, launch, upgrade, repair, and uninstall verification is still required before public release approval.
- Automated 1440x900, 1920x1010, and 1120x720 browser screenshots remain unavailable because local-browser access was denied by browser policy in this session.
- First-launch migration and interrupted-task recovery still require clean-VM interaction validation.

## Residual Risk

- Platform APIs, QR login, subtitle availability, and downloadable qualities remain controlled by Bilibili.
- Fixed WebView2 increases the offline installer substantially and must be serviced with each release.

The MSI is a complete build artifact, but it is not public-release approved while any blocking item remains.
