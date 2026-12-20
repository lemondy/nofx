import SwiftUI
import QoraCore

struct FeedView: View {
    @EnvironmentObject private var session: AppSession
    @StateObject private var vm = FeedViewModel()
    @StateObject private var tradersVM = TradersViewModel()
    @State private var tab = 0
    @State private var selectedTraderId = ""

    var body: some View {
        NavigationStack {
            ZStack {
                QoraTheme.bg.ignoresSafeArea()
                VStack(spacing: 10) {
                    Picker("内容", selection: $tab) {
                        Text("快讯与推送").tag(0)
                        Text("AI 决策").tag(1)
                    }
                    .pickerStyle(.segmented)
                    .padding(.horizontal, 14)
                    .padding(.top, 8)

                    if tab == 0 {
                        pushesView
                    } else {
                        decisionsView
                    }
                }
            }
            .navigationTitle("动态")
            .task {
                await tradersVM.load(using: session.api)
                if selectedTraderId.isEmpty {
                    selectedTraderId = tradersVM.traders.first(where: { $0.isRunning })?.traderId
                        ?? tradersVM.traders.first?.traderId ?? ""
                }
                await vm.loadPushes(using: session.api)
                if !selectedTraderId.isEmpty {
                    await vm.loadDecisions(traderId: selectedTraderId, using: session.api)
                }
            }
        }
    }

    private var pushesView: some View {
        ScrollView {
            VStack(spacing: 10) {
                Picker("类型", selection: $vm.pushKind) {
                    Text("全部").tag("all")
                    Text("快讯").tag("news")
                    Text("交易").tag("trading")
                }
                .pickerStyle(.segmented)
                .onChange(of: vm.pushKind) { _, _ in
                    Task { await vm.loadPushes(using: session.api) }
                }

                if let err = vm.errorMessage {
                    QoraErrorBanner(message: err)
                }

                if vm.pushes.isEmpty && !vm.isLoading {
                    QoraEmptyState(systemImage: "bell.slash", title: "暂无推送记录", message: "近 7 天内无符合筛选条件的消息。")
                } else {
                    ForEach(vm.pushes) { item in
                        QoraCard(padding: 12) {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    QoraBadge(item.kind.uppercased(), tone: item.kind.lowercased().contains("news") ? .ai : .brand)
                                    Spacer()
                                    Text(QoraFormatters.shortDateTime(item.createdAt))
                                        .font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                                }
                                if !item.title.isEmpty {
                                    Text(item.title).font(.subheadline.weight(.semibold)).foregroundStyle(QoraTheme.fg)
                                }
                                Text(item.body)
                                    .font(.caption)
                                    .foregroundStyle(QoraTheme.fg2)
                                    .lineLimit(6)
                            }
                        }
                    }
                }
            }
            .padding(14)
        }
        .refreshable {
            await vm.loadPushes(using: session.api)
        }
    }

    private var decisionsView: some View {
        ScrollView {
            VStack(spacing: 10) {
                if !tradersVM.traders.isEmpty {
                    Picker("交易员", selection: $selectedTraderId) {
                        ForEach(tradersVM.traders) { t in
                            Text(t.traderName).tag(t.traderId)
                        }
                    }
                    .pickerStyle(.menu)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(QoraTheme.surface)
                    .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(QoraTheme.line, lineWidth: 1))
                    .onChange(of: selectedTraderId) { _, newId in
                        guard !newId.isEmpty else { return }
                        Task { await vm.loadDecisions(traderId: newId, using: session.api) }
                    }
                }

                if vm.decisions.isEmpty && !vm.isLoading {
                    QoraEmptyState(systemImage: "sparkles", title: "暂无决策记录", message: "请选择一个正在运行或有历史周期的交易员。")
                } else {
                    ForEach(vm.decisions) { rec in
                        QoraCard(padding: 12) {
                            VStack(alignment: .leading, spacing: 8) {
                                HStack {
                                    QoraBadge("周期 #\(rec.cycleNumber)", tone: .ai)
                                    QoraBadge(rec.success ? "成功" : "失败", tone: rec.success ? .up : .down)
                                    Spacer()
                                    Text(QoraFormatters.shortDateTime(rec.timestamp))
                                        .font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                                }

                                if !rec.decisions.isEmpty {
                                    ForEach(rec.decisions) { act in
                                        HStack {
                                            Text(QoraFormatters.shortSymbol(act.symbol))
                                                .font(.caption.weight(.semibold)).foregroundStyle(QoraTheme.fg).qoraNumeric()
                                            QoraBadge(act.action, tone: act.action.contains("long") ? .up : (act.action.contains("short") ? .down : .neutral))
                                            Spacer()
                                            if let conf = act.confidence {
                                                Text("置信 \(conf)").font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                                            }
                                        }
                                        if let reason = act.reasoning, !reason.isEmpty {
                                            Text(reason).font(.caption2).foregroundStyle(QoraTheme.fg2).lineLimit(3)
                                        }
                                    }
                                } else if !rec.executionLog.isEmpty {
                                    Text(rec.executionLog.prefix(3).joined(separator: "\n"))
                                        .font(.caption2).foregroundStyle(QoraTheme.fg2)
                                }

                                if !rec.errorMessage.isEmpty {
                                    Text(rec.errorMessage).font(.caption2).foregroundStyle(QoraTheme.down)
                                }
                            }
                        }
                    }
                }
            }
            .padding(14)
        }
        .refreshable {
            guard !selectedTraderId.isEmpty else { return }
            await vm.loadDecisions(traderId: selectedTraderId, using: session.api)
        }
    }
}
