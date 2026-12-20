import Foundation

public struct FundsAmounts: Codable, Sendable, Equatable {
    public let initialBalance: Double
    public let currentEquity: Double
    public let unrealizedPnl: Double
    public let netTransfers: Double
    public let tradingPnl: Double
    public let fees: Double
    public let funding: Double
    public let otherIncome: Double
    public let preSnapshotPnl: Double
    public let unexplained: Double
    public let adjustedPnl: Double
    public let adjustedReturnPct: Double
    public let rawReturnPct: Double

    enum CodingKeys: String, CodingKey {
        case initialBalance = "initial_balance"
        case currentEquity = "current_equity"
        case unrealizedPnl = "unrealized_pnl"
        case netTransfers = "net_transfers"
        case tradingPnl = "trading_pnl"
        case fees, funding
        case otherIncome = "other_income"
        case preSnapshotPnl = "pre_snapshot_pnl"
        case unexplained
        case adjustedPnl = "adjusted_pnl"
        case adjustedReturnPct = "adjusted_return_pct"
        case rawReturnPct = "raw_return_pct"
    }
}

public struct FundsAccount: Codable, Identifiable, Sendable, Equatable {
    public var id: String { traderId }
    public let traderId: String
    public let name: String
    public let kind: String
    public let exchange: String
    public let initialBalance: Double
    public let currentEquity: Double
    public let unrealizedPnl: Double
    public let netTransfers: Double
    public let tradingPnl: Double
    public let fees: Double
    public let funding: Double
    public let adjustedPnl: Double
    public let adjustedReturnPct: Double
    public let rawReturnPct: Double
    public let firstDate: String
    public let lastDate: String
    public let warnings: [String]

    enum CodingKeys: String, CodingKey {
        case traderId = "trader_id"
        case name, kind, exchange
        case initialBalance = "initial_balance"
        case currentEquity = "current_equity"
        case unrealizedPnl = "unrealized_pnl"
        case netTransfers = "net_transfers"
        case tradingPnl = "trading_pnl"
        case fees, funding
        case adjustedPnl = "adjusted_pnl"
        case adjustedReturnPct = "adjusted_return_pct"
        case rawReturnPct = "raw_return_pct"
        case firstDate = "first_date"
        case lastDate = "last_date"
        case warnings
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        traderId = try c.decode(String.self, forKey: .traderId)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? traderId
        kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? ""
        exchange = try c.decodeIfPresent(String.self, forKey: .exchange) ?? ""
        initialBalance = try c.decodeIfPresent(Double.self, forKey: .initialBalance) ?? 0
        currentEquity = try c.decodeIfPresent(Double.self, forKey: .currentEquity) ?? 0
        unrealizedPnl = try c.decodeIfPresent(Double.self, forKey: .unrealizedPnl) ?? 0
        netTransfers = try c.decodeIfPresent(Double.self, forKey: .netTransfers) ?? 0
        tradingPnl = try c.decodeIfPresent(Double.self, forKey: .tradingPnl) ?? 0
        fees = try c.decodeIfPresent(Double.self, forKey: .fees) ?? 0
        funding = try c.decodeIfPresent(Double.self, forKey: .funding) ?? 0
        adjustedPnl = try c.decodeIfPresent(Double.self, forKey: .adjustedPnl) ?? 0
        adjustedReturnPct = try c.decodeIfPresent(Double.self, forKey: .adjustedReturnPct) ?? 0
        rawReturnPct = try c.decodeIfPresent(Double.self, forKey: .rawReturnPct) ?? 0
        firstDate = try c.decodeIfPresent(String.self, forKey: .firstDate) ?? ""
        lastDate = try c.decodeIfPresent(String.self, forKey: .lastDate) ?? ""
        warnings = try c.decodeIfPresent([String].self, forKey: .warnings) ?? []
    }
}

public struct FundsDaily: Codable, Identifiable, Sendable, Equatable {
    public var id: String { "\(traderId ?? "TOTAL")_\(date)" }
    public let date: String
    public let traderId: String?
    public let name: String?
    public let openEquity: Double
    public let closeEquity: Double
    public let deltaEquity: Double
    public let tradingPnl: Double
    public let fees: Double
    public let funding: Double
    public let netTransfer: Double

    enum CodingKeys: String, CodingKey {
        case date
        case traderId = "trader_id"
        case name
        case openEquity = "open_equity"
        case closeEquity = "close_equity"
        case deltaEquity = "delta_equity"
        case tradingPnl = "trading_pnl"
        case fees, funding
        case netTransfer = "net_transfer"
    }
}

public struct FundsOverview: Codable, Sendable, Equatable {
    public let generatedAt: Date?
    public let tz: String
    public let days: Int
    public let totals: FundsAmounts
    public let accounts: [FundsAccount]
    public let dailyTotal: [FundsDaily]

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case tz, days, totals, accounts
        case dailyTotal = "daily_total"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        generatedAt = try c.decodeIfPresent(Date.self, forKey: .generatedAt)
        tz = try c.decodeIfPresent(String.self, forKey: .tz) ?? "Asia/Shanghai"
        days = try c.decodeIfPresent(Int.self, forKey: .days) ?? 90
        totals = try c.decode(FundsAmounts.self, forKey: .totals)
        accounts = try c.decodeIfPresent([FundsAccount].self, forKey: .accounts) ?? []
        dailyTotal = try c.decodeIfPresent([FundsDaily].self, forKey: .dailyTotal) ?? []
    }
}
