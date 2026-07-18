package io.github.autumnzen.bilidownloader

import android.app.Application
import io.github.autumnzen.bilidownloader.data.auth.BilibiliLoginProvider
import io.github.autumnzen.bilidownloader.data.bilibili.BilibiliPlayUrlProvider
import io.github.autumnzen.bilidownloader.data.bilibili.BilibiliVideoResolver
import io.github.autumnzen.bilidownloader.data.bilibili.BilibiliSubtitleProvider
import io.github.autumnzen.bilidownloader.data.database.TaskDatabase
import io.github.autumnzen.bilidownloader.data.network.buildBilibiliClient
import io.github.autumnzen.bilidownloader.domain.SessionStore
import io.github.autumnzen.bilidownloader.domain.model.LoginMethod
import io.github.autumnzen.bilidownloader.download.RangeDownloadEngine
import io.github.autumnzen.bilidownloader.security.KeystoreSessionStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import java.util.concurrent.atomic.AtomicReference

class DownloaderApplication : Application() {
    lateinit var container: AppContainer
        private set
    override fun onCreate() { super.onCreate(); container = AppContainer(this) }
}

class AppContainer(application: Application) {
    private val cookieSnapshot = AtomicReference<String?>(null)
    private val encryptedStore = KeystoreSessionStore(application)
    val sessionStore: SessionStore = SnapshotSessionStore(encryptedStore, cookieSnapshot)
    val http = buildBilibiliClient(cookieSnapshot::get)
    val login = BilibiliLoginProvider(http, sessionStore)
    val resolver = BilibiliVideoResolver(http)
    val playUrls = BilibiliPlayUrlProvider(http)
    val subtitles = BilibiliSubtitleProvider(http)
    val downloader = RangeDownloadEngine(http)
    val database = TaskDatabase.create(application)
    init { cookieSnapshot.set(runBlocking(Dispatchers.IO) { encryptedStore.readCookie() }) }
}

private class SnapshotSessionStore(private val delegate: SessionStore, private val snapshot: AtomicReference<String?>) : SessionStore {
    override suspend fun saveCookie(cookie: String, method: LoginMethod) { delegate.saveCookie(cookie, method); snapshot.set(cookie) }
    override suspend fun readCookie() = snapshot.get() ?: delegate.readCookie()?.also(snapshot::set)
    override suspend fun clear() { delegate.clear(); snapshot.set(null) }
    override suspend fun loginMethod() = delegate.loginMethod()
}
