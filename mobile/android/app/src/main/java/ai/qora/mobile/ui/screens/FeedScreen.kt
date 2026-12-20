package ai.qora.mobile.ui.screens

import ai.qora.mobile.data.model.DecisionAction
import ai.qora.mobile.data.model.TelegramPushItem
import ai.qora.mobile.data.model.TraderSummary
import ai.qora.mobile.ui.DecisionFeedEntry
import ai.qora.mobile.ui.FeedMode
import ai.qora.mobile.ui.FeedUiState
import ai.qora.mobile.ui.components.QoraBadge
import ai.qora.mobile.ui.components.QoraCard
import ai.qora.mobile.ui.components.QoraEmptyState
import ai.qora.mobile.ui.components.QoraErrorBanner
import ai.qora.mobile.ui.components.formatIsoShort
import ai.qora.mobile.ui.components.formatPrice
import ai.qora.mobile.ui.theme.QoraTheme
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.NotificationsNone
import androidx.compose.material.icons.rounded.Psychology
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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FeedScreen(
    state: FeedUiState,
    traders: List<TraderSummary>,
    onModeChange: (FeedMode) -> Unit,
    onSelectTrader: (String?) -> Unit,
    onSelectPushKind: (String) -> Unit,
    onRefresh: () -> Unit,
    onOpenTrader: (String) -> Unit,
) {
    val colors = QoraTheme.colors

    PullToRefreshBox(
        isRefreshing = state.isRefreshing,
        onRefresh = onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        val isEmptyInitial = (state.mode == FeedMode.DECISIONS && state.decisions.isEmpty()) ||
            (state.mode == FeedMode.PUSH && state.pushItems.isEmpty())

        if (state.isLoading && isEmptyInitial) {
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
                Text(
                    text = "动态与推送",
                    style = MaterialTheme.typography.headlineSmall,
                    color = colors.textPrimary,
                )
            }

            item {
                val modes = FeedMode.entries
                SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                    modes.forEachIndexed { idx, mode ->
                        SegmentedButton(
                            selected = state.mode == mode,
                            onClick = { onModeChange(mode) },
                            shape = SegmentedButtonDefaults.itemShape(idx, modes.size),
                            label = { Text(mode.label) },
                        )
                    }
                }
            }

            if (state.mode == FeedMode.DECISIONS) {
                item {
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        item {
                            FilterChip(
                                selected = state.selectedTraderId == null,
                                onClick = { onSelectTrader(null) },
                                label = { Text("全部交易员") },
                            )
                        }
                        items(traders, key = { it.traderId }) { trader ->
                            FilterChip(
                                selected = state.selectedTraderId == trader.traderId,
                                onClick = { onSelectTrader(trader.traderId) },
                                label = {
                                    Text(
                                        text = trader.traderName.ifBlank { trader.traderId },
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                },
                            )
                        }
                    }
                }
            } else {
                item {
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        item {
                            FilterChip(
                                selected = state.selectedPushKind.isBlank(),
                                onClick = { onSelectPushKind("") },
                                label = { Text("全部 (7天)") },
                            )
                        }
                        items(state.availablePushKinds, key = { it }) { kind ->
                            FilterChip(
                                selected = state.selectedPushKind == kind,
                                onClick = { onSelectPushKind(kind) },
                                label = { Text(pushKindLabel(kind)) },
                            )
                        }
                    }
                }
            }

            if (!state.error.isNullOrBlank()) {
                item { QoraErrorBanner(message = state.error) }
            }

            if (state.mode == FeedMode.DECISIONS) {
                if (state.decisions.isEmpty()) {
                    item {
                        QoraEmptyState(
                            title = "暂无 AI 决策记录",
                            message = "当交易员完成决策周期后，最新推理与执行动作会显示在这里。",
                            icon = Icons.Rounded.Psychology,
                            actionLabel = "刷新",
                            onAction = onRefresh,
                        )
                    }
                } else {
                    items(
                        state.decisions,
                        key = { "${it.traderId}_${it.record.id}_${it.record.cycleNumber}" },
                    ) { entry ->
                        DecisionCard(
                            entry = entry,
                            onOpenTrader = { onOpenTrader(entry.traderId) },
                        )
                    }
                }
            } else {
                if (state.pushItems.isEmpty()) {
                    item {
                        QoraEmptyState(
                            title = "近 7 天暂无推送记录",
                            message = "Telegram / EquationNews 消息推送历史为空或当前分类无记录。",
                            icon = Icons.Rounded.NotificationsNone,
                            actionLabel = "刷新",
                            onAction = onRefresh,
                        )
                    }
                } else {
                    items(state.pushItems, key = { "push_${it.id}_${it.createdAt}" }) { item ->
                        PushHistoryCard(item = item)
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DecisionCard(
    entry: DecisionFeedEntry,
    onOpenTrader: () -> Unit,
) {
    val colors = QoraTheme.colors
    val rec = entry.record
    var expanded by remember(rec.id, rec.cycleNumber) { mutableStateOf(false) }

    QoraCard(modifier = Modifier.clickable { expanded = !expanded }) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                modifier = Modifier.weight(1f),
            ) {
                Text(
                    text = entry.traderName,
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.gold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.clickable { onOpenTrader() },
                )
                QoraBadge(
                    text = "#${rec.cycleNumber}",
                    textColor = colors.textSecondary,
                    backgroundColor = colors.surfaceElevated,
                )
                QoraBadge(
                    text = if (rec.success) "成功" else "异常",
                    textColor = if (rec.success) colors.green else colors.red,
                    backgroundColor = if (rec.success) colors.greenContainer else colors.redContainer,
                )
            }
            Text(
                text = formatIsoShort(rec.timestamp),
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
            )
        }

        if (rec.errorMessage.isNotBlank()) {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = rec.errorMessage,
                style = MaterialTheme.typography.bodySmall,
                color = colors.red,
                maxLines = if (expanded) Int.MAX_VALUE else 2,
                overflow = TextOverflow.Ellipsis,
            )
        }

        if (rec.decisions.isNotEmpty()) {
            Spacer(modifier = Modifier.height(8.dp))
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                rec.decisions.forEach { action ->
                    ActionBadge(action = action)
                }
            }
        }

        Spacer(modifier = Modifier.height(6.dp))
        Text(
            text = "耗时 ${rec.aiRequestDurationMs}ms · 候选 ${rec.candidateCoins.size} · 持仓 ${rec.positions.size}" +
                if (expanded) " · 点击收起" else " · 点击展开推理",
            style = MaterialTheme.typography.labelSmall,
            color = colors.textTertiary,
        )

        if (expanded) {
            if (rec.decisions.isNotEmpty()) {
                Spacer(modifier = Modifier.height(8.dp))
                HorizontalDivider(color = colors.border)
                Spacer(modifier = Modifier.height(6.dp))
                rec.decisions.forEach { act ->
                    val detailLine = buildString {
                        append("${act.action.uppercase()} ${act.symbol}")
                        if (act.confidence > 0) append(" · 信心 ${act.confidence}%")
                        if (act.stopLoss > 0) append(" · SL ${formatPrice(act.stopLoss)}")
                        if (act.takeProfit > 0) append(" · TP ${formatPrice(act.takeProfit)}")
                    }
                    Text(
                        text = detailLine,
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = colors.textPrimary,
                    )
                    if (act.reasoning.isNotBlank()) {
                        Text(
                            text = act.reasoning,
                            style = MaterialTheme.typography.bodySmall,
                            color = colors.textSecondary,
                        )
                    }
                    if (act.error.isNotBlank()) {
                        Text(
                            text = "执行错误：${act.error}",
                            style = MaterialTheme.typography.labelSmall,
                            color = colors.red,
                        )
                    }
                    Spacer(modifier = Modifier.height(4.dp))
                }
            }

            if (rec.cotTrace.isNotBlank()) {
                Spacer(modifier = Modifier.height(6.dp))
                HorizontalDivider(color = colors.border)
                Spacer(modifier = Modifier.height(6.dp))
                Text(
                    text = "推理轨迹 (CoT)",
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.textSecondary,
                )
                Spacer(modifier = Modifier.height(3.dp))
                Text(
                    text = rec.cotTrace.take(2400),
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.textSecondary,
                )
            }

            if (rec.executionLog.isNotEmpty()) {
                Spacer(modifier = Modifier.height(6.dp))
                HorizontalDivider(color = colors.border)
                Spacer(modifier = Modifier.height(6.dp))
                Text(
                    text = "执行日志",
                    style = MaterialTheme.typography.labelMedium,
                    color = colors.textSecondary,
                )
                Spacer(modifier = Modifier.height(3.dp))
                rec.executionLog.take(20).forEach { line ->
                    Text(
                        text = "• $line",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.textTertiary,
                    )
                }
            }
        }
    }
}

@Composable
private fun ActionBadge(action: DecisionAction) {
    val colors = QoraTheme.colors
    val lower = action.action.lowercase()
    val (fg, bg) = when {
        lower.contains("open_long") || lower.contains("buy") -> colors.green to colors.greenContainer
        lower.contains("open_short") || lower.contains("sell") -> colors.red to colors.redContainer
        lower.contains("close") -> colors.gold to colors.goldContainer
        else -> colors.textSecondary to colors.surfaceElevated
    }
    val label = buildString {
        append(action.action.ifBlank { "hold" })
        if (action.symbol.isNotBlank()) append(" ${action.symbol}")
    }
    QoraBadge(text = label, textColor = fg, backgroundColor = bg)
}

@Composable
private fun PushHistoryCard(item: TelegramPushItem) {
    val colors = QoraTheme.colors
    val isOk = item.status.equals("sent", ignoreCase = true) || item.status.equals("ok", ignoreCase = true)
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
                QoraBadge(
                    text = pushKindLabel(item.kind),
                    textColor = colors.purple,
                    backgroundColor = colors.purpleContainer,
                )
                QoraBadge(
                    text = if (isOk) "已发送" else item.status.ifBlank { "失败" },
                    textColor = if (isOk) colors.green else colors.red,
                    backgroundColor = if (isOk) colors.greenContainer else colors.redContainer,
                )
            }
            Text(
                text = formatIsoShort(item.createdAt),
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
            )
        }
        if (item.title.isNotBlank()) {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = item.title,
                style = MaterialTheme.typography.titleSmall,
                color = colors.textPrimary,
            )
        }
        if (item.body.isNotBlank()) {
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = item.body,
                style = MaterialTheme.typography.bodySmall,
                color = colors.textSecondary,
            )
        }
        if (!item.error.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = "错误：${item.error}",
                style = MaterialTheme.typography.labelSmall,
                color = colors.red,
            )
        }
    }
}

private fun pushKindLabel(kind: String): String = when (kind.lowercase()) {
    "trade" -> "交易"
    "alert" -> "告警"
    "news" -> "快讯"
    "daily" -> "日报"
    "" -> "未分类"
    else -> kind
}
