# Windows Sandbox / VM Acceptance

- Offline install on clean Windows 10 22H2 x64 and Windows 11 x64.
- Start menu launch with no Python, FFmpeg, Edge, or WebView2 prerequisite installation.
- Single-instance behavior and window focus.
- QR login and manual/browser Cookie import with no plaintext Cookie in files or logs.
- Public, legally accessible video parse/download/resume/merge/subtitle/transcript flow.
- Pause, cancel, restart, and incomplete-task recovery.
- Major upgrade preserves user data and downloads.
- Repair restores application/runtime files.
- Uninstall removes program files and shortcuts while preserving user data by default.
- Optional local-data deletion is explicit and independently confirmed.
- MSI verbose log and application diagnostics contain no secrets.

## Current-machine smoke evidence (2026-07-11)

- [x] PyInstaller onedir launch and visible WebView render on Windows 11 x64.
- [x] Random loopback health endpoint, packaged FFmpeg, and Fixed WebView2 checks.
- [x] Single-instance focus and graceful close/port release.
- [x] Per-user MSI install into `%LOCALAPPDATA%\Programs` and Start menu shortcut creation.
- [x] Installed-copy launch and health checks without the source runtime.
- [x] Silent uninstall removes program files and shortcut while preserving user data.
- [ ] Repeat the matrix above on clean Windows 10 22H2 and Windows 11 x64 VMs.
- [ ] Sign the final MSI with the release Authenticode certificate.
