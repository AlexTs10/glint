import AVFoundation
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

/// The converter receives every hardware buffer. It never uses amplitude or a transcript.
public final class PCMStream {
    private let converter: AVAudioConverter
    private let output: AVAudioFormat
    private var remaining = Data()

    public init(input: AVAudioFormat) throws {
        guard input.sampleRate > 0, input.channelCount > 0,
              let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000,
                                         channels: 1, interleaved: true),
              let converter = AVAudioConverter(from: input, to: format)
        else { throw DriveError.audio }
        self.converter = converter
        self.output = format
    }

    public func convert(_ buffer: AVAudioPCMBuffer, send: (Data) -> Void) throws {
        let capacity = ceil(Double(buffer.frameLength) * 16_000 / buffer.format.sampleRate) + 128
        guard let out = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: AVAudioFrameCount(capacity))
        else { throw DriveError.audio }
        var error: NSError?
        var read = false
        let status = converter.convert(to: out, error: &error) { _, flag in
            if read { flag.pointee = .noDataNow; return nil }
            read = true
            flag.pointee = .haveData
            return buffer
        }
        guard status != .error, let samples = out.int16ChannelData else { throw DriveError.audio }
        remaining.append(Data(bytes: samples[0], count: Int(out.frameLength) * 2))
        while remaining.count >= 1280 {
            send(Data(remaining.prefix(1280))) // 40 ms
            remaining.removeFirst(1280)
        }
    }
}

public final class Microphone {
    private let engine = AVAudioEngine()
    private var installed = false

    public init() {}

    public func start(send: @escaping (Data) -> Void, failed: @escaping () -> Void) throws {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        let stream = try PCMStream(input: format)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            do { try stream.convert(buffer, send: send) }
            catch { failed() }
        }
        installed = true
        engine.prepare()
        try engine.start()
    }

    public func stop() {
        if installed { engine.inputNode.removeTap(onBus: 0); installed = false }
        engine.stop()
    }
}

public final class Display {
    private let filter: SCContentFilter
    private let config = SCStreamConfiguration()
    private let id: CGDirectDisplayID
    public let bounds: CGRect

    public init() async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() })
        else { throw DriveError.screen }
        id = display.displayID
        bounds = CGDisplayBounds(id)
        let excluded = content.applications.filter { $0.processID == ProcessInfo.processInfo.processIdentifier }
        filter = SCContentFilter(display: display, excludingApplications: excluded, exceptingWindows: [])
        let ratio = min(1, 1280 / max(bounds.width, bounds.height))
        config.width = Int((bounds.width * ratio).rounded())
        config.height = Int((bounds.height * ratio).rounded())
        config.showsCursor = true
        config.capturesAudio = false
    }

    public func check() throws {
        guard id == CGMainDisplayID(), bounds == CGDisplayBounds(id) else { throw DriveError.changed }
    }

    public func capture() async throws -> Data {
        try check()
        let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
        let bytes = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(bytes, UTType.jpeg.identifier as CFString, 1, nil)
        else { throw DriveError.screen }
        CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: 0.78] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { throw DriveError.screen }
        return bytes as Data
    }
}
