import Foundation

public enum JSONValue: Codable, Sendable, Equatable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() {
            self = .null
        } else if let b = try? c.decode(Bool.self) {
            self = .bool(b)
        } else if let n = try? c.decode(Double.self) {
            self = .number(n)
        } else if let s = try? c.decode(String.self) {
            self = .string(s)
        } else if let a = try? c.decode([JSONValue].self) {
            self = .array(a)
        } else if let o = try? c.decode([String: JSONValue].self) {
            self = .object(o)
        } else {
            self = .null
        }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .string(let s): try c.encode(s)
        case .number(let n): try c.encode(n)
        case .bool(let b): try c.encode(b)
        case .object(let o): try c.encode(o)
        case .array(let a): try c.encode(a)
        case .null: try c.encodeNil()
        }
    }

    public subscript(_ key: String) -> JSONValue? {
        guard case .object(let dict) = self else { return nil }
        return dict[key]
    }

    public var stringValue: String? {
        if case .string(let s) = self { return s }
        return nil
    }

    public var doubleValue: Double? {
        if case .number(let n) = self { return n }
        return nil
    }

    public var intValue: Int? {
        if case .number(let n) = self { return Int(n) }
        return nil
    }

    public var boolValue: Bool? {
        if case .bool(let b) = self { return b }
        return nil
    }

    public var objectValue: [String: JSONValue]? {
        if case .object(let o) = self { return o }
        return nil
    }

    public var arrayValue: [JSONValue]? {
        if case .array(let a) = self { return a }
        return nil
    }
}

public struct MarketJSONMap: Codable, Sendable, Equatable {
    public let crypto: JSONValue?
    public let us: JSONValue?
    public let hk: JSONValue?

    public func value(for market: String) -> JSONValue? {
        switch market {
        case "crypto": return crypto
        case "us": return us
        case "hk": return hk
        default: return nil
        }
    }
}

public struct FactorMiningOverview: Codable, Sendable, Equatable {
    public let status: JSONValue?
    public let zoo: MarketJSONMap?
    public let ensemble: MarketJSONMap?
    public let qlib: MarketJSONMap?
    public let errors: [String: String]?
}

public struct PromotionLifecycleResponse: Codable, Sendable, Equatable {
    public let lifecycleStatus: JSONValue?
    public let fqReport: JSONValue?
    public let fqPairs: JSONValue?

    enum CodingKeys: String, CodingKey {
        case lifecycleStatus = "lifecycle_status"
        case fqReport = "fq_report"
        case fqPairs = "fq_pairs"
    }
}

public struct PromotionReportResponse: Codable, Sendable, Equatable {
    public let generatedAt: String?
    public let pairs: [JSONValue]
    public let fqReport: JSONValue?

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case pairs
        case fqReport = "fq_report"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        generatedAt = try c.decodeIfPresent(String.self, forKey: .generatedAt)
        pairs = try c.decodeIfPresent([JSONValue].self, forKey: .pairs) ?? []
        fqReport = try c.decodeIfPresent(JSONValue.self, forKey: .fqReport)
    }
}

public struct CodeReviewFindings: Codable, Sendable, Equatable {
    public let total: Int?
    public let high: Int?
    public let medium: Int?
    public let low: Int?
    public let info: Int?
    public let scheme: String?
}

public struct CodeReviewResolution: Codable, Sendable, Equatable {
    public let status: String
    public let fixed: Int?
    public let rejected: Int?
    public let open: Int?
}

public struct CodeReviewEntry: Codable, Identifiable, Sendable, Equatable {
    public let id: String
    public let date: String
    public let title: String
    public let titleEn: String
    public let kind: String
    public let scope: [String]
    public let baselineCommit: String
    public let summary: String
    public let findings: CodeReviewFindings?
    public let resolution: CodeReviewResolution?

    enum CodingKeys: String, CodingKey {
        case id, date, title
        case titleEn = "title_en"
        case kind, scope
        case baselineCommit = "baseline_commit"
        case summary, findings, resolution
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        date = try c.decodeIfPresent(String.self, forKey: .date) ?? ""
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? id
        titleEn = try c.decodeIfPresent(String.self, forKey: .titleEn) ?? ""
        kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? ""
        scope = try c.decodeIfPresent([String].self, forKey: .scope) ?? []
        baselineCommit = try c.decodeIfPresent(String.self, forKey: .baselineCommit) ?? ""
        summary = try c.decodeIfPresent(String.self, forKey: .summary) ?? ""
        findings = try c.decodeIfPresent(CodeReviewFindings.self, forKey: .findings)
        resolution = try c.decodeIfPresent(CodeReviewResolution.self, forKey: .resolution)
    }
}

public struct CodeReviewManifest: Codable, Sendable, Equatable {
    public let version: Int
    public let updatedAt: String
    public let repoURL: String
    public let reviews: [CodeReviewEntry]

    enum CodingKeys: String, CodingKey {
        case version
        case updatedAt = "updated_at"
        case repoURL = "repo_url"
        case reviews
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decodeIfPresent(Int.self, forKey: .version) ?? 0
        updatedAt = try c.decodeIfPresent(String.self, forKey: .updatedAt) ?? ""
        repoURL = try c.decodeIfPresent(String.self, forKey: .repoURL) ?? ""
        reviews = try c.decodeIfPresent([CodeReviewEntry].self, forKey: .reviews) ?? []
    }
}
