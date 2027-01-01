import XCTest

@testable import DriveCore

final class DecisionTests: XCTestCase {
    let packet = [Float](repeating: 0, count: 640)
    let quiet: [Float] = [1, 0, 0]
    let speech: [Float] = [0, 1, 0]
    let end: [Float] = [0, 0, 1]

    func testOlderServerCannotSilentlyDisableLocalInterruption() throws {
        var wire = Wire()
        let old = try wire.receive(Data(#"{"type":"ready","protocol":"neo-drive/1","epoch":0}"#.utf8))
        var link = DecisionLink()
        XCTAssertThrowsError(try link.negotiate(old))
        wire = Wire()
        let legacy = try wire.receive(
            Data(#"{"type":"ready","protocol":"neo-drive/1","epoch":0,"local_decisions":1}"#.utf8))
        XCTAssertThrowsError(try link.negotiate(legacy))
        wire = Wire()
        let ready = try wire.receive(
            Data(#"{"type":"ready","protocol":"neo-drive/1","epoch":0,"local_decisions":1,"contextual_turns":1}"#.utf8))
        XCTAssertEqual(try link.negotiate(ready), #"{"type":"local","version":2}"#)
        XCTAssertThrowsError(try link.negotiate(ready))
        let decoder = JSONDecoder()
        let untagged = try decoder.decode(Event.self, from: Data(#"{"type":"action","epoch":0}"#.utf8))
        XCTAssertThrowsError(try link.accepts(untagged))
        let tagged = try decoder.decode(Event.self, from: Data(#"{"type":"action","epoch":0,"turn":1}"#.utf8))
        XCTAssertFalse(try link.accepts(tagged))
        _ = try link.begin(1)
        _ = try link.finish(.request, first: 1, last: 7)
        XCTAssertTrue(try link.accepts(tagged))
        _ = try link.begin(9)
        XCTAssertFalse(try link.accepts(tagged))
    }

    func testInFlightInputsNeverCrossSpeechBoundaries() throws {
        var link = DecisionLink()
        XCTAssertFalse(link.permits(nil))
        XCTAssertFalse(link.permits(1))
        XCTAssertEqual(try link.begin(1), #"{"type":"begin","first":1}"#)
        XCTAssertThrowsError(try link.begin(2))
        XCTAssertThrowsError(try link.finish(.fragment, first: 1, last: 2))
        XCTAssertEqual(
            try link.finish(.request, first: 1, last: 7),
            #"{"type":"turn","first":1,"last":7,"intent":"request"}"#)
        XCTAssertTrue(link.permits(1))
        XCTAssertFalse(link.permits(nil))
        _ = try link.begin(8)
        XCTAssertFalse(link.permits(1))
        XCTAssertThrowsError(try link.finish(.request, first: 1, last: 7))
        _ = try link.finish(.pause, first: 8, last: 16)
        XCTAssertFalse(link.permits(8))
        _ = try link.begin(20)
        _ = try link.finish(.context, first: 20, last: 30)
        XCTAssertFalse(link.permits(1))
        XCTAssertFalse(link.permits(20))
        _ = try link.begin(31)
        _ = try link.finish(.stop, first: 31, last: 40)
        XCTAssertFalse(link.permits(20))
        XCTAssertFalse(link.permits(31))
        XCTAssertThrowsError(try link.finish(.request, first: 31, last: 40))
    }

    func testIntentCheckIsInertUntilAMatchingResolution() throws {
        func event(_ text: String) throws -> Event {
            try JSONDecoder().decode(Event.self, from: Data(text.utf8))
        }
        var link = DecisionLink()
        _ = try link.negotiate(event(#"{"type":"ready","epoch":0,"local_decisions":1,"contextual_turns":1}"#))
        let action = try event(#"{"type":"action","epoch":1,"turn":1}"#)
        let decision = try event(#"{"type":"resolved","epoch":1,"turn":1,"intent":"resume","resume":true}"#)
        _ = try link.begin(1)
        _ = try link.finish(.context, first: 1, last: 6)
        XCTAssertTrue(try link.accepts(event(#"{"type":"working","turn":1,"epoch":1}"#)))
        XCTAssertThrowsError(try link.accepts(action))
        XCTAssertThrowsError(try link.accepts(event(
            #"{"type":"resolved","epoch":1,"turn":1,"intent":"aside","resume":true}"#)))
        XCTAssertFalse(link.permits(1))
        XCTAssertTrue(try link.accepts(decision))
        XCTAssertThrowsError(try link.accepts(decision))
        XCTAssertTrue(try link.accepts(action))
        _ = try link.begin(7)
        _ = try link.finish(.context, first: 7, last: 12)
        XCTAssertFalse(try link.accepts(decision))
        XCTAssertFalse(try link.accepts(action))
        XCTAssertTrue(try link.accepts(event(
            #"{"type":"resolved","epoch":2,"turn":7,"intent":"pause","resume":false}"#)))
        XCTAssertFalse(link.permits(7))
        XCTAssertThrowsError(try link.accepts(event(
            #"{"type":"resolved","epoch":2,"turn":7,"intent":"request","resume":true}"#)))
    }

    func testStaleOrPartialSpeechLeavesAudioOpen() throws {
        var stream = SpeechStream()
        for _ in 0..<20 { _ = try stream.receive(packet, scores: quiet) }
        guard case .began(21) = try stream.receive(packet, scores: speech),
            case .consider(let one) = try stream.receive(packet, scores: end)
        else { return XCTFail("Expected turn") }
        XCTAssertEqual(one.samples.count, 12 * packet.count)
        XCTAssertFalse(stream.accept(try SpeechResult(candidate: one, scores: [0, 0, 0, 0, 0, 1])))
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let two) = try stream.receive(packet, scores: end)
        else { return XCTFail("Expected second candidate") }
        XCTAssertFalse(stream.accept(try SpeechResult(candidate: one, scores: [0, 0, 0, 0, 1, 0])))
        XCTAssertEqual(two.first, 21)
        XCTAssertEqual(two.last, 24)
        let result = try SpeechResult(candidate: two, scores: [0, 0, 0, 0, 1, 0])
        XCTAssertTrue(stream.accept(result))
        XCTAssertFalse(stream.accept(result))
        XCTAssertNil(stream.first)
        guard case .began(25) = try stream.receive(packet, scores: speech)
        else { return XCTFail("Lost speech after close") }
    }

    func testBadProbabilitiesFailClosedAndEvenConfidentResumesNeedContext() throws {
        var stream = SpeechStream()
        XCTAssertThrowsError(try stream.receive([], scores: speech))
        XCTAssertThrowsError(try stream.receive(packet, scores: [0, 0, .nan]))
        XCTAssertThrowsError(try stream.receive(packet, scores: [1, 1, 1]))
        let audio = SpeechCandidate(first: 1, last: 10, samples: packet)
        XCTAssertThrowsError(try SpeechResult(candidate: audio, scores: []))
        XCTAssertThrowsError(try SpeechResult(candidate: audio, scores: [0, 0, 0, 0, 0, .nan]))
        let result = try SpeechResult(candidate: audio, scores: [0, 0, 0.88, 0.12, 0, 0])
        XCTAssertEqual(result.intent, .resume)
        XCTAssertEqual(result.decision, .context)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0, 1, 0, 0, 0]).decision, .context)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0.3, 0, 0, 0.2, 0.5, 0]).decision, .context)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0.6, 0.4, 0, 0, 0, 0]).decision, .stop)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0.9, 0.1, 0, 0, 0]).decision, .pause)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0, 0, 1, 0, 0]).decision, .aside)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0, 0, 0.1, 0.9, 0]).decision, .request)
    }

    func testSpeechDuringContextCheckRetainsWholeCommandAndRetiresOnlyOnce() throws {
        var stream = SpeechStream()
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let one) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing candidate") }
        let uncertain = try SpeechResult(candidate: one, scores: [0, 0, 0.6, 0.4, 0, 0])
        XCTAssertFalse(stream.accept(uncertain))
        _ = try stream.receive(packet, scores: quiet)
        _ = try stream.receive(packet, scores: quiet)
        guard case .none = try stream.receive(packet, scores: speech),
              case .consider(let two) = try stream.receive(packet, scores: end)
        else { return XCTFail("Lost the correction") }
        XCTAssertFalse(stream.accept(uncertain))
        XCTAssertEqual(two.first, 1)
        XCTAssertEqual(two.samples.count, 6 * 640)
        let check = try SpeechResult(candidate: two, scores: [0, 0, 1, 0, 0, 0])
        XCTAssertFalse(stream.accept(check))
        _ = try stream.receive(packet, scores: quiet)
        _ = try stream.receive(packet, scores: quiet)
        guard case .reviewed(let result) = try stream.receive(packet, scores: quiet)
        else { return XCTFail("Did not submit final candidate") }
        XCTAssertEqual(result.last, 6)
        XCTAssertFalse(stream.accept(check))
        XCTAssertNil(stream.first)
        guard case .none = try stream.receive(packet, scores: quiet)
        else { return XCTFail("Repeated decision") }
    }

    func testRollingHistoryContainsOnlyAudioSinceTheLastAcceptedTurn() throws {
        var stream = SpeechStream()
        for i in 1...14 {
            _ = try stream.receive([Float](repeating: Float(i), count: 640), scores: quiet)
        }
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let one) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing first turn") }
        XCTAssertEqual(one.samples.first, 5)
        XCTAssertEqual(one.samples[9 * 640], 14)
        XCTAssertTrue(stream.accept(try SpeechResult(candidate: one, scores: [1, 0, 0, 0, 0, 0])))
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let two) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing second turn") }
        XCTAssertEqual(two.samples, packet + packet)
    }

    func testWeakSpeechCannotStartATurnButCanInvalidateAnEnd() throws {
        var stream = SpeechStream()
        let uncertain: [Float] = [0.05, 0.95, 0]
        guard case .none = try stream.receive(packet, scores: uncertain),
            case .began(2) = try stream.receive(packet, scores: speech),
            case .consider(let candidate) = try stream.receive(packet, scores: end)
        else { return XCTFail("Unexpected boundary") }
        _ = try stream.receive(packet, scores: uncertain)
        let score = try SpeechResult(candidate: candidate, scores: [0, 0, 0, 0, 1, 0])
        XCTAssertFalse(stream.accept(score))
        XCTAssertEqual(stream.first, 2)
    }

    func testLimitDiscardsTheEntireTailUntilQuiet() throws {
        var stream = SpeechStream()
        for _ in 0..<1500 { _ = try stream.receive(packet, scores: speech) }
        guard case .discard(1, 1501) = try stream.receive(packet, scores: speech)
        else { return XCTFail("Unbounded buffer") }
        for scores in [speech, end, speech, quiet] {
            guard case .none = try stream.receive(packet, scores: scores)
            else { return XCTFail("Clipped command") }
        }
        guard case .began(1506) = try stream.receive(packet, scores: speech)
        else { return XCTFail("Missed new turn") }
    }

    #if NEO_LOCAL_DECISION
    func testMissingModelsStopDrive() throws {
        XCTAssertThrowsError(
            try SpeechModels(
                directory: FileManager.default.temporaryDirectory
                    .appendingPathComponent(UUID().uuidString)))
    }
    #endif
}
