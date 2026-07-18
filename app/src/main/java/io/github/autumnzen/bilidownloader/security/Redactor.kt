package io.github.autumnzen.bilidownloader.security

object Redactor {
    private val secrets = Regex("(?i)(SESSDATA|bili_jct|DedeUserID|access_key|password|captcha_key|sms_code)=([^;\\s&]+)")
    private val phone = Regex("(?<!\\d)(1\\d{2})\\d{4}(\\d{4})(?!\\d)")

    fun redact(value: String): String = value
        .replace(secrets) { "${it.groupValues[1]}=***" }
        .replace(phone, "$1****$2")

    fun cookieSummary(cookie: String): String = cookie.split(';')
        .mapNotNull { item -> item.substringBefore('=', "").trim().takeIf(String::isNotBlank) }
        .distinct()
        .take(6)
        .joinToString(", ") { "$it=***" }
}
