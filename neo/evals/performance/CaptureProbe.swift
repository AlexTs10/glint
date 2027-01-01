// The panel has a transparent 16-point margin, two points of which overlap the display.
// Only this probe's window is captured, with no permission request or persisted pixels.
import AppKit
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers
import VideoToolbox

private let width = 1280
private let height = 832
private func now() -> UInt64 { DispatchTime.now().uptimeNanoseconds }
private func elapsed(_ t: UInt64, _ since: UInt64) -> Double { Double(t - since) / 1e6 }
private enum Failure: Error {
  case noPermission, noWindow, unsafeFrame, noMarker, noImage, jpeg, stream
}

private final class CanvasWindow: NSPanel {
  override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
    frameRect
  }
  override var canBecomeKey: Bool { false }
  override var canBecomeMain: Bool { false }
}

private final class Canvas: NSView {
  var code = 0
  override var isOpaque: Bool { false }
  override func draw(_ dirty: NSRect) {
    guard let ctx = NSGraphicsContext.current?.cgContext else { return }
    ctx.clear(bounds)
    ctx.clip(to: CGRect(x: 0, y: 0, width: bounds.width - 16, height: bounds.height))
    NSColor.white.setFill()
    bounds.fill()
    for row in 0..<32 {
      let y = CGFloat(row) * 30 + 6
      let cell = CGRect(x: 0, y: y, width: bounds.width, height: 26)
      if row == code % 32 {
        NSColor.systemBlue.setFill()
        cell.fill()
      }
      ("Item \(row)              Document \(row + 12)                    2027-01-01                File  \(row)     Sample data"
        as NSString)
        .draw(
          at: CGPoint(x: 24, y: y + 4),
          withAttributes: [
            .font: NSFont.monospacedSystemFont(ofSize: 15, weight: .regular),
            .foregroundColor: NSColor.black,
          ])
    }
    let bits = 1 | (code << 2)  // header 10, eight low bits first
    for bit in 0..<10 {
      ((bits >> bit) & 1 == 1 ? NSColor.white : NSColor.black).setFill()
      CGRect(
        x: CGFloat(bit) * bounds.width / 10, y: bounds.midY - 30, width: bounds.width / 10 + 1,
        height: 60
      ).fill()
    }
  }
}

private func marker(_ image: CGImage) throws -> Int {
  guard image.width == width, image.height == height else { throw Failure.noImage }
  var stripe = [UInt8](repeating: 0, count: 10)
  try stripe.withUnsafeMutableBytes { raw in
    guard
      let ctx = CGContext(
        data: raw.baseAddress, width: 10, height: 1, bitsPerComponent: 8, bytesPerRow: 10,
        space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
    else { throw Failure.noImage }
    ctx.interpolationQuality = .none
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: 10, height: 1))
  }
  guard stripe[0] > 170, stripe[1] < 85 else { throw Failure.noMarker }
  return (0..<8).reduce(0) { $0 | ((stripe[$1 + 2] > 127 ? 1 : 0) << $1) }
}

private func compress(_ image: CGImage) throws -> Int {
  let bytes = NSMutableData()
  guard
    let dest = CGImageDestinationCreateWithData(bytes, UTType.jpeg.identifier as CFString, 1, nil)
  else { throw Failure.jpeg }
  CGImageDestinationAddImage(
    dest, image, [kCGImageDestinationLossyCompressionQuality: 0.78] as CFDictionary)
  guard CGImageDestinationFinalize(dest) else { throw Failure.jpeg }
  return bytes.length
}

private struct Frame: @unchecked Sendable {
  let image: CGImage
  let received: UInt64
}

private final class Sink: NSObject, SCStreamOutput, SCStreamDelegate {
  let inbox = AsyncStream<Frame>.makeStream(bufferingPolicy: .bufferingNewest(4))
  func stream(
    _ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType
  ) {
    let t = now()
    guard type == .screen, sample.isValid,
      let rows = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
        as? [[SCStreamFrameInfo: Any]],
      let flag = rows.first?[.status] as? Int, SCFrameStatus(rawValue: flag) == .complete,
      let pixels = sample.imageBuffer
    else { return }
    var image: CGImage?
    guard VTCreateCGImageFromCVPixelBuffer(pixels, options: nil, imageOut: &image) == noErr,
      let image
    else { return }
    inbox.continuation.yield(Frame(image: image, received: t))
  }
  func stream(_ stream: SCStream, didStopWithError error: any Error) {
    inbox.continuation.finish()
  }
}

private struct Trial: Codable {
  let method: String
  let block, code, stale: Int
  let received_ms, ready_ms, jpeg_ms: Double
  let size: Int
}

@main
private enum Probe {
  @MainActor static func run() async throws {
    guard CGPreflightScreenCaptureAccess() else { throw Failure.noPermission }
    let validateAfter = CommandLine.arguments.contains("--encode-first")
    let application = NSApplication.shared
    _ = application.setActivationPolicy(.accessory)
    let screens = NSScreen.screens.map(\.frame)
    guard let left = screens.min(by: { $0.minX < $1.minX }) else { throw Failure.unsafeFrame }
    let rect = CGRect(x: left.minX - 1468, y: left.midY - 478, width: 1470, height: 956)
    let panel = CanvasWindow(
      contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered,
      defer: false)
    panel.isReleasedWhenClosed = false
    panel.hidesOnDeactivate = false
    panel.ignoresMouseEvents = true
    panel.hasShadow = false
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.collectionBehavior = [.transient, .ignoresCycle]
    let canvas = Canvas(frame: CGRect(origin: .zero, size: rect.size))
    panel.contentView = canvas
    panel.setFrame(rect, display: true)
    func isolated() -> Bool {
      !panel.isKeyWindow && NSScreen.screens.allSatisfy { panel.frame.maxX - 2 <= $0.frame.minX }
    }
    guard isolated() else { throw Failure.unsafeFrame }
    defer {
      panel.orderOut(nil)
      panel.close()
    }
    panel.orderBack(nil)
    canvas.display()
    CATransaction.flush()
    try await Task.sleep(nanoseconds: 300_000_000)
    guard isolated() else { throw Failure.unsafeFrame }
    let own = try await SCShareableContent.currentProcess
    guard
      let source = own.windows.first(where: {
        $0.windowID == CGWindowID(panel.windowNumber)
          && $0.owningApplication?.processID == ProcessInfo.processInfo.processIdentifier
      })
    else { throw Failure.noWindow }
    FileHandle.standardError.write(
      Data(
        "Own panel ordered=\(panel.isVisible), SCWindow onscreen=\(source.isOnScreen), size=\(source.frame.size)\n"
          .utf8))
    let filter = SCContentFilter(desktopIndependentWindow: source)
    var samples = [Trial]()
    var counter = 0
    for (block, method) in ["shot", "stream", "stream", "shot"].enumerated() {
      let cfg = SCStreamConfiguration()
      cfg.width = width
      cfg.height = height
      cfg.showsCursor = false
      cfg.capturesAudio = false
      if method == "stream" {
        cfg.pixelFormat = kCVPixelFormatType_32BGRA
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: 60)
        cfg.queueDepth = 3
      }
      let sink = Sink()
      var frames = sink.inbox.stream.makeAsyncIterator()
      let stream =
        method == "stream" ? SCStream(filter: filter, configuration: cfg, delegate: sink) : nil
      if let stream {
        try stream.addStreamOutput(
          sink, type: .screen, sampleHandlerQueue: DispatchQueue(label: "synthetic-panel"))
        try await stream.startCapture()
      }
      for _ in 0..<55 {
        counter += 1
        guard isolated() else { throw Failure.unsafeFrame }
        canvas.code = counter
        canvas.display()
        CATransaction.flush()
        let start = now()
        var stale = 0
        while true {
          let frame: Frame
          if stream != nil {
            guard let event = await frames.next() else { throw Failure.stream }
            frame = event
          } else {
            let image = try await SCScreenshotManager.captureImage(
              contentFilter: filter, configuration: cfg)
            frame = Frame(image: image, received: now())
          }
          if frame.received < start || (!validateAfter && (try? marker(frame.image)) != counter) {
            stale += 1
            if stale > 12 { throw Failure.noMarker }
            continue
          }
          let encodeAt = now()
          let size = try compress(frame.image)
          let end = now()
          if validateAfter && (try? marker(frame.image)) != counter {
            stale += 1
            if stale > 12 { throw Failure.noMarker }
            continue
          }
          samples.append(
            Trial(
              method: method, block: block, code: counter, stale: stale,
              received_ms: elapsed(frame.received, start), ready_ms: elapsed(end, start),
              jpeg_ms: elapsed(end, encodeAt), size: size))
          break
        }
        try await Task.sleep(nanoseconds: 35_000_000)
      }
      if let stream { try await stream.stopCapture() }
      sink.inbox.continuation.finish()
      FileHandle.standardError.write(Data("Block \(block) complete\n".utf8))
    }
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    print(String(decoding: try encoder.encode(samples), as: UTF8.self))
  }

  static func main() async {
    let watchdog = Task.detached {
      try await Task.sleep(nanoseconds: 60_000_000_000)
      FileHandle.standardError.write(Data("Timed out waiting for a numbered frame\n".utf8))
      exit(1)
    }
    defer { watchdog.cancel() }
    do { try await run() } catch {
      FileHandle.standardError.write(Data("Synthetic window capture failed: \(error)\n".utf8))
      exit(1)
    }
  }
}
