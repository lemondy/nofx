package ai.qora.mobile

import ai.qora.mobile.ui.QoraTab
import ai.qora.mobile.ui.QoraViewModel
import ai.qora.mobile.ui.screens.ConnectionScreen
import ai.qora.mobile.ui.screens.FeedScreen
import ai.qora.mobile.ui.screens.OverviewScreen
import ai.qora.mobile.ui.screens.QuantScreen
import ai.qora.mobile.ui.screens.SettingsScreen
import ai.qora.mobile.ui.screens.TraderDetailScreen
import ai.qora.mobile.ui.screens.TradersScreen
import ai.qora.mobile.ui.theme.QoraTheme
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AccountBalanceWallet
import androidx.compose.material.icons.rounded.AutoGraph
import androidx.compose.material.icons.rounded.Forum
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.SmartToy
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument

private const val ROUTE_TRADER_DETAIL = "trader_detail/{traderId}"

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent {
            val vm: QoraViewModel = viewModel()
            val uiState by vm.uiState.collectAsStateWithLifecycle()

            QoraTheme(appearanceMode = uiState.appearanceMode) {
                QoraAppRoot(viewModel = vm)
            }
        }
    }
}

@Composable
private fun QoraAppRoot(viewModel: QoraViewModel) {
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val discoveredServers by viewModel.discoveredServers.collectAsStateWithLifecycle()
    val isScanning by viewModel.isNsdScanning.collectAsStateWithLifecycle()
    val nsdError by viewModel.nsdError.collectAsStateWithLifecycle()

    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner, viewModel) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> viewModel.onAppForeground()
                Lifecycle.Event.ON_PAUSE -> viewModel.onAppBackground()
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    if (!uiState.isAuthenticated) {
        ConnectionScreen(
            state = uiState.connection,
            discoveredServers = discoveredServers,
            isScanning = isScanning,
            nsdError = nsdError,
            onServerUrlChange = viewModel::updateServerUrlInput,
            onEmailChange = viewModel::updateEmailInput,
            onSelectServer = viewModel::selectDiscoveredServer,
            onStartScan = viewModel::startNsdScan,
            onStopScan = viewModel::stopNsdScan,
            onCheckHealth = { viewModel.checkHealth() },
            onLogin = viewModel::login,
        )
        return
    }

    val colors = QoraTheme.colors
    val navController = rememberNavController()
    val snackbarHostState = remember { SnackbarHostState() }
    val backStackEntry by navController.currentBackStackEntryAsState()
    val currentRoute = backStackEntry?.destination?.route
    val isDetailRoute = currentRoute?.startsWith("trader_detail/") == true

    LaunchedEffect(viewModel) {
        viewModel.messages.collect { message ->
            snackbarHostState.showSnackbar(message)
        }
    }

    val openTraderDetail: (String) -> Unit = { traderId ->
        val encoded = android.net.Uri.encode(traderId)
        viewModel.openTraderDetail(traderId)
        navController.navigate("trader_detail/$encoded") {
            launchSingleTop = true
        }
    }

    Scaffold(
        containerColor = colors.background,
        contentWindowInsets = WindowInsets.safeDrawing,
        snackbarHost = { SnackbarHost(hostState = snackbarHostState) },
        bottomBar = {
            if (!isDetailRoute) {
                NavigationBar(containerColor = colors.surface) {
                    QoraTab.entries.forEach { tab ->
                        val selected = currentRoute == tab.route
                        NavigationBarItem(
                            selected = selected,
                            onClick = {
                                viewModel.onTabSelected(tab)
                                navController.navigate(tab.route) {
                                    popUpTo(navController.graph.findStartDestination().id) {
                                        saveState = true
                                    }
                                    launchSingleTop = true
                                    restoreState = true
                                }
                            },
                            icon = {
                                Icon(
                                    imageVector = tab.icon(),
                                    contentDescription = tab.label,
                                )
                            },
                            label = { Text(tab.label) },
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = colors.gold,
                                selectedTextColor = colors.gold,
                                indicatorColor = colors.goldContainer,
                                unselectedIconColor = colors.textTertiary,
                                unselectedTextColor = colors.textTertiary,
                            ),
                        )
                    }
                }
            }
        },
    ) { innerPadding ->
        Box(modifier = Modifier.fillMaxSize()) {
            NavHost(
                navController = navController,
                startDestination = QoraTab.OVERVIEW.route,
                modifier = Modifier.fillMaxSize(),
            ) {
                composable(QoraTab.OVERVIEW.route) {
                    Box(modifier = Modifier.padding(innerPadding)) {
                        OverviewScreen(
                            state = uiState.overview,
                            onDaysChange = viewModel::setOverviewDays,
                            onIncludePaperChange = viewModel::setOverviewIncludePaper,
                            onRefresh = { viewModel.refreshOverview(userInitiated = true) },
                            onOpenTrader = openTraderDetail,
                        )
                    }
                }

                composable(QoraTab.TRADERS.route) {
                    Box(modifier = Modifier.padding(innerPadding)) {
                        TradersScreen(
                            state = uiState.traders,
                            isActionInProgress = uiState.isActionInProgress,
                            onSearchChange = viewModel::setTradersSearch,
                            onFilterChange = viewModel::setTradersFilter,
                            onRefresh = { viewModel.refreshTraders(userInitiated = true) },
                            onOpenTrader = openTraderDetail,
                            onStartTrader = viewModel::startTrader,
                            onStopTrader = viewModel::stopTrader,
                        )
                    }
                }

                composable(QoraTab.FEED.route) {
                    Box(modifier = Modifier.padding(innerPadding)) {
                        FeedScreen(
                            state = uiState.feed,
                            traders = uiState.traders.items,
                            onModeChange = viewModel::setFeedMode,
                            onSelectTrader = viewModel::setFeedTraderFilter,
                            onSelectPushKind = viewModel::setFeedPushKind,
                            onRefresh = { viewModel.refreshFeed(userInitiated = true) },
                            onOpenTrader = openTraderDetail,
                        )
                    }
                }

                composable(QoraTab.QUANT.route) {
                    Box(modifier = Modifier.padding(innerPadding)) {
                        QuantScreen(
                            state = uiState.quant,
                            onRefresh = { viewModel.refreshQuant(userInitiated = true) },
                        )
                    }
                }

                composable(QoraTab.SETTINGS.route) {
                    Box(modifier = Modifier.padding(innerPadding)) {
                        SettingsScreen(
                            state = uiState,
                            discoveredServers = discoveredServers,
                            isScanning = isScanning,
                            onStartScan = viewModel::startNsdScan,
                            onStopScan = viewModel::stopNsdScan,
                            onRefreshIntervalChange = viewModel::setRefreshInterval,
                            onAppearanceModeChange = viewModel::setAppearanceMode,
                            onSwitchServer = { server -> viewModel.logout(prefillServerUrl = server.url) },
                            onLogout = { viewModel.logout() },
                        )
                    }
                }

                composable(
                    route = ROUTE_TRADER_DETAIL,
                    arguments = listOf(navArgument("traderId") { type = NavType.StringType }),
                ) { entry ->
                    val rawId = entry.arguments?.getString("traderId").orEmpty()
                    val traderId = android.net.Uri.decode(rawId)

                    DisposableEffect(traderId) {
                        if (uiState.traderDetail.traderId != traderId) {
                            viewModel.openTraderDetail(traderId)
                        }
                        onDispose {
                            viewModel.closeTraderDetail()
                        }
                    }

                    TraderDetailScreen(
                        state = uiState.traderDetail,
                        isActionInProgress = uiState.isActionInProgress,
                        onBack = { navController.popBackStack() },
                        onRefresh = { viewModel.refreshTraderDetail(traderId, userInitiated = true) },
                        onStartTrader = viewModel::startTrader,
                        onStopTrader = viewModel::stopTrader,
                        onClosePosition = viewModel::closePosition,
                    )
                }
            }
        }
    }
}

private fun QoraTab.icon(): ImageVector = when (this) {
    QoraTab.OVERVIEW -> Icons.Rounded.AccountBalanceWallet
    QoraTab.TRADERS -> Icons.Rounded.SmartToy
    QoraTab.FEED -> Icons.Rounded.Forum
    QoraTab.QUANT -> Icons.Rounded.AutoGraph
    QoraTab.SETTINGS -> Icons.Rounded.Settings
}
