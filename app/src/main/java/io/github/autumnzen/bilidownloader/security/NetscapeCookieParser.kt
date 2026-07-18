package io.github.autumnzen.bilidownloader.security

object NetscapeCookieParser {
    fun bilibiliCookie(content: String): String = content.lineSequence()
        .filterNot { it.isBlank() || it.startsWith('#') }
        .mapNotNull { line ->
            val fields = line.split('\t')
            if (fields.size < 7) return@mapNotNull null
            val domain = fields[0].trim().removePrefix(".").lowercase()
            if (domain != "bilibili.com" && !domain.endsWith(".bilibili.com")) return@mapNotNull null
            val name = fields[5].trim()
            val value = fields[6].trim()
            if (name.isBlank() || value.isBlank()) null else "$name=$value"
        }
        .distinct()
        .joinToString("; ")
}
