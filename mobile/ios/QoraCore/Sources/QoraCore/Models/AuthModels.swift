import Foundation

public struct HealthResponse: Codable, Sendable, Equatable {
    public let status: String
    public let time: String?
}

public struct LoginRequest: Codable, Sendable {
    public let email: String
    public let password: String

    public init(email: String, password: String) {
        self.email = email
        self.password = password
    }
}

public struct LoginResponse: Codable, Sendable, Equatable {
    public let token: String
    public let userId: String
    public let email: String
    public let message: String?

    enum CodingKeys: String, CodingKey {
        case token
        case userId = "user_id"
        case email
        case message
    }
}

public struct APIErrorResponse: Codable, Sendable, Equatable {
    public let error: String
    public let errorKey: String?
    public let errorParams: [String: String]?

    enum CodingKeys: String, CodingKey {
        case error
        case errorKey = "error_key"
        case errorParams = "error_params"
    }
}

public struct SimpleMessageResponse: Codable, Sendable, Equatable {
    public let message: String
}

public struct DiscoveredServer: Identifiable, Hashable, Sendable {
    public let id: String
    public let name: String
    public let host: String
    public let port: Int

    public init(name: String, host: String, port: Int) {
        self.name = name
        self.host = host
        self.port = port
        self.id = "\(host):\(port)"
    }

    public var urlString: String {
        if host.contains(":") && !host.hasPrefix("[") {
            return "http://[\(host)]:\(port)"
        }
        return "http://\(host):\(port)"
    }
}

public enum AppearanceMode: String, CaseIterable, Identifiable, Sendable {
    case dark
    case light
    case system

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .dark: return "深色"
        case .light: return "浅色"
        case .system: return "跟随系统"
        }
    }
}

public enum RefreshIntervalOption: Int, CaseIterable, Identifiable, Sendable {
    case off = 0
    case s5 = 5
    case s15 = 15
    case s30 = 30
    case s60 = 60

    public var id: Int { rawValue }

    public var label: String {
        switch self {
        case .off: return "关闭"
        case .s5: return "5 秒"
        case .s15: return "15 秒"
        case .s30: return "30 秒"
        case .s60: return "60 秒"
        }
    }
}
