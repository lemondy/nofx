import SwiftUI
import Charts
import QoraCore

struct OverviewView: View {
    @EnvironmentObject private var session: AppSession
    @StateObject private var vm = OverviewViewModel()

    var body: some View {
        NavigationStack {
            ZStack {
                QoraTheme.bg.ignoresSafeArea()
                ScrollView {
                    VStack(spacing: 14) {
                        filterBar

                        if let err = vm.errorMessage {
                            QoraErrorBanner(message: err)
                        }

                        if let ov = vm.overview {
                            summaryCard(ov)
                            equityChartCard(ov)
                            accountsSection(ov.accounts)
                        } else if vm.isLoading {
                            ProgressView("正在加载资金总览…")
                                .padding(.top, 48)
                                .foregroundStyle(QoraTheme.fg3)
                        } else {
                            QoraEmptyState(
                                systemImage: "chart.line.uptrend.xyaxis",
                                title: "暂无资金数据",
                                message: "确认 PC/Mac 上的 Qora 后端已启动并刷新重试。"
                            )
                        }
                    }
                    .padding(14)
                }
                .refreshable {
                    await vm.load(using: session.api)
                }
            }
            .navigationTitle("总览")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    if let updated = vm.lastUpdated {
                        Text(QoraFormatters.relativeTime(updated))
                            .font(.caption2)
                            .foregroundStyle(QoraTheme.fg3)
                            .qoraNumeric()
                    }
                }
            }
            .task(id: "\(session.refreshInterval.rawValue)-\(vm.includePaper)-\(vm.days)") {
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

    private var filterBar: some View {
        HStack(spacing: 10) {
            Picker("范围", selection: $vm.includePaper) {
                Text("仅实盘").tag(false)
                Text("含模拟").tag(true)
            }
            .pickerStyle(.segmented)

            Picker("周期", selection: $vm.days) {
                Text("7D").tag(7)
                Text("30D").tag(30)
                Text("90D").tag(90)
            }
            .pickerStyle(.segmented)
            .frame(width: 150)
        }
    }

    private func summaryCard(_ ov: FundsOverview) -> some View {
        let t = ov.totals
        return QoraCard {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(vm.includePaper ? "总权益（含模拟盘 · USDT）" : "实盘总权益（USDT）")
                            .font(.caption)
                            .foregroundStyle(QoraTheme.fg3)
                        Text(QoraFormatters.usd(t.currentEquity))
                            .font(.system(size: 30, weight: .bold))
                            .foregroundStyle(QoraTheme.fg)
                            .qoraNumeric()
                    }
                    Spacer()
                    QoraBadge(
                        QoraFormatters.signedPct(t.adjustedReturnPct),
                        tone: t.adjustedReturnPct >= 0 ? .up : .down
                    )
                }

                Divider().overlay(QoraTheme.line)

                HStack(spacing: 12) {
                    QoraStatBlock(
                        title: "调整后净盈亏",
                        value: QoraFormatters.signedUSD(t.adjustedPnl),
                        valueColor: QoraTheme.pnlColor(t.adjustedPnl)
                    )
                    QoraStatBlock(
                        title: "未实现盈亏",
                        value: QoraFormatters.signedUSD(t.unrealizedPnl),
                        valueColor: QoraTheme.pnlColor(t.unrealizedPnl)
                    )
                    QoraStatBlock(
                        title: "手续费 / 资费",
                        value: QoraFormatters.signedUSD(-t.fees + t.funding),
                        valueColor: QoraTheme.pnlColor(-t.fees + t.funding)
                    )
                }
            }
        }
    }

    private func equityChartCard(_ ov: FundsOverview) -> some View {
        let points = ov.dailyTotal
        let lineColor = ov.totals.adjustedPnl >= 0 ? QoraTheme.up : QoraTheme.down
        return QoraCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("权益曲线（近 \(ov.days) 天）")
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(QoraTheme.fg)
                    Spacer()
                    Text("\(points.count) 天")
                        .font(.caption2)
                        .foregroundStyle(QoraTheme.fg3)
                        .qoraNumeric()
                }
                if points.isEmpty {
                    Text("暂无日度快照数据")
                        .font(.caption)
                        .foregroundStyle(QoraTheme.fg3)
                        .frame(height: 160)
                        .frame(maxWidth: .infinity)
                } else {
                    Chart(points) { pt in
                        AreaMark(
                            x: .value("日期", pt.date),
                            y: .value("权益", pt.closeEquity)
                        )
                        .foregroundStyle(
                            LinearGradient(
                                colors: [lineColor.opacity(0.28), lineColor.opacity(0.02)],
                                startPoint: .top,
                                endPoint: .bottom
                            )
                        )
                        LineMark(
                            x: .value("日期", pt.date),
                            y: .value("权益", pt.closeEquity)
                        )
                        .foregroundStyle(lineColor)
                        .lineStyle(StrokeStyle(lineWidth: 2))
                    }
                    .chartYScale(domain: .automatic(includesZero: false))
                    .chartXAxis(.hidden)
                    .frame(height: 180)
                }
            }
        }
    }

    private func accountsSection(_ accounts: [FundsAccount]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("账户分布（\(accounts.count)）")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(QoraTheme.fg2)
                .padding(.horizontal, 4)

            ForEach(accounts) { acc in
                QoraCard(padding: 12) {
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 6) {
                                Text(acc.name)
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(QoraTheme.fg)
                                QoraBadge(
                                    acc.kind == "paper" ? "模拟" : "实盘",
                                    tone: acc.kind == "paper" ? .info : .brand
                                )
                            }
                            Text(acc.exchange)
                                .font(.caption2)
                                .foregroundStyle(QoraTheme.fg3)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 4) {
                            Text(QoraFormatters.usd(acc.currentEquity))
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(QoraTheme.fg)
                                .qoraNumeric()
                            Text("\(QoraFormatters.signedUSD(acc.adjustedPnl)) (\(QoraFormatters.signedPct(acc.adjustedReturnPct)))")
                                .font(.caption2)
                                .foregroundStyle(QoraTheme.pnlColor(acc.adjustedPnl))
                                .qoraNumeric()
                        }
                    }
                }
            }
        }
    }
}
