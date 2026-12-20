import SwiftUI
import QoraCore

struct SettingsView: View {
    @EnvironmentObject private var session: AppSession
    @State private var showLogoutConfirm = false
    @State private var urlDraft = ""
    @State private var statusMessage: String?

    var body: some View {
        NavigationStack {
            ZStack {
                QoraTheme.bg.ignoresSafeArea()
                Form {
                    Section("账户与连接") {
                        LabeledContent("登录邮箱", value: session.userEmail ?? "—")
                        LabeledContent("当前服务", value: session.activeServerURL?.absoluteString ?? "—")
                        HStack {
                            Text("服务状态")
                            Spacer()
                            if let healthy = session.isHealthy {
                                QoraBadge(healthy ? "在线" : "离线/异常", tone: healthy ? .up : .down)
                            } else {
                                QoraBadge("未检测", tone: .neutral)
                            }
                        }
                        Button("检测连接") {
                            Task { await session.checkHealth() }
                        }
                    }

                    Section("切换服务器地址（LAN / Tailscale）") {
                        TextField("http://192.168.1.20:8080", text: $urlDraft)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)
                            .qoraNumeric()
                        Button("保存并检测") {
                            Task {
                                let ok = await session.updateServerURL(urlDraft)
                                statusMessage = ok ? "已连接新地址" : (session.authError ?? "连接失败")
                            }
                        }
                        if let statusMessage {
                            Text(statusMessage).font(.caption).foregroundStyle(QoraTheme.fg3)
                        }
                    }

                    Section("刷新与外观") {
                        Picker("自动刷新频率", selection: $session.refreshInterval) {
                            ForEach(RefreshIntervalOption.allCases) { opt in
                                Text(opt.label).tag(opt)
                            }
                        }
                        Picker("主题外观", selection: $session.appearance) {
                            ForEach(AppearanceMode.allCases) { mode in
                                Text(mode.label).tag(mode)
                            }
                        }
                    }

                    Section {
                        Button("退出登录", role: .destructive) {
                            showLogoutConfirm = true
                        }
                    } footer: {
                        Text("Qora Mobile · 纯原生 SwiftUI 客户端（无 WebView）。JWT 凭证安全存储于 iOS Keychain。")
                    }
                }
                .scrollContentBackground(.hidden)
            }
            .navigationTitle("设置")
            .onAppear {
                urlDraft = session.activeServerURL?.absoluteString ?? session.serverURLInput
            }
            .alert("确认退出登录？", isPresented: $showLogoutConfirm) {
                Button("取消", role: .cancel) {}
                Button("退出", role: .destructive) {
                    Task { await session.logout() }
                }
            } message: {
                Text("将清除本机 Keychain 中的登录令牌。")
            }
        }
    }
}
