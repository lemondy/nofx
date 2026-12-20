import Foundation

public struct DecisionAction: Codable, Identifiable, Sendable, Equatable {
    public var id: String { "\(action)_\(symbol)_\(orderId)" }
    public let action: String
    public let symbol: String
    public let quantity: Double
    public let leverage: Int
    public let price: Double
    public let stopLoss: Double?
    public let takeProfit: Double?
    public let confidence: Int?
    public let reasoning: String?
    public let orderId: Int64
    public let success: Bool
    public let error: String

    enum CodingKeys: String, CodingKey {
        case action, symbol, quantity, leverage, price
        case stopLoss = "stop_loss"
        case takeProfit = "take_profit"
        case confidence, reasoning
        case orderId = "order_id"
        case success, error
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        action = try c.decodeIfPresent(String.self, forKey: .action) ?? ""
        symbol = try c.decodeIfPresent(String.self, forKey: .symbol) ?? ""
        quantity = try c.decodeIfPresent(Double.self, forKey: .quantity) ?? 0
        leverage = try c.decodeIfPresent(Int.self, forKey: .leverage) ?? 1
        price = try c.decodeIfPresent(Double.self, forKey: .price) ?? 0
        stopLoss = try c.decodeIfPresent(Double.self, forKey: .stopLoss)
        takeProfit = try c.decodeIfPresent(Double.self, forKey: .takeProfit)
        confidence = try c.decodeIfPresent(Int.self, forKey: .confidence)
        reasoning = try c.decodeIfPresent(String.self, forKey: .reasoning)
        orderId = try c.decodeIfPresent(Int64.self, forKey: .orderId) ?? 0
        success = try c.decodeIfPresent(Bool.self, forKey: .success) ?? false
        error = try c.decodeIfPresent(String.self, forKey: .error) ?? ""
    }
}

public struct CandidateVerdict: Codable, Identifiable, Sendable, Equatable {
    public var id: String { "\(symbol)_\(status)" }
    public let symbol: String
    public let status: String
    public let longFailed: [String]?
    public let shortFailed: [String]?
    public let reason: String?

    enum CodingKeys: String, CodingKey {
        case symbol, status
        case longFailed = "long_failed"
        case shortFailed = "short_failed"
        case reason
    }
}

public struct DecisionRecord: Codable, Identifiable, Sendable, Equatable {
    public let id: Int64
    public let traderId: String
    public let cycleNumber: Int
    public let timestamp: Date?
    public let cotTrace: String
    public let candidateCoins: [String]
    public let candidateVerdicts: [CandidateVerdict]
    public let executionLog: [String]
    public let success: Bool
    public let errorMessage: String
    public let aiRequestDurationMs: Int64
    public let decisions: [DecisionAction]

    enum CodingKeys: String, CodingKey {
        case id
        case traderId = "trader_id"
        case cycleNumber = "cycle_number"
        case timestamp
        case cotTrace = "cot_trace"
        case candidateCoins = "candidate_coins"
        case candidateVerdicts = "candidate_verdicts"
        case executionLog = "execution_log"
        case success
        case errorMessage = "error_message"
        case aiRequestDurationMs = "ai_request_duration_ms"
        case decisions
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(Int64.self, forKey: .id) ?? 0
        traderId = try c.decodeIfPresent(String.self, forKey: .traderId) ?? ""
        cycleNumber = try c.decodeIfPresent(Int.self, forKey: .cycleNumber) ?? 0
        timestamp = try c.decodeIfPresent(Date.self, forKey: .timestamp)
        cotTrace = try c.decodeIfPresent(String.self, forKey: .cotTrace) ?? ""
        candidateCoins = try c.decodeIfPresent([String].self, forKey: .candidateCoins) ?? []
        candidateVerdicts = try c.decodeIfPresent([CandidateVerdict].self, forKey: .candidateVerdicts) ?? []
        executionLog = try c.decodeIfPresent([String].self, forKey: .executionLog) ?? []
        success = try c.decodeIfPresent(Bool.self, forKey: .success) ?? false
        errorMessage = try c.decodeIfPresent(String.self, forKey: .errorMessage) ?? ""
        aiRequestDurationMs = try c.decodeIfPresent(Int64.self, forKey: .aiRequestDurationMs) ?? 0
        decisions = try c.decodeIfPresent([DecisionAction].self, forKey: .decisions) ?? []
    }
}

public struct TelegramPushRecord: Codable, Identifiable, Sendable, Equatable {
    public let id: UInt64
    public let kind: String
    public let title: String
    public let body: String
    public let status: String
    public let error: String?
    public let createdAt: Date?

    enum CodingKeys: String, CodingKey {
        case id, kind, title, body, status, error
        case createdAt = "created_at"
    }
}

public struct TelegramHistoryResponse: Codable, Sendable, Equatable {
    public let days: Int
    public let items: [TelegramPushRecord]

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        days = try c.decodeIfPresent(Int.self, forKey: .days) ?? 7
        items = try c.decodeIfPresent([TelegramPushRecord].self, forKey: .items) ?? []
    }
}
