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
}
