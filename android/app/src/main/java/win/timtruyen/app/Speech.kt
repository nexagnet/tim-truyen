package win.timtruyen.app

import android.content.Context
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.Locale

/** A piece of a paragraph that is spoken in one go ("offset" is where it starts inside the paragraph). */
private class Segment(val paragraph: Int, val offset: Int, val text: String)

/**
 * Reads a chapter aloud with the phone's own speech engine and reports which word is being said.
 *
 * UtteranceProgressListener.onRangeStart gives the character range of the word the engine is
 * saying right now, which is what lets the reader highlight word by word. Some engines never
 * send it; then only the paragraph is highlighted.
 */
class SpeechReader(private val context: Context) {
    private val main = Handler(Looper.getMainLooper())
    private var engine: TextToSpeech? = null
    private var segments: List<Segment> = emptyList()

    /** True when the engine has started and a Vietnamese voice is available. */
    var ready by mutableStateOf(false); private set

    /** Why speech cannot work on this phone (shown with a way to fix it), or null. */
    var problem by mutableStateOf<String?>(null); private set
    var speaking by mutableStateOf(false); private set
    var paragraph by mutableIntStateOf(-1); private set

    /** Character range of the word being said inside [paragraph]; -1 when unknown. */
    var wordStart by mutableIntStateOf(-1); private set
    var wordEnd by mutableIntStateOf(-1); private set

    /** Called on the main thread when the last paragraph has been read. */
    var onFinished: (() -> Unit)? = null

    private var rate = 1.0f
    private var voiceName = ""
    private var starting = false

    private fun ensureEngine(then: () -> Unit) {
        if (engine != null && ready) {
            then()
            return
        }
        if (starting) return
        starting = true
        engine?.shutdown()
        engine = null
        var created: TextToSpeech? = null
        created = TextToSpeech(context.applicationContext) { status ->
            main.post {
                starting = false
                val tts = created
                if (status != TextToSpeech.SUCCESS || tts == null) {
                    problem = "Điện thoại chưa có bộ đọc văn bản thành giọng nói."
                    speaking = false
                    return@post
                }
                val result = tts.setLanguage(Locale.forLanguageTag("vi-VN"))
                if (result < TextToSpeech.LANG_AVAILABLE) {
                    problem = "Điện thoại chưa có giọng tiếng Việt."
                    engine = tts
                    speaking = false
                    return@post
                }
                tts.setOnUtteranceProgressListener(listener)
                engine = tts
                problem = null
                ready = true
                applyVoice()
                tts.setSpeechRate(rate)
                then()
            }
        }
    }

    private val listener = object : UtteranceProgressListener() {
        override fun onStart(utteranceId: String?) {
            val index = utteranceId?.removePrefix("s")?.toIntOrNull() ?: return
            main.post {
                val segment = segments.getOrNull(index) ?: return@post
                paragraph = segment.paragraph
                wordStart = -1
                wordEnd = -1
            }
        }

        override fun onRangeStart(utteranceId: String?, start: Int, end: Int, frame: Int) {
            val index = utteranceId?.removePrefix("s")?.toIntOrNull() ?: return
            main.post {
                val segment = segments.getOrNull(index) ?: return@post
                paragraph = segment.paragraph
                wordStart = segment.offset + start
                wordEnd = segment.offset + end
            }
        }

        override fun onDone(utteranceId: String?) {
            val index = utteranceId?.removePrefix("s")?.toIntOrNull() ?: return
            if (index == segments.size - 1) {
                main.post {
                    speaking = false
                    paragraph = -1
                    wordStart = -1
                    wordEnd = -1
                    onFinished?.invoke()
                }
            }
        }

        @Deprecated("Deprecated in Java")
        override fun onError(utteranceId: String?) {
            main.post { speaking = false }
        }

        override fun onError(utteranceId: String?, errorCode: Int) {
            main.post {
                speaking = false
                problem = "Bộ đọc gặp lỗi (mã $errorCode). Thử đổi giọng hoặc cài lại giọng tiếng Việt."
            }
        }
    }

    private fun applyVoice() {
        val tts = engine ?: return
        if (voiceName.isBlank()) return
        tts.voices?.firstOrNull { it.name == voiceName }?.let { tts.voice = it }
    }

    /** Vietnamese voices installed on the phone. */
    fun voices(): List<Voice> =
        try {
            engine?.voices?.filter { it.locale.language == "vi" }?.sortedBy { it.name }.orEmpty()
        } catch (e: Exception) {
            emptyList()
        }

    fun setRate(value: Float) {
        rate = value
        engine?.setSpeechRate(value)
    }

    fun setVoice(name: String) {
        voiceName = name
        applyVoice()
    }

    /** Start reading [paragraphs] from [from]. Starts the engine first when this is the first use. */
    fun play(paragraphs: List<String>, from: Int, rate: Float, voice: String) {
        this.rate = rate
        this.voiceName = voice
        segments = split(paragraphs)
        val start = segments.indexOfFirst { it.paragraph >= from }.coerceAtLeast(0)
        if (segments.isEmpty()) return
        speaking = true
        ensureEngine {
            speakFrom(start)
        }
    }

    private fun speakFrom(start: Int) {
        val tts = engine ?: return
        tts.stop()
        tts.setSpeechRate(rate)
        applyVoice()
        for (index in start until segments.size) {
            val mode = if (index == start) TextToSpeech.QUEUE_FLUSH else TextToSpeech.QUEUE_ADD
            tts.speak(segments[index].text, mode, Bundle(), "s$index")
        }
    }

    fun stop() {
        engine?.stop()
        speaking = false
        paragraph = -1
        wordStart = -1
        wordEnd = -1
    }

    /** Pause = stop at the current paragraph; [play] again with that paragraph to continue. */
    fun currentParagraph(): Int = paragraph

    fun shutdown() {
        engine?.stop()
        engine?.shutdown()
        engine = null
        ready = false
        speaking = false
    }

    private fun split(paragraphs: List<String>): List<Segment> {
        val limit = (if (engine != null) minOf(TextToSpeech.getMaxSpeechInputLength(), 3500) else 3500) - 100
        val result = ArrayList<Segment>()
        paragraphs.forEachIndexed { index, text ->
            var offset = 0
            while (offset < text.length) {
                var end = minOf(text.length, offset + limit)
                if (end < text.length) {
                    // Cut after the last sentence end or space so a word is never split in two.
                    val cut = text.lastIndexOfAny(charArrayOf('.', '!', '?', '。', ' '), end - 1)
                    if (cut > offset) end = cut + 1
                }
                val piece = text.substring(offset, end)
                if (piece.isNotBlank()) result.add(Segment(index, offset, piece))
                offset = end
            }
        }
        return result
    }
}
