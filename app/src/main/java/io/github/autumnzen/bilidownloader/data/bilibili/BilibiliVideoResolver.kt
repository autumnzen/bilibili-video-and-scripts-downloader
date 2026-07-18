package io.github.autumnzen.bilidownloader.data.bilibili

import android.util.Log
import io.github.autumnzen.bilidownloader.data.network.await
import io.github.autumnzen.bilidownloader.domain.VideoResolver
import io.github.autumnzen.bilidownloader.domain.model.*
import io.github.autumnzen.bilidownloader.domain.parser.BilibiliLinkParser
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException
import java.net.URLEncoder

/** Resolves public Bilibili metadata without depending on one volatile endpoint. */
class BilibiliVideoResolver(private val client: OkHttpClient) : VideoResolver {
    override suspend fun resolve(url: String): Outcome<VideoInfo> = withContext(Dispatchers.IO) {
        val parsed = BilibiliLinkParser.parse(url) ?: return@withContext Outcome.Failure(AppError.InvalidLink())
        runCatching {
            val effective = if (parsed.kind == ResourceKind.UNKNOWN) followRedirect(parsed.url) else parsed
            when (effective.kind) {
                ResourceKind.UGC -> resolveUgc(effective.url, effective.id)
                ResourceKind.PGC_EPISODE, ResourceKind.PGC_SEASON -> resolvePgc(effective.url, effective.id, effective.kind)
                else -> error("Unsupported Bilibili link type")
            }
        }.fold(
            onSuccess = { Outcome.Success(it) },
            onFailure = { failure ->
                Log.w(TAG, "Metadata resolution failed: ${failure.redactedMessage()}", failure)
                Outcome.Failure(AppError.Network(failure.toUserMessage()))
            },
        )
    }

    private suspend fun followRedirect(url: String) = client.newCall(
        Request.Builder().url(url).header("Accept", "text/html,application/xhtml+xml").get().build(),
    ).await().use { response ->
        if (!response.isSuccessful) throw ApiFailure("short-link", response.code, response.header("x-bili-trace-id"))
        val finalUrl = response.request.url.toString()
        BilibiliLinkParser.parse(finalUrl) ?: error("The short link did not resolve to a supported Bilibili resource")
    }

    private suspend fun resolveUgc(canonical: String, id: String): VideoInfo {
        val failures = mutableListOf<Throwable>()
        val webUrl = "https://www.bilibili.com/video/$id"

        // Current maintained extractors use the webpage state first. It survives API shape changes
        // and also carries redirect information for UGC URLs that actually represent PGC content.
        runCatching { getWebState(webUrl) }.onSuccess { state ->
            val redirect = state.optJSONObject("videoData")?.optString("redirect_url").orEmpty()
            if (redirect.isNotBlank()) {
                val redirected = BilibiliLinkParser.parse(redirect)
                if (redirected?.kind == ResourceKind.PGC_EPISODE || redirected?.kind == ResourceKind.PGC_SEASON) {
                    return resolvePgc(redirect, redirected.id, redirected.kind)
                }
            }
            val data = state.optJSONObject("videoData") ?: state.optJSONObject("videoInfo")
            if (data != null) return ugcFromData(canonical, data)
            failures += IllegalStateException("web-state: videoData missing")
        }.onFailure(failures::add)

        val query = if (id.startsWith("BV", true)) "bvid=${encoded(id)}" else "aid=${encoded(id.removePrefix("av"))}"
        runCatching { getApiJson("ugc-view", "https://api.bilibili.com/x/web-interface/view?$query") }
            .onSuccess { return ugcFromData(canonical, requireData(it, "data")) }
            .onFailure(failures::add)

        // WBI detail is the maintained fallback when the webpage no longer exposes initial state.
        runCatching {
            val params = linkedMapOf("platform" to "web")
            if (id.startsWith("BV", true)) params["bvid"] = id else params["aid"] = id.removePrefix("av")
            val signed = WbiSigner(client).sign(params)
            getApiJson("ugc-wbi-detail", "https://api.bilibili.com/x/web-interface/wbi/view/detail?$signed")
        }.onSuccess { root ->
            val data = requireData(root, "data").optJSONObject("View")
                ?: error("ugc-wbi-detail: View missing")
            val redirect = data.optString("redirect_url")
            val redirected = redirect.takeIf(String::isNotBlank)?.let(BilibiliLinkParser::parse)
            if (redirected?.kind == ResourceKind.PGC_EPISODE || redirected?.kind == ResourceKind.PGC_SEASON) {
                return resolvePgc(redirect, redirected.id, redirected.kind)
            }
            return ugcFromData(canonical, data)
        }.onFailure(failures::add)

        throw AggregateFailure("UGC metadata", failures)
    }

    private fun ugcFromData(canonical: String, data: JSONObject): VideoInfo {
        val pages = data.optJSONArray("pages") ?: JSONArray()
        val episodes = (0 until pages.length()).map { index ->
            val page = pages.getJSONObject(index)
            Episode(
                index = index + 1,
                title = page.optString("part", "P${index + 1}"),
                bvid = data.optString("bvid").takeIf(String::isNotBlank),
                aid = data.optLong("aid").takeIf { it > 0 },
                cid = page.optLong("cid").takeIf { it > 0 },
                durationSeconds = page.optLong("duration"),
            )
        }
        val owner = data.optJSONObject("owner")
        return VideoInfo(
            canonicalUrl = canonical,
            kind = ResourceKind.UGC,
            title = data.optString("title", "Untitled video"),
            uploader = owner?.optString("name").orEmpty(),
            coverUrl = normalizeImage(data.optString("pic")),
            bvid = data.optString("bvid").takeIf(String::isNotBlank),
            aid = data.optLong("aid").takeIf { it > 0 },
            cid = episodes.firstOrNull()?.cid ?: data.optLong("cid").takeIf { it > 0 },
            epId = null,
            durationSeconds = data.optLong("duration"),
            episodes = episodes.ifEmpty {
                listOf(Episode(1, data.optString("title"), data.optString("bvid"), data.optLong("aid"), data.optLong("cid")))
            },
            qualities = defaultQualities(),
            subtitleCount = 0,
        )
    }

    private suspend fun resolvePgc(canonical: String, id: String, kind: ResourceKind): VideoInfo {
        val failures = mutableListOf<Throwable>()
        val query = if (kind == ResourceKind.PGC_EPISODE) "ep_id=$id" else "season_id=$id"
        runCatching { getApiJson("pgc-season", "https://api.bilibili.com/pgc/view/web/season?$query") }
            .onSuccess { return pgcFromResult(canonical, id, requireResult(it)) }
            .onFailure(failures::add)

        val webUrl = if (kind == ResourceKind.PGC_EPISODE) {
            "https://www.bilibili.com/bangumi/play/ep$id"
        } else {
            "https://www.bilibili.com/bangumi/play/ss$id"
        }
        runCatching { getWebState(webUrl) }.onSuccess { state ->
            val media = state.optJSONObject("mediaInfo") ?: JSONObject()
            val episodeList = state.optJSONArray("epList") ?: state.optJSONArray("episodes") ?: JSONArray()
            if (episodeList.length() == 0) error("pgc-web-state: episode list missing")
            val synthetic = JSONObject(media.toString()).apply { put("episodes", episodeList) }
            return pgcFromResult(canonical, id, synthetic)
        }.onFailure(failures::add)

        if (kind == ResourceKind.PGC_SEASON) {
            runCatching { getApiJson("pgc-section", "https://api.bilibili.com/pgc/web/season/section?season_id=$id") }
                .onSuccess { root ->
                    val result = requireResult(root)
                    val episodes = result.optJSONObject("main_section")?.optJSONArray("episodes") ?: JSONArray()
                    if (episodes.length() == 0) error("pgc-section: episodes missing")
                    return pgcFromResult(canonical, id, JSONObject().put("episodes", episodes))
                }.onFailure(failures::add)
        }

        throw AggregateFailure("PGC metadata", failures)
    }

    private fun pgcFromResult(canonical: String, requestedId: String, result: JSONObject): VideoInfo {
        val episodesJson = result.optJSONArray("episodes") ?: JSONArray()
        val episodes = (0 until episodesJson.length()).map { index ->
            val episode = episodesJson.getJSONObject(index)
            Episode(
                index = index + 1,
                title = episode.optString("long_title").ifBlank { episode.optString("title", "Episode ${index + 1}") },
                bvid = episode.optString("bvid").takeIf(String::isNotBlank),
                aid = episode.optLong("aid").takeIf { it > 0 },
                cid = episode.optLong("cid").takeIf { it > 0 },
                epId = episode.optLong("id").takeIf { it > 0 },
                durationSeconds = episode.optLong("duration") / 1000,
            )
        }
        val selected = episodes.firstOrNull { it.epId?.toString() == requestedId } ?: episodes.firstOrNull()
            ?: error("PGC metadata contains no episodes")
        return VideoInfo(
            canonicalUrl = canonical,
            kind = ResourceKind.PGC_EPISODE,
            title = result.optString("season_title").ifBlank { result.optString("title", selected.title) },
            uploader = result.optJSONObject("up_info")?.optString("uname").orEmpty(),
            coverUrl = normalizeImage(result.optString("cover").ifBlank { result.optString("horizontal_cover_1610") }),
            bvid = selected.bvid,
            aid = selected.aid,
            cid = selected.cid,
            epId = selected.epId,
            durationSeconds = selected.durationSeconds,
            episodes = episodes,
            qualities = defaultQualities(),
            subtitleCount = 0,
            accessNote = result.optString("evaluate").takeIf(String::isNotBlank),
        )
    }

    private suspend fun getWebState(url: String): JSONObject = client.newCall(
        Request.Builder().url(url).header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8").get().build(),
    ).await().use { response ->
        if (!response.isSuccessful) throw ApiFailure("web-state", response.code, response.header("x-bili-trace-id"))
        extractAssignedJson(response.body.string(), "window.__INITIAL_STATE__")
            ?: error("web-state: __INITIAL_STATE__ missing")
    }

    private suspend fun getApiJson(endpoint: String, url: String): JSONObject = client.newCall(
        Request.Builder().url(url).header("Accept", "application/json, text/plain, */*").get().build(),
    ).await().use { response ->
        if (!response.isSuccessful) throw ApiFailure(endpoint, response.code, response.header("x-bili-trace-id"))
        val root = runCatching { JSONObject(response.body.string()) }
            .getOrElse { throw ApiFailure(endpoint, response.code, response.header("x-bili-trace-id"), "invalid JSON") }
        val code = root.optInt("code", 0)
        if (code != 0) throw ApiFailure(endpoint, response.code, response.header("x-bili-trace-id"), "code=$code ${root.optString("message")}")
        root
    }

    private fun requireData(root: JSONObject, key: String) = root.optJSONObject(key)
        ?: error("API response is missing $key")

    private fun requireResult(root: JSONObject) = root.optJSONObject("result") ?: root.optJSONObject("data")
        ?: error("API response is missing result")

    private fun encoded(value: String) = URLEncoder.encode(value, Charsets.UTF_8.name())
    private fun normalizeImage(value: String): String? = value.trim().takeIf(String::isNotBlank)?.let { url ->
        when {
            url.startsWith("//") -> "https:$url"
            url.startsWith("http://", ignoreCase = true) -> "https://${url.substringAfter("://")}"
            else -> url
        }
    }
    private fun defaultQualities() = listOf(
        Quality(127, "8K"), Quality(120, "4K"), Quality(116, "1080P60"), Quality(112, "1080P+"),
        Quality(80, "1080P"), Quality(64, "720P"), Quality(32, "480P"), Quality(16, "360P"),
    )

    companion object { private const val TAG = "BilibiliResolver" }
}

internal fun extractAssignedJson(html: String, variable: String): JSONObject? {
    val marker = html.indexOf(variable)
    if (marker < 0) return null
    val start = html.indexOf('{', marker + variable.length)
    if (start < 0) return null
    var depth = 0
    var inString = false
    var escaped = false
    for (index in start until html.length) {
        val char = html[index]
        if (inString) {
            when {
                escaped -> escaped = false
                char == '\\' -> escaped = true
                char == '"' -> inString = false
            }
        } else {
            when (char) {
                '"' -> inString = true
                '{' -> depth++
                '}' -> if (--depth == 0) return JSONObject(html.substring(start, index + 1))
            }
        }
    }
    return null
}

private data class ApiFailure(
    val endpoint: String,
    val status: Int,
    val traceId: String?,
    val detail: String? = null,
) : IOException(buildString {
    append(endpoint).append(": HTTP ").append(status)
    detail?.takeIf(String::isNotBlank)?.let { append(" (").append(it).append(')') }
    traceId?.take(24)?.let { append(" [trace=").append(it).append(']') }
})

private class AggregateFailure(label: String, failures: List<Throwable>) : IOException(
    "$label failed: " + failures.map { it.redactedMessage() }.distinct().joinToString("; "),
    failures.lastOrNull(),
)

private fun Throwable.redactedMessage(): String = (message ?: javaClass.simpleName)
    .replace(Regex("SESSDATA=[^;\\s]+", RegexOption.IGNORE_CASE), "SESSDATA=***")
    .replace(Regex("bili_jct=[^;\\s]+", RegexOption.IGNORE_CASE), "bili_jct=***")

private fun Throwable.toUserMessage(): String {
    val detail = redactedMessage()
    return when {
        "HTTP 412" in detail -> "B站拒绝了当前网络的元数据请求（HTTP 412）。应用已尝试网页、公开接口和 WBI 详情三条链路；请稍后重试，或切换到能够正常打开 B站网页的网络。诊断：$detail"
        this is java.net.SocketTimeoutException || "timeout" in detail.lowercase() -> "连接 B站元数据服务超时。应用已自动切换备用解析入口，请检查当前网络后重试。诊断：$detail"
        else -> "视频解析失败。已尝试网页状态、公开元数据接口与 WBI 详情接口。诊断：$detail"
    }
}
