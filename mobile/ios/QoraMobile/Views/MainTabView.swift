import SwiftUI
import QoraCore

struct MainTabView: View {
    var body: some View {
        TabView {
            OverviewView()
                .tabItem {
                    Label("总览", systemImage: "chart.line.uptrend.xyaxis")
                }

            TradersView()
                .tabItem {
                    Label("交易员", systemImage: "cpu")
                }

            FeedView()
                .tabItem {
                    Label("动态", systemImage: "bubble.left.and.text.bubble.right")
                }

            QuantView()
                .tabItem {
                    Label("量化", systemImage: "waveform.path.ecg")
                }

            SettingsView()
                .tabItem {
                    Label("设置", systemImage: "gearshape")
                }
        }
    }
}
