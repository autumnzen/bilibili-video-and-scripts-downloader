package io.github.autumnzen.bilidownloader.data.bilibili

import io.github.autumnzen.bilidownloader.data.network.await
import io.github.autumnzen.bilidownloader.domain.SubtitleProvider
import io.github.autumnzen.bilidownloader.domain.SubtitleTrack
import io.github.autumnzen.bilidownloader.domain.model.*
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class BilibiliSubtitleProvider(private val client: OkHttpClient) : SubtitleProvider {
    override suspend fun subtitles(video: VideoInfo, episode: Episode): Outcome<List<SubtitleTrack>> = withContext(Dispatchers.IO) { runCatching {
        val bvid = episode.bvid ?: video.bvid ?: error("缺少 BV 标识")
        val cid = episode.cid ?: video.cid ?: error("缺少 CID")
        val root = client.newCall(Request.Builder().url("https://api.bilibili.com/x/player/v2?bvid=$bvid&cid=$cid").get().build()).await().use { response ->
            if (!response.isSuccessful) error("HTTP ${response.code}")
            JSONObject(response.body.string())
        }
        if (root.optInt("code") != 0) error(root.optString("message", "字幕接口异常"))
        val items = root.optJSONObject("data")?.optJSONObject("subtitle")?.optJSONArray("subtitles")
        if (items == null) emptyList() else (0 until items.length()).mapNotNull { index ->
            items.optJSONObject(index)?.let { item ->
                val raw = item.optString("subtitle_url")
                SubtitleTrack(
                    id = item.optLong("id_str").takeIf { it > 0 } ?: item.optLong("id"),
                    language = item.optString("lan", "unknown"),
                    label = item.optString("lan_doc", item.optString("lan", "字幕")),
                    sourceUrl = if (raw.startsWith("//")) "https:$raw" else raw,
                ).takeIf { it.sourceUrl.isNotBlank() }
            }
        }
    }.fold(
        onSuccess = { Outcome.Success(it) },
        onFailure = { Outcome.Failure(AppError.Network("字幕检查失败：${it.message}")) },
    ) }
}
