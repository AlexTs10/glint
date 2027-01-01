import AppKit
import Carbon.HIToolbox
import DriveCore

@MainActor
private final class Pill: NSPanel {
    let titleField = NSTextField(labelWithString: "")
    let detail = NSTextField(wrappingLabelWithString: "")
    let stop = NSButton(title: "Stop", target: nil, action: nil)
    private let emblem = NSImageView()

    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 390, height: 66),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        backgroundColor = .clear
        isOpaque = false
        hasShadow = true
        level = .floating
        hidesOnDeactivate = false
        isMovableByWindowBackground = true
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        let surface = NSVisualEffectView()
        surface.material = .hudWindow
        surface.blendingMode = .behindWindow
        surface.state = .active
        surface.appearance = NSAppearance(named: .darkAqua)
        surface.wantsLayer = true
        surface.layer?.cornerRadius = 21
        surface.layer?.cornerCurve = .continuous
        surface.layer?.masksToBounds = true
        surface.layer?.borderWidth = 1
        surface.layer?.borderColor = NSColor.white.withAlphaComponent(0.18).cgColor
        contentView = surface
        emblem.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "Neo")
        emblem.symbolConfiguration = .init(pointSize: 20, weight: .semibold)
        emblem.contentTintColor = NSColor(srgbRed: 1, green: 0.41, blue: 0.21, alpha: 1)
        titleField.font = .systemFont(ofSize: 14, weight: .semibold)
        titleField.textColor = .white
        detail.font = .systemFont(ofSize: 12.5)
        detail.textColor = NSColor.white.withAlphaComponent(0.76)
        detail.maximumNumberOfLines = 5
        detail.lineBreakMode = .byTruncatingTail
        stop.bezelStyle = .rounded
        stop.controlSize = .small
        for view in [emblem, titleField, detail, stop] { surface.addSubview(view) }
    }

    func show(_ title: String, _ description: String, active: Bool) {
        let recent = isVisible ? frame : nil
        let display = NSScreen.screens.first?.visibleFrame ?? .zero
        titleField.stringValue = title
        detail.stringValue = description
        detail.toolTip = description
        let width: CGFloat = description.count > 70 ? 470 : 390
        let textWidth = width - 135
        detail.preferredMaxLayoutWidth = textWidth
        let textHeight = min(80, max(17, detail.sizeThatFits(NSSize(width: textWidth, height: 1000)).height))
        let height = 50 + textHeight
        let x = (recent?.midX ?? display.midX) - width / 2
        let y = (recent?.maxY ?? display.maxY - 12) - height
        setFrame(NSRect(x: x, y: y, width: width, height: height), display: true)
        emblem.frame = NSRect(x: 16, y: height / 2 - 13, width: 26, height: 26)
        titleField.frame = NSRect(x: 54, y: height - 33, width: textWidth, height: 20)
        detail.frame = NSRect(x: 54, y: 12, width: textWidth, height: textHeight + 1)
        stop.title = active ? "Stop" : "Close"
        stop.frame = NSRect(x: width - 76, y: height / 2 - 13, width: 64, height: 26)
        orderFrontRegardless()
    }
}

@main
@MainActor
final class App: NSObject, NSApplicationDelegate {
    private let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let pill = Pill()
    private let toggleItem = NSMenuItem(title: "Start Drive", action: #selector(toggle), keyEquivalent: "")
    private var drive: Drive?
    private var hotkey: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private var globalEvents: Any?
    private var localEvents: Any?
    private var escape: TimeInterval = -1

    static func main() {
        let application = NSApplication.shared
        application.setActivationPolicy(.accessory)
        let delegate = App()
        application.delegate = delegate
        withExtendedLifetime(delegate) { application.run() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        toggleItem.target = self
        menu.addItem(toggleItem)
        menu.addItem(withTitle: "Check Permissions…", action: #selector(access), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit SkydiveNeo", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        status.menu = menu
        pill.stop.target = self
        pill.stop.action = #selector(close)
        mark(false)
        let registered = shortcuts()
        pill.show("Neo is ready", registered ? "Press ⌥ Space to start Drive" : "Shortcut busy. Start Drive from the menu bar.", active: false)
    }

    private func mark(_ active: Bool) {
        let name = active ? "waveform.circle.fill" : "waveform.circle"
        status.button?.image = NSImage(systemSymbolName: name, accessibilityDescription: "Skydive Neo")
        status.button?.contentTintColor = active ? .systemOrange : nil
        toggleItem.title = active ? "Stop Drive    ⌥ Space" : "Start Drive    ⌥ Space"
    }

    @objc private func toggle() {
        if let drive { drive.stop(); return }
        let session = Drive(update: { [weak self] title, text in
            self?.pill.show(title, text, active: true)
        }, finish: { [weak self] message in
            guard let self else { return }
            drive = nil
            mark(false)
            if message.isEmpty { pill.orderOut(nil) }
            else { pill.show("Drive stopped", message, active: false) }
        })
        drive = session
        mark(true)
        session.start()
    }

    @objc private func close() {
        drive?.stop()
        pill.orderOut(nil)
    }

    @objc private func access() {
        Task {
            if await Access.openMissing(), drive == nil {
                pill.show("Permissions granted", "Start Drive from the Neo menu", active: false)
            }
        }
    }

    private func onKey(_ event: NSEvent) {
        guard event.keyCode == kVK_Escape, !event.isARepeat,
              event.cgEvent?.getIntegerValueField(.eventSourceUserData) != Executor.eventTag else { return }
        if event.timestamp - escape < 0.5 {
            escape = -1
            close()
        } else { escape = event.timestamp }
    }

    private func shortcuts() -> Bool {
        globalEvents = NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { [weak self] in self?.onKey($0) }
        localEvents = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] in self?.onKey($0); return $0 }
        var press = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let installed = InstallEventHandler(GetApplicationEventTarget(), { _, event, opaque in
            guard let opaque, let event else { return OSStatus(eventNotHandledErr) }
            var key = EventHotKeyID()
            let status = GetEventParameter(event, EventParamName(kEventParamDirectObject),
                                           EventParamType(typeEventHotKeyID), nil,
                                           MemoryLayout<EventHotKeyID>.size, nil, &key)
            guard status == noErr, key.signature == 0x4e454f44 else { return OSStatus(eventNotHandledErr) }
            let app = Unmanaged<App>.fromOpaque(opaque).takeUnretainedValue()
            Task { @MainActor in app.toggle() }
            return noErr
        }, 1, &press, Unmanaged.passUnretained(self).toOpaque(), &handler)
        let id = EventHotKeyID(signature: 0x4e454f44, id: 1)
        return installed == noErr && RegisterEventHotKey(UInt32(kVK_Space), UInt32(optionKey), id,
                                                           GetApplicationEventTarget(), 0, &hotkey) == noErr
    }

    func applicationWillTerminate(_ notification: Notification) {
        drive?.stop()
        if let hotkey { UnregisterEventHotKey(hotkey) }
        if let handler { RemoveEventHandler(handler) }
        if let globalEvents { NSEvent.removeMonitor(globalEvents) }
        if let localEvents { NSEvent.removeMonitor(localEvents) }
    }
}
