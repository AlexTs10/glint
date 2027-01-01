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
}

public struct SpeechResult: Sendable {
    public let first: UInt64
    public let last: UInt64
    public let scores: [Float]
    public var intent: SpeechIntent {
        SpeechIntent.allCases[scores.indices.max(by: { scores[$0] < scores[$1] })!]
    }

    /// Even a high-scoring resume can be a cancellation. Only the desktop
    /// model knows whether there is an unfinished task and what changed.
    public var decision: SpeechRoute {
        switch intent {
        case .fragment: return .fragment
        case .stop where scores[0] >= 0.60: return .stop
        case .pause where scores[1] >= 0.90: return .pause
        case .aside where scores[3] >= 0.90: return .aside
        case .request where scores[4] >= 0.90: return .request
        default: return .context
        }
    }

    public init(candidate: SpeechCandidate, scores: [Float]) throws {
        guard scores.count == SpeechIntent.allCases.count, scores.allSatisfy({ (0...1).contains($0) }),
            abs(scores.reduce(0, +) - 1) < 0.001
        else { throw DriveError.audio }
        first = candidate.first
        last = candidate.last
        self.scores = scores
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
    private var packet: UInt64 = 0
    private var buffer: [Float] = []
    private var pending: UInt64?
    private var tentative: SpeechResult?
    private var discarding = false
    public private(set) var first: UInt64?
    public init() {}

    public mutating func receive(_ samples: [Float], scores: [Float]) throws -> SpeechEdge {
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
            if buffer.count > 60 * 16_000 {
                clear()
                discarding = true
                return .discard(first: opened, last: packet)
            }
            if scores[1] >= 0.7 {
                pending = nil
                tentative = nil
            }
            if let result = tentative, packet >= result.last + 3 {
                clear()
                return .reviewed(result)
            }
            if pending == nil && scores[2] >= 0.72 {
                pending = packet
                return .consider(SpeechCandidate(first: opened, last: packet, samples: buffer))
            }
        } else if scores[1] >= 0.995 {
            first = packet
            return .began(packet)
        } else if buffer.count > Self.lookbackPackets * 640 {
            buffer.removeFirst(640)
        }
        return .none
    }

    public mutating func accept(_ result: SpeechResult) -> Bool {
        guard first == result.first, pending == result.last, result.intent != .fragment else { return false }
        // On uncertain boundaries let the next 120 ms of audio overlap
        // scoring. If speech resumes, keep the full recording in one turn.
        if result.decision == .context && packet < result.last + 3 {
            tentative = result
            return false
        }
        clear()
        return true
    }

    private mutating func clear() {
        first = nil
        pending = nil
        tentative = nil
        buffer.removeAll(keepingCapacity: false)
    }
}

#if NEO_LOCAL_DECISION
import DecisionRuntime

/// Separate immutable ORT sessions run the fast clock and the slower intent scorer.
/// Each microphone stream owns its recurrent state. Only the scorer runs off the main thread.
public final class SpeechModels: @unchecked Sendable {
    private let engine: OpaquePointer

    public init(directory: URL) throws {
        let clock = directory.appendingPathComponent("timing.onnx").path
        let encoder = directory.appendingPathComponent("encoder_model_int8.onnx").path
        let intent = directory.appendingPathComponent("intent.onnx").path
        guard let engine = decisionCreate(clock, encoder, intent) else { throw DriveError.speechModel }
        self.engine = engine
    }

    deinit { decisionDestroy(engine) }

    public func evaluate(_ candidate: SpeechCandidate) throws -> SpeechResult {
        var scores = [Float](repeating: 0, count: SpeechIntent.allCases.count)
        guard decisionIntent(engine, candidate.samples, candidate.samples.count, &scores) == 1
        else { throw DriveError.speechModel }
        return try SpeechResult(candidate: candidate, scores: scores)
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
        return try stream.receive(samples, scores: scores)
    }
}

/// Bound the expensive encoder to one evaluation. Superseded jobs waiting
/// behind it exit before running inference. Packet ingestion never waits.
public actor SpeechScorer {
    public init() {}
    public func score(_ candidate: SpeechCandidate, using models: SpeechModels) throws -> SpeechResult {
        try Task.checkCancellation()
        return try models.evaluate(candidate)
    }
}
#endif
