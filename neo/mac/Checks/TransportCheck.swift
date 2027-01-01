import Foundation

/// A headless test of the production Swift wire and credentials. Never captures or posts an OS event.
@main
struct TransportCheck {
    @MainActor static func main() async throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let grant = try JSONDecoder().decode(Grant.self, from: data)
        let socket = Transport(request: try grant.request())
        var wire = Wire()
        socket.open()
        defer { socket.close() }
        _ = try wire.receive(await socket.receive())
        let start = ContinuousClock.now
        let image = Data([255, 216, 255, 217])
        try socket.send(.data(wire.screen(image)))
        try socket.send(.data(wire.screen(image)))
        for _ in 1...15 {
            try socket.send(.data(wire.audio(Data(repeating: 0, count: 1280))))
        }
        var observed = false
        while true {
            let event = try wire.receive(await socket.receive())
            if event.type == "action" {
                guard event.action?.action == "screenshot" else { throw DriveError.invalidAction }
                print("Swift synthetic round trip", start.duration(to: .now))
                try socket.send(.string(wire.acknowledge(event, status: "observed")))
                try socket.send(.data(wire.screen(image)))
                observed = true
            }
            if event.type == "done" { break }
        }
        guard observed else { throw DriveError.protocolError }
    }
}
