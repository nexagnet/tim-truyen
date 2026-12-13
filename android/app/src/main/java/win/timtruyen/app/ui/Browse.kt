package win.timtruyen.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import win.timtruyen.app.AppViewModel
import win.timtruyen.app.NovelItem

@Composable
fun BrowseScreen(vm: AppViewModel, initialGenre: String, openNovel: (Int) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    var genre by rememberSaveable(initialGenre) { mutableStateOf(initialGenre) }
    var sort by rememberSaveable { mutableStateOf("doc-nhieu") }
    var translatedOnly by rememberSaveable { mutableStateOf(false) }

    val results = remember { mutableStateListOf<NovelItem>() }
    var total by remember { mutableIntStateOf(0) }
    var page by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var generation by remember { mutableIntStateOf(0) }
    var retry by remember { mutableIntStateOf(0) }
    val gridState = rememberLazyGridState()

    // A new search or filter starts a fresh list; typing waits a moment so each letter is not a request.
    LaunchedEffect(query, genre, sort, translatedOnly, retry) {
        delay(if (query.isBlank()) 0 else 350)
        generation++
        results.clear()
        page = 0
        total = 0
        error = null
        loading = true
        try {
            val reply = vm.api.novels(query.trim(), genre, sort, translatedOnly, 1)
            results.addAll(reply.items)
            total = reply.total
            page = 1
            loading = false
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            error = friendly(e)
            loading = false
        }
    }

    val nearEnd by remember {
        derivedStateOf {
            val last = gridState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            last >= results.size - 4
        }
    }
    LaunchedEffect(nearEnd, results.size, loading) {
        if (nearEnd && !loading && error == null && page > 0 && results.size < total) {
            val mine = generation
            loading = true
            try {
                val reply = vm.api.novels(query.trim(), genre, sort, translatedOnly, page + 1)
                if (mine == generation) {
                    results.addAll(reply.items.filter { fresh -> results.none { it.id == fresh.id } })
                    page += 1
                }
                loading = false
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                error = friendly(e)
                loading = false
            }
        }
    }

    val meta = vm.meta
    LazyVerticalGrid(
        columns = GridCells.Adaptive(112.dp),
        state = gridState,
        modifier = Modifier.fillMaxSize().statusBarsPadding(),
        contentPadding = PaddingValues(16.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item(span = { GridItemSpan(maxLineSpan) }) {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = query,
                    onValueChange = { query = it },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    placeholder = { Text("Tìm theo tên truyện hoặc tác giả") },
                )
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    item {
                        FilterChip(selected = genre.isEmpty(), onClick = { genre = "" }, label = { Text("Tất cả") })
                    }
                    items(meta?.genres.orEmpty(), key = { it.slug }) { entry ->
                        FilterChip(selected = genre == entry.slug, onClick = { genre = entry.slug }, label = { Text(entry.name) })
                    }
                }
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(meta?.sorts.orEmpty(), key = { it.key }) { entry ->
                        FilterChip(selected = sort == entry.key, onClick = { sort = entry.key }, label = { Text(entry.label) })
                    }
                    item {
                        FilterChip(selected = translatedOnly, onClick = { translatedOnly = !translatedOnly }, label = { Text("Đã có bản dịch") })
                    }
                }
                if (!loading && error == null) {
                    Text("$total truyện", color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp))
                }
            }
        }
        items(results, key = { it.id }) { novel -> NovelCard(novel, { openNovel(novel.id) }) }
        if (loading) {
            item(span = { GridItemSpan(maxLineSpan) }) { LoadingBox() }
        }
        error?.let { message ->
            item(span = { GridItemSpan(maxLineSpan) }) { ErrorBox(message, { retry++ }) }
        }
    }
}
