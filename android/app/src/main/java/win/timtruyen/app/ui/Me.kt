package win.timtruyen.app.ui

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import win.timtruyen.app.AppViewModel
import win.timtruyen.app.BuildConfig

/** Account (sign in, sync the shelf) and the app's own settings. */
@Composable
fun MeScreen(vm: AppViewModel) {
    val context = LocalContext.current
    val settings = vm.settings
    Column(
        Modifier.fillMaxSize().statusBarsPadding().verticalScroll(rememberScrollState()).padding(bottom = 24.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        TopRow("Cá nhân", null)
        val user = vm.user
        if (user == null) {
            LoginForm(vm)
        } else {
            Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(user.displayName?.takeIf { it.isNotBlank() } ?: user.username, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text("@${user.username}", color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (vm.syncMessage.isNotBlank()) Text(vm.syncMessage, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                val scope = rememberCoroutineScope()
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { scope.launch { vm.syncNow() } }) { Text("Đồng bộ ngay") }
                    OutlinedButton(onClick = { vm.logout() }) { Text("Đăng xuất") }
                }
            }
        }

        HorizontalDivider(Modifier.padding(vertical = 8.dp))
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Giao diện", fontWeight = FontWeight.Bold)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = settings.theme == 0, onClick = { settings.updateTheme(0) }, label = { Text("Theo điện thoại") })
                FilterChip(selected = settings.theme == 1, onClick = { settings.updateTheme(1) }, label = { Text("Sáng") })
                FilterChip(selected = settings.theme == 2, onClick = { settings.updateTheme(2) }, label = { Text("Tối") })
            }
            Text("Đọc offline", Modifier.padding(top = 8.dp), fontWeight = FontWeight.Bold)
            Text(
                "Chương bạn đã mở được giữ lại trên máy để đọc khi không có mạng. " +
                    "Muốn tải sẵn, mở trang truyện và bấm \"Tải 20 chương tiếp\".",
                fontSize = 13.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            var stats by remember { mutableStateOf("${vm.cache.count()} chương, ${"%.1f".format(vm.cache.megabytes())} MB") }
            Text("Đang lưu: $stats", fontSize = 13.sp)
            OutlinedButton(onClick = { vm.clearCache(); stats = "0 chương, 0.0 MB" }) { Text("Xoá chương đã lưu") }
            Text("Đọc thành tiếng", Modifier.padding(top = 8.dp), fontWeight = FontWeight.Bold)
            Text(
                "Mở một chương rồi bấm \"Nghe\". Điện thoại cần có giọng tiếng Việt (Google Text-to-speech).",
                fontSize = 13.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            TextButton(onClick = { openSpeechSettings(context) }) { Text("Cài giọng tiếng Việt") }
            Text("Về ứng dụng", Modifier.padding(top = 8.dp), fontWeight = FontWeight.Bold)
            Text("Tìm Truyện ${BuildConfig.VERSION_NAME} · ${BuildConfig.SITE_URL}", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            TextButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(BuildConfig.SITE_URL))) }) {
                Text("Mở trang web")
            }
        }
    }
}

@Composable
private fun LoginForm(vm: AppViewModel) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var username by rememberSaveable { mutableStateOf("") }
    var password by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Đăng nhập để tủ truyện và lịch sử đọc đi theo bạn giữa điện thoại và web.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        OutlinedTextField(
            value = username,
            onValueChange = { username = it },
            modifier = Modifier.fillMaxWidth(),
            singleLine = true,
            label = { Text("Tên tài khoản") },
        )
        OutlinedTextField(
            value = password,
            onValueChange = { password = it },
            modifier = Modifier.fillMaxWidth(),
            singleLine = true,
            label = { Text("Mật khẩu") },
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        )
        error?.let { Text(it, color = MaterialTheme.colorScheme.error, fontSize = 13.sp) }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(
                enabled = !busy && username.isNotBlank() && password.isNotEmpty(),
                onClick = {
                    busy = true
                    error = null
                    scope.launch {
                        try {
                            vm.login(username, password)
                            password = ""
                        } catch (e: Exception) {
                            error = friendly(e)
                        }
                        busy = false
                    }
                },
            ) { Text(if (busy) "Đang đăng nhập…" else "Đăng nhập") }
            TextButton(onClick = {
                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(BuildConfig.SITE_URL + "/tai-khoan")))
            }) { Text("Tạo tài khoản trên web") }
        }
    }
}
