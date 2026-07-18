package io.github.autumnzen.bilidownloader.download

import io.github.autumnzen.bilidownloader.domain.model.DownloadOptions
import io.github.autumnzen.bilidownloader.domain.model.StreamKind
import io.github.autumnzen.bilidownloader.domain.model.StreamResource
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class RangeDownloadEngineTest {
    @get:Rule val temporaryFolder = TemporaryFolder()

    @Test fun emitsCompletionAfterSingleChunkDownload() = runBlocking {
        val content = ByteArray(4096) { (it % 251).toByte() }
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            val request = chain.request()
            val range = request.header("Range").orEmpty()
            val (start, end) = if (range == "bytes=0-0") 0 to 0 else {
                val values = range.removePrefix("bytes=").split('-', limit = 2)
                values[0].toInt() to values[1].toInt()
            }
            val body = content.copyOfRange(start, end + 1)
            Response.Builder()
                .request(request)
                .protocol(Protocol.HTTP_1_1)
                .code(206)
                .message("Partial Content")
                .header("Content-Range", "bytes $start-$end/${content.size}")
                .body(body.toResponseBody("application/octet-stream".toMediaType()))
                .build()
        }.build()
        val output = temporaryFolder.newFile("audio.m4s")
        val progress = RangeDownloadEngine(client).download(
            "test-audio",
            StreamResource("https://cdn.example/audio.m4s", emptyList(), content.size.toLong(), "audio/mp4", StreamKind.AUDIO),
            output.absolutePath,
            DownloadOptions(chunkBytes = 8192),
        ).toList()

        assertEquals(100, progress.last().percent)
        assertArrayEquals(content, output.readBytes())
    }

    @Test fun combinesManyRangesAndReleasesChunkCache() = runBlocking {
        val content = ByteArray(40_000) { (it % 239).toByte() }
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            val request = chain.request()
            val values = request.header("Range").orEmpty().removePrefix("bytes=").split('-', limit = 2)
            val start = values[0].toInt()
            val end = values[1].toInt()
            Response.Builder().request(request).protocol(Protocol.HTTP_1_1).code(206).message("Partial Content")
                .header("Content-Range", "bytes $start-$end/${content.size}")
                .body(content.copyOfRange(start, end + 1).toResponseBody("application/octet-stream".toMediaType()))
                .build()
        }.build()
        val output = temporaryFolder.newFile("video.m4s")

        RangeDownloadEngine(client).download(
            "test-video-many-ranges",
            StreamResource("https://cdn.example/video.m4s", emptyList(), content.size.toLong(), "video/mp4", StreamKind.VIDEO),
            output.absolutePath,
            DownloadOptions(chunkBytes = 4_096),
        ).toList()

        assertArrayEquals(content, output.readBytes())
        assertFalse(java.io.File(output.parentFile, "${output.name}.chunks").exists())
    }

    @Test fun storageEstimateCoversMergeAndExportPeak() {
        assertEquals(2_000L + 128L * 1024 * 1024, requiredAdditionalWorkingBytes(1_000L))
        assertEquals(1_400L + 128L * 1024 * 1024, requiredAdditionalWorkingBytes(1_000L, 600L))
    }
}
