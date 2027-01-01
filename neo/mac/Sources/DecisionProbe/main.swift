import DriveCore
// Same Swift model, turn boundaries and wire messages as Drive. There is no
// microphone, window, network connection or path to an input executor here.
import Foundation

func read(_ count: Int) throws -> Data {
    var data = Data()
    while data.count < count {
        guard let chunk = try FileHandle.standardInput.read(upToCount: count - data.count),
            !chunk.isEmpty
        else { break }
        data.append(chunk)
    }
    return data
}

func now() -> UInt64 { DispatchTime.now().uptimeNanoseconds }
let start = now()
let models = try SpeechModels(directory: URL(fileURLWithPath: CommandLine.arguments[1]))
let initMicros = (now() - start) / 1000

// Use a virtual 40 ms capture clock, but charge the measured time of each
// inference. A slow classification can finish after the next speech packet.
struct Probe {
    var state = [Float](repeating: 0, count: 48)
    var stream = SpeechStream()
    var link = DecisionLink()
    var events = [[String: Any]]()
    var timing = [UInt64]()
    var pending: SpeechResult?
    var available: UInt64 = 0

    mutating func complete(by deadline: UInt64) throws {
        guard let result = pending, available <= deadline else { return }
        pending = nil
        guard stream.accept(result) else { return }
        try commit(result, at: available)
    }

    mutating func commit(_ result: SpeechResult, at time: UInt64) throws {
        let message = try link.finish(result.decision, first: result.first, last: result.last)
        events[events.count - 1]["accepted"] = true
        events[events.count - 1]["at_ns"] = time
        events[events.count - 1]["wire"] = message
        events[events.count - 1]["permitted"] = link.permits(result.first)
    }

    mutating func process(_ audio: Data) throws -> Data {
        for offset in stride(from: 0, to: audio.count, by: 1280) {
            let time = UInt64(offset / 1280 + 1) * 40_000_000
            try complete(by: time)
            let packet = audio.subdata(in: offset..<offset + 1280)
            let t = now()
            let event = try models.advance(packet, state: &state, stream: &stream)
            let cost = now() - t
            timing.append(cost)
            switch event {
            case .began(let first):
                events.append([
                    "event": "begin", "packet": first, "wire": try link.begin(first),
                    "at_ns": time + cost,
                ])
            case .consider(let candidate):
                let start = now()
                let result = try models.evaluate(candidate)
                let ns = now() - start
                available = max(available, time + cost) + ns
                pending = result
                events.append([
                    "event": result.intent.rawValue, "decision": result.decision.rawValue,
                    "packet": result.last, "first": result.first, "scores": result.scores,
                    "start_sample": Int(result.last) * 640 - candidate.samples.count,
                    "ns": ns, "at_ns": available, "accepted": false,
                ])
            case .reviewed(let result):
                try commit(result, at: time + cost)
            case .discard(let first, let last):
                pending = nil
                events.append([
                    "event": "discard", "packet": last, "first": first, "at_ns": time + cost,
                    "wire": try link.finish(.pause, first: first, last: last),
                ])
            case .none: break
            }
        }
        try complete(by: UInt64.max)
        let out: [String: Any] = ["events": events, "packet_ns": timing, "startup_us": initMicros]
        var data = try JSONSerialization.data(withJSONObject: out)
        data.append(10)
        return data
    }
}

while true {
    let len = try read(4)
    if len.isEmpty { break }
    guard len.count == 4 else { throw DriveError.audio }
    let count = len.withUnsafeBytes { Int(UInt32(littleEndian: $0.loadUnaligned(as: UInt32.self))) }
    guard count > 0, count <= 16_000 * 2 * 180, count % 1280 == 0 else { throw DriveError.audio }
    let audio = try read(count)
    guard audio.count == count else { throw DriveError.audio }
    var probe = Probe()
    try FileHandle.standardOutput.write(contentsOf: probe.process(audio))
}
