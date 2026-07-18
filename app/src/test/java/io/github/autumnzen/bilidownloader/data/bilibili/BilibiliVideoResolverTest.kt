package io.github.autumnzen.bilidownloader.data.bilibili

import io.github.autumnzen.bilidownloader.domain.model.Outcome
import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BilibiliVideoResolverTest {
    @Test fun extractsBalancedInitialStateWithEscapedText() {
        val html = "<script>window.__INITIAL_STATE__={\"videoData\":{\"title\":\"a } \\\" b\"}};</script>"
        assertEquals(
            "a } \" b",
            extractAssignedJson(html, "window.__INITIAL_STATE__")
                ?.getJSONObject("videoData")?.getString("title"),
        )
    }

    @Test fun resolvesUgcFromWebStateWithoutCallingLegacyApi() = runBlocking {
        val client = client { request ->
            if (request.url.host == "www.bilibili.com") ok(request, """
                <script>window.__INITIAL_STATE__={"videoData":{"title":"Demo","bvid":"BV1iQJ76FEow","aid":1,
                "duration":60,"pic":"http://i0.hdslb.com/demo.jpg","owner":{"name":"UP"},
                "pages":[{"cid":2,"page":1,"part":"P1","duration":60}]}};</script>
            """.trimIndent(), "text/html") else error("Unexpected fallback request: ${request.url}")
        }
        val outcome = BilibiliVideoResolver(client).resolve("https://www.bilibili.com/video/BV1iQJ76FEow")
        assertTrue(outcome is Outcome.Success)
        assertEquals("Demo", (outcome as Outcome.Success).value.title)
        assertEquals(2L, outcome.value.cid)
        assertEquals("https://i0.hdslb.com/demo.jpg", outcome.value.coverUrl)
    }

    @Test fun fallsBackToLegacyJsonWhenWebStateIsBlocked() = runBlocking {
        val client = client { request ->
            if (request.url.host == "www.bilibili.com") response(request, 412, "blocked")
            else if (request.url.encodedPath == "/x/web-interface/view") ok(request, """
                {"code":0,"data":{"title":"Fallback","bvid":"BV1iQJ76FEow","aid":1,"duration":10,
                "owner":{"name":"UP"},"pages":[{"cid":3,"part":"P1","duration":10}]}}
            """.trimIndent()) else error("Unexpected request: ${request.url}")
        }
        val outcome = BilibiliVideoResolver(client).resolve("BV1iQJ76FEow")
        assertEquals("Fallback", (outcome as Outcome.Success).value.title)
    }

    private fun client(handler: (okhttp3.Request) -> Response) = OkHttpClient.Builder()
        .addInterceptor { chain -> handler(chain.request()) }
        .build()

    private fun ok(request: okhttp3.Request, body: String, type: String = "application/json") =
        response(request, 200, body, type)

    private fun response(request: okhttp3.Request, code: Int, body: String, type: String = "application/json") =
        Response.Builder()
            .request(request)
            .protocol(Protocol.HTTP_1_1)
            .code(code)
            .message(if (code == 200) "OK" else "Error")
            .body(body.toResponseBody(type.toMediaType()))
            .build()
}
