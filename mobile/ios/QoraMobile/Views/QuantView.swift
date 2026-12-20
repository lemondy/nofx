import SwiftUI
import QoraCore

struct QuantView: View {
    @EnvironmentObject private var session: AppSession
    @StateObject private var vm = QuantViewModel()
    @State private var tab = 0

    var body: some View {
        NavigationStack {
            ZStack {
                QoraTheme.bg.ignoresSafeArea()
                VStack(spacing: 10) {
                    Picker("模块", selection: $tab) {
                        Text("Qlib 概览").tag(0)
                        Text("晋级状态").tag(1)
                        Text("审查日志").tag(2)
                    }
                    .pickerStyle(.segmented)
                    .padding(.horizontal, 14)
                    .padding(.top, 8)

                    ScrollView {
                        VStack(spacing: 12) {
                            if let err = vm.errorMessage {
                                QoraErrorBanner(message: err)
                            }
                            switch tab {
                            case 0: qlibSection
                            case 1: lifecycleSection
                            default: reviewsSection
                            }
                        }
                        .padding(14)
                    }
                    .refreshable {
                        await vm.load(using: session.api)
                    }
                }
            }
            .navigationTitle("量化")
            .task {
                await vm.load(using: session.api)
            }
        }
    }

    private var qlibSection: some View {
        let markets = [("crypto", "加密永续"), ("us", "美股"), ("hk", "港股")]
        return VStack(spacing: 10) {
            ForEach(markets, id: \.0) { key, label in
                let qlib = vm.mining?.qlib?.value(for: key)
                QoraCard {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text("\(label)（\(key.uppercased())）")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(QoraTheme.fg)
                            Spacer()
                            if let asOf = qlib?["as_of"]?.stringValue {
                                QoraBadge(asOf, tone: .info)
                            } else {
                                QoraBadge("暂无", tone: .neutral)
                            }
                        }

                        if let qlib {
                            let valIC = qlib["val_neutral"]?["rank_ic"]?.doubleValue
                                ?? qlib["val_raw"]?["rank_ic"]?.doubleValue
                            let nwT = qlib["val_neutral"]?["nw_t"]?.doubleValue
                                ?? qlib["val_raw"]?["nw_t"]?.doubleValue
                            let sr = qlib["val_tradable"]?["ls_sharpe"]?.doubleValue
                                ?? qlib["val_neutral"]?["ls_sharpe"]?.doubleValue
                            HStack {
                                QoraStatBlock(
                                    title: "RankIC",
                                    value: valIC.map { String(format: "%.4f", $0) } ?? "—"
                                )
                                QoraStatBlock(
                                    title: "NW-t",
                                    value: nwT.map { String(format: "%.2f", $0) } ?? "—"
                                )
                                QoraStatBlock(
                                    title: "L/S Sharpe",
                                    value: sr.map { String(format: "%.2f", $0) } ?? "—",
                                    valueColor: sr.map { QoraTheme.pnlColor($0) } ?? QoraTheme.fg2
                                )
                            }
                            if let model = qlib["score_model"]?.stringValue {
                                Text("模型：\(model)").font(.caption2).foregroundStyle(QoraTheme.fg3)
                            }
                        } else {
                            Text("暂未生成 Qlib 摘要文件。").font(.caption).foregroundStyle(QoraTheme.fg3)
                        }
                    }
                }
            }
        }
    }

    private var lifecycleSection: some View {
        let marketsDict = vm.lifecycle?.lifecycleStatus?["markets"]?.objectValue ?? [:]
        let keys = marketsDict.keys.sorted()
        return VStack(spacing: 10) {
            if keys.isEmpty {
                QoraEmptyState(systemImage: "checklist", title: "暂无生命周期状态", message: "等待夜间管线生成 lifecycle_status.json。")
            } else {
                ForEach(keys, id: \.self) { m in
                    let info = marketsDict[m]
                    let stage = info?["stage"]?.stringValue ?? "unknown"
                    let killed = info?["breaker_killed"]?.boolValue == true
                    let s1Passed = info?["s1_passed"]?.boolValue == true
                    let dsrWarn = info?["dsr_overfit_warning"]?.boolValue == true
                    QoraCard {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack {
                                Text(m.uppercased()).font(.subheadline.weight(.semibold)).foregroundStyle(QoraTheme.fg)
                                Spacer()
                                if killed {
                                    QoraBadge("BREAKER_KILLED", tone: .down)
                                } else {
                                    QoraBadge(stage, tone: s1Passed ? .up : .warn)
                                }
                            }
                            HStack(spacing: 8) {
                                QoraBadge(s1Passed ? "S1 通过" : "S1 未过", tone: s1Passed ? .up : .neutral)
                                if dsrWarn {
                                    QoraBadge("DSR 过拟合告警", tone: .warn)
                                }
                            }
                            if let reason = info?["breaker_killed_by"]?.stringValue, !reason.isEmpty {
                                Text("阻断原因：\(reason)").font(.caption2).foregroundStyle(QoraTheme.down)
                            }
                        }
                    }
                }
            }
        }
    }

    private var reviewsSection: some View {
        let list = vm.reviews?.reviews ?? []
        return VStack(spacing: 10) {
            if list.isEmpty {
                QoraEmptyState(systemImage: "doc.text.magnifyingglass", title: "暂无审查记录", message: "未从后端读取到 docs/reviews/index.json。")
            } else {
                ForEach(list) { entry in
                    QoraCard(padding: 12) {
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Text(entry.date).font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                                Spacer()
                                if let status = entry.resolution?.status {
                                    QoraBadge(
                                        status == "fixed" ? "已修复" : (status == "partial" ? "部分完成" : "待处理"),
                                        tone: status == "fixed" ? .up : (status == "partial" ? .warn : .down)
                                    )
                                }
                            }
                            Text(entry.title).font(.subheadline.weight(.semibold)).foregroundStyle(QoraTheme.fg)
                            Text(entry.summary).font(.caption2).foregroundStyle(QoraTheme.fg2).lineLimit(3)
                            if let f = entry.findings, let total = f.total {
                                Text("发现 \(total) · 已修 \(entry.resolution?.fixed ?? 0) · 待办 \(entry.resolution?.open ?? 0)")
                                    .font(.caption2).foregroundStyle(QoraTheme.fg3).qoraNumeric()
                            }
                        }
                    }
                }
            }
        }
    }
}
