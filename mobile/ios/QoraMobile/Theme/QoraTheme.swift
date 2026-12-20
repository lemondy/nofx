import SwiftUI
import QoraCore

enum QoraTheme {
    // Exact tokens from docs/design/TRADING_UI_DESIGN_SYSTEM.md
    static let bg = adaptive(dark: 0x0B0E11, light: 0xF5F6F8)
    static let surface = adaptive(dark: 0x14181D, light: 0xFFFFFF)
    static let surface2 = adaptive(dark: 0x1C2127, light: 0xF3F4F6)
    static let line = adaptive(dark: 0x262C34, light: 0xE3E6EA)
    static let fg = adaptive(dark: 0xEAECEF, light: 0x1E2329)
    static let fg2 = adaptive(dark: 0xB7BDC6, light: 0x474D57)
    static let fg3 = adaptive(dark: 0x8E97A4, light: 0x5E6673)
    static let brand = adaptive(dark: 0xE0B03A, light: 0x78580D)
    static let brandFg = adaptive(dark: 0x0B0E11, light: 0xFFFFFF)
    static let up = adaptive(dark: 0x0ECB81, light: 0x026C47)
    static let down = adaptive(dark: 0xF8667A, light: 0xB8263E)
    static let warn = adaptive(dark: 0xF0A020, light: 0x9A5B00)
    static let info = adaptive(dark: 0x3B8BEB, light: 0x1A5FB8)
    static let ai = adaptive(dark: 0xAB90F9, light: 0x6045CC)

    static func pnlColor(_ value: Double) -> Color {
        if value > 0 { return up }
        if value < 0 { return down }
        return fg2
    }

    static func preferredScheme(for mode: AppearanceMode) -> ColorScheme? {
        switch mode {
        case .dark: return .dark
        case .light: return .light
        case .system: return nil
        }
    }

    private static func adaptive(dark: UInt32, light: UInt32) -> Color {
        #if canImport(UIKit)
        Color(uiColor: UIColor { traits in
            let hex = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(
                red: CGFloat((hex >> 16) & 0xFF) / 255.0,
                green: CGFloat((hex >> 8) & 0xFF) / 255.0,
                blue: CGFloat(hex & 0xFF) / 255.0,
                alpha: 1.0
            )
        })
        #else
        Color(
            red: Double((dark >> 16) & 0xFF) / 255.0,
            green: Double((dark >> 8) & 0xFF) / 255.0,
            blue: Double(dark & 0xFF) / 255.0
        )
        #endif
    }
}

extension View {
    func qoraNumeric() -> some View {
        self.fontDesign(.monospaced)
            .monospacedDigit()
    }
}
