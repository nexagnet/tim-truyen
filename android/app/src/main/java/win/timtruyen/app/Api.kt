package win.timtruyen.app

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.TimeUnit

class ApiException(val code: Int, message: String) : IOException(message)

/** Keeps the reader's session cookie between launches, so signing in lasts as long as it does on the web. */
class PersistentCookieJar(context: Context) : CookieJar {
    private val prefs = context.getSharedPreferences("cookies", Context.MODE_PRIVATE)
    private val cache = HashMap<String, Cookie>()

    init {
        for ((key, value) in prefs.all) {
            val cookie = (value as? String)?.let { Cookie.parse(HttpUrl.Builder().scheme("https").host(hostOf(it)).build(), it.substringAfter('\n')) }
            if (cookie != null) cache[key] = cookie
        }
    }

    private fun hostOf(stored: String) = stored.substringBefore('\n')

    @Synchronized
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        val editor = prefs.edit()
        for (cookie in cookies) {
            val key = "${cookie.domain}|${cookie.path}|${cookie.name}"
            if (cookie.expiresAt < System.currentTimeMillis()) {
                cache.remove(key)
                editor.remove(key)
            } else {
                cache[key] = cookie
                editor.putString(key, url.host + "\n" + cookie.toString())
            }
        }
        editor.apply()
    }

    @Synchronized
    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val now = System.currentTimeMillis()
        return cache.values.filter { it.expiresAt > now && it.matches(url) }
    }

    @Synchronized
    fun clear() {
        cache.clear()
        prefs.edit().clear().apply()
    }
}

/** Talks to the website's JSON API (app/routes/app_api.py and the reader account routes). */
class Api(context: Context) {
    private val cookies = PersistentCookieJar(context.applicationContext)
    private val client = OkHttpClient.Builder()
        .cookieJar(cookies)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .addInterceptor { chain ->
            chain.proceed(chain.request().newBuilder().header("User-Agent", "TimTruyenApp/${BuildConfig.VERSION_NAME}").build())
        }
        .build()
    private val base = BuildConfig.SITE_URL.trimEnd('/')
    private val jsonType = "application/json; charset=utf-8".toMediaType()

    private suspend fun call(request: Request): String = withContext(Dispatchers.IO) {
        client.newCall(request).execute().use { response ->
            val body = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw ApiException(response.code, errorText(response.code, body))
            body
        }
    }

    private fun errorText(code: Int, body: String): String {
        val detail = try {
            (AppJson.parseToJsonElement(body).jsonObject["detail"] as? JsonPrimitive)?.takeIf { it.isString }?.content
        } catch (e: Exception) {
            null
        }
        return detail ?: when (code) {
            410 -> "Nội dung này đã được gỡ."
            404 -> "Không tìm thấy."
            429 -> "Bạn thao tác hơi nhanh, thử lại sau một lát."
            else -> "Máy chủ báo lỗi ($code)."
        }
    }

    private suspend fun get(path: String): String = call(Request.Builder().url(base + path).get().build())

    private suspend fun post(path: String, json: String): String =
        call(Request.Builder().url(base + path).post(json.toRequestBody(jsonType)).build())

    private fun enc(text: String) = URLEncoder.encode(text, "UTF-8")

    suspend fun meta(): Meta = AppJson.decodeFromString(get("/api/app/v1/meta"))

    suspend fun home(): HomeData = AppJson.decodeFromString(get("/api/app/v1/home"))

    suspend fun novels(query: String, genre: String, sort: String, translatedOnly: Boolean, page: Int): NovelPage {
        val path = "/api/app/v1/novels?page=$page&q=${enc(query)}&genre=${enc(genre)}&sort=${enc(sort)}&translated=${if (translatedOnly) 1 else 0}"
        return AppJson.decodeFromString(get(path))
    }

    suspend fun novel(id: Int): NovelItem = AppJson.decodeFromString(get("/api/app/v1/novels/$id"))

    suspend fun chapters(id: Int, page: Int): ChapterPage = AppJson.decodeFromString(get("/api/app/v1/novels/$id/chapters?page=$page"))

    suspend fun chapterJson(id: Int, index: Int): String = get("/api/app/v1/novels/$id/chapters/$index")

    suspend fun login(username: String, password: String): UserInfo {
        val body = AppJson.encodeToString(LoginBody(username.trim(), password))
        val reply: LoginReply = AppJson.decodeFromString(post("/api/user/login", body))
        return reply.user ?: throw ApiException(500, "Máy chủ không trả về tài khoản.")
    }

    suspend fun me(): UserInfo? {
        val reply: MeReply = AppJson.decodeFromString(get("/api/user/me"))
        return if (reply.authenticated) reply.user else null
    }

    suspend fun logout() {
        try {
            post("/api/user/logout", "{}")
        } finally {
            cookies.clear()
        }
    }

    /** Sends the local shelf and returns what the server holds after merging it with the account's. */
    suspend fun sync(data: SyncData): SyncData {
        val reply: SyncReply = AppJson.decodeFromString(post("/api/user/sync", AppJson.encodeToString(SyncBody(data))))
        return reply.data
    }
}
