// Compile alongside Wire.swift and Executor.swift. No event ever reaches the desktop.
import ApplicationServices
import Foundation

@main
enum ExecutorProbe {
    struct Stats: Codable {
        let n: Int
        let p50_ms: Double
        let p95_ms: Double
        let maximum_ms: Double
        init(_ times: [UInt64]) {
            let sorted = times.sorted().map { Double($0) / 1_000_000.0 }
            n = sorted.count
            p50_ms = sorted[(n-1) / 2]
            p95_ms = sorted[Int(ceil(0.95 * Double(n))) - 1]
            maximum_ms = sorted[n-1]
        }
    }
    struct Report: Encodable {
        let intercepted_click: Stats
        let cancel_to_last_release: Stats
        let cancel_to_task_exit: Stats
        let desktop_events_posted = 0
        let intercepted_events: Int
    }
    @MainActor static func main() async throws {
        var recorded: [CGEventType] = []
        let executor = Executor(allowed: { true }, emit: { recorded.append($0.type) })
        let bounds = CGRect(x: 0, y: 0, width: 1280, height: 800)
        let decoder = JSONDecoder()
        let click = try decoder.decode(Action.self, from: Data(#"{"action":"left_click","coordinate":[500,500]}"#.utf8))
        let hold = try decoder.decode(Action.self, from: Data(#"{"action":"hold_key","keys":["cmd","a"],"time":5}"#.utf8))
        var clicks: [UInt64] = [], stops: [UInt64] = [], exits: [UInt64] = []
        var count = 0
        for i in 0..<510 {
            recorded.removeAll(keepingCapacity: true)
            let clickStart = DispatchTime.now().uptimeNanoseconds
            _ = try await executor.execute(click, in: bounds)
            let clickTime = DispatchTime.now().uptimeNanoseconds - clickStart
            precondition(recorded == [.mouseMoved, .leftMouseDown, .leftMouseUp])
            count += recorded.count
            recorded.removeAll(keepingCapacity: true)
            let active = Task { @MainActor in
                _ = try await executor.execute(hold, in: bounds)
            }
            while recorded.count < 2 { await Task.yield() }
            let t = DispatchTime.now().uptimeNanoseconds
            active.cancel()
            executor.releaseAll()
            let stopTime = DispatchTime.now().uptimeNanoseconds - t
            do { try await active.value
                preconditionFailure("Cancellation lost") }
            catch is CancellationError {}
            let exitTime = DispatchTime.now().uptimeNanoseconds - t
            // CGEvent emits flagsChanged for the modifier on some macOS releases.
            precondition(recorded.count == 4 && recorded[1] == .keyDown && recorded[2] == .keyUp)
            executor.releaseAll()
            precondition(recorded.count == 4)
            count += recorded.count
            if i >= 10 {
                clicks.append(clickTime)
                stops.append(stopTime)
                exits.append(exitTime)
            }
        }
        let report = Report(intercepted_click: Stats(clicks), cancel_to_last_release: Stats(stops),
                            cancel_to_task_exit: Stats(exits), intercepted_events: count)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        print(String(decoding: try encoder.encode(report), as: UTF8.self))
    }
}
