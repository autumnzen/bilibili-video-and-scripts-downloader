# Bilibili Video and Scripts Downloader

本项目是一个本地运行的 B站视频与台本下载工具，默认监听：

```text
http://127.0.0.1:7860
```

启动：

```powershell
python .\run_app.py
```

不自动打开浏览器：

```powershell
python .\run_app.py --no-open
```

## 能力

- 本地 Web UI，不上传 Cookie、视频地址或下载内容。
- B站链接解析：支持 BV、av、b23.tv 和移动端分享链接。
- 视频元数据 API 遭遇 HTTP 412 时回退到 B站网页状态，所有请求均使用 HTTPS。
- 解析与下载主引擎：项目内置并校验 `yt-dlp 2026.06.09`，现有 B站 API 客户端作为降级路径。
- 登录中心：
  - 扫码登录：从 B站官方二维码接口获取登录 URL，并在本地渲染二维码。
  - 账号密码：提供账号、密码、验证码、短信码输入和明文切换；密码不保存、不写日志。
  - 浏览器 Cookie 导入：保留主动入口，不破解或绕过系统加密。
  - 手动 Cookie：兜底验证与保存。
- 登录态检测：展示昵称、UID、会员状态、登录方式和 Cookie 摘要。
- 下载能力：视频流/音频流分别下载，Range 分段、断点续传、并发分片、失败重试。
- ffmpeg 检测：优先 `tools/`，再查系统 PATH、工作区依赖和常见本机安装位置；可用时合并 mp4。
- 字幕与台本：官方字幕 JSON/SRT、TXT/MD 台本输出；无字幕时保留 ASR fallback 入口。
- 系统检查点：静态资源、登录态、ffmpeg、输入、解析、封面、下载、合并均有实时状态。

扫码登录只调用 B站官方 generate/poll 接口，不绕过验证码、短信、风控或访问控制。若 B站返回 HTTP 412，请先完成扫码登录，或主动使用浏览器 Cookie 导入。

浏览器导入通过 yt-dlp 的 `--cookies-from-browser` 实现，导入后只保留 `bilibili.com` 域名 Cookie，临时 Netscape Cookie 文件会立即删除。

## 开源组件

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)：视频解析、格式发现、断点下载、分片重试和字幕下载。
- [QRCode.js](https://github.com/davidshimjs/qrcodejs)：在本地浏览器中渲染 B站官方登录 URL，MIT License。
- [bilibili-API-collect](https://github.com/SocialSisterYi/bilibili-API-collect)：用于核对 B站接口与字幕数据结构。

## ffmpeg

推荐把 `ffmpeg.exe` 放到以下位置之一：

```text
tools/ffmpeg.exe
tools/ffmpeg/ffmpeg.exe
```

也可以把 ffmpeg 加入系统 PATH。当前实现还会扫描工作区运行时和常见本机安装位置，并通过 `ffmpeg -version` 验证可执行性。

## 输出结构

```text
app/downloads/
  清洗后的视频标题/
    raw/
      *_video.m4s
      *_audio.m4s
      chunks/
    state/
      *_video.json
      *_audio.json
    output/
      视频标题.mp4
    subtitles/
      subtitle.json
      subtitle.srt
      transcript.txt
      transcript.md
      asr.md
    logs/
      download.log
    metadata.json
```

## 登录说明

账号密码登录通常会触发 B站官方 Geetest、短信或风控验证。当前版本保留正式交互入口，但不会绕过官方验证流程，也不会在日志中记录明文密码。推荐优先使用扫码登录或手动 Cookie。

浏览器 Cookie 导入必须由用户主动点击。若 Cookie 被系统加密，本工具不会破解或绕过安全机制。

## 测试

```powershell
python app\tests\run_tests.py
python -m compileall -q run_app.py app\backend app\tests
node --check app\frontend\app.js
```

## 扫码登录与网络

- 获取二维码和轮询扫码结果必须由同一个本地服务实例处理；应用会独占 `127.0.0.1:7860`，重复启动时直接提示关闭旧实例。
- 扫码期间请保持 VPN/代理状态不变。手机与电脑出口 IP 不同是跨设备扫码的正常情况，但电脑在二维码生成后切换网络可能触发连接失败或平台风控。
- `跟随系统` 会在生成二维码时固定当时检测到的代理配置；`强制直连` 不使用系统代理；`自定义 HTTP 代理` 仅接受不含账号密码的 `http://127.0.0.1:端口` 地址。
- `WinError 10061/10013` 表示当前连接路径无法访问 B站登录服务，不等于二维码过期。保持可用代理开启后重新获取二维码即可。
- Checkpoints 会展示服务实例、登录网络、二维码状态与登录验证结果，便于区分多实例、网络故障和 B站官方返回的二维码过期状态。
