package io.github.autumnzen.bilidownloader.data.bilibili

import io.github.autumnzen.bilidownloader.data.network.await
import io.github.autumnzen.bilidownloader.domain.PlayUrlProvider
import io.github.autumnzen.bilidownloader.domain.model.*
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.URLEncoder
import java.security.MessageDigest

class BilibiliPlayUrlProvider(private val client: OkHttpClient) : PlayUrlProvider {
    override suspend fun resources(video: VideoInfo, episode: Episode, qualityId: Int?): Outcome<PlayResources> = withContext(Dispatchers.IO) { runCatching {
        val qn = qualityId ?: 127
        val root = if (video.kind == ResourceKind.PGC_EPISODE || video.kind == ResourceKind.PGC_SEASON) {
            requestPgc(video, episode, qn)
        } else {
            requestUgc(video, episode, qn)
        }
        val code = root.optInt("code")
        if (code != 0) error(root.optString("message", "播放地址接口错误 $code"))
        val data = root.optJSONObject("data") ?: root.optJSONObject("result") ?: error("播放地址为空")
        val dash = data.optJSONObject("dash") ?: error("当前资源未返回可下载的 DASH 流")
        val chosenVideo = choose(dash.optJSONArray("video") ?: JSONArray(), qn)
        val chosenAudio = choose(dash.optJSONArray("audio") ?: JSONArray(), Int.MAX_VALUE)
        val isPreview = data.optInt("is_preview", 0) == 1 || data.optInt("isPreview", 0) == 1
        if (isPreview) error("B站仅向当前会话返回试看流。请在登录中心重新验证账号与内容权限")
        val videoResource = chosenVideo?.toResource(StreamKind.VIDEO, video.canonicalUrl)?.withProbedSize()
        val audioResource = chosenAudio?.toResource(StreamKind.AUDIO, video.canonicalUrl)?.withProbedSize()
        if (videoResource == null) error("未找到可用视频流")
        PlayResources(
            video = videoResource,
            audio = audioResource,
            qualityId = chosenVideo.optInt("id", qn),
            isPreview = false,
            acceptedQualityIds = data.optJSONArray("accept_quality")?.toIntList().orEmpty(),
        )
    }.fold(
        onSuccess = { Outcome.Success(it) },
        onFailure = { Outcome.Failure(AppError.Permission(it.message ?: "无法取得当前资源的播放地址")) },
    ) }

    private suspend fun requestUgc(video: VideoInfo, episode: Episode, qn: Int): JSONObject {
        val params = linkedMapOf(
            "bvid" to (episode.bvid ?: video.bvid ?: error("缺少 BV 标识")),
            "cid" to (episode.cid ?: video.cid ?: error("缺少 CID")).toString(),
            "qn" to qn.toString(), "fnver" to "0", "fnval" to "4048", "fourk" to "1",
        )
        return runCatching {
            val signed = WbiSigner(client).sign(params)
            getJson("https://api.bilibili.com/x/player/wbi/playurl?$signed")
        }.getOrElse {
            getJson("https://api.bilibili.com/x/player/playurl?${query(params)}")
        }
    }

    private suspend fun requestPgc(video: VideoInfo, episode: Episode, qn: Int): JSONObject {
        val params = linkedMapOf(
            "ep_id" to (episode.epId ?: video.epId ?: error("缺少 EP 标识")).toString(),
            "cid" to (episode.cid ?: video.cid ?: error("缺少 CID")).toString(),
            "qn" to qn.toString(), "fnver" to "0", "fnval" to "4048", "fourk" to "1",
        )
        return getJson("https://api.bilibili.com/pgc/player/web/playurl?${query(params)}")
    }

    private suspend fun getJson(url: String): JSONObject = client.newCall(
        Request.Builder().url(url).header("Accept", "application/json").get().build(),
    ).await().use { response ->
        if (!response.isSuccessful) error("HTTP ${response.code}")
        JSONObject(response.body.string())
    }

    private suspend fun StreamResource.withProbedSize(): StreamResource {
        for (candidate in listOf(url) + backupUrls) {
            val size = runCatching {
                client.newCall(Request.Builder().url(candidate).header("Range", "bytes=0-0").get().build()).await().use { response ->
                    response.header("Content-Range")?.substringAfter('/')?.toLongOrNull()
                        ?: response.header("Content-Length")?.toLongOrNull()?.takeIf { response.code == 200 }
                }
            }.getOrNull()
            if (size != null && size > 0) return copy(expectedBytes = size)
        }
        return this
    }

    private fun choose(items: JSONArray, preferred: Int): JSONObject? = (0 until items.length())
        .mapNotNull(items::optJSONObject)
        .filter { it.optString("baseUrl", it.optString("base_url")).isNotBlank() }
        .minByOrNull { kotlin.math.abs(preferred.toLong() - it.optInt("id").toLong()) }

    private fun JSONObject.toResource(kind: StreamKind, referer: String): StreamResource {
        val backups = optJSONArray("backupUrl") ?: optJSONArray("backup_url") ?: JSONArray()
        return StreamResource(
            url = optString("baseUrl", optString("base_url")),
            backupUrls = (0 until backups.length()).mapNotNull { backups.optString(it).takeIf(String::isNotBlank) },
            expectedBytes = null,
            mimeType = optString("mimeType", optString("mime_type", "application/octet-stream")),
            kind = kind,
            referer = referer,
        )
    }

    private fun query(params: Map<String, String>) = params.entries.joinToString("&") { "${encode(it.key)}=${encode(it.value)}" }
    private fun encode(value: String) = URLEncoder.encode(value, Charsets.UTF_8.name()).replace("+", "%20")
    private fun JSONArray.toIntList() = (0 until length()).map { optInt(it) }
}

internal class WbiSigner(private val client: OkHttpClient) {
    suspend fun sign(source: Map<String, String>): String {
        val nav = client.newCall(Request.Builder().url("https://api.bilibili.com/x/web-interface/nav").get().build()).await().use {
            if (!it.isSuccessful) error("WBI key HTTP ${it.code}")
            JSONObject(it.body.string())
        }
        val wbi = nav.optJSONObject("data")?.optJSONObject("wbi_img") ?: error("WBI key 缺失")
        val img = wbi.optString("img_url").substringAfterLast('/').substringBefore('.')
        val sub = wbi.optString("sub_url").substringAfterLast('/').substringBefore('.')
        val raw = img + sub
        val mixin = MIXIN.map { raw.getOrNull(it) }.filterNotNull().joinToString("").take(32)
        val params = source.toMutableMap().apply { put("wts", (System.currentTimeMillis() / 1000).toString()) }
        val canonical = params.toSortedMap().entries.joinToString("&") { (key, value) ->
            "${encode(key)}=${encode(value.filterNot { it in "!'()*" })}"
        }
        return "$canonical&w_rid=${md5(canonical + mixin)}"
    }

    private fun encode(value: String) = URLEncoder.encode(value, Charsets.UTF_8.name()).replace("+", "%20")
    private fun md5(value: String) = MessageDigest.getInstance("MD5").digest(value.toByteArray()).joinToString("") { "%02x".format(it) }

    companion object {
        private val MIXIN = intArrayOf(46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52)
    }
}
