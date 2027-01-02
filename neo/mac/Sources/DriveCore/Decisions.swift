import Foundation

/// Intent classes come from audio. The only possible desktop input still comes from Neo.
public enum SpeechIntent: String, CaseIterable, Sendable {
    case stop, pause, resume, aside, request, fragment
}

/// A contextual turn lets Neo interpret speech. It cannot authorize input.
public enum SpeechRoute: String, Sendable {
    case stop, pause, aside, request, context, fragment
}

public struct SpeechCandidate: Sendable {
    public let first: UInt64
    public let last: UInt64
    public let samples: [Float]
    let offset: Int
    public var sampleCount: Int { offset + samples.count }
    var checkEnding: Bool { sampleCount > SpeechWindow.short }

    init(first: UInt64, last: UInt64, samples: [Float], offset: Int = 0) {
        self.first = first
        self.last = last
        self.samples = samples
        self.offset = offset
    }
}

// Moonshine's three convolutions use an 895-sample receptive field and a
// 384-sample stride. Window boundaries must land on both packet and frame edges.
enum SpeechWindow {
    static let packet = 640
    static let stride = 384
    static let width = 288
    static let short = 168 * packet       // 6.72 s, including onset history.
    static let step = 240 * packet        // Advance 9.6 s at a time.
    static let margin = 90 * packet       // 3.6 s of context on each side.
    static let overlap = 2 * margin
    static let size = step + overlap
    static let recentSamples = 120 * packet  // 4.8 s, within the retained overlap.

    static func frames(_ samples: Int) -> Int {
        samples < 895 ? 0 : 1 + (samples - 895) / stride
    }
}

public struct SpeechResult: Sendable {
    public let first: UInt64
    public let last: UInt64
    public let scores: [Float]
    public let endingScores: [Float]  // Cancellation, other speech, request.
    public let independentEnding: Bool

    private static func label(_ scores: [Float]) -> SpeechIntent {
        SpeechIntent.allCases[scores.indices.max(by: { scores[$0] < scores[$1] })!]
    }
    public var intent: SpeechIntent { Self.label(scores) }

    /// The ending can stop a request or defer it. It cannot grant an action.
    /// Resuming a previous task still requires its context.
    public var decision: SpeechRoute {
        let cancelled = endingScores[0] >= 0.90
        switch intent {
        case .fragment: return .fragment
        case .stop where scores[0] >= 0.60 || cancelled:
            return endingScores[2] >= 0.50 ? .context : .stop
        case .pause where scores[1] >= 0.90: return .pause
        case .aside where scores[3] >= 0.90: return .aside
        case .request:
            if cancelled { return .stop }
            guard scores[4] >= 0.90, endingScores[0] < 0.10, endingScores[2] >= 0.60 else { return .context }
            return .request
        default: return .context
        }
    }

    init(candidate: SpeechCandidate, scores: [Float], endingScores: [Float]) throws {
        try Self.validate(scores, count: SpeechIntent.allCases.count)
        try Self.validate(endingScores, count: 3)
        self.endingScores = endingScores
        independentEnding = candidate.checkEnding
        first = candidate.first
        last = candidate.last
        self.scores = scores
    }

    private static func validate(_ scores: [Float], count: Int) throws {
        guard scores.count == count, scores.allSatisfy({ (0...1).contains($0) }),
            abs(scores.reduce(0, +) - 1) < 0.001
        else { throw DriveError.audio }
    }
}

/// Cancels cross the network in both directions. The original microphone
/// packet identifies the only turn that may still post an event on this Mac.
public struct DecisionLink {
    public private(set) var enabled = false
    private var current: UInt64 = 0
    private enum Phase { case held, open, checking, allowed }
    private var phase = Phase.held

    public init() {}

    public mutating func negotiate(_ ready: Event) throws -> String {
        guard !enabled, ready.type == "ready", ready.local_decisions == 1, ready.contextual_turns == 1
        else { throw DriveError.speechProtocol }
        enabled = true
        return #"{"type":"local","version":2}"#
    }

    public mutating func begin(_ packet: UInt64) throws -> String {
        guard phase != .open, current < packet else { throw DriveError.protocolError }
        current = packet
        phase = .open
        return #"{"type":"begin","first":\#(packet)}"#
    }

    public mutating func finish(_ decision: SpeechRoute, first: UInt64, last: UInt64) throws -> String {
        guard phase == .open, first == current, last >= first, decision != .fragment
        else { throw DriveError.protocolError }
        phase = decision == .request ? .allowed : decision == .context ? .checking : .held
        return #"{"type":"turn","first":\#(first),"last":\#(last),"intent":"\#(decision.rawValue)"}"#
    }

    public func permits(_ turn: UInt64?) -> Bool {
        phase == .allowed && turn == current
    }

    public mutating func accepts(_ event: Event) throws -> Bool {
        guard enabled else { return true }
        switch event.type {
        case "working", "action", "reply", "done", "rejected", "resolved":
            guard let turn = event.turn else { throw DriveError.protocolError }
            guard turn == current else { return false }
            if event.type == "resolved" {
                guard phase == .checking, let intent = event.intent, let proceed = event.resume,
                    ["stop", "pause", "aside", "request", "resume"].contains(intent),
                    proceed == (intent == "request" || intent == "resume")
                else { throw DriveError.protocolError }
                phase = proceed ? .allowed : .held
                return true
            }
            if phase == .checking {
                if event.type == "working" { return true }
                guard event.type == "rejected" else { throw DriveError.protocolError }
                phase = .held
                return true
            }
            guard permits(turn) else { return false }
            if event.type == "done" || event.type == "rejected" ||
                (event.type == "reply" && event.resume != true) { phase = .held }
            return true
        default: return true
        }
    }
}

public enum SpeechEdge {
    case none
    case began(UInt64)
    case encode(SpeechCandidate)
    case consider(SpeechCandidate)
    case reviewed(SpeechResult)
    case discard(first: UInt64, last: UInt64)
}

/// Only the microphone path can open a turn. Inference finishing late must match
/// the exact candidate, including its end. Never flush a clipped or overlong command.
public struct SpeechStream {
    // Keep the first syllable while the clock gathers evidence that a sound is speech.
    // This is history already on the Mac. It adds no wait to a cancellation.
    private static let lookbackPackets = 10
    private static let confidence: Float = 0.995
    private var packet: UInt64 = 0
    private var buffer: [Float] = []
    private var offset = 0
    private var pending: UInt64?
    private var tentative: SpeechResult?
    private var speechProbability: Float = 0
    private var boundaryEvidence: Float = 0
    private var continuing = false
    private var discarding = false
    public private(set) var first: UInt64?
    public init() {}

    // Measure the pause on the capture clock, independently of inference speed.
    // Only a short request with a confident follow-up packet can leave early.
    private func settled(_ result: SpeechResult) -> Bool {
        guard !continuing else { return false }
        // The onset already stopped input. Wait out a possible correction
        // before forgetting the task, even if the first clause sounded final.
        if result.independentEnding { return packet >= result.last + 5 }
        if packet >= result.last + 3 { return true }
        return result.decision == .request && packet > result.last && 1 - speechProbability >= Self.confidence
    }

    public mutating func receive(
        _ samples: [Float], scores: [Float], evidence: (boundary: Float, current: Float)? = nil
    ) throws -> SpeechEdge {
        guard samples.count == 640, scores.count == 3, scores.allSatisfy({ (0...1).contains($0) }),
            abs(scores.reduce(0, +) - 1) < 0.001
        else { throw DriveError.audio }
        packet += 1
        if discarding {
            discarding = scores[0] < 0.7
            return .none
        }
        buffer.append(contentsOf: samples)
        if let opened = first {
            if offset + buffer.count > 60 * 16_000 {
                clear()
                discarding = true
                return .discard(first: opened, last: packet)
            }
            speechProbability = scores[1]
            if speechProbability >= 0.7 {
                pending = nil
                tentative = nil
            }
            // A quiet first consonant can arrive before the clock confidently
            // recognizes speech. Keep this end tentative while the model hears it.
            continuing = false
            if pending != nil, let evidence {
                let score = boundaryEvidence + evidence.current
                guard score.isFinite else { throw DriveError.audio }
                continuing = score >= 0
            }
            if let result = tentative, settled(result) {
                clear()
                return .reviewed(result)
            }
            if pending == nil && scores[2] >= 0.72 {
                boundaryEvidence = evidence?.boundary ?? 0
                pending = packet
                return .consider(SpeechCandidate(first: opened, last: packet, samples: buffer, offset: offset))
            }
            // An end exactly on a window boundary takes precedence. If the
            // user keeps speaking, process that same window on the next packet.
            let size = SpeechWindow.size
            if buffer.count >= size {
                let extra = (buffer.count - size) / SpeechWindow.packet
                let block = SpeechCandidate(
                    first: opened, last: packet - UInt64(extra), samples: Array(buffer.prefix(size)), offset: offset)
                offset += size - SpeechWindow.overlap
                buffer = Array(buffer.suffix(from: size - SpeechWindow.overlap))
                return .encode(block)
            }
        } else if scores[1] >= Self.confidence {
            first = packet
            return .began(packet)
        } else if buffer.count > Self.lookbackPackets * 640 {
            buffer.removeFirst(640)
        }
        return .none
    }

    public mutating func accept(_ result: SpeechResult) -> Bool {
        guard first == result.first, pending == result.last, result.intent != .fragment else { return false }
        if !settled(result) {
            tentative = result
            return false
        }
        clear()
        return true
    }

    private mutating func clear() {
        first = nil
        offset = 0
        pending = nil
        tentative = nil
        boundaryEvidence = 0
        continuing = false
        buffer.removeAll(keepingCapacity: false)
    }
}

#if NEO_LOCAL_DECISION
import DecisionRuntime

/// Logistic regression on two states of the existing speech clock. Store the
/// first dot product with the candidate so no audio or state window is copied.
struct ContinuationModel: Decodable, Sendable {
    let boundary: [Float]
    let current: [Float]
    let intercept: Float
    let threshold: Float

    static func load(_ file: URL) throws -> Self {
        guard let data = try? Data(contentsOf: file),
              let model = try? JSONDecoder().decode(Self.self, from: data),
              model.boundary.count == 48, model.current.count == 48
        else { throw DriveError.speechModel }
        return model
    }

    func project(_ state: [Float]) throws -> (boundary: Float, current: Float) {
        guard state.count == 48, boundary.count == state.count, current.count == state.count
        else { throw DriveError.audio }
        var anchor: Float = 0
        var now = intercept - threshold
        for i in state.indices {
            anchor += state[i] * boundary[i]
            now += state[i] * current[i]
        }
        guard anchor.isFinite, now.isFinite else { throw DriveError.audio }
        return (anchor, now)
    }
}

/// Immutable, turn-specific features. A prefix can never produce a wire event.
public struct SpeechPrefix: Sendable {
    let first: UInt64
    let features: [Float]
}

/// Separate immutable ORT sessions run the fast clock and the slower intent scorer.
/// Each microphone stream owns its recurrent state. Only the scorer runs off the main thread.
public final class SpeechModels: @unchecked Sendable {
    private let engine: OpaquePointer
    private let continuation: ContinuationModel

    public init(directory: URL) throws {
        continuation = try ContinuationModel.load(directory.appendingPathComponent("continuation.json"))
        let clock = directory.appendingPathComponent("timing.onnx").path
        let encoder = directory.appendingPathComponent("encoder_model_int8.onnx").path
        let intent = directory.appendingPathComponent("intent.onnx").path
        let ending = directory.appendingPathComponent("ending.onnx").path
        guard let engine = decisionCreate(clock, encoder, intent, ending) else { throw DriveError.speechModel }
        self.engine = engine
    }

    deinit { decisionDestroy(engine) }

    private func encode(_ samples: ArraySlice<Float>) throws -> [Float] {
        let frames = SpeechWindow.frames(samples.count)
        guard frames > 0 else { throw DriveError.speechModel }
        var block = [Float](repeating: 0, count: frames * SpeechWindow.width)
        let success = samples.withUnsafeBufferPointer {
            decisionEncode(engine, $0.baseAddress, $0.count, &block, frames)
        }
        guard success == 1 else { throw DriveError.speechModel }
        return block
    }

    // At a join, keep only the middle of the overlap. Both neighbors get
    // acoustic context, and the attention head sees each feature position once.
    private func features(
        _ candidate: SpeechCandidate, after prefix: SpeechPrefix?, final: Bool
    ) throws -> [Float] {
        let width = SpeechWindow.width
        let frames = SpeechWindow.frames(candidate.samples.count)
        let skip = candidate.offset == 0 ? 0 : SpeechWindow.margin / SpeechWindow.stride
        let previous = candidate.offset / SpeechWindow.stride + skip
        guard frames > skip, candidate.offset % SpeechWindow.stride == 0,
            prefix?.first == (previous == 0 ? nil : candidate.first),
            (prefix?.features.count ?? 0) == previous * width
        else { throw DriveError.speechModel }
        let block = try encode(candidate.samples[...])
        if final && prefix == nil { return block }
        let end = final ? frames : (candidate.samples.count - SpeechWindow.margin) / SpeechWindow.stride
        guard end > skip, end <= frames else { throw DriveError.speechModel }
        var joined = prefix?.features ?? []
        joined.append(contentsOf: block[(skip * width)..<(end * width)])
        return joined
    }

    public func encode(_ segment: SpeechCandidate, after prefix: SpeechPrefix?) throws -> SpeechPrefix {
        guard segment.samples.count == SpeechWindow.size else { throw DriveError.speechModel }
        return SpeechPrefix(first: segment.first, features: try features(segment, after: prefix, final: false))
    }

    private func classify(_ features: [Float], ending: Bool) throws -> [Float] {
        var scores = [Float](repeating: 0, count: ending ? 3 : SpeechIntent.allCases.count)
        let success = features.withUnsafeBufferPointer {
            let frames = $0.count / SpeechWindow.width
            return ending ? decisionEnding(engine, $0.baseAddress, frames, &scores)
                          : decisionIntent(engine, $0.baseAddress, frames, &scores)
        }
        guard success == 1 else { throw DriveError.speechModel }
        return scores
    }

    public func evaluate(_ candidate: SpeechCandidate, after prefix: SpeechPrefix? = nil) throws -> SpeechResult {
        let all = try features(candidate, after: prefix, final: true)
        guard all.count == SpeechWindow.frames(candidate.sampleCount) * SpeechWindow.width
        else { throw DriveError.speechModel }
        // Share the full encoding on short commands. On long commands, avoid
        // contamination from earlier clauses by encoding the ending separately.
        let ending = candidate.checkEnding ? try encode(candidate.samples.suffix(SpeechWindow.recentSamples)) : all
        return try SpeechResult(
            candidate: candidate, scores: classify(all, ending: false), endingScores: classify(ending, ending: true))
    }

    public func advance(_ packet: Data, state: inout [Float], stream: inout SpeechStream) throws -> SpeechEdge {
        guard packet.count == 1280, state.count == 48 else { throw DriveError.audio }
        var scores = [Float](repeating: 0, count: 3)
        let samples = packet.withUnsafeBytes { bytes in
            stride(from: 0, to: 1280, by: 2).map { offset in
                Float(Int16(littleEndian: bytes.loadUnaligned(fromByteOffset: offset, as: Int16.self))) / 32768
            }
        }
        guard decisionPacket(engine, samples, &state, &scores) == 1 else { throw DriveError.speechModel }
        return try stream.receive(samples, scores: scores, evidence: continuation.project(state))
    }
}

/// Bound the expensive encoder to one evaluation. Superseded jobs waiting
/// behind it exit before running inference. Packet ingestion never waits.
private actor SpeechScorer {
    func encode(
        _ segment: SpeechCandidate, after prefix: SpeechPrefix?, using models: SpeechModels
    ) throws -> SpeechPrefix {
        try Task.checkCancellation()
        return try models.encode(segment, after: prefix)
    }

    func score(
        _ candidate: SpeechCandidate, after prefix: SpeechPrefix?, using models: SpeechModels
    ) throws -> SpeechResult {
        try Task.checkCancellation()
        return try models.evaluate(candidate, after: prefix)
    }
}

/// The app and real-time offline probe use this same asynchronous path.
/// Only the current turn can finish. Partial encodings stay private.
@MainActor
public final class SpeechListener {
    public enum Event {
        case began(UInt64)
        case finished(SpeechResult)
        case discarded(first: UInt64, last: UInt64)
    }

    private let models: SpeechModels
    private let emit: (Event) throws -> Void
    private let fail: (Error) -> Void
    private let scorer = SpeechScorer()
    private var stream = SpeechStream()
    private var state = [Float](repeating: 0, count: 48)
    private var prefix: Task<SpeechPrefix, Error>?
    private var scoring: Task<Void, Never>?
    private var stopped = false

    public init(models: SpeechModels, emit: @escaping (Event) throws -> Void, fail: @escaping (Error) -> Void) {
        self.models = models
        self.emit = emit
        self.fail = fail
    }

    public func stop() {
        stopped = true
        scoring?.cancel()
        scoring = nil
        clearPrefix()
        stream = SpeechStream()
    }

    private func clearPrefix() {
        prefix?.cancel()
        prefix = nil
    }

    private func finish(_ result: SpeechResult) throws {
        clearPrefix()
        try emit(.finished(result))
    }

    public func receive(_ packet: Data) throws {
        guard !stopped else { return }
        switch try models.advance(packet, state: &state, stream: &stream) {
        case .began(let first):
            try emit(.began(first))
        case .encode(let segment):
            // Only the next model job awaits the immutable prefix. Packet
            // ingestion never waits for the encoder or a previous turn.
            prefix = Task { [scorer, prefix, models] in
                try await scorer.encode(segment, after: prefix?.value, using: models)
            }
        case .consider(let candidate):
            scoring?.cancel()
            scoring = Task { [weak self, scorer, prefix, models] in
                do {
                    let result = try await scorer.score(candidate, after: prefix?.value, using: models)
                    guard let self, !stopped, !Task.isCancelled, stream.accept(result) else { return }
                    try finish(result)
                } catch {
                    if !Task.isCancelled { self?.fail(error) }
                }
            }
        case .reviewed(let result):
            try finish(result)
        case .discard(let first, let last):
            scoring?.cancel()
            clearPrefix()
            try emit(.discarded(first: first, last: last))
        case .none: break
        }
    }
}
#endif
