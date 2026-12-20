package ai.qora.mobile.ui.screens

import ai.qora.mobile.data.model.AccountInfo
import ai.qora.mobile.data.model.TraderSummary
import ai.qora.mobile.ui.TraderFilter
import ai.qora.mobile.ui.TradersUiState
import ai.qora.mobile.ui.components.QoraBadge
import ai.qora.mobile.ui.components.QoraCard
import ai.qora.mobile.ui.components.QoraEmptyState
import ai.qora.mobile.ui.components.QoraErrorBanner
import ai.qora.mobile.ui.components.QoraPnLText
import ai.qora.mobile.ui.components.QoraStatBlock
import ai.qora.mobile.ui.components.formatDurationMinutes
import ai.qora.mobile.ui.components.formatUsd
import ai.qora.mobile.ui.theme.QoraTheme
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Clear
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.SmartToy
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TradersScreen(
    state: TradersUiState,
    isActionInProgress: Boolean,
    onSearchChange: (String) -> Unit,
    onFilterChange: (TraderFilter) -> Unit,
    onRefresh: () -> Unit,
    onOpenTrader: (String) -> Unit,
    onStartTrader: (String) -> Unit,
    onStopTrader: (String) -> Unit,
) {
    val colors = QoraTheme.colors
    var pendingToggleTrader by remember { mutableStateOf<TraderSummary?>(null) }

    val filtered = remember(state.items, state.searchQuery, state.filter) {
        val q = state.searchQuery.trim().lowercase()
        state.items.filter { t ->
            val matchFilter = when (state.filter) {
                TraderFilter.ALL -> true
                TraderFilter.RUNNING -> t.isRunning
                TraderFilter.STOPPED -> !t.isRunning
            }
            val matchQuery = q.isEmpty() ||
                t.traderName.lowercase().contains(q) ||
                t.traderId.lowercase().contains(q) ||
                t.aiModel.lowercase().contains(q) ||
                t.exchangeId.lowercase().contains(q) ||
                t.strategyName.lowercase().contains(q)
            matchFilter && matchQuery
        }
    }

    pendingToggleTrader?.let { target ->
        val willStart = !target.isRunning
        AlertDialog(
            onDismissRequest = { pendingToggleTrader = null },
            title = { Text(if (willStart) "启动交易员？" else "停止交易员？") },
            text = {
                Text(
                    if (willStart) {
                        "确认启动「${target.traderName.ifBlank { target.traderId }}」？启动后将按当前策略执行自动交易循环。"
                    } else {
                        "确认停止「${target.traderName.ifBlank { target.traderId }}」？停止后将不再开新仓，已有持仓请在详情页确认保护单状态。"
                    },
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        pendingToggleTrader = null
                        if (willStart) onStartTrader(target.traderId) else onStopTrader(target.traderId)
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (willStart) colors.green else colors.red,
                        contentColor = Color(0xFF0B0E11),
                    ),
                ) {
                    Text(if (willStart) "确认启动" else "确认停止", fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { pendingToggleTrader = null }) {
                    Text("取消")
                }
            },
        )
    }

    PullToRefreshBox(
        isRefreshing = state.isRefreshing,
        onRefresh = onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        if (state.isLoading && state.items.isEmpty()) {
            Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = colors.gold)
            }
            return@PullToRefreshBox
        }

        LazyColumn(
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            item {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "交易员",
                        style = MaterialTheme.typography.headlineSmall,
                        color = colors.textPrimary,
                    )
                    val runningCount = state.items.count { it.isRunning }
                    QoraBadge(
                        text = "$runningCount / ${state.items.size} 运行中",
                        textColor = if (runningCount > 0) colors.green else colors.textSecondary,
                        backgroundColor = if (runningCount > 0) colors.greenContainer else colors.surfaceElevated,
                    )
                }
            }

            item {
                OutlinedTextField(
                    value = state.searchQuery,
                    onValueChange = onSearchChange,
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    placeholder = { Text("搜索名称、ID、策略或模型") },
                    leadingIcon = { Icon(Icons.Rounded.Search, contentDescription = null) },
                    trailingIcon = {
                        if (state.searchQuery.isNotEmpty()) {
                            IconButton(onClick = { onSearchChange("") }) {
                                Icon(Icons.Rounded.Clear, contentDescription = "清除搜索")
                            }
                        }
                    },
                )
            }

            item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TraderFilter.entries.forEach { f ->
                        FilterChip(
                            selected = state.filter == f,
                            onClick = { onFilterChange(f) },
                            label = { Text(f.label) },
                        )
                    }
                }
            }

            if (!state.error.isNullOrBlank()) {
                item { QoraErrorBanner(message = state.error) }
            }

            if (filtered.isEmpty()) {
                item {
                    QoraEmptyState(
                        title = "没有匹配的交易员",
                        message = if (state.items.isEmpty()) "请先在桌面端配置交易员。" else "调整搜索关键词或筛选条件重试。",
                        icon = Icons.Rounded.SmartToy,
                        actionLabel = if (state.items.isEmpty()) "刷新" else null,
                        onAction = if (state.items.isEmpty()) onRefresh else null,
                    )
                }
            } else {
                items(filtered, key = { it.traderId }) { trader ->
                    TraderSummaryCard(
                        trader = trader,
                        account = state.accounts[trader.traderId],
                        isStale = state.staleTraderIds.contains(trader.traderId),
                        actionEnabled = !isActionInProgress,
                        onClick = { onOpenTrader(trader.traderId) },
                        onToggleClick = { pendingToggleTrader = trader },
                    )
                }
            }
        }
    }
}

@Composable
private fun TraderSummaryCard(
    trader: TraderSummary,
    account: AccountInfo?,
    isStale: Boolean,
    actionEnabled: Boolean,
    onClick: () -> Unit,
    onToggleClick: () -> Unit,
) {
    val colors = QoraTheme.colors
    val isPaper = account?.paper == true || trader.exchangeId.contains("paper", ignoreCase = true)

    QoraCard(modifier = Modifier.clickable(onClick = onClick)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = trader.traderName.ifBlank { trader.traderId },
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.textPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(modifier = Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    QoraBadge(
                        text = if (trader.isRunning) "运行中" else "已停止",
                        textColor = if (trader.isRunning) colors.green else colors.textSecondary,
                        backgroundColor = if (trader.isRunning) colors.greenContainer else colors.surfaceElevated,
                    )
                    QoraBadge(
                        text = if (isPaper) "模拟" else "实盘",
                        textColor = if (isPaper) colors.purple else colors.gold,
                        backgroundColor = if (isPaper) colors.purpleContainer else colors.goldContainer,
                    )
                    if (isStale) {
                        QoraBadge(
                            text = "缓存",
                            textColor = colors.warning,
                            backgroundColor = colors.warningContainer,
                        )
                    }
                }
            }

            OutlinedButton(
                onClick = onToggleClick,
                enabled = actionEnabled,
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 6.dp),
            ) {
                Icon(
                    imageVector = if (trader.isRunning) Icons.Rounded.Stop else Icons.Rounded.PlayArrow,
                    contentDescription = null,
                    tint = if (trader.isRunning) colors.red else colors.green,
                    modifier = Modifier.size(16.dp),
                )
                Spacer(modifier = Modifier.width(3.dp))
                Text(
                    text = if (trader.isRunning) "停止" else "启动",
                    color = if (trader.isRunning) colors.red else colors.green,
                    style = MaterialTheme.typography.labelMedium,
                )
            }
        }

        Spacer(modifier = Modifier.height(10.dp))
        HorizontalDivider(color = colors.border)
        Spacer(modifier = Modifier.height(10.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            QoraStatBlock(
                label = "总权益",
                value = account?.let { formatUsd(it.totalEquity) } ?: formatUsd(trader.initialBalance),
                modifier = Modifier.weight(1.2f),
            )
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "累计盈亏",
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.textSecondary,
                )
                Spacer(modifier = Modifier.height(3.dp))
                if (account != null) {
                    QoraPnLText(value = account.totalPnlPct, isPercent = true, fontSize = 14.sp)
                } else {
                    Text(
                        text = "--",
                        style = QoraTheme.monoTabular(fontSize = 14.sp, color = colors.textTertiary),
                    )
                }
            }
            QoraStatBlock(
                label = "持仓",
                value = account?.positionCount?.toString() ?: "--",
                modifier = Modifier.weight(0.6f),
            )
        }

        Spacer(modifier = Modifier.height(8.dp))
        Text(
            text = listOfNotNull(
                trader.strategyName.takeIf { it.isNotBlank() },
                trader.aiModel.takeIf { it.isNotBlank() },
                "周期 #${trader.cycles}",
                formatDurationMinutes(trader.runtimeMinutes),
            ).joinToString(" · "),
            style = MaterialTheme.typography.labelSmall,
            color = colors.textTertiary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}
