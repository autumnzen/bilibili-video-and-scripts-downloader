package io.github.autumnzen.bilidownloader.security

object BilibiliWebSession {
    fun isAuthenticated(cookie: String): Boolean = cookie.split(';').any {
        val item = it.trim()
        item.startsWith("SESSDATA=") && item.substringAfter('=').isNotBlank()
    }
}
