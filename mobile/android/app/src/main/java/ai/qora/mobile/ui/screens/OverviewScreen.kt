package ai.qora.mobile.ui.screens

import ai.qora.mobile.data.model.FundsAccount
import ai.qora.mobile.ui.OverviewUiState
import ai.qora.mobile.ui.components.EquityChartPoint
import ai.qora.mobile.ui.components.QoraBadge
import ai.qora.mobile.ui.components.QoraCard
import ai.qora.mobile.ui.components.QoraEmptyState
import ai.qora.mobile.ui.components.QoraEquityChart
import ai.qora.mobile.ui.components.QoraErrorBanner
import ai.qora.mobile.ui.components.QoraPnLText
import ai.qora.mobile.ui.components.QoraSectionHeader
import ai.qora.mobile.ui.components.QoraStatBlock
import ai.qora.mobile.ui.components.formatIsoShort
import ai.qora.mobile.ui.components.formatPct
import ai.qora.mobile.ui.components.formatSignedUsd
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AccountBalanceWallet
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun OverviewScreen(
    state: OverviewUiState,
    onDaysChange: (Int) -> Unit,
    onIncludePaperChange: (Boolean) -> Unit,
    onRefresh: () -> Unit,
    onOpenTrader: (String) -> Unit,
) {
    val colors = QoraTheme.colors
    val dayOptions = listOf(7, 30, 90)
    val overview = state.data

    val chartPoints = remember(overview?.dailyTotal) {
        overview?.dailyTotal.orEmpty().map { day ->
            EquityChartPoint(
                label = day.date.takeLast(5),
                value = day.closeEquity,
                subLabel = "日变 ${formatSignedUsd(day.deltaEquity)}",
            )
        }
    }

    PullToRefreshBox(
        isRefreshing = state.isRefreshing,
        onRefresh = onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        if (state.isLoading && overview == null) {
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
                    Column {
                        Text(
                            text = "资金总览",
                            style = MaterialTheme.typography.headlineSmall,
                            color = colors.textPrimary,
                        )
                        overview?.generatedAt?.takeIf { it.isNotBlank() }?.let { ts ->
                            Text(
                                text = "更新于 ${formatIsoShort(ts)} (${overview.tz.ifBlank { "Asia/Shanghai" }})",
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.textTertiary,
                            )
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        FilterChip(
                            selected = !state.includePaper,
                            onClick = { onIncludePaperChange(false) },
                            label = { Text("仅实盘", style = MaterialTheme.typography.labelMedium) },
                        )
                        FilterChip(
                            selected = state.includePaper,
                            onClick = { onIncludePaperChange(true) },
                            label = { Text("含模拟", style = MaterialTheme.typography.labelMedium) },
                        )
                    }
                }
            }

            item {
                SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                    dayOptions.forEachIndexed { index, days ->
                        SegmentedButton(
                            selected = state.days == days,
                            onClick = { onDaysChange(days) },
                            shape = SegmentedButtonDefaults.itemShape(
                                index = index,
                                count = dayOptions.size,
                            ),
                            label = { Text("${days}天") },
                        )
                    }
                }
            }

            if (!state.error.isNullOrBlank()) {
                item { QoraErrorBanner(message = state.error) }
            }

            if (overview == null) {
                item {
                    QoraEmptyState(
                        title = "暂无资金数据",
                        message = "下拉刷新或检查服务器连接与交易员配置。",
                        icon = Icons.Rounded.AccountBalanceWallet,
                        actionLabel = "重试",
                        onAction = onRefresh,
                    )
                }
                return@LazyColumn
            }

            // Hero total equity card
            item {
                val totals = overview.totals
                QoraCard {
                    Text(
                        text = if (state.includePaper) "总权益（含模拟盘）" else "实盘总权益",
                        style = MaterialTheme.typography.labelMedium,
                        color = colors.textSecondary,
                    )
                    Spacer(modifier = Modifier.height(6.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.Bottom,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = formatUsd(totals.currentEquity),
                            style = QoraTheme.monoTabular(
                                fontSize = 28.sp,
                                fontWeight = FontWeight.Bold,
                                color = colors.textPrimary,
                            ),
                        )
                        Column(horizontalAlignment = Alignment.End) {
                            QoraPnLText(value = totals.adjustedPnl, fontSize = 15.sp)
                            QoraPnLText(
                                value = totals.adjustedReturnPct,
                                isPercent = true,
                                fontSize = 12.sp,
                            )
                        }
                    }

                    Spacer(modifier = Modifier.height(12.dp))
                    HorizontalDivider(color = colors.border)
                    Spacer(modifier = Modifier.height(12.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        QoraStatBlock(
                            label = "交易盈亏",
                            value = formatSignedUsd(totals.tradingPnl),
                            valueColor = pnlColor(totals.tradingPnl),
                            modifier = Modifier.weight(1f),
                        )
                        QoraStatBlock(
                            label = "净出入金",
                            value = formatSignedUsd(totals.netTransfers),
                            valueColor = colors.textPrimary,
                            modifier = Modifier.weight(1f),
                        )
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        QoraStatBlock(
                            label = "手续费",
                            value = formatSignedUsd(-kotlin.math.abs(totals.fees), showPlus = false),
                            valueColor = if (totals.fees > 0) colors.red else colors.textSecondary,
                            modifier = Modifier.weight(1f),
                        )
                        QoraStatBlock(
                            label = "资金费率",
                            value = formatSignedUsd(totals.funding),
                            valueColor = pnlColor(totals.funding),
                            modifier = Modifier.weight(1f),
                        )
                    }
                    Spacer(modifier = Modifier.height(10.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        QoraStatBlock(
                            label = "未实现盈亏",
                            value = formatSignedUsd(totals.unrealizedPnl),
                            valueColor = pnlColor(totals.unrealizedPnl),
                            modifier = Modifier.weight(1f),
                        )
                        QoraStatBlock(
                            label = "未解释残差",
                            value = formatSignedUsd(totals.unexplained),
                            valueColor = if (kotlin.math.abs(totals.unexplained) > 1.0) colors.warning else colors.textSecondary,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }

            // Native Canvas equity curve
            item {
                QoraCard {
                    QoraSectionHeader(
                        title = "总权益曲线",
                        trailing = {
                            QoraBadge(
                                text = "${chartPoints.size} 日",
                                textColor = colors.purple,
                                backgroundColor = colors.purpleContainer,
                            )
                        },
                    )
                    Spacer(modifier = Modifier.height(10.dp))
                    QoraEquityChart(
                        points = chartPoints,
                        chartHeight = 190.dp,
                        baselineValue = overview.dailyTotal.firstOrNull()?.openEquity?.takeIf { it > 0 },
                    )
                }
            }

            item {
                QoraSectionHeader(
                    title = "账户明细",
                    trailing = {
                        Text(
                            text = "${overview.accounts.size} 个账户",
                            style = MaterialTheme.typography.labelMedium,
                            color = colors.textTertiary,
                        )
                    },
                )
            }

            if (overview.accounts.isEmpty()) {
                item {
                    QoraCard {
                        Text(
                            text = if (state.includePaper) "当前无可用账户" else "当前无实盘账户，可切换至“含模拟”查看",
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.textSecondary,
                        )
                    }
                }
            } else {
                items(overview.accounts, key = { it.traderId + ":" + it.kind }) { account ->
                    FundsAccountCard(
                        account = account,
                        onClick = { onOpenTrader(account.traderId) },
                    )
                }
            }
        }
    }
}

@Composable
private fun FundsAccountCard(
    account: FundsAccount,
    onClick: () -> Unit,
) {
    val colors = QoraTheme.colors
    val (kindLabel, kindColor, kindBg) = when (account.kind) {
        "live_futures" -> Triple("实盘合约", colors.gold, colors.goldContainer)
        "live_spot" -> Triple("实盘现货", colors.green, colors.greenContainer)
        "paper" -> Triple("模拟盘", colors.purple, colors.purpleContainer)
        else -> Triple(account.kind.ifBlank { "账户" }, colors.textSecondary, colors.surfaceElevated)
    }

    QoraCard(modifier = Modifier.clickable(onClick = onClick)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = account.name.ifBlank { account.traderId },
                        style = MaterialTheme.typography.titleMedium,
                        color = colors.textPrimary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    QoraBadge(text = kindLabel, textColor = kindColor, backgroundColor = kindBg)
                }
                Spacer(modifier = Modifier.height(2.dp))
                Text(
                    text = listOf(account.exchange, "${account.firstDate} ~ ${account.lastDate}".trim(' ', '~'))
                        .filter { it.isNotBlank() }
                        .joinToString(" · "),
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.textTertiary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Column(horizontalAlignment = Alignment.End) {
                Text(
                    text = formatUsd(account.currentEquity),
                    style = QoraTheme.monoTabular(
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = colors.textPrimary,
                    ),
                )
                QoraPnLText(value = account.adjustedReturnPct, isPercent = true, fontSize = 12.sp)
            }
        }
        Spacer(modifier = Modifier.height(8.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "净盈亏 ${formatSignedUsd(account.adjustedPnl)}",
                style = MaterialTheme.typography.labelSmall,
                color = colors.textSecondary,
            )
            Text(
                text = "净转账 ${formatSignedUsd(account.netTransfers)}",
                style = MaterialTheme.typography.labelSmall,
                color = colors.textSecondary,
            )
            Text(
                text = "未实现 ${formatSignedUsd(account.unrealizedPnl)} (${formatPct(account.rawReturnPct)})",
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (account.warnings.isNotEmpty()) {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = "⚠ ${account.warnings.first()}",
                style = MaterialTheme.typography.labelSmall,
                color = colors.warning,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun pnlColor(value: Double) = when {
    value > 1e-9 -> QoraTheme.colors.green
    value < -1e-9 -> QoraTheme.colors.red
    else -> QoraTheme.colors.textSecondary
}
