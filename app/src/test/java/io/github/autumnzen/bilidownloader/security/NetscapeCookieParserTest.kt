package io.github.autumnzen.bilidownloader.security

import org.junit.Assert.*
import org.junit.Test

class NetscapeCookieParserTest {
    @Test fun importsOnlyBilibiliDomains() {
        val content = """
            # Netscape HTTP Cookie File
            .bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\tsecret
            example.com\tFALSE\t/\tFALSE\t0\tforeign\tignored
            api.bilibili.com\tFALSE\t/\tTRUE\t0\tbili_jct\tcsrf
        """.trimIndent().replace("\\t", "\t")
        assertEquals("SESSDATA=secret; bili_jct=csrf", NetscapeCookieParser.bilibiliCookie(content))
    }
}
