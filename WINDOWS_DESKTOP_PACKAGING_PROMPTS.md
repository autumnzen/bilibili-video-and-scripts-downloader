# Bilibili Video and Scripts Downloader
# Windows Desktop App 与离线 MSI 打包 Prompts

## 0. 交付决策

### 推荐路线

保留当前 Python 本地服务与 Web UI，不重写下载、登录、任务与文件管理逻辑；新增一个 Windows 原生桌面宿主，使用 WebView2 显示 `http://127.0.0.1:<随机本地端口>`。交付物为一个 x64 离线 MSI：安装时一次性写入应用、Python 运行时、ffmpeg、前端静态资源和 Fixed Version WebView2 Runtime。

使用 `PyInstaller --onedir` 打包 Python 主程序，再使用 WiX 生成 MSI。不要使用 `--onefile` 作为正式发行物：它每次启动需要解压，难以可靠管理 ffmpeg、WebView2 与日志目录，也不利于升级、修复与企业部署。

### 必须满足的产品约束

- 应用名称统一为 `Bilibili Video and Scripts Downloader`。
- 仅支持 Windows 10 22H2 / Windows 11 x64；安装器明确提示不支持的架构。
- 首次启动、下载、登录、Cookie、视频与台本均本地处理；仍只监听 `127.0.0.1`。
- 安装包可离线安装，不要求用户预装 Python、ffmpeg、浏览器或 WebView2 Runtime。
- 依赖不从安装器静默联网下载；Fixed Version WebView2 Runtime 跟随应用版本更新。
- 安装目录不可写；用户数据、Cookie、日志、下载文件进入 `%LOCALAPPDATA%\Bilibili Video and Scripts Downloader\`。
- 保留平台权限限制：不得实现 DRM 绕过、权限绕过或未授权下载。

### 目标目录

```text
desktop/
  launcher.py                 # 单实例、端口、生命周期、打开窗口
  runtime.py                  # 本地路径、数据迁移、健康检测
  desktop_webview.py          # pywebview / EdgeChromium 窗口宿主
  resources/
    app.manifest
packaging/
  pyinstaller/
    bili_desktop.spec
  wix/
    Product.wxs
    Bundle.wxs
    License.rtf
    assets/
  scripts/
    build_desktop.ps1
    verify_installer.ps1
  third_party/
    ffmpeg/
    webview2-fixed-runtime/
tests/
  test_desktop_runtime.py
  test_installer_contract.py
```

---

## Prompt 01：仓库审计与桌面化基线

```text
你是资深 Windows 桌面应用工程师。请在当前仓库中实际实现桌面化前的基线审计，不要只写说明。

项目是 Python 本地 Web UI，现有入口为 run_app.py，前端资源位于 app/frontend，后端位于 app/backend。请：
1. 梳理启动入口、静态资源、ffmpeg 探测、用户数据、Cookie、下载目录、端口与测试入口；
2. 将所有“相对当前工作目录”的读写改为以应用根目录或用户数据目录为基准；
3. 新增 desktop/runtime.py，集中提供 resource_dir()、user_data_dir()、logs_dir()、downloads_dir()、temp_dir()；
4. 用户数据目录使用 %LOCALAPPDATA%\\Bilibili Video and Scripts Downloader；安装目录不得写入 Cookie、日志和下载文件；
5. 为旧版 app/data、app/downloads 提供一次性迁移策略：不自动删除、不覆盖已有文件、失败可恢复；
6. 写入 desktop-packaging-baseline.md，列出已发现的资源与每个资源在安装包中的目标位置；
7. 新增单元测试，覆盖 frozen/non-frozen 路径、旧数据迁移、目录可写性与默认输出目录。

验收：python -m compileall 通过；现有 smoke suite 全绿；新增运行时测试全绿；从任意工作目录启动都能找到前端、ffmpeg 与用户数据目录。
```

## Prompt 02：Windows 桌面宿主与单实例生命周期

```text
请把当前本地 Web 项目封装为 Windows 桌面应用宿主，实际编写代码与测试。

技术要求：
- 使用 pywebview 的 EdgeChromium 后端承载现有 Web UI；不要引入 Electron，也不要重写前端。
- 新入口 desktop/launcher.py 负责：单实例互斥、选择可用 localhost 随机端口、启动后端、健康探测、创建原生窗口、退出时优雅关闭后端与子进程。
- Web 窗口默认 1440x900，最小 1120x720，标题为 Bilibili Video and Scripts Downloader，禁止浏览器地址栏和外部导航。
- 仅允许导航到当前实例的 127.0.0.1 URL；外链需显式交给系统默认浏览器并在 UI 提示。
- 再次启动时聚焦已有窗口，不允许生成第二个后端实例或占用新端口。
- 启动失败要提供可读错误界面和“打开日志目录”动作；不要静默退出。
- 退出前若存在下载任务，展示原生确认：继续后台下载、暂停并退出、取消退出；默认安全选项为暂停并退出。

验收：连续启动两次仍只有一个进程组；关闭窗口后本地端口释放；应用可在无控制台窗口的情况下启动；现有网页的登录、解析、任务与下载功能保持可用。
```

## Prompt 03：离线依赖与 Fixed WebView2 Runtime

```text
请为 Windows x64 离线发行实现完整依赖封装。不要假设用户机器已安装 Python、ffmpeg 或 WebView2。

要求：
1. 将 Python 解释器和项目依赖用 PyInstaller --onedir 打包为 app-dist/；必须包含 app/frontend、前端 vendor、图标、ffmpeg 二进制及其必要 DLL；
2. 引入 Microsoft WebView2 Fixed Version Runtime x64 到 packaging/third_party/webview2-fixed-runtime；桌面启动前设置 WEBVIEW2_BROWSER_EXECUTABLE_FOLDER 指向该运行时；
3. 写 build manifest（JSON），记录应用版本、Python、ffmpeg、WebView2、PyInstaller 与依赖版本；
4. 启动健康检查必须明确显示：Python runtime、前端资源、ffmpeg、WebView2 runtime、用户数据目录、端口绑定；
5. 缺少或损坏任一依赖时，停止启动并给出“重新修复安装”的准确提示；
6. 不把 Cookie、历史下载或调试日志打包进安装物。

验收：在干净 Windows Sandbox / VM 上，不预装 Python、ffmpeg、WebView2 的前提下可离线启动；所有健康检查通过；ffmpeg 合并任务可用。
```

## Prompt 04：桌面 UI 与交互适配

```text
请把现有 Web UI 完整适配为 Windows 桌面应用的工作台体验，不要制作营销落地页。

要求：
- 保留三栏信息架构：登录中心、下载工作区、任务进度/事件日志/工作流程；将内容区和侧栏滚动独立化，不能遮挡固定状态栏。
- 在桌面窗口顶部实现原生感标题区：应用图标、名称、登录状态、ffmpeg 状态、设置、帮助；不出现浏览器地址栏语义。
- 增加窗口级状态：启动中、离线依赖检查中、任务恢复提示、后台下载中、关闭确认。
- 增加桌面动作：打开输出目录、打开日志目录、复制诊断信息、导出脱敏诊断包。动作必须调用本地受控 API，不拼接 shell 命令。
- 所有卡片使用统一 8-12px 圆角、克制的绿色边框进度动效、可访问焦点态和 reduced-motion 降级；不得出现元素重叠、文字溢出或无限页面延伸。
- 登录已有效时不显示“可能需要登录”；仅在未登录且确实受限时提示“登录可解锁高清”。
- 取消任务保持次级中性按钮外观；执行时才以低饱和状态提示风险。

验收：1440x900、1920x1010、1120x720 三个窗口尺寸截图无重叠；键盘 Tab 可访问主要动作；reduced-motion 下不保留持续动画；现有页面核心操作不丢失。
```

## Prompt 05：MSI 安装器与升级/卸载

```text
请使用 WiX 为 Bilibili Video and Scripts Downloader 制作 Windows x64 离线 MSI，并写出可重复构建脚本。

MSI 要求：
1. 一个 .msi 文件包含主程序、PyInstaller onedir 文件、ffmpeg、Fixed WebView2 Runtime、前端资源、许可证和图标；
2. 安装向导包含欢迎页、安装目录选择、磁盘空间检查、开始菜单快捷方式、桌面快捷方式可选项、卸载入口；
3. 默认 per-user 安装到 %LOCALAPPDATA%\\Programs；管理员模式可选 per-machine 安装到 Program Files；两种模式均不写用户 Cookie 到安装目录；
4. 支持 Major Upgrade：相同 UpgradeCode，正确版本比较，升级不清空用户数据和下载；
5. 卸载默认保留 Cookie、日志和下载，提供明确勾选项“同时删除本地数据”；
6. 所有可执行文件、快捷方式、注册表项和目录必须由 MSI 显式管理；
7. 安装与卸载日志写入 Windows Installer 日志和应用日志；出现失败时提供可复制的诊断 ID；
8. 为 Fixed WebView2 Runtime 设置安装后 ACL，满足 Windows 10 的 App Container 读取要求；
9. 预留 Authenticode 签名步骤，不把证书私钥写入仓库。

验收：静默安装、交互安装、覆盖升级、修复安装、静默卸载与保留/删除数据策略均通过；安装后开始菜单可启动；卸载后程序文件完全清除。
```

## Prompt 06：安全、隐私与本地诊断

```text
请实现桌面发行版的安全与诊断层，并保持现有业务功能可用。

要求：
- Cookie 使用 Windows DPAPI 加密保存到用户数据目录；迁移旧明文 Cookie 时弹出一次性确认，并在验证成功后安全覆盖旧值。
- 日志严禁记录密码、完整 Cookie、授权 URL、手机号和短信码；实现统一脱敏器并写单元测试。
- 本地 HTTP 服务使用随机高位端口、127.0.0.1、实例令牌；所有写操作 API 均校验实例令牌，禁止跨站请求。
- “导出诊断包”只包含版本、环境、脱敏日志、检测结果、任务状态摘要，不包含媒体、Cookie、密码或原始字幕。
- 设置页展示数据目录、缓存大小、日志保留天数、下载默认目录、代理模式、清理缓存与导出诊断动作。
- 明确告知：仅下载当前账号和平台提供的可下载媒体流，不绕过 DRM、版权或账户权限。

验收：对日志与诊断包做敏感词扫描；故意输入 Cookie/密码后，任何日志、任务 metadata、导出包均不包含明文；本地 API 拒绝错误实例令牌。
```

## Prompt 07：安装后首启与任务恢复

```text
请实现现代桌面软件的首次启动与恢复体验。

要求：
- 首次启动仅展示必要的 4 个检查项：应用完整性、WebView2、ffmpeg、登录状态；完成后平滑进入主工作台。
- 检测到旧版数据时展示“发现本地数据”对话框：迁移、稍后处理、查看位置；不能阻塞用户进入界面。
- 检测到未完成任务时提供：继续下载、保留为草稿、清理临时分片；默认不自动联网恢复。
- 新版本启动后提供一次性简洁更新摘要；不得弹出冗长引导页。
- 所有状态有可读的恢复建议，且不会把用户卡在 loading spinner。

验收：无数据、旧数据、有暂停任务、有损坏配置四种路径均可进入主界面；恢复选择与实际文件状态一致。
```

## Prompt 08：发行自动化与质量门禁

```text
请为 Windows 桌面版实现可复现的本地与 CI 发行流水线。

要求：
1. packaging/scripts/build_desktop.ps1 能从干净工作树构建 app-dist 和 MSI，并输出 SHA-256；
2. 写 version single-source，Python、MSI、窗口标题、诊断包与 About 页全部读取同一版本；
3. 将 smoke tests、桌面运行时测试、安装器契约测试、静态敏感信息扫描、PyInstaller 内容清单校验设为必须门禁；
4. 新增 Windows Sandbox/VM 手工验收清单：离线安装、启动、扫码登录、Cookie 导入、公开视频下载、字幕/台本、ffmpeg 合并、升级、卸载；
5. 不在测试中使用真实用户 Cookie、密码或付费内容；测试素材使用公开且可合法访问的资源；
6. Release 目录仅包含 MSI、SHA-256、版本说明和许可证。

验收：一个命令可重建相同版本的 MSI；CI 失败时输出明确失败阶段；安装包内容清单与 manifest 完全匹配。
```

## Prompt 09：最终全局 Review

```text
请以发布负责人身份对当前 Windows Desktop App 实现做一次全局 Review，并实际修复发现的问题。

Review 范围：
- 功能：登录、Cookie、解析、任务队列、Range 续传、字幕、台本、合并、结果操作、任务恢复；
- 运行时：单实例、端口释放、崩溃恢复、离线依赖、WebView2、ffmpeg、用户目录；
- 安装：首次安装、升级、修复、卸载、快捷方式、ACL、签名预留；
- 安全：DPAPI、日志脱敏、实例令牌、本地网络边界；
- UX：1440x900、1920x1010、1120x720，零遮挡、零溢出、按钮层级统一、动效有 reduced-motion 回退；
- 测试：所有自动测试与手工验收清单。

输出 RELEASE_READINESS.md，按“通过 / 阻塞 / 残余风险”分类。任何阻塞项必须修复后才允许生成 MSI；不得用“理论可用”替代实际验证结果。
```

---

## 发行检查点

| 检查点 | 必须证明 |
|---|---|
| CP-01 | 任何工作目录启动均能找到资源与用户目录 |
| CP-02 | 单实例、端口与退出生命周期正确 |
| CP-03 | 无 Python / ffmpeg / WebView2 的 VM 可离线启动 |
| CP-04 | 公共测试视频的解析、下载、合并、台本流程完成 |
| CP-05 | Cookie、密码、日志、诊断包均无明文泄露 |
| CP-06 | 三种桌面尺寸无重叠、无裁切、无无反馈等待 |
| CP-07 | MSI 安装、升级、修复、卸载和用户数据保留策略正确 |
| CP-08 | MSI 哈希、版本、内容 manifest 与 release notes 一致 |

## 参考依据

- Microsoft 要求 WebView2 应用确保 Runtime 存在；Fixed Version 可随应用离线分发，但会显著增加包体积，并需要正确指定运行时路径与 Windows 10 权限配置。[Microsoft WebView2 distribution guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)
- Fixed Version 与 Evergreen 的选择应明确纳入发行策略；前者便于完全离线、可控地封装依赖，后者则由系统自动更新。[Microsoft WebView2 runtime modes](https://learn.microsoft.com/zh-cn/microsoft-edge/webview2/concepts/evergreen-vs-fixed-version)
