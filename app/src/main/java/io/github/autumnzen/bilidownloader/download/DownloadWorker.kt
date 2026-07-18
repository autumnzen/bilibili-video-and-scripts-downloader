package io.github.autumnzen.bilidownloader.download

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.ContentValues
import android.content.Context
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.StatFs
import android.provider.MediaStore
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.FileProvider
import androidx.documentfile.provider.DocumentFile
import androidx.work.*
import io.github.autumnzen.bilidownloader.DownloaderApplication
import io.github.autumnzen.bilidownloader.R
import io.github.autumnzen.bilidownloader.domain.model.*
import io.github.autumnzen.bilidownloader.domain.subtitle.TranscriptGenerator
import io.github.autumnzen.bilidownloader.data.network.await
import io.github.autumnzen.bilidownloader.data.database.DownloadResultEntity
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.CancellationException
import okhttp3.Request
import java.io.File

class DownloadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    private val container = (context.applicationContext as DownloaderApplication).container

    override suspend fun doWork(): Result {
        val taskId = inputData.getString(KEY_TASK_ID) ?: id.toString()
        val title = sanitize(inputData.getString(KEY_TITLE).orEmpty().ifBlank { "Bilibili Video" })
        val videoUrl = inputData.getString(KEY_VIDEO_URL) ?: return failure("缺少视频流")
        val videoBackups = inputData.getStringArray(KEY_VIDEO_BACKUPS)?.toList().orEmpty()
        val videoBytes = inputData.getLong(KEY_VIDEO_BYTES, 0).takeIf { it > 0 }
        val referer = inputData.getString(KEY_REFERER)
        val audioUrl = inputData.getString(KEY_AUDIO_URL)
        val audioBackups = inputData.getStringArray(KEY_AUDIO_BACKUPS)?.toList().orEmpty()
        val audioBytes = inputData.getLong(KEY_AUDIO_BYTES, 0).takeIf { it > 0 }
        val outputTree = inputData.getString(KEY_OUTPUT_TREE)
        val bvid = inputData.getString(KEY_BVID)
        val cid = inputData.getLong(KEY_CID, 0).takeIf { it > 0 }
        val downloadSubtitles = inputData.getBoolean(KEY_SUBTITLES, true)
        val generateTranscript = inputData.getBoolean(KEY_TRANSCRIPT, true)
        setForeground(foreground("准备下载", 0))
        val taskRoots = listOfNotNull(applicationContext.externalCacheDir, applicationContext.cacheDir)
            .distinctBy(File::getAbsolutePath)
            .map { File(it, "tasks").apply { mkdirs() } }
        pruneInactiveTaskCaches(taskRoots, taskId)
        val taskDir = File(taskRoots.first(), taskId).apply { mkdirs() }
        val options = DownloadOptions(
            outputTreeUri = outputTree,
            concurrency = inputData.getInt(KEY_CONCURRENCY, 4),
            chunkBytes = inputData.getLong(KEY_CHUNK_BYTES, 8L * 1024 * 1024),
        )
        return try {
            ensureWorkingSpace(taskDir, videoBytes, audioBytes)
            val video = File(taskDir, "video.m4s")
            collectStream(taskId + "-video", StreamResource(videoUrl, videoBackups, videoBytes, "video/mp4", StreamKind.VIDEO, referer), video, options, 0, 72)
            val audio = audioUrl?.let {
                File(taskDir, "audio.m4s").also { target -> collectStream(taskId + "-audio", StreamResource(it, audioBackups, audioBytes, "audio/mp4", StreamKind.AUDIO, referer), target, options, 72, 14) }
            }
            setProgress(workDataOf("stage" to "merge", "percent" to 90, "message" to "正在合并音视频"))
            setForeground(foreground("正在合并音视频", 90))
            val merged = File(taskDir, "$title.mp4")
            PlatformMediaMerger().merge(video, audio, merged)
            val outputBytes = merged.length()
            video.delete()
            audio?.delete()
            val resultUri = exportAndRecord(taskId, merged, outputTree, "$title.mp4", "video/mp4", "VIDEO")
            val transcriptBytes = if (downloadSubtitles && bvid != null && cid != null) {
                processSubtitles(taskId, title, bvid, cid, outputTree, generateTranscript)
            } else 0L
            setProgress(workDataOf("stage" to "result", "percent" to 100, "message" to "任务完成", "result_uri" to resultUri))
            taskDir.deleteRecursively()
            Result.success(workDataOf("result_uri" to resultUri, "output_bytes" to outputBytes, "transcript_bytes" to transcriptBytes))
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Throwable) {
            Log.e(TAG, "Download task failed: ${error.message}", error)
            val noSpace = error.message.orEmpty().contains("ENOSPC", ignoreCase = true) || error.message.orEmpty().contains("No space left", ignoreCase = true)
            if (noSpace) taskDir.deleteRecursively()
            failure(if (noSpace) "设备存储空间不足，已清理本次任务缓存。请释放空间或降低清晰度后重试" else error.message ?: "下载任务失败")
        }
    }

    private fun ensureWorkingSpace(directory: File, videoBytes: Long?, audioBytes: Long?) {
        val mediaBytes = listOfNotNull(videoBytes, audioBytes).sum()
        if (mediaBytes <= 0) return
        val cachedBytes = directory.walkTopDown().filter(File::isFile).sumOf(File::length).coerceAtMost(mediaBytes)
        val available = StatFs(directory.absolutePath).availableBytes
        val required = requiredAdditionalWorkingBytes(mediaBytes, cachedBytes)
        Log.i(TAG, "Storage preflight: media=$mediaBytes, cached=$cachedBytes, additional=$required, available=$available")
        require(available >= required) {
            "设备可用空间不足：本次还需约 ${humanBytes(required)}，当前可用 ${humanBytes(available)}。已排除可回收的历史任务缓存；请降低清晰度或释放空间"
        }
    }

    private fun pruneInactiveTaskCaches(taskRoots: List<File>, currentTaskId: String) {
        val activeTaskIds = runCatching {
            val query = WorkQuery.Builder.fromStates(
                listOf(WorkInfo.State.RUNNING, WorkInfo.State.ENQUEUED, WorkInfo.State.BLOCKED),
            ).build()
            WorkManager.getInstance(applicationContext).getWorkInfos(query).get()
                .flatMap { info -> info.tags }
                .filter { it.startsWith(TASK_CACHE_TAG_PREFIX) }
                .mapTo(mutableSetOf()) { it.removePrefix(TASK_CACHE_TAG_PREFIX) }
        }.getOrElse {
            Log.w(TAG, "Unable to inspect active task caches", it)
            return
        }
        taskRoots.forEach { root ->
            root.listFiles()
                ?.filter { it.name != currentTaskId && it.name !in activeTaskIds }
                ?.forEach { stale ->
                    if (!stale.deleteRecursively()) Log.w(TAG, "Unable to remove inactive task cache: ${stale.name}")
                }
        }
    }

    private fun humanBytes(bytes: Long): String = when {
        bytes >= 1024L * 1024 * 1024 -> "%.1f GB".format(bytes / (1024.0 * 1024 * 1024))
        else -> "%.0f MB".format(bytes / (1024.0 * 1024))
    }

    private suspend fun collectStream(taskId: String, resource: StreamResource, target: File, options: DownloadOptions, base: Int, weight: Int) {
        container.downloader.download(taskId, resource, target.absolutePath, options).collect { progress ->
            if (progress.status == TaskStatus.FAILED) error(progress.message)
            if (progress.status == TaskStatus.PAUSED || progress.status == TaskStatus.CANCELLED) {
                throw CancellationException(progress.message)
            }
            val overall = base + (progress.percent * weight / 100)
            setProgress(workDataOf("stage" to progress.stage.name.lowercase(), "percent" to overall, "message" to progress.message, "speed" to progress.bytesPerSecond, "chunks_done" to progress.chunksDone, "chunks_total" to progress.chunksTotal))
            setForeground(foreground(progress.message, overall))
        }
        require(target.length() > 0) { "${resource.kind.name.lowercase()} download produced an empty file" }
        resource.expectedBytes?.takeIf { it > 0 }?.let { expected ->
            require(target.length() == expected) {
                "${resource.kind.name.lowercase()} download size mismatch: ${target.length()} / $expected"
            }
        }
    }

    private suspend fun processSubtitles(taskId: String, title: String, bvid: String, cid: Long, tree: String?, generateTranscript: Boolean): Long {
        setProgress(workDataOf("stage" to "subtitle", "percent" to 92, "message" to "正在检查官方字幕"))
        val video = VideoInfo("", ResourceKind.UGC, title, "", null, bvid, null, cid, null, 0, emptyList(), emptyList(), 0)
        val episode = Episode(1, title, bvid, null, cid)
        val tracks = when (val found = container.subtitles.subtitles(video, episode)) {
            is Outcome.Success -> found.value
            is Outcome.Failure -> emptyList()
        }
        val track = tracks.firstOrNull() ?: return 0
        val json = container.http.newCall(Request.Builder().url(track.sourceUrl).get().build()).await().use { response ->
            if (!response.isSuccessful) error("字幕下载失败：HTTP ${response.code}")
            response.body.string()
        }
        val raw = File(applicationContext.cacheDir, "tasks/$taskId/subtitle.json").apply { parentFile?.mkdirs(); writeText(json) }
        exportAndRecord(taskId, raw, tree, "$title.subtitle.json", "application/json", "SUBTITLE")
        if (!generateTranscript) return raw.length()
        val cues = TranscriptGenerator.parseBcc(json)
        val srt = File(raw.parentFile, "subtitle.srt").apply { writeText(TranscriptGenerator.toSrt(cues)) }
        val txt = File(raw.parentFile, "transcript.txt").apply { writeText(TranscriptGenerator.toText(cues)) }
        val md = File(raw.parentFile, "transcript.md").apply { writeText(TranscriptGenerator.toMarkdown(title, cues)) }
        exportAndRecord(taskId, srt, tree, "$title.subtitle.srt", "application/x-subrip", "SUBTITLE")
        exportAndRecord(taskId, txt, tree, "$title.transcript.txt", "text/plain", "TRANSCRIPT")
        exportAndRecord(taskId, md, tree, "$title.transcript.md", "text/markdown", "TRANSCRIPT")
        return txt.length() + md.length()
    }

    private suspend fun exportAndRecord(taskId: String, source: File, tree: String?, name: String, mime: String, kind: String): String {
        val uri = export(source, tree, name, mime)
        container.database.results().upsert(
            DownloadResultEntity(
                id = "$taskId:$kind:$name",
                taskId = taskId,
                kind = kind,
                name = name,
                uri = uri,
                mimeType = mime,
                bytes = source.length(),
                createdAt = System.currentTimeMillis(),
            ),
        )
        return uri
    }

    private fun export(source: File, tree: String?, name: String, mime: String = "video/mp4"): String {
        if (tree.isNullOrBlank()) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val resolver = applicationContext.contentResolver
                val relativePath = "${Environment.DIRECTORY_DOWNLOADS}/Bilibili Downloader"
                resolver.query(
                    MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                    arrayOf(MediaStore.Downloads._ID),
                    "${MediaStore.Downloads.DISPLAY_NAME}=? AND ${MediaStore.Downloads.RELATIVE_PATH}=?",
                    arrayOf(name, "$relativePath/"),
                    null,
                )?.use { cursor ->
                    while (cursor.moveToNext()) {
                        resolver.delete(Uri.withAppendedPath(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cursor.getLong(0).toString()), null, null)
                    }
                }
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, name)
                    put(MediaStore.Downloads.MIME_TYPE, mime)
                    put(MediaStore.Downloads.RELATIVE_PATH, relativePath)
                    put(MediaStore.Downloads.IS_PENDING, 1)
                }
                val target = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: error("无法创建系统下载文件")
                runCatching {
                    resolver.openOutputStream(target, "w")?.use { sink -> source.inputStream().use { it.copyTo(sink) } }
                        ?: error("无法写入系统下载文件")
                    resolver.update(target, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
                }.getOrElse {
                    resolver.delete(target, null, null)
                    throw it
                }
                return target.toString()
            }
            val output = File(applicationContext.getExternalFilesDir(null), "downloads/$name")
            output.parentFile?.mkdirs()
            source.copyTo(output, overwrite = true)
            return FileProvider.getUriForFile(applicationContext, "${applicationContext.packageName}.files", output).toString()
        }
        val directory = DocumentFile.fromTreeUri(applicationContext, Uri.parse(tree)) ?: error("输出目录权限已失效")
        directory.findFile(name)?.delete()
        val target = directory.createFile(mime, name) ?: error("无法创建输出文件")
        applicationContext.contentResolver.openOutputStream(target.uri, "w")?.use { sink -> source.inputStream().use { it.copyTo(sink) } } ?: error("无法写入输出文件")
        return target.uri.toString()
    }

    private fun failure(message: String) = Result.failure(workDataOf("error" to message))

    private fun foreground(message: String, progress: Int): ForegroundInfo {
        val manager = applicationContext.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "下载任务", NotificationManager.IMPORTANCE_LOW))
        val notification = NotificationCompat.Builder(applicationContext, CHANNEL)
            .setSmallIcon(R.drawable.ic_app).setContentTitle("Bilibili Downloader").setContentText(message)
            .setOngoing(true).setOnlyAlertOnce(true).setProgress(100, progress, progress == 0).build()
        return if (android.os.Build.VERSION.SDK_INT >= 29) ForegroundInfo(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC) else ForegroundInfo(NOTIFICATION_ID, notification)
    }

    private fun sanitize(value: String) = value.replace(Regex("[<>:\"/\\\\|?*\\p{Cntrl}]"), "_").trim().take(120)

    companion object {
        const val KEY_TASK_ID = "task_id"; const val KEY_TITLE = "title"; const val KEY_VIDEO_URL = "video_url"; const val KEY_AUDIO_URL = "audio_url"
        const val KEY_VIDEO_BACKUPS = "video_backups"; const val KEY_AUDIO_BACKUPS = "audio_backups"
        const val KEY_VIDEO_BYTES = "video_bytes"; const val KEY_AUDIO_BYTES = "audio_bytes"
        const val KEY_REFERER = "referer"
        const val TASK_CACHE_TAG_PREFIX = "task-cache:"
        const val KEY_OUTPUT_TREE = "output_tree"; const val KEY_CONCURRENCY = "concurrency"; const val KEY_CHUNK_BYTES = "chunk_bytes"
        const val KEY_BVID = "bvid"; const val KEY_CID = "cid"; const val KEY_SUBTITLES = "subtitles"; const val KEY_TRANSCRIPT = "transcript"
        private const val CHANNEL = "download_tasks"; private const val NOTIFICATION_ID = 1001
        private const val TAG = "DownloadWorker"
    }
}

internal fun requiredAdditionalWorkingBytes(mediaBytes: Long, cachedBytes: Long = 0): Long {
    val doubled = if (mediaBytes > Long.MAX_VALUE / 2) Long.MAX_VALUE else mediaBytes * 2
    val peak = (doubled + 128L * 1024 * 1024).coerceAtLeast(doubled)
    return (peak - cachedBytes.coerceIn(0, mediaBytes)).coerceAtLeast(128L * 1024 * 1024)
}
