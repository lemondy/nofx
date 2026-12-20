package ai.qora.mobile.ui.screens

import ai.qora.mobile.data.model.CodeReviewEntry
import ai.qora.mobile.ui.QuantUiState
import ai.qora.mobile.ui.components.QoraBadge
import ai.qora.mobile.ui.components.QoraCard
import ai.qora.mobile.ui.components.QoraEmptyState
import ai.qora.mobile.ui.components.QoraErrorBanner
import ai.qora.mobile.ui.components.QoraSectionHeader
import ai.qora.mobile.ui.components.QoraStatBlock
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoGraph
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import java.util.Locale

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun QuantScreen(
    state: QuantUiState,
    onRefresh: () -> Unit,
) {
    val colors = QoraTheme.colors
    var sectionIndex by remember { mutableIntStateOf(0) }
    val sections = listOf("Qlib 指标", "晋升/熔断", "代码审查")

    PullToRefreshBox(
        isRefreshing = state.isRefreshing,
        onRefresh = onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        val noData = state.factorMining == null && state.promotionLifecycle == null && state.codeReviews == null
        if (state.isLoading && noData) {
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
                    text = "量化与研究",
                    style = MaterialTheme.typography.headlineSmall,
                    color = colors.textPrimary,
                )
            }

            item {
                SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                    sections.forEachIndexed { idx, label ->
                        SegmentedButton(
                            selected = sectionIndex == idx,
                            onClick = { sectionIndex = idx },
                            shape = SegmentedButtonDefaults.itemShape(idx, sections.size),
                            label = { Text(label) },
                        )
                    }
                }
            }

            if (!state.error.isNullOrBlank()) {
                item { QoraErrorBanner(message = state.error) }
            }

            when (sectionIndex) {
                0 -> {
                    val fm = state.factorMining
                    if (fm == null) {
                        item {
                            QoraEmptyState(
                                title = "暂无因子挖掘概览",
                                message = "请确认后端 data/factor_mining 已生成报告文件。",
                                icon = Icons.Rounded.AutoGraph,
                                actionLabel = "刷新",
                                onAction = onRefresh,
                            )
                        }
                    } else {
                        fm.status?.let { statusObj ->
                            item {
                                QoraCard {
                                    QoraSectionHeader(title = "挖掘运行状态")
                                    Spacer(modifier = Modifier.height(8.dp))
                                    ScalarKeyValueGrid(obj = statusObj, maxPairs = 8)
                                }
                            }
                        }

                        val markets = listOf("crypto" to "加密货币 Crypto", "us" to "美股 US", "hk" to "港股 HK")
                        items(markets, key = { it.first }) { (key, title) ->
                            val zoo = fm.zoo?.obj(key)
                            val ensemble = fm.ensemble?.obj(key)
                            val qlib = fm.qlib?.obj(key)
                            MarketQuantCard(
                                title = title,
                                zoo = zoo,
                                ensemble = ensemble,
                                qlib = qlib,
                            )
                        }
                    }
                }

                1 -> {
                    val promo = state.promotionLifecycle
                    if (promo == null) {
                        item {
                            QoraEmptyState(
                                title = "暂无晋升生命周期数据",
                                message = "请检查 /api/promotion/lifecycle 报告状态。",
                                icon = Icons.Rounded.AutoGraph,
                                actionLabel = "刷新",
                                onAction = onRefresh,
                            )
                        }
                    } else {
                        item {
                            val lc = promo.lifecycleStatus
                            val readyCount = lc?.intVal("ready_count") ?: 0
                            val readyList = lc?.arr("ready_for_approval").orEmpty()
                            QoraCard {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text("生命周期总览", style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
                                    QoraBadge(
                                        text = "待审批 $readyCount",
                                        textColor = if (readyCount > 0) colors.gold else colors.textSecondary,
                                        backgroundColor = if (readyCount > 0) colors.goldContainer else colors.surfaceElevated,
                                    )
                                }
                                if (readyList.isNotEmpty()) {
                                    Spacer(modifier = Modifier.height(8.dp))
                                    FlowRow(
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                        verticalArrangement = Arrangement.spacedBy(6.dp),
                                    ) {
                                        readyList.take(8).forEach { elem ->
                                            val text = elem.displayText()
                                            if (text.isNotBlank()) {
                                                QoraBadge(text, colors.gold, colors.goldContainer)
                                            }
                                        }
                                    }
                                }
                                val marketsObj = lc?.obj("markets")
                                if (marketsObj != null && marketsObj.isNotEmpty()) {
                                    Spacer(modifier = Modifier.height(10.dp))
                                    HorizontalDivider(color = colors.border)
                                    Spacer(modifier = Modifier.height(8.dp))
                                    marketsObj.entries.forEach { (market, elem) ->
                                        val mObj = elem as? JsonObject
                                        Text(
                                            text = market.uppercase(),
                                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                            color = colors.purple,
                                        )
                                        if (mObj != null) {
                                            ScalarKeyValueGrid(obj = mObj, maxPairs = 6)
                                        } else {
                                            Text(elem.displayText(), style = MaterialTheme.typography.bodySmall, color = colors.textSecondary)
                                        }
                                        Spacer(modifier = Modifier.height(6.dp))
                                    }
                                }
                            }
                        }

                        val fqPairsList = promo.fqReport?.arr("pairs").orEmpty()
                        item {
                            QoraSectionHeader(
                                title = "FactorQuant 配对与熔断",
                                trailing = {
                                    Text(
                                        text = "${fqPairsList.size} 组",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = colors.textTertiary,
                                    )
                                },
                            )
                        }
                        if (fqPairsList.isEmpty()) {
                            item {
                                QoraCard {
                                    Text("暂无配对报告", style = MaterialTheme.typography.bodySmall, color = colors.textSecondary)
                                }
                            }
                        } else {
                            items(fqPairsList.indices.toList(), key = { "fq_pair_$it" }) { idx ->
                                val obj = fqPairsList[idx] as? JsonObject
                                if (obj != null) {
                                    QoraCard {
                                        val title = obj.strVal("name")
                                            .ifBlank { obj.strVal("id") }
                                            .ifBlank { "配对 #${idx + 1}" }
                                        val status = obj.strVal("status")
                                            .ifBlank { obj.strVal("verdict") }
                                            .ifBlank { obj.strVal("state") }
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                            verticalAlignment = Alignment.CenterVertically,
                                        ) {
                                            Text(title, style = MaterialTheme.typography.titleSmall, color = colors.textPrimary, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                                            if (status.isNotBlank()) {
                                                val bad = status.contains("fail", true) || status.contains("break", true) || status.contains("halt", true)
                                                QoraBadge(
                                                    text = status,
                                                    textColor = if (bad) colors.red else colors.green,
                                                    backgroundColor = if (bad) colors.redContainer else colors.greenContainer,
                                                )
                                            }
                                        }
                                        Spacer(modifier = Modifier.height(6.dp))
                                        ScalarKeyValueGrid(obj = obj, maxPairs = 8)
                                    }
                                }
                            }
                        }
                    }
                }

                else -> {
                    val reviewsResp = state.codeReviews
                    if (reviewsResp == null || reviewsResp.reviews.isEmpty()) {
                        item {
                            QoraEmptyState(
                                title = "暂无代码审查记录",
                                message = "后端 docs/reviews/index.json 为空或尚未加载。",
                                icon = Icons.Rounded.AutoGraph,
                                actionLabel = "刷新",
                                onAction = onRefresh,
                            )
                        }
                    } else {
                        item {
                            Text(
                                text = "清单 v${reviewsResp.version} · 更新于 ${reviewsResp.updatedAt.ifBlank { "--" }} · 共 ${reviewsResp.reviews.size} 条",
                                style = MaterialTheme.typography.labelSmall,
                                color = colors.textTertiary,
                            )
                        }
                        items(reviewsResp.reviews, key = { it.id }) { entry ->
                            CodeReviewCard(entry = entry)
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun MarketQuantCard(
    title: String,
    zoo: JsonObject?,
    ensemble: JsonObject?,
    qlib: JsonObject?,
) {
    val colors = QoraTheme.colors
    QoraCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(text = title, style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
            val totalFactors = zoo?.intVal("factors_total")
            if (totalFactors != null) {
                QoraBadge(
                    text = "因子 $totalFactors",
                    textColor = colors.gold,
                    backgroundColor = colors.goldContainer,
                )
            }
        }

        if (zoo == null && ensemble == null && qlib == null) {
            Spacer(modifier = Modifier.height(6.dp))
            Text("暂无该市场数据", style = MaterialTheme.typography.bodySmall, color = colors.textTertiary)
            return@QoraCard
        }

        qlib?.let { qObj ->
            Spacer(modifier = Modifier.height(8.dp))
            Text("Qlib 摘要", style = MaterialTheme.typography.labelMedium, color = colors.purple)
            Spacer(modifier = Modifier.height(4.dp))
            ScalarKeyValueGrid(obj = qObj, maxPairs = 10)
        }

        ensemble?.let { eObj ->
            Spacer(modifier = Modifier.height(8.dp))
            HorizontalDivider(color = colors.border)
            Spacer(modifier = Modifier.height(6.dp))
            Text("Ensemble", style = MaterialTheme.typography.labelMedium, color = colors.green)
            Spacer(modifier = Modifier.height(4.dp))
            ScalarKeyValueGrid(obj = eObj, maxPairs = 6)
        }

        zoo?.let { zObj ->
            Spacer(modifier = Modifier.height(8.dp))
            HorizontalDivider(color = colors.border)
            Spacer(modifier = Modifier.height(6.dp))
            Text("Factor Zoo", style = MaterialTheme.typography.labelMedium, color = colors.textSecondary)
            Spacer(modifier = Modifier.height(4.dp))
            val zooPairs = listOfNotNull(
                zObj.intVal("factors_total")?.let { "总因子数" to it.toString() },
                zObj.intVal("factors_returned")?.let { "返回数" to it.toString() },
                zObj.strVal("updated_at").takeIf { it.isNotBlank() }?.let { "更新时间" to it.take(16) },
            )
            if (zooPairs.isNotEmpty()) {
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    zooPairs.forEach { (k, v) ->
                        QoraStatBlock(label = k, value = v, valueSize = 13.sp)
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ScalarKeyValueGrid(
    obj: JsonObject,
    maxPairs: Int = 8,
) {
    val entries = obj.entries
        .filter { (_, v) -> v is JsonPrimitive && v !is JsonNull }
        .take(maxPairs)

    if (entries.isEmpty()) {
        Text("无标量摘要字段", style = MaterialTheme.typography.labelSmall, color = QoraTheme.colors.textTertiary)
        return
    }

    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        entries.chunked(2).forEach { pair ->
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                pair.forEach { (k, v) ->
                    QoraStatBlock(
                        label = k,
                        value = v.displayText(),
                        valueSize = 12.sp,
                        modifier = Modifier.weight(1f),
                    )
                }
                if (pair.size == 1) {
                    Spacer(modifier = Modifier.weight(1f))
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CodeReviewCard(entry: CodeReviewEntry) {
    val colors = QoraTheme.colors
    QoraCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = entry.date.ifBlank { entry.id },
                style = QoraTheme.monoTabular(fontSize = 12.sp, color = colors.textTertiary),
            )
            entry.resolution?.status?.takeIf { it.isNotBlank() }?.let { status ->
                val resolved = status.contains("done", true) || status.contains("fix", true) || status.contains("closed", true)
                QoraBadge(
                    text = status,
                    textColor = if (resolved) colors.green else colors.warning,
                    backgroundColor = if (resolved) colors.greenContainer else colors.warningContainer,
                )
            }
        }
        Spacer(modifier = Modifier.height(4.dp))
        Text(
            text = entry.title.ifBlank { entry.titleEn.ifBlank { entry.id } },
            style = MaterialTheme.typography.titleSmall,
            color = colors.textPrimary,
        )
        if (entry.summary.isNotBlank()) {
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = entry.summary,
                style = MaterialTheme.typography.bodySmall,
                color = colors.textSecondary,
                maxLines = 4,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(modifier = Modifier.height(6.dp))
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            entry.findings?.let { f ->
                f.high?.let { QoraBadge("H $it", colors.red, colors.redContainer) }
                f.medium?.let { QoraBadge("M $it", colors.warning, colors.warningContainer) }
                f.low?.let { QoraBadge("L $it", colors.purple, colors.purpleContainer) }
                f.info?.let { QoraBadge("I $it", colors.textSecondary, colors.surfaceElevated) }
            }
            if (entry.kind.isNotBlank()) {
                QoraBadge(entry.kind, colors.gold, colors.goldContainer)
            }
        }
    }
}

private fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject

private fun JsonObject.arr(key: String): JsonArray? = this[key] as? JsonArray

private fun JsonObject.strVal(key: String): String =
    (this[key] as? JsonPrimitive)?.takeUnless { it is JsonNull }?.content.orEmpty()

private fun JsonObject.intVal(key: String): Int? =
    (this[key] as? JsonPrimitive)?.intOrNull

private fun JsonElement.displayText(): String = when (this) {
    is JsonNull -> "--"
    is JsonPrimitive -> {
        val d = doubleOrNull
        if (!isString && d != null) {
            if (d % 1.0 == 0.0 && kotlin.math.abs(d) < 1e9) d.toInt().toString()
            else String.format(Locale.US, "%.4f", d).trimEnd('0').trimEnd('.')
        } else {
            content.take(40)
        }
    }
    is JsonObject -> "{${size} fields}"
    is JsonArray -> "[$size items]"
}
