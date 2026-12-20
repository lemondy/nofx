package ai.qora.mobile.ui.screens

import ai.qora.mobile.data.network.DiscoveredServer
import ai.qora.mobile.data.network.QoraApiClient
import ai.qora.mobile.ui.ConnectionUiState
import ai.qora.mobile.ui.components.QoraBadge
import ai.qora.mobile.ui.components.QoraCard
import ai.qora.mobile.ui.components.QoraErrorBanner
import ai.qora.mobile.ui.components.formatIsoShort
import ai.qora.mobile.ui.theme.QoraTheme
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Dns
import androidx.compose.material.icons.rounded.Lan
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Visibility
import androidx.compose.material.icons.rounded.VisibilityOff
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

@Composable
fun ConnectionScreen(
    state: ConnectionUiState,
    discoveredServers: List<DiscoveredServer>,
    isScanning: Boolean,
    nsdError: String?,
    onServerUrlChange: (String) -> Unit,
    onEmailChange: (String) -> Unit,
    onSelectServer: (DiscoveredServer) -> Unit,
    onStartScan: () -> Unit,
    onStopScan: () -> Unit,
    onCheckHealth: () -> Unit,
    onLogin: (String) -> Unit,
) {
    val colors = QoraTheme.colors
    var password by remember { mutableStateOf("") }
    var passwordVisible by remember { mutableStateOf(false) }
    val showRawHttpWarning = remember(state.serverUrlInput) {
        QoraApiClient.isRawIpv4HttpUrl(state.serverUrlInput)
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(colors.background)
            .safeDrawingPadding()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        // Brand header
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(44.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(colors.goldContainer),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "Q",
                    style = MaterialTheme.typography.headlineSmall.copy(
                        color = colors.gold,
                        fontWeight = FontWeight.Bold,
                    ),
                )
            }
            Column {
                Text(
                    text = "Qora Mobile",
                    style = MaterialTheme.typography.headlineSmall,
                    color = colors.textPrimary,
                )
                Text(
                    text = "原生交易控制台 · 连接自托管服务",
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.textSecondary,
                )
            }
        }

        // LAN Discovery card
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
                    Text(
                        text = "局域网自动发现 (_qora._tcp.)",
                        style = MaterialTheme.typography.titleSmall,
                        color = colors.textPrimary,
                    )
                }
                TextButton(
                    onClick = { if (isScanning) onStopScan() else onStartScan() },
                ) {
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
                            modifier = Modifier.size(16.dp),
                            tint = colors.gold,
                        )
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("扫描", color = colors.gold)
                    }
                }
            }

            if (!nsdError.isNullOrBlank()) {
                Spacer(modifier = Modifier.height(6.dp))
                Text(
                    text = nsdError,
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.warning,
                )
            }

            if (discoveredServers.isEmpty()) {
                Spacer(modifier = Modifier.height(6.dp))
                Text(
                    text = if (isScanning) "正在搜索同一局域网中的 Qora 服务…" else "未发现局域网服务，可手动填写地址",
                    style = MaterialTheme.typography.bodySmall,
                    color = colors.textTertiary,
                )
            } else {
                Spacer(modifier = Modifier.height(8.dp))
                discoveredServers.forEachIndexed { idx, server ->
                    if (idx > 0) {
                        HorizontalDivider(
                            modifier = Modifier.padding(vertical = 6.dp),
                            color = colors.border,
                        )
                    }
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .clickable { onSelectServer(server) }
                            .padding(vertical = 6.dp, horizontal = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = server.serviceName,
                                style = MaterialTheme.typography.titleSmall,
                                color = colors.textPrimary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = server.url,
                                style = QoraTheme.monoTabular(
                                    fontSize = MaterialTheme.typography.bodySmall.fontSize,
                                    fontWeight = FontWeight.Normal,
                                    color = colors.textSecondary,
                                ),
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        QoraBadge(
                            text = "选择",
                            textColor = colors.gold,
                            backgroundColor = colors.goldContainer,
                        )
                    }
                }
            }
        }

        // Server & Health Check card
        QoraCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    imageVector = Icons.Rounded.Dns,
                    contentDescription = null,
                    tint = colors.textSecondary,
                    modifier = Modifier.size(18.dp),
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = "服务器地址",
                    style = MaterialTheme.typography.titleSmall,
                    color = colors.textPrimary,
                )
            }
            Spacer(modifier = Modifier.height(10.dp))
            OutlinedTextField(
                value = state.serverUrlInput,
                onValueChange = onServerUrlChange,
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
                placeholder = { Text("https://qora.example.ts.net 或 http://host.local:8080") },
                keyboardOptions = KeyboardOptions(
                    keyboardType = KeyboardType.Uri,
                    imeAction = ImeAction.Next,
                ),
            )

            if (showRawHttpWarning) {
                Spacer(modifier = Modifier.height(8.dp))
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(colors.warningContainer)
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        imageVector = Icons.Rounded.WarningAmber,
                        contentDescription = null,
                        tint = colors.warning,
                        modifier = Modifier.size(15.dp),
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text(
                        text = "Android 默认仅允许 HTTPS 及 .local/.ts.net 明文；纯 IPv4 HTTP 需在 network_security_config.xml 添加该地址。",
                        style = MaterialTheme.typography.labelSmall,
                        color = colors.warning,
                    )
                }
            }

            Spacer(modifier = Modifier.height(10.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                OutlinedButton(
                    onClick = onCheckHealth,
                    enabled = !state.isCheckingHealth && state.serverUrlInput.isNotBlank(),
                ) {
                    if (state.isCheckingHealth) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(14.dp),
                            strokeWidth = 2.dp,
                            color = colors.gold,
                        )
                        Spacer(modifier = Modifier.width(6.dp))
                    }
                    Text("健康检查")
                }

                state.health?.let { health ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = Icons.Rounded.CheckCircle,
                            contentDescription = null,
                            tint = colors.green,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(modifier = Modifier.width(4.dp))
                        Text(
                            text = "${health.status.uppercase()} · ${formatIsoShort(health.time)}",
                            style = MaterialTheme.typography.labelMedium,
                            color = colors.green,
                        )
                    }
                }
            }

            if (!state.healthError.isNullOrBlank()) {
                Spacer(modifier = Modifier.height(8.dp))
                QoraErrorBanner(message = state.healthError)
            }
        }

        // Credentials card
        QoraCard {
            Text(
                text = "账号登录",
                style = MaterialTheme.typography.titleSmall,
                color = colors.textPrimary,
            )
            Spacer(modifier = Modifier.height(10.dp))
            OutlinedTextField(
                value = state.emailInput,
                onValueChange = onEmailChange,
                modifier = Modifier.fillMaxWidth(),
                label = { Text("邮箱") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(
                    keyboardType = KeyboardType.Email,
                    imeAction = ImeAction.Next,
                ),
            )
            Spacer(modifier = Modifier.height(10.dp))
            OutlinedTextField(
                value = password,
                onValueChange = { password = it },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("密码") },
                singleLine = true,
                visualTransformation = if (passwordVisible) {
                    VisualTransformation.None
                } else {
                    PasswordVisualTransformation()
                },
                trailingIcon = {
                    IconButton(onClick = { passwordVisible = !passwordVisible }) {
                        Icon(
                            imageVector = if (passwordVisible) {
                                Icons.Rounded.VisibilityOff
                            } else {
                                Icons.Rounded.Visibility
                            },
                            contentDescription = if (passwordVisible) "隐藏密码" else "显示密码",
                        )
                    }
                },
                keyboardOptions = KeyboardOptions(
                    keyboardType = KeyboardType.Password,
                    imeAction = ImeAction.Done,
                ),
                keyboardActions = KeyboardActions(
                    onDone = {
                        if (!state.isLoggingIn) onLogin(password)
                    },
                ),
            )

            if (!state.error.isNullOrBlank()) {
                Spacer(modifier = Modifier.height(10.dp))
                QoraErrorBanner(message = state.error)
            }

            Spacer(modifier = Modifier.height(14.dp))
            Button(
                onClick = { onLogin(password) },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp),
                enabled = !state.isLoggingIn,
                shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = colors.gold,
                    contentColor = Color(0xFF14181D),
                ),
            ) {
                if (state.isLoggingIn) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(18.dp),
                        strokeWidth = 2.dp,
                        color = Color(0xFF14181D),
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text("正在登录…", fontWeight = FontWeight.SemiBold)
                } else {
                    Text("连接并登录", fontWeight = FontWeight.SemiBold)
                }
            }
        }

        Text(
            text = "JWT 凭证通过 Android EncryptedSharedPreferences (AES-256) 本地加密保存。",
            style = MaterialTheme.typography.labelSmall,
            color = colors.textTertiary,
        )
    }
}
