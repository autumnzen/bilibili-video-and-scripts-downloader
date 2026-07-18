package io.github.autumnzen.bilidownloader.domain.parser

import io.github.autumnzen.bilidownloader.domain.model.ResourceKind

data class ParsedLink(
    val original: String,
    val url: String,
    val kind: ResourceKind,
    val id: String,
)

object BilibiliLinkParser {
    private val urlPattern = Regex("https?://[^\\s]+", RegexOption.IGNORE_CASE)
    private val bvPattern = Regex("BV[0-9A-Za-z]{10}", RegexOption.IGNORE_CASE)
    private val avPattern = Regex("(?:av)?(\\d{1,20})", RegexOption.IGNORE_CASE)
    private val epPattern = Regex("ep(\\d+)", RegexOption.IGNORE_CASE)
    private val ssPattern = Regex("ss(\\d+)", RegexOption.IGNORE_CASE)

    fun parse(input: String): ParsedLink? {
        val candidate = urlPattern.find(input.trim())?.value?.trimEnd('.', ',', '，', '。', ')', '）')
            ?: input.trim().takeIf { bvPattern.matches(it) || it.startsWith("av", true) }
            ?: return null
        val normalized = if (candidate.startsWith("http", true)) candidate else "https://www.bilibili.com/video/$candidate"
        if (!isAllowedHost(normalized)) return null

        epPattern.find(normalized)?.groupValues?.get(1)?.let {
            return ParsedLink(input, normalized, ResourceKind.PGC_EPISODE, it)
        }
        ssPattern.find(normalized)?.groupValues?.get(1)?.let {
            return ParsedLink(input, normalized, ResourceKind.PGC_SEASON, it)
        }
        bvPattern.find(normalized)?.value?.let {
            return ParsedLink(input, normalized, ResourceKind.UGC, it)
        }
        Regex("(?:video/)?av(\\d+)", RegexOption.IGNORE_CASE).find(normalized)?.groupValues?.get(1)?.let {
            return ParsedLink(input, normalized, ResourceKind.UGC, it)
        }
        return if (normalized.contains("b23.tv", true)) ParsedLink(input, normalized, ResourceKind.UNKNOWN, normalized) else null
    }

    private fun isAllowedHost(url: String): Boolean = runCatching {
        val host = java.net.URI(url).host?.lowercase() ?: return false
        host == "b23.tv" || host == "bilibili.com" || host.endsWith(".bilibili.com")
    }.getOrDefault(false)
}
