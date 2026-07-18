package io.github.autumnzen.bilidownloader.download

import io.github.autumnzen.bilidownloader.data.network.await
import io.github.autumnzen.bilidownloader.domain.DownloadEngine
import io.github.autumnzen.bilidownloader.domain.download.ByteRange
import io.github.autumnzen.bilidownloader.domain.download.RangePlanner
import io.github.autumnzen.bilidownloader.domain.model.*
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.sync.Semaphore
import okhttp3.OkHttpClient
import okhttp3.Request
import android.util.Log
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong

class RangeDownloadEngine(private val client: OkHttpClient) : DownloadEngine {
    private val jobs = ConcurrentHashMap<String, Job>()
    private val pauseRequests = ConcurrentHashMap.newKeySet<String>()
    private val cancelRequests = ConcurrentHashMap.newKeySet<String>()

    override fun download(taskId: String, resource: StreamResource, destinationPath: String, options: DownloadOptions): Flow<TaskProgress> = callbackFlow {
        val job = launch(Dispatchers.IO) {
            val output = File(destinationPath)
            val chunksDir = File(output.parentFile, "${output.name}.chunks").apply { mkdirs() }
            try {
                val probe = probe(resource)
                val total = resource.expectedBytes ?: probe.totalBytes
                val ranges = if (options.resume && probe.supportsRanges && total != null) RangePlanner.plan(total, options.chunkBytes) else emptyList()
                Log.i(TAG, "${resource.kind} download started: bytes=${total ?: -1}, ranges=${ranges.size}, mirrors=${resource.urls().size}")
                if (ranges.isEmpty()) {
                    downloadSingle(taskId, resource, output, options.resume, total) { done, speed ->
                        trySend(progress(taskId, resource.kind, done, total, speed, 0, 0))
                    }
                } else {
                    downloadRanges(taskId, resource, ranges, chunksDir, options) { done, chunks, speed ->
                        trySend(progress(taskId, resource.kind, done, total, speed, chunks, ranges.size))
                    }
                    combine(ranges, chunksDir, output)
                }
                send(TaskProgress(taskId, TaskStatus.DOWNLOADING, stage(resource.kind), 100, output.length(), total, message = "${label(resource.kind)}下载完成"))
                close()
            } catch (e: CancellationException) {
                val paused = taskId in pauseRequests
                trySend(TaskProgress(taskId, if (paused) TaskStatus.PAUSED else TaskStatus.CANCELLED, stage(resource.kind), message = if (paused) "任务已暂停" else "任务已取消"))
                close()
            } catch (e: Exception) {
                Log.e(TAG, "${resource.kind} download failed: ${e.message}", e)
                trySend(TaskProgress(taskId, TaskStatus.FAILED, stage(resource.kind), message = "下载失败：${e.message}", errorCode = "DOWNLOAD_ERROR"))
                close(e)
            } finally {
                jobs.remove(taskId); pauseRequests.remove(taskId); cancelRequests.remove(taskId)
            }
        }
        jobs[taskId] = job
        awaitClose { if (job.isActive) job.cancel() }
    }

    override suspend fun pause(taskId: String) { pauseRequests += taskId; jobs[taskId]?.cancel() }
    override suspend fun cancel(taskId: String) { cancelRequests += taskId; jobs[taskId]?.cancel() }

    private data class Probe(val totalBytes: Long?, val supportsRanges: Boolean)

    private suspend fun probe(resource: StreamResource): Probe {
        for (url in resource.urls()) {
            for (withOrigin in listOf(true, false)) {
                val result = runCatching {
                    client.newCall(mediaRequest(url, resource, "bytes=0-0", withOrigin).build()).await().use { response ->
                    if (response.code !in 200..299) error("HTTP ${response.code}（${response.request.url.host}，${if (withOrigin) "含 Origin" else "无 Origin"}）")
                    val range = response.header("Content-Range")
                    Probe(
                        totalBytes = range?.substringAfter('/')?.toLongOrNull()
                            ?: response.header("Content-Length")?.toLongOrNull()?.takeIf { response.code == 200 },
                        supportsRanges = response.code == 206 && range?.startsWith("bytes 0-0/") == true,
                    )
                    }
                }.getOrNull()
                if (result != null) return result
            }
        }
        return Probe(resource.expectedBytes, false)
    }

    private suspend fun downloadRanges(taskId: String, resource: StreamResource, ranges: List<ByteRange>, chunksDir: File, options: DownloadOptions, update: (Long, Int, Long) -> Unit) = coroutineScope {
        val completedBytes = AtomicLong(0)
        val completedChunks = AtomicInteger(0)
        val started = System.nanoTime()
        val queue = ranges.filter { range ->
            val complete = chunkFile(chunksDir, range).length() == range.size
            if (complete) { completedBytes.addAndGet(range.size); completedChunks.incrementAndGet() }
            !complete
        }
        update(completedBytes.get(), completedChunks.get(), 0)
        val semaphore = Semaphore(options.concurrency.coerceIn(1, 8))
        queue.map { range -> async {
            semaphore.acquire()
            try {
                downloadChunk(taskId, resource, range, chunkFile(chunksDir, range), options) { delta ->
                    val bytes = completedBytes.addAndGet(delta)
                    val seconds = (System.nanoTime() - started).coerceAtLeast(1) / 1_000_000_000.0
                    update(bytes, completedChunks.get(), (bytes / seconds).toLong())
                }
                completedChunks.incrementAndGet()
                update(completedBytes.get(), completedChunks.get(), 0)
            } finally { semaphore.release() }
        } }.awaitAll()
    }

    private suspend fun downloadChunk(taskId: String, resource: StreamResource, range: ByteRange, file: File, options: DownloadOptions, update: (Long) -> Unit) {
        var lastError: Throwable? = null
        val urls = resource.urls()
        repeat(maxOf(4, urls.size * 2)) { attempt ->
            ensureActiveTask(taskId)
            runCatching {
                var existing = file.length().coerceAtMost(range.size)
                if (!options.resume && existing > 0) { file.delete(); existing = 0 }
                if (existing == range.size) return
                val request = mediaRequest(urls[(attempt / 2) % urls.size], resource, "bytes=${range.start + existing}-${range.endInclusive}", attempt % 2 == 0).build()
                client.newCall(request).await().use { response ->
                    if (response.code != 206) error("服务器未接受分片请求（HTTP ${response.code}，${response.request.url.host}，${if (attempt % 2 == 0) "含 Origin" else "无 Origin"}）")
                    val contentRange = response.header("Content-Range").orEmpty()
                    if (!contentRange.startsWith("bytes ${range.start + existing}-")) error("服务器返回了错误的分片范围")
                    FileOutputStream(file, existing > 0).use { sink -> copyBody(taskId, response.body.byteStream(), sink, update) }
                }
                require(file.length() == range.size) { "分片 ${range.index} 大小不匹配" }
            }.onSuccess { return }.onFailure { lastError = it }
            delay((500L shl attempt.coerceAtMost(3)).coerceAtMost(4_000L))
        }
        throw lastError ?: IllegalStateException("分片 ${range.index} 下载失败")
    }

    private suspend fun downloadSingle(taskId: String, resource: StreamResource, output: File, resume: Boolean, total: Long?, update: (Long, Long) -> Unit) {
        val urls = resource.urls()
        var lastError: Throwable? = null
        val started = System.nanoTime()
        repeat(maxOf(4, urls.size * 2)) { attempt ->
            ensureActiveTask(taskId)
            runCatching {
                var existing = output.length().takeIf { resume && it > 0 && (total == null || it < total) } ?: 0L
                val range = existing.takeIf { it > 0 }?.let { "bytes=$it-" }
                val builder = mediaRequest(urls[(attempt / 2) % urls.size], resource, range, attempt % 2 == 0)
                client.newCall(builder.build()).await().use { response ->
                    if (response.code !in 200..299) error("HTTP ${response.code}（${response.request.url.host}，${if (attempt % 2 == 0) "含 Origin" else "无 Origin"}）")
                    if (existing > 0 && response.code != 206) { existing = 0; output.delete() }
                    output.parentFile?.mkdirs()
                    var done = existing
                    FileOutputStream(output, existing > 0).use { sink ->
                        copyBody(taskId, response.body.byteStream(), sink) { delta ->
                            done += delta
                            val seconds = (System.nanoTime() - started).coerceAtLeast(1) / 1_000_000_000.0
                            update(done, (done / seconds).toLong())
                        }
                    }
                }
                if (total != null) require(output.length() == total) { "文件大小不匹配：${output.length()} / $total" }
            }.onSuccess { return }.onFailure { lastError = it }
            delay((500L shl attempt.coerceAtMost(3)).coerceAtMost(4_000L))
        }
        throw lastError ?: IllegalStateException("所有下载线路均不可用")
    }

    private suspend fun copyBody(taskId: String, source: java.io.InputStream, sink: FileOutputStream, update: (Long) -> Unit) {
        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
        while (true) {
            ensureActiveTask(taskId)
            val read = source.read(buffer)
            if (read < 0) break
            sink.write(buffer, 0, read); update(read.toLong())
        }
    }

    private fun combine(ranges: List<ByteRange>, chunksDir: File, output: File) {
        output.parentFile?.mkdirs()
        FileOutputStream(output).use { sink ->
            ranges.forEach { range ->
                val chunk = chunkFile(chunksDir, range)
                chunk.inputStream().use { source -> source.copyTo(sink) }
                check(chunk.delete()) { "分片 ${range.index} 合并后无法释放" }
            }
        }
        require(output.length() == ranges.sumOf(ByteRange::size)) { "合并分片大小不匹配" }
        chunksDir.delete()
    }

    private suspend fun ensureActiveTask(taskId: String) {
        if (taskId in pauseRequests || taskId in cancelRequests) throw CancellationException()
        currentCoroutineContext().ensureActive()
    }

    private fun StreamResource.urls() = (listOf(url) + backupUrls).filter(String::isNotBlank).distinct()
    private fun mediaRequest(url: String, resource: StreamResource, range: String?, withOrigin: Boolean): Request.Builder = Request.Builder()
        .url(url).get()
        .header("Accept", "*/*")
        .header("Referer", resource.referer?.takeIf(String::isNotBlank) ?: "https://www.bilibili.com/")
        .header("Sec-Fetch-Dest", "video")
        .header("Sec-Fetch-Mode", "no-cors")
        .apply {
            range?.let { header("Range", it) }
            if (withOrigin) header("Origin", "https://www.bilibili.com") else removeHeader("Origin")
        }
    private fun chunkFile(dir: File, range: ByteRange) = File(dir, "%06d.part".format(range.index))
    private fun stage(kind: StreamKind) = if (kind == StreamKind.VIDEO) TaskStage.VIDEO else TaskStage.AUDIO
    private fun label(kind: StreamKind) = if (kind == StreamKind.VIDEO) "视频流" else "音频流"
    private fun progress(taskId: String, kind: StreamKind, done: Long, total: Long?, speed: Long, chunks: Int, chunkTotal: Int): TaskProgress {
        val percent = total?.takeIf { it > 0 }?.let { ((done * 100) / it).toInt().coerceIn(0, 100) } ?: 0
        return TaskProgress(taskId, TaskStatus.DOWNLOADING, stage(kind), percent, done, total, speed, total?.let { (it - done).coerceAtLeast(0) / speed.coerceAtLeast(1) }, chunks, chunkTotal, message = "正在下载${label(kind)}")
    }

    companion object { private const val TAG = "RangeDownloadEngine" }
}
