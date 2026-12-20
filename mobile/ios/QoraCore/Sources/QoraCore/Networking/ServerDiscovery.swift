import Foundation
import Network

@MainActor
public final class QoraServerDiscovery: ObservableObject {
    @Published public private(set) var servers: [DiscoveredServer] = []
    @Published public private(set) var isScanning: Bool = false

    private var browser: NWBrowser?
    private var connections: [String: NWConnection] = [:]
    private let queue = DispatchQueue(label: "ai.qora.discovery")

    public init() {}

    public func startScanning() {
        stopScanning()
        servers = []
        isScanning = true

        let params = NWParameters()
        params.includePeerToPeer = true
        let descriptor = NWBrowser.Descriptor.bonjour(type: "_qora._tcp", domain: nil)
        let browser = NWBrowser(for: descriptor, using: params)
        self.browser = browser

        browser.stateUpdateHandler = { [weak self] state in
            Task { @MainActor in
                switch state {
                case .failed, .cancelled:
                    self?.isScanning = false
                case .ready:
                    self?.isScanning = true
                default:
                    break
                }
            }
        }

        browser.browseResultsChangedHandler = { [weak self] results, _ in
            guard let self else { return }
            for result in results {
                guard case .service(let name, _, _, _) = result.endpoint else { continue }
                let endpoint = result.endpoint
                Task { @MainActor in
                    self.resolve(endpoint: endpoint, serviceName: name)
                }
            }
        }

        browser.start(queue: queue)
    }

    public func stopScanning() {
        browser?.cancel()
        browser = nil
        for (_, conn) in connections {
            conn.cancel()
        }
        connections.removeAll()
        isScanning = false
    }

    private func resolve(endpoint: NWEndpoint, serviceName: String) {
        let key = "\(endpoint)"
        guard connections[key] == nil else { return }

        let connection = NWConnection(to: endpoint, using: .tcp)
        connections[key] = connection
        connection.stateUpdateHandler = { [weak self] state in
            switch state {
            case .ready:
                if let path = connection.currentPath,
                   case .hostPort(let host, let port) = path.remoteEndpoint {
                    let cleanHost = Self.cleanHostString(host)
                    let portValue = Int(port.rawValue)
                    let discovered = DiscoveredServer(name: serviceName, host: cleanHost, port: portValue)
                    Task { @MainActor in
                        guard let self else { return }
                        if !self.servers.contains(where: { $0.id == discovered.id }) {
                            self.servers.append(discovered)
                            self.servers.sort { $0.name < $1.name }
                        }
                    }
                }
                connection.cancel()
                Task { @MainActor in
                    self?.connections.removeValue(forKey: key)
                }
            case .failed, .cancelled:
                Task { @MainActor in
                    self?.connections.removeValue(forKey: key)
                }
            default:
                break
            }
        }
        connection.start(queue: queue)
    }

    private nonisolated static func cleanHostString(_ host: NWEndpoint.Host) -> String {
        switch host {
        case .ipv4(let addr):
            return "\(addr)"
        case .ipv6(let addr):
            let raw = "\(addr)"
            if let pct = raw.firstIndex(of: "%") {
                return String(raw[..<pct])
            }
            return raw
        case .name(let name, _):
            return name
        @unknown default:
            return "\(host)"
        }
    }
}
