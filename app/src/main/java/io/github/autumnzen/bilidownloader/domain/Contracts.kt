package io.github.autumnzen.bilidownloader.domain

import io.github.autumnzen.bilidownloader.domain.model.*
import kotlinx.coroutines.flow.Flow

interface SessionStore {
    suspend fun saveCookie(cookie: String, method: LoginMethod)
    suspend fun readCookie(): String?
    suspend fun clear()
    suspend fun loginMethod(): LoginMethod?
}

interface LoginProvider {
    suspend fun verify(): Outcome<Account>
}

interface QrLoginProvider : LoginProvider {
    suspend fun createQr(): Outcome<QrChallenge>
    suspend fun poll(challenge: QrChallenge): Outcome<QrPollState>
}

data class QrChallenge(val key: String, val url: String, val createdAtEpochMs: Long)
sealed interface QrPollState {
    data object Waiting : QrPollState
    data object Scanned : QrPollState
    data class Confirmed(val account: Account) : QrPollState
    data object Expired : QrPollState
}

interface SmsLoginProvider : LoginProvider {
    suspend fun requestChallenge(countryCode: Int, phone: String): Outcome<SmsChallenge>
    suspend fun sendCode(challenge: SmsChallenge, captcha: CaptchaProof): Outcome<SmsTicket>
    suspend fun login(ticket: SmsTicket, code: String): Outcome<Account>
}

data class SmsChallenge(val maskedPhone: String, val token: String, val captchaUrl: String?)
data class CaptchaProof(val token: String, val validate: String, val seccode: String)
data class SmsTicket(val maskedPhone: String, val captchaKey: String, val resendAfterSeconds: Int)

interface VideoResolver { suspend fun resolve(url: String): Outcome<VideoInfo> }
interface PlayUrlProvider { suspend fun resources(video: VideoInfo, episode: Episode, qualityId: Int?): Outcome<PlayResources> }
interface SubtitleProvider { suspend fun subtitles(video: VideoInfo, episode: Episode): Outcome<List<SubtitleTrack>> }
data class SubtitleTrack(val id: Long, val language: String, val label: String, val sourceUrl: String)
data class SubtitleCue(val fromSeconds: Double, val toSeconds: Double, val text: String)
interface DownloadEngine {
    fun download(taskId: String, resource: StreamResource, destinationPath: String, options: DownloadOptions): Flow<TaskProgress>
    suspend fun pause(taskId: String)
    suspend fun cancel(taskId: String)
}
