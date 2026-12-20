import Foundation

public struct TraderSummary: Codable, Identifiable, Hashable, Sendable {
    public var id: String { traderId }
    public let traderId: String
    public let traderName: String
    public let aiModel: String
    public let exchangeId: String
    public let isRunning: Bool
    public let cycles: Int
    public let runtimeMinutes: Int
    public let showInCompetition: Bool
    public let initialBalance: Double
    public let strategyId: String
    public let strategyName: String

    enum CodingKeys: String, CodingKey {
        case traderId = "trader_id"
        case traderName = "trader_name"
        case aiModel = "ai_model"
        case exchangeId = "exchange_id"
        case isRunning = "is_running"
        case cycles
        case runtimeMinutes = "runtime_minutes"
        case showInCompetition = "show_in_competition"
        case initialBalance = "initial_balance"
        case strategyId = "strategy_id"
        case strategyName = "strategy_name"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        traderId = try c.decode(String.self, forKey: .traderId)
        traderName = try c.decodeIfPresent(String.self, forKey: .traderName) ?? traderId
        aiModel = try c.decodeIfPresent(String.self, forKey: .aiModel) ?? ""
        exchangeId = try c.decodeIfPresent(String.self, forKey: .exchangeId) ?? ""
        isRunning = try c.decodeIfPresent(Bool.self, forKey: .isRunning) ?? false
        cycles = try c.decodeIfPresent(Int.self, forKey: .cycles) ?? 0
        runtimeMinutes = try c.decodeIfPresent(Int.self, forKey: .runtimeMinutes) ?? 0
        showInCompetition = try c.decodeIfPresent(Bool.self, forKey: .showInCompetition) ?? false
        initialBalance = try c.decodeIfPresent(Double.self, forKey: .initialBalance) ?? 0
        strategyId = try c.decodeIfPresent(String.self, forKey: .strategyId) ?? ""
        strategyName = try c.decodeIfPresent(String.self, forKey: .strategyName) ?? ""
    }

    public var isPaperHint: Bool {
        let lower = (traderName + " " + strategyName).lowercased()
        return lower.contains("模拟") || lower.contains("paper")
    }

    public var isLiveHint: Bool {
        let lower = (traderName + " " + strategyName).lowercased()
        return lower.contains("实盘") || lower.contains("live")
    }
}

public struct UnprotectedPositionInfo: Codable, Sendable, Equatable {
    public let symbol: String
    public let quantity: Double
    public let stop: Double
}

public struct AccountSnapshot: Codable, Sendable, Equatable {
    public let totalEquity: Double
    public let walletBalance: Double
    public let unrealizedProfit: Double
    public let availableBalance: Double
    public let totalPnl: Double
    public let totalPnlPct: Double
    public let initialBalance: Double
    public let dailyPnl: Double
    public let positionCount: Int
    public let marginUsed: Double
    public let marginUsedPct: Double
    public let paper: Bool?
    public let unsettledLiveEntries: [String]?
    public let unprotectedLivePositions: [UnprotectedPositionInfo]?

    enum CodingKeys: String, CodingKey {
        case totalEquity = "total_equity"
        case walletBalance = "wallet_balance"
        case unrealizedProfit = "unrealized_profit"
        case availableBalance = "available_balance"
        case totalPnl = "total_pnl"
        case totalPnlPct = "total_pnl_pct"
        case initialBalance = "initial_balance"
        case dailyPnl = "daily_pnl"
        case positionCount = "position_count"
        case marginUsed = "margin_used"
        case marginUsedPct = "margin_used_pct"
        case paper
        case unsettledLiveEntries = "unsettled_live_entries"
        case unprotectedLivePositions = "unprotected_live_positions"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        totalEquity = try c.decodeIfPresent(Double.self, forKey: .totalEquity) ?? 0
        walletBalance = try c.decodeIfPresent(Double.self, forKey: .walletBalance) ?? 0
        unrealizedProfit = try c.decodeIfPresent(Double.self, forKey: .unrealizedProfit) ?? 0
        availableBalance = try c.decodeIfPresent(Double.self, forKey: .availableBalance) ?? 0
        totalPnl = try c.decodeIfPresent(Double.self, forKey: .totalPnl) ?? 0
        totalPnlPct = try c.decodeIfPresent(Double.self, forKey: .totalPnlPct) ?? 0
        initialBalance = try c.decodeIfPresent(Double.self, forKey: .initialBalance) ?? 0
        dailyPnl = try c.decodeIfPresent(Double.self, forKey: .dailyPnl) ?? 0
        positionCount = try c.decodeIfPresent(Int.self, forKey: .positionCount) ?? 0
        marginUsed = try c.decodeIfPresent(Double.self, forKey: .marginUsed) ?? 0
        marginUsedPct = try c.decodeIfPresent(Double.self, forKey: .marginUsedPct) ?? 0
        paper = try c.decodeIfPresent(Bool.self, forKey: .paper)
        unsettledLiveEntries = try c.decodeIfPresent([String].self, forKey: .unsettledLiveEntries)
        unprotectedLivePositions = try c.decodeIfPresent([UnprotectedPositionInfo].self, forKey: .unprotectedLivePositions)
    }
}

public struct PositionProtection: Codable, Sendable, Equatable {
    public let slPrice: Double?
    public let tpPrice: Double?
    public let limitPrice: Double?
    public let protectionError: Bool?

    enum CodingKeys: String, CodingKey {
        case slPrice = "sl_price"
        case tpPrice = "tp_price"
        case limitPrice = "limit_price"
        case protectionError = "protection_error"
    }
}

public struct Position: Codable, Identifiable, Sendable, Equatable {
    public var id: String { "\(symbol)_\(side.uppercased())" }
    public let symbol: String
    public let side: String
    public let entryPrice: Double
    public let markPrice: Double
    public let quantity: Double
    public let leverage: Int
    public let unrealizedPnl: Double
    public let unrealizedPnlPct: Double
    public let liquidationPrice: Double
    public let marginUsed: Double
    public let marketValue: Double?
    public let paper: Bool?
    public let protection: PositionProtection?

    enum CodingKeys: String, CodingKey {
        case symbol, side
        case entryPrice = "entry_price"
        case markPrice = "mark_price"
        case quantity, leverage
        case unrealizedPnl = "unrealized_pnl"
        case unrealizedPnlPct = "unrealized_pnl_pct"
        case liquidationPrice = "liquidation_price"
        case marginUsed = "margin_used"
        case marketValue = "market_value"
        case paper, protection
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        symbol = try c.decodeIfPresent(String.self, forKey: .symbol) ?? ""
        side = try c.decodeIfPresent(String.self, forKey: .side) ?? ""
        entryPrice = try c.decodeIfPresent(Double.self, forKey: .entryPrice) ?? 0
        markPrice = try c.decodeIfPresent(Double.self, forKey: .markPrice) ?? 0
        quantity = try c.decodeIfPresent(Double.self, forKey: .quantity) ?? 0
        leverage = try c.decodeIfPresent(Int.self, forKey: .leverage) ?? 1
        unrealizedPnl = try c.decodeIfPresent(Double.self, forKey: .unrealizedPnl) ?? 0
        unrealizedPnlPct = try c.decodeIfPresent(Double.self, forKey: .unrealizedPnlPct) ?? 0
        liquidationPrice = try c.decodeIfPresent(Double.self, forKey: .liquidationPrice) ?? 0
        marginUsed = try c.decodeIfPresent(Double.self, forKey: .marginUsed) ?? 0
        marketValue = try c.decodeIfPresent(Double.self, forKey: .marketValue)
        paper = try c.decodeIfPresent(Bool.self, forKey: .paper)
        protection = try c.decodeIfPresent(PositionProtection.self, forKey: .protection)
    }

    public var isLong: Bool { side.uppercased() == "LONG" }
}

public struct TraderPositionRecord: Codable, Identifiable, Sendable, Equatable {
    public let id: Int64
    public let symbol: String
    public let side: String
    public let entryQuantity: Double
    public let quantity: Double
    public let entryPrice: Double
    public let entryTime: Int64
    public let exitPrice: Double
    public let exitTime: Int64
    public let realizedPnl: Double
    public let fee: Double
    public let fundingFee: Double
    public let netPnl: Double
    public let leverage: Int
    public let status: String
    public let closeReason: String
    public let maeR: Double
    public let mfeR: Double

    enum CodingKeys: String, CodingKey {
        case id, symbol, side
        case entryQuantity = "entry_quantity"
        case quantity
        case entryPrice = "entry_price"
        case entryTime = "entry_time"
        case exitPrice = "exit_price"
        case exitTime = "exit_time"
        case realizedPnl = "realized_pnl"
        case fee
        case fundingFee = "funding_fee"
        case netPnl = "net_pnl"
        case leverage, status
        case closeReason = "close_reason"
        case maeR = "mae_r"
        case mfeR = "mfe_r"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(Int64.self, forKey: .id) ?? 0
        symbol = try c.decodeIfPresent(String.self, forKey: .symbol) ?? ""
        side = try c.decodeIfPresent(String.self, forKey: .side) ?? ""
        entryQuantity = try c.decodeIfPresent(Double.self, forKey: .entryQuantity) ?? 0
        quantity = try c.decodeIfPresent(Double.self, forKey: .quantity) ?? 0
        entryPrice = try c.decodeIfPresent(Double.self, forKey: .entryPrice) ?? 0
        entryTime = try c.decodeIfPresent(Int64.self, forKey: .entryTime) ?? 0
        exitPrice = try c.decodeIfPresent(Double.self, forKey: .exitPrice) ?? 0
        exitTime = try c.decodeIfPresent(Int64.self, forKey: .exitTime) ?? 0
        realizedPnl = try c.decodeIfPresent(Double.self, forKey: .realizedPnl) ?? 0
        fee = try c.decodeIfPresent(Double.self, forKey: .fee) ?? 0
        fundingFee = try c.decodeIfPresent(Double.self, forKey: .fundingFee) ?? 0
        netPnl = try c.decodeIfPresent(Double.self, forKey: .netPnl) ?? 0
        leverage = try c.decodeIfPresent(Int.self, forKey: .leverage) ?? 1
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? ""
        closeReason = try c.decodeIfPresent(String.self, forKey: .closeReason) ?? ""
        maeR = try c.decodeIfPresent(Double.self, forKey: .maeR) ?? 0
        mfeR = try c.decodeIfPresent(Double.self, forKey: .mfeR) ?? 0
    }
}

public struct PartialCloseRecord: Codable, Identifiable, Sendable, Equatable {
    public let id: Int64
    public let symbol: String
    public let side: String
    public let entryPrice: Double
    public let exitPrice: Double
    public let entryQuantity: Double
    public let remainingQuantity: Double
    public let closedQuantity: Double
    public let realizedPnl: Double
    public let fee: Double
    public let netPnl: Double
    public let updatedAt: String

    enum CodingKeys: String, CodingKey {
        case id, symbol, side
        case entryPrice = "entry_price"
        case exitPrice = "exit_price"
        case entryQuantity = "entry_quantity"
        case remainingQuantity = "remaining_quantity"
        case closedQuantity = "closed_quantity"
        case realizedPnl = "realized_pnl"
        case fee
        case netPnl = "net_pnl"
        case updatedAt = "updated_at"
    }
}

public struct TraderStats: Codable, Sendable, Equatable {
    public let totalTrades: Int
    public let winTrades: Int
    public let lossTrades: Int
    public let winRate: Double
    public let profitFactor: Double
    public let sharpeRatio: Double
    public let totalPnl: Double
    public let totalFee: Double
    public let totalFunding: Double
    public let totalNetPnl: Double
    public let maxDrawdownPct: Double
    public let maxDrawdownBasis: String

    enum CodingKeys: String, CodingKey {
        case totalTrades = "total_trades"
        case winTrades = "win_trades"
        case lossTrades = "loss_trades"
        case winRate = "win_rate"
        case profitFactor = "profit_factor"
        case sharpeRatio = "sharpe_ratio"
        case totalPnl = "total_pnl"
        case totalFee = "total_fee"
        case totalFunding = "total_funding"
        case totalNetPnl = "total_net_pnl"
        case maxDrawdownPct = "max_drawdown_pct"
        case maxDrawdownBasis = "max_drawdown_basis"
    }
}

public struct SymbolStats: Codable, Identifiable, Sendable, Equatable {
    public var id: String { symbol }
    public let symbol: String
    public let totalTrades: Int
    public let winTrades: Int
    public let winRate: Double
    public let totalPnl: Double
    public let avgPnl: Double
    public let avgHoldMins: Double

    enum CodingKeys: String, CodingKey {
        case symbol
        case totalTrades = "total_trades"
        case winTrades = "win_trades"
        case winRate = "win_rate"
        case totalPnl = "total_pnl"
        case avgPnl = "avg_pnl"
        case avgHoldMins = "avg_hold_mins"
    }
}

public struct DirectionStats: Codable, Identifiable, Sendable, Equatable {
    public var id: String { side }
    public let side: String
    public let tradeCount: Int
    public let winRate: Double
    public let totalPnl: Double
    public let avgPnl: Double

    enum CodingKeys: String, CodingKey {
        case side
        case tradeCount = "trade_count"
        case winRate = "win_rate"
        case totalPnl = "total_pnl"
        case avgPnl = "avg_pnl"
    }
}

public struct PositionHistoryResponse: Codable, Sendable, Equatable {
    public let positions: [TraderPositionRecord]
    public let partialCloses: [PartialCloseRecord]
    public let stats: TraderStats?
    public let symbolStats: [SymbolStats]
    public let directionStats: [DirectionStats]
    public let partialClosesError: String?

    enum CodingKeys: String, CodingKey {
        case positions
        case partialCloses = "partial_closes"
        case stats
        case symbolStats = "symbol_stats"
        case directionStats = "direction_stats"
        case partialClosesError = "partial_closes_error"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        positions = try c.decodeIfPresent([TraderPositionRecord].self, forKey: .positions) ?? []
        partialCloses = try c.decodeIfPresent([PartialCloseRecord].self, forKey: .partialCloses) ?? []
        stats = try c.decodeIfPresent(TraderStats.self, forKey: .stats)
        symbolStats = try c.decodeIfPresent([SymbolStats].self, forKey: .symbolStats) ?? []
        directionStats = try c.decodeIfPresent([DirectionStats].self, forKey: .directionStats) ?? []
        partialClosesError = try c.decodeIfPresent(String.self, forKey: .partialClosesError)
    }
}

public struct TraderStatistics: Codable, Sendable, Equatable {
    public let totalCycles: Int
    public let successfulCycles: Int
    public let failedCycles: Int
    public let totalOpenPositions: Int
    public let totalClosePositions: Int

    enum CodingKeys: String, CodingKey {
        case totalCycles = "total_cycles"
        case successfulCycles = "successful_cycles"
        case failedCycles = "failed_cycles"
        case totalOpenPositions = "total_open_positions"
        case totalClosePositions = "total_close_positions"
    }
}

public struct FactorQuantTick: Codable, Sendable, Equatable {
    public let at: Date?
    public let code: String
    public let message: String
    public let equity: Double?
}

public struct FactorQuantRegimeStatus: Codable, Sendable, Equatable {
    public let state: String
    public let benchmark: String
    public let asOf: String?
    public let close: Double?
    public let ema20: Double?
    public let ema50: Double?
    public let longCount: Int
    public let shortCount: Int
    public let longGross: Double
    public let shortGross: Double
    public let tiltEnabled: Bool
    public let applied: Bool
    public let reason: String?

    enum CodingKeys: String, CodingKey {
        case state, benchmark
        case asOf = "as_of"
        case close, ema20, ema50
        case longCount = "long_count"
        case shortCount = "short_count"
        case longGross = "long_gross"
        case shortGross = "short_gross"
        case tiltEnabled = "tilt_enabled"
        case applied, reason
    }
}

public struct FactorQuantRunStatus: Codable, Sendable, Equatable {
    public let tickIntervalSec: Int
    public let lastTick: FactorQuantTick?
    public let targetsAsOf: String?
    public let targetsStatus: String?
    public let targetsRule: String?
    public let horizon: Int
    public let lastRebalanceAsOf: String?
    public let lastRebalanceAt: Date?
    public let nextEligibleAsOf: String?
    public let drawdownScale: Double?
    public let regime: FactorQuantRegimeStatus?

    enum CodingKeys: String, CodingKey {
        case tickIntervalSec = "tick_interval_sec"
        case lastTick = "last_tick"
        case targetsAsOf = "targets_as_of"
        case targetsStatus = "targets_status"
        case targetsRule = "targets_rule"
        case horizon
        case lastRebalanceAsOf = "last_rebalance_as_of"
        case lastRebalanceAt = "last_rebalance_at"
        case nextEligibleAsOf = "next_eligible_as_of"
        case drawdownScale = "drawdown_scale"
        case regime
    }
}

public struct LossStreakBan: Codable, Identifiable, Sendable, Equatable {
    public var id: String { symbol }
    public let symbol: String
    public let until: Date?
}

public struct PositionRStatus: Codable, Identifiable, Sendable, Equatable {
    public var id: String { "\(symbol)_\(side)" }
    public let symbol: String
    public let side: String
    public let currentR: Double
    public let stopLockedR: Double
    public let exitMode: String
    public let hasInitialStop: Bool

    enum CodingKeys: String, CodingKey {
        case symbol, side
        case currentR = "current_r"
        case stopLockedR = "stop_locked_r"
        case exitMode = "exit_mode"
        case hasInitialStop = "has_initial_stop"
    }
}

public struct RiskStatus: Codable, Sendable, Equatable {
    public let generatedAt: Date?
    public let equity: Double
    public let dailyLossPct: Double
    public let dailyLossCapPct: Double
    public let dailyHalted: Bool
    public let accountDrawdownPct: Double
    public let accountDrawdownCapPct: Double
    public let accountDrawdownBasis: String?
    public let accountPeakEquity: Double?
    public let accountBreakerActive: Bool
    public let reduceOnly: Bool
    public let protectionFault: String?
    public let lossStreakBans: [LossStreakBan]
    public let positions: [PositionRStatus]
    public let factorQuant: FactorQuantRunStatus?

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case equity
        case dailyLossPct = "daily_loss_pct"
        case dailyLossCapPct = "daily_loss_cap_pct"
        case dailyHalted = "daily_halted"
        case accountDrawdownPct = "account_drawdown_pct"
        case accountDrawdownCapPct = "account_drawdown_cap_pct"
        case accountDrawdownBasis = "account_drawdown_basis"
        case accountPeakEquity = "account_peak_equity"
        case accountBreakerActive = "account_breaker_active"
        case reduceOnly = "reduce_only"
        case protectionFault = "protection_fault"
        case lossStreakBans = "loss_streak_bans"
        case positions
        case factorQuant = "factor_quant"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        generatedAt = try c.decodeIfPresent(Date.self, forKey: .generatedAt)
        equity = try c.decodeIfPresent(Double.self, forKey: .equity) ?? 0
        dailyLossPct = try c.decodeIfPresent(Double.self, forKey: .dailyLossPct) ?? 0
        dailyLossCapPct = try c.decodeIfPresent(Double.self, forKey: .dailyLossCapPct) ?? 0
        dailyHalted = try c.decodeIfPresent(Bool.self, forKey: .dailyHalted) ?? false
        accountDrawdownPct = try c.decodeIfPresent(Double.self, forKey: .accountDrawdownPct) ?? 0
        accountDrawdownCapPct = try c.decodeIfPresent(Double.self, forKey: .accountDrawdownCapPct) ?? 0
        accountDrawdownBasis = try c.decodeIfPresent(String.self, forKey: .accountDrawdownBasis)
        accountPeakEquity = try c.decodeIfPresent(Double.self, forKey: .accountPeakEquity)
        accountBreakerActive = try c.decodeIfPresent(Bool.self, forKey: .accountBreakerActive) ?? false
        reduceOnly = try c.decodeIfPresent(Bool.self, forKey: .reduceOnly) ?? false
        protectionFault = try c.decodeIfPresent(String.self, forKey: .protectionFault)
        lossStreakBans = try c.decodeIfPresent([LossStreakBan].self, forKey: .lossStreakBans) ?? []
        positions = try c.decodeIfPresent([PositionRStatus].self, forKey: .positions) ?? []
        factorQuant = try c.decodeIfPresent(FactorQuantRunStatus.self, forKey: .factorQuant)
    }
}

public struct EquityPoint: Codable, Identifiable, Sendable, Equatable {
    public var id: String { timestampRaw }
    public let timestampRaw: String
    public let timestamp: Date?
    public let totalEquity: Double
    public let availableBalance: Double
    public let totalPnl: Double
    public let totalPnlPct: Double
    public let positionCount: Int
    public let marginUsedPct: Double

    enum CodingKeys: String, CodingKey {
        case timestamp
        case totalEquity = "total_equity"
        case availableBalance = "available_balance"
        case totalPnl = "total_pnl"
        case totalPnlPct = "total_pnl_pct"
        case positionCount = "position_count"
        case marginUsedPct = "margin_used_pct"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let raw = try c.decode(String.self, forKey: .timestamp)
        timestampRaw = raw
        timestamp = QoraDateParser.parse(raw)
        totalEquity = try c.decodeIfPresent(Double.self, forKey: .totalEquity) ?? 0
        availableBalance = try c.decodeIfPresent(Double.self, forKey: .availableBalance) ?? 0
        totalPnl = try c.decodeIfPresent(Double.self, forKey: .totalPnl) ?? 0
        totalPnlPct = try c.decodeIfPresent(Double.self, forKey: .totalPnlPct) ?? 0
        positionCount = try c.decodeIfPresent(Int.self, forKey: .positionCount) ?? 0
        marginUsedPct = try c.decodeIfPresent(Double.self, forKey: .marginUsedPct) ?? 0
    }
}

public struct ClosePositionRequest: Codable, Sendable {
    public let symbol: String
    public let side: String

    public init(symbol: String, side: String) {
        self.symbol = symbol
        self.side = side.uppercased()
    }
}

public struct ClosePositionResponse: Codable, Sendable, Equatable {
    public let message: String
    public let symbol: String
    public let side: String
}
