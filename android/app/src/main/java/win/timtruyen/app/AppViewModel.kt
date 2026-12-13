package win.timtruyen.app

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.decodeFromString
import java.io.IOException

/** Everything the screens share: the API, the shelf, settings, the chapter cache and the speech reader. */
class AppViewModel(application: Application) : AndroidViewModel(application) {
    val api = Api(application)
    val settings = Settings(application)
    val library = Library(application)
    val cache = ChapterCache(application)
    val speech = SpeechReader(application)

    var meta by mutableStateOf<Meta?>(null); private set

    /** The novel whose page was opened last: lets the reader file progress under the right title and cover. */
    var currentNovel by mutableStateOf<NovelItem?>(null)
    var user by mutableStateOf<UserInfo?>(null); private set
    var syncMessage by mutableStateOf(""); private set
    var downloadMessage by mutableStateOf(""); private set
    var downloading by mutableStateOf(false); private set

    private var syncJob: Job? = null

    init {
        viewModelScope.launch {
            try {
                meta = api.meta()
            } catch (e: Exception) {
                // Offline: genres simply stay empty until the next launch.
            }
        }
        refreshAccount()
    }

    fun refreshAccount() {
        viewModelScope.launch {
            try {
                user = api.me()
                if (user != null) syncNow()
            } catch (e: Exception) {
                // Offline: the session cookie is kept and works again when the network returns.
            }
        }
    }

    suspend fun login(username: String, password: String) {
        user = api.login(username, password)
        syncNow()
    }

    fun logout() {
        viewModelScope.launch {
            try {
                api.logout()
            } catch (e: Exception) {
                // The local cookie is cleared even when the server cannot be reached.
            }
            user = null
            syncMessage = ""
        }
    }

    /** Merge this phone's shelf with the account's, both ways. */
    suspend fun syncNow() {
        if (user == null) return
        try {
            library.replaceWith(api.sync(library.snapshot()))
            syncMessage = "Đã đồng bộ tủ truyện với tài khoản."
        } catch (e: Exception) {
            syncMessage = "Chưa đồng bộ được: ${e.message ?: "lỗi mạng"}"
        }
    }

    private fun scheduleSync() {
        if (user == null) return
        syncJob?.cancel()
        syncJob = viewModelScope.launch {
            delay(3000)
            syncNow()
        }
    }

    fun toggleFavorite(novel: NovelItem): Boolean {
        val added = library.toggleFavorite(novel)
        scheduleSync()
        return added
    }

    fun recordProgress(novel: NovelItem?, novelId: Int, title: String, chapter: ChapterText) {
        library.record(novel, novelId, title, chapter.index, chapter.title)
        scheduleSync()
    }

    /** A chapter from the phone when it was opened before, otherwise from the site (and kept for next time). */
    suspend fun loadChapter(novelId: Int, index: Int): ChapterText {
        val saved = withContext(Dispatchers.IO) { cache.get(novelId, index) }
        if (saved != null && saved.translated) return saved
        return try {
            val json = api.chapterJson(novelId, index)
            val chapter: ChapterText = AppJson.decodeFromString(json)
            if (chapter.translated) withContext(Dispatchers.IO) { cache.put(novelId, index, json) }
            chapter
        } catch (e: ApiException) {
            throw e
        } catch (e: IOException) {
            saved ?: throw e
        }
    }

    /** Save the next [count] readable chapters after [fromIndex] so they open with no network. */
    fun downloadAhead(novelId: Int, fromIndex: Int, count: Int) {
        if (downloading) return
        downloading = true
        viewModelScope.launch {
            var done = 0
            try {
                var current = loadChapter(novelId, fromIndex)
                while (done < count) {
                    val next = current.next ?: break
                    downloadMessage = "Đang tải chương ${next.index}… ($done/$count)"
                    current = loadChapter(novelId, next.index)
                    done++
                }
                downloadMessage = "Đã lưu $done chương để đọc không cần mạng."
            } catch (e: Exception) {
                downloadMessage = "Dừng ở $done chương: ${e.message ?: "lỗi mạng"}"
            } finally {
                downloading = false
            }
        }
    }

    fun clearCache() {
        viewModelScope.launch(Dispatchers.IO) { cache.clear() }
        downloadMessage = ""
    }

    override fun onCleared() {
        speech.shutdown()
        super.onCleared()
    }
}
