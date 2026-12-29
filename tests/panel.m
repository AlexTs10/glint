#import "../bar.m"

// Send only to this test process. No system input, screen capture or AX grants.
static void pressShortcut(void) {
    EventRef event;
    EventHotKeyID identifier = {'Glnt', 1};
    assert(CreateEvent(NULL, kEventClassKeyboard, kEventHotKeyPressed, 0,
                       kEventAttributeNone, &event) == noErr);
    assert(SetEventParameter(event, kEventParamDirectObject, typeEventHotKeyID,
                             sizeof(identifier), &identifier) == noErr);
    assert(SendEventToEventTarget(event, GetApplicationEventTarget()) == noErr);
    ReleaseEvent(event);
}

static void pump(double seconds) {
    NSDate *end = [NSDate dateWithTimeIntervalSinceNow:seconds];
    while (end.timeIntervalSinceNow > 0) {
        NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:end
                                               inMode:NSDefaultRunLoopMode dequeue:YES];
        // The panel can be key while the user is working. Only the test's
        // direct editor calls should populate or submit its synthetic requests.
        if (event && event.type != NSEventTypeKeyDown && event.type != NSEventTypeKeyUp &&
            event.type != NSEventTypeLeftMouseDown && event.type != NSEventTypeLeftMouseUp)
            [NSApp sendEvent:event];
        [NSApp updateWindows];
    }
}

static void render(NSView *view, NSString *file) {
    if (!getenv("GLINT_TEST_IMAGES")) return;
    [view displayIfNeeded];
    NSBitmapImageRep *bitmap = [view bitmapImageRepForCachingDisplayInRect:view.bounds];
    [view cacheDisplayInRect:view.bounds toBitmapImageRep:bitmap];
    NSData *image = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    assert([image writeToFile:file atomically:YES]);
}

static void input(Glint *app, NSString *text) {
    NSTextView *editor = (NSTextView *)app.field.currentEditor;
    assert(editor != nil);
    [editor selectAll:nil];
    [editor insertText:text replacementRange:editor.selectedRange];
    assert([app.field.stringValue isEqual:text]);
}

static void waitForWorker(Glint *app) {
    for (int i = 0; i < 120 && app.worker; i++) pump(.05);
    assert(!app.worker);
}

@interface GlintVoice (Test)
- (void)transcript:(NSString *)text final:(BOOL)final;
@end

#import "session.h"
#import "controls.h"
#import "perception.h"
#import "planner_extra.h"
#import "conversation.h"
#import "navigation.h"

static void testVoice(void) {
    GlintVoice *voice = [SimulatedVoice new];
    __block int submitted = 0;
    __block NSString *words;
    voice.changed = ^(NSString *text, NSString *status) { words = text; };
    voice.submit = ^{ submitted++; };
    // Exercise the same recognizer callbacks without starting the microphone.
    [voice start];
    [voice transcript:@"find" final:NO];
    [voice transcript:@"find Share" final:YES];
    pump(.08);
    assert([words isEqual:@"find Share"] && submitted == 1 && voice.active);
    [voice transcript:@"find" final:NO];
    pump(.40);
    [voice transcript:@"find Share" final:NO];
    pump(.40);
    assert(submitted == 1 && voice.active);
    pump(.40);
    assert(submitted == 2 && voice.active);
    [voice transcript:@"send early" final:NO];
    [voice submitPhrase];
    pump(.76);
    assert(submitted == 3 && voice.active);
    [voice transcript:@"cancel" final:YES];
    [voice stop];
    pump(.08);
    assert(submitted == 3 && !voice.active);
}


// Never pass a real app or its labels to the worker or the live planner.
@interface TestGlint : Glint
@end
@implementation TestGlint
- (void)targetCurrentApp { self.target = nil; }
// Accept synthetic shortcut events without taking the global shortcut.
- (void)registerShortcut {
    EventTypeSpec spec = {kEventClassKeyboard, kEventHotKeyPressed};
    EventHandlerRef handler = NULL;
    assert(InstallEventHandler(GetApplicationEventTarget(), hotkey, 1, &spec,
        (__bridge void *)self, &handler) == noErr);
    self.handler = handler;
    self.shortcut = @"⌥ Space";
}
// Switching focus on the host should not interrupt the test worker.
- (void)windowDidResignKey:(NSNotification *)note {}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        if (getenv("GLINT_TEST_HEADLESS")) {
            [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
            testControls();
            testInputRecovery();
            testNavigation();
            testBinding();
            testWindowRequests();
            if (getenv("GLINT_TEST_VISION")) testLiveVision();
            if (getenv("GLINT_TEST_CODEX")) testLiveNavigation();
            testPlannerExtra();
            return 0;
        }
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        if (argc == 5 && !strcmp(argv[1], "--task")) return driveSample();
        [NSUserDefaults.standardUserDefaults registerDefaults:@{@"UseCodex":@NO, @"DisableLocalSuggestions":@(!getenv("GLINT_TEST_JEV"))}];
        Glint *app = [TestGlint new];
        NSApp.delegate = app;
        [NSApp finishLaunching];
        pump(.2);
        if (app.globalMonitor) {
            [NSEvent removeMonitor:app.globalMonitor];
            app.globalMonitor = nil;
        }
        app.executable = [NSURL fileURLWithPath:@(argv[1])];
        assert(app.panel.visible && app.panel.keyWindow && app.field.currentEditor);
        assert(!app.key && app.handler);
        NSLog(@"Shortcut %@", app.shortcut);
        app.panel.appearance = [NSAppearance appearanceNamed:NSAppearanceNameAqua];
        pump(.1);
        render(app.panel.contentView, @"light.png");
        GlintVoice *real = app.voice;
        SimulatedVoice *mic = [SimulatedVoice new];
        mic.changed = real.changed;
        mic.submit = real.submit;
        app.voice = mic;
        assert(!mic.active);
        input(app, @"Keep this draft");
        pressShortcut();
        assert(app.panel.visible && mic.active);
        pressShortcut();
        assert(!mic.active && [app.command isEqual:@"Keep this draft"]);
        [app hide];
        CFTimeInterval start = CACurrentMediaTime();
        pressShortcut();
        assert(app.panel.keyWindow && app.field.currentEditor && mic.active);
        NSLog(@"Warm voice shortcut to key window %.2f ms", (CACurrentMediaTime()-start)*1000);
        [mic transcript:@"Do not submit" final:NO];
        pressShortcut();
        pump(.76);
        assert(!mic.active && !app.worker && [app.command isEqual:@"Do not submit"]);
        [app fold];
        assert(app.compact && app.panel.visible);
        render(app.panel.contentView, @"compact.png");
        pressShortcut();
        assert(!app.compact && mic.active);
        pressShortcut();
        [app hide];
        [app show];
        assert(!mic.active);
        app.voice = real;
        for (NSString *title in @[@"Background", @"Drive", @"Guide", @"Preview", @"Continuous Voice"])
            assert(![app.status.menu itemWithTitle:title]);
        input(app, @"Find the Share button and copy the link");
        assert(app.submit.enabled);
        app.panel.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
        pump(.15);
        render(app.panel.contentView, @"dark.png");
        [(NSTextView *)app.field.currentEditor doCommandBySelector:@selector(insertNewline:)];
        waitForWorker(app);
        // No keyword bypass. With no Codex and no bound window, the old
        // hardwired Share → Copy Link example must not make its own plan.
        assert([app.note.stringValue containsString:@"Use Codex"] && !app.steps.count);
        render(app.panel.contentView, @"warning.png");
        input(app, @"demo");
        assert(app.note.hidden);
        [app.submit performClick:nil];
        assert(app.worker);
        [(NSTextView *)app.field.currentEditor doCommandBySelector:@selector(cancelOperation:)];
        assert(!app.worker && !app.panel.visible);
        [app show];
        assert(!app.command.length && !app.voice.active);
        input(app, @"help");
        [app runCommand];
        pump(.15);
        assert([app.note.stringValue containsString:@"demo"]);
        [app demo];
        pump(.68);
        assert(app.worker);
        render(app.panel.contentView, @"working.png");
        waitForWorker(app);
        NSLog(@"Demo status %@, steps %@", app.note.stringValue, app.steps);
        assert(app.panel.visible && [app.note.stringValue containsString:@"Demo complete"]);
        assert(app.steps.count == 2 && app.currentStep == 1);
        // A permission change must never replay a pending command.
        [app show];
        input(app, @"Click Share");
        [app reportAccess:NO];
        assert(!app.settings.hidden && !app.worker && [app.command isEqual:@"Click Share"]);
        [app reportAccess:YES];
        assert(app.settings.hidden && !app.worker && [app.command isEqual:@"Click Share"]);
        assert([app.note.stringValue containsString:@"press Return"]);
        testVoice();
        testControls();
        testPerception();
        testPlannerExtra();
        testInputRecovery();
        testNavigation();
        testConversation(app);
        testPlanner(app);
        testDecider(app);
        testSession(app);
        [app applicationWillTerminate:[NSNotification notificationWithName:NSApplicationWillTerminateNotification object:NSApp]];
        puts("Panel tests passed.");
    }
}
