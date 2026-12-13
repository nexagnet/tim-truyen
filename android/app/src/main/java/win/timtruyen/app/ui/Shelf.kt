package win.timtruyen.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import win.timtruyen.app.AppViewModel
import win.timtruyen.app.NovelItem

/** The shelf and reading history live on the phone, so this screen works with no network. */
@Composable
fun ShelfScreen(vm: AppViewModel, openNovel: (Int) -> Unit, read: (Int, Int) -> Unit) {
    var tab by remember { mutableIntStateOf(0) }
    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        TopRow("Tủ truyện", null)
        TabRow(selectedTabIndex = tab) {
            Tab(selected = tab == 0, onClick = { tab = 0 }, text = { Text("Đã lưu") })
            Tab(selected = tab == 1, onClick = { tab = 1 }, text = { Text("Lịch sử đọc") })
        }
        if (tab == 0) {
            val shelf = vm.library.shelf()
            if (shelf.isEmpty()) {
                EmptyNote("Chưa có truyện nào. Mở một truyện và bấm hình trái tim để lưu vào đây.")
            } else {
                LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    items(shelf, key = { it.id }) { entry ->
                        val progress = vm.library.progress(entry.id)
                        ShelfRow(
                            title = entry.title.ifBlank { "Truyện #${entry.id}" },
                            cover = entry.cover,
                            id = entry.id,
                            subtitle = progress?.let { "Đang đọc chương ${it.chapterIndex}" } ?: "${entry.total} chương",
                            action = if (progress != null) "Đọc tiếp" else null,
                            onAction = { progress?.let { read(entry.id, it.chapterIndex) } },
                            onOpen = { openNovel(entry.id) },
                            onRemove = { vm.toggleFavorite(NovelItem(id = entry.id, title = entry.title)) },
                            removeLabel = "Bỏ lưu",
                        )
                    }
                }
            }
        } else {
            val recent = vm.library.recent()
            if (recent.isEmpty()) {
                EmptyNote("Bạn chưa đọc truyện nào trên điện thoại này.")
            } else {
                LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    items(recent, key = { it.novelId }) { entry ->
                        ShelfRow(
                            title = entry.novelTitle.ifBlank { "Truyện #${entry.novelId}" },
                            cover = entry.cover,
                            id = entry.novelId,
                            subtitle = "Chương ${entry.chapterIndex}: ${entry.chapterTitle}",
                            action = "Đọc tiếp",
                            onAction = { read(entry.novelId, entry.chapterIndex) },
                            onOpen = { openNovel(entry.novelId) },
                            onRemove = { vm.library.removeFromHistory(entry.novelId) },
                            removeLabel = "Xoá",
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun EmptyNote(text: String) {
    Text(text, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun ShelfRow(
    title: String,
    cover: String,
    id: Int,
    subtitle: String,
    action: String?,
    onAction: () -> Unit,
    onOpen: () -> Unit,
    onRemove: () -> Unit,
    removeLabel: String,
) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onOpen), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Cover(cover, title, id, Modifier.width(72.dp).height(96.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(title, maxLines = 2, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.SemiBold)
            Text(subtitle, maxLines = 2, overflow = TextOverflow.Ellipsis, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (action != null) Button(onClick = onAction) { Text(action) }
                TextButton(onClick = onRemove) { Text(removeLabel) }
            }
        }
    }
}
