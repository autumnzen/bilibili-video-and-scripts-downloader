package io.github.autumnzen.bilidownloader.domain.subtitle

import io.github.autumnzen.bilidownloader.domain.SubtitleCue
import org.json.JSONArray
import org.json.JSONObject

object TranscriptGenerator {
    fun parseBcc(json: String): List<SubtitleCue> {
        val root = JSONObject(json)
        val body = root.optJSONArray("body") ?: JSONArray()
        return (0 until body.length()).mapNotNull { index ->
            body.optJSONObject(index)?.let {
                val text = it.optString("content").trim()
                SubtitleCue(it.optDouble("from"), it.optDouble("to"), text).takeIf { cue -> text.isNotBlank() && cue.toSeconds >= cue.fromSeconds }
            }
        }
    }

    fun toSrt(cues: List<SubtitleCue>): String = cues.mapIndexed { index, cue ->
        "${index + 1}\n${timestamp(cue.fromSeconds)} --> ${timestamp(cue.toSeconds)}\n${cue.text}\n"
    }.joinToString("\n")

    fun toText(cues: List<SubtitleCue>): String = cues.joinToString("\n") { it.text }

    fun toMarkdown(title: String, cues: List<SubtitleCue>): String = buildString {
        append("# ").append(title).append("\n\n")
        cues.forEach { cue -> append("- **").append(clock(cue.fromSeconds)).append("** ").append(cue.text).append('\n') }
    }

    private fun timestamp(value: Double): String {
        val millis = (value * 1000).toLong().coerceAtLeast(0)
        return "%02d:%02d:%02d,%03d".format(millis / 3_600_000, millis / 60_000 % 60, millis / 1000 % 60, millis % 1000)
    }
    private fun clock(value: Double): String {
        val seconds = value.toLong().coerceAtLeast(0)
        return "%02d:%02d".format(seconds / 60, seconds % 60)
    }
}
