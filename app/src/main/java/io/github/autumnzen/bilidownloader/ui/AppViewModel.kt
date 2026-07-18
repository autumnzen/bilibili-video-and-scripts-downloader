package io.github.autumnzen.bilidownloader.ui

import android.app.Application
import android.content.ContentValues
import android.net.Uri
import android.provider.MediaStore
import androidx.core.content.FileProvider
import androidx.documentfile.provider.DocumentFile
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.work.*
import io.github.autumnzen.bilidownloader.DownloaderApplication
import io.github.autumnzen.bilidownloader.domain.model.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.collectLatest
import io.github.autumnzen.bilidownloader.download.DownloadWorker
import io.github.autumnzen.bilidownloader.security.NetscapeCookieParser
import io.github.autumnzen.bilidownloader.data.database.DownloadResultEntity
import java.util.UUID
import java.io.File

data class AppUiState(
    val input: String = "",
    val account: Account = Account(),
    val loginState: LoginState = LoginState.VERIFYING,
    val video: VideoInfo? = null,
    val options: DownloadOptions = DownloadOptions(),
    val progress: TaskProgress = TaskProgress(),
    val isResolving: Boolean = false,
    val loginCenterOpen: Boolean = false,
    val loginTab: Int = 0,
    val files: List<DownloadResultEntity> = emptyList(),
    val qrUrl: String? = null,
    val loginMessage: String? = null,
    val message: String? = null,
)

class AppViewModel(application: Application) : AndroidViewModel(application) {
    private val container = (application as DownloaderApplication).container
    private val _state = MutableStateFlow(AppUiState())
    val state: StateFlow<AppUiState> = _state.asStateFlow()
    private val taskPreferences = application.getSharedPreferences("active_download", 0)
    private val hiddenFilesPreferences = application.getSharedPreferences("hidden_download_results", 0)
    private var activeBatchName: String? = null
    private var resumableInputs: List<Data> = emptyList()
    init {
        verifyLogin()
        importLegacyDownloads()
        viewModelScope.launch {
            container.database.results().observeAll().collectLatest { files ->
                _state.value = _state.value.copy(files = files)
            }
        }
        taskPreferences.getString(KEY_ACTIVE_BATCH, null)?.let { batchName ->
            activeBatchName = batchName
            observeBatch(batchName, emptyList())
        }
    }

    private fun importLegacyDownloads() = viewModelScope.launch(Dispatchers.IO) {
        val directory = File(getApplication<Application>().getExternalFilesDir(null), "downloads")
        val hiddenUris = hiddenFilesPreferences.getStringSet(KEY_HIDDEN_FILE_URIS, emptySet()).orEmpty()
        directory.listFiles()?.filter(File::isFile)?.forEach { file ->
            val extension = file.extension.lowercase()
            val (kind, mime) = when (extension) {
                "mp4", "m4v" -> "VIDEO" to "video/mp4"
                "srt" -> "SUBTITLE" to "application/x-subrip"
                "json" -> "SUBTITLE" to "application/json"
                "md" -> "TRANSCRIPT" to "text/markdown"
                else -> "TRANSCRIPT" to "text/plain"
            }
            val uri = FileProvider.getUriForFile(getApplication(), "${getApplication<Application>().packageName}.files", file)
            if (uri.toString() in hiddenUris) return@forEach
            container.database.results().upsert(
                DownloadResultEntity(
                    id = "legacy:${file.absolutePath}", taskId = "legacy", kind = kind,
                    name = file.name, uri = uri.toString(), mimeType = mime,
                    bytes = file.length(), createdAt = file.lastModified(),
                ),
            )
        }
    }

    fun setInput(value: String) {
        if (value == _state.value.input) return
        _state.value = _state.value.copy(input = value, video = null, progress = TaskProgress(message = "等待解析"), message = null)
    }
    fun setLoginCenter(open: Boolean, tab: Int = _state.value.loginTab) {
        _state.value = _state.value.copy(loginCenterOpen = open, loginTab = tab.coerceIn(0, 2))
    }
    fun setOptions(options: DownloadOptions) { _state.value = _state.value.copy(options = options) }
    fun clearMessage() { _state.value = _state.value.copy(message = null) }

    fun renameFile(file: DownloadResultEntity, requestedName: String) = viewModelScope.launch(Dispatchers.IO) {
        val clean = requestedName.replace(Regex("[\\/:*?\"<>|\\p{Cntrl}]"), "_").trim().take(160)
        if (clean.isBlank()) {
            _state.value = _state.value.copy(message = "文件名不能为空")
            return@launch
        }
        val originalExtension = file.name.substringAfterLast('.', "")
        val finalName = if ('.' !in clean && originalExtension.isNotBlank()) "$clean.$originalExtension" else clean
        val uri = Uri.parse(file.uri)
        val renamed = runCatching { when {
            uri.authority == "${getApplication<Application>().packageName}.files" -> {
                val source = File(getApplication<Application>().getExternalFilesDir(null), "downloads/${file.name}")
                val target = File(source.parentFile, finalName)
                source.exists() && source.renameTo(target)
            }
            uri.scheme == "content" -> {
                val mediaUpdated = getApplication<Application>().contentResolver.update(
                    uri, ContentValues().apply { put(MediaStore.MediaColumns.DISPLAY_NAME, finalName) }, null, null,
                ) > 0
                mediaUpdated || (DocumentFile.fromSingleUri(getApplication(), uri)?.renameTo(finalName) == true)
            }
            else -> false
        } }.getOrDefault(false)
        if (renamed) {
            val legacyTarget = if (uri.authority == "${getApplication<Application>().packageName}.files") {
                val target = File(getApplication<Application>().getExternalFilesDir(null), "downloads/$finalName")
                target
            } else null
            val updatedUri = legacyTarget?.let { FileProvider.getUriForFile(getApplication(), "${getApplication<Application>().packageName}.files", it).toString() } ?: file.uri
            val updatedId = legacyTarget?.let { "legacy:${it.absolutePath}" } ?: file.id
            if (updatedId != file.id) container.database.results().delete(file.id)
            container.database.results().upsert(file.copy(id = updatedId, name = finalName, uri = updatedUri))
            _state.value = _state.value.copy(message = "文件已重命名")
        } else _state.value = _state.value.copy(message = "无法重命名：存储目录可能未授予修改权限")
    }

    fun moveFile(file: DownloadResultEntity, targetTree: Uri) = viewModelScope.launch(Dispatchers.IO) {
        val resolver = getApplication<Application>().contentResolver
        val directory = DocumentFile.fromTreeUri(getApplication(), targetTree)
        val target = directory?.findFile(file.name) ?: directory?.createFile(file.mimeType, file.name)
        if (target?.uri == Uri.parse(file.uri)) {
            _state.value = _state.value.copy(message = "文件已经位于所选目录")
            return@launch
        }
        val copied = runCatching {
            requireNotNull(target) { "无法在目标目录创建文件" }
            resolver.openInputStream(Uri.parse(file.uri))!!.use { input ->
                resolver.openOutputStream(target.uri, "w")!!.use { output -> input.copyTo(output) }
            }
            true
        }.getOrDefault(false)
        if (copied && target != null && deletePhysicalFile(file)) {
            container.database.results().upsert(file.copy(uri = target.uri.toString(), createdAt = System.currentTimeMillis()))
            _state.value = _state.value.copy(message = "文件已移动到所选目录")
        } else {
            if (copied) target?.delete()
            _state.value = _state.value.copy(message = "移动失败：源文件无法删除，请重新授权目录")
        }
    }

    fun deleteFile(file: DownloadResultEntity) = viewModelScope.launch(Dispatchers.IO) {
        if (deletePhysicalFile(file)) {
            container.database.results().delete(file.id)
            _state.value = _state.value.copy(message = "文件已删除")
        } else _state.value = _state.value.copy(message = "删除失败：存储权限可能已失效")
    }

    fun removeFiles(files: List<DownloadResultEntity>, deleteLocalFiles: Boolean) = viewModelScope.launch(Dispatchers.IO) {
        if (files.isEmpty()) return@launch
        var removed = 0
        var failed = 0
        val hiddenUris = hiddenFilesPreferences.getStringSet(KEY_HIDDEN_FILE_URIS, emptySet()).orEmpty().toMutableSet()
        files.forEach { file ->
            val canRemove = !deleteLocalFiles || deletePhysicalFile(file)
            if (canRemove) {
                container.database.results().delete(file.id)
                if (!deleteLocalFiles) hiddenUris += file.uri
                removed++
            } else failed++
        }
        hiddenFilesPreferences.edit().putStringSet(KEY_HIDDEN_FILE_URIS, hiddenUris).apply()
        _state.value = _state.value.copy(message = when {
            failed > 0 -> "已处理 $removed 个文件，$failed 个本地文件因存储权限不足未能删除"
            deleteLocalFiles -> "已从设备删除 $removed 个文件"
            else -> "已从文件列表移除 $removed 个项目，本地文件仍然保留"
        })
    }

    private fun deletePhysicalFile(file: DownloadResultEntity): Boolean {
        val uri = Uri.parse(file.uri)
        return if (uri.authority == "${getApplication<Application>().packageName}.files") {
            File(getApplication<Application>().getExternalFilesDir(null), "downloads/${file.name}").delete()
        } else runCatching { getApplication<Application>().contentResolver.delete(uri, null, null) > 0 }.getOrDefault(false)
    }

    fun verifyLogin() = viewModelScope.launch {
        _state.value = _state.value.copy(loginState = LoginState.VERIFYING)
        when (val result = container.login.verify()) {
            is Outcome.Success -> _state.value = _state.value.copy(account = result.value, loginState = LoginState.LOGGED_IN)
            is Outcome.Failure -> _state.value = _state.value.copy(account = Account(), loginState = LoginState.LOGGED_OUT)
        }
    }

    fun saveManualCookie(cookie: String) = saveCookie(cookie, LoginMethod.MANUAL_COOKIE)
    fun saveSmsCookie(cookie: String) = saveCookie(cookie, LoginMethod.SMS)
    fun importCookieFile(content: String) {
        val cookie = NetscapeCookieParser.bilibiliCookie(content)
        if (cookie.isBlank()) _state.value = _state.value.copy(message = "文件中未找到 bilibili.com Cookie")
        else saveCookie(cookie, LoginMethod.COOKIE_FILE)
    }

    private fun saveCookie(cookie: String, method: LoginMethod) = viewModelScope.launch {
        if (cookie.isBlank()) { _state.value = _state.value.copy(message = "Cookie 不能为空"); return@launch }
        when (val verified = container.login.saveAndVerify(cookie.trim(), method)) {
            is Outcome.Success -> _state.value = _state.value.copy(account = verified.value, loginState = LoginState.LOGGED_IN, loginCenterOpen = false, message = "登录状态验证成功")
            is Outcome.Failure -> _state.value = _state.value.copy(loginState = LoginState.IMPORTED_UNVERIFIED, message = verified.error.userMessage)
        }
    }

    fun logout() = viewModelScope.launch {
        container.sessionStore.clear()
        _state.value = _state.value.copy(account = Account(), loginState = LoginState.LOGGED_OUT, message = "本地登录状态已清除")
    }

    fun startQrLogin() = viewModelScope.launch {
        _state.value = _state.value.copy(qrUrl = null, loginMessage = "正在获取官方二维码")
        when (val created = container.login.createQr()) {
            is Outcome.Failure -> _state.value = _state.value.copy(loginMessage = created.error.userMessage)
            is Outcome.Success -> {
                _state.value = _state.value.copy(qrUrl = created.value.url, loginMessage = "等待扫码")
                repeat(90) {
                    delay(2_000)
                    when (val polled = container.login.poll(created.value)) {
                        is Outcome.Failure -> { _state.value = _state.value.copy(loginMessage = polled.error.userMessage); return@launch }
                        is Outcome.Success -> when (val status = polled.value) {
                            io.github.autumnzen.bilidownloader.domain.QrPollState.Waiting -> _state.value = _state.value.copy(loginMessage = "等待扫码")
                            io.github.autumnzen.bilidownloader.domain.QrPollState.Scanned -> _state.value = _state.value.copy(loginMessage = "已扫码，请在手机端确认")
                            io.github.autumnzen.bilidownloader.domain.QrPollState.Expired -> { _state.value = _state.value.copy(loginMessage = "二维码已过期，请重新获取"); return@launch }
                            is io.github.autumnzen.bilidownloader.domain.QrPollState.Confirmed -> {
                                _state.value = _state.value.copy(account = status.account, loginState = LoginState.LOGGED_IN, loginCenterOpen = false, loginMessage = "登录成功")
                                return@launch
                            }
                        }
                    }
                }
                _state.value = _state.value.copy(loginMessage = "二维码已过期，请重新获取")
            }
        }
    }

    fun resolve() = viewModelScope.launch {
        val input = _state.value.input
        _state.value = _state.value.copy(video = null, isResolving = true, progress = TaskProgress(status = TaskStatus.RESOLVING, stage = TaskStage.RESOLVE, message = "正在解析视频信息"), message = null)
        when (val result = container.resolver.resolve(input)) {
            is Outcome.Success -> _state.value = _state.value.copy(
                video = result.value,
                options = _state.value.options.copy(
                    qualityId = _state.value.options.qualityId?.takeIf { selected -> result.value.qualities.any { it.id == selected } },
                    selectedEpisodeIndexes = setOf(result.value.episodes.firstOrNull()?.index ?: 1),
                ),
                isResolving = false,
                progress = TaskProgress(status = TaskStatus.READY, stage = TaskStage.RESOLVE, message = "已获取视频信息"),
            )
            is Outcome.Failure -> _state.value = _state.value.copy(isResolving = false, progress = TaskProgress(status = TaskStatus.FAILED, stage = TaskStage.RESOLVE, message = result.error.userMessage, errorCode = result.error.code), message = result.error.userMessage)
        }
    }

    fun inspectDownload() = viewModelScope.launch {
        val video = _state.value.video ?: return@launch
        val selected = video.episodes.filter { it.index in _state.value.options.selectedEpisodeIndexes }.ifEmpty { video.episodes.take(1) }
        if (selected.isEmpty()) return@launch
        _state.value = _state.value.copy(progress = TaskProgress(status = TaskStatus.VALIDATING_LOGIN, stage = TaskStage.LOGIN, percent = 4, message = "正在验证登录状态"))
        val resolved = mutableListOf<Pair<Episode, PlayResources>>()
        var estimatedTotal = 0L
        for ((position, episode) in selected.withIndex()) {
            _state.value = _state.value.copy(progress = _state.value.progress.copy(message = "正在获取第 ${position + 1}/${selected.size} 集播放地址"))
            when (val result = container.playUrls.resources(video, episode, _state.value.options.qualityId)) {
                is Outcome.Success -> {
                    resolved += episode to result.value
                    estimatedTotal += listOfNotNull(result.value.video?.expectedBytes, result.value.audio?.expectedBytes).sum()
                }
                is Outcome.Failure -> {
                    _state.value = _state.value.copy(progress = TaskProgress(status = TaskStatus.FAILED, stage = TaskStage.VIDEO, percent = 8, message = "P${episode.index}：${result.error.userMessage}", errorCode = result.error.code), message = result.error.userMessage)
                    return@launch
                }
            }
        }
        val estimated = estimatedTotal.takeIf { it > 0 }
        _state.value = _state.value.copy(video = video.copy(estimatedVideoBytes = estimated), progress = TaskProgress(status = TaskStatus.READY, stage = TaskStage.VIDEO, percent = 8, bytesTotal = estimated, message = "${selected.size} 集下载资源已就绪"))
        enqueueDownloadBatch(video, resolved)
    }

    private fun createDownloadInput(video: VideoInfo, episode: Episode, resources: PlayResources, multiple: Boolean): Data? {
        val videoStream = resources.video ?: run { _state.value = _state.value.copy(message = "未找到视频流"); return null }
        val taskId = UUID.randomUUID().toString()
        val outputTitle = if (multiple) "${video.title} - P${episode.index} ${episode.title}" else video.title
        return workDataOf(
            DownloadWorker.KEY_TASK_ID to taskId,
            DownloadWorker.KEY_TITLE to outputTitle,
            DownloadWorker.KEY_VIDEO_URL to videoStream.url,
            DownloadWorker.KEY_VIDEO_BACKUPS to videoStream.backupUrls.toTypedArray(),
            DownloadWorker.KEY_VIDEO_BYTES to (videoStream.expectedBytes ?: 0L),
            DownloadWorker.KEY_AUDIO_URL to resources.audio?.url,
            DownloadWorker.KEY_AUDIO_BACKUPS to (resources.audio?.backupUrls?.toTypedArray() ?: emptyArray<String>()),
            DownloadWorker.KEY_AUDIO_BYTES to (resources.audio?.expectedBytes ?: 0L),
            DownloadWorker.KEY_REFERER to video.canonicalUrl,
            DownloadWorker.KEY_OUTPUT_TREE to _state.value.options.outputTreeUri,
            DownloadWorker.KEY_CONCURRENCY to _state.value.options.concurrency,
            DownloadWorker.KEY_CHUNK_BYTES to _state.value.options.chunkBytes,
            DownloadWorker.KEY_BVID to (episode.bvid ?: video.bvid),
            DownloadWorker.KEY_CID to (episode.cid ?: video.cid ?: 0L),
            DownloadWorker.KEY_SUBTITLES to _state.value.options.downloadSubtitles,
            DownloadWorker.KEY_TRANSCRIPT to _state.value.options.generateTranscript,
        )
    }

    private fun enqueueDownloadBatch(video: VideoInfo, resources: List<Pair<Episode, PlayResources>>) {
        val inputs = resources.mapNotNull { (episode, streams) -> createDownloadInput(video, episode, streams, resources.size > 1 || video.episodes.size > 1) }
        if (inputs.isEmpty()) return
        resumableInputs = inputs
        enqueueBatch(inputs)
    }

    private fun enqueueBatch(inputs: List<Data>) {
        val batchName = "bilibili-batch-${UUID.randomUUID()}"
        val requests = inputs.map { input -> OneTimeWorkRequestBuilder<DownloadWorker>()
            .setInputData(input)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .addTag(batchName)
            .addTag(DownloadWorker.TASK_CACHE_TAG_PREFIX + input.getString(DownloadWorker.KEY_TASK_ID).orEmpty())
            .build() }
        activeBatchName = batchName
        taskPreferences.edit().putString(KEY_ACTIVE_BATCH, batchName).apply()
        val manager = WorkManager.getInstance(getApplication())
        var continuation = manager.beginUniqueWork(batchName, ExistingWorkPolicy.REPLACE, requests.first())
        requests.drop(1).forEach { continuation = continuation.then(it) }
        continuation.enqueue()
        observeBatch(batchName, inputs)
    }

    private fun observeBatch(batchName: String, inputs: List<Data>) {
        val manager = WorkManager.getInstance(getApplication())
        viewModelScope.launch {
            manager.getWorkInfosForUniqueWorkFlow(batchName).collectLatest { infos ->
                if (infos.isEmpty()) return@collectLatest
                val failed = infos.firstOrNull { it.state == WorkInfo.State.FAILED }
                val currentIndex = infos.indexOfFirst { it.state == WorkInfo.State.RUNNING }.takeIf { it >= 0 }
                    ?: infos.indexOfFirst { it.state in setOf(WorkInfo.State.ENQUEUED, WorkInfo.State.BLOCKED) }.takeIf { it >= 0 }
                    ?: infos.lastIndex
                val info = failed ?: infos[currentIndex]
                val data = info.progress
                val completed = infos.count { it.state == WorkInfo.State.SUCCEEDED }
                val itemPercent = data.getInt("percent", if (info.state == WorkInfo.State.SUCCEEDED) 100 else 0)
                val percent = ((completed * 100 + itemPercent) / infos.size).coerceIn(0, 100)
                val stage = runCatching { TaskStage.valueOf(data.getString("stage")?.uppercase() ?: "VIDEO") }.getOrDefault(TaskStage.VIDEO)
                val status = when {
                    failed != null -> TaskStatus.FAILED
                    infos.all { it.state == WorkInfo.State.SUCCEEDED } -> TaskStatus.COMPLETED
                    infos.any { it.state == WorkInfo.State.RUNNING } -> if (stage == TaskStage.MERGE) TaskStatus.MERGING else TaskStatus.DOWNLOADING
                    infos.any { it.state == WorkInfo.State.CANCELLED } -> if (resumableInputs.isNotEmpty()) TaskStatus.PAUSED else TaskStatus.CANCELLED
                    else -> TaskStatus.READY
                }
                val taskId = inputs.getOrNull(currentIndex)?.getString(DownloadWorker.KEY_TASK_ID).orEmpty()
                val outputBytes = infos.sumOf { it.outputData.getLong("output_bytes", 0) }
                val transcriptBytes = infos.sumOf { it.outputData.getLong("transcript_bytes", 0) }
                if (infos.all { it.state.isFinished }) {
                    taskPreferences.edit().remove(KEY_ACTIVE_BATCH).apply()
                    if (activeBatchName == batchName) activeBatchName = null
                }
                _state.value = _state.value.copy(progress = TaskProgress(
                    taskId = taskId, status = status, stage = if (status == TaskStatus.COMPLETED) TaskStage.RESULT else stage,
                    percent = percent, bytesPerSecond = data.getLong("speed", 0), chunksDone = data.getInt("chunks_done", 0), chunksTotal = data.getInt("chunks_total", 0),
                    message = when { failed != null -> failed.outputData.getString("error") ?: "第 ${currentIndex + 1} 集任务失败"; status == TaskStatus.COMPLETED -> "${infos.size} 集任务全部完成"; status == TaskStatus.PAUSED -> "批量任务已暂停，已下载分片将保留"; else -> "第 ${currentIndex + 1}/${infos.size} 集 · ${data.getString("message") ?: "等待后台任务"}" },
                    errorCode = if (failed != null) "DOWNLOAD_ERROR" else null,
                ), video = if (status == TaskStatus.COMPLETED) _state.value.video?.copy(
                    estimatedVideoBytes = outputBytes.takeIf { it > 0 },
                    estimatedTranscriptBytes = transcriptBytes.takeIf { it > 0 },
                ) else _state.value.video)
            }
        }
    }

    fun pauseDownload() {
        activeBatchName?.let { WorkManager.getInstance(getApplication()).cancelUniqueWork(it) }
        taskPreferences.edit().remove(KEY_ACTIVE_BATCH).apply()
        activeBatchName = null
        _state.value = _state.value.copy(progress = _state.value.progress.copy(status = TaskStatus.PAUSED, message = "任务已暂停，已下载分片将保留"))
    }

    fun resumeDownload() {
        if (resumableInputs.isEmpty()) return
        enqueueBatch(resumableInputs)
        _state.value = _state.value.copy(progress = _state.value.progress.copy(status = TaskStatus.READY, message = "正在恢复任务"))
    }

    fun cancelDownload() {
        val batch = activeBatchName
        resumableInputs = emptyList()
        batch?.let { WorkManager.getInstance(getApplication()).cancelUniqueWork(it) }
        taskPreferences.edit().remove(KEY_ACTIVE_BATCH).apply()
        activeBatchName = null
        _state.value = _state.value.copy(progress = _state.value.progress.copy(status = TaskStatus.CANCELLED, message = "任务已取消，已完成文件与分片未删除"))
    }

    companion object {
        private const val KEY_ACTIVE_BATCH = "active_batch_name"
        private const val KEY_HIDDEN_FILE_URIS = "hidden_file_uris"
    }
}
