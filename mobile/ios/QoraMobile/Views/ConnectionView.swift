import SwiftUI
import QoraCore

struct ConnectionView: View {
    @EnvironmentObject private var session: AppSession
    @State private var email = ""
    @State private var password = ""
    @FocusState private var focusedField: Field?

    private enum Field { case server, email, password }

    var body: some View {
        NavigationStack {
            ZStack {
                QoraTheme.bg.ignoresSafeArea()
                ScrollView {
                    VStack(spacing: 18) {
                        headerSection
                        discoverySection
                        serverAndLoginCard
                        securityHint
                    }
                    .padding(16)
                }
            }
            .navigationTitle("连接 Qora")
            .navigationBarTitleDisplayMode(.inline)
            .onAppear {
                if email.isEmpty, let saved = session.userEmail {
                    email = saved
                }
                session.discovery.startScanning()
            }
            .onDisappear {
                session.discovery.stopScanning()
            }
        }
    }

    private var headerSection: some View {
        VStack(spacing: 8) {
            ZStack {
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(QoraTheme.surface)
                    .frame(width: 64, height: 64)
                    .overlay(
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .stroke(QoraTheme.brand.opacity(0.6), lineWidth: 1.5)
                    )
                Text("Q")
                    .font(.system(size: 32, weight: .bold, design: .rounded))
                    .foregroundStyle(QoraTheme.brand)
            }
            Text("Qora Mobile")
                .font(.title2.bold())
                .foregroundStyle(QoraTheme.fg)
            Text("原生量化监控终端 · 直连你 PC/Mac 上的 Qora 服务")
                .font(.caption)
                .foregroundStyle(QoraTheme.fg3)
                .multilineTextAlignment(.center)
        }
        .padding(.top, 12)
    }

    private var discoverySection: some View {
        QoraCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Label("局域网自动发现", systemImage: "dot.radiowaves.left.and.right")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(QoraTheme.fg)
                    Spacer()
                    if session.discovery.isScanning {
                        ProgressView()
                            .controlSize(.small)
                    }
                    Button("重新扫描") {
                        session.discovery.startScanning()
                    }
                    .font(.caption.weight(.medium))
                    .foregroundStyle(QoraTheme.brand)
                }

                if session.discovery.servers.isEmpty {
                    Text("暂未发现 `_qora._tcp` 服务。请确认 Mac 已运行 ./scripts/start-mobile-lan.sh，或直接在下方输入局域网 / Tailscale 地址。")
                        .font(.caption)
                        .foregroundStyle(QoraTheme.fg3)
                } else {
                    ForEach(session.discovery.servers) { server in
                        Button {
                            session.selectDiscovered(server)
                        } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(server.name)
                                        .font(.subheadline.weight(.medium))
                                        .foregroundStyle(QoraTheme.fg)
                                    Text(server.urlString)
                                        .font(.caption)
                                        .foregroundStyle(QoraTheme.fg3)
                                        .qoraNumeric()
                                }
                                Spacer()
                                Image(systemName: "arrow.right.circle.fill")
                                    .foregroundStyle(QoraTheme.brand)
                            }
                            .padding(10)
                            .background(QoraTheme.surface2)
                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        }
                    }
                }
            }
        }
    }

    private var serverAndLoginCard: some View {
        QoraCard {
            VStack(alignment: .leading, spacing: 14) {
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text("服务器地址")
                            .font(.caption.weight(.medium))
                            .foregroundStyle(QoraTheme.fg2)
                        Spacer()
                        if let healthy = session.isHealthy {
                            QoraBadge(healthy ? "服务在线" : "无法连接", tone: healthy ? .up : .down)
                        }
                    }
                    HStack(spacing: 8) {
                        TextField("http://192.168.1.20:8080", text: $session.serverURLInput)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)
                            .focused($focusedField, equals: .server)
                            .padding(10)
                            .background(QoraTheme.surface2)
                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .foregroundStyle(QoraTheme.fg)
                            .qoraNumeric()

                        Button("检测") {
                            focusedField = nil
                            Task { await session.checkHealth() }
                        }
                        .font(.subheadline.weight(.semibold))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                        .background(QoraTheme.surface2)
                        .foregroundStyle(QoraTheme.brand)
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }
                }

                Divider().overlay(QoraTheme.line)

                VStack(alignment: .leading, spacing: 6) {
                    Text("邮箱")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(QoraTheme.fg2)
                    TextField("you@example.com", text: $email)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.emailAddress)
                        .focused($focusedField, equals: .email)
                        .padding(10)
                        .background(QoraTheme.surface2)
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .foregroundStyle(QoraTheme.fg)
                }

                VStack(alignment: .leading, spacing: 6) {
                    Text("密码")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(QoraTheme.fg2)
                    SecureField("输入 Qora 登录密码", text: $password)
                        .focused($focusedField, equals: .password)
                        .padding(10)
                        .background(QoraTheme.surface2)
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .foregroundStyle(QoraTheme.fg)
                }

                if let err = session.authError, !err.isEmpty {
                    QoraErrorBanner(message: err)
                }

                Button {
                    focusedField = nil
                    Task {
                        _ = await session.login(email: email, password: password)
                    }
                } label: {
                    HStack {
                        if session.isSubmitting {
                            ProgressView()
                                .tint(QoraTheme.brandFg)
                        }
                        Text(session.isSubmitting ? "正在登录…" : "连接并登录")
                            .font(.subheadline.weight(.semibold))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
                    .background(QoraTheme.brand)
                    .foregroundStyle(QoraTheme.brandFg)
                    .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                }
                .disabled(session.isSubmitting)
            }
        }
    }

    private var securityHint: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "lock.shield.fill")
                .foregroundStyle(QoraTheme.fg3)
            Text("登录凭证（JWT）仅保存在本机 iOS Keychain。远程访问请使用 Tailscale 或 HTTPS 反向代理，切勿将 HTTP 端口直接暴露到公网。")
                .font(.caption2)
                .foregroundStyle(QoraTheme.fg3)
        }
        .padding(.horizontal, 4)
    }
}
