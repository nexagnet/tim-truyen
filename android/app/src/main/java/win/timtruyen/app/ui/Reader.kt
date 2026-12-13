package win.timtruyen.app.ui

import android.content.Context
import android.content.Intent
import android.provider.Settings as AndroidSettings
import android.speech.tts.TextToSpeech
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import win.timtruyen.app.AppViewModel
import win.timtruyen.app.ChapterText
import kotlin.math.roundToInt

private val SepiaPaper = Color(0xFFF4ECD8)
private val SepiaInk = Color(0xFF3B3228)

@Composable
fun ReaderScreen(vm: AppViewModel, novelId: Int, startIndex: Int, back: () -> Unit) {
    val settings = vm.settings
    val speech = vm.speech
    val context = LocalContext.current
    val view = LocalView.current
    var index by rememberSaveable { mutableIntStateOf(startIndex) }
    var retry by remember { mutableIntStateOf(0) }
    var autoplay by remember { mutableStateOf(false) }
    var barsVisible by remember { mutableStateOf(true) }
    var showSettings by remember { mutableStateOf(false) }
    val state = loadState(Pair(novelId, index), retry) { vm.loadChapter(novelId, index) }
    val chapter = (state as? Load.Ok)?.value
    val listState = rememberLazyListState()
    val colors = MaterialTheme.colorScheme

    val paper = when (settings.paper) {
        1 -> SepiaPaper
        2 -> Color.Black
        else -> colors.background
    }
    val ink = when (settings.paper) {
        1 -> SepiaInk
        2 -> Color(0xFFB8B8B8)
        else -> colors.onBackground
    }
    val highlight = if (settings.paper == 1) Color(0xFFF2B84B).copy(alpha = 0.6f) else colors.primary.copy(alpha = 0.45f)

    // Leaving the reader silences it, and the screen stays on while it reads aloud.
    DisposableEffect(Unit) { onDispose { speech.stop() } }
    DisposableEffect(speech.speaking) {
        view.keepScreenOn = speech.speaking
        onDispose { view.keepScreenOn = false }
    }

    // At the end of a chapter, carry on with the next one when the reader asked for that.
    DisposableEffect(chapter) {
        speech.onFinished = {
            val next = chapter?.next
            if (settings.autoNext && next != null) {
                autoplay = true
                index = next.index
            }
        }
        onDispose { speech.onFinished = null }
    }

    LaunchedEffect(chapter) {
        if (chapter != null) {
            vm.recordProgress(vm.currentNovel?.takeIf { it.id == novelId }, novelId, chapter.novelTitle, chapter)
            listState.scrollToItem(0)
            if (autoplay && chapter.paragraphs.isNotEmpty()) {
                autoplay = false
                speech.play(chapter.paragraphs, 0, settings.speechRate, settings.speechVoice)
            }
            // Keep the next chapter ready, so turning the page is instant and works offline.
            chapter.next?.let { next ->
                try {
                    vm.loadChapter(novelId, next.index)
                } catch (e: Exception) {
                    // Not needed right now; the reader will ask again when it opens the chapter.
                }
            }
        }
    }

    LaunchedEffect(speech.paragraph) {
        if (speech.paragraph >= 0) listState.animateScrollToItem(speech.paragraph + 1, -160)
    }

    fun go(target: Int) {
        speech.stop()
        index = target
    }

    Box(Modifier.fillMaxSize().background(paper)) {
        val topPadding = WindowInsets.statusBars.asPaddingValues().calculateTopPadding() + 72.dp
        val bottomPadding = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding() + 130.dp

        when (state) {
            is Load.Loading -> LoadingBox(Modifier.align(Alignment.Center))
            is Load.Failed -> Column(Modifier.align(Alignment.Center)) { ErrorBox(state.message, { retry++ }) }
            is Load.Ok -> {
                val data = state.value
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(top = topPadding, bottom = bottomPadding),
                ) {
                    item {
                        Column(Modifier.padding(horizontal = 20.dp, vertical = 8.dp)) {
                            Text(data.novelTitle, color = ink.copy(alpha = 0.6f), fontSize = 13.sp)
                            Text(data.title, color = ink, fontSize = (settings.fontSize + 5).sp, fontWeight = FontWeight.Bold)
                        }
                    }
                    if (!data.translated) {
                        item {
                            Text(
                                "Chương này chưa có bản dịch tiếng Việt.",
                                Modifier.padding(20.dp),
                                color = ink.copy(alpha = 0.7f),
                            )
                        }
                    }
                    itemsIndexed(data.paragraphs) { position, text ->
                        val active = speech.speaking && speech.paragraph == position
                        ParagraphText(
                            text = text,
                            active = active,
                            wordStart = if (active) speech.wordStart else -1,
                            wordEnd = if (active) speech.wordEnd else -1,
                            ink = ink,
                            highlight = highlight,
                            fontSize = settings.fontSize,
                            spacing = settings.lineSpacing,
                            onClick = { barsVisible = !barsVisible },
                            onLongClick = {
                                speech.play(data.paragraphs, position, settings.speechRate, settings.speechVoice)
                            },
                        )
                    }
                    item { ChapterEnd(data, ink) { go(it) } }
                }
            }
        }

        if (barsVisible) {
            Surface(
                Modifier.align(Alignment.TopCenter).fillMaxWidth(),
                color = colors.surface.copy(alpha = 0.97f),
                tonalElevation = 3.dp,
            ) {
                Row(Modifier.statusBarsPadding().padding(horizontal = 4.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = back) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Quay lại")
                    }
                    Column(Modifier.weight(1f)) {
                        Text(chapter?.novelTitle.orEmpty(), maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 12.sp, color = colors.onSurfaceVariant)
                        Text(chapter?.title ?: "Chương $index", maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
            Surface(
                Modifier.align(Alignment.BottomCenter).fillMaxWidth(),
                color = colors.surface.copy(alpha = 0.97f),
                tonalElevation = 3.dp,
            ) {
                Column(Modifier.navigationBarsPadding().padding(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    speech.problem?.let { problem ->
                        Text(problem, color = colors.error, fontSize = 13.sp)
                        TextButton(onClick = { openSpeechSettings(context) }) { Text("Mở cài đặt giọng nói của điện thoại") }
                    }
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                        TextButton(onClick = { chapter?.previous?.let { go(it.index) } }, enabled = chapter?.previous != null) { Text("Chương trước") }
                        Button(
                            onClick = {
                                val data = chapter
                                if (speech.speaking) {
                                    speech.stop()
                                } else if (data != null && data.paragraphs.isNotEmpty()) {
                                    val first = (listState.firstVisibleItemIndex - 1).coerceIn(0, data.paragraphs.size - 1)
                                    speech.play(data.paragraphs, first, settings.speechRate, settings.speechVoice)
                                }
                            },
                            enabled = chapter?.paragraphs?.isNotEmpty() == true,
                        ) {
                            if (!speech.speaking) Icon(Icons.Default.PlayArrow, contentDescription = null)
                            Text(if (speech.speaking) "Dừng đọc" else "Nghe")
                        }
                        TextButton(onClick = { chapter?.next?.let { go(it.index) } }, enabled = chapter?.next != null) { Text("Chương sau") }
                        IconButton(onClick = { showSettings = true }) {
                            Icon(Icons.Default.Settings, contentDescription = "Cài đặt đọc")
                        }
                    }
                }
            }
        }
    }

    if (showSettings) {
        ReaderSettings(
            vm = vm,
            onSpeechChanged = {
                val data = chapter
                if (speech.speaking && data != null) {
                    speech.play(data.paragraphs, speech.paragraph.coerceAtLeast(0), settings.speechRate, settings.speechVoice)
                }
            },
            openSpeechSettings = { openSpeechSettings(context) },
            onDismiss = { showSettings = false },
        )
    }
}

@Composable
private fun ChapterEnd(chapter: ChapterText, ink: Color, go: (Int) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(20.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        OutlinedButton(onClick = { chapter.previous?.let { go(it.index) } }, enabled = chapter.previous != null, modifier = Modifier.weight(1f)) {
            Text("Chương trước", color = ink)
        }
        Button(onClick = { chapter.next?.let { go(it.index) } }, enabled = chapter.next != null, modifier = Modifier.weight(1f)) {
            Text("Chương sau")
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ParagraphText(
    text: String,
    active: Boolean,
    wordStart: Int,
    wordEnd: Int,
    ink: Color,
    highlight: Color,
    fontSize: Int,
    spacing: Float,
    onClick: () -> Unit,
    onLongClick: () -> Unit,
) {
    val styled = remember(text, active, wordStart, wordEnd, highlight) {
        buildAnnotatedString {
            append(text)
            if (active && wordStart >= 0 && wordEnd > wordStart && wordStart < text.length) {
                addStyle(SpanStyle(background = highlight), wordStart, minOf(wordEnd, text.length))
            }
        }
    }
    Text(
        styled,
        modifier = Modifier
            .fillMaxWidth()
            .background(if (active && wordStart < 0) highlight.copy(alpha = 0.2f) else Color.Transparent)
            .combinedClickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null,
                onClick = onClick,
                onLongClick = onLongClick,
            )
            .padding(horizontal = 20.dp, vertical = 6.dp),
        color = ink,
        fontSize = fontSize.sp,
        lineHeight = (fontSize * spacing).sp,
    )
}

@Composable
private fun ReaderSettings(
    vm: AppViewModel,
    onSpeechChanged: () -> Unit,
    openSpeechSettings: () -> Unit,
    onDismiss: () -> Unit,
) {
    val settings = vm.settings
    val voices = vm.speech.voices()
    AlertDialog(
        onDismissRequest = onDismiss,
        confirmButton = { TextButton(onClick = onDismiss) { Text("Xong") } },
        title = { Text("Cài đặt đọc") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Cỡ chữ: ${settings.fontSize}")
                Slider(
                    value = settings.fontSize.toFloat(),
                    onValueChange = { settings.updateFontSize(it.roundToInt()) },
                    valueRange = 14f..32f,
                )
                Text("Giãn dòng: ${"%.1f".format(settings.lineSpacing)}")
                Slider(
                    value = settings.lineSpacing,
                    onValueChange = { settings.updateLineSpacing((it * 10).roundToInt() / 10f) },
                    valueRange = 1.3f..2.4f,
                )
                Text("Màu nền")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(selected = settings.paper == 0, onClick = { settings.updatePaper(0) }, label = { Text("Theo giao diện") })
                    FilterChip(selected = settings.paper == 1, onClick = { settings.updatePaper(1) }, label = { Text("Giấy vàng") })
                    FilterChip(selected = settings.paper == 2, onClick = { settings.updatePaper(2) }, label = { Text("Đen") })
                }
                Text("Tốc độ đọc: ${"%.1f".format(settings.speechRate)}x", Modifier.padding(top = 8.dp))
                Slider(
                    value = settings.speechRate,
                    onValueChange = { settings.updateSpeechRate((it * 10).roundToInt() / 10f) },
                    onValueChangeFinished = onSpeechChanged,
                    valueRange = 0.6f..2.0f,
                )
                if (voices.size > 1) {
                    Text("Giọng đọc")
                    voices.forEach { voice ->
                        Row(
                            Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(
                                selected = settings.speechVoice == voice.name,
                                onClick = {
                                    settings.updateSpeechVoice(voice.name)
                                    vm.speech.setVoice(voice.name)
                                    onSpeechChanged()
                                },
                            )
                            Text(voice.name, fontSize = 13.sp)
                        }
                    }
                }
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("Tự sang chương sau khi đọc xong", Modifier.weight(1f))
                    Switch(checked = settings.autoNext, onCheckedChange = { settings.updateAutoNext(it) })
                }
                TextButton(onClick = openSpeechSettings) { Text("Cài giọng tiếng Việt cho điện thoại") }
            }
        },
    )
}

fun openSpeechSettings(context: Context) {
    val attempts = listOf(
        Intent("com.android.settings.TTS_SETTINGS"),
        Intent(TextToSpeech.Engine.ACTION_INSTALL_TTS_DATA),
        Intent(AndroidSettings.ACTION_SETTINGS),
    )
    for (intent in attempts) {
        try {
            context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return
        } catch (e: Exception) {
            // Try the next screen: phone makers move this setting around.
        }
    }
}
