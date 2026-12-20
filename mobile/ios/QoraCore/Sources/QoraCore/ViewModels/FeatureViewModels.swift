import Foundation

@MainActor
public final class OverviewViewModel: ObservableObject {
    @Published public private(set) var overview: FundsOverview?
    @Published public private(set) var isLoading = false
    @Published public private(set) var errorMessage: String?
    @Published public private(set) var lastUpdated: Date?
    @Published public var includePaper = false
    @Published public var days = 90

    public init() {}

    public func load(using api: QoraAPIClient) async {
        isLoading = true
        defer { isLoading = false }
        do {
            let res = try await api.fetchFundsOverview(days: days, includePaper: includePaper)
            overview = res.value
            errorMessage = nil
            lastUpdated = Date()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

@MainActor
public final class TradersViewModel: ObservableObject {
    @Published public private(set) var traders: [TraderSummary] = []
    @Published public private(set) var isLoading = false
    @Published public private(set) var errorMessage: String?
    @Published public private(set) var actionMessage: String?
    @Published public private(set) var isPerformingAction = false
    @Published public private(set) var lastUpdated: Date?

    public init() {}

    public func load(using api: QoraAPIClient) async {
        isLoading = true
        defer { isLoading = false }
        do {
            let list = try await api.fetchMyTraders()
            traders = list.sorted { a, b in
                if a.isRunning != b.isRunning { return a.isRunning && !b.isRunning }
                if a.isLiveHint != b.isLiveHint { return a.isLiveHint && !b.isLiveHint }
                return a.traderName < b.traderName
            }
            errorMessage = nil
            lastUpdated = Date()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func toggleTrader(_ trader: TraderSummary, using api: QoraAPIClient) async {
        isPerformingAction = true
        actionMessage = nil
        defer { isPerformingAction = false }
        do {
            if trader.isRunning {
                _ = try await api.stopTrader(id: trader.traderId)
                actionMessage = "已发送停止指令：\(trader.traderName)"
            } else {
                _ = try await api.startTrader(id: trader.traderId)
                actionMessage = "已启动：\(trader.traderName)"
            }
            await load(using: api)
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

@MainActor
public final class TraderDetailViewModel: ObservableObject {
    @Published public private(set) var account: AccountSnapshot?
    @Published public private(set) var positions: [Position] = []
    @Published public private(set) var history: PositionHistoryResponse?
    @Published public private(set) var risk: RiskStatus?
    @Published public private(set) var statistics: TraderStatistics?
    @Published public private(set) var equityHistory: [EquityPoint] = []
    @Published public private(set) var isStale = false
    @Published public private(set) var cachedAt: Date?
    @Published public private(set) var isLoading = false
    @Published public private(set) var errorMessage: String?
    @Published public private(set) var actionMessage: String?
    @Published public private(set) var isPerformingAction = false

    public init() {}

    public func load(traderId: String, using api: QoraAPIClient) async {
        isLoading = true
        defer { isLoading = false }

        var staleFlag = false
        var oldestCachedAt: Date?
        var errors: [String] = []

        do {
            let acc = try await api.fetchAccount(traderId: traderId)
            account = acc.value
            staleFlag = staleFlag || acc.isStale
            if let d = acc.cachedAt { oldestCachedAt = d }
        } catch {
            errors.append(error.localizedDescription)
        }

        do {
            let pos = try await api.fetchPositions(traderId: traderId)
            positions = pos.value
            staleFlag = staleFlag || pos.isStale
            if let d = pos.cachedAt { oldestCachedAt = d }
        } catch {
            errors.append(error.localizedDescription)
        }

        async let riskTask = try? api.fetchRiskStatus(traderId: traderId)
        async let histTask = try? api.fetchPositionHistory(traderId: traderId, limit: 50)
        async let statTask = try? api.fetchStatistics(traderId: traderId)
        async let eqTask = try? api.fetchEquityHistory(traderId: traderId)

        let (riskRes, histRes, statRes, eqRes) = await (riskTask, histTask, statTask, eqTask)
        if let riskRes {
            risk = riskRes.value
            staleFlag = staleFlag || riskRes.isStale
        }
        if let histRes { history = histRes }
        if let statRes { statistics = statRes }
        if let eqRes { equityHistory = eqRes }

        isStale = staleFlag
        cachedAt = oldestCachedAt
        errorMessage = errors.first
    }

    public func closePosition(
        traderId: String,
        symbol: String,
        side: String,
        using api: QoraAPIClient
    ) async -> Bool {
        isPerformingAction = true
        actionMessage = nil
        defer { isPerformingAction = false }
        do {
            let res = try await api.closePosition(traderId: traderId, symbol: symbol, side: side)
            actionMessage = "已平仓 \(res.symbol) (\(res.side))"
            await load(traderId: traderId, using: api)
            return true
        } catch {
            errorMessage = error.localizedDescription
            return false
        }
    }

    public func setRunning(
        traderId: String,
        start: Bool,
        using api: QoraAPIClient
    ) async -> Bool {
        isPerformingAction = true
        actionMessage = nil
        defer { isPerformingAction = false }
        do {
            if start {
                _ = try await api.startTrader(id: traderId)
                actionMessage = "已启动交易员"
            } else {
                _ = try await api.stopTrader(id: traderId)
                actionMessage = "已发送停止指令"
            }
            await load(traderId: traderId, using: api)
            return true
        } catch {
            errorMessage = error.localizedDescription
            return false
        }
    }
}

@MainActor
public final class FeedViewModel: ObservableObject {
    @Published public private(set) var decisions: [DecisionRecord] = []
    @Published public private(set) var pushes: [TelegramPushRecord] = []
    @Published public private(set) var isLoading = false
    @Published public private(set) var errorMessage: String?
    @Published public var pushKind: String = "all"

    public init() {}

    public func loadDecisions(traderId: String, using api: QoraAPIClient) async {
        isLoading = true
        defer { isLoading = false }
        do {
            decisions = try await api.fetchLatestDecisions(traderId: traderId, limit: 20)
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    public func loadPushes(using api: QoraAPIClient) async {
        isLoading = true
        defer { isLoading = false }
        do {
            let res = try await api.fetchTelegramHistory(days: 7, limit: 100, kind: pushKind)
            pushes = res.items
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

@MainActor
public final class QuantViewModel: ObservableObject {
    @Published public private(set) var mining: FactorMiningOverview?
    @Published public private(set) var lifecycle: PromotionLifecycleResponse?
    @Published public private(set) var reviews: CodeReviewManifest?
    @Published public private(set) var isLoading = false
    @Published public private(set) var errorMessage: String?
    @Published public private(set) var lastUpdated: Date?

    public init() {}

    public func load(using api: QoraAPIClient) async {
        isLoading = true
        defer { isLoading = false }
        async let mTask = try? api.fetchFactorMiningOverview()
        async let lTask = try? api.fetchPromotionLifecycle()
        async let rTask = try? api.fetchCodeReviews()
        let (m, l, r) = await (mTask, lTask, rTask)
        if let m { mining = m }
        if let l { lifecycle = l }
        if let r { reviews = r }
        if m == nil && l == nil && r == nil {
            errorMessage = "无法加载量化与审查数据，请检查连接"
        } else {
            errorMessage = nil
            lastUpdated = Date()
        }
    }
}
