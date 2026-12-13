package win.timtruyen.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SuggestionChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import win.timtruyen.app.AppViewModel
import win.timtruyen.app.NovelItem

@Composable
fun HomeScreen(
    vm: AppViewModel,
    openNovel: (Int) -> Unit,
    read: (Int, Int) -> Unit,
    openGenre: (String) -> Unit,
) {
    var retry by remember { mutableIntStateOf(0) }
    val home = loadState("home", retry) { vm.api.home() }
    val recent = vm.library.recent().take(10)

    LazyColumn(
        Modifier.fillMaxSize().statusBarsPadding(),
        contentPadding = PaddingValues(bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            Text(
                "Tìm Truyện",
                Modifier.padding(horizontal = 16.dp, vertical = 12.dp),
                style = MaterialTheme.typography.headlineSmall,
                fontWeight = FontWeight.ExtraBold,
                color = MaterialTheme.colorScheme.primary,
            )
        }

        if (recent.isNotEmpty()) {
            item { SectionTitle("Đang đọc dở") }
            item {
                LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    items(recent, key = { it.novelId }) { entry ->
                        Column(Modifier.width(112.dp).clickable { read(entry.novelId, entry.chapterIndex) }, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Cover(entry.cover, entry.novelTitle, entry.novelId, Modifier.fillMaxWidth().height(150.dp))
                            Text(entry.novelTitle, maxLines = 2, overflow = TextOverflow.Ellipsis, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                            Text("Tiếp chương ${entry.chapterIndex}", fontSize = 11.sp, color = MaterialTheme.colorScheme.primary)
                        }
                    }
                }
            }
        }

        when (home) {
            is Load.Loading -> item { LoadingBox() }
            is Load.Failed -> item { ErrorBox(home.message, { retry++ }) }
            is Load.Ok -> {
                val data = home.value
                if (data.featured.isNotEmpty()) {
                    item { SectionTitle("Đọc ngay") }
                    item {
                        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            items(data.featured, key = { it.id }) { novel -> FeaturedCard(novel, openNovel, read) }
                        }
                    }
                }
                item {
                    val genres = vm.meta?.genres.orEmpty()
                    if (genres.isNotEmpty()) {
                        Column {
                            SectionTitle("Thể loại")
                            LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                items(genres, key = { it.slug }) { genre ->
                                    SuggestionChip(onClick = { openGenre(genre.slug) }, label = { Text(genre.name) })
                                }
                            }
                        }
                    }
                }
                if (data.updated.isNotEmpty()) {
                    item { SectionTitle("Mới cập nhật bản dịch") }
                    item { NovelRow(data.updated, openNovel) }
                }
                if (data.popular.isNotEmpty()) {
                    item { SectionTitle("Được quan tâm nhiều") }
                    item { NovelRow(data.popular, openNovel) }
                }
            }
        }
    }
}

@Composable
private fun NovelRow(novels: List<NovelItem>, openNovel: (Int) -> Unit) {
    LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        items(novels, key = { it.id }) { novel -> NovelCard(novel, { openNovel(novel.id) }, Modifier.width(112.dp)) }
    }
}

@Composable
private fun FeaturedCard(novel: NovelItem, openNovel: (Int) -> Unit, read: (Int, Int) -> Unit) {
    Card(
        Modifier.width(300.dp).clickable { openNovel(novel.id) },
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Row(Modifier.padding(12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Cover(novel.cover, novel.title, novel.id, Modifier.width(90.dp).height(120.dp))
            Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(novel.title, maxLines = 2, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Bold)
                Text(novel.author.orEmpty(), maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("${novel.translatedChapters} chương đã dịch", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(4.dp))
                Button(onClick = { read(novel.id, novel.readIndex ?: 1) }) { Text("Đọc ngay") }
            }
        }
    }
}
