# Qora Mobile（原生 iOS & Android 客户端）

本目录包含两套**纯原生**手机客户端（**无 WebView / 无浏览器套壳**），用于在 PC/Mac 启动 Qora 后端时，在手机上实时查看资金总览、交易员状态、持仓/盈亏/历史平仓、风控状态、AI 决策日志、因子/Qlib/晋级状态与推送历史，并提供**带二次确认**的启停交易员与强平操作。

---

## 目录结构

- **`ios/`**（SwiftUI + Swift Charts，iOS 17+，零第三方依赖，已在本机 Xcode 26.1.1 编译与单测验证）
  - `QoraCore/`：独立 Swift Package（数据模型、`QoraAPIClient`、Bonjour `_qora._tcp` 发现、Keychain JWT 存储、ViewModel 与单元测试）。
  - `QoraMobile/`：SwiftUI 原生界面（总览 / 交易员 / 动态 / 量化 / 设置）与 `QoraMobile.xcodeproj`。
- **`android/`**（Kotlin + Jetpack Compose + Material 3，minSdk 26，零 WebView）
  - 与 iOS 完全对齐的 DTO、OkHttp/Coroutines API 客户端、`NsdManager` 自动发现、`EncryptedSharedPreferences`、原生 `Canvas` 权益曲线与二次确认操作。
  - **构建说明**：当前开发 Mac 未安装 Android SDK / Gradle / Android Studio，因此 Android 工程需在装有 Android Studio（JDK 17+ / SDK 35）的机器上同步 Gradle 后编译。

---

## 第一步：让手机连上 PC/Mac 上运行的 Qora

Qora 后端默认监听 `127.0.0.1:8080`（仅本机访问）。**不要修改默认安全边界**；需要手机连接时使用以下任一方式：

### 方式 A：同一局域网 Wi-Fi（带 Bonjour 自动发现）

```bash
chmod +x scripts/start-mobile-lan.sh
HTTPS_PROXY=http://127.0.0.1:7890 ./scripts/start-mobile-lan.sh
```

- 会打印局域网地址（例如 `http://192.168.1.20:8080`）并通过 macOS 内置 `dns-sd` 广播 `_qora._tcp.`；
- 手机打开 Qora Mobile 后即可在登录页一键选中自动发现的 Mac，或手动填入地址。
- 注：若通过 `Qora.app` 桌面端运行，默认监听 `127.0.0.1:18080+`（仅本机）；如需手机访问，请使用上述脚本或通过 Tailscale `serve` 转发 `18080`。

### 方式 B：外网 / 异地推荐 — Tailscale（加密通道）

```bash
# 在 Mac 上把本机 8080（或 Qora.app 的 18080）仅暴露给自己的 Tailnet：
tailscale serve https / http://127.0.0.1:8080
```

在手机安装 Tailscale 并登录后，填写 `https://<mac-name>.<tailnet>.ts.net` 即可安全连接。

---

## 第二步：运行 iOS 客户端（Xcode）

```bash
# 1. 运行 QoraCore 单元测试
cd mobile/ios/QoraCore && swift test

# 2. 用 Xcode 打开 App 工程
open mobile/ios/QoraMobile.xcodeproj
```

- **真机安装**：在 Xcode `Signing & Capabilities` 选择你的 Apple ID / Team，连接 iPhone，选择真机点击 Run；首次启动允许「本地网络」权限以支持 Bonjour 与局域网直连。
- **命令行无签名编译校验**：

```bash
xcodebuild -project mobile/ios/QoraMobile.xcodeproj -scheme QoraMobile \
  -destination 'generic/platform=iOS' -configuration Debug CODE_SIGNING_ALLOWED=NO build
```

---

## 第三步：运行 Android 客户端（Android Studio）

1. 使用 **Android Studio**（Ladybug / 2024+，含 JDK 17、Android SDK 35）打开 `mobile/android/`。
2. 等待 Gradle Sync 拉取依赖（Compose BOM、OkHttp、kotlinx-serialization、Security Crypto）。
3. 连接 Android 手机或模拟器点击 Run。

---

## 安全说明

- 手机端 JWT 仅存储在 **iOS Keychain**（`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`）与 **Android EncryptedSharedPreferences**（Keystore）。
- 启停交易员与平仓按钮均需经过原生**二次确认弹窗**（显示交易员名 / 币种 / 方向）。
- 请勿将 Qora HTTP 端口直接暴露到公网；远程访问务必使用 **Tailscale / WireGuard / HTTPS 反向代理**。
- 手机端沿用 Qora 后端实际 API 字段（如期货空仓时 `/api/positions` 返回 `null`、`/api/decisions/latest`、`X-NOFX-Stale` 缓存快照提示等）。
