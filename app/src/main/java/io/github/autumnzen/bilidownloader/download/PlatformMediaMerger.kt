package io.github.autumnzen.bilidownloader.download

import android.media.MediaCodec
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import java.io.File
import java.nio.ByteBuffer

class PlatformMediaMerger {
    fun merge(video: File, audio: File?, output: File) {
        require(video.isFile && video.length() > 0) { "视频流文件无效" }
        output.parentFile?.mkdirs()
        val muxer = MediaMuxer(output.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        val extractors = listOfNotNull(video, audio?.takeIf { it.isFile && it.length() > 0 })
            .map { MediaExtractor().apply { setDataSource(it.absolutePath) } }
        try {
            val tracks = extractors.flatMap { extractor ->
                (0 until extractor.trackCount).map { track ->
                    extractor.selectTrack(track)
                    val format = extractor.getTrackFormat(track)
                    Track(extractor, muxer.addTrack(format), initialBufferBytes(format))
                }
            }
            muxer.start()
            val info = MediaCodec.BufferInfo()
            tracks.forEach { track ->
                val extractor = track.extractor
                var buffer = ByteBuffer.allocateDirect(track.initialBufferBytes)
                while (true) {
                    buffer.clear()
                    info.offset = 0
                    info.size = extractor.readSampleData(buffer, 0)
                    if (info.size < 0) break
                    if (info.size > buffer.capacity()) {
                        buffer = ByteBuffer.allocateDirect(expandedBufferBytes(info.size))
                        continue
                    }
                    buffer.position(0)
                    buffer.limit(info.size)
                    info.presentationTimeUs = extractor.sampleTime
                    require(extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_ENCRYPTED == 0) { "不支持合并加密媒体轨道" }
                    info.flags = when {
                        extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0 -> MediaCodec.BUFFER_FLAG_KEY_FRAME
                        extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_PARTIAL_FRAME != 0 -> MediaCodec.BUFFER_FLAG_PARTIAL_FRAME
                        else -> 0
                    }
                    muxer.writeSampleData(track.outputTrack, buffer, info)
                    extractor.advance()
                }
            }
            muxer.stop()
            require(output.length() > 0) { "媒体合并结果为空" }
        } finally {
            extractors.forEach(MediaExtractor::release)
            muxer.release()
        }
    }

    private data class Track(val extractor: MediaExtractor, val outputTrack: Int, val initialBufferBytes: Int)

    private fun initialBufferBytes(format: MediaFormat): Int {
        val reported = runCatching { format.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE) }.getOrDefault(0)
        return expandedBufferBytes(maxOf(reported, DEFAULT_BUFFER_BYTES))
    }

    private fun expandedBufferBytes(required: Int): Int {
        var size = DEFAULT_BUFFER_BYTES
        while (size < required && size < MAX_BUFFER_BYTES) size = (size * 2).coerceAtMost(MAX_BUFFER_BYTES)
        require(size >= required) { "媒体样本过大：$required bytes" }
        return size
    }

    companion object {
        private const val DEFAULT_BUFFER_BYTES = 8 * 1024 * 1024
        private const val MAX_BUFFER_BYTES = 64 * 1024 * 1024
    }
}
