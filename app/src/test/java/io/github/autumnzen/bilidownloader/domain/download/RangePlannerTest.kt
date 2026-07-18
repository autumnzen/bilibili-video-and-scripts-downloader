package io.github.autumnzen.bilidownloader.domain.download

import org.junit.Assert.*
import org.junit.Test

class RangePlannerTest {
    @Test fun coversEveryByteExactlyOnce() {
        val result = RangePlanner.plan(totalBytes = 20, chunkBytes = 8)
        assertEquals(listOf(ByteRange(0, 0, 7), ByteRange(1, 8, 15), ByteRange(2, 16, 19)), result)
        assertEquals(20, result.sumOf(ByteRange::size))
    }

    @Test fun emptyInputCreatesNoChunks() = assertTrue(RangePlanner.plan(0, 8).isEmpty())

    @Test(expected = IllegalArgumentException::class)
    fun rejectsZeroChunkSize() { RangePlanner.plan(10, 0) }
}
