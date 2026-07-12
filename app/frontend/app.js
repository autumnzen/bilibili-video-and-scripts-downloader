const $ = (selector) => document.querySelector(selector);

const state = {
  app: null,
  login: null,
  video: null,
  task: null,
  eventSource: null,
  checkpoints: new Map(),
  qrKey: "",
  qrTimer: null,
  qrPollFailures: 0,
  qrPollToken: 0,
  qrPolling: false,
  instanceId: "",
};

let outputDirectoryValidationToken = 0;
let outputDirectoryValidationTimer = null;

const checkpointSeed = [
  ["static", "静态资源", "HTML、CSS、JS 已加载"],
  ["settings", "本地设置", "等待检查下载配置"],
  ["login", "登录状态", "等待验证登录态"],
  ["avatar", "账号头像", "等待获取 B站账号资料"],
  ["cookie_store", "Cookie 存储", "等待检查本地凭据"],
  ["network", "登录网络", "等待检测系统代理与网络路径"],
  ["instance", "服务实例", "等待确认本地服务为单实例"],
  ["ffmpeg", "ffmpeg", "正在检测本地合并工具"],
  ["native_engine", "B站 API / Range", "正在检测本地下载引擎"],
  ["input", "输入链接", "等待输入 B站视频地址"],
  ["parse", "视频解析", "等待解析视频信息"],
  ["cover", "封面展示", "等待解析后加载封面"],
  ["download", "下载任务", "等待开始下载"],
  ["merge", "音视频合并", "等待下载完成"],
  ["subtitle", "字幕与台本", "等待检查字幕轨道"],
  ["result", "结果文件", "等待任务完成"],
];

const taskStatusLabels = {
  idle: "等待",
  queued: "排队中",
  running: "进行中",
  paused: "已暂停",
  done: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

const loginMethodLabels = {
  qr: "扫码登录",
  password: "账号密码",
  browser_cookie: "浏览器导入",
  manual_cookie: "手动 Cookie",
  none: "未登录",
};

const loginTabLabels = {
  qr: "扫码登录",
  password: "账号密码",
  browser: "浏览器导入",
  manual: "手动 Cookie",
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function profileInitials(value) {
  const text = String(value || "B站").trim();
  return escapeHtml(text.slice(0, 2).toUpperCase());
}

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 3200);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(state.app?.instance_token ? { "X-App-Token": state.app.instance_token } : {}),
      ...(options.headers || {}),
    },
  });
  const instanceId = response.headers.get("X-App-Instance") || "";
  if (state.instanceId && instanceId && instanceId !== state.instanceId) {
    throw new Error("检测到多个本地服务实例。请关闭所有旧窗口，只保留一个 python run_app.py 进程后重试。");
  }
  if (instanceId) state.instanceId = instanceId;
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || data.error || "请求失败");
  return data;
}

async function apiWithRetry(path, options = {}, retries = 1) {
  let lastError;
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    try {
      return await api(path, options);
    } catch (error) {
      lastError = error;
      if (attempt < retries) await new Promise(resolve => setTimeout(resolve, 600 * (attempt + 1)));
    }
  }
  throw lastError;
}

function setLoading(button, loading, text) {
  if (!button) return;
  if (loading) {
    button.dataset.text = button.textContent;
    button.textContent = text || "处理中...";
    button.disabled = true;
  } else {
    button.textContent = button.dataset.text || button.textContent;
    button.disabled = false;
  }
}

function setIconLoading(button, loading, label) {
  if (!button) return;
  if (loading) {
    button.dataset.idleAriaLabel = button.getAttribute("aria-label") || "";
    button.dataset.idleTitle = button.title || "";
    button.disabled = true;
    button.classList.add("loading");
    button.setAttribute("aria-busy", "true");
    button.setAttribute("aria-label", label || "处理中");
    button.title = label || "处理中";
  } else {
    button.disabled = false;
    button.classList.remove("loading");
    button.removeAttribute("aria-busy");
    button.setAttribute("aria-label", button.dataset.idleAriaLabel || button.getAttribute("aria-label") || "");
    button.title = button.dataset.idleTitle || button.title;
    delete button.dataset.idleAriaLabel;
    delete button.dataset.idleTitle;
  }
}

function flashIconSuccess(button) {
  if (!button) return;
  button.classList.add("success");
  window.setTimeout(() => button.classList.remove("success"), 1200);
}

function fmtBytes(n) {
  if (!n) return "-";
  if (n < 1024) return `${n} B/s`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB/s`;
  return `${(n / 1024 / 1024).toFixed(2)} MB/s`;
}

function fmtSize(n, estimated = false) {
  const value = Number(n || 0);
  if (!value) return "-";
  const prefix = estimated ? "约 " : "";
  if (value < 1024) return `${prefix}${value} B`;
  if (value < 1024 * 1024) return `${prefix}${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${prefix}${(value / 1024 / 1024).toFixed(1)} MB`;
  return `${prefix}${(value / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function fmtProbeSize(n, estimated = false, fallback = "-") {
  const text = fmtSize(n, estimated);
  return text === "-" ? fallback : text;
}

function fmtDuration(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return "-";
  const value = Math.max(0, Math.round(Number(seconds)));
  if (value < 60) return `${value} 秒`;
  const minutes = Math.floor(value / 60);
  const remain = value % 60;
  return `${minutes} 分 ${remain} 秒`;
}

function setBar(selector, value) {
  const bar = $(selector);
  if (!bar) return;
  const percent = Math.max(0, Math.min(100, Number(value) || 0));
  bar.style.width = `${percent}%`;
  bar.parentElement?.setAttribute("aria-valuenow", String(Math.round(percent)));
}

function setMetric(id, label, value) {
  const el = $(`#${id}`);
  if (!el) return;
  const safeLabel = escapeHtml(label);
  const safeValue = escapeHtml(value || "-");
  el.innerHTML = `<b>${safeLabel}</b><em>${safeValue}</em>`;
  el.title = `${label}：${value || "-"}`;
}

function setOutputDirectoryValue(path) {
  const input = $("#outputDir");
  const value = String(path || "").trim();
  input.value = value;
  input.title = value;
}

function renderOutputDirectoryStatus(result, checking = false) {
  const status = $("#outputDirStatus");
  const createButton = $("#createOutputDirBtn");
  const defaultButton = $("#setDefaultOutputBtn");
  const restoreButton = $("#restoreOutputDefaultBtn");
  const isCustomDefault = Boolean(result?.is_custom_default && result?.valid);
  const isSystemDefault = Boolean(result?.is_system_default && result?.valid);
  const message = checking
    ? "校验中"
    : isCustomDefault
      ? "默认"
      : isSystemDefault
        ? "系统默认"
      : result?.valid
        ? "可用"
        : result?.message || "待校验";
  status.className = `directory-status ${checking ? "checking" : result?.status || ""}`;
  status.querySelector("span").textContent = message;
  defaultButton.classList.toggle("is-default", isCustomDefault);
  restoreButton.classList.toggle("is-default", isSystemDefault);
  defaultButton.setAttribute("aria-pressed", String(isCustomDefault));
  restoreButton.setAttribute("aria-pressed", String(isSystemDefault));
  createButton.hidden = !Boolean(result?.can_create);
  createButton.title = result?.path ? `创建 ${result.path}` : "创建该文件夹";
}

async function validateOutputDirectory({ quiet = false } = {}) {
  const token = ++outputDirectoryValidationToken;
  const rawPath = $("#outputDir").value.trim();
  if (!quiet) renderOutputDirectoryStatus(null, true);
  try {
    const result = await api("/api/output-directory/validate", {
      method: "POST",
      body: JSON.stringify({ path: rawPath }),
    });
    if (token !== outputDirectoryValidationToken) return null;
    if (result.path) setOutputDirectoryValue(result.path);
    renderOutputDirectoryStatus(result);
    return result;
  } catch (error) {
    if (token !== outputDirectoryValidationToken) return null;
    const result = { status: "failed", valid: false, message: error.message, path: rawPath, can_create: false };
    renderOutputDirectoryStatus(result);
    return result;
  }
}

async function setDefaultOutputDirectory() {
  const valid = await validateOutputDirectory();
  if (!valid?.valid) return toast(valid?.message || "请先选择有效的输出目录");
  const button = $("#setDefaultOutputBtn");
  setIconLoading(button, true, "正在保存默认目录");
  try {
    const result = await api("/api/output-directory/set-default", {
      method: "POST",
      body: JSON.stringify({ path: valid.path }),
    });
    state.app.settings = result.settings || state.app.settings;
    setOutputDirectoryValue(result.path);
    renderOutputDirectoryStatus(result);
    flashIconSuccess(button);
    toast("已设为默认输出目录");
  } catch (error) {
    toast(error.message);
  } finally {
    setIconLoading(button, false);
  }
}

async function restoreSystemOutputDirectory() {
  const button = $("#restoreOutputDefaultBtn");
  setIconLoading(button, true, "正在恢复系统默认目录");
  try {
    const result = await api("/api/output-directory/reset-default", { method: "POST", body: "{}" });
    if (!result.valid) throw new Error(result.message || "系统默认目录不可用");
    state.app.settings = result.settings || state.app.settings;
    setOutputDirectoryValue(result.path);
    renderOutputDirectoryStatus(result);
    flashIconSuccess(button);
    toast("已恢复系统默认下载目录");
  } catch (error) {
    toast(error.message);
  } finally {
    setIconLoading(button, false);
  }
}

function loginColor(status) {
  if (status === "logged_in") return "green";
  if (status === "verifying") return "blue";
  if (status === "expired" || status === "permission_limited") return "amber";
  if (status === "failed") return "red";
  return "gray";
}

function setCheckpoint(id, status, detail) {
  const current = state.checkpoints.get(id) || { id, label: id, detail: "" };
  state.checkpoints.set(id, { ...current, status, detail: detail ?? current.detail });
  renderCheckpoints();
}

function renderCheckpoints() {
  const list = $("#checkpointList");
  const items = Array.from(state.checkpoints.values());
  const resolved = items.filter(item => ["ok", "warning", "failed"].includes(item.status)).length;
  const percent = items.length ? Math.round(resolved / items.length * 100) : 0;
  let focusIndex = items.findIndex(item => item.status === "running");
  if (focusIndex < 0) focusIndex = items.findIndex(item => !["ok", "warning", "failed"].includes(item.status));
  $("#checkpointSummary").textContent = `${resolved} / ${items.length}`;
  $("#checkpointMeter").style.width = `${percent}%`;
  $("#statusbarChecks").textContent = `${resolved} / ${items.length} 检查点`;
  $(".checkpoint-panel")?.style.setProperty("--flow-progress-angle", `${percent * 3.6}deg`);
  list.innerHTML = items.map((item, index) => {
    const detail = item.detail || "";
    const statusText = { ok: "完成", warning: "注意", failed: "失败", running: "进行中", pending: "等待" }[item.status || "pending"] || "等待";
    return `
    <div class="checkpoint ${item.status || "pending"} ${index === focusIndex ? "is-focus" : ""} ${index > focusIndex && focusIndex >= 0 ? "is-future" : ""}" style="--sequence:${Math.min(index, 12)}" title="${escapeHtml(detail)}" aria-label="步骤 ${index + 1}：${escapeHtml(item.label)}。${escapeHtml(detail)}" ${item.status === "running" ? 'aria-current="step"' : ""} tabindex="0">
      <i class="bullet">${item.status === "ok" ? '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 6 2 2 4-4"/></svg>' : index + 1}</i>
      <div><b>${escapeHtml(item.label)}</b><span>${escapeHtml(detail || statusText)}</span></div>
    </div>
  `;
  }).join("");
}

function renderStageTrack() {
  const track = $("#stageTrack");
  if (!track) return;
  const task = state.task || {};
  const taskActive = ["queued", "running", "paused"].includes(task.status);
  const taskDone = task.status === "done";
  const mergeDone = taskDone || /完成|成功|已生成/i.test(task.merge_status || "");
  const transcriptDone = taskDone || /完成|成功|已生成/i.test(task.subtitle_status || "");
  const stages = [
    { label: "登录验证", detail: state.login?.is_login ? state.login.nickname || "已登录" : "公开资源模式", status: state.login ? (state.login.is_login ? "done" : "attention") : "active" },
    { label: "视频解析", detail: state.video ? state.video.title : "等待解析", status: state.video ? "done" : state.login ? "active" : "pending" },
    { label: "流媒体下载", detail: taskActive ? `${Math.round(task.total_progress || 0)}% · ${task.current_stage || "处理中"}` : taskDone ? "视频与音频已下载" : "等待开始", status: taskDone ? "done" : taskActive ? "active" : task.status === "failed" ? "error" : "pending" },
    { label: "合并与校验", detail: task.merge_status || "等待媒体流", status: mergeDone ? "done" : taskActive && /合并|校验/.test(task.current_stage || "") ? "active" : task.status === "failed" ? "error" : "pending" },
    { label: "字幕与台本", detail: task.subtitle_status || "等待字幕轨道", status: transcriptDone ? "done" : taskActive && /字幕|台本|ASR/.test(task.current_stage || "") ? "active" : "pending" },
    { label: "结果输出", detail: taskDone ? "文件已整理完成" : task.status === "failed" ? "保留分片，可重试" : "等待任务完成", status: taskDone ? "done" : task.status === "failed" ? "error" : "pending" },
  ];
  track.innerHTML = stages.map((stage, index) => `
    <div class="stage-step ${stage.status}" style="--stage:${index}">
      <span class="stage-node">${stage.status === "done" ? '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 6 2 2 4-4"/></svg>' : index + 1}</span>
      <span class="stage-copy"><b>${stage.label}</b><small>${escapeHtml(stage.detail)}</small></span>
    </div>
  `).join("");
}

function initCheckpoints() {
  checkpointSeed.forEach(([id, label, detail]) => state.checkpoints.set(id, { id, label, detail, status: id === "static" ? "ok" : "pending" }));
  renderCheckpoints();
}

function renderLogin(login) {
  state.login = login;
  const color = loginColor(login.status);
  const name = login.nickname || login.uid || "未登录";
  const method = loginMethodLabels[login.login_method] || login.login_method || "未登录";
  $("#loginDot").className = `status-dot ${color}`;
  $("#topLoginBadge").innerHTML = `<span class="dot ${color}"></span><span>${escapeHtml(login.is_login ? name : login.message)}</span>`;
  $("#loginSummary").textContent = login.is_login ? `状态有效 · ${method}` : login.message || "未登录";
  const avatarUrl = login.avatar_url ? coverUrl(login.avatar_url) : "";
  $("#loginStateCard").innerHTML = `
    <div class="profile-head">
      <div class="profile-avatar ${avatarUrl ? "has-image" : ""}">
        <span class="profile-avatar-fallback" aria-hidden="true">${profileInitials(name)}</span>
        ${avatarUrl ? `<img id="profileAvatarImg" src="${avatarUrl}" alt="${escapeHtml(name)} 的 B站头像" referrerpolicy="no-referrer" />` : ""}
        <i class="profile-verified" aria-label="登录已验证"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 12 3 3 7-7"/></svg></i>
      </div>
      <div class="profile-copy">
        <strong>${escapeHtml(name)}</strong>
        <span><i></i>${login.is_login ? "登录状态有效" : "等待有效登录"}</span>
      </div>
    </div>
    <div class="profile-grid">
      <div><span>UID</span><b>${escapeHtml(login.uid || "--")}</b></div>
      <div><span>会员</span><b>${escapeHtml(login.vip_label || "--")}</b></div>
      <div><span>登录方式</span><b>${escapeHtml(method)}</b></div>
      <div><span>Cookie</span><b>${login.cookie_summary ? "已安全保存" : "未保存"}</b></div>
    </div>
    <div class="cookie-summary" title="${escapeHtml(login.cookie_summary || "未保存 Cookie")}">${escapeHtml(login.cookie_summary || "未保存 Cookie")}</div>
  `;
  const avatar = $("#profileAvatarImg");
  if (avatar) {
    avatar.addEventListener("load", () => avatar.closest(".profile-avatar")?.classList.add("image-ready"));
    avatar.addEventListener("error", () => {
      avatar.remove();
      setCheckpoint("avatar", "warning", "真实头像加载失败，已使用昵称头像回退");
    });
  }
  setCheckpoint("avatar", login.avatar_url ? "ok" : "warning", login.avatar_url ? "已获取 B站账号头像" : "B站登录态未返回头像，使用昵称头像");
  setCheckpoint("login", login.is_login ? "ok" : "warning", login.message || "未检测到有效登录态，仍可尝试公开视频");
  renderStageTrack();
}

function coverUrl(url) {
  if (!url) return "";
  const normalized = String(url).startsWith("//") ? `https:${url}` : String(url);
  return `/api/proxy/image?url=${encodeURIComponent(normalized)}&v=${encodeURIComponent(normalized.slice(-24))}`;
}

function renderVideo(video) {
  state.video = video;
  const loginRequired = Boolean(video.need_login_hint && !state.login?.is_login);
  const contentChip = video.content_type === "pgc"
    ? "影视 / 番剧"
    : loginRequired
      ? "登录可解锁高清"
      : "解析完成";
  $("#startBtn").disabled = false;
  $("#flowStage").textContent = "已获取视频信息";
  $("#taskStage").textContent = "视频解析完成";
  $("#phaseStatus").textContent = "等待开始下载";
  $("#progressSummary").textContent = loginRequired
    ? "登录后可尝试获取更多清晰度与字幕轨道"
    : video.content_type === "pgc"
      ? "将按当前登录权限获取可用媒体流"
      : "视频信息已就绪";
  setMetric("videoSizeText", "视频", fmtSize(video.media_probe?.media_bytes || video.media_probe?.video_bytes, video.media_probe?.media_estimated || video.media_probe?.video_estimated));
  setMetric("transcriptSizeText", "台本", fmtSize(video.media_probe?.transcript_bytes, video.media_probe?.transcript_estimated));
  setCheckpoint("parse", "ok", `${video.title} / ${video.bvid} / ${video.pages.length} 个分 P`);

  const quality = $("#qualitySelect");
  quality.innerHTML = `<option value="best">自动最佳</option>` + video.qualities.map(q => `<option value="${q.quality}">${q.description || q.quality}</option>`).join("");
  $("#pageSelect").innerHTML = `<option value="all">全部分 P</option>` + video.pages.map(p => `<option value="${p.page}">P${p.page} ${escapeHtml(p.part)}</option>`).join("");
  $("#videoCard").innerHTML = `
    <img class="cover" id="coverImg" src="${coverUrl(video.cover)}" alt="视频封面" />
    <div class="video-info-content">
      <div class="panel-head">
        <div class="video-heading">
          <h3>${escapeHtml(video.title)}</h3>
          <p>UP 主：${escapeHtml(video.owner || "--")}</p>
        </div>
        <span class="stage-chip${loginRequired ? " soft-hint" : ""}">${contentChip}</span>
      </div>
      <div class="meta-grid">
        <div class="meta"><b>BVID</b><span>${escapeHtml(video.bvid || "--")}</span></div>
        <div class="meta"><b>AID</b><span>${escapeHtml(video.aid || "--")}</span></div>
        <div class="meta"><b>时长</b><span>${Math.round((video.duration || 0) / 60)} 分钟</span></div>
        <div class="meta"><b>分 P</b><span>${video.pages.length}</span></div>
        <div class="meta"><b>清晰度</b><span>${escapeHtml(video.qualities.map(q => q.description || q.quality).join(" / ") || "--")}</span></div>
        <div class="meta"><b>字幕轨道</b><span>${video.subtitle_count}</span></div>
      </div>
    </div>
  `;
  const img = $("#coverImg");
  img.addEventListener("load", () => setCheckpoint("cover", "ok", "封面已通过本地代理加载"));
  img.addEventListener("error", () => {
    setCheckpoint("cover", "warning", "封面加载失败，可能是图片域名限制或网络超时");
    const placeholder = Object.assign(document.createElement("div"), { className: "cover-placeholder" });
    placeholder.append(Object.assign(document.createElement("span"), { textContent: "封面加载失败" }));
    img.replaceWith(placeholder);
  });
  renderStageTrack();
}

// Keep every live task surface derived from the same task snapshot to prevent stale counters.
function renderTask(task) {
  state.task = task;
  document.body.dataset.taskStatus = task.status || "idle";
  $("#taskStatus").textContent = taskStatusLabels[task.status] || task.status;
  $("#taskStatus").dataset.status = task.status;
  $("#taskStage").textContent = task.current_stage || "处理中";
  $("#flowStage").textContent = task.current_stage || taskStatusLabels[task.status] || "处理中";
  $("#statusbarText").textContent = task.current_stage || taskStatusLabels[task.status] || "任务处理中";
  setBar("#totalBar", task.total_progress);
  const totalProgress = Math.max(0, Math.min(100, Number(task.total_progress) || 0));
  $("#totalProgressText").textContent = `${Math.round(totalProgress)}%`;
  const progressRing = $(".progress-ring");
  progressRing.style.setProperty("--progress-angle", `${totalProgress * 3.6}deg`);
  progressRing.setAttribute("aria-valuenow", String(Math.round(totalProgress)));
  $(".progress-panel")?.style.setProperty("--task-progress-angle", `${totalProgress * 3.6}deg`);
  $(".log-panel")?.style.setProperty("--log-progress-angle", `${totalProgress * 3.6}deg`);
  $("#progressSummary").textContent = task.current_stage || (totalProgress ? `已完成 ${Math.round(totalProgress)}%` : "等待开始任务");
  $("#phaseStatus").textContent = task.current_stage || taskStatusLabels[task.status] || "处理中";
  $("#subtitleStatus").textContent = task.subtitle_status || "等待";
  $("#mergeStatus").textContent = task.merge_status || "等待";
  setMetric("speedText", "速度", fmtBytes(task.speed_bps));
  setMetric("etaText", "剩余", fmtDuration(task.eta_seconds));
  setMetric("chunksText", "分片", `${task.chunks_done || 0} / ${task.chunks_total || 0}`);
  setMetric("retryText", "重试", `${task.retry_count || 0}`);
  setMetric("videoSizeText", "视频", fmtSize(task.media_sizes?.media_bytes || ((task.media_sizes?.video_bytes || 0) + (task.media_sizes?.audio_bytes || 0)) || task.media_sizes?.video_bytes || task.media_sizes?.audio_bytes));
  setMetric("transcriptSizeText", "台本", fmtSize(task.media_sizes?.transcript_bytes || task.media_sizes?.subtitle_bytes));
  $("#pauseBtn").disabled = !task.can_pause || task.status !== "running";
  $("#resumeBtn").disabled = task.status !== "paused";
  $("#cancelBtn").disabled = !["running", "paused", "queued"].includes(task.status);
  const downloadCheckpointStatus = {
    queued: "pending",
    running: "running",
    paused: "warning",
    done: "ok",
    failed: "failed",
    cancelled: "warning",
  }[task.status] || "pending";
  setCheckpoint("download", downloadCheckpointStatus, task.current_stage || taskStatusLabels[task.status] || task.status);
  if (task.merge_status && task.merge_status !== "等待") {
    const mergeCheckpointStatus = task.status === "done" ? "ok" : task.status === "failed" ? "failed" : task.status === "cancelled" ? "warning" : "running";
    setCheckpoint("merge", mergeCheckpointStatus, task.merge_status);
  }
  if (task.subtitle_status && task.subtitle_status !== "等待") {
    const subtitleFailed = /失败|error/i.test(task.subtitle_status);
    setCheckpoint("subtitle", subtitleFailed ? "warning" : task.status === "done" ? "ok" : "running", task.subtitle_status);
  }
  if (task.status === "done") setCheckpoint("result", "ok", "视频、台本、日志与 metadata 已整理完成");
  if (task.status === "failed") setCheckpoint("result", "failed", "任务未完成；已成功下载的分片仍会保留，可重试恢复");
  if (task.status === "cancelled") setCheckpoint("result", "warning", "任务已取消；已有分片未被删除");
  renderEvents(task.events || []);
  renderResults(task);
  renderStageTrack();
}

function renderEvents(events) {
  const list = $("#eventList");
  $("#eventCount").textContent = `${events.length} 条`;
  list.innerHTML = events.slice(-40).reverse().map((e, index) => `
    <div class="event ${e.kind}" style="--event-index:${Math.min(index, 8)}">
      <b>${escapeHtml(e.stage)} · ${escapeHtml(e.at || "")}</b>
      <span>${escapeHtml(e.message)}</span>
    </div>
  `).join("") || `<div class="empty-state compact">等待任务事件</div>`;
}

function renderIdleResults() {
  $("#resultActions").innerHTML = `
    <button class="primary result-primary" disabled><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M5 19h14"/></svg><span>下载视频</span></button>
    <button class="secondary" disabled><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h7l2 2h9v10H3z"/></svg><span>打开输出文件夹</span></button>
    <button class="secondary" disabled><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 7 8 5-8 5z"/><circle cx="12" cy="12" r="9"/></svg><span>打开视频文件</span></button>
    <button class="secondary" disabled><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l3 3v15H6z"/><path d="M9 11h6M9 15h6"/></svg><span>打开台本文件</span></button>
    <button class="secondary" disabled><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h14v16H5z"/><path d="M8 8h8M8 12h8M8 16h5"/></svg><span>查看日志</span></button>
  `;
}

function renderParsingPlaceholder() {
  $("#videoCard").innerHTML = `
    <div class="cover-placeholder"><span>正在解析</span></div>
    <div class="video-info-content">
      <div class="video-heading">
        <h3>正在解析视频</h3>
        <p>正在刷新标题、封面、分 P、清晰度与字幕轨道。</p>
      </div>
    </div>
  `;
}

// Parsing a new link must clear prior task data before the async parse response arrives.
function resetTaskUiForNewParse(url) {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  state.task = null;
  state.video = null;
  document.body.dataset.taskStatus = "idle";
  $("#taskStatus").textContent = "等待";
  $("#taskStatus").dataset.status = "idle";
  $("#taskStage").textContent = "正在解析视频信息";
  $("#flowStage").textContent = "正在解析";
  $("#statusbarText").textContent = "正在解析视频信息";
  $("#progressSummary").textContent = "已切换到新链接，旧任务状态已清空";
  $("#phaseStatus").textContent = "正在解析视频信息";
  $("#subtitleStatus").textContent = "等待";
  $("#mergeStatus").textContent = "等待";
  setMetric("speedText", "速度", "-");
  setMetric("etaText", "剩余", "-");
  setMetric("chunksText", "分片", "0 / 0");
  setMetric("retryText", "重试", "0");
  setMetric("videoSizeText", "视频", "-");
  setMetric("transcriptSizeText", "台本", "-");
  $("#totalProgressText").textContent = "0%";
  setBar("#totalBar", 0);
  const progressRing = $(".progress-ring");
  progressRing?.style.setProperty("--progress-angle", "0deg");
  progressRing?.setAttribute("aria-valuenow", "0");
  $(".log-panel")?.style.setProperty("--log-progress-angle", "0deg");
  $(".progress-panel")?.style.setProperty("--task-progress-angle", "0deg");
  $(".checkpoint-panel")?.style.setProperty("--flow-progress-angle", "0deg");
  $("#qualitySelect").innerHTML = `<option value="best">自动最佳</option>`;
  $("#pageSelect").innerHTML = `<option value="1">当前 P</option>`;
  $("#startBtn").disabled = true;
  $("#pauseBtn").disabled = true;
  $("#resumeBtn").disabled = true;
  $("#cancelBtn").disabled = true;
  renderEvents([]);
  renderIdleResults();
  renderParsingPlaceholder();
  const resetIds = new Set(["input", "parse", "cover", "download", "merge", "subtitle", "result"]);
  checkpointSeed.forEach(([id, label, detail]) => {
    if (resetIds.has(id)) state.checkpoints.set(id, { id, label, detail, status: "pending" });
  });
  state.checkpoints.set("input", { id: "input", label: "输入链接", detail: url, status: "ok" });
  state.checkpoints.set("parse", { id: "parse", label: "视频解析", detail: "正在解析视频信息、分 P、清晰度和字幕轨道", status: "running" });
  renderCheckpoints();
  renderStageTrack();
}

function renderResults(task) {
  const actions = $("#resultActions");
  const files = task.files || {};
  const icons = {
    download: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4"/><path d="M5 19h14"/></svg>',
    folder: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h7l2 2h9v10H3z"/></svg>',
    video: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 7 8 5-8 5z"/><circle cx="12" cy="12" r="9"/></svg>',
    transcript: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l3 3v15H6z"/><path d="M9 11h6M9 15h6"/></svg>',
    log: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h14v16H5z"/><path d="M8 8h8M8 12h8M8 16h5"/></svg>',
  };
  const link = (key, label, title, icon, className = "secondary") => files[key] ? `<a class="${className}" href="/api/file?task=${task.id}&key=${key}" title="${title}">${icons[icon]}<span>${label}</span></a>` : `<button class="${className}" title="${title}" disabled>${icons[icon]}<span>${label}</span></button>`;
  const openButton = (target, label, title, icon, enabled) => `<button class="secondary" type="button" title="${title}" data-open="${target}" data-task="${task.id}" ${enabled ? "" : "disabled"}>${icons[icon]}<span>${label}</span></button>`;
  actions.innerHTML = `
    ${link("video", "下载视频", "下载完整视频", "download", "primary result-primary")}
    ${openButton("folder", "打开输出文件夹", "在系统文件管理器中打开输出目录", "folder", Boolean(task.output_dir))}
    ${openButton("video", "打开视频文件", "使用系统默认播放器打开视频", "video", Boolean(files.video || files.audio))}
    ${openButton("transcript", "打开台本文件", "使用系统默认应用打开台本", "transcript", Boolean(files.transcript_md || files.transcript_txt))}
    ${openButton("log", "查看日志", "使用系统默认应用打开任务日志", "log", Boolean(files.log))}
  `;
}

async function refreshLogin() {
  renderLogin(await api("/api/login/status"));
}

async function init() {
  initCheckpoints();
  renderStageTrack();
  state.app = await api("/api/app");
  const staleBackend = !state.app.native_engine && state.app.ytdlp;
  setCheckpoint(
    "instance",
    staleBackend ? "failed" : "ok",
    staleBackend
      ? `当前 7860 后端仍是旧进程 PID ${state.app.process_id}，请重启 python run_app.py 后再下载`
      : `单实例 ${state.app.instance_id} / PID ${state.app.process_id}`,
  );
  setCheckpoint("network", "ok", state.app.network || "跟随系统网络");
  const ffmpeg = state.app.ffmpeg;
  const ffmpegColor = ffmpeg.available ? "green" : "amber";
  $("#topFfmpegBadge").innerHTML = `<span class="dot ${ffmpegColor}"></span><span>${ffmpeg.available ? "ffmpeg 可用" : "未检测到 ffmpeg"}</span>`;
  setCheckpoint("ffmpeg", ffmpeg.available ? "ok" : "warning", ffmpeg.available ? `${ffmpeg.version} · ${ffmpeg.path}` : `未找到可用 ffmpeg，已检查：${(ffmpeg.checked || []).join("；") || "PATH/tools"}`);
  const nativeEngine = state.app.native_engine || { available: false, message: "后端仍返回旧 yt-dlp 引擎字段，请重启本地服务以启用 B站 API / Range 主链路" };
  setCheckpoint("native_engine", nativeEngine.available ? "ok" : "failed", nativeEngine.message || "B站 API / Range 引擎未就绪");
  if (staleBackend) {
    $("#statusbarText").textContent = "检测到旧后端进程，请重启本地服务";
    toast("检测到旧后端进程：请关闭当前 python run_app.py 后重新启动");
  }
  setOutputDirectoryValue(state.app.settings.output_dir || state.app.output_directory?.system_default || "");
  await validateOutputDirectory({ quiet: true });
  $("#concurrency").value = state.app.settings.concurrency || 4;
  $("#chunkSize").value = state.app.settings.chunk_size || 8388608;
  if (!state.app.asr?.available) {
    $("#asrFallback").checked = false;
    $("#asrFallback").disabled = true;
    $("#asrFallback").closest(".toggle").title = state.app.asr?.message || "本地 ASR 不可用";
  }
  await refreshLogin();
  const health = await api("/api/health");
  health.checks.forEach(check => {
    if (check.id === "ytdlp") {
      setCheckpoint("native_engine", "failed", "运行中的后端仍是旧版本，仍在报告 yt-dlp；请重启服务");
      return;
    }
    if (staleBackend && check.id === "instance") return;
    setCheckpoint(check.id, check.status === "ok" ? "ok" : "warning", check.detail);
  });
  if (!staleBackend) $("#statusbarText").textContent = "系统检查完成，等待新任务";
}

$("#parseBtn").addEventListener("click", async () => {
  const url = $("#urlInput").value.trim();
  if (!url) return toast("请先输入 B站视频地址");
  resetTaskUiForNewParse(url);
  const btn = $("#parseBtn");
  setLoading(btn, true, "解析中...");
  try {
    const video = await api("/api/parse", { method: "POST", body: JSON.stringify({ url }) });
    renderVideo(video);
    $("#statusbarText").textContent = "视频解析完成";
    toast("视频信息解析完成");
  } catch (e) {
    setCheckpoint("parse", "failed", e.message);
    $("#flowStage").textContent = "解析失败";
    toast(e.message);
  } finally {
    setLoading(btn, false);
  }
});

$("#outputDir").addEventListener("input", () => {
  setOutputDirectoryValue($("#outputDir").value);
  clearTimeout(outputDirectoryValidationTimer);
  renderOutputDirectoryStatus({ status: "", message: "输入完成后将校验目录", can_create: false });
  outputDirectoryValidationTimer = setTimeout(() => validateOutputDirectory({ quiet: true }), 550);
});

$("#outputDir").addEventListener("blur", () => validateOutputDirectory());

$("#outputDirPicker").addEventListener("click", async () => {
  const button = $("#outputDirPicker");
  button.disabled = true;
  button.classList.add("loading");
  button.setAttribute("aria-busy", "true");
  renderOutputDirectoryStatus({ status: "", message: "正在打开系统文件夹选择器", can_create: false });
  try {
    const result = await api("/api/output-directory/select", {
      method: "POST",
      body: JSON.stringify({ initial_dir: $("#outputDir").value.trim() }),
    });
    if (result.status === "cancelled") {
      renderOutputDirectoryStatus({ status: "", message: "未更改输出目录", can_create: false });
      return;
    }
    if (!result.valid) throw new Error(result.message || "选择的目录不可用");
    setOutputDirectoryValue(result.path);
    renderOutputDirectoryStatus(result);
    toast("已选择输出目录");
  } catch (error) {
    renderOutputDirectoryStatus({ status: "failed", message: error.message, can_create: false });
    toast(error.message);
  } finally {
    button.disabled = false;
    button.classList.remove("loading");
    button.removeAttribute("aria-busy");
  }
});

$("#createOutputDirBtn").addEventListener("click", async () => {
  const button = $("#createOutputDirBtn");
  setLoading(button, true, "创建中...");
  try {
    const result = await api("/api/output-directory/create", {
      method: "POST",
      body: JSON.stringify({ path: $("#outputDir").value.trim() }),
    });
    if (!result.valid) throw new Error(result.message || "创建文件夹失败");
    setOutputDirectoryValue(result.path);
    renderOutputDirectoryStatus(result);
    toast("文件夹已创建");
  } catch (error) {
    toast(error.message);
  } finally {
    setLoading(button, false);
  }
});

$("#setDefaultOutputBtn").addEventListener("click", setDefaultOutputDirectory);
$("#restoreOutputDefaultBtn").addEventListener("click", restoreSystemOutputDirectory);

$("#startBtn").addEventListener("click", async () => {
  const outputDirectory = await validateOutputDirectory();
  if (!outputDirectory?.valid) {
    toast(outputDirectory?.message || "请先选择有效的输出目录");
    return;
  }
  const payload = {
    url: $("#urlInput").value.trim(),
    resolved_url: state.video?.source_url || state.video?.resolved_url || $("#urlInput").value.trim(),
    quality: $("#qualitySelect").value,
    pages: $("#pageSelect").value === "all" ? "all" : [Number($("#pageSelect").value)],
    settings: {
      output_dir: outputDirectory.path,
      download_subtitle: $("#downloadSubtitle").checked,
      generate_transcript: $("#generateTranscript").checked,
      asr_fallback: $("#asrFallback").checked,
      keep_raw_streams: $("#keepRaw").checked,
      overwrite: $("#overwrite").checked,
      resume: $("#resume").checked,
      concurrency: Number($("#concurrency").value || 4),
      chunk_size: Number($("#chunkSize").value || 8388608),
      output_format: $("#outputFormat").value,
    },
  };
  try {
    setCheckpoint("download", "running", "下载任务已提交，等待后台队列执行");
    setCheckpoint("subtitle", "pending", "等待下载流程检查官方字幕");
    setCheckpoint("result", "pending", "任务运行中");
    const task = await api("/api/task/start", { method: "POST", body: JSON.stringify(payload) });
    renderTask(task);
    connectEvents(task.id);
    toast("下载任务已开始");
  } catch (e) {
    setCheckpoint("download", "failed", e.message);
    toast(e.message);
  }
});

function connectEvents(taskId) {
  if (state.eventSource) state.eventSource.close();
  state.eventSource = new EventSource(`/api/task/events?id=${taskId}`);
  state.eventSource.onmessage = (event) => {
    const payload = JSON.parse(event.data);
    renderTask(payload.task);
    if (["done", "failed", "cancelled"].includes(payload.task.status)) {
      state.eventSource.close();
    }
  };
  state.eventSource.onerror = () => setCheckpoint("download", "warning", "实时状态连接中断，可刷新任务状态");
}

$("#pauseBtn").addEventListener("click", async () => state.task && renderTask(await api(`/api/task/${state.task.id}/pause`, { method: "POST", body: "{}" })));
$("#resumeBtn").addEventListener("click", async () => state.task && renderTask(await api(`/api/task/${state.task.id}/resume`, { method: "POST", body: "{}" })));
$("#cancelBtn").addEventListener("click", async () => state.task && renderTask(await api(`/api/task/${state.task.id}/cancel`, { method: "POST", body: "{}" })));

function selectLoginTab(name, openDialog = true) {
  const dialog = $("#loginDialog");
  document.querySelectorAll(".tab").forEach(t => {
    const active = t.dataset.tab === name;
    t.classList.toggle("active", active);
    t.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".tab-pane").forEach(p => p.classList.toggle("active", p.id === `tab-${name}`));
  $("#loginDialogTitle").textContent = loginTabLabels[name] || "登录中心";
  if (openDialog && !dialog.open) dialog.showModal();
}

$("#loginTabs").addEventListener("click", (event) => {
  const btn = event.target.closest(".tab");
  if (!btn) return;
  selectLoginTab(btn.dataset.tab);
});

$("#loginDialogClose").addEventListener("click", () => $("#loginDialog").close());
$("#loginDialog").addEventListener("click", event => {
  if (event.target === event.currentTarget) event.currentTarget.close();
});

$("#showPasswordBtn").addEventListener("click", () => {
  const input = $("#passwordInput");
  const visible = input.type === "text";
  input.type = visible ? "password" : "text";
  $("#showPasswordBtn").textContent = visible ? "显示" : "隐藏";
});

$("#qrStartBtn").addEventListener("click", async () => {
  const btn = $("#qrStartBtn");
  clearTimeout(state.qrTimer);
  const pollToken = ++state.qrPollToken;
  state.qrKey = "";
  setLoading(btn, true, "获取中...");
  try {
    const networkMode = $("#qrNetworkMode").value;
    const proxyUrl = $("#qrProxyUrl").value.trim();
    const query = new URLSearchParams({ network_mode: networkMode });
    if (networkMode === "proxy") query.set("proxy_url", proxyUrl);
    const data = await apiWithRetry(`/api/login/qr/start?${query}`, {}, 1);
    state.qrKey = data.qrcode_key;
    state.qrPollFailures = 0;
    renderOfficialQr(data.url);
    $("#qrStatus").textContent = `等待扫码，请使用 B站 App 确认登录 · ${data.network}`;
    setCheckpoint("network", "ok", `登录 API 预检通过；本次二维码固定使用：${data.network}`);
    setCheckpoint("login", "running", "已从 B站官方接口获取二维码，确认完成前请勿切换 VPN 或代理");
    scheduleQrPoll(pollToken, 500);
  } catch (e) {
    setCheckpoint("login", "failed", e.message);
    toast(e.message);
  } finally {
    setLoading(btn, false);
  }
});

function scheduleQrPoll(token, delay = 2500) {
  clearTimeout(state.qrTimer);
  if (!state.qrKey || token !== state.qrPollToken) return;
  state.qrTimer = setTimeout(() => pollQr(token), delay);
}

async function pollQr(token = state.qrPollToken) {
  if (!state.qrKey || token !== state.qrPollToken || state.qrPolling) return;
  state.qrPolling = true;
  let nextDelay = null;
  try {
    const data = await apiWithRetry(`/api/login/qr/poll?qrcode_key=${encodeURIComponent(state.qrKey)}`, {}, 1);
    if (token !== state.qrPollToken) return;
    state.qrPollFailures = 0;
    const labels = {
      waiting_scan: "等待扫码",
      scanned_waiting_confirm: "已扫码，等待确认",
      expired: `二维码已过期，请重新获取${data.code ? `（官方状态 ${data.code}，生成后 ${data.age_seconds ?? "?"} 秒）` : ""}`,
      success: "登录成功",
      success_unverified: "扫码成功，登录态验证未通过",
      failed: "登录失败，请重试",
    };
    const statusLabel = labels[data.status] || data.message || data.status;
    $("#qrStatus").textContent = `${statusLabel}${data.network ? ` · ${data.network}` : ""}`;
    if (data.status === "scanned_waiting_confirm") setCheckpoint("login", "running", "已扫码，等待 B站 App 确认");
    if (["waiting_scan", "scanned_waiting_confirm"].includes(data.status)) nextDelay = 2500;
    if (["success", "success_unverified"].includes(data.status)) {
      clearTimeout(state.qrTimer);
      state.qrKey = "";
      renderLogin(data.login);
      if (data.status === "success") {
        $("#loginDialog").close();
        toast("扫码登录成功");
      } else {
        setCheckpoint("login", "warning", data.message);
        toast("已获取 Cookie，但登录态验证未通过");
      }
    }
    if (["expired", "failed"].includes(data.status)) {
      clearTimeout(state.qrTimer);
      state.qrKey = "";
      setCheckpoint("login", "warning", labels[data.status]);
    }
  } catch (e) {
    state.qrPollFailures += 1;
    if (state.qrPollFailures < 3) {
      $("#qrStatus").textContent = `网络短暂波动，正在自动重试（${state.qrPollFailures}/3）`;
      setCheckpoint("login", "warning", "二维码仍然有效，正在重新连接 B站登录服务");
      nextDelay = 2500;
    } else {
      clearTimeout(state.qrTimer);
      state.qrKey = "";
      setCheckpoint("login", "failed", `${e.message}。请点击“获取 B站官方二维码”重试。`);
      toast("登录服务连续连接失败，请重新获取二维码");
    }
  } finally {
    state.qrPolling = false;
    if (nextDelay !== null) scheduleQrPoll(token, nextDelay);
  }
}

$("#qrNetworkMode").addEventListener("change", event => {
  const custom = event.target.value === "proxy";
  $("#qrProxyField").hidden = !custom;
  setCheckpoint("network", "pending", custom ? "等待填写 HTTP 代理地址" : "获取二维码时将锁定所选网络路径");
});

function renderOfficialQr(url) {
  const box = $("#qrBox");
  box.innerHTML = "";
  if (typeof window.QRCode !== "function") {
    throw new Error("本地二维码组件未加载，请刷新页面后重试");
  }
  new window.QRCode(box, {
    text: url,
    width: 184,
    height: 184,
    colorDark: "#0f172a",
    colorLight: "#ffffff",
    correctLevel: window.QRCode.CorrectLevel.M,
  });
}

$("#passwordLoginBtn").addEventListener("click", async () => {
  const btn = $("#passwordLoginBtn");
  setLoading(btn, true, "验证中...");
  $("#passwordStatus").textContent = "正在连接 B站登录流程...";
  try {
    const data = await api("/api/login/password", {
      method: "POST",
      body: JSON.stringify({
        username: $("#usernameInput").value,
        password: $("#passwordInput").value,
        captcha: $("#captchaInput").value,
        sms_code: $("#smsInput").value,
      }),
    });
    $("#passwordStatus").textContent = data.message || data.status;
    setCheckpoint("login", data.status === "failed" ? "failed" : "warning", data.message || data.status);
    toast(data.message || data.status);
  } catch (e) {
    $("#passwordStatus").textContent = e.message;
    setCheckpoint("login", "failed", e.message);
    toast(e.message);
  } finally {
    setLoading(btn, false);
  }
});

$("#browserImportBtn").addEventListener("click", async () => {
  const ok = confirm("本功能会尝试从你的本机浏览器中读取 bilibili.com 相关 Cookie，用于判断当前 B站登录状态。不会读取其他网站 Cookie，不会上传 Cookie，也不会在日志中明文保存 Cookie。");
  if (!ok) return;
  try {
    const data = await api("/api/login/import-browser", { method: "POST", body: JSON.stringify({ browser: $("#browserSelect").value }) });
    if (data.login) renderLogin(data.login);
    if (data.status === "success") $("#loginDialog").close();
    setCheckpoint("login", data.status === "success" ? "ok" : "warning", data.message || data.status);
    toast(data.message || data.status);
  } catch (e) {
    setCheckpoint("login", "failed", e.message);
    toast(e.message);
  }
});

$("#manualCookieBtn").addEventListener("click", async () => {
  const btn = $("#manualCookieBtn");
  setLoading(btn, true, "验证中...");
  try {
    const login = await api("/api/login/manual-cookie", { method: "POST", body: JSON.stringify({ cookie: $("#manualCookie").value }) });
    renderLogin(login);
    if (login.is_login) $("#loginDialog").close();
    toast(login.message);
  } catch (e) {
    setCheckpoint("login", "failed", e.message);
    toast(e.message);
  } finally {
    setLoading(btn, false);
  }
});

$("#resultActions").addEventListener("click", async (event) => {
  const btn = event.target.closest("[data-open]");
  if (!btn || btn.disabled) return;
  const original = btn.innerHTML;
  btn.disabled = true;
  btn.classList.add("is-opening");
  try {
    const result = await api("/api/task/open", {
      method: "POST",
      body: JSON.stringify({ task_id: btn.dataset.task, target: btn.dataset.open }),
    });
    toast(result.message || "已打开本地文件");
  } catch (error) {
    toast(error.message || "无法打开本地文件");
  } finally {
    btn.innerHTML = original;
    btn.disabled = false;
    btn.classList.remove("is-opening");
  }
});

$("#settingsBtn").addEventListener("click", () => {
  const settings = document.querySelector(".settings-grid");
  settings?.scrollIntoView({ behavior: "smooth", block: "center" });
  $("#outputDir").focus({ preventScroll: true });
  toast("下载设置已定位");
});

$("#openLogsDirBtn").addEventListener("click", async () => {
  const button = $("#openLogsDirBtn");
  setLoading(button, true, "正在打开...");
  try {
    await api("/api/desktop/open-logs", { method: "POST", body: "{}" });
    toast("已打开日志目录");
  } catch (error) {
    toast(error.message);
  } finally {
    setLoading(button, false);
  }
});

$("#exportDiagnosticsBtn").addEventListener("click", async () => {
  const button = $("#exportDiagnosticsBtn");
  setLoading(button, true, "正在导出...");
  try {
    const result = await api("/api/desktop/export-diagnostics", { method: "POST", body: "{}" });
    toast(`诊断包已保存：${result.path}`);
  } catch (error) {
    toast(error.message);
  } finally {
    setLoading(button, false);
  }
});

$("#topLoginBadge").addEventListener("click", () => {
  selectLoginTab("qr");
});

$("#helpBtn").addEventListener("click", () => {
  const checkpoints = document.querySelector(".checkpoint-panel");
  checkpoints?.classList.remove("attention");
  requestAnimationFrame(() => checkpoints?.classList.add("attention"));
  toast("请根据检查点中的状态与恢复建议处理异常");
});

function createQrSvg(text) {
  const qr = encodeQrV6L(text);
  const quiet = 4;
  const size = qr.length + quiet * 2;
  let paths = "";
  for (let y = 0; y < qr.length; y++) {
    for (let x = 0; x < qr.length; x++) {
      if (qr[y][x]) paths += `M${x + quiet},${y + quiet}h1v1h-1z`;
    }
  }
  return `<svg viewBox="0 0 ${size} ${size}" role="img" aria-label="B站官方扫码登录二维码"><rect width="${size}" height="${size}" fill="#fff"/><path d="${paths}" fill="#0f172a"/></svg>`;
}

function encodeQrV6L(text) {
  const version = 6;
  const size = 21 + (version - 1) * 4;
  const dataCodewords = 136;
  const eccPerBlock = 18;
  const bytes = Array.from(new TextEncoder().encode(text));
  if (bytes.length > 134) throw new Error("二维码登录 URL 过长，无法本地渲染");

  const data = makeQrData(bytes, dataCodewords);
  const blocks = [data.slice(0, 68), data.slice(68, 136)];
  const eccBlocks = blocks.map(block => reedSolomon(block, eccPerBlock));
  const codewords = [];
  for (let i = 0; i < 68; i++) for (const block of blocks) codewords.push(block[i]);
  for (let i = 0; i < eccPerBlock; i++) for (const block of eccBlocks) codewords.push(block[i]);
  const bits = codewords.flatMap(byte => [...Array(8)].map((_, i) => ((byte >>> (7 - i)) & 1) === 1));

  let best = null;
  for (let mask = 0; mask < 8; mask++) {
    const qr = blankQr(size);
    drawFunctionPatterns(qr, version);
    drawData(qr, bits, mask);
    drawFormat(qr, mask);
    const score = penalty(qr);
    if (!best || score < best.score) best = { qr, score };
  }
  return best.qr.map(row => row.map(cell => !!cell.dark));
}

function makeQrData(bytes, dataCodewords) {
  const bits = [];
  const append = (value, length) => {
    for (let i = length - 1; i >= 0; i--) bits.push((value >>> i) & 1);
  };
  append(0b0100, 4);
  append(bytes.length, 8);
  bytes.forEach(byte => append(byte, 8));
  append(0, Math.min(4, dataCodewords * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(bits.slice(i, i + 8).reduce((n, bit) => (n << 1) | bit, 0));
  for (let pad = 0; data.length < dataCodewords; pad++) data.push(pad % 2 ? 0x11 : 0xec);
  return data;
}

function blankQr(size) {
  return Array.from({ length: size }, () => Array.from({ length: size }, () => ({ dark: false, reserved: false })));
}

function setModule(qr, x, y, dark, reserved = true) {
  if (x < 0 || y < 0 || y >= qr.length || x >= qr.length) return;
  qr[y][x] = { dark, reserved };
}

function drawFunctionPatterns(qr, version) {
  const size = qr.length;
  drawFinder(qr, 0, 0);
  drawFinder(qr, size - 7, 0);
  drawFinder(qr, 0, size - 7);
  for (let i = 8; i < size - 8; i++) {
    setModule(qr, i, 6, i % 2 === 0);
    setModule(qr, 6, i, i % 2 === 0);
  }
  drawAlignment(qr, 34, 34);
  setModule(qr, 8, 4 * version + 9, true);
  reserveFormat(qr);
}

function drawFinder(qr, x, y) {
  for (let dy = -1; dy <= 7; dy++) {
    for (let dx = -1; dx <= 7; dx++) {
      const xx = x + dx, yy = y + dy;
      const dark = dx >= 0 && dx <= 6 && dy >= 0 && dy <= 6 && (dx === 0 || dx === 6 || dy === 0 || dy === 6 || (dx >= 2 && dx <= 4 && dy >= 2 && dy <= 4));
      setModule(qr, xx, yy, dark);
    }
  }
}

function drawAlignment(qr, cx, cy) {
  for (let dy = -2; dy <= 2; dy++) {
    for (let dx = -2; dx <= 2; dx++) {
      setModule(qr, cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
    }
  }
}

function reserveFormat(qr) {
  const size = qr.length;
  for (let i = 0; i < 9; i++) {
    if (i !== 6) {
      setModule(qr, 8, i, false);
      setModule(qr, i, 8, false);
    }
  }
  for (let i = 0; i < 8; i++) {
    setModule(qr, size - 1 - i, 8, false);
    setModule(qr, 8, size - 1 - i, false);
  }
}

function drawData(qr, bits, mask) {
  const size = qr.length;
  let bitIndex = 0;
  let upward = true;
  for (let x = size - 1; x >= 1; x -= 2) {
    if (x === 6) x--;
    for (let i = 0; i < size; i++) {
      const y = upward ? size - 1 - i : i;
      for (let dx = 0; dx < 2; dx++) {
        const xx = x - dx;
        if (qr[y][xx].reserved) continue;
        const bit = bitIndex < bits.length ? bits[bitIndex++] : false;
        qr[y][xx] = { dark: Boolean(bit) !== maskBit(mask, xx, y), reserved: false };
      }
    }
    upward = !upward;
  }
}

function maskBit(mask, x, y) {
  return [
    (x + y) % 2 === 0,
    y % 2 === 0,
    x % 3 === 0,
    (x + y) % 3 === 0,
    (Math.floor(y / 2) + Math.floor(x / 3)) % 2 === 0,
    ((x * y) % 2 + (x * y) % 3) === 0,
    (((x * y) % 2 + (x * y) % 3) % 2) === 0,
    (((x + y) % 2 + (x * y) % 3) % 2) === 0,
  ][mask];
}

function drawFormat(qr, mask) {
  const size = qr.length;
  const bits = formatBits(mask);
  const get = i => ((bits >>> i) & 1) === 1;
  for (let i = 0; i <= 5; i++) setModule(qr, 8, i, get(i));
  setModule(qr, 8, 7, get(6));
  setModule(qr, 8, 8, get(7));
  setModule(qr, 7, 8, get(8));
  for (let i = 9; i < 15; i++) setModule(qr, 14 - i, 8, get(i));
  for (let i = 0; i < 8; i++) setModule(qr, size - 1 - i, 8, get(i));
  for (let i = 8; i < 15; i++) setModule(qr, 8, size - 15 + i, get(i));
}

function formatBits(mask) {
  let data = (1 << 3) | mask; // ECC level L.
  let rem = data << 10;
  for (let i = 14; i >= 10; i--) if ((rem >>> i) & 1) rem ^= 0x537 << (i - 10);
  return ((data << 10) | rem) ^ 0x5412;
}

function reedSolomon(data, degree) {
  const gen = rsGenerator(degree);
  const res = Array(degree).fill(0);
  for (const byte of data) {
    const factor = byte ^ res.shift();
    res.push(0);
    gen.forEach((coef, i) => { res[i] ^= gfMul(coef, factor); });
  }
  return res;
}

function rsGenerator(degree) {
  let poly = [1];
  for (let i = 0; i < degree; i++) {
    const next = Array(poly.length + 1).fill(0);
    poly.forEach((coef, j) => {
      next[j] ^= gfMul(coef, 1);
      next[j + 1] ^= gfMul(coef, gfPow(2, i));
    });
    poly = next;
  }
  return poly.slice(1);
}

function gfMul(x, y) {
  let z = 0;
  for (let i = 7; i >= 0; i--) {
    z = (z << 1) ^ ((z >>> 7) * 0x11d);
    if ((y >>> i) & 1) z ^= x;
  }
  return z & 0xff;
}

function gfPow(x, power) {
  let y = 1;
  while (power-- > 0) y = gfMul(y, x);
  return y;
}

function penalty(qr) {
  const size = qr.length;
  let score = 0;
  for (let y = 0; y < size; y++) {
    let runColor = qr[y][0].dark, run = 1;
    for (let x = 1; x < size; x++) {
      if (qr[y][x].dark === runColor) run++;
      else { if (run >= 5) score += run - 2; runColor = qr[y][x].dark; run = 1; }
    }
    if (run >= 5) score += run - 2;
  }
  for (let x = 0; x < size; x++) {
    let runColor = qr[0][x].dark, run = 1;
    for (let y = 1; y < size; y++) {
      if (qr[y][x].dark === runColor) run++;
      else { if (run >= 5) score += run - 2; runColor = qr[y][x].dark; run = 1; }
    }
    if (run >= 5) score += run - 2;
  }
  for (let y = 0; y < size - 1; y++) for (let x = 0; x < size - 1; x++) {
    const c = qr[y][x].dark;
    if (c === qr[y][x + 1].dark && c === qr[y + 1][x].dark && c === qr[y + 1][x + 1].dark) score += 3;
  }
  const dark = qr.flat().filter(c => c.dark).length;
  score += Math.floor(Math.abs(dark * 20 / (size * size) - 10)) * 10;
  return score;
}

init().catch(err => toast(err.message)).finally(() => document.body.classList.add("app-ready"));
