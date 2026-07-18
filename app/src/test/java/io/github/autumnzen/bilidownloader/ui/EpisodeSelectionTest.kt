package io.github.autumnzen.bilidownloader.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class EpisodeSelectionTest {
    @Test fun toggleSelectsEveryEpisodeWhenSelectionIsPartial() {
        assertEquals(setOf(1, 2, 3), toggleAllEpisodes(setOf(1, 2, 3), setOf(2)))
    }

    @Test fun toggleClearsSelectionWhenEveryEpisodeIsSelected() {
        assertEquals(emptySet<Int>(), toggleAllEpisodes(setOf(1, 2, 3), setOf(1, 2, 3)))
    }
}
