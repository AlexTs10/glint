// Compile with DriveCore/Wire.swift. Only display dimensions come from the host.
import CoreGraphics
import CoreText
import Darwin
import Foundation
import ImageIO
import UniformTypeIdentifiers

private func bitmap(_ width: Int, _ height: Int) -> CGContext {
    let format = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
    return CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                     bytesPerRow: width * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                     bitmapInfo: format)!
}

// Draw a file browser with text, icons, separators and a selection that moves one row.
private func desktop(_ width: Int, _ height: Int, _ selected: Int) -> CGImage {
    let canvas = bitmap(width, height)
    canvas.scaleBy(x: CGFloat(width) / 1470, y: CGFloat(height) / 956)
    func color(_ rgb: Int) -> CGColor {
        CGColor(red: CGFloat(rgb >> 16) / 255, green: CGFloat(rgb >> 8 & 255) / 255,
                blue: CGFloat(rgb & 255) / 255, alpha: 1)
    }
    func rect(_ x: Int, _ y: Int, _ w: Int, _ h: Int, _ rgb: Int) {
        canvas.setFillColor(color(rgb))
        canvas.fill(CGRect(x: x, y: y, width: w, height: h))
    }
    let font = CTFontCreateWithName("Helvetica" as CFString, 14, nil)
    func label(_ x: Int, _ y: Int, _ value: String) {
        let attrs = [kCTFontAttributeName: font, kCTForegroundColorAttributeName: color(0x263244)] as CFDictionary
        canvas.textPosition = CGPoint(x: x, y: y)
        CTLineDraw(CTLineCreateWithAttributedString(CFAttributedStringCreate(nil, value as CFString, attrs)), canvas)
    }
    rect(0, 0, 1470, 956, 0x375681)
    rect(0, 927, 1470, 29, 0xdde8f4)
    label(22, 935, "Files        Edit        View        Go        Window        Help")
    rect(52, 48, 1366, 845, 0xffffff)
    rect(52, 48, 210, 845, 0xe9eff5)
    rect(262, 837, 1156, 56, 0xf2f4f8)
    label(285, 860, "Design projects                 Name                                                Last edited")
    for (index, item) in ["Recent", "Workspace", "Downloads", "Projects", "Archive"].enumerated() {
        rect(78, 802 - 32 * index, 16, 13, 0x4583da)
        label(108, 803 - 32 * index, item)
    }
    for i in 0..<28 {
        let y = 810 - 27 * i
        rect(267, y, 1146, 27, i == selected ? 0xbadaff : (i.isMultiple(of: 2) ? 0xffffff : 0xf6f7fa))
        rect(282, y + 6, 15, 15, [0x249bbc, 0x51af72, 0xff956b][i % 3])
        label(310, y + 8, "Project \(i + 1)     Draft \(i % 9)     Quarterly planning notes")
        label(760, y + 8, "December \(28 - i), 2026     \(1 + i % 12) pm")
        label(1050, y + 8, "\(87 + i * 19) KB")
        label(1210, y + 8, "Text document")
    }
    return canvas.makeImage()!
}

// ScreenCaptureKit does the real resize internally. This measures a CPU stand-in.
private func resize(_ image: CGImage, width: Int, height: Int) -> CGImage {
    let canvas = bitmap(width, height)
    canvas.interpolationQuality = .medium
    canvas.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
    return canvas.makeImage()!
}

// Mirrors the synchronous ImageIO block in Display.capture() in DriveCore/Media.swift.
private func encode(_ image: CGImage) throws -> Data {
    let bytes = NSMutableData()
    guard let dest = CGImageDestinationCreateWithData(bytes, UTType.jpeg.identifier as CFString, 1, nil)
    else { throw DriveError.screen }
    CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: 0.78] as CFDictionary)
    guard CGImageDestinationFinalize(dest) else { throw DriveError.screen }
    return bytes as Data
}

private func now() -> UInt64 { DispatchTime.now().uptimeNanoseconds }
private func cpu() -> UInt64 { clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID) }

private struct Pipeline {
    var wire = Wire()
    var prior: (pixels: Data, jpeg: Data, observed: UInt64)?
    let memoize: Bool

    init(memoize: Bool) throws {
        self.memoize = memoize
        _ = try wire.receive(Data(#"{"type":"ready","protocol":"neo-drive/1","epoch":0}"#.utf8))
    }

    // Every synthetic frame has identical dimensions, pixel layout, color space and metadata.
    mutating func process(_ image: CGImage) throws -> (packet: Data, hit: Bool, stages: [UInt64]) {
        let cpuStart = cpu()
        let start = now()
        let pixels = memoize ? (image.dataProvider!.data! as Data) : nil
        let hit = memoize && prior?.observed == wire.observed && prior?.pixels == pixels
        let checked = now()
        let jpeg = hit ? prior!.jpeg : try encode(image)
        if let pixels, !hit { prior = (pixels, jpeg, wire.observed) }
        let encoded = now()
        let packet = try wire.screen(jpeg)
        let end = now()
        return (packet, hit, [checked - start, encoded - checked, end - encoded, end - start, cpu() - cpuStart])
    }

    mutating func acknowledge(frame: Int) throws {
        _ = try wire.receive(Data(#"{"type":"working","epoch":0,"frame":\#(frame)}"#.utf8))
        let action = try wire.receive(Data(#"{"type":"action","epoch":0,"id":1,"frame":\#(frame),"action":{"action":"observe"}}"#.utf8))
        _ = try wire.acknowledge(action, status: "observed")
    }
}

private struct Samples {
    var times: [String: [UInt64]] = [:]
    var packetSizes = Set<Int>()

    mutating func record(_ path: String, _ stages: [UInt64]) {
        for (stage, duration) in zip(["pixel_check", "jpeg_or_reuse", "wire", "total", "cpu_total"], stages) {
            if stage == "pixel_check" && path == "baseline" { continue }
            times["\(path)_\(stage)", default: []].append(duration)
        }
    }

    var report: [String: Any] {
        let timings = times.mapValues { samples -> [String: Any] in
            let sorted = samples.sorted()
            func ms(_ p: Double) -> Double {
                Double(sorted[Int(ceil(p * Double(sorted.count))) - 1]) / 1e6
            }
            let mean = Double(sorted.reduce(0, +)) / Double(sorted.count) / 1e6
            return ["n": sorted.count, "mean_ms": mean, "p50_ms": ms(0.5), "p95_ms": ms(0.95), "maximum_ms": ms(1)]
        }
        return ["timings": timings, "packet_bytes": packetSizes.sorted()]
    }
}

@main
enum FrameProbe {
    static func main() throws {
        let id = CGMainDisplayID()
        guard let mode = CGDisplayCopyDisplayMode(id) else { throw DriveError.screen }
        let bounds = CGDisplayBounds(id)
        let ratio = min(1, 1280 / max(bounds.width, bounds.height))
        let width = Int((bounds.width * ratio).rounded())
        let height = Int((bounds.height * ratio).rounded())
        let frames = [19, 20].map { desktop(mode.pixelWidth, mode.pixelHeight, $0) }
        var baseline = try Pipeline(memoize: false)
        var cached = try Pipeline(memoize: true)
        var samples = [Samples(), Samples()]
        let warmup = 16, measured = 400
        for i in 0..<(warmup + measured) {
            try autoreleasepool {
                let cpuStart = cpu()
                let start = now()
                let image = resize(frames[(i / 2) % 2], width: width, height: height)
                let elapsed = now() - start
                let cpuElapsed = cpu() - cpuStart
                // Reverse order every four frames, balancing both variants and both paths.
                let first = (i / 4).isMultiple(of: 2)
                let a = first ? try baseline.process(image) : try cached.process(image)
                let b = first ? try cached.process(image) : try baseline.process(image)
                let (base, candidate) = first ? (a, b) : (b, a)
                let repeated = i % 2 == 1
                precondition(base.packet == candidate.packet && candidate.hit == repeated)
                precondition(base.packet.first == (repeated ? 82 : 70))
                if repeated { precondition(base.packet.count == 17) }
                if i < warmup { return }
                let index = i % 2
                samples[index].packetSizes.insert(base.packet.count)
                samples[index].times["resize_proxy", default: []].append(elapsed)
                samples[index].times["cpu_resize_proxy", default: []].append(cpuElapsed)
                samples[index].record("baseline", base.stages)
                samples[index].record("cached", candidate.stages)
            }
        }
        // An identical frame after an action must still carry a full JPEG.
        try baseline.acknowledge(frame: warmup + measured)
        try cached.acknowledge(frame: warmup + measured)
        let image = resize(frames[((warmup + measured - 1) / 2) % 2], width: width, height: height)
        let a = try baseline.process(image), b = try cached.process(image)
        precondition(!b.hit && a.packet == b.packet && a.packet.first == 70)
        let report: [String: Any] = [
            "logical_points": [Int(bounds.width), Int(bounds.height)],
            "source_pixels": [mode.pixelWidth, mode.pixelHeight], "target_pixels": [width, height],
            "jpeg_quality": 0.78, "warmup_frames": warmup, "matched_measured_packets": measured,
            "full_frame_after_ack": true, "changed": samples[0].report, "unchanged": samples[1].report,
        ]
        let data = try JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
        print(String(decoding: data, as: UTF8.self))
    }
}
