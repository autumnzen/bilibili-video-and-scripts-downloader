package io.github.autumnzen.bilidownloader.data.network

import io.github.autumnzen.bilidownloader.domain.SessionStore
import kotlinx.coroutines.suspendCancellableCoroutine
import okhttp3.Call
import okhttp3.Callback
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import java.io.IOException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

suspend fun Call.await(): Response = suspendCancellableCoroutine { continuation ->
    continuation.invokeOnCancellation { cancel() }
    enqueue(object : Callback {
        override fun onFailure(call: Call, e: IOException) {
            if (continuation.isActive) continuation.resumeWithException(e)
        }
        override fun onResponse(call: Call, response: Response) {
            continuation.resume(response)
        }
    })
}

class BilibiliHeadersInterceptor(private val cookieProvider: () -> String?) : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        val original = chain.request()
        val host = original.url.host.lowercase()
        val builder = original.newBuilder()
            // Bilibili's web playurl CDN currently rejects some Android Mobile UA/URL combinations with 403.
            // Keep the API identity aligned with the desktop Web playback endpoint that issued the signed URL.
            .header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36")
            .header("Referer", "https://www.bilibili.com/")
            .header("Accept-Language", "zh-CN,zh;q=0.9")
            .header("Sec-Fetch-Dest", if (original.header("Accept")?.contains("text/html") == true) "document" else "empty")
            .header("Sec-Fetch-Mode", if (original.header("Accept")?.contains("text/html") == true) "navigate" else "cors")
            .header("Sec-Fetch-Site", "same-site")
        if (host == "bilibili.com" || host.endsWith(".bilibili.com")) {
            builder.header("Origin", "https://www.bilibili.com")
        }
        cookieProvider()?.takeIf(String::isNotBlank)?.let { builder.header("Cookie", it) }
        return chain.proceed(builder.build())
    }
}

fun buildBilibiliClient(cookieProvider: () -> String?): OkHttpClient = OkHttpClient.Builder()
    .followRedirects(true)
    .followSslRedirects(true)
    .addInterceptor(BilibiliHeadersInterceptor(cookieProvider))
    .retryOnConnectionFailure(true)
    .build()

fun Request.Builder.getJson(url: String): Request = url(url).get().header("Accept", "application/json").build()
