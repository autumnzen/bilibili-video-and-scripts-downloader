package io.github.autumnzen.bilidownloader.domain.model

import java.util.UUID

enum class ResourceKind { UGC, PGC_EPISODE, PGC_SEASON, COURSE, UNKNOWN }
enum class LoginMethod { QR, SMS, PASSWORD_CHALLENGE, COOKIE_FILE, MANUAL_COOKIE }
enum class LoginState { LOGGED_OUT, VERIFYING, LOGGED_IN, IMPORTED_UNVERIFIED, EXPIRED, PERMISSION_DENIED, FAILED }
enum class TaskStatus { IDLE, VALIDATING_LOGIN, RESOLVING, READY, DOWNLOADING, PAUSED, MERGING, SUBTITLES, TRANSCRIPT, COMPLETED, FAILED, CANCELLED }
enum class TaskStage { LOGIN, RESOLVE, VIDEO, AUDIO, VERIFY, MERGE, SUBTITLE, TRANSCRIPT, RESULT }

data class Account(
    val isLoggedIn: Boolean = false,
    val uid: Long? = null,
    val nickname: String = "",
    val avatarUrl: String? = null,
    val vipLabel: String = "",
    val method: LoginMethod? = null,
    val verifiedAtEpochMs: Long? = null,
)

data class Episode(
    val index: Int,
    val title: String,
    val bvid: String?,
    val aid: Long?,
    val cid: Long?,
    val epId: Long? = null,
    val durationSeconds: Long = 0,
)

data class Quality(val id: Int, val label: String, val codec: String? = null)

data class VideoInfo(
    val canonicalUrl: String,
    val kind: ResourceKind,
    val title: String,
    val uploader: String,
    val coverUrl: String?,
    val bvid: String?,
    val aid: Long?,
    val cid: Long?,
    val epId: Long?,
    val durationSeconds: Long,
    val episodes: List<Episode>,
    val qualities: List<Quality>,
    val subtitleCount: Int,
    val estimatedVideoBytes: Long? = null,
    val estimatedTranscriptBytes: Long? = null,
    val accessNote: String? = null,
)

data class DownloadOptions(
    val qualityId: Int? = null,
    val selectedEpisodeIndexes: Set<Int> = setOf(1),
    val downloadSubtitles: Boolean = true,
    val generateTranscript: Boolean = true,
    val enableAsr: Boolean = false,
    val keepRawStreams: Boolean = false,
    val overwrite: Boolean = false,
    val resume: Boolean = true,
    val concurrency: Int = 4,
    val chunkBytes: Long = 8L * 1024 * 1024,
    val outputFormat: String = "mp4",
    val outputTreeUri: String? = null,
)

data class TaskProgress(
    val taskId: String = UUID.randomUUID().toString(),
    val status: TaskStatus = TaskStatus.IDLE,
    val stage: TaskStage = TaskStage.LOGIN,
    val percent: Int = 0,
    val bytesDownloaded: Long = 0,
    val bytesTotal: Long? = null,
    val bytesPerSecond: Long = 0,
    val etaSeconds: Long? = null,
    val chunksDone: Int = 0,
    val chunksTotal: Int = 0,
    val retries: Int = 0,
    val message: String = "等待输入",
    val errorCode: String? = null,
)

data class StreamResource(
    val url: String,
    val backupUrls: List<String>,
    val expectedBytes: Long?,
    val mimeType: String,
    val kind: StreamKind,
    val referer: String? = null,
)

enum class StreamKind { VIDEO, AUDIO }

data class PlayResources(
    val video: StreamResource?,
    val audio: StreamResource?,
    val qualityId: Int,
    val isPreview: Boolean,
    val acceptedQualityIds: List<Int>,
)

sealed interface AppError {
    val code: String
    val userMessage: String

    data class InvalidLink(override val userMessage: String = "请输入有效的 B站视频地址") : AppError { override val code = "INVALID_LINK" }
    data class Network(override val userMessage: String) : AppError { override val code = "NETWORK_ERROR" }
    data class Auth(override val userMessage: String) : AppError { override val code = "AUTH_REQUIRED" }
    data class Permission(override val userMessage: String) : AppError { override val code = "PERMISSION_DENIED" }
    data class Storage(override val userMessage: String) : AppError { override val code = "STORAGE_ERROR" }
    data class Download(override val userMessage: String) : AppError { override val code = "DOWNLOAD_ERROR" }
    data class Unknown(override val userMessage: String) : AppError { override val code = "UNKNOWN" }
}

sealed interface Outcome<out T> {
    data class Success<T>(val value: T) : Outcome<T>
    data class Failure(val error: AppError) : Outcome<Nothing>
}
