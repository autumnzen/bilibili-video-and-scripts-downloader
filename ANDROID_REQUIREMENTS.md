# Bilibili Video and Scripts Downloader for Android

## 1. 文档信息

| 项目 | 内容 |
| --- | --- |
| 文档类型 | Android 产品与工程需求规格说明书 |
| 文档版本 | 1.0 |
| 对齐版本 | Web / Windows 1.0.1 |
| 目标平台 | Android 手机、平板与可折叠设备 |
| 建议包名 | `io.github.autumnzen.bilidownloader` |
| 最低版本 | Android 8.0，API 26 |
| 目标版本 | 构建时最新稳定 Android SDK |
| 默认语言 | 简体中文，架构预留多语言资源 |

本文档定义 Android 端的产品功能、技术架构、交互、数据、安全、测试与发布要求。Android 端应复用既有 Web/Windows 产品模型，但必须遵循 Android 应用沙箱、后台任务、通知和存储规范。

## 2. 产品目标

用户在 Android 设备输入或分享 B站链接后，可以在本地完成：

1. 解析视频、番剧、影视、纪录片及分 P 信息。
2. 检测登录状态，并通过扫码、手机验证码、账号流程、Cookie 文件或手动 Cookie 建立登录态。
3. 获取当前账号依法可访问的清晰度、音频与官方字幕资源。
4. 下载独立视频流和音频流，支持 Range 分片、暂停、继续、重试和断点续传。
5. 在设备端合并音视频，生成 MP4 或 MP3。
6. 获取官方字幕并输出 JSON、SRT、TXT 和 Markdown 台本。
7. 无官方字幕时，由用户主动启用本地 ASR fallback。
8. 输出媒体、字幕、台本、metadata 与脱敏日志。
9. 在前台、后台和通知栏持续展示真实任务状态。

所有 Cookie、链接、媒体、字幕、台本和日志默认只保存在本机，不上传到产品自有服务器或其他第三方分析服务。

## 3. 产品边界

### 3.1 必须支持

- BV、av、`b23.tv`、移动端分享链接、带参数链接。
- `ep`、`ss` 等 PGC/番剧入口及多集选择。
- 当前 P、指定分 P、全部分 P。
- 公开视频以及当前登录账号具备播放和下载访问权的资源。
- 官方字幕、字幕转台本、可选本地 ASR。
- MP4、MP3 输出。
- 手机、平板、横竖屏和可折叠设备响应式布局。

### 3.2 明确不支持

- 绕过 DRM、付费、会员、地区、年龄、风控、验证码或版权限制。
- 解密其他 Android 应用的 Cookie 数据库或规避系统沙箱。
- 在日志、崩溃报告或通知中输出完整 Cookie、密码、短信码或 CSRF Token。
- 未经用户明确操作读取剪贴板、浏览器数据、相册或全部文件。
- 将密码持久化到 Room、DataStore、日志或备份文件。

平台接口、资源可用性与账号权限由 B站控制。产品只能使用用户当前会话被服务端合法授予的资源地址。

## 4. 技术架构

### 4.1 推荐技术栈

- Kotlin。
- Jetpack Compose + Material 3。
- Navigation Compose。
- ViewModel + StateFlow + 单向数据流 UDF。
- Kotlin Coroutines。
- OkHttp，用于 API、Range 和流式下载。
- Room，用于任务、分片和结果索引。
- DataStore，用于非敏感设置。
- Android Keystore + AES-GCM，用于 Cookie 和会话密钥。
- WorkManager，用于可延期、可恢复任务。
- 用户主动下载优先使用 user-initiated data transfer job；不支持时使用前台服务或长任务 Worker。
- Media3、MediaMuxer 或受控原生媒体模块，用于封装和媒体输出。
- Storage Access Framework，用于用户选择输出目录。

Compose 界面必须使用不可变 UI State 和事件上行模型，页面不得直接操作 Repository。后台下载需要根据 Android 版本选择用户发起的数据传输任务或前台执行机制，不能依赖普通后台 Service 长期存活。

### 4.2 模块边界

```text
app
├─ ui
│  ├─ home
│  ├─ login
│  ├─ parser
│  ├─ download
│  ├─ task
│  ├─ result
│  └─ settings
├─ domain
│  ├─ auth
│  ├─ media
│  ├─ subtitle
│  ├─ transcript
│  └─ task
├─ data
│  ├─ bilibili
│  ├─ cookie
│  ├─ database
│  ├─ files
│  └─ settings
├─ download
│  ├─ planner
│  ├─ range
│  ├─ worker
│  ├─ merger
│  └─ verifier
├─ asr
├─ security
└─ diagnostics
```

### 4.3 核心接口

- `LoginProvider`：扫码、账号挑战流程、Cookie 文件、手动 Cookie。
- `SessionStore`：加密保存、读取、验证、注销和迁移登录态。
- `VideoResolver`：链接标准化、短链跳转、UGC/PGC 元数据解析。
- `PlayUrlProvider`：按账号、清晰度、CID/EP 获取音视频流。
- `SubtitleProvider`：字幕轨道发现与下载。
- `DownloadEngine`：Range、单流 fallback、分片校验、暂停和恢复。
- `MediaMerger`：MP4 封装、MP3 导出与结果校验。
- `TranscriptGenerator`：字幕清洗、SRT、TXT、MD。
- `AsrEngine`：可插拔本地 ASR。
- `TaskRepository`：任务状态唯一真相源。

## 5. 信息架构与导航

底部导航建议包含：

1. **下载**：链接输入、解析结果与下载设置。
2. **任务**：运行中、暂停、失败和历史任务。
3. **文件**：媒体、字幕、台本和日志结果。
4. **我的**：登录中心、网络、存储与应用设置。

平板和横屏使用 Navigation Rail 或双栏布局。任务详情在大屏中作为右侧详情面板展示，不应无限纵向堆叠。

## 6. 首页与链接输入

### 6.1 输入方式

- 手动输入或粘贴链接。
- 接收 Android Sharesheet 的 `ACTION_SEND` 文本。
- 从剪贴板粘贴必须由用户点击按钮触发。
- 支持从 B站 App 分享到本应用。
- 自动去除分享文案，只保留可识别 URL。

### 6.2 输入状态

- 等待输入。
- 正在规范化链接。
- 正在解析短链。
- 正在验证登录。
- 正在解析视频。
- 解析完成。
- 需要用户处理。
- 解析失败。

输入新链接或点击重新解析时，必须原子化重置上一个任务的进度、速度、剩余时间、分片数、流程步骤和结果按钮，防止跨任务状态污染。

## 7. 登录中心

### 7.1 登录状态

- 未登录。
- 正在验证。
- 已登录。
- Cookie 已导入但未验证。
- 正在发送手机验证码。
- 手机验证码已发送。
- 正在验证手机验证码。
- 登录可能过期。
- 需要验证码或短信验证。
- 权限不足。
- 登录失败。

登录成功后显示昵称、头像、UID、会员状态、登录方式、登录时间和脱敏 Cookie 摘要。

### 7.2 扫码登录

- 使用 B站官方二维码生成和轮询接口。
- 二维码在本地绘制，不上传到中间服务器。
- 状态包括等待扫码、已扫码待确认、登录成功、二维码过期和网络失败。
- 二维码生成与轮询必须复用同一网络路由和会话。
- 登录成功后提取 Cookie、加密保存并立即调用登录态接口验证。

### 7.3 账号流程

- 提供账号、密码输入和显示/隐藏密码按钮。
- 密码只存在于当前内存流程，页面退出、进程回收或登录结束后立即清除。
- 支持验证码、Geetest、短信验证和二次验证的可插拔 Challenge UI。
- 当官方账号密码接口不允许第三方客户端使用时，应明确引导用户改用扫码或 Cookie，不得模拟绕过安全挑战。

### 7.4 手机验证码登录

- 手机验证码登录作为独立正式登录方式，与扫码、账号密码、Cookie 文件和手动 Cookie 并列展示。
- 使用 B站官方允许客户端使用的国家/地区区号、手机号、验证码发送、验证码登录和登录态换取接口；接口必须封装在 `SmsLoginProvider`，不得把端点和响应解析散落在 UI 层。
- 首屏包含国家/地区区号选择器、手机号输入框、“获取验证码”按钮和隐私提示。
- 手机号仅允许数字及必要格式字符，提交前规范化；日志、通知、metadata 和错误报告中只显示脱敏号码，例如 `138****1234`。
- 获取验证码前如官方要求 Geetest、图形验证码、行为验证或其他 Challenge，必须先进入官方验证流程；验证未完成时不得重复调用短信接口。
- 验证码输入使用 4–8 位数字键盘，根据官方返回长度动态限制；验证码只存在于当前内存状态，登录结束、页面退出或应用进程回收后不得恢复。
- 发送成功后启动服务端返回值优先的倒计时；未返回时默认 60 秒。倒计时内禁用重复发送，但允许修改手机号后明确重置流程。
- 状态反馈至少包括：正在连接、正在进行安全验证、正在发送验证码、验证码已发送、正在验证、登录成功、验证码错误、验证码过期、发送过于频繁、需要其他验证和网络失败。
- 登录成功后自动提取并加密保存 Cookie，立即调用登录态接口获取昵称、头像、UID 和会员状态；只有登录态验证成功后才显示“已登录”。
- 登录成功的 `login_method` 固定记录为 `sms`，不得记录手机号全文、验证码或接口返回的敏感 Token。
- 应用不得申请读取短信权限，不得扫描系统短信或后台自动提取验证码。可使用 Android 官方 SMS Retriever/User Consent API 的前提是官方短信格式满足要求且用户明确同意；首版默认仅支持用户手动输入。
- 用户取消、验证码失效或 Challenge 失败后，清除验证码、临时 Token、Challenge Key 和内存中的手机号原文，仅保留脱敏 UI 状态。
- 当官方短信登录接口不允许第三方客户端使用或返回风险限制时，明确提示改用扫码登录，不得伪造客户端参数、设备证明或绕过风控。

### 7.5 Cookie 导入

Android 普通应用不能直接读取 Chrome、Edge、Firefox 或 B站 App 的私有 Cookie 数据库。Android 端的“浏览器导入”应实现为：

- 用户通过 SAF 主动选择 Netscape Cookie 文件。
- 用户通过系统分享将 Cookie 文件发送到本应用。
- 手动粘贴 Cookie 作为兜底。
- 只解析 `.bilibili.com` 和 `bilibili.com` 数据。
- 导入完成后立即删除临时副本并验证登录态。

不得请求 Root、辅助功能服务或调试接口读取其他应用数据。

### 7.6 手动 Cookie

- 多行暗文输入框。
- 验证、保存和清空按钮。
- 保存前展示域名范围与隐私说明。
- 完整 Cookie 不得回显；只展示键名和局部掩码。

## 8. 视频解析

解析结果至少包含：

- 标题、UP 主、封面、时长。
- BV、AV、CID、EP/Season 标识。
- 分 P/剧集列表和当前选择。
- 可用视频清晰度、编码、HDR/Dolby 标志。
- 可用音频质量。
- 字幕轨道数量和语言。
- 预估视频大小与台本大小。
- 登录需求、会员/付费/地区提示。
- 资源类型：UGC、PGC、课程、合集或未知。

封面必须通过受控图片代理或带正确 Referer 的本地请求加载，并设置磁盘缓存、失败占位图和重试。不能直接把需要防盗链请求头的 URL 交给无头部的图片组件。

## 9. 下载设置

### 9.1 默认值

- 清晰度：自动最佳。
- 分 P：当前 P；多集解析后允许全部选择。
- 下载字幕：开启。
- 生成台本：开启。
- ASR fallback：关闭。
- 断点续传：开启。
- 并发分片：4。
- 分片大小：8 MB。
- 输出格式：MP4。
- 保留原始流：关闭，开发/诊断模式可开启。
- 覆盖已有文件：关闭。

### 9.2 输出目录

- 使用 `ACTION_OPEN_DOCUMENT_TREE` 让用户选择目录。
- 调用 `takePersistableUriPermission` 保存持久 URI 权限。
- 显示可读目录名称，不暴露不可读的原始 URI 字符串。
- “设为默认”和“恢复默认”状态互斥。
- 当前默认目录用从属标签展示，不增加多余边框。
- URI 权限失效时阻止任务启动并引导重新选择，不静默写回私有目录。

## 10. 下载引擎

### 10.1 流处理

- 视频流和音频流分别下载和落盘。
- 单流失败不得删除另一条已成功流。
- 每个分 P、每种流必须使用独立状态和分片目录。
- 分片目录键至少包含任务 ID、分 P ID、流类型和稳定流指纹。
- 不得按全局 `video`/`audio` 目录复用不同分 P 分片。

推荐目录：

```text
files/tasks/{taskId}/
├─ raw/
│  ├─ P1_video.m4s
│  └─ P1_audio.m4s
├─ chunks/
│  ├─ P1_video_{fingerprint}/
│  └─ P1_audio_{fingerprint}/
├─ state/
├─ subtitles/
├─ output/
├─ logs/
└─ metadata.json
```

### 10.2 Range 与断点续传

- 使用 `Range: bytes=start-end`。
- 校验 HTTP 206、Content-Range、Content-Length 和实际字节数。
- 服务端不支持 Range 时切换单流顺序下载。
- 每片完成后以事务方式更新 Room 和状态文件。
- 状态版本、总大小、分片大小、流指纹不匹配时，旧分片不得标记为完成。
- 组装前逐片校验长度，组装后校验总大小。
- 失败重试使用指数退避和随机抖动。
- 流 URL 过期时重新获取地址，而不是从零删除有效分片。

### 10.3 任务操作

- 开始。
- 暂停。
- 继续。
- 取消但保留已完成分片。
- 取消并清理，需要二次确认。
- 重试失败部分。
- 重新合并。
- 重新生成台本。

## 11. Android 后台执行

- 用户点击下载后立即创建持久任务记录。
- 下载开始时显示前台通知，包含标题、总进度、速度、暂停/继续和取消。
- Android 13 及以上在需要通知前请求 `POST_NOTIFICATIONS`；拒绝后解释后台体验限制。
- Android 14 及以上声明正确的前台服务类型和权限。
- Android 16 及以上优先评估 user-initiated data transfer job，避免长任务耗尽普通 JobScheduler 配额。
- 应用被系统回收后，任务可以从 Room 和分片状态恢复。
- 重启设备后的自动恢复必须遵从用户设置，默认不自动使用移动数据继续大文件任务。

## 12. 网络策略

- 支持跟随系统代理、强制直连和自定义 HTTP 代理。
- 自定义代理仅接受用户主动输入，不保存代理密码明文。
- 扫码期间锁定网络路由，不因网络变化把官方超时误报为二维码过期。
- Wi-Fi/移动网络切换时暂停新分片，确认网络稳定后继续。
- 支持“仅 Wi-Fi 下载”“漫游时暂停”“低电量暂停”。
- 默认连接超时、读取超时和整体调用超时分别配置。
- TLS 证书错误不得忽略或使用全信任 TrustManager。

## 13. 媒体合并与导出

- 视频和音频完成后进入校验阶段。
- 优先采用不重新编码的 MP4 remux，避免耗电和画质损失。
- Media3/MediaMuxer 不支持输入组合时，可使用经过许可证审查的原生媒体组件 fallback。
- MP3 输出需要提取音轨并按选择的编码策略导出。
- 合并过程必须支持进度、取消和失败重试。
- 输出后通过 MediaExtractor/Media3 验证音视频轨道、时长和可播放性。
- 最终文件先写入临时文件，验证成功后再原子化发布到用户选择的 SAF 目录。

## 14. 字幕、台本与 ASR

### 14.1 官方字幕

- 发现全部字幕轨道、语言和 AI/人工标志。
- 用户可选择自动、中文、英文或指定轨道。
- 保存原始 JSON 和标准 SRT。
- 处理空字幕、重复时间段、HTML 实体和异常时间戳。

### 14.2 台本

- `transcript.txt`：纯文本。
- `transcript.md`：标题、视频信息、时间戳段落。
- 用户可选择不显示、段落级或每句时间戳。
- metadata 记录字幕来源、语言、条目数与生成时间。

### 14.3 ASR fallback

- 默认关闭，仅在无官方字幕时提示。
- 模型必须由用户主动下载，并显示大小、语言、性能和存储需求。
- 默认本地推理，不上传音频。
- 支持取消、模型清理和低内存保护。
- 输出 `asr.txt`、`asr.srt` 和 `asr.md`。
- ASR 结果必须标注为机器识别，不能伪装成官方字幕。

## 15. 任务状态与进度

任务状态机：

```text
IDLE -> VALIDATING_LOGIN -> RESOLVING -> READY
READY -> QUEUED -> FETCHING_STREAMS -> DOWNLOADING
DOWNLOADING -> VERIFYING -> MERGING -> VERIFYING_OUTPUT
VERIFYING_OUTPUT -> FETCHING_SUBTITLE -> GENERATING_TRANSCRIPT
GENERATING_TRANSCRIPT -> ASR_OPTIONAL -> EXPORTING -> COMPLETED
任意运行态 -> PAUSED / WAITING_USER / FAILED / CANCELLED
```

界面至少展示：

- 当前阶段和用户可理解的说明。
- 总进度环。
- 当前文件、当前分 P 和总体集数。
- 已完成/总分片。
- 即时速度和移动平均速度。
- 剩余时间，样本不足时显示“计算中”。
- 当前重试次数和最近错误。
- 字幕、台本与合并状态。
- 预估大小和实际输出大小。

速度、剩余时间和分片计数必须来自下载引擎实时数据；任务完成后不得继续显示旧速度。

## 16. UI/UX 要求

- 风格干净、克制、层级清晰，不使用营销式 Hero。
- 首页首先展示可操作的链接输入，而不是功能说明。
- 卡片圆角统一，建议 8 dp；禁止卡片嵌套卡片。
- 使用 Material 图标和 Tooltip/ContentDescription。
- 任务进度、事件日志、工作流程保持独立区块和统一边框语言。
- 动效用于状态过渡、进度和操作反馈，不使用持续高耗电装饰动画。
- 尊重系统“移除动画”与省电模式。
- 所有文本支持系统字体缩放至 200%，不得遮挡或溢出。
- 触控目标不小于 48 dp。
- 支持 TalkBack、键盘导航、深色模式和高对比度。
- 下载操作必须具有明确的成功、失败、恢复建议和下一步入口。

## 17. 结果页

- 播放视频。
- 打开系统输出目录。
- 分享视频、字幕或台本。
- 打开台本。
- 查看脱敏日志。
- 导出 metadata。
- 重试失败部分。
- 重新合并。
- 重新生成台本。
- 清理原始流和分片。

按钮状态必须根据实际文件存在性启用；不得出现按钮可点击但文件不存在的情况。

## 18. 本地数据模型

### 18.1 DownloadTask

- `id`
- `sourceUrl`
- `normalizedUrl`
- `resourceType`
- `title`
- `coverUrl`
- `status`
- `stage`
- `totalProgress`
- `selectedParts`
- `quality`
- `outputFormat`
- `outputTreeUri`
- `createdAt`、`updatedAt`、`completedAt`
- `loginMethod`：枚举值为 `qr`、`password`、`sms`、`cookie_file`、`manual_cookie` 或 `anonymous`
- `cookieIsLogin`
- `errorCode`、`errorMessage`

### 18.2 StreamState

- `taskId`
- `partId`
- `kind`
- `stableFingerprint`
- `urlExpiresAt`
- `totalBytes`
- `downloadedBytes`
- `chunkSize`
- `chunkCount`
- `completedChunks`
- `stateVersion`

### 18.3 Metadata

`metadata.json` 至少记录：

- 应用版本、Android 版本和设备 ABI。
- 原始链接和规范化标识。
- 标题、UP 主、BV/AV/CID/EP。
- 登录方式和 `cookie_is_login`，不记录 Cookie 内容。
- 清晰度、编码、音频质量。
- 字幕来源和台本来源。
- 文件清单、大小和 SHA-256。
- 各阶段耗时、重试次数和最终状态。

## 19. 安全与隐私

- Cookie 使用 Android Keystore 保护的 AES-GCM 密钥加密。
- 禁止 `android:allowBackup="true"` 备份会话密文；如启用备份，必须排除会话、任务临时文件和日志。
- 密码、验证码和短信码使用不可持久化 UI State，并在流程结束时清零引用。
- 日志统一经过 `SensitiveRedactor`，覆盖 Cookie、密码、Token、手机号、UID、代理凭据和 URL 敏感参数。
- 导出诊断包前再次脱敏，并展示将包含的文件列表。
- WebView 仅在官方验证确需时使用，禁用任意文件访问和不受控 JavaScript Bridge。
- Deep Link 和 Sharesheet 输入必须经过 URL 白名单、长度限制和协议校验。
- 所有导出文件名清洗路径分隔符、控制字符和保留名称。
- 不使用明文 HTTP 访问账号和资源接口，代理场景除外但必须明确告知风险。

## 20. 权限要求

基础权限：

- `INTERNET`
- `ACCESS_NETWORK_STATE`
- `FOREGROUND_SERVICE`
- 与目标 SDK 对应的数据同步前台服务权限
- Android 13+ 的 `POST_NOTIFICATIONS`，运行时按需申请

不应申请：

- `MANAGE_EXTERNAL_STORAGE`
- 无业务必要的通讯录、电话、短信、定位、相机和麦克风权限
- `QUERY_ALL_PACKAGES`

扫码登录展示二维码不需要相机权限；由用户使用另一台设备或同设备 B站 App 完成确认。若未来增加扫码识别，必须作为独立可选功能按需申请相机权限。

## 21. 错误模型

错误应归一化为稳定代码：

- `NETWORK_UNREACHABLE`
- `PROXY_UNAVAILABLE`
- `LOGIN_EXPIRED`
- `LOGIN_CHALLENGE_REQUIRED`
- `SMS_SEND_THROTTLED`
- `SMS_CODE_INVALID`
- `SMS_CODE_EXPIRED`
- `PERMISSION_DENIED`
- `REGION_RESTRICTED`
- `RESOURCE_NOT_FOUND`
- `PLAYURL_EXPIRED`
- `RANGE_UNSUPPORTED`
- `CHUNK_SIZE_MISMATCH`
- `STORAGE_PERMISSION_LOST`
- `STORAGE_FULL`
- `MERGE_UNSUPPORTED`
- `MERGE_FAILED`
- `SUBTITLE_UNAVAILABLE`
- `ASR_MODEL_MISSING`
- `TASK_CANCELLED`

每个错误必须包含用户文案、技术原因、是否可重试和推荐恢复操作。HTTP 412 不得统一解释为登录失败；需要结合接口、路由、Cookie 与平台返回判断。

## 22. Checkpoints

### 22.1 启动检查

1. APK 完整性和应用版本。
2. Room 数据库迁移。
3. Keystore 与 Cookie 解密。
4. 输出目录 URI 权限。
5. 可用空间。
6. 网络与代理。
7. 媒体合并能力。
8. ASR 模型状态。

### 22.2 登录检查

1. 官方登录接口可达。
2. 手机验证码发送前 Challenge 状态正确。
3. 验证码发送频率和倒计时正确。
4. 手机验证码登录结果成功换取 Cookie。
5. Cookie 加密存储正常。
6. 登录态接口返回。
7. 昵称、UID、会员状态和头像。
8. metadata 正确记录 `login_method=sms`。
9. 日志无手机号全文、验证码或明文敏感字段。

### 22.3 解析检查

1. 输入规范化。
2. 短链最终地址。
3. UGC/PGC 类型识别。
4. 视频信息和封面。
5. 分 P/剧集。
6. 清晰度和音频轨道。
7. 字幕轨道。
8. 大小预估。

### 22.4 下载检查

1. 登录态再次验证。
2. 输出 URI 可写。
3. 流 URL 与有效期。
4. Range 能力。
5. 独立分片目录。
6. 分片实际大小。
7. 流总大小。
8. 音视频合并。
9. 输出轨道和时长。
10. 字幕与台本。
11. metadata 与日志。
12. SAF 最终导出。

## 23. 测试要求

### 23.1 单元测试

- URL 解析与分享文案清洗。
- Cookie 域名过滤、加密和脱敏。
- 手机号规范化和脱敏。
- 手机验证码倒计时、重复发送和状态机。
- `sms` 登录方式与 metadata 映射。
- UGC/PGC 数据映射。
- Range 分片规划与边界。
- 不同分 P 同尺寸流隔离。
- 旧状态版本失效。
- 暂停、继续、取消和重试状态机。
- 字幕格式转换。
- 文件名清洗。
- 错误归一化。

### 23.2 集成测试

- 官方扫码状态流 MockWebServer 测试。
- 手机验证码发送、Challenge、错误码、过期和成功登录 MockWebServer 测试。
- 手机验证码流程不持久化手机号原文、验证码和临时 Token 的安全测试。
- 短链、BV、av、ep、ss 解析。
- Range 支持与不支持服务器。
- URL 过期后刷新并续传。
- 音频成功、视频失败后恢复。
- SAF URI 权限失效。
- 存储空间不足。
- 进程被杀后任务恢复。
- Media3/MediaMuxer 合并与结果验证。

### 23.3 UI 测试

- 手机 360×800、常规 412×915。
- 平板 800×1280。
- 横屏和折叠态。
- 字体 100%、150%、200%。
- 深色模式、高对比度和 TalkBack。
- 任务进度区无重叠、截断和越界。
- 新链接解析时旧任务 UI 完整重置。

### 23.4 端到端验收

至少覆盖：

1. 未登录公开视频：解析、下载、合并、字幕、台本和导出。
2. 扫码登录后高清视频。
3. 手机验证码登录、登录态验证和会话恢复。
4. 手机验证码错误、过期、频控和 Challenge 恢复路径。
5. 多分 P 全集下载。
6. PGC 资源的权限提示和合法下载路径。
7. 无字幕视频与 ASR fallback。
8. 网络中断、应用退后台、进程回收和继续下载。
9. 更改输出目录与恢复默认。
10. Android 8、10、13、14、15、16 的代表性设备或模拟器。

## 24. 性能指标

- 冷启动至首页可交互：中端设备不超过 2.5 秒。
- 普通链接解析：网络正常时 P50 不超过 3 秒。
- 进度 UI 刷新：2–4 Hz，避免每字节触发重组。
- 下载引擎额外内存：单分片流式处理，不把完整分片集合载入内存。
- 合并优先 remux，避免无必要转码。
- 任务历史 1,000 条时列表滚动保持流畅。
- 日志默认轮转，总量上限可配置，默认 20 MB。

## 25. 构建与发布

- Gradle Kotlin DSL 和 Version Catalog。
- Debug、Internal、Release 三种构建类型。
- Release 启用 R8、资源压缩和基线 Profile。
- APK/AAB 使用 Android App Signing；签名密钥不得进入 Git。
- CI 执行 lint、单元测试、Compose UI 测试、依赖漏洞扫描和 Release 构建。
- 生成 SBOM、版本说明和 SHA-256。
- 第三方原生库必须记录许可证、源码地址、版本和 ABI。
- 发布前执行 Play Integrity/签名检查不应影响本地离线核心功能。

## 26. 迁移与跨端一致性

- metadata、字幕和台本格式与 Web/Windows 保持兼容。
- Android 可以导入其他端导出的脱敏设置，但不得导入明文密码。
- Cookie 导入必须重新验证，不因来自可信设备而跳过登录检查。
- Range 状态版本独立管理，不直接复用 Windows 文件路径。
- 产品文案、任务阶段、错误代码和结果命名应建立跨端共享字典。

## 27. 交付物

- Android Studio 工程。
- Debug APK、签名 Release AAB/APK。
- 架构决策记录 ADR。
- API 数据模型与错误码文档。
- Room Schema 和迁移测试。
- UI 设计稿和 Compose 组件规范。
- 自动化测试报告。
- 隐私说明、第三方许可证和 SBOM。
- 发布、回滚和崩溃诊断手册。

## 28. Definition of Done

Android 版本只有在以下条件全部满足时才可标记完成：

1. 核心解析、登录、下载、合并、字幕和台本流程通过端到端测试。
2. Range 分片不存在跨任务、跨分 P 复用错误。
3. 应用退后台、进程回收和设备重启后可按策略恢复。
4. Cookie 经过 Keystore 加密，密码和验证码没有持久化痕迹。
5. SAF 输出、默认目录和权限失效恢复可用。
6. 所有状态字段来自真实任务数据，不使用伪进度。
7. 手机、平板、横屏、字体放大和 TalkBack 无阻断问题。
8. Android 目标版本的后台执行、通知和前台服务规则通过验证。
9. APK/AAB 签名、依赖许可证、SBOM 和隐私文档齐全。
10. 不包含绕过 DRM、付费、风控或系统沙箱的实现。

## 29. Android 官方设计依据

- Compose UI Architecture：<https://developer.android.com/develop/ui/compose/architecture>
- Long-running workers：<https://developer.android.com/develop/background-work/background-tasks/persistent/how-to/long-running>
- Storage Access Framework：<https://developer.android.com/training/data-storage/shared/documents-files>
- Media3：<https://developer.android.com/media/media3>
