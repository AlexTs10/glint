import AppKit
import AVFoundation
import DriveCore

@MainActor
final class Drive {
    private let credentials = Credentials()
    private let mic = Microphone()
    private let executor = Executor()
    private var wire = Wire()
    private var transport: Transport?
    private var display: Display?
    private var session: Task<Void, Never>?
    private var action: Task<Void, Never>?
    private var screen: Task<Void, Never>?
    private var audio: Task<Void, Never>?
    private let packets = AsyncStream<Data>.makeStream(bufferingPolicy: .bufferingOldest(12))
    private var watchdog: Task<Void, Never>?
    private var lastSignal = ContinuousClock.now
    private var audioChanged: NSObjectProtocol?
    private var stopped = false
    private var working = false
    private var link = DecisionLink()
    #if NEO_LOCAL_DECISION
    private var models: SpeechModels?
    private let scorer = SpeechScorer()
    private var scoring: Task<Void, Never>?
    private var speech = SpeechStream()
    private var state = [Float](repeating: 0, count: 48)
    #endif

    private let update: (String, String) -> Void
    private let finish: (String) -> Void

    init(update: @escaping (String, String) -> Void, finish: @escaping (String) -> Void) {
        self.update = update
        self.finish = finish
    }

    func start() {
        session = Task { [weak self] in
            guard let self else { return }
            do {
                update("Checking permissions", "")
                try await Access.check()
                try Task.checkCancellation()
                #if NEO_LOCAL_DECISION
                guard let resources = Bundle.main.resourceURL else { throw DriveError.speechModel }
                models = try await Task.detached {
                    try SpeechModels(directory: resources.appendingPathComponent("Decision"))
                }.value
                try Task.checkCancellation()
                #endif
                update("Starting Neo", "Warming up the private GPU server")
                let request = try await credentials.request()
                try Task.checkCancellation()
                let connection = Transport(request: request)
                transport = connection
                connection.open()
                while !stopped {
                    let data = try await connection.receive()
                    try Task.checkCancellation()
                    let event = try wire.receive(data)
                    try await handle(event)
                }
            } catch { fail(error) }
        }
    }

    func stop(_ message: String = "") {
        guard !stopped else { return }
        stopped = true
        session?.cancel()
        screen?.cancel()
        packets.continuation.finish()
        audio?.cancel()
        #if NEO_LOCAL_DECISION
        scoring?.cancel()
        #endif
        watchdog?.cancel()
        if let audioChanged { NotificationCenter.default.removeObserver(audioChanged) }
        cancelAction()
        mic.stop()
        transport?.close()
        credentials.close()
        finish(message)
    }

    private func fail(_ error: Error) {
        guard !stopped else { return }
        let fallback = wire.ready ? DriveError.disconnected : .offline
        stop((error as? DriveError ?? fallback).rawValue)
    }

    private func cancelAction() {
        action?.cancel()
        action = nil
        executor.releaseAll()
        working = false
    }

    private func capture() async throws {
        let source = try await Display()
        try Task.checkCancellation()
        display = source
        let image = try await source.capture()
        try Task.checkCancellation()
        try transport?.send(.data(wire.screen(image)))
        let sender = packets.continuation
        audio = Task { [weak self, stream = packets.stream] in
            for await packet in stream {
                guard let self, !stopped else { return }
                do {
                    try transport?.send(.data(wire.audio(packet)))
                    #if NEO_LOCAL_DECISION
                    try listen(packet)
                    #endif
                }
                catch { fail(error); return }
            }
        }
        try mic.start(send: { [weak self] packet in
            if case .dropped = sender.yield(packet) {
                Task { @MainActor in self?.stop(DriveError.busy.rawValue) }
            }
        }, failed: { [weak self] in
            Task { @MainActor in self?.stop(DriveError.audio.rawValue) }
        })
        audioChanged = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange,
                                                              object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.stop(DriveError.audio.rawValue) }
        }
        lastSignal = .now
        watchdog = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                guard let self, !Task.isCancelled else { return }
                if lastSignal.duration(to: .now) > .seconds(8) {
                    stop(DriveError.disconnected.rawValue)
                }
            }
        }
        refreshScreen()
        update("Listening", "Main display · Esc twice to stop")
    }

    #if NEO_LOCAL_DECISION
    private func listen(_ packet: Data) throws {
        guard let models else { throw DriveError.speechModel }
        switch try models.advance(packet, state: &state, stream: &speech) {
        case .began(let first):
            cancelAction()
            try transport?.send(.string(link.begin(first)))
            update("Listening", "Main display · Esc twice to stop")
        case .consider(let candidate):
            scoring?.cancel()
            scoring = Task { [weak self, scorer] in
                do {
                    let result = try await scorer.score(candidate, using: models)
                    guard let self, !stopped, !Task.isCancelled, speech.accept(result) else { return }
                    try sendTurn(result.decision, first: result.first, last: result.last)
                } catch {
                    if !Task.isCancelled { self?.fail(error) }
                }
            }
        case .reviewed(let result):
            try sendTurn(result.decision, first: result.first, last: result.last)
        case .discard(let first, let last):
            scoring?.cancel()
            try sendTurn(.pause, first: first, last: last)
            update("Paused", "Instruction too long. Try a shorter request.")
        case .none: break
        }
    }

    private func sendTurn(_ decision: SpeechRoute, first: UInt64, last: UInt64) throws {
        try transport?.send(.string(link.finish(decision, first: first, last: last)))
        switch decision {
        case .stop: update("Task stopped", "Listening for a new instruction")
        case .pause, .aside: update("Listening", "Waiting for your next instruction")
        case .context:
            // Cancel any capture that began before the new instruction.
            refreshScreen()
        default: break
        }
    }
    #endif

    private func refreshScreen() {
        screen?.cancel()
        guard let display else { return }
        screen = Task { [weak self] in
            do {
                while !Task.isCancelled {
                    let jpeg = try await display.capture()
                    try Task.checkCancellation()
                    guard let self, !stopped else { return }
                    try transport?.send(.data(wire.screen(jpeg)))
                    try await Task.sleep(for: .milliseconds(250))
                }
            } catch {
                if !Task.isCancelled { self?.fail(error) }
            }
        }
    }

    private func handle(_ event: Event) async throws {
        guard try link.accepts(event) else { return }
        switch event.type {
        case "ready":
            #if NEO_LOCAL_DECISION
            try transport?.send(.string(link.negotiate(event)))
            #endif
            try await capture()
        case "signal":
            lastSignal = .now
            if !link.enabled && !working && (event.label == "hold" || event.label == "interrupt") {
                update("Listening", "Main display · Esc twice to stop")
            }
        case "cancel":
            cancelAction()
            if !link.enabled { update("Interrupted", "Listening for your next instruction") }
        case "working":
            working = true
            update("Working", "Esc twice to stop")
        case "action":
            guard let input = event.action, let display else { throw DriveError.protocolError }
            try display.check()
            update("Driving", input.action.replacingOccurrences(of: "_", with: " ").capitalized)
            action = Task { [weak self] in
                guard let self, !Task.isCancelled else { return }
                do {
                    let status: String
                    do {
                        status = try await executor.execute(input, in: display.bounds)
                    } catch DriveError.invalidAction {
                        executor.releaseAll()
                        status = "failed"
                    }
                    try Task.checkCancellation()
                    guard !stopped, event.epoch == wire.epoch else { return }
                    try transport?.send(.string(wire.acknowledge(event, status: status)))
                    // Discard any capture already in progress. The next one must start after posting.
                    refreshScreen()
                } catch {
                    if !Task.isCancelled { fail(error) }
                }
            }
        case "resolved":
            working = event.resume == true
            if working { refreshScreen() }
            update(working ? "Working" : "Listening", event.text ?? "")
        case "reply", "done", "rejected":
            working = event.resume ?? false
            if !working { executor.releaseAll() }
            update(event.type == "rejected" ? "Action skipped" : "Listening", event.text ?? "")
        default: throw DriveError.protocolError
        }
    }
}
