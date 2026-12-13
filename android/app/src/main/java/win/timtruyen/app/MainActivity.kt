package win.timtruyen.app

import android.graphics.Color as AndroidColor
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import win.timtruyen.app.ui.BrowseScreen
import win.timtruyen.app.ui.HomeScreen
import win.timtruyen.app.ui.MeScreen
import win.timtruyen.app.ui.NovelScreen
import win.timtruyen.app.ui.ReaderScreen
import win.timtruyen.app.ui.ShelfScreen
import win.timtruyen.app.ui.TimTruyenTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            val vm: AppViewModel = viewModel()
            val dark = when (vm.settings.theme) {
                1 -> false
                2 -> true
                else -> isSystemInDarkTheme()
            }
            // The bar icons follow the app's own theme, which may differ from the phone's.
            DisposableEffect(dark) {
                enableEdgeToEdge(
                    statusBarStyle = if (dark) SystemBarStyle.dark(AndroidColor.TRANSPARENT)
                    else SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT),
                    navigationBarStyle = if (dark) SystemBarStyle.dark(AndroidColor.TRANSPARENT)
                    else SystemBarStyle.light(AndroidColor.TRANSPARENT, AndroidColor.TRANSPARENT),
                )
                onDispose {}
            }
            TimTruyenTheme(vm.settings.theme) { AppRoot(vm) }
        }
    }
}

private data class Tab(val route: String, val label: String, val icon: ImageVector)

private val Tabs = listOf(
    Tab("home", "Trang chủ", Icons.Default.Home),
    Tab("browse", "Khám phá", Icons.Default.Search),
    Tab("shelf", "Tủ truyện", Icons.Default.Favorite),
    Tab("me", "Cá nhân", Icons.Default.Person),
)

@Composable
private fun AppRoot(vm: AppViewModel) {
    val nav = rememberNavController()
    val entry by nav.currentBackStackEntryAsState()
    val route = entry?.destination?.route.orEmpty()
    val showBar = Tabs.any { route == it.route || route.startsWith(it.route + "?") }

    Scaffold(
        contentWindowInsets = WindowInsets(0, 0, 0, 0),
        containerColor = androidx.compose.material3.MaterialTheme.colorScheme.background,
        bottomBar = {
            if (showBar) {
                NavigationBar {
                    Tabs.forEach { tab ->
                        NavigationBarItem(
                            selected = route == tab.route || route.startsWith(tab.route + "?"),
                            onClick = { goTab(nav, tab.route) },
                            icon = { Icon(tab.icon, contentDescription = tab.label) },
                            label = { Text(tab.label) },
                        )
                    }
                }
            }
        },
    ) { padding ->
        NavHost(nav, startDestination = "home", modifier = Modifier.fillMaxSize().padding(bottom = padding.calculateBottomPadding())) {
            composable("home") {
                HomeScreen(
                    vm,
                    openNovel = { nav.navigate("novel/$it") },
                    read = { id, index -> nav.navigate("reader/$id/$index") },
                    openGenre = { nav.navigate("browse?genre=$it") },
                )
            }
            composable(
                "browse?genre={genre}",
                arguments = listOf(navArgument("genre") { type = NavType.StringType; defaultValue = "" }),
            ) { backStack ->
                BrowseScreen(vm, backStack.arguments?.getString("genre").orEmpty()) { nav.navigate("novel/$it") }
            }
            composable("shelf") {
                ShelfScreen(
                    vm,
                    openNovel = { nav.navigate("novel/$it") },
                    read = { id, index -> nav.navigate("reader/$id/$index") },
                )
            }
            composable("me") { MeScreen(vm) }
            composable("novel/{id}", arguments = listOf(navArgument("id") { type = NavType.IntType })) { backStack ->
                val id = backStack.arguments?.getInt("id") ?: 0
                NovelScreen(vm, id, back = { nav.popBackStack() }, read = { novel, index -> nav.navigate("reader/$novel/$index") })
            }
            composable(
                "reader/{id}/{index}",
                arguments = listOf(
                    navArgument("id") { type = NavType.IntType },
                    navArgument("index") { type = NavType.IntType },
                ),
            ) { backStack ->
                val id = backStack.arguments?.getInt("id") ?: 0
                val index = backStack.arguments?.getInt("index") ?: 1
                ReaderScreen(vm, id, index, back = { nav.popBackStack() })
            }
        }
    }
}

private fun goTab(nav: NavHostController, route: String) {
    nav.navigate(route) {
        popUpTo(nav.graph.findStartDestination().id) { saveState = true }
        launchSingleTop = true
        restoreState = true
    }
}
