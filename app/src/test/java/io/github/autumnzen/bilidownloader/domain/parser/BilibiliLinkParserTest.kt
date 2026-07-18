package io.github.autumnzen.bilidownloader.domain.parser

import io.github.autumnzen.bilidownloader.domain.model.ResourceKind
import org.junit.Assert.*
import org.junit.Test

class BilibiliLinkParserTest {
    @Test fun parsesBvInsideShareText() {
        val parsed = BilibiliLinkParser.parse("分享视频 https://www.bilibili.com/video/BV1iQJ76FEow/?spm_id=1")
        assertEquals(ResourceKind.UGC, parsed?.kind)
        assertEquals("BV1iQJ76FEow", parsed?.id)
    }

    @Test fun parsesEpisodeShortLink() {
        val parsed = BilibiliLinkParser.parse("https://b23.tv/ep2009607")
        assertEquals(ResourceKind.PGC_EPISODE, parsed?.kind)
        assertEquals("2009607", parsed?.id)
    }

    @Test fun rejectsUnrelatedHost() {
        assertNull(BilibiliLinkParser.parse("https://example.com/video/BV1QJ76FEow"))
    }
}
