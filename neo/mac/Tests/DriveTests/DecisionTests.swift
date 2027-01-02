import XCTest

@testable import DriveCore

final class DecisionTests: XCTestCase {
    let proceed: [Float] = [0, 0, 1]
    let cancel: [Float] = [1, 0, 0]
    let other: [Float] = [0, 1, 0]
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
        XCTAssertFalse(stream.accept(try SpeechResult(candidate: one, scores: [0, 0, 0, 0, 0, 1], endingScores: other)))
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let two) = try stream.receive(packet, scores: end)
        else { return XCTFail("Expected second candidate") }
        XCTAssertFalse(stream.accept(try SpeechResult(candidate: one, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)))
        XCTAssertEqual(two.first, 21)
        XCTAssertEqual(two.last, 24)
        let result = try SpeechResult(candidate: two, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)
        XCTAssertFalse(stream.accept(result))
        guard case .reviewed(let accepted) = try stream.receive(packet, scores: quiet)
        else { return XCTFail("Missing complete request") }
        XCTAssertEqual(accepted.decision, .request)
        XCTAssertFalse(stream.accept(result))
        XCTAssertNil(stream.first)
        guard case .began(26) = try stream.receive(packet, scores: speech)
        else { return XCTFail("Lost speech after close") }
    }

    func testFastRequestCannotCutOffAResumptionAtTheDeadline() throws {
        var stream = SpeechStream()
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let one) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing initial candidate") }
        let ask = try SpeechResult(candidate: one, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)
        XCTAssertFalse(stream.accept(ask))
        for _ in 1...2 { _ = try stream.receive(packet, scores: [0, 0.2, 0.8]) }
        guard case .none = try stream.receive(packet, scores: speech),
              case .consider(let next) = try stream.receive(packet, scores: end)
        else { return XCTFail("Request released over a correction") }
        XCTAssertFalse(stream.accept(ask))
        XCTAssertEqual(next.sampleCount, 6 * 640)
        let stop = try SpeechResult(candidate: next, scores: [1, 0, 0, 0, 0, 0], endingScores: cancel)
        XCTAssertFalse(stream.accept(stop))
        for _ in 1...2 { _ = try stream.receive(packet, scores: quiet) }
        guard case .reviewed(let result) = try stream.receive(packet, scores: quiet)
        else { return XCTFail("Stop did not settle") }
        XCTAssertEqual(result.decision, .stop)
    }

    func testSoftInterruptionHoldsTheCandidateAcrossTheNormalDeadline() throws {
        var stream = SpeechStream()
        guard case .began(let first) = try stream.receive(packet, scores: speech),
              case .consider(let part) = try stream.receive(packet, scores: end, evidence: (2, 0))
        else { return XCTFail("Missing initial candidate") }
        let ask = try SpeechResult(candidate: part, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)
        for _ in 1...4 {
            guard case .none = try stream.receive(packet, scores: quiet, evidence: (-5, -1))
            else { return XCTFail("Overlapping speech released the request") }
        }
        // Even a result arriving after the normal deadline sees the current hold.
        XCTAssertFalse(stream.accept(ask))
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let whole) = try stream.receive(packet, scores: end, evidence: (-2, 0))
        else { return XCTFail("The correction lost the original turn") }
        XCTAssertEqual(first, whole.first)
        XCTAssertEqual(whole.sampleCount, 8 * 640)
        XCTAssertFalse(stream.accept(ask))
        let revised = try SpeechResult(candidate: whole, scores: [0, 0, 0, 0, 1, 0], endingScores: cancel)
        XCTAssertFalse(stream.accept(revised))
        for _ in 1...2 { _ = try stream.receive(packet, scores: quiet, evidence: (5, 1)) }
        guard case .reviewed(let result) = try stream.receive(packet, scores: quiet, evidence: (5, 1))
        else { return XCTFail("A superseded boundary held the correction") }
        XCTAssertEqual(result.decision, .stop)
    }

    func testTemporaryContinuationEvidenceOnlyDelaysTheUnchangedDecision() throws {
        var stream = SpeechStream()
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let part) = try stream.receive(packet, scores: end, evidence: (3, 0))
        else { return XCTFail("Expected tentative end") }
        let ask = try SpeechResult(candidate: part, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)
        XCTAssertFalse(stream.accept(ask))
        guard case .none = try stream.receive(packet, scores: quiet, evidence: (0, -3)),
              case .reviewed(let result) = try stream.receive(packet, scores: quiet, evidence: (0, -4))
        else { return XCTFail("Expected a single release on quiet") }
        XCTAssertEqual(result.last, part.last)
        XCTAssertEqual(result.decision, .request)
        XCTAssertNil(stream.first)
    }

    func testScoringAfterTheQuietPacketDoesNotAddAnotherWait() throws {
        var stream = SpeechStream()
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let one) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing initial candidate") }
        _ = try stream.receive(packet, scores: quiet)
        let ask = try SpeechResult(candidate: one, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)
        XCTAssertTrue(stream.accept(ask))
        XCTAssertNil(stream.first)
    }

    func testApparentStopDoesNotEraseTheRestOfANegatedCommand() throws {
        var stream = SpeechStream()
        guard case .began(let first) = try stream.receive(packet, scores: speech),
              case .consider(let part) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing onset or early boundary") }
        let stop = try SpeechResult(candidate: part, scores: [1, 0, 0, 0, 0, 0], endingScores: cancel)
        XCTAssertFalse(stream.accept(stop))
        for _ in 1...2 { _ = try stream.receive(packet, scores: quiet) }
        guard case .none = try stream.receive(packet, scores: speech),
              case .consider(let whole) = try stream.receive(packet, scores: end)
        else { return XCTFail("Lost speech after a tentative stop") }
        XCTAssertEqual(first, whole.first)
        XCTAssertEqual(whole.sampleCount, 6 * 640)
        XCTAssertFalse(stream.accept(stop))
        let result = try SpeechResult(candidate: whole, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)
        XCTAssertFalse(stream.accept(result))
        guard case .reviewed(let final) = try stream.receive(packet, scores: quiet)
        else { return XCTFail("Missing corrected request") }
        XCTAssertEqual(final.decision, .request)
        XCTAssertEqual(final.last, whole.last)
    }

    func testEndingCanWithdrawButNeverGrantARequest() throws {
        let audio = SpeechCandidate(first: 1, last: 10, samples: packet)
        let ask: [Float] = [0, 0, 0, 0, 1, 0]
        func route(_ intent: [Float], ending: [Float]) throws -> SpeechRoute {
            try SpeechResult(candidate: audio, scores: intent, endingScores: ending).decision
        }
        XCTAssertEqual(try route(ask, ending: cancel), .stop)
        XCTAssertEqual(try route(ask, ending: [0.90, 0.10, 0]), .stop)
        XCTAssertEqual(try route(ask, ending: [0.89, 0.11, 0]), .context)
        XCTAssertEqual(try route(ask, ending: [0.10, 0, 0.90]), .context)
        XCTAssertEqual(try route(ask, ending: [0.05, 0.35, 0.60]), .request)
        XCTAssertEqual(try route(ask, ending: [0.05, 0.36, 0.59]), .context)
        XCTAssertEqual(try route([0.55, 0, 0.45, 0, 0, 0], ending: cancel), .stop)
        XCTAssertEqual(try route([0.55, 0, 0.45, 0, 0, 0], ending: other), .context)
        XCTAssertEqual(try route([0.7, 0.3, 0, 0, 0, 0], ending: [0, 0.5, 0.5]), .context)
        XCTAssertEqual(try route(ask, ending: [0.25, 0, 0.75]), .context)
        XCTAssertEqual(try route([0.11, 0, 0, 0, 0.89, 0], ending: proceed), .context)
        XCTAssertEqual(try route([0, 0, 1, 0, 0, 0], ending: proceed), .context)
        XCTAssertEqual(try route([1, 0, 0, 0, 0, 0], ending: proceed), .context)
        XCTAssertEqual(try route([0, 0, 0, 0, 0, 1], ending: cancel), .fragment)
        XCTAssertThrowsError(try route(ask, ending: [0, 1]))
        XCTAssertThrowsError(try route(ask, ending: [-1, 1, 1]))
    }

    func testBadProbabilitiesFailClosedAndEvenConfidentResumesNeedContext() throws {
        var stream = SpeechStream()
        XCTAssertThrowsError(try stream.receive([], scores: speech))
        XCTAssertThrowsError(try stream.receive(packet, scores: [0, 0, .nan]))
        XCTAssertThrowsError(try stream.receive(packet, scores: [1, 1, 1]))
        let audio = SpeechCandidate(first: 1, last: 10, samples: packet)
        XCTAssertThrowsError(try SpeechResult(candidate: audio, scores: [], endingScores: other))
        XCTAssertThrowsError(try SpeechResult(candidate: audio, scores: [0, 0, 0, 0, 0, .nan], endingScores: other))
        let result = try SpeechResult(candidate: audio, scores: [0, 0, 0.88, 0.12, 0, 0], endingScores: other)
        XCTAssertEqual(result.intent, .resume)
        XCTAssertEqual(result.decision, .context)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0, 1, 0, 0, 0], endingScores: other).decision, .context)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0.3, 0, 0, 0.2, 0.5, 0], endingScores: other).decision, .context)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0.6, 0.4, 0, 0, 0, 0], endingScores: cancel).decision, .stop)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0.9, 0.1, 0, 0, 0], endingScores: other).decision, .pause)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0, 0, 1, 0, 0], endingScores: other).decision, .aside)
        XCTAssertEqual(try SpeechResult(candidate: audio, scores: [0, 0, 0, 0.1, 0.9, 0], endingScores: proceed).decision, .request)
    }

    func testSpeechDuringContextCheckRetainsWholeCommandAndRetiresOnlyOnce() throws {
        var stream = SpeechStream()
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let one) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing candidate") }
        let uncertain = try SpeechResult(candidate: one, scores: [0, 0, 0.6, 0.4, 0, 0], endingScores: other)
        XCTAssertFalse(stream.accept(uncertain))
        _ = try stream.receive(packet, scores: quiet)
        _ = try stream.receive(packet, scores: quiet)
        guard case .none = try stream.receive(packet, scores: speech),
              case .consider(let two) = try stream.receive(packet, scores: end)
        else { return XCTFail("Lost the correction") }
        XCTAssertFalse(stream.accept(uncertain))
        XCTAssertEqual(two.first, 1)
        XCTAssertEqual(two.samples.count, 6 * 640)
        let check = try SpeechResult(candidate: two, scores: [0, 0, 1, 0, 0, 0], endingScores: other)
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
        let stop = try SpeechResult(candidate: one, scores: [1, 0, 0, 0, 0, 0], endingScores: cancel)
        XCTAssertFalse(stream.accept(stop))
        for _ in 1...2 { _ = try stream.receive(packet, scores: quiet) }
        guard case .reviewed(let result) = try stream.receive(packet, scores: quiet)
        else { return XCTFail("Stop did not settle") }
        XCTAssertEqual(result.decision, .stop)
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
        let score = try SpeechResult(candidate: candidate, scores: [0, 0, 0, 0, 1, 0], endingScores: proceed)
        XCTAssertFalse(stream.accept(score))
        XCTAssertEqual(stream.first, 2)
    }

    func testOverlappingWindowsCoverEverySampleAndFeatureExactlyOnce() throws {
        var stream = SpeechStream()
        var committed = 0
        var windows = 0
        for i in 1...1500 {
            let samples = [Float](repeating: Float(i), count: 640)
            let edge = try stream.receive(samples, scores: i == 1500 ? end : speech)
            let segment: SpeechCandidate
            let final: Bool
            switch edge {
            case .began(1), .none: continue
            case .encode(let c): segment = c; final = false
            case .consider(let c): segment = c; final = true
            default: return XCTFail("Unexpected event during continuous speech")
            }
            XCTAssertEqual(segment.first, 1)
            XCTAssertEqual(segment.sampleCount, i * 640)
            XCTAssertEqual(segment.samples.first, Float(segment.offset / 640 + 1))
            XCTAssertEqual(segment.samples.last, Float(i))
            XCTAssertLessThanOrEqual(segment.samples.count, SpeechWindow.size)
            XCTAssertEqual(segment.offset % SpeechWindow.stride, 0)
            let skip = segment.offset == 0 ? 0 : SpeechWindow.margin / SpeechWindow.stride
            XCTAssertEqual(segment.offset / SpeechWindow.stride + skip, committed)
            if final {
                committed += SpeechWindow.frames(segment.samples.count) - skip
            } else {
                windows += 1
                committed += (segment.samples.count - SpeechWindow.margin) / SpeechWindow.stride - skip
            }
        }
        XCTAssertEqual(windows, 5)
        XCTAssertEqual(committed, SpeechWindow.frames(60 * 16_000))
    }

    func testIndependentEndingStartsAfterTheShortWindowBeforeAnyCachedAudio() throws {
        let ask: [Float] = [0, 0, 0, 0, 1, 0]
        var short = SpeechStream()
        for _ in 1..<168 { _ = try short.receive(packet, scores: speech) }
        guard case .consider(let one) = try short.receive(packet, scores: end)
        else { return XCTFail("Missing short candidate") }
        XCTAssertEqual(one.sampleCount, SpeechWindow.short)
        XCTAssertLessThanOrEqual(SpeechWindow.recentSamples, SpeechWindow.overlap)
        let direct = try SpeechResult(candidate: one, scores: ask, endingScores: proceed)
        XCTAssertEqual(direct.decision, .request)
        XCTAssertFalse(direct.independentEnding)
        XCTAssertThrowsError(try SpeechResult(candidate: one, scores: ask, endingScores: ask))

        var longer = SpeechStream()
        for _ in 1...168 { _ = try longer.receive(packet, scores: speech) }
        guard case .consider(let two) = try longer.receive(packet, scores: end)
        else { return XCTFail("Missing long candidate") }
        XCTAssertEqual(two.offset, 0)
        XCTAssertThrowsError(try SpeechResult(candidate: two, scores: ask, endingScores: []))
        let result = try SpeechResult(candidate: two, scores: ask, endingScores: proceed)
        XCTAssertFalse(longer.accept(result))
        for _ in 1...4 {
            guard case .none = try longer.receive(packet, scores: quiet)
            else { return XCTFail("Released a long request too soon") }
        }
        guard case .reviewed(let accepted) = try longer.receive(packet, scores: quiet)
        else { return XCTFail("Long request did not settle") }
        XCTAssertEqual(accepted.last, 169)
        XCTAssertEqual(accepted.decision, .request)
    }

    func testStreamingAgreementCannotReleaseConflictingOrStaleSpeech() throws {
        var stream = SpeechStream()
        for _ in 1...420 { _ = try stream.receive(packet, scores: speech) }
        guard case .consider(let first) = try stream.receive(packet, scores: end)
        else { return XCTFail("Missing streamed candidate") }
        let ask: [Float] = [0, 0, 0, 0, 1, 0]
        let stop: [Float] = [1, 0, 0, 0, 0, 0]
        XCTAssertThrowsError(try SpeechResult(candidate: first, scores: ask, endingScores: [0.2, 0.3, 0.6]))
        XCTAssertThrowsError(try SpeechResult(candidate: first, scores: ask, endingScores: [0, .nan, 1]))
        XCTAssertEqual(try SpeechResult(candidate: first, scores: ask, endingScores: cancel).decision, .stop)
        XCTAssertEqual(try SpeechResult(candidate: first, scores: stop, endingScores: proceed).decision, .context)
        let previous = try SpeechResult(candidate: first, scores: ask, endingScores: proceed)
        XCTAssertFalse(stream.accept(previous))
        for _ in 1...4 { _ = try stream.receive(packet, scores: quiet) }
        guard case .none = try stream.receive(packet, scores: speech),
              case .consider(let correction) = try stream.receive(packet, scores: end)
        else { return XCTFail("A pause triggered an early request") }
        XCTAssertFalse(stream.accept(previous))
        XCTAssertEqual(correction.first, 1)
        XCTAssertEqual(correction.sampleCount, 427 * 640)
        let check = try SpeechResult(candidate: correction, scores: ask, endingScores: cancel)
        XCTAssertFalse(stream.accept(check))
        for _ in 1...4 { _ = try stream.receive(packet, scores: quiet) }
        guard case .reviewed(let result) = try stream.receive(packet, scores: quiet)
        else { return XCTFail("Missing cancellation") }
        XCTAssertEqual(result.decision, .stop)
        XCTAssertNil(stream.first)
        _ = try stream.receive(packet, scores: speech)
        guard case .consider(let fresh) = try stream.receive(packet, scores: end)
        else { return XCTFail("New request lost") }
        XCTAssertEqual(fresh.offset, 0)
        XCTAssertEqual(fresh.sampleCount, 1280)
    }

    func testEndOnBoundaryRetainsTheCorrectionWithoutDroppingAPacket() throws {
        var stream = SpeechStream()
        for _ in 1..<420 { _ = try stream.receive(packet, scores: speech) }
        guard case .consider(let first) = try stream.receive(packet, scores: end),
              case .encode(let segment) = try stream.receive(packet, scores: speech),
              case .consider(let second) = try stream.receive(packet, scores: end)
        else { return XCTFail("Lost speech on a window boundary") }
        XCTAssertEqual(first.offset, 0)
        XCTAssertEqual(segment.last, 420)
        XCTAssertEqual(segment.samples, first.samples)
        XCTAssertEqual(second.sampleCount, 422 * 640)
        XCTAssertEqual(second.samples.count, SpeechWindow.overlap + 1280)
        let ask: [Float] = [0, 0, 0, 0, 1, 0]
        XCTAssertFalse(stream.accept(try SpeechResult(candidate: first, scores: ask, endingScores: proceed)))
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
    func testNativePrefixRequiresTheSameTurnAndAnExactJoin() throws {
        let directory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../artifacts/decision/release").standardizedFileURL
        try XCTSkipUnless(FileManager.default.fileExists(atPath: directory.path), "Stage the local model files")
        let models = try SpeechModels(directory: directory)
        let wave = (0..<SpeechWindow.size).map { Float(sin(Double($0) / 39) * 0.1) }
        let block = SpeechCandidate(first: 1, last: 420, samples: wave)
        let prefix = try models.encode(block, after: nil)
        XCTAssertEqual(prefix.features.count, 550 * SpeechWindow.width)
        XCTAssertThrowsError(try models.encode(block, after: prefix))
        let samples = Array(wave.suffix(SpeechWindow.overlap + 640))
        let offset = wave.count - SpeechWindow.overlap
        let next = SpeechCandidate(first: 1, last: 421, samples: samples, offset: offset)
        XCTAssertThrowsError(try models.evaluate(next))
        let other = SpeechCandidate(first: 2, last: 421, samples: samples, offset: offset)
        XCTAssertThrowsError(try models.evaluate(other, after: prefix))
        let gap = SpeechCandidate(first: 1, last: 421, samples: samples, offset: offset + SpeechWindow.stride)
        XCTAssertThrowsError(try models.evaluate(gap, after: prefix))
        let result = try models.evaluate(next, after: prefix)
        XCTAssertTrue(result.independentEnding)
        XCTAssertEqual(result.endingScores.reduce(0, +), 1, accuracy: 0.001)
        XCTAssertEqual(result.scores.reduce(0, +), 1, accuracy: 0.001)
        XCTAssertEqual(result.scores, try models.evaluate(next, after: prefix).scores)
    }

    func testIncompleteOrInvalidContinuationWeightsFailClosed() throws {
        let path = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: path) }
        let short = ContinuationModel(boundary: [1], current: [1], intercept: 0, threshold: 1)
        let json = #"{"boundary":[1],"current":[1],"intercept":0,"threshold":1}"#
        try Data(json.utf8).write(to: path)
        XCTAssertThrowsError(try ContinuationModel.load(path))
        XCTAssertThrowsError(try short.project([1]))
        let weights = [Float](repeating: 1, count: 48)
        let model = ContinuationModel(boundary: weights, current: weights, intercept: 1, threshold: 3)
        let pair = try model.project(weights)
        XCTAssertEqual(pair.boundary, 48)
        XCTAssertEqual(pair.current, 46)
        XCTAssertThrowsError(try model.project([Float](repeating: .nan, count: 48)))
    }

    func testMissingModelsStopDrive() throws {
        XCTAssertThrowsError(
            try SpeechModels(
                directory: FileManager.default.temporaryDirectory
                    .appendingPathComponent(UUID().uuidString)))
    }
    #endif
}
