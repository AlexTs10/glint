// swift-tools-version: 5.10
import PackageDescription
import Foundation

// The regular client builds offline with no native dependencies. The decision
// build links a checked distribution, signed inside the app by build-mac.sh.
let runtime = ProcessInfo.processInfo.environment["NEO_ORT_ROOT"]
let flags: [SwiftSetting] = runtime == nil ? [] : [.define("NEO_LOCAL_DECISION")]
// XCTest loads the test bundle from a separate process, outside the signed app.
let testRuntime: [LinkerSetting] = runtime.map {
    [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", $0 + "/lib"])]
} ?? []
var targets: [Target] = [
    .target(name: "DriveCore", dependencies: runtime == nil ? [] : ["DecisionRuntime"], swiftSettings: flags),
    .executableTarget(name: "SkydiveNeo", dependencies: ["DriveCore"], swiftSettings: flags),
    .testTarget(name: "DriveTests", dependencies: ["DriveCore"], swiftSettings: flags, linkerSettings: testRuntime),
]
if let root = runtime {
    targets += [
        .target(name: "DecisionRuntime", cxxSettings: [.unsafeFlags(["-I", root + "/include"])],
                linkerSettings: [.unsafeFlags(["-L", root + "/lib", "-lonnxruntime", "-Xlinker", "-rpath",
                                               "-Xlinker", "@executable_path/../Frameworks"])]),
        .executableTarget(name: "DecisionProbe", dependencies: ["DriveCore"], linkerSettings: testRuntime),
    ]
}
let package = Package(name: "NeoDrive", platforms: [.macOS(.v14)], targets: targets, cxxLanguageStandard: .cxx17)
