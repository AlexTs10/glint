import ApplicationServices
import Foundation

@MainActor
public final class Executor {
    private static let codes: [String: CGKeyCode] = [
        "a":0,"s":1,"d":2,"f":3,"h":4,"g":5,"z":6,"x":7,"c":8,"v":9,"b":11,"q":12,
        "w":13,"e":14,"r":15,"y":16,"t":17,"1":18,"2":19,"3":20,"4":21,"6":22,
        "5":23,"=":24,"9":25,"7":26,"-":27,"8":28,"0":29,"]":30,"o":31,"u":32,
        "[":33,"i":34,"p":35,"return":36,"enter":36,"l":37,"j":38,"'":39,"k":40,
        ";":41,"\\":42,",":43,"/":44,"n":45,"m":46,".":47,"tab":48,"space":49,
        "spacebar":49,"`":50,"delete":51,"backspace":51,"escape":53,"esc":53,
        "command":55,"cmd":55,"meta":55,"super":55,"shift":56,"option":58,"alt":58,
        "ctrl":59,"control":59,"fn":63,"f5":96,"f6":97,"f7":98,"f3":99,"f8":100,
        "f9":101,"f11":103,"f10":109,"f12":111,"home":115,"pageup":116,"forwarddelete":117,
        "f4":118,"end":119,"f2":120,"pagedown":121,"f1":122,"left":123,"right":124,
        "down":125,"up":126,
    ]
    private static let flags: [CGKeyCode: CGEventFlags] = [
        55:.maskCommand, 56:.maskShift, 58:.maskAlternate, 59:.maskControl, 63:.maskSecondaryFn
    ]
    public static let eventTag: Int64 = 0x4e454f
    private let emit: (CGEvent) -> Void
    private let allowed: () -> Bool
    private var held = [CGKeyCode]()
    private var leftDown = false
    private var lastMouse: CGPoint = .zero

    public init(allowed: @escaping () -> Bool = { AXIsProcessTrusted() && CGPreflightPostEventAccess() },
                emit: @escaping (CGEvent) -> Void = { $0.post(tap: .cghidEventTap) }) {
        self.allowed = allowed
        self.emit = emit
    }

    private var modifiers: CGEventFlags {
        held.reduce([]) { $0.union(Self.flags[$1] ?? []) }
    }

    private func post(_ event: CGEvent) {
        event.setIntegerValueField(.eventSourceUserData, value: Self.eventTag)
        event.flags = modifiers
        emit(event)
    }

    private func key(_ code: CGKeyCode, down: Bool) throws {
        guard held.contains(code) != down, let event = CGEvent(keyboardEventSource: nil,
                                                              virtualKey: code, keyDown: down)
        else { throw DriveError.invalidAction }
        if down { held.append(code) } else { held.removeAll { $0 == code } }
        post(event)
    }

    private func mouse(_ type: CGEventType, _ at: CGPoint, _ button: CGMouseButton = .left,
                       _ count: Int = 1) throws {
        guard let event = CGEvent(mouseEventSource: nil, mouseType: type,
                                  mouseCursorPosition: at, mouseButton: button)
        else { throw DriveError.invalidAction }
        event.setIntegerValueField(.mouseEventClickState, value: Int64(count))
        if type == .leftMouseDragged {
            event.setIntegerValueField(.mouseEventDeltaX, value: Int64((at.x - lastMouse.x).rounded()))
            event.setIntegerValueField(.mouseEventDeltaY, value: Int64((at.y - lastMouse.y).rounded()))
        }
        if type == .leftMouseDown { leftDown = true }
        if type == .leftMouseUp { leftDown = false }
        lastMouse = at
        post(event)
    }

    public func releaseAll() {
        if leftDown { try? mouse(.leftMouseUp, lastMouse) }
        for code in held.reversed() { try? key(code, down: false) }
    }

    private func typeText(_ text: String) async throws {
        guard !text.isEmpty, text.count <= 4096 else { throw DriveError.invalidAction }
        let characters = Array(text)
        var chunks: [[UniChar]] = [[]]
        for c in characters {
            let item = Array(String(c).utf16)
            guard item.count <= 20 else { throw DriveError.invalidAction }
            if chunks[chunks.count - 1].count + item.count > 20 { chunks.append([]) }
            chunks[chunks.count - 1] += item
        }
        for chunk in chunks {
            try Task.checkCancellation()
            for down in [true, false] {
                guard let event = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: down)
                else { throw DriveError.invalidAction }
                event.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: chunk)
                post(event)
            }
            await Task.yield()
        }
    }

    public func execute(_ input: Action, in bounds: CGRect) async throws -> String {
        try Task.checkCancellation()
        guard allowed() else { throw DriveError.permissions }
        let point = try input.point(in: bounds)
        let action = input.action
        let duration = input.time ?? 0
        if action == "hold_key" || action == "wait" {
            guard duration > 0, duration <= 10 else { throw DriveError.invalidAction }
        }
        switch action {
        case "screenshot": return "observed"
        case "wait":
            try await Task.sleep(for: .seconds(duration))
            return "observed"
        case "type":
            guard let text = input.text, held.isEmpty else { throw DriveError.invalidAction }
            try await typeText(text)
        case "key", "hold_key", "key_down", "key_up":
            let codes = try (input.keys ?? []).map { name -> CGKeyCode in
                guard let code = Self.codes[name.lowercased()] else { throw DriveError.invalidAction }
                return code
            }
            guard (1...6).contains(codes.count), Set(codes).count == codes.count,
                  !codes.contains(49) || !(codes.contains(58) || held.contains(58))
            else { throw DriveError.invalidAction }
            if action == "key_down" || action == "key_up" {
                guard codes.count == 1 else { throw DriveError.invalidAction }
                try key(codes[0], down: action == "key_down")
            } else {
                guard held.allSatisfy({ !codes.contains($0) }),
                      action == "hold_key" || codes.contains(where: { Self.flags[$0] == nil })
                else { throw DriveError.invalidAction }
                // A chord is simultaneous. Modifier flags must be present on the main key event.
                let chord = codes.filter { Self.flags[$0] != nil } + codes.filter { Self.flags[$0] == nil }
                for code in chord { try key(code, down: true) }
                if action == "hold_key" { try await Task.sleep(for: .seconds(duration)) }
                for code in chord.reversed() { try key(code, down: false) }
            }
        case "scroll", "hscroll":
            guard let p = input.pixels, (-4096...4096).contains(p), p != 0,
                  let e = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2,
                                  wheel1: action == "scroll" ? Int32(p) : 0,
                                  wheel2: action == "hscroll" ? Int32(p) : 0, wheel3: 0)
            else { throw DriveError.invalidAction }
            if let point { e.location = point }
            guard bounds.contains(e.location) else { throw DriveError.invalidAction }
            post(e)
        case "mouse_move":
            guard let point else { throw DriveError.invalidAction }
            try mouse(leftDown ? .leftMouseDragged : .mouseMoved, point)
        case "left_mouse_down", "left_mouse_up":
            guard let p = point ?? CGEvent(source: nil)?.location, bounds.contains(p),
                  leftDown == (action == "left_mouse_up") else { throw DriveError.invalidAction }
            try mouse(leftDown ? .leftMouseUp : .leftMouseDown, p)
        case "left_click_drag":
            guard let point, let start = CGEvent(source: nil)?.location, bounds.contains(start), !leftDown
            else { throw DriveError.invalidAction }
            try mouse(.leftMouseDown, start)
            for i in 1...12 {
                try await Task.sleep(for: .milliseconds(5))
                let t = CGFloat(i) / 12
                try mouse(.leftMouseDragged, CGPoint(x: start.x + (point.x - start.x) * t,
                                                    y: start.y + (point.y - start.y) * t))
            }
            try mouse(.leftMouseUp, point)
        case "left_click", "right_click", "middle_click", "double_click", "triple_click":
            guard let point, !leftDown else { throw DriveError.invalidAction }
            let count = action == "double_click" ? 2 : action == "triple_click" ? 3 : 1
            let button: CGMouseButton = action == "right_click" ? .right : action == "middle_click" ? .center : .left
            try mouse(.mouseMoved, point)
            for i in 1...count {
                if i > 1 { try await Task.sleep(for: .milliseconds(35)) }
                try mouse(button == .left ? .leftMouseDown : button == .right ? .rightMouseDown : .otherMouseDown, point, button, i)
                try mouse(button == .left ? .leftMouseUp : button == .right ? .rightMouseUp : .otherMouseUp, point, button, i)
            }
        default: throw DriveError.invalidAction
        }
        return "posted"
    }
}
