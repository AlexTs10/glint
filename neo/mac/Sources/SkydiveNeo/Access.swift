import AppKit
import AVFoundation
import DriveCore

@MainActor
enum Access {
    private static var missing: DriveError? {
        if !CGPreflightScreenCaptureAccess() { return .screenPermission }
        if !AXIsProcessTrusted() || !CGPreflightPostEventAccess() { return .permissions }
        if AVCaptureDevice.authorizationStatus(for: .audio) != .authorized { return .microphonePermission }
        return nil
    }

    static func check() async throws {
        if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
            _ = await AVCaptureDevice.requestAccess(for: .audio)
        }
        try Task.checkCancellation()
        if let missing { throw missing }
    }

    static func openMissing() async -> Bool {
        guard let missing else { return true }
        let pane: String
        if missing == .screenPermission {
            if !UserDefaults.standard.bool(forKey: "drive.askedScreen") {
                UserDefaults.standard.set(true, forKey: "drive.askedScreen")
                if CGRequestScreenCaptureAccess() { return Self.missing == nil }
            }
            pane = "ScreenCapture"
        } else if missing == .permissions {
            if !UserDefaults.standard.bool(forKey: "drive.askedInput") {
                UserDefaults.standard.set(true, forKey: "drive.askedInput")
                if CGRequestPostEventAccess() { return Self.missing == nil }
            }
            pane = "Accessibility"
        } else {
            if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined,
               await AVCaptureDevice.requestAccess(for: .audio) { return Self.missing == nil }
            pane = "Microphone"
        }
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_\(pane)") {
            NSWorkspace.shared.open(url)
        }
        return false
    }
}

/// The helper can mint an ephemeral Modal grant. It never sees PCM, images, or tool calls.
@MainActor
final class Credentials {
    private let input = Pipe()
    private let output = Pipe()
    private let process = Process()

    func request() async throws -> URLRequest {
        let home = FileManager.default.homeDirectoryForCurrentUser
        let config = Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent("modal-profile")
        let locations = [home.appendingPathComponent(".local/bin/uv").path, "/opt/homebrew/bin/uv", "/usr/local/bin/uv"]
        guard let uv = locations.first(where: { FileManager.default.isExecutableFile(atPath: $0) }),
              let helper = Bundle.main.url(forResource: "connect", withExtension: "py"),
              let profile = try? String(contentsOf: config, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
              !profile.isEmpty else { throw DriveError.offline }
        process.executableURL = URL(fileURLWithPath: uv)
        process.arguments = ["run", "--python", "3.12", helper.path, "--grant"]
        process.environment = ProcessInfo.processInfo.environment.merging(
            ["MODAL_PROFILE": profile, "MODAL_ENVIRONMENT": "main"]) { _, new in new }
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        try process.run()
        for try await line in output.fileHandleForReading.bytes.lines {
            try Task.checkCancellation()
            return try JSONDecoder().decode(Grant.self, from: Data(line.utf8)).request()
        }
        throw DriveError.offline
    }

    func close() {
        try? input.fileHandleForWriting.close()
    }
}
