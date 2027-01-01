import Foundation
import CoreGraphics

public enum DriveError: String, LocalizedError {
    case protocolError = "Unexpected server message. Drive stopped."
    case busy = "The audio connection fell behind. Drive stopped."
    case invalidAction = "Neo returned an unsupported action."
    case changed = "Display geometry changed. Restart Drive."
    case screen = "Couldn’t capture the main display."
    case audio = "Couldn’t read the microphone."
    case speechModel = "Couldn’t run the local speech model. Drive stopped."
    case speechProtocol = "This server doesn’t support local speech decisions."
    case microphonePermission = "Microphone access is missing. Choose Check Permissions in the Neo menu."
    case screenPermission = "Screen Recording access is missing. Choose Check Permissions in the Neo menu."
    case permissions = "Accessibility access is missing. Choose Check Permissions in the Neo menu."
    case offline = "Couldn’t connect to Neo. Check the Modal profile."
    case disconnected = "Disconnected. Press ⌥ Space to start again."
    public var errorDescription: String? { rawValue }
}

public struct Action: Decodable, Equatable {
    public let action: String
    public let keys: [String]?
    public let text: String?
    public let coordinate: [Int]?
    public let pixels: Int?
    public let time: Double?

    public func point(in bounds: CGRect) throws -> CGPoint? {
        guard let xy = coordinate else { return nil }
        guard xy.count == 2, xy.allSatisfy({ (0...1000).contains($0) }),
              bounds.width > 0, bounds.height > 0 else { throw DriveError.invalidAction }
        return CGPoint(x: bounds.minX + CGFloat(xy[0]) * (bounds.width - 1) / 1000,
                       y: bounds.minY + CGFloat(xy[1]) * (bounds.height - 1) / 1000)
    }
}

public struct Event: Decodable {
    public let type: String
    public let epoch: UInt64
    public let id: UInt64?
    public let frame: UInt64?
    public let action: Action?
    public let text: String?
    public let label: String?
    public let resume: Bool?
    public let local_decisions: Int?
    public let contextual_turns: Int?
    public let intent: String?
    public let turn: UInt64?
    public let `protocol`: String?
}

public struct Wire {
    public static let version = "neo-drive/1"
    public static let limit = 2 * 1024 * 1024 - 1
    public init() {}
    public private(set) var ready = false
    public private(set) var epoch: UInt64 = 0
    public private(set) var pending: UInt64?
    public private(set) var observed: UInt64 = 0
    private var audioIndex: UInt64 = 0
    private var frameIndex: UInt64 = 0
    private var previousJPEG: Data?
    private var lastAction: UInt64 = 0
    private var working: UInt64?

    private static func header(_ tag: UInt8, _ index: UInt64) -> Data {
        var data = Data([tag])
        withUnsafeBytes(of: index.bigEndian) { data.append(contentsOf: $0) }
        return data
    }

    public mutating func audio(_ pcm: Data) throws -> Data {
        guard ready, pcm.count > 0, pcm.count <= 7680, pcm.count.isMultiple(of: 2)
        else { throw DriveError.audio }
        audioIndex += 1
        return Self.header(65, audioIndex) + pcm
    }

    public mutating func screen(_ jpeg: Data) throws -> Data {
        guard ready, jpeg.starts(with: [0xff, 0xd8]), jpeg.count + 17 <= Self.limit
        else { throw DriveError.screen }
        frameIndex += 1
        // Repeat only an exact byte-for-byte match. A new action always requires a full image.
        let identical = previousJPEG == jpeg
        var data = Self.header(identical ? 82 : 70, frameIndex)
        withUnsafeBytes(of: observed.bigEndian) { data.append(contentsOf: $0) }
        if !identical {
            data.append(jpeg)
            previousJPEG = jpeg
        }
        return data
    }

    public mutating func receive(_ data: Data) throws -> Event {
        let event = try JSONDecoder().decode(Event.self, from: data)
        if !ready {
            guard event.type == "ready", event.protocol == Self.version, event.epoch == 0
            else { throw DriveError.protocolError }
            ready = true
            return event
        }
        if event.type == "cancel" {
            guard event.epoch == epoch + 1 else { throw DriveError.protocolError }
            epoch = event.epoch
            pending = nil
            working = nil
            return event
        }
        guard event.epoch == epoch else { throw DriveError.protocolError }
        switch event.type {
        case "working":
            guard let frame = event.frame, frame > 0, frame <= frameIndex, pending == nil, working == nil
            else { throw DriveError.protocolError }
            working = frame
        case "action":
            guard let id = event.id, id == lastAction + 1, event.action != nil, pending == nil,
                  working != nil, event.frame == working else { throw DriveError.protocolError }
            pending = id
            lastAction = id
        case "signal":
            guard let label = event.label, ["hold", "background", "end", "interrupt"].contains(label)
            else { throw DriveError.protocolError }
        case "reply", "done", "rejected", "resolved":
            guard working != nil, pending == nil else { throw DriveError.protocolError }
            working = nil
        default:
            throw DriveError.protocolError
        }
        return event
    }

    public mutating func acknowledge(_ event: Event, status: String) throws -> String {
        guard event.epoch == epoch, let id = event.id, id == pending, let frame = event.frame,
              working == frame, ["posted", "observed", "failed"].contains(status)
        else { throw DriveError.protocolError }
        pending = nil
        working = nil
        observed = id
        previousJPEG = nil
        let result: [String: Any] = ["type": "result", "id": id, "frame": frame, "epoch": epoch, "status": status]
        return String(decoding: try JSONSerialization.data(withJSONObject: result), as: UTF8.self)
    }
}
