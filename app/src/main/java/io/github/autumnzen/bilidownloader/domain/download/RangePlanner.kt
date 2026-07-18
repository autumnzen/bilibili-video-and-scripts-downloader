package io.github.autumnzen.bilidownloader.domain.download

data class ByteRange(val index: Int, val start: Long, val endInclusive: Long) {
    val size: Long get() = endInclusive - start + 1
}

object RangePlanner {
    fun plan(totalBytes: Long, chunkBytes: Long): List<ByteRange> {
        require(totalBytes >= 0) { "totalBytes must not be negative" }
        require(chunkBytes > 0) { "chunkBytes must be positive" }
        if (totalBytes == 0L) return emptyList()
        return buildList {
            var start = 0L
            var index = 0
            while (start < totalBytes) {
                val end = minOf(totalBytes - 1, start + chunkBytes - 1)
                add(ByteRange(index++, start, end))
                start = end + 1
            }
        }
    }
}
