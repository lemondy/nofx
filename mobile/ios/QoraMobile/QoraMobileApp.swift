import SwiftUI
import QoraCore

@main
struct QoraMobileApp: App {
    @StateObject private var session = AppSession()

    var body: some Scene {
        WindowGroup {
            Group {
                if session.isAuthenticated {
                    MainTabView()
                } else {
                    ConnectionView()
                }
            }
            .environmentObject(session)
            .preferredColorScheme(QoraTheme.preferredScheme(for: session.appearance))
            .tint(QoraTheme.brand)
        }
    }
}
