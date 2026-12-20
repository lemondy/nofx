import Foundation

public struct QoraAPIResponse<T: Sendable>: Sendable {
    public let value: T
    public let isStale: Bool
    public let cachedAt: Date?

    public init(value: T, isStale: Bool = false, cachedAt: Date? = nil) {
        self.value = value
        self.isStale = isStale
        self.cachedAt = cachedAt
    }
}

public enum QoraAPIError: LocalizedError, Sendable, Equatable {
    case invalidServerURL(String)
    case unauthorized(String)
    case serverError(statusCode: Int, message: String)
    case decodingError(String)
    case networkError(String)

    public var errorDescription: String? {
        switch self {
        case .invalidServerURL(let raw):
            return "服务器地址无效：\(raw)"
        case .unauthorized(let msg):
            return msg.isEmpty ? "登录已失效，请重新登录" : msg
        case .serverError(let code, let msg):
            return "请求失败（HTTP \(code)）：\(msg)"
        case .decodingError(let msg):
            return "数据解析失败：\(msg)"
        case .networkError(let msg):
            return "网络连接失败：\(msg)"
        }
    }
}

public enum QoraURLNormalizer {
    public static func normalize(_ raw: String) -> URL? {
        var trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        let lower = trimmed.lowercased()
        if lower.contains("://") {
            guard lower.hasPrefix("http://") || lower.hasPrefix("https://") else {
                return nil
            }
        } else {
            trimmed = "http://\(trimmed)"
        }
        while trimmed.hasSuffix("/") {
            trimmed.removeLast()
        }
        guard var components = URLComponents(string: trimmed),
              let scheme = components.scheme?.lowercased(),
              (scheme == "http" || scheme == "https"),
              let host = components.host, !host.isEmpty else {
            return nil
        }
        components.scheme = scheme
        if components.path.hasSuffix("/api") {
            components.path.removeLast(4)
        }
        return components.url
    }
}

public actor QoraAPIClient {
    private var baseURL: URL?
    private var token: String?
    private let session: URLSession
    private let decoder: JSONDecoder
    private let onUnauthorized: (@Sendable () -> Void)?

    public init(
        baseURL: URL? = nil,
        token: String? = nil,
        session: URLSession? = nil,
        onUnauthorized: (@Sendable () -> Void)? = nil
    ) {
        self.baseURL = baseURL
        self.token = token
        if let session {
            self.session = session
        } else {
            let config = URLSessionConfiguration.default
            config.timeoutIntervalForRequest = 15
            config.timeoutIntervalForResource = 30
            config.waitsForConnectivity = false
            self.session = URLSession(configuration: config)
        }
        self.decoder = QoraDateParser.makeJSONDecoder()
        self.onUnauthorized = onUnauthorized
    }

    public func configure(baseURL: URL?, token: String?) {
        self.baseURL = baseURL
        self.token = token
    }

    public func updateToken(_ token: String?) {
        self.token = token
    }

    // MARK: - Public Endpoints

    public func health(serverURL: URL? = nil) async throws -> HealthResponse {
        try await request(
            path: "/api/health",
            method: "GET",
            requiresAuth: false,
            overrideBaseURL: serverURL
        ).value
    }

    public func login(email: String, password: String, serverURL: URL? = nil) async throws -> LoginResponse {
        let body = try JSONEncoder().encode(LoginRequest(email: email, password: password))
        return try await request(
            path: "/api/login",
            method: "POST",
            body: body,
            requiresAuth: false,
            overrideBaseURL: serverURL
        ).value
    }

    public func logout() async {
        do {
            let _: SimpleMessageResponse = try await request(path: "/api/logout", method: "POST").value
        } catch {
            // Best-effort server logout
        }
    }

    // MARK: - Funds Overview

    public func fetchFundsOverview(days: Int = 90, includePaper: Bool = false) async throws -> QoraAPIResponse<FundsOverview> {
        let clampedDays = max(1, min(365, days))
        let flag = includePaper ? "1" : "0"
        return try await request(
            path: "/api/funds/overview",
            queryItems: [
                URLQueryItem(name: "days", value: String(clampedDays)),
                URLQueryItem(name: "tz", value: "Asia/Shanghai"),
                URLQueryItem(name: "include_paper", value: flag)
            ]
        )
    }

    // MARK: - Traders & Positions

    public func fetchMyTraders() async throws -> [TraderSummary] {
        try await request(path: "/api/my-traders").value
    }

    public func fetchAccount(traderId: String) async throws -> QoraAPIResponse<AccountSnapshot> {
        try await request(
            path: "/api/account",
            queryItems: [URLQueryItem(name: "trader_id", value: traderId)]
        )
    }

    public func fetchPositions(traderId: String) async throws -> QoraAPIResponse<[Position]> {
        // Futures returns JSON `null` when flat, so decode optional and coalesce to [].
        let res: QoraAPIResponse<[Position]?> = try await request(
            path: "/api/positions",
            queryItems: [URLQueryItem(name: "trader_id", value: traderId)]
        )
        return QoraAPIResponse(value: res.value ?? [], isStale: res.isStale, cachedAt: res.cachedAt)
    }

    public func fetchPositionHistory(traderId: String, limit: Int = 50) async throws -> PositionHistoryResponse {
        try await request(
            path: "/api/positions/history",
            queryItems: [
                URLQueryItem(name: "trader_id", value: traderId),
                URLQueryItem(name: "limit", value: String(max(1, min(500, limit))))
            ]
        ).value
    }

    public func fetchRiskStatus(traderId: String) async throws -> QoraAPIResponse<RiskStatus> {
        try await request(
            path: "/api/risk-status",
            queryItems: [URLQueryItem(name: "trader_id", value: traderId)]
        )
    }

    public func fetchStatistics(traderId: String) async throws -> TraderStatistics {
        try await request(
            path: "/api/statistics",
            queryItems: [URLQueryItem(name: "trader_id", value: traderId)]
        ).value
    }

    public func fetchEquityHistory(traderId: String) async throws -> [EquityPoint] {
        try await request(
            path: "/api/equity-history",
            queryItems: [URLQueryItem(name: "trader_id", value: traderId)]
        ).value
    }

    // MARK: - Decisions & Telegram Feed

    public func fetchLatestDecisions(traderId: String, limit: Int = 20) async throws -> [DecisionRecord] {
        try await request(
            path: "/api/decisions/latest",
            queryItems: [
                URLQueryItem(name: "trader_id", value: traderId),
                URLQueryItem(name: "limit", value: String(max(1, min(100, limit))))
            ]
        ).value
    }

    public func fetchTelegramHistory(days: Int = 7, limit: Int = 100, kind: String = "") async throws -> TelegramHistoryResponse {
        var items = [
            URLQueryItem(name: "days", value: String(max(1, min(7, days)))),
            URLQueryItem(name: "limit", value: String(max(1, min(200, limit))))
        ]
        if !kind.isEmpty && kind != "all" {
            items.append(URLQueryItem(name: "kind", value: kind))
        }
        return try await request(path: "/api/telegram/history", queryItems: items).value
    }

    // MARK: - Quant, Promotion & Reviews

    public func fetchFactorMiningOverview() async throws -> FactorMiningOverview {
        try await request(path: "/api/factor-mining/overview").value
    }

    public func fetchPromotionLifecycle() async throws -> PromotionLifecycleResponse {
        try await request(path: "/api/promotion/lifecycle").value
    }

    public func fetchCodeReviews() async throws -> CodeReviewManifest {
        try await request(path: "/api/code-reviews").value
    }

    // MARK: - Controlled Actions

    public func startTrader(id: String) async throws -> SimpleMessageResponse {
        let encoded = encodePathComponent(id)
        return try await request(path: "/api/traders/\(encoded)/start", method: "POST").value
    }

    public func stopTrader(id: String) async throws -> SimpleMessageResponse {
        let encoded = encodePathComponent(id)
        return try await request(path: "/api/traders/\(encoded)/stop", method: "POST").value
    }

    public func closePosition(traderId: String, symbol: String, side: String) async throws -> ClosePositionResponse {
        let encoded = encodePathComponent(traderId)
        let body = try JSONEncoder().encode(ClosePositionRequest(symbol: symbol, side: side))
        return try await request(
            path: "/api/traders/\(encoded)/close-position",
            method: "POST",
            body: body
        ).value
    }

    // MARK: - Core HTTP

    private func encodePathComponent(_ value: String) -> String {
        var allowed = CharacterSet.urlPathAllowed
        allowed.remove(charactersIn: "/")
        return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value
    }

    private func request<T: Decodable & Sendable>(
        path: String,
        method: String = "GET",
        queryItems: [URLQueryItem] = [],
        body: Data? = nil,
        requiresAuth: Bool = true,
        overrideBaseURL: URL? = nil
    ) async throws -> QoraAPIResponse<T> {
        guard let root = overrideBaseURL ?? baseURL else {
            throw QoraAPIError.invalidServerURL("未配置服务器地址")
        }
        guard var components = URLComponents(url: root, resolvingAgainstBaseURL: false) else {
            throw QoraAPIError.invalidServerURL(root.absoluteString)
        }
        let basePath = components.path.hasSuffix("/") ? String(components.path.dropLast()) : components.path
        components.path = basePath + path
        if !queryItems.isEmpty {
            components.queryItems = queryItems
        }
        guard let finalURL = components.url else {
            throw QoraAPIError.invalidServerURL(root.absoluteString + path)
        }

        var req = URLRequest(url: finalURL)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        if requiresAuth {
            guard let token, !token.isEmpty else {
                throw QoraAPIError.unauthorized("尚未登录")
            }
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: req)
        } catch {
            throw QoraAPIError.networkError(error.localizedDescription)
        }

        guard let http = response as? HTTPURLResponse else {
            throw QoraAPIError.networkError("无效的 HTTP 响应")
        }

        if http.statusCode == 401 {
            let msg = parseErrorMessage(from: data) ?? "登录已失效，请重新登录"
            if requiresAuth {
                onUnauthorized?()
            }
            throw QoraAPIError.unauthorized(msg)
        }

        guard (200..<300).contains(http.statusCode) else {
            let msg = parseErrorMessage(from: data) ?? HTTPURLResponse.localizedString(forStatusCode: http.statusCode)
            throw QoraAPIError.serverError(statusCode: http.statusCode, message: msg)
        }

        let isStale = http.value(forHTTPHeaderField: "X-NOFX-Stale") == "1"
        let cachedAt = http.value(forHTTPHeaderField: "X-NOFX-Cached-At").flatMap { QoraDateParser.parse($0) }

        do {
            let decoded = try decoder.decode(T.self, from: data)
            return QoraAPIResponse(value: decoded, isStale: isStale, cachedAt: cachedAt)
        } catch {
            throw QoraAPIError.decodingError(error.localizedDescription)
        }
    }

    private func parseErrorMessage(from data: Data) -> String? {
        guard !data.isEmpty else { return nil }
        if let parsed = try? JSONDecoder().decode(APIErrorResponse.self, from: data), !parsed.error.isEmpty {
            return parsed.error
        }
        return String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
