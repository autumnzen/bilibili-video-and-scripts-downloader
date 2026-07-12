# Offline third-party payloads

Release builds are blocked until these exact paths exist:

- `ffmpeg/ffmpeg.exe` plus the matching FFmpeg license files.
- `webview2-fixed-runtime/msedgewebview2.exe` and the complete extracted Microsoft Fixed Version Runtime x64 tree.

Do not commit cookies, downloads, logs, private signing keys, or browser profiles here. Fixed WebView2 packages must be extracted with `expand.exe`, not File Explorer. Windows 10 installations also require read/execute ACLs for App Container SIDs as described by Microsoft.

