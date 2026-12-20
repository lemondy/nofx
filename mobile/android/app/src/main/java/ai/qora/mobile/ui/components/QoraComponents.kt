package ai.qora.mobile.ui.components

import ai.qora.mobile.ui.theme.QoraTheme
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Inbox
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.text.DecimalFormat
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.abs
import kotlin.math.roundToInt

@Immutable
data class EquityChartPoint(
    val label: String,
    val value: Double,
    val subLabel: String = "",
)

@Composable
fun QoraCard(
    modifier: Modifier = Modifier,
    elevated: Boolean = false,
    borderColor: Color = QoraTheme.colors.border,
    contentPadding: Dp = 14.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = QoraTheme.colors
    Surface(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        color = if (elevated) colors.surfaceElevated else colors.surface,
        border = BorderStroke(1.dp, borderColor),
    ) {
        Column(
            modifier = Modifier.padding(contentPadding),
            content = content,
        )
    }
}

@Composable
fun QoraBadge(
    text: String,
    textColor: Color,
    backgroundColor: Color,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .background(backgroundColor)
            .padding(horizontal = 7.dp, vertical = 2.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall.copy(
                fontWeight = FontWeight.SemiBold,
                color = textColor,
            ),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
fun QoraSectionHeader(
    title: String,
    modifier: Modifier = Modifier,
    trailing: (@Composable () -> Unit)? = null,
) {
    Row(
        modifier = modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            color = QoraTheme.colors.textPrimary,
        )
        trailing?.invoke()
    }
}

@Composable
fun QoraStatBlock(
    label: String,
    value: String,
    modifier: Modifier = Modifier,
    valueColor: Color = QoraTheme.colors.textPrimary,
    valueSize: TextUnit = 15.sp,
    subtitle: String? = null,
) {
    val colors = QoraTheme.colors
    Column(modifier = modifier) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = colors.textSecondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(modifier = Modifier.height(3.dp))
        Text(
            text = value,
            style = QoraTheme.monoTabular(
                fontSize = valueSize,
                fontWeight = FontWeight.SemiBold,
                color = valueColor,
            ),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (!subtitle.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(2.dp))
            Text(
                text = subtitle,
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
fun QoraPnLText(
    value: Double,
    modifier: Modifier = Modifier,
    isPercent: Boolean = false,
    fontSize: TextUnit = 14.sp,
    fontWeight: FontWeight = FontWeight.SemiBold,
    showPlus: Boolean = true,
) {
    val colors = QoraTheme.colors
    val color = when {
        value > 1e-9 -> colors.green
        value < -1e-9 -> colors.red
        else -> colors.textSecondary
    }
    val text = if (isPercent) {
        formatPct(value, showPlus = showPlus)
    } else {
        formatSignedUsd(value, showPlus = showPlus)
    }
    Text(
        text = text,
        modifier = modifier,
        style = QoraTheme.monoTabular(
            fontSize = fontSize,
            fontWeight = fontWeight,
            color = color,
        ),
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
fun QoraProgressBar(
    ratio: Float,
    color: Color,
    modifier: Modifier = Modifier,
    height: Dp = 6.dp,
) {
    val clamped = ratio.coerceIn(0f, 1f)
    Box(
        modifier = modifier
            .fillMaxWidth()
            .height(height)
            .clip(RoundedCornerShape(999.dp))
            .background(QoraTheme.colors.surfaceElevated),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth(clamped)
                .height(height)
                .clip(RoundedCornerShape(999.dp))
                .background(color),
        )
    }
}

@Composable
fun QoraStaleBanner(
    cachedAt: String? = null,
    message: String = "当前显示的是缓存数据（实时查询超时）",
    modifier: Modifier = Modifier,
) {
    val colors = QoraTheme.colors
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(colors.warningContainer)
            .border(1.dp, colors.warning.copy(alpha = 0.45f), RoundedCornerShape(10.dp))
            .padding(horizontal = 12.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = Icons.Rounded.WarningAmber,
            contentDescription = null,
            tint = colors.warning,
            modifier = Modifier.size(16.dp),
        )
        Spacer(modifier = Modifier.width(8.dp))
        Text(
            text = if (cachedAt.isNullOrBlank()) message else "$message · ${formatIsoShort(cachedAt)}",
            style = MaterialTheme.typography.bodySmall,
            color = colors.warning,
        )
    }
}

@Composable
fun QoraErrorBanner(
    message: String,
    modifier: Modifier = Modifier,
) {
    val colors = QoraTheme.colors
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(colors.redContainer)
            .border(1.dp, colors.red.copy(alpha = 0.45f), RoundedCornerShape(10.dp))
            .padding(horizontal = 12.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = Icons.Rounded.WarningAmber,
            contentDescription = null,
            tint = colors.red,
            modifier = Modifier.size(16.dp),
        )
        Spacer(modifier = Modifier.width(8.dp))
        Text(
            text = message,
            style = MaterialTheme.typography.bodySmall,
            color = colors.red,
        )
    }
}

@Composable
fun QoraEmptyState(
    title: String,
    message: String,
    modifier: Modifier = Modifier,
    icon: ImageVector = Icons.Rounded.Inbox,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    val colors = QoraTheme.colors
    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 24.dp, vertical = 32.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = colors.textTertiary,
            modifier = Modifier.size(36.dp),
        )
        Spacer(modifier = Modifier.height(10.dp))
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            color = colors.textPrimary,
            textAlign = TextAlign.Center,
        )
        Spacer(modifier = Modifier.height(4.dp))
        Text(
            text = message,
            style = MaterialTheme.typography.bodySmall,
            color = colors.textSecondary,
            textAlign = TextAlign.Center,
        )
        if (!actionLabel.isNullOrBlank() && onAction != null) {
            Spacer(modifier = Modifier.height(14.dp))
            Button(
                onClick = onAction,
                colors = ButtonDefaults.buttonColors(
                    containerColor = colors.gold,
                    contentColor = Color(0xFF14181D),
                ),
            ) {
                Text(text = actionLabel)
            }
        }
    }
}

@Composable
fun QoraEquityChart(
    points: List<EquityChartPoint>,
    modifier: Modifier = Modifier,
    chartHeight: Dp = 180.dp,
    baselineValue: Double? = null,
    valueFormatter: (Double) -> String = ::formatUsd,
    accentColor: Color? = null,
) {
    val colors = QoraTheme.colors
    if (points.isEmpty()) {
        Box(
            modifier = modifier
                .fillMaxWidth()
                .height(chartHeight),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = "暂无权益曲线数据",
                style = MaterialTheme.typography.bodySmall,
                color = colors.textTertiary,
            )
        }
        return
    }

    val firstVal = points.first().value
    val lastVal = points.last().value
    val reference = baselineValue ?: firstVal
    val lineColor = accentColor ?: if (lastVal >= reference) colors.green else colors.red

    val minData = points.minOf { it.value }
    val maxData = points.maxOf { it.value }
    val rawMin = if (baselineValue != null) minOf(minData, baselineValue) else minData
    val rawMax = if (baselineValue != null) maxOf(maxData, baselineValue) else maxData
    val span = (rawMax - rawMin).let { if (it < 1e-6) maxOf(abs(rawMax) * 0.02, 1.0) else it }
    val pad = span * 0.08
    val yMin = rawMin - pad
    val yMax = rawMax + pad
    val yRange = (yMax - yMin).coerceAtLeast(1e-6)

    var selectedIndex by remember(points) { mutableStateOf<Int?>(null) }
    val activePoint = selectedIndex?.let { idx -> points.getOrNull(idx) }

    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = valueFormatter(activePoint?.value ?: lastVal),
                style = QoraTheme.monoTabular(
                    fontSize = 14.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = if (activePoint != null) colors.textPrimary else lineColor,
                ),
            )
            Text(
                text = buildString {
                    val shown = activePoint ?: points.last()
                    append(shown.label)
                    if (shown.subLabel.isNotBlank()) {
                        append(" · ")
                        append(shown.subLabel)
                    }
                },
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(modifier = Modifier.height(6.dp))

        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(chartHeight),
        ) {
            Canvas(
                modifier = Modifier
                    .fillMaxSize()
                    .pointerInput(points) {
                        detectTapGestures(
                            onTap = { offset ->
                                selectedIndex = nearestIndex(offset.x, size.width.toFloat(), points.size)
                            },
                            onLongPress = {
                                selectedIndex = null
                            },
                        )
                    }
                    .pointerInput(points) {
                        detectHorizontalDragGestures(
                            onDragEnd = { selectedIndex = null },
                            onDragCancel = { selectedIndex = null },
                            onHorizontalDrag = { change, _ ->
                                change.consume()
                                selectedIndex = nearestIndex(change.position.x, size.width.toFloat(), points.size)
                            },
                        )
                    },
            ) {
                val w = size.width
                val h = size.height
                val topPad = 6.dp.toPx()
                val bottomPad = 6.dp.toPx()
                val usableH = (h - topPad - bottomPad).coerceAtLeast(1f)

                fun yFor(value: Double): Float {
                    val norm = ((value - yMin) / yRange).toFloat().coerceIn(0f, 1f)
                    return topPad + usableH * (1f - norm)
                }

                fun xFor(index: Int): Float {
                    if (points.size <= 1) return w / 2f
                    return (index.toFloat() / (points.size - 1).toFloat()) * w
                }

                // Subtle horizontal grid lines
                val gridEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f), 0f)
                for (step in 0..2) {
                    val y = topPad + usableH * (step / 2f)
                    drawLine(
                        color = colors.border.copy(alpha = 0.65f),
                        start = Offset(0f, y),
                        end = Offset(w, y),
                        strokeWidth = 1.dp.toPx(),
                        pathEffect = gridEffect,
                    )
                }

                // Baseline reference line
                baselineValue?.let { base ->
                    val baseY = yFor(base)
                    drawLine(
                        color = colors.textTertiary.copy(alpha = 0.55f),
                        start = Offset(0f, baseY),
                        end = Offset(w, baseY),
                        strokeWidth = 1.dp.toPx(),
                        pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 6f), 0f),
                    )
                }

                if (points.size == 1) {
                    val pt = Offset(xFor(0), yFor(points.first().value))
                    drawCircle(color = lineColor, radius = 5.dp.toPx(), center = pt)
                    return@Canvas
                }

                val linePath = Path()
                val areaPath = Path()
                points.forEachIndexed { idx, point ->
                    val x = xFor(idx)
                    val y = yFor(point.value)
                    if (idx == 0) {
                        linePath.moveTo(x, y)
                        areaPath.moveTo(x, h - bottomPad)
                        areaPath.lineTo(x, y)
                    } else {
                        linePath.lineTo(x, y)
                        areaPath.lineTo(x, y)
                    }
                }
                areaPath.lineTo(xFor(points.lastIndex), h - bottomPad)
                areaPath.close()

                drawPath(
                    path = areaPath,
                    brush = Brush.verticalGradient(
                        colors = listOf(
                            lineColor.copy(alpha = 0.28f),
                            lineColor.copy(alpha = 0.01f),
                        ),
                        startY = topPad,
                        endY = h - bottomPad,
                    ),
                )

                drawPath(
                    path = linePath,
                    color = lineColor,
                    style = Stroke(
                        width = 2.dp.toPx(),
                        cap = StrokeCap.Round,
                        join = StrokeJoin.Round,
                    ),
                )

                val selIdx = selectedIndex
                if (selIdx != null && selIdx in points.indices) {
                    val sx = xFor(selIdx)
                    val sy = yFor(points[selIdx].value)
                    drawLine(
                        color = colors.textSecondary.copy(alpha = 0.55f),
                        start = Offset(sx, topPad),
                        end = Offset(sx, h - bottomPad),
                        strokeWidth = 1.dp.toPx(),
                        pathEffect = gridEffect,
                    )
                    drawCircle(
                        color = colors.surface,
                        radius = 6.dp.toPx(),
                        center = Offset(sx, sy),
                    )
                    drawCircle(
                        color = lineColor,
                        radius = 4.dp.toPx(),
                        center = Offset(sx, sy),
                    )
                } else {
                    val lastX = xFor(points.lastIndex)
                    val lastY = yFor(points.last().value)
                    drawCircle(
                        color = lineColor,
                        radius = 3.5.dp.toPx(),
                        center = Offset(lastX, lastY),
                    )
                }
            }

            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(vertical = 4.dp),
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = valueFormatter(rawMax),
                    style = QoraTheme.monoTabular(fontSize = 10.sp, color = colors.textTertiary),
                )
                Text(
                    text = valueFormatter(rawMin),
                    style = QoraTheme.monoTabular(fontSize = 10.sp, color = colors.textTertiary),
                )
            }
        }

        Spacer(modifier = Modifier.height(4.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = points.first().label,
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
            )
            if (points.size > 2) {
                Text(
                    text = "拖动查看点位",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.textTertiary.copy(alpha = 0.7f),
                )
            }
            Text(
                text = points.last().label,
                style = MaterialTheme.typography.labelSmall,
                color = colors.textTertiary,
            )
        }
    }
}

private fun nearestIndex(touchX: Float, width: Float, count: Int): Int {
    if (count <= 1 || width <= 0f) return 0
    val ratio = (touchX / width).coerceIn(0f, 1f)
    return (ratio * (count - 1)).roundToInt().coerceIn(0, count - 1)
}

private val USD_FORMAT = DecimalFormat("#,##0.00")
private val USD_COMPACT_FORMAT = DecimalFormat("#,##0.0")
private val SHANGHAI_ZONE = ZoneId.of("Asia/Shanghai")
private val SHORT_DATE_TIME = DateTimeFormatter.ofPattern("MM-dd HH:mm", Locale.US)
private val SHORT_TIME = DateTimeFormatter.ofPattern("HH:mm:ss", Locale.US)

fun formatUsd(value: Double): String {
    if (!value.isFinite()) return "--"
    val absText = USD_FORMAT.format(abs(value))
    return if (value < -1e-9) "-\$$absText" else "\$$absText"
}

fun formatSignedUsd(value: Double, showPlus: Boolean = true): String {
    if (!value.isFinite()) return "--"
    val absText = if (abs(value) >= 10000.0) {
        USD_COMPACT_FORMAT.format(abs(value))
    } else {
        USD_FORMAT.format(abs(value))
    }
    return when {
        value > 1e-9 && showPlus -> "+\$$absText"
        value < -1e-9 -> "-\$$absText"
        else -> "\$$absText"
    }
}

fun formatPct(value: Double, showPlus: Boolean = true, decimals: Int = 2): String {
    if (!value.isFinite()) return "--"
    val formatted = String.format(Locale.US, "%.${decimals}f%%", abs(value))
    val sign = when {
        value > 1e-9 && showPlus -> "+"
        value < -1e-9 -> "-"
        else -> ""
    }
    return "$sign$formatted"
}

fun formatPrice(value: Double): String {
    if (!value.isFinite() || value == 0.0) return "--"
    val a = abs(value)
    val fmt = when {
        a >= 1000.0 -> "%,.2f"
        a >= 1.0 -> "%,.4f"
        a >= 0.01 -> "%.5f"
        else -> "%.6f"
    }
    return String.format(Locale.US, fmt, value)
}

fun formatQty(value: Double): String {
    if (!value.isFinite()) return "--"
    val a = abs(value)
    val fmt = when {
        a >= 100.0 -> "%,.2f"
        a >= 1.0 -> "%.3f"
        else -> "%.5f"
    }
    return String.format(Locale.US, fmt, value).trimEnd('0').trimEnd('.')
}

fun formatDurationMinutes(minutes: Int): String {
    if (minutes <= 0) return "0m"
    val days = minutes / (60 * 24)
    val hours = (minutes % (60 * 24)) / 60
    val mins = minutes % 60
    return buildString {
        if (days > 0) append("${days}d ")
        if (hours > 0 || days > 0) append("${hours}h ")
        append("${mins}m")
    }.trim()
}

fun formatIsoShort(iso: String): String {
    if (iso.isBlank()) return "--"
    return runCatching {
        val instant = runCatching { Instant.parse(iso) }
            .getOrElse { OffsetDateTime.parse(iso).toInstant() }
        SHORT_DATE_TIME.format(instant.atZone(SHANGHAI_ZONE))
    }.getOrElse {
        iso.replace("T", " ").take(16)
    }
}

fun formatIsoTimeOnly(iso: String): String {
    if (iso.isBlank()) return "--"
    return runCatching {
        val instant = runCatching { Instant.parse(iso) }
            .getOrElse { OffsetDateTime.parse(iso).toInstant() }
        SHORT_TIME.format(instant.atZone(SHANGHAI_ZONE))
    }.getOrElse {
        iso.substringAfter("T", iso).take(8)
    }
}

fun formatEpochMillisShort(epochMs: Long): String {
    if (epochMs <= 0L) return "--"
    return SHORT_DATE_TIME.format(Instant.ofEpochMilli(epochMs).atZone(SHANGHAI_ZONE))
}
