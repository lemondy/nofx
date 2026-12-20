import Foundation

public enum QoraDateParser {
    private static let fractionalFormatter: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    private static let standardFormatter: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    public static func parse(_ raw: String) -> Date? {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        return fractionalFormatter.date(from: trimmed) ?? standardFormatter.date(from: trimmed)
    }

    public static func makeJSONDecoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let raw = try container.decode(String.self)
            if let date = QoraDateParser.parse(raw) {
                return date
            }
            throw DecodingError.dataCorruptedError(
                in: container,
                debugDescription: "Invalid ISO8601 date string: \(raw)"
            )
        }
        return decoder
    }
}

public enum QoraFormatters {
    public static func signedUSD(_ value: Double, decimals: Int = 2) -> String {
        guard value.isFinite else { return "--" }
        let absStr = String(format: "%.\(decimals)f", abs(value))
        let formatted = addGrouping(absStr)
        if value > 0 { return "+\(formatted)" }
        if value < 0 { return "−\(formatted)" }
        return formatted
    }

    public static func usd(_ value: Double, decimals: Int = 2) -> String {
        guard value.isFinite else { return "--" }
        let absStr = String(format: "%.\(decimals)f", abs(value))
        let formatted = addGrouping(absStr)
        return value < 0 ? "−\(formatted)" : formatted
    }

    public static func signedPct(_ value: Double, decimals: Int = 2) -> String {
        guard value.isFinite else { return "--" }
        let absStr = String(format: "%.\(decimals)f%%", abs(value))
        if value > 0 { return "+\(absStr)" }
        if value < 0 { return "−\(absStr)" }
        return absStr
    }

    public static func price(_ value: Double) -> String {
        guard value.isFinite, value != 0 else { return "0" }
        let absVal = abs(value)
        if absVal >= 1000 { return addGrouping(String(format: "%.2f", value)) }
        if absVal >= 1 { return String(format: "%.4f", value) }
        if absVal >= 0.01 { return String(format: "%.5f", value) }
        return String(format: "%.6f", value)
    }

    public static func quantity(_ value: Double) -> String {
        guard value.isFinite else { return "--" }
        let absVal = abs(value)
        if absVal >= 100 { return String(format: "%.2f", value) }
        if absVal >= 1 { return String(format: "%.4f", value) }
        return String(format: "%.6f", value)
    }

    public static func shortSymbol(_ symbol: String) -> String {
        let suffixes = ["USDT", "USDC", "BUSD", "FDUSD"]
        for suffix in suffixes where symbol.uppercased().hasSuffix(suffix) {
            return String(symbol.dropLast(suffix.count))
        }
        return symbol
    }

    public static func shortDateTime(_ date: Date?) -> String {
        guard let date else { return "--" }
        let f = DateFormatter()
        f.locale = Locale(identifier: "zh_CN")
        f.dateFormat = "MM-dd HH:mm"
        return f.string(from: date)
    }

    public static func relativeTime(_ date: Date?, now: Date = Date()) -> String {
        guard let date else { return "--" }
        let diff = max(0, Int(now.timeIntervalSince(date)))
        if diff < 60 { return "\(diff) 秒前" }
        if diff < 3600 { return "\(diff / 60) 分钟前" }
        if diff < 86400 { return "\(diff / 3600) 小时前" }
        return "\(diff / 86400) 天前"
    }

    private static func addGrouping(_ numStr: String) -> String {
        let negative = numStr.hasPrefix("-")
        let body = negative ? String(numStr.dropFirst()) : numStr
        let parts = body.split(separator: ".", maxSplits: 1, omittingEmptySubsequences: false)
        let intChars = Array(parts[0])
        var grouped = ""
        for (idx, ch) in intChars.enumerated() {
            if idx > 0 && (intChars.count - idx) % 3 == 0 {
                grouped.append(",")
            }
            grouped.append(ch)
        }
        if parts.count == 2 {
            grouped.append(".")
            grouped.append(contentsOf: parts[1])
        }
        return negative ? "−\(grouped)" : grouped
    }
}
