package io.github.autumnzen.bilidownloader.data.auth

import io.github.autumnzen.bilidownloader.domain.*
import io.github.autumnzen.bilidownloader.domain.model.*
import io.github.autumnzen.bilidownloader.data.network.await
import okhttp3.FormBody
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.URLDecoder

class BilibiliLoginProvider(
    private val client: OkHttpClient,
    private val sessionStore: SessionStore,
) : QrLoginProvider, SmsLoginProvider {

    suspend fun saveAndVerify(cookie: String, method: LoginMethod): Outcome<Account> {
        val normalized = enrichCookie(cookie)
        sessionStore.saveCookie(normalized, method)
        return verify()
    }

    override suspend fun verify(): Outcome<Account> = requestJson("https://api.bilibili.com/x/web-interface/nav").fold(
        onSuccess = { root ->
            val data = root.optJSONObject("data") ?: JSONObject()
            val loggedIn = data.optBoolean("isLogin", false)
            if (!loggedIn) Outcome.Failure(AppError.Auth("当前未检测到有效登录态，仍可尝试公开资源"))
            else Outcome.Success(
                Account(
                    isLoggedIn = true,
                    uid = data.optLong("mid").takeIf { it > 0 },
                    nickname = data.optString("uname"),
                    avatarUrl = data.optString("face").takeIf(String::isNotBlank),
                    vipLabel = data.optJSONObject("vip_label")?.optString("text").orEmpty(),
                    method = sessionStore.loginMethod(),
                    verifiedAtEpochMs = System.currentTimeMillis(),
                )
            )
        },
        onFailure = { Outcome.Failure(AppError.Network("登录状态验证失败：${it.message ?: "网络异常"}")) },
    )

    override suspend fun createQr(): Outcome<QrChallenge> = requestJson(
        "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
    ).fold(
        onSuccess = { root ->
            val data = root.optJSONObject("data")
            val key = data?.optString("qrcode_key").orEmpty()
            val url = data?.optString("url").orEmpty()
            if (key.isBlank() || url.isBlank()) Outcome.Failure(AppError.Auth("二维码生成失败，请稍后重试"))
            else Outcome.Success(QrChallenge(key, url, System.currentTimeMillis()))
        },
        onFailure = { Outcome.Failure(AppError.Network("二维码获取失败：${it.message}")) },
    )

    override suspend fun poll(challenge: QrChallenge): Outcome<QrPollState> {
        val result = requestJson("https://passport.bilibili.com/x/passport-login/web/qrcode/poll?qrcode_key=${challenge.key}")
        return result.fold(
            onSuccess = { root ->
                val data = root.optJSONObject("data") ?: JSONObject()
                when (data.optInt("code", -1)) {
                    0 -> {
                        val cookie = data.optString("url").substringAfter('?', "")
                            .split('&').mapNotNull { pair ->
                                val p = pair.split('=', limit = 2)
                                if (p.size == 2 && p[0] in LOGIN_COOKIE_NAMES) {
                                    "${p[0]}=${URLDecoder.decode(p[1], Charsets.UTF_8.name())}"
                                } else null
                            }.joinToString("; ")
                        if (cookie.isBlank()) Outcome.Failure(AppError.Auth("登录确认成功，但未取得有效会话"))
                        else {
                            when (val verified = saveAndVerify(cookie, LoginMethod.QR)) {
                                is Outcome.Success -> Outcome.Success(QrPollState.Confirmed(verified.value))
                                is Outcome.Failure -> verified
                            }
                        }
                    }
                    86090 -> Outcome.Success(QrPollState.Scanned)
                    86101 -> Outcome.Success(QrPollState.Waiting)
                    86038 -> Outcome.Success(QrPollState.Expired)
                    else -> Outcome.Failure(AppError.Auth(data.optString("message", "二维码状态异常")))
                }
            },
            onFailure = { Outcome.Failure(AppError.Network("二维码轮询失败：${it.message}")) },
        )
    }

    override suspend fun requestChallenge(countryCode: Int, phone: String): Outcome<SmsChallenge> {
        val normalized = phone.filter(Char::isDigit)
        if (normalized.length !in 6..15) return Outcome.Failure(AppError.Auth("手机号格式不正确"))
        val masked = if (normalized.length >= 7) normalized.take(3) + "****" + normalized.takeLast(4) else "***"
        return Outcome.Success(SmsChallenge(masked, "$countryCode:$normalized", "https://passport.bilibili.com/h5-app/passport/login?type=sms"))
    }

    override suspend fun sendCode(challenge: SmsChallenge, captcha: CaptchaProof): Outcome<SmsTicket> {
        val (cid, tel) = challenge.token.split(':', limit = 2)
        val body = FormBody.Builder()
            .add("cid", cid).add("tel", tel)
            .add("token", captcha.token).add("challenge", captcha.token)
            .add("validate", captcha.validate).add("seccode", captcha.seccode)
            .build()
        return postJson("https://passport.bilibili.com/x/passport-login/web/sms/send", body).fold(
            onSuccess = { root ->
                if (root.optInt("code") != 0) Outcome.Failure(AppError.Auth(root.optString("message", "验证码发送失败")))
                else {
                    val key = root.optJSONObject("data")?.optString("captcha_key").orEmpty()
                    if (key.isBlank()) Outcome.Failure(AppError.Auth("验证码发送成功，但会话票据缺失"))
                    else Outcome.Success(SmsTicket(challenge.maskedPhone, key, 60))
                }
            },
            onFailure = { Outcome.Failure(AppError.Network("验证码发送失败：${it.message}")) },
        )
    }

    override suspend fun login(ticket: SmsTicket, code: String): Outcome<Account> {
        if (!code.matches(Regex("\\d{4,8}"))) return Outcome.Failure(AppError.Auth("验证码格式不正确"))
        return Outcome.Failure(AppError.Auth("请在官方验证页面完成本次短信登录；应用不会伪造设备参数或绕过安全验证"))
    }

    private suspend fun requestJson(url: String): Result<JSONObject> = withContext(Dispatchers.IO) { runCatching {
        client.newCall(Request.Builder().url(url).get().build()).await().use { response ->
            if (!response.isSuccessful) error("HTTP ${response.code}")
            JSONObject(response.body.string())
        }
    } }

    private suspend fun postJson(url: String, body: FormBody): Result<JSONObject> = withContext(Dispatchers.IO) { runCatching {
        client.newCall(Request.Builder().url(url).post(body).build()).await().use { response ->
            if (!response.isSuccessful) error("HTTP ${response.code}")
            JSONObject(response.body.string())
        }
    } }

    private suspend fun enrichCookie(cookie: String): String {
        val values = linkedMapOf<String, String>()
        cookie.split(';').forEach { item ->
            val pair = item.trim().split('=', limit = 2)
            if (pair.size == 2 && pair[0].isNotBlank()) values[pair[0]] = pair[1]
        }
        if ("buvid3" !in values || "buvid4" !in values) {
            requestJson("https://api.bilibili.com/x/frontend/finger/spi").getOrNull()
                ?.optJSONObject("data")?.let { data ->
                    data.optString("b_3").takeIf(String::isNotBlank)?.let { values.putIfAbsent("buvid3", it) }
                    data.optString("b_4").takeIf(String::isNotBlank)?.let { values.putIfAbsent("buvid4", it) }
                }
        }
        values.putIfAbsent("b_nut", (System.currentTimeMillis() / 1000).toString())
        values.putIfAbsent("CURRENT_FNVAL", "4048")
        return values.entries.joinToString("; ") { "${it.key}=${it.value}" }
    }

    companion object {
        private val LOGIN_COOKIE_NAMES = setOf(
            "SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid",
            "buvid3", "buvid4", "b_nut", "CURRENT_FNVAL", "CURRENT_QUALITY",
        )
    }
}
