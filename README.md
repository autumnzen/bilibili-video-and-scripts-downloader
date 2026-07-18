# Bilibili Video and Scripts Downloader for Android

一个本地运行的 Android 视频、字幕与台本任务工具。应用只向 B站官方域名和资源 CDN 发起请求；Cookie、媒体、字幕、台本与任务记录保存在设备本地。

## 已实现

- Jetpack Compose + Material 3 单向状态界面，采用统一的 20dp 模块网格、任务时间线、全屏登录中心与自适应启动图标，支持 Android Sharesheet。
- BV、av、`b23.tv`、`ep`、`ss` 链接识别，UGC/PGC 分流解析。
- 多 P / 多集资源支持单集、多选和全选，并通过 WorkManager 按顺序下载、独立命名和断点恢复。
- 扫码登录、B站官方登录页手机验证码流程、手动 Cookie 验证。
- Android Keystore + AES-GCM 会话加密；日志、Cookie 和手机号统一脱敏。
- 当前账号权限下的 DASH 音视频流发现；UGC 使用 WBI 签名播放接口，PGC 使用官方 Web 播放接口；试看流会明确阻止，不绕过 DRM、会员、地区或版权限制。
- Range 能力预检、并发分片、断点复用、主备 CDN、指数退避；服务端忽略 Range 时自动降级为可续传单流下载。
- Web 播放接口与媒体 CDN 使用一致的 Desktop Chrome UA、精确资源页 Referer，并自动尝试有/无 Origin 两种合法防盗链上下文。
- WorkManager 前台下载、实时通知、进度/速度/分片状态。
- `MediaMuxer` 本地 MP4 合并，SAF 输出目录。
- 官方字幕下载，JSON/SRT/TXT/Markdown 台本生成。
- Room 任务/分片状态模型与 Gradle CI。

本地 ASR 采用可插拔边界，首版默认关闭；模型体积、设备能力与用户明确授权满足后再启用。平台未向第三方客户端开放的账号密码或短信接口不会通过伪造设备参数实现。

## 构建

需要 JDK 17 和 Android SDK 36：

```powershell
.\gradlew.bat testDebugUnitTest lintDebug assembleDebug
```

Debug APK：`app/build/outputs/apk/debug/app-debug.apk`

## 安全边界

- 不读取其他应用私有 Cookie，不申请短信读取权限。
- 不记录密码、短信验证码、完整 Cookie 或 CSRF Token。
- 不绕过 DRM、付费、会员、地区、年龄、风控、验证码或版权限制。
- 仅下载用户当前会话被服务端合法授予的资源。

完整产品与工程要求见 [ANDROID_REQUIREMENTS.md](ANDROID_REQUIREMENTS.md)。

## 视觉与架构参考

- Google `Now in Android`：Compose 单向状态、自适应信息架构与组件化设计。
- `Seal`：移动下载器的短操作路径、任务反馈与 Material 3 状态表达。
- `LibreTube`：内容预览、下载任务和 Material 3 Expressive 的层级处理。

本项目只参考交互与架构模式，没有复制第三方项目代码或品牌资产。
