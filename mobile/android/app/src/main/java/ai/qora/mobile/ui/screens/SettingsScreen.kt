package ai.qora.mobile.ui.screens

import ai.qora.mobile.data.network.DiscoveredServer
import ai.qora.mobile.data.storage.AppearanceMode
import ai.qora.mobile.ui.QoraUiState
import ai.qora.mobile.ui.components.QoraBadge
import ai.qora.mobile.ui.components.QoraCard
import ai.qora.mobile.ui.theme.QoraTheme
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Lan
import androidx.compose.material.icons.rounded.Logout
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    state: QoraUiState,
    discoveredServers: List<DiscoveredServer>,
    isScanning: Boolean,
    onStartScan: () -> Unit,
    onStopScan: () -> Unit,
    onRefreshIntervalChange: (Int) -> Unit,
    onAppearanceModeChange: (AppearanceMode) -> Unit,
    onSwitchServer: (DiscoveredServer) -> Unit,
    onLogout: () -> Unit,
) {
    val colors = QoraTheme.colors
    var showLogoutDialog by remember { mutableStateOf(false) }
    var pendingSwitchServer by remember { mutableStateOf<DiscoveredServer?>(null) }
    val intervalOptions = listOf(0 to "关闭", 10 to "10s", 15 to "15s", 30 to "30s", 60 to "60s")

    pendingSwitchServer?.let { target ->
        AlertDialog(
            onDismissRequest = { pendingSwitchServer = null },
            title = { Text("切换服务器？") },
            text = {
                Text("将退出当前登录并预填「${target.serviceName}」(${target.url})，随后重新登录。")
            },
            confirmButton = {
                Button(
                    onClick = {
                        pendingSwitchServer = null
                        onSwitchServer(target)
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = colors.gold,
                        contentColor = Color(0xFF0B0E11),
                    ),
                ) {
                    Text("确认切换", fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { pendingSwitchServer = null }) { Text("取消") }
            },
        )
    }

    if (showLogoutDialog) {
        AlertDialog(
            onDismissRequest = { showLogoutDialog = false },
            title = { Text("退出登录？") },
            text = { Text("退出后将清除本地加密保存的 JWT 凭证，并回到服务器连接页面。") },
            confirmButton = {
                Button(
                    onClick = {
                        showLogoutDialog = false
                        onLogout()
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = colors.red,
                        contentColor = Color(0xFF0B0E11),
                    ),
                ) {
                    Text("确认退出", fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { showLogoutDialog = false }) { Text("取消") }
            },
        )
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Text(
                text = "设置",
                style = MaterialTheme.typography.headlineSmall,
                color = colors.textPrimary,
            )
        }

        // Connection & Account
        item {
            QoraCard {
                Text("连接信息", style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
                Spacer(modifier = Modifier.height(10.dp))
                SettingRow(label = "服务器", value = state.serverUrl.ifBlank { "未配置" })
                HorizontalDivider(modifier = Modifier.padding(vertical = 8.dp), color = colors.border)
                SettingRow(label = "账号", value = state.userEmail.ifBlank { "--" })
            }
        }

        // NSD Re-scan
        item {
            QoraCard {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = Icons.Rounded.Lan,
                            contentDescription = null,
                            tint = colors.gold,
                            modifier = Modifier.size(18.dp),
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text("局域网服务扫描", style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
                    }
                    TextButton(onClick = { if (isScanning) onStopScan() else onStartScan() }) {
                        if (isScanning) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(14.dp),
                                strokeWidth = 2.dp,
                                color = colors.gold,
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text("停止", color = colors.textSecondary)
                        } else {
                            Icon(
                                imageVector = Icons.Rounded.Refresh,
                                contentDescription = null,
                                tint = colors.gold,
                                modifier = Modifier.size(16.dp),
                            )
                            Spacer(modifier = Modifier.width(4.dp))
                            Text("重新扫描", color = colors.gold)
                        }
                    }
                }
                Spacer(modifier = Modifier.height(4.dp))
                if (discoveredServers.isEmpty()) {
                    Text(
                        text = if (isScanning) "正在扫描 _qora._tcp. 服务…" else "点击重新扫描以发现同一局域网下的 Qora 实例",
                        style = MaterialTheme.typography.bodySmall,
                        color = colors.textTertiary,
                    )
                } else {
                    discoveredServers.forEach { server ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { pendingSwitchServer = server }
                                .padding(vertical = 6.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(server.serviceName, style = MaterialTheme.typography.bodyMedium, color = colors.textPrimary)
                                Text(
                                    server.url,
                                    style = QoraTheme.monoTabular(fontSize = MaterialTheme.typography.labelSmall.fontSize, color = colors.textSecondary),
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            QoraBadge("切换", colors.gold, colors.goldContainer)
                        }
                    }
                }
            }
        }

        // Auto refresh interval
        item {
            QoraCard {
                Text("自动刷新频率", style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "应用切入后台时自动暂停轮询，节省电量与流量。",
                    style = MaterialTheme.typography.labelSmall,
                    color = colors.textTertiary,
                )
                Spacer(modifier = Modifier.height(10.dp))
                SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                    intervalOptions.forEachIndexed { idx, (sec, label) ->
                        SegmentedButton(
                            selected = state.refreshIntervalSeconds == sec,
                            onClick = { onRefreshIntervalChange(sec) },
                            shape = SegmentedButtonDefaults.itemShape(idx, intervalOptions.size),
                            label = { Text(label, maxLines = 1) },
                        )
                    }
                }
            }
        }

        // Appearance Mode
        item {
            QoraCard {
                Text("外观主题", style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
                Spacer(modifier = Modifier.height(10.dp))
                val modes = AppearanceMode.entries
                SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                    modes.forEachIndexed { idx, mode ->
                        SegmentedButton(
                            selected = state.appearanceMode == mode,
                            onClick = { onAppearanceModeChange(mode) },
                            shape = SegmentedButtonDefaults.itemShape(idx, modes.size),
                            label = { Text(mode.label, maxLines = 1) },
                        )
                    }
                }
            }
        }

        // App info
        item {
            QoraCard {
                Text("关于", style = MaterialTheme.typography.titleMedium, color = colors.textPrimary)
                Spacer(modifier = Modifier.height(8.dp))
                SettingRow(label = "应用", value = "Qora Mobile (Android Native)")
                HorizontalDivider(modifier = Modifier.padding(vertical = 8.dp), color = colors.border)
                SettingRow(label = "技术栈", value = "Kotlin · Jetpack Compose · Material 3")
                HorizontalDivider(modifier = Modifier.padding(vertical = 8.dp), color = colors.border)
                SettingRow(label = "版本", value = "1.0.0")
            }
        }

        // Logout button
        item {
            OutlinedButton(
                onClick = { showLogoutDialog = true },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp),
                shape = RoundedCornerShape(12.dp),
            ) {
                Icon(
                    imageVector = Icons.Rounded.Logout,
                    contentDescription = null,
                    tint = colors.red,
                    modifier = Modifier.size(18.dp),
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text("退出登录 / 切换服务器", color = colors.red, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

@Composable
private fun SettingRow(label: String, value: String) {
    val colors = QoraTheme.colors
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(text = label, style = MaterialTheme.typography.bodySmall, color = colors.textSecondary)
        Spacer(modifier = Modifier.width(12.dp))
        Text(
            text = value,
            style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
            color = colors.textPrimary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}
