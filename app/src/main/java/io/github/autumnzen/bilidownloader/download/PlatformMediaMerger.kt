package io.github.autumnzen.bilidownloader.download

import android.media.MediaCodec
import android.media.MediaExtractor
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
                    extractor to muxer.addTrack(extractor.getTrackFormat(track))
                }
            }
            muxer.start()
            val buffer = ByteBuffer.allocateDirect(2 * 1024 * 1024)
            val info = MediaCodec.BufferInfo()
            tracks.forEach { (extractor, outputTrack) ->
                while (true) {
                    info.offset = 0
                    info.size = extractor.readSampleData(buffer, 0)
                    if (info.size < 0) break
                    info.presentationTimeUs = extractor.sampleTime
                    require(extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_ENCRYPTED == 0) { "不支持合并加密媒体轨道" }
                    info.flags = when {
                        extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC != 0 -> MediaCodec.BUFFER_FLAG_KEY_FRAME
                        extractor.sampleFlags and MediaExtractor.SAMPLE_FLAG_PARTIAL_FRAME != 0 -> MediaCodec.BUFFER_FLAG_PARTIAL_FRAME
                        else -> 0
                    }
                    muxer.writeSampleData(outputTrack, buffer, info)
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
}
