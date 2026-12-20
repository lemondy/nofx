import SwiftUI
import QoraCore

struct TradersView: View {
    @EnvironmentObject private var session: AppSession
    @StateObject private var vm = TradersViewModel()
    @State private var searchText = ""
    @State private var filterRunningOnly = false
    @State private var pendingToggle: TraderSummary?

    private var filteredTraders: [TraderSummary] {
        vm.traders.filter { t in
            if filterRunningOnly && !t.isRunning { return false }
            if !searchText.isEmpty {
                let q = searchText.lowercased()
                return t.traderName.lowercased().contains(q)
                    || t.strategyName.lowercased().contains(q)
                    || t.aiModel.lowercased().contains(q)
            }
            return true
        }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                QoraTheme.bg.ignoresSafeArea()
                ScrollView {
                    VStack(spacing: 12) {
                        HStack {
                            Toggle("仅看运行中", isOn: $filterRunningOnly)
                                .font(.caption)
                                .foregroundStyle(QoraTheme.fg2)
                                .tint(QoraTheme.brand)
                            Spacer()
                            Text("\(filteredTraders.count) / \(vm.traders.count)")
                                .font(.caption2)
                                .foregroundStyle(QoraTheme.fg3)
                                .qoraNumeric()
                        }
                        .padding(.horizontal, 4)

                        if let err = vm.errorMessage {
                            QoraErrorBanner(message: err)
                        }

                        if let msg = vm.actionMessage {
                            HStack {
                                Image(systemName: "checkmark.circle.fill")
                                    .foregroundStyle(QoraTheme.up)
                                Text(msg)
                                    .font(.caption)
                                    .foregroundStyle(QoraTheme.fg)
                                Spacer()
                            }
                            .padding(10)
                            .background(QoraTheme.up.opacity(0.12))
                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        }

                        if filteredTraders.isEmpty && !vm.isLoading {
                            QoraEmptyState(
                                systemImage: "cpu",
                                title: "没有匹配的交易员",
                                message: "下拉刷新或调整筛选条件。"
                            )
                        } else {
                            ForEach(filteredTraders) { trader in
                                NavigationLink(value: trader) {
                                    traderRow(trader)
                                }
                                .buttonStyle(.plain)
                                .contextMenu {
                                    Button(role: trader.isRunning ? .destructive : nil) {
                                        pendingToggle = trader
                                    } label: {
                                        Label(
                                            trader.isRunning ? "停止交易员" : "启动交易员",
                                            systemImage: trader.isRunning ? "stop.fill" : "play.fill"
                                        )
                                    }
                                }
                            }
                        }
                    }
                    .padding(14)
                }
                .refreshable {
                    await vm.load(using: session.api)
                }
            }
            .navigationTitle("交易员")
            .searchable(text: $searchText, prompt: "搜索名称 / 策略")
            .navigationDestination(for: TraderSummary.self) { trader in
                TraderDetailView(trader: trader)
            }
            .alert(
                pendingToggle?.isRunning == true ? "确认停止交易员？" : "确认启动交易员？",
                isPresented: Binding(
                    get: { pendingToggle != nil },
                    set: { if !$0 { pendingToggle = nil } }
                ),
                presenting: pendingToggle
            ) { trader in
                Button("取消", role: .cancel) {}
                Button(trader.isRunning ? "确认停止" : "确认启动", role: trader.isRunning ? .destructive : nil) {
                    Task { await vm.toggleTrader(trader, using: session.api) }
                }
            } message: { trader in
                Text("\(trader.traderName)\n策略：\(trader.strategyName.isEmpty ? "—" : trader.strategyName)")
            }
            .task(id: session.refreshInterval.rawValue) {
                await vm.load(using: session.api)
                let secs = session.refreshInterval.rawValue
                guard secs > 0 else { return }
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(secs))
                    if Task.isCancelled { break }
                    await vm.load(using: session.api)
                }
            }
        }
    }

    private func traderRow(_ trader: TraderSummary) -> some View {
        QoraCard(padding: 13) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Circle()
                        .fill(trader.isRunning ? QoraTheme.up : QoraTheme.fg3)
                        .frame(width: 8, height: 8)
                    Text(trader.traderName)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(QoraTheme.fg)
                        .lineLimit(1)
                    Spacer()
                    if trader.isLiveHint {
                        QoraBadge("实盘", tone: .brand)
                    } else if trader.isPaperHint {
                        QoraBadge("模拟", tone: .info)
                    }
                    QoraBadge(trader.isRunning ? "运行中" : "已停止", tone: trader.isRunning ? .up : .neutral)
                }

                HStack {
                    Text(trader.strategyName.isEmpty ? "未绑定策略" : trader.strategyName)
                        .font(.caption)
                        .foregroundStyle(QoraTheme.fg3)
                        .lineLimit(1)
                    Spacer()
                    Text("初始 \(QoraFormatters.usd(trader.initialBalance))")
                        .font(.caption)
                        .foregroundStyle(QoraTheme.fg2)
                        .qoraNumeric()
                }

                HStack {
                    Text("周期 \(trader.cycles)")
                        .font(.caption2)
                        .foregroundStyle(QoraTheme.fg3)
                        .qoraNumeric()
                    Spacer()
                    Button {
                        pendingToggle = trader
                    } label: {
                        Text(trader.isRunning ? "停止" : "启动")
                            .font(.caption2.weight(.semibold))
                            .padding(.horizontal, 10)
                            .padding(.vertical, 4)
                            .background(trader.isRunning ? QoraTheme.down.opacity(0.14) : QoraTheme.up.opacity(0.14))
                            .foregroundStyle(trader.isRunning ? QoraTheme.down : QoraTheme.up)
                            .clipShape(Capsule())
                    }
                    .buttonStyle(.borderless)
                }
            }
        }
    }
}
