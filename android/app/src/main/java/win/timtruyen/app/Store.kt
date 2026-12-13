package win.timtruyen.app

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import java.io.File
import java.time.Instant

/** Reading and look preferences. Every setter writes straight to disk. */
class Settings(context: Context) {
    private val prefs = context.getSharedPreferences("settings", Context.MODE_PRIVATE)

    /** 0 follow the phone, 1 light, 2 dark. */
    var theme by mutableIntStateOf(prefs.getInt("theme", 0)); private set
    var fontSize by mutableIntStateOf(prefs.getInt("font", 19)); private set
    var lineSpacing by mutableFloatStateOf(prefs.getFloat("line", 1.7f)); private set

    /** 0 follow the theme, 1 sepia paper, 2 pure black. */
    var paper by mutableIntStateOf(prefs.getInt("paper", 0)); private set
    var speechRate by mutableFloatStateOf(prefs.getFloat("rate", 1.0f)); private set
    var speechVoice by mutableStateOf(prefs.getString("voice", "") ?: ""); private set
    var autoNext by mutableStateOf(prefs.getBoolean("auto_next", true)); private set

    fun updateTheme(value: Int) { theme = value; prefs.edit().putInt("theme", value).apply() }
    fun updateFontSize(value: Int) { fontSize = value; prefs.edit().putInt("font", value).apply() }
    fun updateLineSpacing(value: Float) { lineSpacing = value; prefs.edit().putFloat("line", value).apply() }
    fun updatePaper(value: Int) { paper = value; prefs.edit().putInt("paper", value).apply() }
    fun updateSpeechRate(value: Float) { speechRate = value; prefs.edit().putFloat("rate", value).apply() }
    fun updateSpeechVoice(value: String) { speechVoice = value; prefs.edit().putString("voice", value).apply() }
    fun updateAutoNext(value: Boolean) { autoNext = value; prefs.edit().putBoolean("auto_next", value).apply() }
}

/** The reader's shelf and history, in the same shape the website syncs, so both show the same shelf. */
class Library(context: Context) {
    private val prefs = context.getSharedPreferences("library", Context.MODE_PRIVATE)

    // Removed favourites stay as tombstones ({removed: true}) so the removal also reaches the account.
    var favorites by mutableStateOf<List<FavoriteEntry>>(emptyList()); private set
    var history by mutableStateOf<Map<String, HistoryEntry>>(emptyMap()); private set

    init {
        val stored = prefs.getString("data", null)
        if (stored != null) {
            try {
                val data: SyncData = AppJson.decodeFromString(stored)
                favorites = data.favorites
                history = data.readingHistory
            } catch (e: Exception) {
                // A damaged file must not stop the app from opening: start with an empty shelf.
            }
        }
    }

    private fun save() {
        prefs.edit().putString("data", AppJson.encodeToString(snapshot())).apply()
    }

    fun snapshot() = SyncData(favorites, history)

    fun shelf(): List<FavoriteEntry> = favorites.filter { !it.removed }.sortedByDescending { it.savedAt }

    fun recent(): List<HistoryEntry> = history.values.sortedByDescending { it.updatedAt }

    fun isFavorite(id: Int) = favorites.any { it.id == id && !it.removed }

    fun progress(id: Int): HistoryEntry? = history[id.toString()]

    /** Returns true when the novel is now on the shelf. */
    fun toggleFavorite(novel: NovelItem): Boolean {
        val now = Instant.now().toString()
        val adding = !isFavorite(novel.id)
        val entry = if (adding) {
            FavoriteEntry(novel.id, novel.title, novel.cover.orEmpty(), novel.author.orEmpty(), novel.totalChapters, now)
        } else {
            FavoriteEntry(novel.id, savedAt = now, removed = true)
        }
        favorites = favorites.filter { it.id != novel.id } + entry
        save()
        return adding
    }

    fun record(novel: NovelItem?, novelId: Int, title: String, chapterIndex: Int, chapterTitle: String) {
        val previous = history[novelId.toString()]
        val entry = HistoryEntry(
            novelId = novelId,
            novelTitle = novel?.title ?: title.ifBlank { previous?.novelTitle.orEmpty() },
            chapterIndex = chapterIndex,
            chapterTitle = chapterTitle,
            updatedAt = Instant.now().toString(),
            cover = novel?.cover ?: previous?.cover.orEmpty(),
        )
        history = history + (novelId.toString() to entry)
        save()
    }

    fun removeFromHistory(id: Int) {
        history = history - id.toString()
        save()
    }

    /** What the account holds after merging: becomes the shelf on this phone. */
    fun replaceWith(data: SyncData) {
        favorites = data.favorites
        history = data.readingHistory
        save()
    }
}

/** Chapters already opened (or downloaded on purpose) so they open without a network. */
class ChapterCache(context: Context) {
    private val dir = File(context.filesDir, "chapters").apply { mkdirs() }

    private fun file(novelId: Int, index: Int) = File(dir, "${novelId}_$index.json")

    fun get(novelId: Int, index: Int): ChapterText? {
        val target = file(novelId, index)
        if (!target.exists()) return null
        return try {
            AppJson.decodeFromString<ChapterText>(target.readText())
        } catch (e: Exception) {
            target.delete()
            null
        }
    }

    fun has(novelId: Int, index: Int) = get(novelId, index)?.translated == true

    fun put(novelId: Int, index: Int, json: String) {
        file(novelId, index).writeText(json)
        trim()
    }

    fun count() = dir.listFiles()?.size ?: 0

    fun megabytes(): Double = (dir.listFiles()?.sumOf { it.length() } ?: 0L) / 1_048_576.0

    fun clear() {
        dir.listFiles()?.forEach { it.delete() }
    }

    // Keep the newest files only: reading never fills the phone.
    private fun trim() {
        val files = dir.listFiles() ?: return
        if (files.size <= MAX_FILES) return
        files.sortedBy { it.lastModified() }.take(files.size - MAX_FILES).forEach { it.delete() }
    }

    companion object {
        const val MAX_FILES = 600
    }
}
