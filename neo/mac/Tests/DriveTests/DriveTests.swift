import XCTest
import AVFoundation
@testable import DriveCore

final class DriveTests: XCTestCase {
    let bounds = CGRect(x: -120, y: 30, width: 1440, height: 900)
    let ready = Data(#"{"type":"ready","protocol":"neo-drive/1","epoch":0}"#.utf8)
    let working = Data(#"{"type":"working","epoch":0,"frame":1}"#.utf8)
    let command = Data(#"{"type":"action","epoch":0,"frame":1,"id":1,"action":{"action":"screenshot"}}"#.utf8)
    let jpeg = Data([255, 216, 255, 217])

    func testAudioIncludesSilenceAndFramesFollowAcknowledgements() throws {
        var wire = Wire()
        XCTAssertThrowsError(try wire.audio(Data([0,0])))
        _ = try wire.receive(ready)
        let samples = Data(repeating: 0, count: 1280)
        let audio = try wire.audio(samples)
        XCTAssertEqual(audio.prefix(9), Data([65,0,0,0,0,0,0,0,1]))
        XCTAssertEqual(audio.dropFirst(9), samples)
        XCTAssertThrowsError(try wire.audio(Data([1])))
        XCTAssertEqual(try wire.screen(jpeg).prefix(17), Data([70,0,0,0,0,0,0,0,1,0,0,0,0,0,0,0,0]))
        _ = try wire.receive(working)
        let action = try wire.receive(command)
        XCTAssertThrowsError(try wire.receive(command))
        _ = try wire.acknowledge(action, status: "observed")
        XCTAssertThrowsError(try wire.acknowledge(action, status: "posted"))
        XCTAssertEqual(try wire.screen(jpeg).prefix(17), Data([70,0,0,0,0,0,0,0,2,0,0,0,0,0,0,0,1]))
    }

    func testUnchangedScreensSendOnlyAReferenceUntilAnAction() throws {
        var wire = Wire()
        _ = try wire.receive(ready)
        XCTAssertEqual(try wire.screen(jpeg).count, 17 + jpeg.count)
        XCTAssertEqual(try wire.screen(jpeg), Data([82,0,0,0,0,0,0,0,2,0,0,0,0,0,0,0,0]))
        XCTAssertEqual(try wire.screen(jpeg + Data([1])).first, 70)
        XCTAssertEqual(try wire.screen(jpeg).first, 70)
    }

    func testCancellationDiscardsOldGeneration() throws {
        var wire = Wire()
        _ = try wire.receive(ready)
        XCTAssertThrowsError(try wire.receive(working))
        _ = try wire.screen(jpeg)
        _ = try wire.receive(working)
        let stale = try wire.receive(command)
        _ = try wire.receive(Data(#"{"type":"cancel","epoch":1}"#.utf8))
        XCTAssertThrowsError(try wire.acknowledge(stale, status: "posted"))
        XCTAssertThrowsError(try wire.receive(command))
        XCTAssertNil(wire.pending)
    }

    func decode(_ json: String) throws -> Action {
        try JSONDecoder().decode(Action.self, from: Data(json.utf8))
    }

    @MainActor func testKeysAndCoordinatesWithoutPostingAnything() async throws {
        var events: [CGEvent] = []
        let executor = Executor(allowed: { true }, emit: { events.append($0) })
        let shortcut = try decode(#"{"action":"key","keys":["cmd","space"]}"#)
        _ = try await executor.execute(shortcut, in: bounds)
        XCTAssertEqual(events.map { $0.getIntegerValueField(.keyboardEventKeycode) }, [55,49,49,55])
        XCTAssertTrue(events[1].flags.contains(.maskCommand))
        XCTAssertFalse(events[3].flags.contains(.maskCommand))
        for bad in [#"["cmd"]"#, #"["cmd","badkey"]"#, #"["['cmd","space']"]"#, #"["alt","space"]"#] {
            let item = try decode("{\"action\":\"key\",\"keys\":\(bad)}")
            do { _ = try await executor.execute(item, in: bounds); XCTFail("Unvalidated input") }
            catch DriveError.invalidAction {}
        }
        XCTAssertEqual(events.count, 4)
        let click = try decode(#"{"action":"left_click","coordinate":[1000,0]}"#)
        _ = try await executor.execute(click, in: bounds)
        XCTAssertEqual(events.last?.location, CGPoint(x: 1319, y: 30))
        XCTAssertThrowsError(try decode(#"{"action":"left_click","coordinate":[-1,2]}"#).point(in: bounds))
    }

    @MainActor func testHeldKeysAreReleasedOnStop() async throws {
        var events: [CGEvent] = []
        let executor = Executor(allowed: { true }, emit: { events.append($0) })
        _ = try await executor.execute(decode(#"{"action":"key_down","keys":["shift"]}"#), in: bounds)
        executor.releaseAll()
        executor.releaseAll()
        XCTAssertEqual(events.map { $0.getIntegerValueField(.keyboardEventKeycode) }, [56, 56])
        XCTAssertEqual(events.map { $0.flags.contains(.maskShift) }, [true, false])
    }

    @MainActor func testChordHasModifiersBeforeTheMainKeyEvenWhenListedLast() async throws {
        var events: [CGEvent] = []
        let executor = Executor(allowed: { true }, emit: { events.append($0) })
        let shortcut = try decode(#"{"action":"key","keys":["space","command"]}"#)
        _ = try await executor.execute(shortcut, in: bounds)
        XCTAssertEqual(events.map { $0.getIntegerValueField(.keyboardEventKeycode) }, [55,49,49,55])
        XCTAssertTrue(events[1].flags.contains(.maskCommand))
    }

    func testMicrophoneConversionPreservesSilentBuffers() throws {
        let format = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 1)!
        let stream = try PCMStream(input: format)
        var packets = [Data]()
        for i in 0..<100 {
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 1920)!
            buffer.frameLength = 1920
            for n in 0..<1920 {
                buffer.floatChannelData![0][n] = i == 30 ? Float(sin(Double(n) / 8) * 0.4) : 0
            }
            try stream.convert(buffer) { packets.append($0) }
        }
        XCTAssertTrue((99...100).contains(packets.count))
        XCTAssertTrue(packets.allSatisfy { $0.count == 1280 })
        XCTAssertTrue(packets[10].allSatisfy { $0 == 0 })
        XCTAssertTrue(packets[30].contains { $0 != 0 })
        XCTAssertTrue(packets[90].allSatisfy { $0 == 0 })
    }
}

extension DriveTests {
    @MainActor func testLoopback() async throws {
        guard let value = ProcessInfo.processInfo.environment["NEO_TEST_URL"],
              let url = URL(string: value), url.host == "127.0.0.1", url.scheme == "ws"
        else { throw XCTSkip("Use python -m pytest to start the synthetic loopback peer") }
        var state = Wire()
        let socket = Transport(request: URLRequest(url: url))
        socket.open()
        defer { socket.close() }
        let ready = try state.receive(await socket.receive())
        let mode = ProcessInfo.processInfo.environment["NEO_TEST_LOCAL"]
        let local = mode == "1" || mode == "context" || mode == "resume"
        var link = DecisionLink()
        if local { try socket.send(.string(link.negotiate(ready))) }
        try socket.send(.data(state.screen(jpeg)))
        func sendVoice(_ first: UInt64, route: SpeechRoute) throws {
            for i in 1...15 {
                try socket.send(.data(state.audio(Data(repeating: 0, count: 1280))))
                if local && i == 1 { try socket.send(.string(link.begin(first))) }
                if local && i == 12 {
                    try socket.send(.string(link.finish(route, first: first, last: first + 11)))
                    if route == .context {
                        XCTAssertFalse(link.permits(first))
                        try socket.send(.data(state.screen(jpeg)))
                    }
                }
            }
        }
        try sendVoice(1, route: mode == "context" ? .context : .request)
        var intercepted: [CGEvent] = []
        let executor = Executor(allowed: { true }, emit: { intercepted.append($0) })
        while true {
            let event = try state.receive(await socket.receive())
            guard try link.accepts(event) else { throw DriveError.protocolError }
            if event.type == "resolved" {
                XCTAssertEqual(event.intent, mode == "resume" ? "resume" : "request")
                XCTAssertTrue(link.permits(mode == "resume" ? 16 : 1))
                XCTAssertEqual(intercepted.count, mode == "resume" ? 4 : 0)
                try socket.send(.data(state.screen(jpeg)))
            }
            if event.type == "action" {
                let input = try XCTUnwrap(event.action)
                let status = try await executor.execute(input, in: bounds)
                try socket.send(.string(state.acknowledge(event, status: status)))
                if mode == "resume" && event.id == 1 {
                    try sendVoice(16, route: .context)
                    XCTAssertFalse(link.permits(1))
                } else {
                    try socket.send(.data(state.screen(jpeg)))
                }
            }
            if event.type == "done" { break }
        }
        XCTAssertEqual(intercepted.map(\.type), [.flagsChanged, .keyDown, .keyUp, .flagsChanged,
                                                 .mouseMoved, .leftMouseDown, .leftMouseUp])
        XCTAssertEqual(intercepted.prefix(4).map { $0.getIntegerValueField(.keyboardEventKeycode) },
                       [55,49,49,55])
        XCTAssertTrue(intercepted.dropFirst().first?.flags.contains(.maskCommand) == true)
        let point = try XCTUnwrap(intercepted.last?.location)
        XCTAssertEqual(point.x, bounds.minX + 0.486 * (bounds.width - 1), accuracy: 0.01)
        XCTAssertEqual(point.y, bounds.midY - 0.5, accuracy: 0.01)
    }
}
