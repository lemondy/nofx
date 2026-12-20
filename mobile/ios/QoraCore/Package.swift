// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "QoraCore",
    platforms: [
        .iOS(.v17),
        .macOS(.v14)
    ],
    products: [
        .library(
            name: "QoraCore",
            targets: ["QoraCore"]
        )
    ],
    targets: [
        .target(
            name: "QoraCore",
            path: "Sources/QoraCore"
        ),
        .testTarget(
            name: "QoraCoreTests",
            dependencies: ["QoraCore"],
            path: "Tests/QoraCoreTests"
        )
    ]
)
