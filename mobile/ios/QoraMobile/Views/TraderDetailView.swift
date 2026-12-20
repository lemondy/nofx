import SwiftUI
import Charts
import QoraCore

struct TraderDetailView: View {
    let trader: TraderSummary
    @EnvironmentObject private var session: AppSession
    @StateObject private var vm = TraderDetailViewModel()
    @State private var selectedSection = 0
    @State private var positionToClose: Position?
    @State private var showToggleConfirm = false
    @State private var isRunningLocal: Bool

    init(trader: TraderSummary) {
        self.trader = trader
        _isRunningLocal = State(initialValue: trader.isRunning)
    }

    var body: some View {
        ZStack {
            QoraTheme.bg.ignoresSafeArea()
            ScrollView {
                VStack(spacing: 14) {
                    if vm.isStale {
                        QoraStaleBanner(cachedAt: vm.cachedAt)
                    }
                    if let err = vm.errorMessage {
                        QoraErrorBanner(message: err)
                    }
                    if let msg = vm.actionMessage {
                        HStack {
                            Image(systemName: "checkmark.circle.fill").foregroundStyle(QoraTheme.up)
                            Text(msg).font(.caption).foregroundStyle(QoraTheme.fg)
                            Spacer()
                        }
                        .padding(10)
                        .background(QoraTheme.up.opacity(0.12))
                        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }

                    if let acc = vm.account {
                        accountCard(acc)
                    }

                    if !vm.equityHistory.isEmpty {
                        equityChartCard
                    }

                    if let risk = vm.risk {
                        riskCard(risk)
                    }

                    Picker("明细", selection: $selectedSection) {
                        Text("持仓 (\(vm.positions.count))").tag(0)
                        Text("历史 (\(vm.history?.positions.count ?? 0))").tag(1)
                        Text("统计").tag(2)
                    }
                    .pickerStyle(.segmented)

                    switch selectedSection {
                    case 0: positionsSection
                    case 1: historySection
                    default: statsSection
                    }
                }
                .padding(14)
            }
            .refreshable {
                await vm.load(traderId: trader.traderId, using: session.api)
            }
        }
        .navigationTitle(trader.traderName)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button(isRunningLocal ? "停止" : "启动") {
                    showToggleConfirm = true
                }
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(isRunningLocal ? QoraTheme.down : QoraTheme.up)
                .disabled(vm.isPerformingAction)
            }
        }
        .alert(
            isRunningLocal ? "确认停止交易员？" : "确认启动交易员？",
            isPresented: $showToggleConfirm
        ) {
            Button("取消", role: .cancel) {}
            Button(isRunningLocal ? "确认停止" : "确认启动", role: isRunningLocal ? .destructive : nil) {
                let targetStart = !isRunningLocal
                Task {
                    if await vm.setRunning(traderId: trader.traderId, start: targetStart, using: session.api) {
                        isRunningLocal = targetStart
                    }
                }
            }
        } message: {
            Text("\(trader.traderName)\n该操作将立即发送到你的 Qora 后端执行。")
        }
        .confirmationDialog(
            "确认平仓？",
            isPresented: Binding(
                get: { positionToClose != nil },
                set: { if !$0 { positionToClose = nil } }
            ),
            titleVisibility: .visible,
            presenting: positionToClose
        ) { pos in
            Button("确认市价平仓 \(pos.symbol) \(pos.side.uppercased())", role: .destructive) {
                Task {
                    _ = await vm.closePosition(
                        traderId: trader.traderId,
                        symbol: pos.symbol,
                        side: pos.side,
                        using: session.api
                    )
                }
            }
            Button("取消", role: .cancel) {}
        } message: { pos in
            Text("交易员：\(trader.traderName)\n数量：\(QoraFormatters.quantity(pos.quantity)) · 当前浮盈：\(QoraFormatters.signedUSD(pos.unrealizedPnl))")
        }
        .task(id: session.refreshInterval.rawValue) {
            await vm.load(traderId: trader.traderId, using: session.api)
            let secs = session.refreshInterval.rawValue
            guard secs > 0 else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(secs))
                if Task.isCancelled { break }
                await vm.load(traderId: trader.traderId, using: session.api)
            }
        }
    }

    private func accountCard(_ acc: AccountSnapshot) -> some View {
        QoraCard {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 6) {
                            Text("总权益（USDT）").font(.caption).foregroundStyle(QoraTheme.fg3)
                            if acc.paper == true {
                                QoraBadge("模拟盘", tone: .info)
                            }
                        }
                        Text(QoraFormatters.usd(acc.totalEquity))
                            .font(.system(size: 26, weight: .bold))
                            .foregroundStyle(QoraTheme.fg)
                            .qoraNumeric()
                    }
                    Spacer()
                    QoraBadge(
                        QoraFormatters.signedPct(acc.totalPnlPct),
                        tone: acc.totalPnlPct >= 0 ? .up : .down
                    )
                }

                Divider().overlay(QoraTheme.line)

                HStack(spacing: 10) {
                    QoraStatBlock(title: "可用余额", value: QoraFormatters.usd(acc.availableBalance))
                    QoraStatBlock(
                        title: "未实现盈亏",
                        value: QoraFormatters.signedUSD(acc.unrealizedProfit),
                        valueColor: QoraTheme.pnlColor(acc.unrealizedProfit)
                    )
                    QoraStatBlock(
                        title: "保证金占用",
                        value: String(format: "%.1f%%", acc.marginUsedPct)
                    )
                }
            }
        }
    }

    private var equityChartCard: some View {
        let slice = Array(vm.equityHistory.suffix(120))
        let color = (slice.last?.totalPnlPct ?? 0) >= 0 ? QoraTheme.up : QoraTheme.down
        return QoraCard {
            VStack(alignment: .leading, spacing: 8) {
                Text("权益走势").font(.subheadline.weight(.semibold)).foregroundStyle(QoraTheme.fg)
                Chart(slice) { pt in
                    LineMark(
                        x: .value("时间", pt.timestamp ?? Date()),
                        y: .value("权益", pt.totalEquity)
                    )
                    .foregroundStyle(color)
                    .lineStyle(StrokeStyle(lineWidth: 2))
                }
                .chartYScale(domain: .automatic(includesZero: false))
                .chartXAxis(.hidden)
                .frame(height: 150)
            }
        }
    }

    private func riskCard(_ risk: RiskStatus) -> some View {
        QoraCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("风控与执行状态").font(.subheadline.weight(.semibold)).foregroundStyle(QoraTheme.fg)
                    Spacer()
                    if risk.dailyHalted || risk.accountBreakerActive {
                        QoraBadge("熔断/停开", tone: .down)
                    } else if risk.reduceOnly {
                        QoraBadge("只减仓", tone: .warn)
                    } else {
                        QoraBadge("正常", tone: .up)
                    }
                }

                riskBar(label: "日亏损", current: risk.dailyLossPct, cap: risk.dailyLossCapPct)
                riskBar(label: "账户回撤", current: risk.accountDrawdownPct, cap: risk.accountDrawdownCapPct)

                if let fq = risk.factorQuant {
                    Divider().overlay(QoraTheme.line)
                    HStack {
                        QoraBadge("factor_quant", tone: .ai)
                        Text(fq.targetsRule ?? "—").font(.caption).foregroundStyle(QoraTheme.fg2).qoraNumeric()
                        Spacer()
                        Text("h=\(fq.horizon) · as_of \(fq.targetsAsOf ?? "—")")
                            .font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                    }
                    if let tick = fq.lastTick {
                        Text("最近检查：[\(tick.code)] \(tick.message)")
                            .font(.caption2).foregroundStyle(QoraTheme.fg3)
                    }
                }

                if let fault = risk.protectionFault, !fault.isEmpty {
                    Text("保护单告警：\(fault)").font(.caption2).foregroundStyle(QoraTheme.down)
                }
            }
        }
    }

    private func riskBar(label: String, current: Double, cap: Double) -> some View {
        let ratio = cap > 0 ? min(1, max(0, abs(current) / cap)) : 0
        let barColor: Color = ratio >= 0.8 ? QoraTheme.down : (ratio >= 0.5 ? QoraTheme.warn : QoraTheme.up)
        return VStack(spacing: 4) {
            HStack {
                Text(label).font(.caption2).foregroundStyle(QoraTheme.fg3)
                Spacer()
                Text("\(String(format: "%.2f", current))% / \(String(format: "%.1f", cap))%")
                    .font(.caption2).foregroundStyle(QoraTheme.fg2).qoraNumeric()
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 3).fill(QoraTheme.surface2)
                    RoundedRectangle(cornerRadius: 3).fill(barColor).frame(width: geo.size.width * ratio)
                }
            }
            .frame(height: 6)
        }
    }

    private var positionsSection: some View {
        VStack(spacing: 10) {
            if vm.positions.isEmpty {
                QoraEmptyState(systemImage: "tray", title: "当前空仓", message: "没有未平仓位。")
            } else {
                ForEach(vm.positions) { pos in
                    QoraCard(padding: 12) {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack {
                                Text(QoraFormatters.shortSymbol(pos.symbol))
                                    .font(.headline)
                                    .foregroundStyle(QoraTheme.fg)
                                    .qoraNumeric()
                                QoraBadge(pos.isLong ? "多 LONG" : "空 SHORT", tone: pos.isLong ? .up : .down)
                                QoraBadge("\(pos.leverage)x", tone: .neutral)
                                Spacer()
                                Button("平仓") {
                                    positionToClose = pos
                                }
                                .font(.caption.weight(.semibold))
                                .padding(.horizontal, 10)
                                .padding(.vertical, 5)
                                .background(QoraTheme.down.opacity(0.14))
                                .foregroundStyle(QoraTheme.down)
                                .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                                .disabled(vm.isPerformingAction)
                            }

                            HStack {
                                QoraStatBlock(title: "开仓均价", value: QoraFormatters.price(pos.entryPrice))
                                QoraStatBlock(title: "标记价格", value: QoraFormatters.price(pos.markPrice))
                                QoraStatBlock(
                                    title: "浮盈 / ROE",
                                    value: QoraFormatters.signedUSD(pos.unrealizedPnl),
                                    valueColor: QoraTheme.pnlColor(pos.unrealizedPnl),
                                    subtitle: QoraFormatters.signedPct(pos.unrealizedPnlPct),
                                    subtitleColor: QoraTheme.pnlColor(pos.unrealizedPnlPct)
                                )
                            }

                            HStack {
                                Text("数量 \(QoraFormatters.quantity(pos.quantity))").font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                                Spacer()
                                if let sl = pos.protection?.slPrice, sl > 0 {
                                    Text("SL \(QoraFormatters.price(sl))").font(.caption2).foregroundStyle(QoraTheme.warn).qoraNumeric()
                                }
                                if let tp = pos.protection?.tpPrice, tp > 0 {
                                    Text("TP \(QoraFormatters.price(tp))").font(.caption2).foregroundStyle(QoraTheme.up).qoraNumeric()
                                }
                                if pos.protection?.protectionError == true {
                                    QoraBadge("保护单异常", tone: .down)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private var historySection: some View {
        VStack(spacing: 10) {
            if let pcErr = vm.history?.partialClosesError, !pcErr.isEmpty {
                QoraErrorBanner(message: "部分平仓查询异常：\(pcErr)")
            }
            if let pcs = vm.history?.partialCloses, !pcs.isEmpty {
                QoraCard(padding: 12) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("持仓中已部分减仓（\(pcs.count)）").font(.caption.weight(.semibold)).foregroundStyle(QoraTheme.brand)
                        ForEach(pcs) { pc in
                            HStack {
                                Text("\(QoraFormatters.shortSymbol(pc.symbol)) \(pc.side.uppercased())")
                                    .font(.caption.weight(.medium)).foregroundStyle(QoraTheme.fg).qoraNumeric()
                                Spacer()
                                Text(QoraFormatters.signedUSD(pc.netPnl))
                                    .font(.caption.weight(.semibold)).foregroundStyle(QoraTheme.pnlColor(pc.netPnl)).qoraNumeric()
                            }
                        }
                    }
                }
            }

            let items = vm.history?.positions ?? []
            if items.isEmpty {
                QoraEmptyState(systemImage: "clock", title: "暂无历史平仓", message: "产生已平仓记录后会展示在这里。")
            } else {
                ForEach(items) { rec in
                    QoraCard(padding: 12) {
                        HStack {
                            VStack(alignment: .leading, spacing: 3) {
                                HStack(spacing: 6) {
                                    Text(QoraFormatters.shortSymbol(rec.symbol)).font(.subheadline.weight(.semibold)).foregroundStyle(QoraTheme.fg).qoraNumeric()
                                    QoraBadge(rec.side.uppercased(), tone: rec.side.uppercased() == "LONG" ? .up : .down)
                                }
                                Text("\(QoraFormatters.price(rec.entryPrice)) → \(QoraFormatters.price(rec.exitPrice)) · \(rec.closeReason)")
                                    .font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                            }
                            Spacer()
                            VStack(alignment: .trailing, spacing: 3) {
                                Text(QoraFormatters.signedUSD(rec.netPnl))
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(QoraTheme.pnlColor(rec.netPnl))
                                    .qoraNumeric()
                                Text("手续费 \(QoraFormatters.usd(rec.fee, decimals: 3))")
                                    .font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                            }
                        }
                    }
                }
            }
        }
    }

    private var statsSection: some View {
        VStack(spacing: 12) {
            if let s = vm.history?.stats {
                QoraCard {
                    VStack(spacing: 10) {
                        HStack {
                            QoraStatBlock(title: "总笔数", value: "\(s.totalTrades)")
                            QoraStatBlock(title: "胜率", value: String(format: "%.1f%%", s.winRate))
                            QoraStatBlock(title: "盈亏比", value: String(format: "%.2f", s.profitFactor))
                        }
                        Divider().overlay(QoraTheme.line)
                        HStack {
                            QoraStatBlock(title: "累计净盈亏", value: QoraFormatters.signedUSD(s.totalNetPnl), valueColor: QoraTheme.pnlColor(s.totalNetPnl))
                            QoraStatBlock(title: "夏普比率", value: String(format: "%.2f", s.sharpeRatio))
                            QoraStatBlock(title: "最大回撤", value: String(format: "%.2f%%", s.maxDrawdownPct), valueColor: QoraTheme.down)
                        }
                    }
                }
            } else {
                QoraEmptyState(systemImage: "chart.bar", title: "暂无统计指标", message: "等待产生足够的历史成交记录。")
            }

            if let cycleStats = vm.statistics {
                QoraCard {
                    HStack {
                        QoraStatBlock(title: "决策周期", value: "\(cycleStats.totalCycles)")
                        QoraStatBlock(title: "成功", value: "\(cycleStats.successfulCycles)", valueColor: QoraTheme.up)
                        QoraStatBlock(title: "失败", value: "\(cycleStats.failedCycles)", valueColor: cycleStats.failedCycles > 0 ? QoraTheme.down : QoraTheme.fg2)
                    }
                }
            }
        }
    }
}
