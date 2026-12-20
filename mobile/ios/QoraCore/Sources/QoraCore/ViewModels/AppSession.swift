import Foundation

@MainActor
public final class AppSession: ObservableObject {
    private enum Keys {
        static let serverURL = "qora.mobile.server_url"
        static let userEmail = "qora.mobile.user_email"
        static let userId = "qora.mobile.user_id"
        static let refreshSeconds = "qora.mobile.refresh_seconds"
        static let appearance = "qora.mobile.appearance"
    }

    @Published public var serverURLInput: String
    @Published public private(set) var activeServerURL: URL?
    @Published public private(set) var userEmail: String?
    @Published public private(set) var userId: String?
    @Published public private(set) var isAuthenticated: Bool = false
    @Published public private(set) var isHealthy: Bool?
    @Published public private(set) var lastHealthTime: Date?
    @Published public private(set) var authError: String?
    @Published public private(set) var isSubmitting: Bool = false
    @Published public var refreshInterval: RefreshIntervalOption {
        didSet { defaults.set(refreshInterval.rawValue, forKey: Keys.refreshSeconds) }
    }
    @Published public var appearance: AppearanceMode {
        didSet { defaults.set(appearance.rawValue, forKey: Keys.appearance) }
    }

    public let discovery = QoraServerDiscovery()
    public private(set) var api: QoraAPIClient!

    private let tokenStore: TokenStoring
    private let defaults: UserDefaults

    public init(
        tokenStore: TokenStoring = KeychainTokenStore(),
        defaults: UserDefaults = .standard
    ) {
        self.tokenStore = tokenStore
        self.defaults = defaults

        let savedURL = defaults.string(forKey: Keys.serverURL) ?? ""
        self.serverURLInput = savedURL
        self.activeServerURL = QoraURLNormalizer.normalize(savedURL)
        self.userEmail = defaults.string(forKey: Keys.userEmail)
        self.userId = defaults.string(forKey: Keys.userId)

        let rawInterval = defaults.object(forKey: Keys.refreshSeconds) as? Int ?? RefreshIntervalOption.s15.rawValue
        self.refreshInterval = RefreshIntervalOption(rawValue: rawInterval) ?? .s15

        let rawAppearance = defaults.string(forKey: Keys.appearance) ?? AppearanceMode.dark.rawValue
        self.appearance = AppearanceMode(rawValue: rawAppearance) ?? .dark

        let existingToken = tokenStore.loadToken()
        self.isAuthenticated = (self.activeServerURL != nil && existingToken != nil && !(existingToken?.isEmpty ?? true))

        self.api = QoraAPIClient(
            baseURL: self.activeServerURL,
            token: existingToken,
            onUnauthorized: { [weak self] in
                Task { @MainActor in
                    self?.handleUnauthorized()
                }
            }
        )
    }

    public func selectDiscovered(_ server: DiscoveredServer) {
        serverURLInput = server.urlString
        authError = nil
        Task {
            await checkHealth()
        }
    }

    public func checkHealth() async {
        guard let url = QoraURLNormalizer.normalize(serverURLInput) else {
            isHealthy = false
            authError = "请输入合法的服务器地址，例如 http://192.168.1.20:8080"
            return
        }
        do {
            let res = try await api.health(serverURL: url)
            isHealthy = (res.status.lowercased() == "ok")
            lastHealthTime = Date()
            if authError?.contains("服务器地址") == true || authError?.contains("网络连接") == true {
                authError = nil
            }
        } catch {
            isHealthy = false
            authError = error.localizedDescription
        }
    }

    public func login(email: String, password: String) async -> Bool {
        authError = nil
        guard let url = QoraURLNormalizer.normalize(serverURLInput) else {
            authError = "请输入合法的服务器地址，例如 http://192.168.1.20:8080"
            return false
        }
        let cleanEmail = email.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanEmail.isEmpty, !password.isEmpty else {
            authError = "请输入邮箱和密码"
            return false
        }
        isSubmitting = true
        defer { isSubmitting = false }

        do {
            let res = try await api.login(email: cleanEmail, password: password, serverURL: url)
            tokenStore.saveToken(res.token)
            defaults.set(url.absoluteString, forKey: Keys.serverURL)
            defaults.set(res.email, forKey: Keys.userEmail)
            defaults.set(res.userId, forKey: Keys.userId)
            serverURLInput = url.absoluteString
            activeServerURL = url
            userEmail = res.email
            userId = res.userId
            isHealthy = true
            lastHealthTime = Date()
            await api.configure(baseURL: url, token: res.token)
            isAuthenticated = true
            discovery.stopScanning()
            return true
        } catch {
            authError = error.localizedDescription
            return false
        }
    }

    public func updateServerURL(_ raw: String) async -> Bool {
        guard let url = QoraURLNormalizer.normalize(raw) else {
            authError = "服务器地址格式无效"
            return false
        }
        serverURLInput = url.absoluteString
        activeServerURL = url
        defaults.set(url.absoluteString, forKey: Keys.serverURL)
        await api.configure(baseURL: url, token: tokenStore.loadToken())
        await checkHealth()
        return isHealthy == true
    }

    public func logout() async {
        await api.logout()
        clearLocalSession(reason: nil)
    }

    private func handleUnauthorized() {
        clearLocalSession(reason: "登录会话已过期，请重新登录")
    }

    private func clearLocalSession(reason: String?) {
        tokenStore.deleteToken()
        isAuthenticated = false
        authError = reason
        Task {
            await api.updateToken(nil)
        }
    }
}
