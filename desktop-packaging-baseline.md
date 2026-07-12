# Desktop Packaging Baseline

| Source | Installed/runtime target | Writable |
|---|---|---|
| `app/frontend` | `_internal/app/frontend` | No |
| `tools/yt-dlp.exe` | `_internal/tools/yt-dlp.exe` | No |
| `packaging/third_party/ffmpeg` | `_internal/tools` | No |
| `packaging/third_party/webview2-fixed-runtime` | `_internal/packaging/third_party/webview2-fixed-runtime` | No |
| settings, encrypted Cookie | `%LOCALAPPDATA%/Bilibili Video and Scripts Downloader` | Yes |
| logs | `%LOCALAPPDATA%/Bilibili Video and Scripts Downloader/logs` | Yes |
| downloads | `%LOCALAPPDATA%/Bilibili Video and Scripts Downloader/downloads` | Yes |
| temporary files | `%LOCALAPPDATA%/Bilibili Video and Scripts Downloader/temp` | Yes |

Legacy `app/data` and `app/downloads` are copied only after explicit confirmation. Existing targets are never overwritten and legacy sources are never deleted automatically.

