package win.timtruyen.app.ui

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import win.timtruyen.app.AppViewModel
import win.timtruyen.app.NovelItem

@Composable
fun NovelScreen(vm: AppViewModel, novelId: Int, back: () -> Unit, read: (Int, Int) -> Unit) {
    var retry by remember { mutableIntStateOf(0) }
    val state = loadState(novelId, retry) { vm.api.novel(novelId) }
    when (state) {
        is Load.Loading -> Column(Modifier.fillMaxSize().statusBarsPadding()) {
            TopRow("", back)
            LoadingBox()
        }
        is Load.Failed -> Column(Modifier.fillMaxSize().statusBarsPadding()) {
            TopRow("", back)
            ErrorBox(state.message, { retry++ })
        }
        is Load.Ok -> NovelBody(vm, state.value, back, read)
    }
}

@Composable
private fun NovelBody(vm: AppViewModel, novel: NovelItem, back: () -> Unit, read: (Int, Int) -> Unit) {
    LaunchedEffect(novel.id) { vm.currentNovel = novel }
    var chapterPage by remember { mutableIntStateOf(1) }
    var chapterRetry by remember { mutableIntStateOf(0) }
    var expanded by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val chapters = if (novel.infoOnly) Load.Loading else loadState(Pair(novel.id, chapterPage), chapterRetry) { vm.api.chapters(novel.id, chapterPage) }
    val progress = vm.library.progress(novel.id)
    val saved = vm.library.isFavorite(novel.id)
    val startAt = progress?.chapterIndex ?: novel.firstReadable

    LazyColumn(
        Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding(),
        contentPadding = PaddingValues(bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) { TopRow("", back) }
                IconButton(onClick = { vm.toggleFavorite(novel) }) {
                    Icon(
                        if (saved) Icons.Default.Favorite else Icons.Default.FavoriteBorder,
                        contentDescription = if (saved) "Bỏ khỏi tủ truyện" else "Lưu vào tủ truyện",
                        tint = if (saved) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface,
                    )
                }
            }
        }
        item {
            Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                Cover(novel.cover, novel.title, novel.id, Modifier.width(120.dp).height(160.dp))
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(novel.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    if (novel.titleRaw.isNotBlank() && novel.titleRaw != novel.title) {
                        Text(novel.titleRaw, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Text(novel.author.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (novel.genre.isNotBlank()) Pill(novel.genre)
                        when (novel.status) {
                            "ongoing" -> Pill("Đang ra")
                            "completed" -> Pill("Hoàn thành")
                            else -> {}
                        }
                    }
                    Text(
                        "${novel.translatedChapters}/${novel.totalChapters} chương đã dịch" +
                            (novel.rating?.let { " · $it sao" } ?: ""),
                        fontSize = 13.sp,
                    )
                }
            }
        }
        item {
            Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (novel.infoOnly) {
                    Text(
                        "Truyện này hiện chỉ hiển thị thông tin, chưa đăng nội dung chương.",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    novel.officialUrl?.let { link ->
                        OutlinedButton(onClick = {
                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(link)))
                        }) { Text("Đọc bản chính thức") }
                    }
                } else if (startAt != null) {
                    Button(onClick = { read(novel.id, startAt) }, modifier = Modifier.fillMaxWidth()) {
                        Text(if (progress != null) "Đọc tiếp chương ${progress.chapterIndex}" else "Đọc từ đầu (chương $startAt)")
                    }
                    OutlinedButton(
                        onClick = { vm.downloadAhead(novel.id, startAt, 20) },
                        enabled = !vm.downloading,
                        modifier = Modifier.fillMaxWidth(),
                    ) { Text("Tải 20 chương tiếp để đọc không cần mạng") }
                    if (vm.downloadMessage.isNotBlank()) {
                        Text(vm.downloadMessage, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                } else {
                    Text("Chưa có chương nào được dịch.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        if (novel.description.isNotBlank()) {
            item {
                Column(Modifier.padding(horizontal = 16.dp).clickable { expanded = !expanded }) {
                    Text("Giới thiệu", fontWeight = FontWeight.Bold)
                    Text(
                        novel.description.trim(),
                        maxLines = if (expanded) Int.MAX_VALUE else 5,
                        overflow = TextOverflow.Ellipsis,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Text(if (expanded) "Thu gọn" else "Xem thêm", color = MaterialTheme.colorScheme.primary, fontSize = 13.sp)
                }
            }
        }

        if (!novel.infoOnly) {
            item { SectionTitle("Danh sách chương") }
            when (chapters) {
                is Load.Loading -> item { LoadingBox() }
                is Load.Failed -> item { ErrorBox(chapters.message, { chapterRetry++ }) }
                is Load.Ok -> {
                    val data = chapters.value
                    val pages = maxOf(1, (data.total + data.pageSize - 1) / data.pageSize)
                    item {
                        Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                            TextButton(onClick = { chapterPage-- }, enabled = chapterPage > 1) { Text("Trước") }
                            Text("Trang $chapterPage/$pages", Modifier.weight(1f), fontSize = 13.sp)
                            TextButton(onClick = { chapterPage++ }, enabled = chapterPage < pages) { Text("Sau") }
                        }
                    }
                    items(data.items, key = { it.index }) { chapter ->
                        Column(
                            Modifier.fillMaxWidth()
                                .clickable(enabled = chapter.translated) { read(novel.id, chapter.index) }
                                .padding(horizontal = 16.dp, vertical = 10.dp),
                        ) {
                            Text(
                                chapter.title,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                color = if (chapter.translated) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            if (!chapter.translated) Text("Chưa dịch", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        HorizontalDivider(color = MaterialTheme.colorScheme.outline.copy(alpha = 0.4f))
                    }
                }
            }
        }
    }
}
