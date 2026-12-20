#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="Qora.app"
OUT_APP="${1:-${ROOT_DIR}/${APP_NAME}}"
CONTENTS_DIR="${OUT_APP}/Contents"
MACOS_DIR="${CONTENTS_DIR}/MacOS"
RES_DIR="${CONTENTS_DIR}/Resources"

echo "🔨 Building Qora macOS client -> ${OUT_APP}"

mkdir -p "${MACOS_DIR}" "${RES_DIR}"

BUILD_TMP="$(mktemp -d "/tmp/qora-app-build.XXXXXX")"
trap 'rm -rf "${BUILD_TMP}"' EXIT
MODULE_CACHE="${BUILD_TMP}/module-cache"
mkdir -p "${MODULE_CACHE}"
export CLANG_MODULE_CACHE_PATH="${MODULE_CACHE}"

# 1. Generate Qora AppIcon.icns (Apple macOS 824x824 grid, anodized obsidian + brushed platinum + champagne gold)
swift -module-cache-path "${MODULE_CACHE}" - "${RES_DIR}/AppIcon.icns" <<'SWIFT'
import CoreGraphics
import Foundation
import ImageIO

let outURL = URL(fileURLWithPath: CommandLine.arguments[1])

func renderIcon(_ size: Int) -> CGImage? {
    let cs = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: nil,
        width: size,
        height: size,
        bitsPerComponent: 8,
        bytesPerRow: size * 4,
        space: cs,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else { return nil }

    let s = CGFloat(size) / 1024.0
    ctx.scaleBy(x: s, y: s)

    // Standard Apple macOS icon proportions: 824x824 centered on 1024x1024 canvas
    let iconRect = CGRect(x: 100, y: 100, width: 824, height: 824)
    let cornerRadius: CGFloat = 185
    let squircle = CGPath(roundedRect: iconRect, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil)

    // Subtle macOS icon drop shadow
    ctx.saveGState()
    ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 28, color: CGColor(red: 0, green: 0, blue: 0, alpha: 0.48))
    ctx.setFillColor(CGColor(red: 0.05, green: 0.055, blue: 0.07, alpha: 1.0))
    ctx.addPath(squircle)
    ctx.fillPath()
    ctx.restoreGState()

    // Anodized matte obsidian base
    ctx.saveGState()
    ctx.addPath(squircle)
    ctx.clip()

    let bgColors = [
        CGColor(red: 0.110, green: 0.118, blue: 0.145, alpha: 1.0), // #1C1E25 top
        CGColor(red: 0.067, green: 0.071, blue: 0.090, alpha: 1.0), // #111217 mid
        CGColor(red: 0.039, green: 0.043, blue: 0.055, alpha: 1.0), // #0A0B0E bottom
    ] as CFArray
    if let bgGrad = CGGradient(colorsSpace: cs, colors: bgColors, locations: [0.0, 0.55, 1.0]) {
        ctx.drawLinearGradient(
            bgGrad,
            start: CGPoint(x: 512, y: 924),
            end: CGPoint(x: 512, y: 100),
            options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
        )
    }

    // Whisper-soft top studio light falloff (startRadius 0 so no center hole artifact)
    let topLightColors = [
        CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 0.06),
        CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 0.0),
    ] as CFArray
    if let topLight = CGGradient(colorsSpace: cs, colors: topLightColors, locations: [0.0, 1.0]) {
        ctx.drawRadialGradient(
            topLight,
            startCenter: CGPoint(x: 512, y: 940),
            startRadius: 0,
            endCenter: CGPoint(x: 512, y: 780),
            endRadius: 560,
            options: []
        )
    }
    ctx.restoreGState()

    // Crisp hairline inner rim (milled metal edge)
    ctx.saveGState()
    let rimRect = iconRect.insetBy(dx: 3, dy: 3)
    let rimPath = CGPath(roundedRect: rimRect, cornerWidth: cornerRadius - 3, cornerHeight: cornerRadius - 3, transform: nil)
    ctx.addPath(rimPath)
    ctx.setStrokeColor(CGColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 0.11))
    ctx.setLineWidth(5)
    ctx.strokePath()
    ctx.restoreGState()

    // Optical center for the Q mark (balanced for bottom-right tail)
    let center = CGPoint(x: 492, y: 532)
    let ringRadius: CGFloat = 216
    let strokeWidth: CGFloat = 94
    let tailAngle: CGFloat = -0.25 * .pi
    let u = CGPoint(x: cos(tailAngle), y: sin(tailAngle))   // unit along tail (+x, -y)
    let n = CGPoint(x: -sin(tailAngle), y: cos(tailAngle)) // unit perpendicular (+x, +y)

    func pt(_ along: CGFloat, _ perp: CGFloat) -> CGPoint {
        CGPoint(x: center.x + along * u.x + perp * n.x, y: center.y + along * u.y + perp * n.y)
    }

    // Full geometric ring + parallel 45-degree negative-space channel mask (even-odd)
    let fullCircle = CGMutablePath()
    fullCircle.addArc(center: center, radius: ringRadius, startAngle: 0, endAngle: .pi * 2, clockwise: false)
    let strokedRing = fullCircle.copy(strokingWithWidth: strokeWidth, lineCap: .butt, lineJoin: .miter, miterLimit: 4)

    let channelHalfW: CGFloat = 70
    let channelStart: CGFloat = 20
    let channelEnd: CGFloat = 420
    let channel = CGMutablePath()
    channel.move(to: pt(channelStart, channelHalfW))
    channel.addLine(to: pt(channelEnd, channelHalfW))
    channel.addLine(to: pt(channelEnd, -channelHalfW))
    channel.addLine(to: pt(channelStart, -channelHalfW))
    channel.closeSubpath()

    // Render Q-ring inside a transparency layer so the parallel negative-space cut + shadow are razor-clean
    ctx.saveGState()
    ctx.setShadow(offset: CGSize(width: 0, height: -10), blur: 20, color: CGColor(red: 0, green: 0, blue: 0, alpha: 0.55))
    ctx.beginTransparencyLayer(auxiliaryInfo: nil)

    // Clip to ring minus parallel diagonal channel using even-odd rule
    let ringClip = CGMutablePath()
    ringClip.addRect(iconRect)
    ringClip.addPath(channel)
    ctx.addPath(ringClip)
    ctx.clip(using: .evenOdd)

    ctx.addPath(strokedRing)
    ctx.clip()

    let metalColors = [
        CGColor(red: 0.985, green: 0.990, blue: 1.000, alpha: 1.0), // crisp platinum highlight
        CGColor(red: 0.886, green: 0.902, blue: 0.925, alpha: 1.0), // brushed silver
        CGColor(red: 0.678, green: 0.710, blue: 0.760, alpha: 1.0), // cool slate steel
    ] as CFArray
    if let metalGrad = CGGradient(colorsSpace: cs, colors: metalColors, locations: [0.0, 0.55, 1.0]) {
        ctx.drawLinearGradient(
            metalGrad,
            start: CGPoint(x: center.x - 160, y: center.y + 260),
            end: CGPoint(x: center.x + 180, y: center.y - 260),
            options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
        )
    }
    ctx.endTransparencyLayer()
    ctx.restoreGState()

    // Precision diagonal blade (Q tail): clean crisp rectangular bar with parallel clearance in the channel
    let halfW: CGFloat = 44
    let rIn: CGFloat = 62
    let rOut: CGFloat = 336

    let blade = CGMutablePath()
    blade.move(to: pt(rIn, halfW))
    blade.addLine(to: pt(rOut, halfW))
    blade.addLine(to: pt(rOut, -halfW))
    blade.addLine(to: pt(rIn, -halfW))
    blade.closeSubpath()

    // Elevation shadow for blade
    ctx.saveGState()
    ctx.setShadow(offset: CGSize(width: 0, height: -10), blur: 18, color: CGColor(red: 0, green: 0, blue: 0, alpha: 0.55))
    ctx.setFillColor(CGColor(red: 0.88, green: 0.72, blue: 0.36, alpha: 1.0))
    ctx.addPath(blade)
    ctx.fillPath()
    ctx.restoreGState()

    // Muted brushed champagne-gold finish on blade
    ctx.saveGState()
    ctx.addPath(blade)
    ctx.clip()
    let goldColors = [
        CGColor(red: 0.961, green: 0.855, blue: 0.588, alpha: 1.0), // #F5DA96 light champagne
        CGColor(red: 0.863, green: 0.678, blue: 0.322, alpha: 1.0), // #DCAD52 brushed gold
        CGColor(red: 0.698, green: 0.506, blue: 0.184, alpha: 1.0), // #B2812F deep bronze-gold
    ] as CFArray
    if let goldGrad = CGGradient(colorsSpace: cs, colors: goldColors, locations: [0.0, 0.52, 1.0]) {
        ctx.drawLinearGradient(
            goldGrad,
            start: pt(rIn, halfW),
            end: pt(rOut, -halfW),
            options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
        )
    }
    ctx.restoreGState()

    return ctx.makeImage()
}

let sizes = [16, 32, 64, 128, 256, 512, 1024]
guard let dst = CGImageDestinationCreateWithURL(outURL as CFURL, "com.apple.icns" as CFString, sizes.count, nil) else {
    exit(1)
}
for px in sizes {
    if let img = renderIcon(px) {
        CGImageDestinationAddImage(dst, img, nil)
    }
}
if !CGImageDestinationFinalize(dst) { exit(1) }
SWIFT
echo "✅ Generated AppIcon.icns"

# 2. Compile native Swift client binary targeting macOS 13.0+ explicitly
ARCH="$(uname -m)"
swiftc \
    -O \
    -target "${ARCH}-apple-macosx13.0" \
    -module-cache-path "${MODULE_CACHE}" \
    -framework Cocoa \
    -framework WebKit \
    -o "${MACOS_DIR}/QoraClient" \
    "${ROOT_DIR}/desktop/macos/NOFXApp.swift"

# 3. Render Info.plist with workspace path
sed "s|__WORKSPACE_DIR__|${ROOT_DIR}|g" "${ROOT_DIR}/desktop/macos/Info.plist" > "${CONTENTS_DIR}/Info.plist"

# 4. Ad-hoc sign so Gatekeeper/macOS local launch works cleanly
if command -v codesign >/dev/null 2>&1; then
    if ! codesign --force --deep --sign - "${OUT_APP}"; then
        echo "⚠️  Warning: codesign failed for ${OUT_APP} (continuing with unsigned bundle)" >&2
    fi
fi

# 5. Bump bundle mtime and refresh LaunchServices so macOS Finder/Dock picks up updated AppIcon.icns
touch "${CONTENTS_DIR}" "${OUT_APP}"
LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
if [ -x "${LSREGISTER}" ]; then
    "${LSREGISTER}" -f "${OUT_APP}" >/dev/null 2>&1 || true
fi

echo "✅ Built macOS desktop app: ${OUT_APP}"
echo "   Launch via Finder double-click or: open \"${OUT_APP}\""
