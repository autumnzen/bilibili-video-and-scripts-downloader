package io.github.autumnzen.bilidownloader.domain.subtitle

import io.github.autumnzen.bilidownloader.domain.SubtitleCue
import org.junit.Assert.*
import org.junit.Test

class TranscriptGeneratorTest {
    private val cues = listOf(
        SubtitleCue(1.25, 3.5, "第一句"),
        SubtitleCue(65.0, 67.1, "第二句"),
    )

    @Test fun writesValidSrtTimingAndIndexes() {
        val srt = TranscriptGenerator.toSrt(cues)
        assertTrue(srt.contains("1\n00:00:01,250 --> 00:00:03,500"))
        assertTrue(srt.contains("2\n00:01:05,000 --> 00:01:07,100"))
    }

    @Test fun writesReadableTextAndMarkdown() {
        assertEquals("第一句\n第二句", TranscriptGenerator.toText(cues))
        assertTrue(TranscriptGenerator.toMarkdown("标题", cues).startsWith("# 标题"))
    }
}
