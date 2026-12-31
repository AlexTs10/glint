// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "NeoDrive",
    platforms: [.macOS(.v14)],
    targets: [
        .target(name: "DriveCore"),
        .executableTarget(name: "SkydiveNeo", dependencies: ["DriveCore"]),
        .testTarget(name: "DriveTests", dependencies: ["DriveCore"]),
    ]
)
