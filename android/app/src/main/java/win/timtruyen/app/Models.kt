package win.timtruyen.app

import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNamingStrategy

/** Server replies use snake_case; the app's properties are camelCase. */
@OptIn(ExperimentalSerializationApi::class)
val AppJson = Json {
    ignoreUnknownKeys = true
    coerceInputValues = true
    explicitNulls = false
    encodeDefaults = true
    namingStrategy = JsonNamingStrategy.SnakeCase
}

/** A novel in a list, and (with the extra fields) on its own page. */
@Serializable
data class NovelItem(
    val id: Int,
    val title: String = "",
    val titleRaw: String = "",
    val author: String? = null,
    val cover: String? = null,
    val genre: String = "",
    val genreSlug: String? = null,
    val status: String? = null,
    val totalChapters: Int = 0,
    val translatedChapters: Int = 0,
    val views: Int = 0,
    val rating: Double? = null,
    val readable: Boolean = true,
    val description: String = "",
    val firstReadable: Int? = null,
    val infoOnly: Boolean = false,
    val officialUrl: String? = null,
    val readIndex: Int? = null,
)

@Serializable
data class HomeData(
    val featured: List<NovelItem> = emptyList(),
    val popular: List<NovelItem> = emptyList(),
    val updated: List<NovelItem> = emptyList(),
)

@Serializable
data class NovelPage(
    val items: List<NovelItem> = emptyList(),
    val total: Int = 0,
    val page: Int = 1,
    val pageSize: Int = 24,
)

@Serializable
data class GenreInfo(val slug: String, val name: String)

@Serializable
data class SortInfo(val key: String, val label: String)

@Serializable
data class Meta(
    val genres: List<GenreInfo> = emptyList(),
    val sorts: List<SortInfo> = emptyList(),
)

@Serializable
data class ChapterRef(val index: Int, val title: String = "", val translated: Boolean = false)

@Serializable
data class ChapterPage(
    val total: Int = 0,
    val page: Int = 1,
    val pageSize: Int = 100,
    val items: List<ChapterRef> = emptyList(),
)

@Serializable
data class ChapterLink(val index: Int, val title: String = "")

@Serializable
data class ChapterText(
    val novelId: Int,
    val novelTitle: String = "",
    val index: Int,
    val title: String = "",
    val translated: Boolean = false,
    val paragraphs: List<String> = emptyList(),
    val previous: ChapterLink? = null,
    val next: ChapterLink? = null,
)

// --- Account data: the same JSON the website keeps, so a shelf follows the reader between them. ---

@Serializable
data class FavoriteEntry(
    val id: Int,
    val title: String = "",
    val cover: String = "",
    val author: String = "",
    val total: Int = 0,
    @SerialName("savedAt") val savedAt: String = "",
    val removed: Boolean = false,
)

@Serializable
data class HistoryEntry(
    val novelId: Int,
    val novelTitle: String = "",
    val chapterIndex: Int = 0,
    val chapterTitle: String = "",
    val updatedAt: String = "",
    val cover: String = "",
)

@Serializable
data class SyncData(
    val favorites: List<FavoriteEntry> = emptyList(),
    val readingHistory: Map<String, HistoryEntry> = emptyMap(),
)

@Serializable
data class UserInfo(
    val id: Int = 0,
    val username: String = "",
    val displayName: String? = null,
    val data: SyncData = SyncData(),
)

@Serializable
data class LoginReply(val success: Boolean = false, val user: UserInfo? = null)

@Serializable
data class MeReply(val authenticated: Boolean = false, val user: UserInfo? = null)

@Serializable
data class LoginBody(val username: String, val password: String)

@Serializable
data class SyncBody(val data: SyncData)

@Serializable
data class SyncReply(val success: Boolean = false, val data: SyncData = SyncData())

@Serializable
data class ErrorBody(val detail: String? = null)
