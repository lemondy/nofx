package ai.qora.mobile.ui.screens

import ai.qora.mobile.data.model.ClosedPositionRecord
import ai.qora.mobile.data.model.FactorQuantRunStatus
import ai.qora.mobile.data.model.OpenPosition
import ai.qora.mobile.data.model.PartialCloseRecord
import ai.qora.mobile.data.model.PositionHistoryResponse
import ai.qora.mobile.data.model.RiskStatus
import ai.qora.mobile.ui.TraderDetailUiState
import ai.qora.mobile.ui.components.EquityChartPoint
import ai.qora.mobile.ui.components.QoraBadge
import ai.qora.mobile.ui.components.QoraCard
import ai.qora.mobile.ui.components.QoraEquityChart
import ai.qora.mobile.ui.components.QoraErrorBanner
import ai.qora.mobile.ui.components.QoraPnLText
import ai.qora.mobile.ui.components.QoraProgressBar
import ai.qora.mobile.ui.components.QoraSectionHeader
import ai.qora.mobile.ui.components.QoraStaleBanner
import ai.qora.mobile.ui.components.QoraStatBlock
import ai.qora.mobile.ui.components.formatEpochMillisShort
import ai.qora.mobile.ui.components.formatIsoShort
import ai.qora.mobile.ui.components.formatIsoTimeOnly
import ai.qora.mobile.ui.components.formatPct
import ai.qora.mobile.ui.components.formatPrice
import ai.qora.mobile.ui.components.formatQty
import ai.qora.mobile.ui.components.formatSignedUsd
import ai.qora.mobile.ui.components.formatUsd
import ai.qora.mobile.ui.theme.QoraTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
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
import java.util.Locale
import kotlin.math.abs

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun TraderDetailScreen(
    state: TraderDetailUiState,
    isActionInProgress: Boolean,
    onBack: () -> Unit,
    onRefresh: () -> Unit,
    onStartTrader: (String) -> Unit,
    onStopTrader: (String) -> Unit,
    onClosePosition: (traderId: String, symbol: String, side: String) -> Unit,
) {
    val colors = QoraTheme.colors
    val traderId = state.traderId.orEmpty()
    val summary = state.summary
    val isRunning = summary?.isRunning == true
    val isPaper = state.account?.paper == true || summary?.exchangeId?.contains("paper", ignoreCase = true) == true

    var showToggleDialog by remember { mutableStateOf(false) }
    var closeTarget by remember { mutableStateOf<OpenPosition?>(null) }
    var closeStep by remember { mutableIntStateOf(1) }
    var closeAcknowledged by remember { mutableStateOf(false) }
    var historyTab by remember { mutableIntStateOf(0) }

    val chartPoints = remember(state.equityHistory) {
        state.equityHistory.map { pt ->
            EquityChartPoint(
                label = formatIsoShort(pt.timestamp),
                value = pt.totalEquity,
                subLabel = formatPct(pt.totalPnlPct),
            )
        }
    }

    if (showToggleDialog && traderId.isNotBlank()) {
        val willStart = !isRunning
        AlertDialog(
            onDismissRequest = { showToggleDialog = false },
            title = { Text(if (willStart) "确认启动交易员" else "确认停止交易员") },
            text = {
                Text(
                    if (willStart) {
                        "启动「${summary?.traderName ?: traderId}」后将恢复自动扫描与下单。"
                    } else {
                        "停止「${summary?.traderName ?: traderId}」后将停止新开仓，请核对已有持仓保护单。"
                    },
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        showToggleDialog = false
                        if (willStart) onStartTrader(traderId) else onStopTrader(traderId)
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
                TextButton(onClick = { showToggleDialog = false }) { Text("取消") }
            },
        )
    }

    // 2-step Close Position confirmation dialog
    closeTarget?.let { pos ->
        AlertDialog(
            onDismissRequest = {
                closeTarget = null
                closeStep = 1
                closeAcknowledged = false
            },
            title = {
                Text(if (closeStep == 1) "平仓确认（第 1/2 步）" else "最终确认平仓（第 2/2 步）")
            },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = "${pos.symbol} · ${pos.side.uppercase()} · 数量 ${formatQty(pos.quantity)}",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.textPrimary,
                    )
                    Text(
                        text = "开仓价 ${formatPrice(pos.entryPrice)} → 标记价 ${formatPrice(pos.markPrice)}\n" +
                            "当前浮盈亏：${formatSignedUsd(pos.unrealizedPnl)} (${formatPct(pos.unrealizedPnlPct)})",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.textSecondary,
                    )
                    if (closeStep == 1) {
                        Text(
                            text = "此操作将向后端发起强制平仓请求（通常以市价成交，可能产生滑点与手续费）。",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.warning,
                        )
                    } else {
                        Text(
                            text = "请再次确认标的与方向，提交后不可撤销。",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.red,
                        )
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Checkbox(
                                checked = closeAcknowledged,
                                onCheckedChange = { closeAcknowledged = it },
                            )
                            Text(
                                text = "我已确认立即平掉 ${pos.symbol} ${pos.side.uppercase()} 持仓",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.textPrimary,
                            )
                        }
                    }
                }
            },
            confirmButton = {
                if (closeStep == 1) {
                    Button(
                        onClick = {
                            closeStep = 2
                            closeAcknowledged = false
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = colors.warning,
                            contentColor = Color(0xFF0B0E11),
                        ),
                    ) {
                        Text("继续", fontWeight = FontWeight.SemiBold)
                    }
                } else {
                    Button(
                        enabled = closeAcknowledged && traderId.isNotBlank() && !isActionInProgress,
                        onClick = {
                            val symbol = pos.symbol
                            val side = pos.side
                            closeTarget = null
                            closeStep = 1
                            closeAcknowledged = false
                            onClosePosition(traderId, symbol, side)
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = colors.red,
                            contentColor = Color(0xFF0B0E11),
                        ),
                    ) {
                        Text("立即平仓", fontWeight = FontWeight.SemiBold)
                    }
                }
            },
            dismissButton = {
                TextButton(
                    onClick = {
                        closeTarget = null
                        closeStep = 1
                        closeAcknowledged = false
                    },
                ) {
                    Text("取消")
                }
            },
        )
    }

    Scaffold(
        containerColor = colors.background,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = colors.surface,
                    titleContentColor = colors.textPrimary,
                ),
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                            contentDescription = "返回",
                        )
                    }
                },
                title = {
                    Column {
                        Text(
                            text = summary?.traderName?.ifBlank { traderId } ?: traderId,
                            style = MaterialTheme.typography.titleMedium,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            QoraBadge(
                                text = if (isRunning) "运行中" else "已停止",
                                textColor = if (isRunning) colors.green else colors.textSecondary,
                                backgroundColor = if (isRunning) colors.greenContainer else colors.surfaceElevated,
                            )
                            QoraBadge(
                                text = if (isPaper) "模拟" else "实盘",
                                textColor = if (isPaper) colors.purple else colors.gold,
                                backgroundColor = if (isPaper) colors.purpleContainer else colors.goldContainer,
                            )
                        }
                    }
                },
                actions = {
                    IconButton(
                        enabled = !isActionInProgress && traderId.isNotBlank(),
                        onClick = { showToggleDialog = true },
                    ) {
                        Icon(
                            imageVector = if (isRunning) Icons.Rounded.Stop else Icons.Rounded.PlayArrow,
                            contentDescription = if (isRunning) "停止" else "启动",
                            tint = if (isRunning) colors.red else colors.green,
                        )
                    }
                },
            )
        },
    ) { innerPadding ->
        PullToRefreshBox(
            isRefreshing = state.isRefreshing,
            onRefresh = onRefresh,
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding),
        ) {
            if (state.isLoading && state.account == null && state.riskStatus == null) {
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
                if (state.isStale) {
                    item { QoraStaleBanner(cachedAt = state.cachedAt) }
                }

                if (!state.error.isNullOrBlank()) {
                    item { QoraErrorBanner(message = state.error) }
                }

                // Account KPIs
                state.account?.let { acc ->
                    item {
                        QoraCard {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.Bottom,
                            ) {
                                QoraStatBlock(
                                    label = "总权益",
                                    value = formatUsd(acc.totalEquity),
                                    valueSize = 24.sp,
                                )
                                Column(horizontalAlignment = Alignment.End) {
                                    QoraPnLText(value = acc.totalPnl, fontSize = 15.sp)
                                    QoraPnLText(value = acc.totalPnlPct, isPercent = true, fontSize = 12.sp)
                                }
                            }
                            Spacer(modifier = Modifier.height(12.dp))
                            HorizontalDivider(color = colors.border)
                            Spacer(modifier = Modifier.height(12.dp))
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                QoraStatBlock(
                                    label = "可用余额",
                                    value = formatUsd(acc.availableBalance),
                                    modifier = Modifier.weight(1f),
                                )
                                QoraStatBlock(
                                    label = "当日盈亏",
                                    value = formatSignedUsd(acc.dailyPnl),
                                    valueColor = when {
                                        acc.dailyPnl > 1e-9 -> colors.green
                                        acc.dailyPnl < -1e-9 -> colors.red
                                        else -> colors.textSecondary
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                            Spacer(modifier = Modifier.height(10.dp))
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                QoraStatBlock(
                                    label = "未实现盈亏",
                                    value = formatSignedUsd(acc.unrealizedProfit),
                                    valueColor = when {
                                        acc.unrealizedProfit > 1e-9 -> colors.green
                                        acc.unrealizedProfit < -1e-9 -> colors.red
                                        else -> colors.textSecondary
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                                QoraStatBlock(
                                    label = "保证金占用",
                                    value = "${formatUsd(acc.marginUsed)} (${formatPct(acc.marginUsedPct, showPlus = false, decimals = 1)})",
                                    valueSize = 13.sp,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }
                }

                // Equity Chart
                item {
                    QoraCard {
                        QoraSectionHeader(
                            title = "权益曲线",
                            trailing = {
                                Text(
                                    text = "${chartPoints.size} 点",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = colors.textTertiary,
                                )
                            },
                        )
                        Spacer(modifier = Modifier.height(10.dp))
                        QoraEquityChart(
                            points = chartPoints,
                            baselineValue = state.account?.initialBalance?.takeIf { it > 0 },
                            chartHeight = 180.dp,
                        )
                    }
                }

                // FactorQuant card
                state.riskStatus?.factorQuant?.let { fq ->
                    item { FactorQuantCard(fq = fq) }
                }

                // Risk Status card
                state.riskStatus?.let { rs ->
                    item { RiskStatusCard(risk = rs) }
                }

                // Open Positions
                item {
                    QoraSectionHeader(
                        title = "当前持仓",
                        trailing = {
                            QoraBadge(
                                text = "${state.positions.size} 笔",
                                textColor = colors.gold,
                                backgroundColor = colors.goldContainer,
                            )
                        },
                    )
                }

                if (state.positions.isEmpty()) {
                    item {
                        QoraCard {
                            Text(
                                text = "当前空仓",
                                style = MaterialTheme.typography.bodySmall,
                                color = colors.textSecondary,
                            )
                        }
                    }
                } else {
                    items(state.positions, key = { "${it.symbol}:${it.side}" }) { pos ->
                        OpenPositionCard(
                            pos = pos,
                            closeEnabled = !isActionInProgress,
                            onCloseClick = {
                                closeTarget = pos
                                closeStep = 1
                                closeAcknowledged = false
                            },
                        )
                    }
                }

                // Position History & Stats
                state.history?.let { history ->
                    item {
                        Spacer(modifier = Modifier.height(4.dp))
                        QoraSectionHeader(title = "历史记录与统计")
                        Spacer(modifier = Modifier.height(8.dp))
                        val tabs = listOf("已平仓", "部分止盈", "统计")
                        SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                            tabs.forEachIndexed { idx, label ->
                                SegmentedButton(
                                    selected = historyTab == idx,
                                    onClick = { historyTab = idx },
                                    shape = SegmentedButtonDefaults.itemShape(idx, tabs.size),
                                    label = { Text(label) },
                                )
                            }
                        }
                    }

                    if (!history.partialClosesError.isNullOrBlank() && historyTab == 1) {
                        item {
                            QoraErrorBanner(message = "部分止盈读取失败：${history.partialClosesError}")
                        }
                    }

                    when (historyTab) {
                        0 -> {
                            if (history.positions.isEmpty()) {
                                item {
                                    QoraCard {
                                        Text("暂无已平仓记录", style = MaterialTheme.typography.bodySmall, color = colors.textSecondary)
                                    }
                                }
                            } else {
                                items(history.positions, key = { "closed_${it.id}_${it.symbol}" }) { rec ->
                                    ClosedPositionCard(record = rec)
                                }
                            }
                        }
                        1 -> {
                            if (history.partialCloses.isEmpty()) {
                                item {
                                    QoraCard {
                                        Text("暂无部分止盈记录", style = MaterialTheme.typography.bodySmall, color = colors.textSecondary)
                                    }
                                }
                            } else {
                                items(history.partialCloses, key = { "partial_${it.id}_${it.symbol}" }) { rec ->
                                    PartialCloseCard(record = rec)
                                }
                            }
                        }
                        else -> {
                            item { HistoryStatsCard(history = history) }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun FactorQuantCard(fq: FactorQuantRunStatus) {
    val colors = QoraTheme.colors
    QoraCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "FactorQuant 运行状态",
                style = MaterialTheme.typography.titleMedium,
                color = colors.textPrimary,
            )
            QoraBadge(
                text = fq.targetsStatus.ifBlank { "RUNNING" },
                textColor = colors.purple,
                backgroundColor = colors.purpleContainer,
            )
        }
        Spacer(modifier = Modifier.height(8.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            QoraStatBlock(
                label = "目标日期",
                value = fq.targetsAsOf.ifBlank { "--" },
                valueSize = 13.sp,
                modifier = Modifier.weight(1f),
            )
            QoraStatBlock(
                label = "规则 / 周期",
                value = listOfNotNull(
                    fq.targetsRule.takeIf { it.isNotBlank() },
                    if (fq.horizon > 0) "${fq.horizon}d" else null,
                ).joinToString(" · ").ifBlank { "--" },
                valueSize = 13.sp,
                modifier = Modifier.weight(1f),
            )
        }
        Spacer(modifier = Modifier.height(8.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            QoraStatBlock(
                label = "上次调仓",
                value = fq.lastRebalanceAsOf.ifBlank { "--" },
                valueSize = 13.sp,
                modifier = Modifier.weight(1f),
            )
            QoraStatBlock(
                label = "回撤缩放",
                value = if (fq.drawdownScale > 0) String.format(Locale.US, "%.2fx", fq.drawdownScale) else "--",
                valueSize = 13.sp,
                modifier = Modifier.weight(1f),
            )
        }

        fq.regime?.let { reg ->
            Spacer(modifier = Modifier.height(10.dp))
            HorizontalDivider(color = colors.border)
            Spacer(modifier = Modifier.height(8.dp))
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                QoraBadge(
                    text = "Regime: ${reg.state.ifBlank { "--" }}",
                    textColor = colors.gold,
                    backgroundColor = colors.goldContainer,
                )
                if (reg.benchmark.isNotBlank()) {
                    QoraBadge(
                        text = "${reg.benchmark} ${formatPrice(reg.close)}",
                        textColor = colors.textSecondary,
                        backgroundColor = colors.surfaceElevated,
                    )
                }
                QoraBadge(
                    text = "多 ${reg.longCount} (${formatPct(reg.longGross * 100, showPlus = false, decimals = 0)})",
                    textColor = colors.green,
                    backgroundColor = colors.greenContainer,
                )
                QoraBadge(
                    text = "空 ${reg.shortCount} (${formatPct(reg.shortGross * 100, showPlus = false, decimals = 0)})",
                    textColor = colors.red,
                    backgroundColor = colors.redContainer,
                )
            }
            if (reg.ema20 > 0 || reg.ema50 > 0) {
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "EMA20 ${formatPrice(reg.ema20)} · EMA50 ${formatPrice(reg.ema50)}" +
                        if (reg.reason.isNotBlank()) " · ${reg.reason}" else "",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.textTertiary,
                )
            }
        }

        val ticks = fq.recentTicks.takeLast(3).ifEmpty { listOfNotNull(fq.lastTick) }
        if (ticks.isNotEmpty()) {
            Spacer(modifier = Modifier.height(10.dp))
            HorizontalDivider(color = colors.border)
            Spacer(modifier = Modifier.height(6.dp))
            ticks.reversed().forEach { tick ->
                Text(
                    text = "${formatIsoTimeOnly(tick.at)} [${tick.code}] ${tick.message}",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.textSecondary,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(modifier = Modifier.height(2.dp))
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RiskStatusCard(risk: RiskStatus) {
    val colors = QoraTheme.colors
    QoraCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "风控与熔断状态",
                style = MaterialTheme.typography.titleMedium,
                color = colors.textPrimary,
            )
            Text(
                text = formatIsoTimeOnly(risk.generatedAt),
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
            )
        }
        Spacer(modifier = Modifier.height(8.dp))

        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            if (risk.dailyHalted) {
                QoraBadge("日亏停机", colors.red, colors.redContainer)
            }
            if (risk.accountBreakerActive) {
                QoraBadge("回撤熔断", colors.red, colors.redContainer)
            }
            if (risk.reduceOnly) {
                QoraBadge("只减仓", colors.warning, colors.warningContainer)
            }
            if (risk.equityUnknown || risk.positionsUnknown || risk.dailyHaltUnknown || risk.accountDrawdownUnknown) {
                QoraBadge("状态未知", colors.warning, colors.warningContainer)
            }
            if (!risk.dailyHalted && !risk.accountBreakerActive && !risk.reduceOnly && risk.protectionFault.isNullOrBlank()) {
                QoraBadge("风控正常", colors.green, colors.greenContainer)
            }
        }

        if (!risk.protectionFault.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(8.dp))
            QoraErrorBanner(message = "保护单故障：${risk.protectionFault}")
        }

        Spacer(modifier = Modifier.height(10.dp))
        val dailyRatio = if (risk.dailyLossCapPct > 0) (abs(risk.dailyLossPct) / risk.dailyLossCapPct).toFloat() else 0f
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text("日内亏损", style = MaterialTheme.typography.labelMedium, color = colors.textSecondary)
            Text(
                text = if (risk.dailyLossCapPct > 0) {
                    "${formatPct(risk.dailyLossPct)} / 上限 ${formatPct(risk.dailyLossCapPct, showPlus = false)}"
                } else {
                    "${formatPct(risk.dailyLossPct)}（未启用上限）"
                },
                style = QoraTheme.monoTabular(fontSize = 12.sp, color = colors.textPrimary),
            )
        }
        Spacer(modifier = Modifier.height(4.dp))
        QoraProgressBar(
            ratio = dailyRatio,
            color = when {
                risk.dailyHalted || dailyRatio >= 0.85f -> colors.red
                dailyRatio >= 0.6f -> colors.warning
                else -> colors.green
            },
        )

        Spacer(modifier = Modifier.height(10.dp))
        val ddRatio = if (risk.accountDrawdownCapPct > 0) (abs(risk.accountDrawdownPct) / risk.accountDrawdownCapPct).toFloat() else 0f
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "账户回撤" + if (risk.accountDrawdownBasis.isNotBlank()) " (${risk.accountDrawdownBasis})" else "",
                style = MaterialTheme.typography.labelMedium,
                color = colors.textSecondary,
            )
            Text(
                text = if (risk.accountDrawdownCapPct > 0) {
                    "${formatPct(risk.accountDrawdownPct)} / 上限 ${formatPct(risk.accountDrawdownCapPct, showPlus = false)}"
                } else {
                    "${formatPct(risk.accountDrawdownPct)}（未启用上限）"
                },
                style = QoraTheme.monoTabular(fontSize = 12.sp, color = colors.textPrimary),
            )
        }
        Spacer(modifier = Modifier.height(4.dp))
        QoraProgressBar(
            ratio = ddRatio,
            color = when {
                risk.accountBreakerActive || ddRatio >= 0.85f -> colors.red
                ddRatio >= 0.6f -> colors.warning
                else -> colors.purple
            },
        )

        if (risk.lossStreakBans.isNotEmpty()) {
            Spacer(modifier = Modifier.height(10.dp))
            Text(
                text = "连亏冷却中：" + risk.lossStreakBans.joinToString("、") {
                    "${it.symbol} (至 ${formatIsoShort(it.until)})"
                },
                style = MaterialTheme.typography.labelSmall,
                color = colors.warning,
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun OpenPositionCard(
    pos: OpenPosition,
    closeEnabled: Boolean,
    onCloseClick: () -> Unit,
) {
    val colors = QoraTheme.colors
    val isLong = pos.side.equals("LONG", ignoreCase = true) || pos.side.equals("BUY", ignoreCase = true)
    val leverageText = if (pos.leverage % 1.0 == 0.0) {
        "${pos.leverage.toInt()}x"
    } else {
        String.format(Locale.US, "%.1fx", pos.leverage)
    }

    QoraCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    text = pos.symbol,
                    style = MaterialTheme.typography.titleMedium,
                    color = colors.textPrimary,
                )
                QoraBadge(
                    text = if (isLong) "多 LONG" else "空 SHORT",
                    textColor = if (isLong) colors.green else colors.red,
                    backgroundColor = if (isLong) colors.greenContainer else colors.redContainer,
                )
                QoraBadge(
                    text = leverageText,
                    textColor = colors.textSecondary,
                    backgroundColor = colors.surfaceElevated,
                )
            }
            Column(horizontalAlignment = Alignment.End) {
                QoraPnLText(value = pos.unrealizedPnl, fontSize = 14.sp)
                QoraPnLText(value = pos.unrealizedPnlPct, isPercent = true, fontSize = 11.sp)
            }
        }

        Spacer(modifier = Modifier.height(10.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            QoraStatBlock(label = "数量", value = formatQty(pos.quantity), valueSize = 13.sp, modifier = Modifier.weight(1f))
            QoraStatBlock(label = "开仓价", value = formatPrice(pos.entryPrice), valueSize = 13.sp, modifier = Modifier.weight(1f))
            QoraStatBlock(label = "标记价", value = formatPrice(pos.markPrice), valueSize = 13.sp, modifier = Modifier.weight(1f))
        }
        Spacer(modifier = Modifier.height(6.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            QoraStatBlock(label = "强平价", value = formatPrice(pos.liquidationPrice), valueSize = 12.sp, modifier = Modifier.weight(1f))
            QoraStatBlock(label = "保证金", value = formatUsd(pos.marginUsed), valueSize = 12.sp, modifier = Modifier.weight(1f))
            Spacer(modifier = Modifier.weight(1f))
        }

        Spacer(modifier = Modifier.height(10.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            FlowRow(
                modifier = Modifier.weight(1f),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                val prot = pos.protection
                when {
                    prot?.protectionError == true -> {
                        QoraBadge("保护查询失败", colors.warning, colors.warningContainer)
                    }
                    prot == null || (prot.slPrice == null && prot.tpPrice == null && prot.limitPrice == null) -> {
                        QoraBadge("无挂出保护单", colors.textSecondary, colors.surfaceElevated)
                    }
                    else -> {
                        prot.slPrice?.let {
                            QoraBadge("SL ${formatPrice(it)}", colors.red, colors.redContainer)
                        }
                        prot.tpPrice?.let {
                            QoraBadge("TP ${formatPrice(it)}", colors.green, colors.greenContainer)
                        }
                        prot.limitPrice?.let {
                            QoraBadge("LMT ${formatPrice(it)}", colors.purple, colors.purpleContainer)
                        }
                    }
                }
            }
            Spacer(modifier = Modifier.width(8.dp))
            OutlinedButton(
                onClick = onCloseClick,
                enabled = closeEnabled,
                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
            ) {
                Text("平仓", color = colors.red, style = MaterialTheme.typography.labelMedium)
            }
        }
    }
}

@Composable
private fun ClosedPositionCard(record: ClosedPositionRecord) {
    val colors = QoraTheme.colors
    val isLong = record.side.equals("LONG", ignoreCase = true)
    QoraCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(record.symbol, style = MaterialTheme.typography.titleSmall, color = colors.textPrimary)
                QoraBadge(
                    text = if (isLong) "多" else "空",
                    textColor = if (isLong) colors.green else colors.red,
                    backgroundColor = if (isLong) colors.greenContainer else colors.redContainer,
                )
                if (record.closeReason.isNotBlank()) {
                    QoraBadge(record.closeReason, colors.textSecondary, colors.surfaceElevated)
                }
            }
            QoraPnLText(value = record.netPnl, fontSize = 14.sp)
        }
        Spacer(modifier = Modifier.height(6.dp))
        Text(
            text = "${formatPrice(record.entryPrice)} → ${formatPrice(record.exitPrice)} · 数量 ${formatQty(record.entryQuantity.takeIf { it > 0 } ?: record.quantity)}",
            style = QoraTheme.monoTabular(fontSize = 12.sp, color = colors.textSecondary),
        )
        Spacer(modifier = Modifier.height(3.dp))
        Text(
            text = "毛盈亏 ${formatSignedUsd(record.realizedPnl)} · 手续费 ${formatSignedUsd(-abs(record.fee), false)} · 资金费 ${formatSignedUsd(record.fundingFee)} · ${formatEpochMillisShort(record.exitTime)}",
            style = MaterialTheme.typography.labelSmall,
            color = colors.textTertiary,
        )
    }
}

@Composable
private fun PartialCloseCard(record: PartialCloseRecord) {
    val colors = QoraTheme.colors
    QoraCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "${record.symbol} · ${record.side.uppercase()}",
                style = MaterialTheme.typography.titleSmall,
                color = colors.textPrimary,
            )
            QoraPnLText(value = record.netPnl, fontSize = 14.sp)
        }
        Spacer(modifier = Modifier.height(4.dp))
        Text(
            text = "已平 ${formatQty(record.closedQuantity)} / 剩余 ${formatQty(record.remainingQuantity)} · 均价 ${formatPrice(record.entryPrice)} → ${formatPrice(record.exitPrice)}",
            style = MaterialTheme.typography.labelSmall,
            color = colors.textSecondary,
        )
        Spacer(modifier = Modifier.height(2.dp))
        Text(
            text = "更新于 ${formatIsoShort(record.updatedAt)}",
            style = MaterialTheme.typography.labelSmall,
            color = colors.textTertiary,
        )
    }
}

@Composable
private fun HistoryStatsCard(history: PositionHistoryResponse) {
    val colors = QoraTheme.colors
    val stats = history.stats
    QoraCard {
        if (stats == null) {
            Text("暂无统计数据", style = MaterialTheme.typography.bodySmall, color = colors.textSecondary)
            return@QoraCard
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            QoraStatBlock("总笔数", "${stats.totalTrades} (${stats.winTrades}胜/${stats.lossTrades}负)", valueSize = 13.sp, modifier = Modifier.weight(1f))
            QoraStatBlock("胜率", formatPct(stats.winRate, showPlus = false), valueSize = 13.sp, modifier = Modifier.weight(1f))
        }
        Spacer(modifier = Modifier.height(10.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            QoraStatBlock("净盈亏", formatSignedUsd(stats.totalNetPnl), valueColor = if (stats.totalNetPnl >= 0) colors.green else colors.red, valueSize = 13.sp, modifier = Modifier.weight(1f))
            QoraStatBlock("盈亏比 PF", String.format(Locale.US, "%.2f", stats.profitFactor), valueSize = 13.sp, modifier = Modifier.weight(1f))
        }
        Spacer(modifier = Modifier.height(10.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            QoraStatBlock("最大回撤", formatPct(-abs(stats.maxDrawdownPct), showPlus = false), valueColor = colors.red, valueSize = 13.sp, modifier = Modifier.weight(1f))
            QoraStatBlock("夏普比率", String.format(Locale.US, "%.2f", stats.sharpeRatio), valueSize = 13.sp, modifier = Modifier.weight(1f))
        }
        if (history.directionStats.isNotEmpty()) {
            Spacer(modifier = Modifier.height(10.dp))
            HorizontalDivider(color = colors.border)
            Spacer(modifier = Modifier.height(8.dp))
            Text("多空对比", style = MaterialTheme.typography.titleSmall, color = colors.textPrimary)
            Spacer(modifier = Modifier.height(6.dp))
            history.directionStats.forEach { ds ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 2.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "${ds.side.uppercase()} · ${ds.tradeCount} 笔 · 胜率 ${formatPct(ds.winRate, showPlus = false, decimals = 1)}",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.textSecondary,
                    )
                    QoraPnLText(value = ds.totalPnl, fontSize = 12.sp)
                }
            }
        }
        if (history.symbolStats.isNotEmpty()) {
            Spacer(modifier = Modifier.height(10.dp))
            HorizontalDivider(color = colors.border)
            Spacer(modifier = Modifier.height(8.dp))
            Text("标的 Top 表现", style = MaterialTheme.typography.titleSmall, color = colors.textPrimary)
            Spacer(modifier = Modifier.height(6.dp))
            history.symbolStats.take(8).forEach { ss ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 2.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "${ss.symbol} · ${ss.totalTrades} 笔 · 胜率 ${formatPct(ss.winRate, showPlus = false, decimals = 0)}",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.textSecondary,
                    )
                    QoraPnLText(value = ss.totalPnl, fontSize = 12.sp)
                }
            }
        }
    }
}
