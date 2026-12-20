import SwiftUI
import QoraCore

struct QoraCard<Content: View>: View {
    let padding: CGFloat
    @ViewBuilder let content: Content

    init(padding: CGFloat = 14, @ViewBuilder content: () -> Content) {
        self.padding = padding
        self.content = content()
    }

    var body: some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(QoraTheme.surface)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .stroke(QoraTheme.line, lineWidth: 1)
            )
    }
}

enum QoraBadgeTone {
    case neutral, brand, up, down, warn, info, ai

    var foreground: Color {
        switch self {
        case .neutral: return QoraTheme.fg2
        case .brand: return QoraTheme.brand
        case .up: return QoraTheme.up
        case .down: return QoraTheme.down
        case .warn: return QoraTheme.warn
        case .info: return QoraTheme.info
        case .ai: return QoraTheme.ai
        }
    }

    var background: Color {
        foreground.opacity(0.14)
    }
}

struct QoraBadge: View {
    let text: String
    let tone: QoraBadgeTone

    init(_ text: String, tone: QoraBadgeTone = .neutral) {
        self.text = text
        self.tone = tone
    }

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .semibold))
            .foregroundStyle(tone.foreground)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(tone.background)
            .clipShape(RoundedRectangle(cornerRadius: 5, style: .continuous))
    }
}

struct QoraStatBlock: View {
    let title: String
    let value: String
    var valueColor: Color = QoraTheme.fg
    var subtitle: String? = nil
    var subtitleColor: Color = QoraTheme.fg3

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.caption)
                .foregroundStyle(QoraTheme.fg3)
                .lineLimit(1)
            Text(value)
                .font(.system(size: 18, weight: .semibold))
                .foregroundStyle(valueColor)
                .qoraNumeric()
                .lineLimit(1)
                .minimumScaleFactor(0.75)
            if let subtitle {
                Text(subtitle)
                    .font(.caption2)
                    .foregroundStyle(subtitleColor)
                    .qoraNumeric()
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct QoraStaleBanner: View {
    let cachedAt: Date?

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "clock.badge.exclamationmark")
                .foregroundStyle(QoraTheme.warn)
            Text("当前展示缓存快照（\(QoraFormatters.relativeTime(cachedAt))）")
                .font(.caption)
                .foregroundStyle(QoraTheme.warn)
            Spacer()
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(QoraTheme.warn.opacity(0.12))
        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
    }
}

struct QoraErrorBanner: View {
    let message: String

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(QoraTheme.down)
            Text(message)
                .font(.caption)
                .foregroundStyle(QoraTheme.fg)
            Spacer()
        }
        .padding(12)
        .background(QoraTheme.down.opacity(0.12))
        .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(QoraTheme.down.opacity(0.35), lineWidth: 1)
        )
    }
}

struct QoraEmptyState: View {
    let systemImage: String
    let title: String
    let message: String

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: systemImage)
                .font(.system(size: 32, weight: .light))
                .foregroundStyle(QoraTheme.fg3)
            Text(title)
                .font(.headline)
                .foregroundStyle(QoraTheme.fg)
            Text(message)
                .font(.caption)
                .foregroundStyle(QoraTheme.fg3)
                .multilineTextAlignment(.center)
        }
        .padding(28)
        .frame(maxWidth: .infinity)
    }
}
