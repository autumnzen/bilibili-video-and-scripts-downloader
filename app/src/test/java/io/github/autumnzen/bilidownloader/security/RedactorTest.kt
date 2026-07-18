package io.github.autumnzen.bilidownloader.security

import org.junit.Assert.*
import org.junit.Test

class RedactorTest {
    @Test fun removesCookiesPasswordsAndPhoneMiddle() {
        val redacted = Redactor.redact("SESSDATA=secret; password=hunter2 phone=13812345678")
        assertFalse(redacted.contains("secret"))
        assertFalse(redacted.contains("hunter2"))
        assertTrue(redacted.contains("138****5678"))
    }

    @Test fun cookieSummaryNeverContainsValues() {
        val summary = Redactor.cookieSummary("SESSDATA=abc; bili_jct=def")
        assertEquals("SESSDATA=***, bili_jct=***", summary)
    }
}
