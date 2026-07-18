package io.github.autumnzen.bilidownloader.security

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BilibiliWebSessionTest {
    @Test fun `empty and unrelated cookies are not authenticated`() {
        assertFalse(BilibiliWebSession.isAuthenticated(""))
        assertFalse(BilibiliWebSession.isAuthenticated("bili_jct=token; buvid3=device"))
    }

    @Test fun `empty sessdata is not authenticated`() {
        assertFalse(BilibiliWebSession.isAuthenticated("SESSDATA=; bili_jct=token"))
    }

    @Test fun `non-empty sessdata is authenticated`() {
        assertTrue(BilibiliWebSession.isAuthenticated("buvid3=device; SESSDATA=session-value; bili_jct=token"))
    }
}
