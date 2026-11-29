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

# 1. Generate high-tech Qora AppIcon.icns directly via CoreGraphics + ImageIO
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

    // 1. Deep space obsidian squircle base
    let rect = CGRect(x: 44, y: 44, width: 936, height: 936)
    let bgPath = CGPath(roundedRect: rect, cornerWidth: 216, cornerHeight: 216, transform: nil)
    ctx.saveGState()
    ctx.addPath(bgPath)
    ctx.clip()

    let baseColors = [
        CGColor(red: 0.055, green: 0.090, blue: 0.165, alpha: 1.0),
        CGColor(red: 0.027, green: 0.047, blue: 0.090, alpha: 1.0),
        CGColor(red: 0.016, green: 0.024, blue: 0.047, alpha: 1.0),
    ] as CFArray
    if let grad = CGGradient(colorsSpace: cs, colors: baseColors, locations: [0.0, 0.55, 1.0]) {
        ctx.drawLinearGradient(grad, start: CGPoint(x: 120, y: 980), end: CGPoint(x: 904, y: 44), options: [])
    }

    // 2. Ambient cyber-cyan radial aura behind the Q core
    let auraCenter = CGPoint(x: 496, y: 536)
    let auraColors = [
        CGColor(red: 0.133, green: 0.827, blue: 0.933, alpha: 0.30),
        CGColor(red: 0.055, green: 0.647, blue: 0.914, alpha: 0.10),
        CGColor(red: 0.016, green: 0.024, blue: 0.047, alpha: 0.0),
    ] as CFArray
    if let aura = CGGradient(colorsSpace: cs, colors: auraColors, locations: [0.0, 0.48, 1.0]) {
        ctx.drawRadialGradient(aura, startCenter: auraCenter, startRadius: 10, endCenter: auraCenter, endRadius: 430, options: [])
    }

    // 3. Subtle precision coordinate micro-grid
    ctx.setStrokeColor(CGColor(red: 0.220, green: 0.741, blue: 0.973, alpha: 0.06))
    ctx.setLineWidth(2)
    let step: CGFloat = 96
    var gx: CGFloat = 128
    while gx < 920 {
        ctx.move(to: CGPoint(x: gx, y: 60))
        ctx.addLine(to: CGPoint(x: gx, y: 964))
        gx += step
    }
    var gy: CGFloat = 128
    while gy < 920 {
        ctx.move(to: CGPoint(x: 60, y: gy))
        ctx.addLine(to: CGPoint(x: 964, y: gy))
        gy += step
    }
    ctx.strokePath()
    ctx.restoreGState()

    // 4. Metallic cyan rim highlight
    ctx.setStrokeColor(CGColor(red: 0.220, green: 0.741, blue: 0.973, alpha: 0.42))
    ctx.setLineWidth(10)
    ctx.addPath(bgPath)
    ctx.strokePath()

    // 5. Outer dashed HUD orbital ring + cardinal reticle ticks (Note: CG y=0 is bottom)
    let center = CGPoint(x: 496, y: 536)
    ctx.saveGState()
    ctx.setStrokeColor(CGColor(red: 0.220, green: 0.741, blue: 0.973, alpha: 0.24))
    ctx.setLineWidth(6)
    ctx.setLineDash(phase: 0, lengths: [18, 22])
    ctx.addArc(center: center, radius: 334, startAngle: 0, endAngle: .pi * 2, clockwise: false)
    ctx.strokePath()
    ctx.restoreGState()

    ctx.setStrokeColor(CGColor(red: 0.404, green: 0.910, blue: 0.976, alpha: 0.45))
    ctx.setLineWidth(8)
    ctx.setLineCap(.round)
    let ticks: [(CGPoint, CGPoint)] = [
        (CGPoint(x: center.x, y: center.y + 356), CGPoint(x: center.x, y: center.y + 392)),
        (CGPoint(x: center.x, y: center.y - 356), CGPoint(x: center.x, y: center.y - 392)),
        (CGPoint(x: center.x - 356, y: center.y), CGPoint(x: center.x - 392, y: center.y)),
        (CGPoint(x: center.x + 356, y: center.y), CGPoint(x: center.x + 392, y: center.y)),
    ]
    for (p0, p1) in ticks {
        ctx.move(to: p0)
        ctx.addLine(to: p1)
    }
    ctx.strokePath()

    // 6. Main luminous Q-ring (open gap at bottom-right where tail shoots out)
    let ringPath = CGMutablePath()
    ringPath.addArc(
        center: center,
        radius: 266,
        startAngle: -0.10 * .pi,
        endAngle: 1.62 * .pi,
        clockwise: false
    )
    let strokedRing = ringPath.copy(strokingWithWidth: 74, lineCap: .round, lineJoin: .round, miterLimit: 4)

    // Soft cyan outer bloom under the ring
    ctx.saveGState()
    ctx.setShadow(offset: .zero, blur: 42, color: CGColor(red: 0.133, green: 0.827, blue: 0.933, alpha: 0.60))
    ctx.setFillColor(CGColor(red: 0.133, green: 0.827, blue: 0.933, alpha: 0.25))
    ctx.addPath(strokedRing)
    ctx.fillPath()
    ctx.restoreGState()

    ctx.saveGState()
    ctx.addPath(strokedRing)
    ctx.clip()
    let ringColors = [
        CGColor(red: 0.404, green: 0.910, blue: 0.976, alpha: 1.0), // #67E8F9
        CGColor(red: 0.133, green: 0.827, blue: 0.933, alpha: 1.0), // #22D3EE
        CGColor(red: 0.063, green: 0.725, blue: 0.506, alpha: 1.0), // #10B981
    ] as CFArray
    if let ringGrad = CGGradient(colorsSpace: cs, colors: ringColors, locations: [0.0, 0.52, 1.0]) {
        ctx.drawLinearGradient(
            ringGrad,
            start: CGPoint(x: center.x - 310, y: center.y + 310),
            end: CGPoint(x: center.x + 310, y: center.y - 310),
            options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
        )
    }
    ctx.restoreGState()

    // Specular inner rim on upper-left arc
    ctx.setStrokeColor(CGColor(red: 0.878, green: 0.949, blue: 0.996, alpha: 0.55))
    ctx.setLineWidth(10)
    ctx.setLineCap(.round)
    ctx.addArc(center: center, radius: 242, startAngle: 0.45 * .pi, endAngle: 1.05 * .pi, clockwise: false)
    ctx.strokePath()

    // 7. Ascending quant signal waveform inside the Q core
    ctx.saveGState()
    ctx.setShadow(offset: .zero, blur: 18, color: CGColor(red: 0.404, green: 0.910, blue: 0.976, alpha: 0.75))
    ctx.setStrokeColor(CGColor(red: 0.902, green: 0.969, blue: 1.0, alpha: 0.96))
    ctx.setLineWidth(28)
    ctx.setLineCap(.round)
    ctx.setLineJoin(.round)
    let wavePts = [
        CGPoint(x: 336, y: 472),
        CGPoint(x: 416, y: 556),
        CGPoint(x: 478, y: 500),
        CGPoint(x: 576, y: 634),
        CGPoint(x: 642, y: 590),
    ]
    ctx.move(to: wavePts[0])
    for pt in wavePts.dropFirst() {
        ctx.addLine(to: pt)
    }
    ctx.strokePath()
    ctx.restoreGState()

    // Signal peak node
    ctx.setFillColor(CGColor(red: 0.133, green: 0.827, blue: 0.933, alpha: 1.0))
    ctx.fillEllipse(in: CGRect(x: 576 - 20, y: 634 - 20, width: 40, height: 40))

    // 8. Laser-cut Q vector tail shooting bottom-right with golden alpha node
    let tailStart = CGPoint(x: 572, y: 460)
    let tailEnd = CGPoint(x: 824, y: 208)
    let tailPath = CGMutablePath()
    tailPath.move(to: tailStart)
    tailPath.addLine(to: tailEnd)
    let strokedTail = tailPath.copy(strokingWithWidth: 74, lineCap: .round, lineJoin: .round, miterLimit: 4)

    // Warm amber bloom behind tail
    ctx.saveGState()
    ctx.setShadow(offset: .zero, blur: 34, color: CGColor(red: 0.961, green: 0.620, blue: 0.043, alpha: 0.55))
    ctx.setFillColor(CGColor(red: 0.961, green: 0.620, blue: 0.043, alpha: 0.25))
    ctx.addPath(strokedTail)
    ctx.fillPath()
    ctx.restoreGState()

    ctx.saveGState()
    ctx.addPath(strokedTail)
    ctx.clip()
    let tailColors = [
        CGColor(red: 0.133, green: 0.827, blue: 0.933, alpha: 1.0), // #22D3EE
        CGColor(red: 0.961, green: 0.620, blue: 0.043, alpha: 1.0), // #F59E0B
        CGColor(red: 0.992, green: 0.878, blue: 0.278, alpha: 1.0), // #FDE047
    ] as CFArray
    if let tailGrad = CGGradient(colorsSpace: cs, colors: tailColors, locations: [0.0, 0.56, 1.0]) {
        ctx.drawLinearGradient(
            tailGrad,
            start: tailStart,
            end: tailEnd,
            options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
        )
    }
    ctx.restoreGState()

    // Glowing core dot on Q tail tip
    ctx.setFillColor(CGColor(red: 1.0, green: 0.969, blue: 0.720, alpha: 1.0))
    ctx.fillEllipse(in: CGRect(x: tailEnd.x - 16, y: tailEnd.y - 16, width: 32, height: 32))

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
    codesign --force --deep --sign - "${OUT_APP}" >/dev/null 2>&1 || true
fi

echo "✅ Built macOS desktop app: ${OUT_APP}"
echo "   Launch via Finder double-click or: open \"${OUT_APP}\""
