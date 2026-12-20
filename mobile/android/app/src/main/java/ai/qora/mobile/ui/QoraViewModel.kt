package ai.qora.mobile.ui

import ai.qora.mobile.data.model.AccountInfo
import ai.qora.mobile.data.model.CodeReviewsResponse
import ai.qora.mobile.data.model.DecisionRecord
import ai.qora.mobile.data.model.EquityPoint
import ai.qora.mobile.data.model.FactorMiningOverview
import ai.qora.mobile.data.model.FundsOverview
import ai.qora.mobile.data.model.HealthResponse
import ai.qora.mobile.data.model.OpenPosition
import ai.qora.mobile.data.model.PositionHistoryResponse
import ai.qora.mobile.data.model.PromotionLifecycleResponse
import ai.qora.mobile.data.model.QoraApiException
import ai.qora.mobile.data.model.RiskStatus
import ai.qora.mobile.data.model.TelegramPushItem
import ai.qora.mobile.data.model.TraderSummary
import ai.qora.mobile.data.network.DiscoveredServer
import ai.qora.mobile.data.network.QoraApiClient
import ai.qora.mobile.data.network.QoraNsdDiscovery
import ai.qora.mobile.data.storage.AppearanceMode
import ai.qora.mobile.data.storage.SecureTokenStore
import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

enum class QoraTab(val route: String, val label: String) {
    OVERVIEW("overview", "总览"),
    TRADERS("traders", "交易员"),
    FEED("feed", "动态"),
    QUANT("quant", "量化"),
    SETTINGS("settings", "设置"),
}

data class ConnectionUiState(
    val serverUrlInput: String = "",
    val emailInput: String = "",
    val health: HealthResponse? = null,
    val isCheckingHealth: Boolean = false,
    val isLoggingIn: Boolean = false,
    val error: String? = null,
    val healthError: String? = null,
)

data class OverviewUiState(
    val days: Int = 90,
    val includePaper: Boolean = false,
    val data: FundsOverview? = null,
    val isLoading: Boolean = false,
    val isRefreshing: Boolean = false,
    val error: String? = null,
)

data class TradersUiState(
    val items: List<TraderSummary> = emptyList(),
    val accounts: Map<String, AccountInfo> = emptyMap(),
    val staleTraderIds: Set<String> = emptySet(),
    val searchQuery: String = "",
    val filter: TraderFilter = TraderFilter.ALL,
    val isLoading: Boolean = false,
    val isRefreshing: Boolean = false,
    val error: String? = null,
)

enum class TraderFilter(val label: String) {
    ALL("全部"),
    RUNNING("运行中"),
    STOPPED("已停止"),
}

data class TraderDetailUiState(
    val traderId: String? = null,
    val summary: TraderSummary? = null,
    val account: AccountInfo? = null,
    val positions: List<OpenPosition> = emptyList(),
    val history: PositionHistoryResponse? = null,
    val riskStatus: RiskStatus? = null,
    val equityHistory: List<EquityPoint> = emptyList(),
    val isStale: Boolean = false,
    val cachedAt: String? = null,
    val isLoading: Boolean = false,
    val isRefreshing: Boolean = false,
    val error: String? = null,
)

data class DecisionFeedEntry(
    val traderId: String,
    val traderName: String,
    val record: DecisionRecord,
)

enum class FeedMode(val label: String) {
    DECISIONS("AI 决策"),
    PUSH("消息推送"),
}

data class FeedUiState(
    val mode: FeedMode = FeedMode.DECISIONS,
    val selectedTraderId: String? = null,
    val decisions: List<DecisionFeedEntry> = emptyList(),
    val selectedPushKind: String = "",
    val pushItems: List<TelegramPushItem> = emptyList(),
    val availablePushKinds: List<String> = listOf("trade", "alert", "news", "daily"),
    val isLoading: Boolean = false,
    val isRefreshing: Boolean = false,
    val error: String? = null,
)

data class QuantUiState(
    val factorMining: FactorMiningOverview? = null,
    val promotionLifecycle: PromotionLifecycleResponse? = null,
    val codeReviews: CodeReviewsResponse? = null,
    val isLoading: Boolean = false,
    val isRefreshing: Boolean = false,
    val error: String? = null,
)

data class QoraUiState(
    val isAuthenticated: Boolean = false,
    val serverUrl: String = "",
    val userEmail: String = "",
    val refreshIntervalSeconds: Int = SecureTokenStore.DEFAULT_REFRESH_SECONDS,
    val appearanceMode: AppearanceMode = AppearanceMode.DARK,
    val activeTab: QoraTab = QoraTab.OVERVIEW,
    val isActionInProgress: Boolean = false,
    val connection: ConnectionUiState = ConnectionUiState(),
    val overview: OverviewUiState = OverviewUiState(),
    val traders: TradersUiState = TradersUiState(),
    val traderDetail: TraderDetailUiState = TraderDetailUiState(),
    val feed: FeedUiState = FeedUiState(),
    val quant: QuantUiState = QuantUiState(),
)

class QoraViewModel(application: Application) : AndroidViewModel(application) {
    private val tokenStore = SecureTokenStore(application)
    private val nsdDiscovery = QoraNsdDiscovery(application)
    private val apiClient = QoraApiClient(
        onUnauthorized = {
            viewModelScope.launch {
                handleSessionExpired()
            }
        },
    )

    val discoveredServers: StateFlow<List<DiscoveredServer>> = nsdDiscovery.servers
    val isNsdScanning: StateFlow<Boolean> = nsdDiscovery.isScanning
    val nsdError: StateFlow<String?> = nsdDiscovery.errorMessage

    private val _messages = MutableSharedFlow<String>(extraBufferCapacity = 8)
    val messages: SharedFlow<String> = _messages.asSharedFlow()

    private val _uiState = MutableStateFlow(QoraUiState())
    val uiState: StateFlow<QoraUiState> = _uiState.asStateFlow()

    private var refreshJob: Job? = null
    private var isForeground: Boolean = true
    private var activeDetailTraderId: String? = null

    init {
        val savedUrl = tokenStore.serverUrl
        val savedToken = tokenStore.jwtToken
        val savedEmail = tokenStore.userEmail
        val savedRefresh = tokenStore.refreshIntervalSeconds
        val savedTheme = tokenStore.appearanceMode
        val hasSession = savedUrl.isNotBlank() && !savedToken.isNullOrBlank()

        if (hasSession) {
            apiClient.configure(savedUrl, savedToken)
        }

        _uiState.value = QoraUiState(
            isAuthenticated = hasSession,
            serverUrl = savedUrl,
            userEmail = savedEmail,
            refreshIntervalSeconds = savedRefresh,
            appearanceMode = savedTheme,
            connection = ConnectionUiState(
                serverUrlInput = savedUrl,
                emailInput = savedEmail,
            ),
        )

        if (hasSession) {
            loadInitialDashboard()
            startAutoRefreshLoop()
        } else {
            startNsdScan()
        }
    }

    fun onAppForeground() {
        isForeground = true
        if (_uiState.value.isAuthenticated) {
            startAutoRefreshLoop()
            refreshCurrentScreen(silent = true)
        }
    }

    fun onAppBackground() {
        isForeground = false
        refreshJob?.cancel()
        refreshJob = null
        nsdDiscovery.stopDiscovery()
    }

    fun onTabSelected(tab: QoraTab) {
        _uiState.update { it.copy(activeTab = tab) }
        if (!_uiState.value.isAuthenticated) return
        when (tab) {
            QoraTab.OVERVIEW -> if (_uiState.value.overview.data == null) refreshOverview(userInitiated = false)
            QoraTab.TRADERS -> if (_uiState.value.traders.items.isEmpty()) refreshTraders(userInitiated = false)
            QoraTab.FEED -> if (_uiState.value.feed.decisions.isEmpty() && _uiState.value.feed.pushItems.isEmpty()) {
                refreshFeed(userInitiated = false)
            }
            QoraTab.QUANT -> if (_uiState.value.quant.factorMining == null && _uiState.value.quant.codeReviews == null) {
                refreshQuant(userInitiated = false)
            }
            QoraTab.SETTINGS -> Unit
        }
    }

    fun startNsdScan() {
        nsdDiscovery.startDiscovery()
    }

    fun stopNsdScan() {
        nsdDiscovery.stopDiscovery()
    }

    fun updateServerUrlInput(url: String) {
        _uiState.update {
            it.copy(
                connection = it.connection.copy(
                    serverUrlInput = url,
                    health = null,
                    healthError = null,
                    error = null,
                ),
            )
        }
    }

    fun updateEmailInput(email: String) {
        _uiState.update {
            it.copy(
                connection = it.connection.copy(
                    emailInput = email,
                    error = null,
                ),
            )
        }
    }

    fun selectDiscoveredServer(server: DiscoveredServer) {
        updateServerUrlInput(server.url)
        checkHealth(server.url)
    }

    fun checkHealth(urlOverride: String? = null) {
        val rawUrl = (urlOverride ?: _uiState.value.connection.serverUrlInput).trim()
        if (rawUrl.isBlank()) {
            _uiState.update {
                it.copy(connection = it.connection.copy(healthError = "请输入服务器地址"))
            }
            return
        }
        val normalized = QoraApiClient.normalizeBaseUrl(rawUrl)
        viewModelScope.launch {
            _uiState.update {
                it.copy(
                    connection = it.connection.copy(
                        serverUrlInput = normalized,
                        isCheckingHealth = true,
                        healthError = null,
                        error = null,
                    ),
                )
            }
            runCatching { apiClient.health(normalized) }
                .onSuccess { res ->
                    _uiState.update {
                        it.copy(
                            connection = it.connection.copy(
                                isCheckingHealth = false,
                                health = res.data,
                                healthError = null,
                            ),
                        )
                    }
                }
                .onFailure { err ->
                    _uiState.update {
                        it.copy(
                            connection = it.connection.copy(
                                isCheckingHealth = false,
                                health = null,
                                healthError = err.toReadableMessage(),
                            ),
                        )
                    }
                }
        }
    }

    fun login(password: String) {
        val rawUrl = _uiState.value.connection.serverUrlInput.trim()
        val email = _uiState.value.connection.emailInput.trim()
        if (rawUrl.isBlank() || email.isBlank() || password.isBlank()) {
            _uiState.update {
                it.copy(connection = it.connection.copy(error = "请填写服务器地址、邮箱和密码"))
            }
            return
        }
        val normalizedUrl = QoraApiClient.normalizeBaseUrl(rawUrl)
        viewModelScope.launch {
            _uiState.update {
                it.copy(
                    connection = it.connection.copy(
                        serverUrlInput = normalizedUrl,
                        isLoggingIn = true,
                        error = null,
                    ),
                )
            }
            runCatching { apiClient.login(normalizedUrl, email, password) }
                .onSuccess { res ->
                    val token = res.data.token
                    if (token.isBlank()) {
                        _uiState.update {
                            it.copy(
                                connection = it.connection.copy(
                                    isLoggingIn = false,
                                    error = "服务器未返回有效的登录凭证",
                                ),
                            )
                        }
                        return@onSuccess
                    }
                    tokenStore.serverUrl = normalizedUrl
                    tokenStore.jwtToken = token
                    tokenStore.userEmail = res.data.email.ifBlank { email }
                    apiClient.configure(normalizedUrl, token)
                    nsdDiscovery.stopDiscovery()

                    _uiState.update {
                        it.copy(
                            isAuthenticated = true,
                            serverUrl = normalizedUrl,
                            userEmail = res.data.email.ifBlank { email },
                            activeTab = QoraTab.OVERVIEW,
                            connection = it.connection.copy(
                                serverUrlInput = normalizedUrl,
                                emailInput = res.data.email.ifBlank { email },
                                isLoggingIn = false,
                                error = null,
                            ),
                            overview = OverviewUiState(days = it.overview.days, includePaper = it.overview.includePaper),
                            traders = TradersUiState(),
                            traderDetail = TraderDetailUiState(),
                            feed = FeedUiState(),
                            quant = QuantUiState(),
                        )
                    }
                    loadInitialDashboard()
                    startAutoRefreshLoop()
                }
                .onFailure { err ->
                    _uiState.update {
                        it.copy(
                            connection = it.connection.copy(
                                isLoggingIn = false,
                                error = err.toReadableMessage(),
                            ),
                        )
                    }
                }
        }
    }

    fun logout(prefillServerUrl: String? = null) {
        refreshJob?.cancel()
        refreshJob = null
        activeDetailTraderId = null
        tokenStore.clearSession()
        apiClient.updateToken(null)
        _uiState.update {
            it.copy(
                isAuthenticated = false,
                connection = ConnectionUiState(
                    serverUrlInput = prefillServerUrl?.takeIf { url -> url.isNotBlank() } ?: it.serverUrl,
                    emailInput = it.userEmail,
                ),
                overview = OverviewUiState(),
                traders = TradersUiState(),
                traderDetail = TraderDetailUiState(),
                feed = FeedUiState(),
                quant = QuantUiState(),
            )
        }
        startNsdScan()
    }

    private fun handleSessionExpired() {
        if (!_uiState.value.isAuthenticated) return
        logout()
        _uiState.update {
            it.copy(
                connection = it.connection.copy(
                    error = "登录已过期，请重新登录",
                ),
            )
        }
    }

    fun setRefreshInterval(seconds: Int) {
        tokenStore.refreshIntervalSeconds = seconds
        _uiState.update { it.copy(refreshIntervalSeconds = seconds) }
        startAutoRefreshLoop()
    }

    fun setAppearanceMode(mode: AppearanceMode) {
        tokenStore.appearanceMode = mode
        _uiState.update { it.copy(appearanceMode = mode) }
    }

    fun setOverviewDays(days: Int) {
        _uiState.update { it.copy(overview = it.overview.copy(days = days)) }
        refreshOverview(userInitiated = false)
    }

    fun setOverviewIncludePaper(includePaper: Boolean) {
        _uiState.update { it.copy(overview = it.overview.copy(includePaper = includePaper)) }
        refreshOverview(userInitiated = false)
    }

    fun setTradersSearch(query: String) {
        _uiState.update { it.copy(traders = it.traders.copy(searchQuery = query)) }
    }

    fun setTradersFilter(filter: TraderFilter) {
        _uiState.update { it.copy(traders = it.traders.copy(filter = filter)) }
    }

    fun setFeedMode(mode: FeedMode) {
        _uiState.update { it.copy(feed = it.feed.copy(mode = mode)) }
        refreshFeed(userInitiated = false)
    }

    fun setFeedTraderFilter(traderId: String?) {
        _uiState.update { it.copy(feed = it.feed.copy(selectedTraderId = traderId)) }
        refreshFeed(userInitiated = false)
    }

    fun setFeedPushKind(kind: String) {
        _uiState.update { it.copy(feed = it.feed.copy(selectedPushKind = kind)) }
        refreshFeed(userInitiated = false)
    }

    private fun loadInitialDashboard() {
        refreshOverview(userInitiated = false)
        refreshTraders(userInitiated = false)
    }

    private fun startAutoRefreshLoop() {
        refreshJob?.cancel()
        val intervalSec = _uiState.value.refreshIntervalSeconds
        if (intervalSec <= 0 || !_uiState.value.isAuthenticated || !isForeground) {
            return
        }
        refreshJob = viewModelScope.launch {
            while (isActive) {
                delay(intervalSec * 1000L)
                if (!_uiState.value.isAuthenticated || !isForeground) continue
                refreshCurrentScreen(silent = true)
            }
        }
    }

    private fun refreshCurrentScreen(silent: Boolean) {
        val detailId = activeDetailTraderId
        if (!detailId.isNullOrBlank()) {
            refreshTraderDetail(detailId, userInitiated = false, silent = silent)
            return
        }
        when (_uiState.value.activeTab) {
            QoraTab.OVERVIEW -> refreshOverview(userInitiated = false, silent = silent)
            QoraTab.TRADERS -> refreshTraders(userInitiated = false, silent = silent)
            QoraTab.FEED -> refreshFeed(userInitiated = false, silent = silent)
            QoraTab.QUANT -> refreshQuant(userInitiated = false, silent = silent)
            QoraTab.SETTINGS -> Unit
        }
    }

    fun refreshOverview(userInitiated: Boolean = true, silent: Boolean = false) {
        val current = _uiState.value.overview
        viewModelScope.launch {
            if (!silent) {
                _uiState.update {
                    it.copy(
                        overview = it.overview.copy(
                            isLoading = !userInitiated && it.overview.data == null,
                            isRefreshing = userInitiated,
                            error = null,
                        ),
                    )
                }
            }
            runCatching {
                apiClient.getFundsOverview(days = current.days, includePaper = current.includePaper)
            }.onSuccess { res ->
                _uiState.update {
                    it.copy(
                        overview = it.overview.copy(
                            data = res.data,
                            isLoading = false,
                            isRefreshing = false,
                            error = null,
                        ),
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        overview = it.overview.copy(
                            isLoading = false,
                            isRefreshing = false,
                            error = err.toReadableMessage(),
                        ),
                    )
                }
            }
        }
    }

    fun refreshTraders(userInitiated: Boolean = true, silent: Boolean = false) {
        viewModelScope.launch {
            if (!silent) {
                _uiState.update {
                    it.copy(
                        traders = it.traders.copy(
                            isLoading = !userInitiated && it.traders.items.isEmpty(),
                            isRefreshing = userInitiated,
                            error = null,
                        ),
                    )
                }
            }
            runCatching {
                val list = apiClient.getMyTraders().data
                val accountResults = coroutineScope {
                    list.map { summary ->
                        async {
                            summary.traderId to runCatching { apiClient.getAccount(summary.traderId) }.getOrNull()
                        }
                    }.awaitAll()
                }
                val accountsMap = mutableMapOf<String, AccountInfo>()
                val staleIds = mutableSetOf<String>()
                accountResults.forEach { (id, res) ->
                    if (res != null) {
                        accountsMap[id] = res.data
                        if (res.isStale) staleIds.add(id)
                    }
                }
                Triple(list, accountsMap.toMap(), staleIds.toSet())
            }.onSuccess { (list, accountsMap, staleIds) ->
                _uiState.update {
                    it.copy(
                        traders = it.traders.copy(
                            items = list,
                            accounts = accountsMap,
                            staleTraderIds = staleIds,
                            isLoading = false,
                            isRefreshing = false,
                            error = null,
                        ),
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        traders = it.traders.copy(
                            isLoading = false,
                            isRefreshing = false,
                            error = err.toReadableMessage(),
                        ),
                    )
                }
            }
        }
    }

    fun openTraderDetail(traderId: String) {
        activeDetailTraderId = traderId
        val summary = _uiState.value.traders.items.firstOrNull { it.traderId == traderId }
        val cachedAccount = _uiState.value.traders.accounts[traderId]
        _uiState.update {
            it.copy(
                traderDetail = TraderDetailUiState(
                    traderId = traderId,
                    summary = summary,
                    account = cachedAccount,
                    isLoading = true,
                ),
            )
        }
        refreshTraderDetail(traderId, userInitiated = false)
    }

    fun closeTraderDetail() {
        activeDetailTraderId = null
    }

    fun refreshTraderDetail(
        traderId: String,
        userInitiated: Boolean = true,
        silent: Boolean = false,
    ) {
        viewModelScope.launch {
            if (!silent) {
                _uiState.update {
                    it.copy(
                        traderDetail = it.traderDetail.copy(
                            traderId = traderId,
                            isLoading = !userInitiated && it.traderDetail.account == null,
                            isRefreshing = userInitiated,
                            error = null,
                        ),
                    )
                }
            }
            val result = runCatching {
                coroutineScope {
                    val tradersDef = async { runCatching { apiClient.getMyTraders().data }.getOrNull() }
                    val accountDef = async { runCatching { apiClient.getAccount(traderId) } }
                    val positionsDef = async { runCatching { apiClient.getPositions(traderId) } }
                    val riskDef = async { runCatching { apiClient.getRiskStatus(traderId) } }
                    val historyDef = async { runCatching { apiClient.getPositionHistory(traderId, limit = 50) } }
                    val equityDef = async { runCatching { apiClient.getEquityHistory(traderId) } }

                    DetailBundle(
                        traders = tradersDef.await(),
                        account = accountDef.await(),
                        positions = positionsDef.await(),
                        risk = riskDef.await(),
                        history = historyDef.await(),
                        equity = equityDef.await(),
                    )
                }
            }

            result.onSuccess { bundle ->
                val accountRes = bundle.account.getOrNull()
                val positionsRes = bundle.positions.getOrNull()
                val riskRes = bundle.risk.getOrNull()
                val historyRes = bundle.history.getOrNull()
                val equityRes = bundle.equity.getOrNull()

                val firstError = listOfNotNull(
                    bundle.account.exceptionOrNull(),
                    bundle.positions.exceptionOrNull(),
                    bundle.risk.exceptionOrNull(),
                    bundle.history.exceptionOrNull(),
                    bundle.equity.exceptionOrNull(),
                ).firstOrNull()?.toReadableMessage()

                val stale = listOfNotNull(accountRes, positionsRes, riskRes).any { it.isStale }
                val cachedAt = listOfNotNull(accountRes?.cachedAt, positionsRes?.cachedAt, riskRes?.cachedAt)
                    .firstOrNull()

                _uiState.update { state ->
                    val updatedList = bundle.traders ?: state.traders.items
                    val summary = updatedList.firstOrNull { it.traderId == traderId }
                        ?: state.traderDetail.summary
                    state.copy(
                        traders = if (bundle.traders != null) {
                            state.traders.copy(
                                items = bundle.traders,
                                accounts = if (accountRes != null) {
                                    state.traders.accounts + (traderId to accountRes.data)
                                } else {
                                    state.traders.accounts
                                },
                            )
                        } else {
                            state.traders
                        },
                        traderDetail = state.traderDetail.copy(
                            traderId = traderId,
                            summary = summary,
                            account = accountRes?.data ?: state.traderDetail.account,
                            positions = positionsRes?.data ?: state.traderDetail.positions,
                            history = historyRes?.data ?: state.traderDetail.history,
                            riskStatus = riskRes?.data ?: state.traderDetail.riskStatus,
                            equityHistory = equityRes?.data ?: state.traderDetail.equityHistory,
                            isStale = stale,
                            cachedAt = cachedAt,
                            isLoading = false,
                            isRefreshing = false,
                            error = firstError,
                        ),
                    )
                }
            }.onFailure { err ->
                _uiState.update {
                    it.copy(
                        traderDetail = it.traderDetail.copy(
                            isLoading = false,
                            isRefreshing = false,
                            error = err.toReadableMessage(),
                        ),
                    )
                }
            }
        }
    }

    fun refreshFeed(userInitiated: Boolean = true, silent: Boolean = false) {
        val currentFeed = _uiState.value.feed
        viewModelScope.launch {
            if (!silent) {
                _uiState.update {
                    it.copy(
                        feed = it.feed.copy(
                            isLoading = !userInitiated &&
                                it.feed.decisions.isEmpty() &&
                                it.feed.pushItems.isEmpty(),
                            isRefreshing = userInitiated,
                            error = null,
                        ),
                    )
                }
            }
            if (currentFeed.mode == FeedMode.DECISIONS) {
                runCatching {
                    val traders = _uiState.value.traders.items.ifEmpty {
                        apiClient.getMyTraders().data
                    }
                    val targetTraders = currentFeed.selectedTraderId?.let { id ->
                        traders.filter { it.traderId == id }
                    } ?: traders.take(8)
                    val fetched = coroutineScope {
                        targetTraders.map { summary ->
                            async {
                                val records = runCatching {
                                    apiClient.getLatestDecisions(summary.traderId, limit = 20).data
                                }.getOrDefault(emptyList())
                                records.map { rec ->
                                    DecisionFeedEntry(
                                        traderId = summary.traderId,
                                        traderName = summary.traderName.ifBlank { summary.traderId },
                                        record = rec,
                                    )
                                }
                            }
                        }.awaitAll().flatten()
                    }.sortedByDescending { it.record.timestamp }
                    traders to fetched
                }.onSuccess { (traders, entries) ->
                    _uiState.update {
                        it.copy(
                            traders = if (it.traders.items.isEmpty()) it.traders.copy(items = traders) else it.traders,
                            feed = it.feed.copy(
                                decisions = entries,
                                isLoading = false,
                                isRefreshing = false,
                                error = null,
                            ),
                        )
                    }
                }.onFailure { err ->
                    _uiState.update {
                        it.copy(
                            feed = it.feed.copy(
                                isLoading = false,
                                isRefreshing = false,
                                error = err.toReadableMessage(),
                            ),
                        )
                    }
                }
            } else {
                runCatching {
                    apiClient.getTelegramHistory(
                        days = 7,
                        limit = 100,
                        kind = currentFeed.selectedPushKind,
                    ).data
                }.onSuccess { resp ->
                    val discoveredKinds = (
                        listOf("trade", "alert", "news", "daily") +
                            resp.items.map { it.kind }.filter { it.isNotBlank() }
                        ).distinct()
                    _uiState.update {
                        it.copy(
                            feed = it.feed.copy(
                                pushItems = resp.items,
                                availablePushKinds = if (currentFeed.selectedPushKind.isBlank()) {
                                    discoveredKinds
                                } else {
                                    it.feed.availablePushKinds
                                },
                                isLoading = false,
                                isRefreshing = false,
                                error = null,
                            ),
                        )
                    }
                }.onFailure { err ->
                    _uiState.update {
                        it.copy(
                            feed = it.feed.copy(
                                isLoading = false,
                                isRefreshing = false,
                                error = err.toReadableMessage(),
                            ),
                        )
                    }
                }
            }
        }
    }

    fun refreshQuant(userInitiated: Boolean = true, silent: Boolean = false) {
        viewModelScope.launch {
            if (!silent) {
                _uiState.update {
                    it.copy(
                        quant = it.quant.copy(
                            isLoading = !userInitiated &&
                                it.quant.factorMining == null &&
                                it.quant.promotionLifecycle == null &&
                                it.quant.codeReviews == null,
                            isRefreshing = userInitiated,
                            error = null,
                        ),
                    )
                }
            }
            val bundle = coroutineScope {
                val fmDef = async { runCatching { apiClient.getFactorMiningOverview().data } }
                val promoDef = async { runCatching { apiClient.getPromotionLifecycle().data } }
                val reviewsDef = async { runCatching { apiClient.getCodeReviews().data } }
                Triple(fmDef.await(), promoDef.await(), reviewsDef.await())
            }
            val firstError = listOfNotNull(
                bundle.first.exceptionOrNull(),
                bundle.second.exceptionOrNull(),
                bundle.third.exceptionOrNull(),
            ).firstOrNull()?.toReadableMessage()

            _uiState.update {
                it.copy(
                    quant = it.quant.copy(
                        factorMining = bundle.first.getOrNull() ?: it.quant.factorMining,
                        promotionLifecycle = bundle.second.getOrNull() ?: it.quant.promotionLifecycle,
                        codeReviews = bundle.third.getOrNull() ?: it.quant.codeReviews,
                        isLoading = false,
                        isRefreshing = false,
                        error = firstError,
                    ),
                )
            }
        }
    }

    fun startTrader(traderId: String) {
        if (_uiState.value.isActionInProgress) return
        viewModelScope.launch {
            _uiState.update { it.copy(isActionInProgress = true) }
            runCatching { apiClient.startTrader(traderId) }
                .onSuccess { res ->
                    _messages.tryEmit(res.data.message.ifBlank { "交易员已启动" })
                    refreshTraders(userInitiated = false)
                    if (activeDetailTraderId == traderId) {
                        refreshTraderDetail(traderId, userInitiated = false)
                    }
                }
                .onFailure { err ->
                    _messages.tryEmit("启动失败：${err.toReadableMessage()}")
                }
            _uiState.update { it.copy(isActionInProgress = false) }
        }
    }

    fun stopTrader(traderId: String) {
        if (_uiState.value.isActionInProgress) return
        viewModelScope.launch {
            _uiState.update { it.copy(isActionInProgress = true) }
            runCatching { apiClient.stopTrader(traderId) }
                .onSuccess { res ->
                    _messages.tryEmit(res.data.message.ifBlank { "交易员已停止" })
                    refreshTraders(userInitiated = false)
                    if (activeDetailTraderId == traderId) {
                        refreshTraderDetail(traderId, userInitiated = false)
                    }
                }
                .onFailure { err ->
                    _messages.tryEmit("停止失败：${err.toReadableMessage()}")
                }
            _uiState.update { it.copy(isActionInProgress = false) }
        }
    }

    fun closePosition(traderId: String, symbol: String, side: String) {
        if (_uiState.value.isActionInProgress) return
        viewModelScope.launch {
            _uiState.update { it.copy(isActionInProgress = true) }
            runCatching { apiClient.closePosition(traderId, symbol, side) }
                .onSuccess { res ->
                    _messages.tryEmit(res.data.message.ifBlank { "已提交平仓：$symbol $side" })
                    refreshTraderDetail(traderId, userInitiated = false)
                }
                .onFailure { err ->
                    _messages.tryEmit("平仓失败：${err.toReadableMessage()}")
                }
            _uiState.update { it.copy(isActionInProgress = false) }
        }
    }

    override fun onCleared() {
        refreshJob?.cancel()
        nsdDiscovery.release()
        super.onCleared()
    }

    private data class DetailBundle(
        val traders: List<TraderSummary>?,
        val account: Result<ai.qora.mobile.data.model.ApiResult<AccountInfo>>,
        val positions: Result<ai.qora.mobile.data.model.ApiResult<List<OpenPosition>>>,
        val risk: Result<ai.qora.mobile.data.model.ApiResult<RiskStatus>>,
        val history: Result<ai.qora.mobile.data.model.ApiResult<PositionHistoryResponse>>,
        val equity: Result<ai.qora.mobile.data.model.ApiResult<List<EquityPoint>>>,
    )
}

private fun Throwable.toReadableMessage(): String = when (this) {
    is QoraApiException -> message
    else -> message?.takeIf { it.isNotBlank() } ?: "发生未知错误"
}
