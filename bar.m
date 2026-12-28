#import <AppKit/AppKit.h>
#import <Carbon/Carbon.h>
#import <QuartzCore/QuartzCore.h>

#import "mark.h"
#import "watch.h"
#import "review.h"

@interface GlintPanel : NSPanel
@end
@implementation GlintPanel
- (BOOL)canBecomeKeyWindow { return YES; }
- (BOOL)canBecomeMainWindow { return NO; }

// A nonactivating panel can't rely on the foreground app's Edit menu.
- (BOOL)performKeyEquivalent:(NSEvent *)event {
    NSEventModifierFlags mods = event.modifierFlags & NSEventModifierFlagDeviceIndependentFlagsMask;
    if (mods == NSEventModifierFlagCommand || mods == (NSEventModifierFlagCommand | NSEventModifierFlagShift)) {
        NSString *key = event.charactersIgnoringModifiers.lowercaseString;
        NSDictionary *commands = @{@"a":@"selectAll:", @"x":@"cut:", @"c":@"copy:", @"v":@"paste:"};
        if ([key isEqual:@"z"]) {
            NSUndoManager *undo = self.firstResponder.undoManager;
            if (mods & NSEventModifierFlagShift) [undo redo]; else [undo undo];
            return YES;
        }
        if ([key isEqual:@"d"]) { [NSApp sendAction:NSSelectorFromString(@"dictate") to:self.delegate from:self]; return YES; }
        if ([key isEqual:@"q"]) { [NSApp terminate:nil]; return YES; }
        if (commands[key] && mods == NSEventModifierFlagCommand)
            return [NSApp sendAction:NSSelectorFromString(commands[key]) to:self.firstResponder from:self];
    }
    return [super performKeyEquivalent:event];
}
@end

#import "voice.h"
#import "planner.h"
#import "decision.h"

@interface Glint : NSObject <NSApplicationDelegate, NSWindowDelegate, NSTextFieldDelegate, NSMenuDelegate>
@property(strong) GlintPanel *panel;
@property(strong) NSStatusItem *status;
@property(strong) NSTextField *field, *note;
@property(strong) NSButton *submit, *settings, *mic, *approve, *expand, *options;
@property(strong) NSTask *worker;
@property(strong) GlintWatch *watch;
@property(strong) NSMenuItem *watchItem, *imageItem, *codexItem;
@property(strong) GlintPlanner *planner;
@property(strong) GlintDecider *decider;
@property(strong) NSMenuItem *localItem, *accessItem;
@property BOOL returningFromSettings;
@property(copy) NSArray<NSString *> *candidates;
@property(copy) NSString *candidateApp;
@property NSUInteger speechSession, partialRevision;
@property CFTimeInterval submittedAt, planningAt;
@property(strong) NSFileHandle *channel;
@property(strong) dispatch_source_t source;
@property(strong) NSMutableData *incoming;
@property(strong) NSMutableArray<NSString *> *steps;
@property(strong) NSURL *executable;
@property(strong) NSRunningApplication *target;
@property(strong) GlintVoice *voice;
@property(strong) id globalMonitor;
@property(copy) NSString *mode, *taskMode;
@property BOOL compact, inMenu, reviewing;
@property NSInteger currentStep;
@property NSTimeInterval escapeTime;
@property EventHotKeyRef key;
@property EventHandlerRef handler;
@property(copy) NSString *shortcut;
- (void)toggle;
- (void)runCommand;
- (void)dictate;
@end

static NSImage *glyph(NSString *name, CGFloat size) {
    NSImage *symbol = [NSImage imageWithSystemSymbolName:name accessibilityDescription:nil];
    return [symbol imageWithSymbolConfiguration:
        [NSImageSymbolConfiguration configurationWithPointSize:size weight:NSFontWeightMedium]];
}

static OSStatus hotkey(EventHandlerCallRef next, EventRef event, void *context) {
    EventHotKeyID key;
    if (GetEventParameter(event, kEventParamDirectObject, typeEventHotKeyID, NULL,
                          sizeof(key), NULL, &key) != noErr ||
        key.signature != 'Glnt' || key.id != 1) return eventNotHandledErr;
    [(__bridge Glint *)context toggle];
    return noErr;
}

@implementation Glint
- (void)registerShortcut {
    EventTypeSpec spec = {kEventClassKeyboard, kEventHotKeyPressed};
    EventTargetRef target = GetApplicationEventTarget();
    if (InstallEventHandler(target, hotkey, 1, &spec, (__bridge void *)self, &_handler)) return;
    EventHotKeyID identifier = {'Glnt', 1};
    if (!RegisterEventHotKey(kVK_Space, optionKey, identifier, target, 0, &_key))
        self.shortcut = @"⌥ Space";
    else if (!RegisterEventHotKey(kVK_Space, controlKey | optionKey, identifier, target, 0, &_key))
        self.shortcut = @"⌃⌥ Space";
}

- (void)buildMenu {
    self.status = [NSStatusBar.systemStatusBar statusItemWithLength:NSSquareStatusItemLength];
    self.status.button.image = wing(17, YES);
    self.status.button.toolTip = @"Glint";
    [self.status.button setAccessibilityLabel:@"Glint"];
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"Glint"];
    NSString *title = self.shortcut ? [@"Show Glint     " stringByAppendingString:self.shortcut] : @"Show Glint";
    [menu addItemWithTitle:title action:@selector(show) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"Try Share Demo" action:@selector(demo) keyEquivalent:@""].target = self;
    self.watchItem = [menu addItemWithTitle:@"Watch Specific Window…" action:@selector(toggleWatch) keyEquivalent:@""];
    self.watchItem.target = self;
    self.imageItem = [menu addItemWithTitle:@"Include Watched Window in Codex Requests" action:@selector(toggleImage) keyEquivalent:@""];
    self.imageItem.target = self;
    self.imageItem.hidden = YES;
    [menu addItem:NSMenuItem.separatorItem];
    NSArray *names = @[@"Background", @"Drive", @"Guide", @"Preview"];
    for (NSString *name in names) {
        NSMenuItem *item = [menu addItemWithTitle:name action:@selector(changeMode:) keyEquivalent:@""];
        item.target = self;
        item.representedObject = name.lowercaseString;
        item.state = [item.representedObject isEqual:self.mode] ? NSControlStateValueOn : NSControlStateValueOff;
    }
    [menu addItem:NSMenuItem.separatorItem];
    self.localItem = [menu addItemWithTitle:@"Local suggestions" action:@selector(toggleLocal) keyEquivalent:@""];
    self.localItem.target = self;
    self.localItem.state = ![NSUserDefaults.standardUserDefaults boolForKey:@"DisableLocalSuggestions"];
    self.codexItem = [menu addItemWithTitle:@"Use Codex" action:@selector(configure) keyEquivalent:@""];
    self.codexItem.target = self;
    self.codexItem.state = [NSUserDefaults.standardUserDefaults boolForKey:@"UseCodex"];
    menu.delegate = self;
    self.accessItem = [menu addItemWithTitle:@"Accessibility Settings…" action:@selector(openSettings) keyEquivalent:@""];
    self.accessItem.target = self;
    [menu addItemWithTitle:@"Show Glint in Finder" action:@selector(revealApp) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"Quit Glint" action:@selector(terminate:) keyEquivalent:@"q"].target = NSApp;
    self.status.menu = menu;
}
- (void)changeMode:(NSMenuItem *)item {
    [self cancelWork];
    self.mode = item.representedObject;
    for (NSMenuItem *option in self.status.menu.itemArray)
        if (option.representedObject) option.state = option == item;
    [self show];
    NSDictionary *hints = @{
        @"background":@"Works in the selected app without moving your pointer.",
        @"drive":@"Moves your pointer after approval. Move it to interrupt.",
        @"guide":@"Points to controls. No clicks or typing.",
        @"preview":@"Shows the plan without performing it."
    };
    [self message:hints[self.mode] settings:NO];
}
- (void)menu {
    self.inMenu = YES;
    [self.status.menu popUpMenuPositioningItem:nil atLocation:NSMakePoint(0,-5) inView:self.options];
    self.inMenu = NO;
}
- (void)setCodexEnabled:(BOOL)enabled {
    [NSUserDefaults.standardUserDefaults setBool:enabled forKey:@"UseCodex"];
    self.codexItem.state = enabled;
    self.imageItem.hidden = !self.watch || !enabled;
    if (!enabled) self.imageItem.state = NSControlStateValueOff;
}

- (BOOL)askCodex {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"Use your Codex sign-in?";
    alert.informativeText = @"Codex plans actions and handles uncertain requests. It receives the submitted text, app name, up to 150 control labels and any local suggestion. This uses your ChatGPT allowance. Screenshots are off unless you enable them separately. You can change this in the Glint menu.";
    [alert addButtonWithTitle:@"Use Codex"];
    [alert addButtonWithTitle:@"Keep Local"];
    self.inMenu = YES;
    [NSApp activate];
    BOOL enabled = [alert runModal] == NSAlertFirstButtonReturn;
    self.inMenu = NO;
    [self setCodexEnabled:enabled];
    return enabled;
}

- (void)configure {
    [self cancelWork];
    if (self.codexItem.state) [self setCodexEnabled:NO];
    else [self askCodex];
    [self show];
    [self message:self.codexItem.state ? @"Codex enabled for natural requests." : @"Codex off. Local guidance only." settings:NO];
}

- (void)toggleLocal {
    [self cancelWork];
    self.localItem.state = !self.localItem.state;
    [NSUserDefaults.standardUserDefaults setBool:!self.localItem.state forKey:@"DisableLocalSuggestions"];
    if (self.localItem.state) [self.decider start];
    else {
        [self.decider stop];
        self.localItem.title = @"Local suggestions";
    }
}

- (void)warmCodex {
    if (!self.codexItem.state || (self.planner && !self.planner.cancelled)) return;
    self.planner = [GlintPlanner new];
    [self.planner prepare];
}

- (void)closePlanner {
    [self.planner cancel];
    self.planner = nil;
}

- (NSButton *)button:(NSString *)icon label:(NSString *)title action:(SEL)action {
    NSButton *b = [NSButton buttonWithImage:glyph(icon, 17) target:self action:action];
    b.bordered = NO;
    b.toolTip = title;
    [b setAccessibilityLabel:title];
    b.wantsLayer = YES;
    [self.panel.contentView addSubview:b];
    return b;
}

- (void)buildPanel {
    self.panel = [[GlintPanel alloc] initWithContentRect:NSMakeRect(0,0,520,62)
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    self.panel.title = @"Glint";
    self.panel.delegate = self;
    self.panel.hidesOnDeactivate = NO;
    self.panel.level = NSFloatingWindowLevel;
    self.panel.opaque = NO;
    self.panel.backgroundColor = NSColor.clearColor;
    self.panel.hasShadow = YES;
    self.panel.movableByWindowBackground = YES;
    self.panel.animationBehavior = NSWindowAnimationBehaviorNone;
    self.panel.collectionBehavior = NSWindowCollectionBehaviorMoveToActiveSpace |
                                   NSWindowCollectionBehaviorFullScreenAuxiliary |
                                   NSWindowCollectionBehaviorTransient;
    NSVisualEffectView *surface = [[NSVisualEffectView alloc] initWithFrame:self.panel.contentView.bounds];
    surface.material = NSVisualEffectMaterialPopover;
    surface.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    surface.state = NSVisualEffectStateActive;
    surface.wantsLayer = YES;
    surface.layer.cornerCurve = kCACornerCurveContinuous;
    surface.layer.masksToBounds = YES;
    surface.layer.borderWidth = 1;
    surface.layer.borderColor = [NSColor colorWithWhite:.6 alpha:.28].CGColor;
    self.panel.contentView = surface;
    self.expand = [self button:@"keyboard" label:@"Expand or minimize Glint" action:@selector(fold)];
    self.expand.image = wing(23, NO);
    self.field = [[NSTextField alloc] initWithFrame:NSZeroRect];
    self.field.bordered = NO;
    self.field.drawsBackground = NO;
    self.field.focusRingType = NSFocusRingTypeNone;
    self.field.usesSingleLineMode = YES;
    self.field.cell.scrollable = YES;
    self.field.font = [NSFont systemFontOfSize:18];
    self.field.delegate = self;
    self.field.maximumNumberOfLines = 1;
    [self.field setAccessibilityLabel:@"Ask Glint"];
    [surface addSubview:self.field];
    self.mic = [self button:@"mic" label:@"Dictate a task (⌘D)" action:@selector(dictate)];
    self.options = [self button:@"ellipsis" label:@"Modes and settings" action:@selector(menu)];
    self.submit = [self button:@"arrow.up" label:@"Run task" action:@selector(submitOrStop)];
    self.note = [NSTextField labelWithString:@""];
    self.note.font = [NSFont systemFontOfSize:13 weight:NSFontWeightMedium];
    self.note.textColor = NSColor.secondaryLabelColor;
    self.note.lineBreakMode = NSLineBreakByTruncatingTail;
    [surface addSubview:self.note];
    self.settings = [NSButton buttonWithTitle:@"Open Settings…" target:self action:@selector(openSettings)];
    self.settings.hidden = YES;
    [surface addSubview:self.settings];
    self.approve = [NSButton buttonWithTitle:@"Confirm Click" target:self action:@selector(confirm)];
    self.approve.hidden = YES;
    self.approve.bezelColor = ink();
    [surface addSubview:self.approve];
}

- (NSString *)command {
    return [self.field.stringValue stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
}
- (NSString *)appName {
    return self.watch.name ?: self.target.localizedName ?: @"this app";
}

- (void)layout {
    BOOL small = self.compact;
    BOOL hasAction = !self.approve.hidden || !self.settings.hidden;
    BOOL status = self.note.stringValue.length && !small;
    CGFloat height = small ? 44 : (status ? 99 : 62);
    CGFloat lines = 20;
    self.note.lineBreakMode = self.reviewing ? NSLineBreakByCharWrapping : NSLineBreakByTruncatingTail;
    self.note.maximumNumberOfLines = self.reviewing ? 0 : 1;
    NSRect frame = self.panel.frame;
    NSScreen *screen = self.panel.screen ?: NSScreen.mainScreen;
    NSRect bounds = screen.visibleFrame;
    CGFloat width = MIN(NSWidth(bounds)-20, small ? (self.worker ? 340 : 166) : 528);
    if (self.reviewing && !small) {
        CGFloat wrap = MAX(80, width - 175);
        NSRect area = [self.note.stringValue boundingRectWithSize:NSMakeSize(wrap, CGFLOAT_MAX)
            options:NSStringDrawingUsesLineFragmentOrigin | NSStringDrawingUsesFontLeading
            attributes:@{NSFontAttributeName:self.note.font}];
        lines = MAX(20, ceil(NSHeight(area))+5);
        height += lines-20;
    }
    NSRect next = NSMakeRect(round(NSMidX(frame)-width/2), NSMaxY(frame)-height, width, height);
    next.origin.x = MAX(NSMinX(bounds), MIN(NSMaxX(bounds)-width, next.origin.x));
    next.origin.y = MAX(NSMinY(bounds), MIN(NSMaxY(bounds)-height, next.origin.y));
    if (!NSEqualRects(frame, next)) [self.panel setFrame:next display:YES];
    self.panel.contentView.layer.cornerRadius = small ? 22 : 24;
    CGFloat y = height - (small ? 22 : 31);
    self.expand.frame = NSMakeRect(small ? 6 : 12,y-17,34,34);
    self.options.frame = NSMakeRect(small ? 42 : width-121,y-16,32,32);
    self.mic.frame = NSMakeRect(width-84,y-17,34,34);
    self.submit.frame = NSMakeRect(width-46,y-17,34,34);
    self.submit.layer.cornerRadius = 17;
    self.field.frame = NSMakeRect(53,y-12,width-179,25);
    self.field.hidden = small;
    self.options.hidden = small && self.worker;
    self.note.hidden = small ? !self.worker : !status;
    self.note.frame = small ? NSMakeRect(44,12,width-137,20) : NSMakeRect(21,13,width-(hasAction ? 164 : 43),lines);
    self.settings.frame = self.approve.frame = NSMakeRect(width-143,9,130,31);
}

- (void)message:(NSString *)text settings:(BOOL)settings {
    self.note.stringValue = text ?: @"";
    self.note.toolTip = text;
    self.settings.hidden = !settings;
    self.approve.hidden = YES;
    if (settings) self.compact = NO;
    [self layout];
    if (text.length) NSAccessibilityPostNotification(self.note, NSAccessibilityValueChangedNotification);
}

- (void)refresh {
    BOOL busy = self.worker != nil;
    BOOL active = busy || self.command.length || self.voice.active;
    self.mic.image = glyph(self.voice.active ? @"mic.fill" : @"mic", 18);
    self.mic.contentTintColor = self.voice.active ? ink() : NSColor.labelColor;
    self.submit.enabled = active || self.compact;
    self.submit.image = glyph(busy ? @"stop.fill" : (self.compact ? @"keyboard" : @"arrow.up"), busy ? 13 : 17);
    self.submit.toolTip = busy ? @"Stop task" : (self.compact ? @"Type a request" : @"Run task");
    [self.submit setAccessibilityLabel:self.submit.toolTip];
    self.submit.layer.backgroundColor = (active ? ink() : [NSColor colorWithWhite:.5 alpha:.14]).CGColor;
    self.submit.contentTintColor = active ? NSColor.whiteColor : NSColor.secondaryLabelColor;
    [self layout];
}

- (void)closeChannel {
    if (self.source) {
        dispatch_source_cancel(self.source);
        self.source = nil;
    } else {
        [self.channel closeFile];
    }
    self.channel = nil;
    self.reviewing = NO;
    self.approve.hidden = YES;
}

- (void)endSuggestions {
    self.speechSession++;
    self.partialRevision++;
    self.candidates = nil;
    self.candidateApp = nil;
}

- (void)cancelWork {
    [self endSuggestions];
    [self.decider forget];
    [self closePlanner];
    [self.voice stop];
    [self closeChannel];
    NSTask *task = self.worker;
    self.worker = nil;
    if (task.running) [task terminate];
    self.steps = nil;
    [self refresh];
}

- (void)stopTask {
    [self cancelWork];
    self.compact = NO;
    [self message:@"Stopped. You can give another instruction." settings:NO];
    [self refresh];
    [self.field selectText:nil];
}

- (void)hide {
    [self cancelWork];
    [self.panel orderOut:nil];
    [self.field abortEditing];
    self.field.stringValue = @"";
    self.note.stringValue = @"";
    self.note.toolTip = nil;
    self.target = nil;
}

- (void)targetCurrentApp {
    NSRunningApplication *front = NSWorkspace.sharedWorkspace.frontmostApplication;
    if (front.processIdentifier != getpid()) self.target = front;
    NSString *prompt = [NSString stringWithFormat:@"Ask Glint in %@…", self.appName];
    self.field.placeholderAttributedString = [[NSAttributedString alloc] initWithString:prompt
        attributes:@{NSForegroundColorAttributeName:NSColor.secondaryLabelColor, NSFontAttributeName:self.field.font}];
}

- (void)show {
    BOOL opening = !self.panel.visible;
    if (!self.worker && !self.voice.active) [self targetCurrentApp];
    self.compact = NO;
    if (opening) {
        NSScreen *screen = NSScreen.mainScreen;
        for (NSScreen *s in NSScreen.screens)
            if (NSPointInRect(NSEvent.mouseLocation, s.frame)) { screen = s; break; }
        NSRect bounds = screen.visibleFrame;
        [self.panel setFrame:NSMakeRect(round(NSMidX(bounds)-264), NSMaxY(bounds)-82,528,62) display:NO];
        [self message:nil settings:NO];
        if (!self.shortcut) [self message:@"Shortcut unavailable. Use the Glint menu to reopen." settings:NO];
        else if (![self.shortcut isEqual:@"⌥ Space"]) [self message:@"⌥ Space is taken. Use ⌃⌥ Space for Glint." settings:NO];
    }
    if (self.returningFromSettings) {
        self.returningFromSettings = NO;
        [self reportAccess:AXIsProcessTrusted()];
    }
    [self refresh];
    [self.panel makeKeyAndOrderFront:nil];
    [self.panel makeFirstResponder:self.field];
    NSTextView *editor = (NSTextView *)self.field.currentEditor;
    editor.automaticQuoteSubstitutionEnabled = NO;
    editor.automaticDashSubstitutionEnabled = NO;
    editor.automaticSpellingCorrectionEnabled = NO;
    editor.insertionPointColor = ink();
    if (opening && !NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion) {
        CABasicAnimation *fade = [CABasicAnimation animationWithKeyPath:@"opacity"];
        fade.fromValue = @.74;
        fade.toValue = @1;
        fade.duration = .105;
        [self.panel.contentView.layer addAnimation:fade forKey:@"reveal"];
    }
}
- (void)fold {
    if (self.compact || self.voice.active || self.reviewing) { [self show]; return; }
    self.compact = YES;
    [self.field abortEditing];
    [self refresh];
    [self.panel resignKeyWindow];
}
- (void)toggle {
    if (self.worker || self.voice.active) { [self stopTask]; return; }
    if (self.panel.visible && !self.compact) [self hide]; else [self show];
}
- (void)windowDidResignKey:(NSNotification *)note {
    if (self.inMenu || self.compact || self.voice.active || self.reviewing || !self.panel.visible) return;
    if (self.worker && [self.taskMode isEqual:@"drive"]) { [self stopTask]; return; }
    self.compact = YES;
    [self refresh];
}
- (void)controlTextDidChange:(NSNotification *)note {
    if (self.voice.active || self.worker) [self cancelWork];
    if (!self.note.hidden) [self message:nil settings:NO];
    if (self.command.length >= 4) [self warmCodex];
    else if (!self.command.length) [self closePlanner];
    [self refresh];
}
- (BOOL)control:(NSControl *)control textView:(NSTextView *)view doCommandBySelector:(SEL)action {
    if (action == @selector(cancelOperation:)) {
        self.escapeTime = NSProcessInfo.processInfo.systemUptime;
        [self hide];
        return YES;
    }
    if (action == @selector(insertNewline:)) { [self runCommand]; return YES; }
    return NO;
}
- (void)menuWillOpen:(NSMenu *)menu {
    self.accessItem.title = AXIsProcessTrusted() ? @"Accessibility Enabled…" : @"Enable Accessibility…";
}
- (void)revealApp {
    [NSWorkspace.sharedWorkspace activateFileViewerSelectingURLs:@[NSBundle.mainBundle.bundleURL]];
}
- (void)reportAccess:(BOOL)trusted {
    if (!trusted) {
        [self message:@"Still blocked? Remove Glint, then add it again." settings:YES];
        return;
    }
    [self message:self.command.length ? @"Access enabled. Check the target app, then press Return." :
                                       @"Accessibility enabled." settings:NO];
}
- (void)openSettings {
    // Preserve the draft, but never execute it automatically after a grant.
    [self cancelWork];
    [self.panel orderOut:nil];
    self.returningFromSettings = YES;
    [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:
        @"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"]];
}
// Use one read-only snapshot for speculative hints. Submission always
// supplies the worker’s fresh snapshot before a result can be reused.
- (void)prepareSuggestions {
    if (!self.localItem.state || !self.decider.ready || [self.mode isEqual:@"preview"]) return;
    pid_t pid = self.watch ? self.watch.owner : self.target.processIdentifier;
    if (pid <= 0) return;
    uint32_t window = self.watch.windowID;
    NSUInteger session = self.speechSession;
    NSString *app = [NSRunningApplication runningApplicationWithProcessIdentifier:pid].localizedName ?: @"Preview";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSArray *labels = glintCandidateLabels(pid, window);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (session != self.speechSession || !self.voice.active || !labels.count) return;
            self.candidates = labels;
            self.candidateApp = app;
            [self suggest];
        });
    });
}

- (void)suggest {
    NSUInteger revision = ++self.partialRevision;
    NSString *words = self.command;
    if (!self.candidates.count || !words.length) return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 110*NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        if (revision != self.partialRevision || !self.voice.active) return;
        NSDictionary *context = @{@"app":self.candidateApp, @"controls":self.candidates, @"request":words};
        [self.decider predict:context guide:[self.mode isEqual:@"guide"] completion:^(NSString *target, BOOL point) {
            if (revision != self.partialRevision || !self.voice.active || !target.length) return;
            [self message:[@"Listening…   Possible target · " stringByAppendingString:target] settings:NO];
        }];
    });
}

- (void)dictate {
    if (self.voice.active) {
        [self.voice stop];
        [self endSuggestions];
        [self.decider forget];
        [self message:@"Microphone off. Press Return to submit." settings:NO];
        [self refresh];
        return;
    }
    [self cancelWork];
    [self show];
    self.field.stringValue = @"";
    [self.voice start];
    [self prepareSuggestions];
}
- (void)submitOrStop {
    if (self.worker) { [self stopTask]; return; }
    if (self.compact) { [self show]; return; }
    [self runCommand];
}
- (void)toggleImage {
    [self cancelWork];
    self.imageItem.state = self.imageItem.state == NSControlStateValueOn ? NSControlStateValueOff : NSControlStateValueOn;
    [self show];
    [self message:self.imageItem.state ? @"Codex gets one image per request until sharing stops." :
                                       @"Screenshot sharing with Codex is off." settings:NO];
}

- (void)sendPlan:(NSData *)plan error:(int32_t)error {
    int32_t count = error ?: (plan.length <= 16384 ? (int32_t)plan.length : 0);
    int socket = dup(self.channel.fileDescriptor);
    if (socket < 0) { [self stopTask]; return; }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        struct timeval deadline = {2,0};
        setsockopt(socket, SOL_SOCKET, SO_SNDTIMEO, &deadline, sizeof(deadline));
        if (glintWrite(socket, &count, sizeof(count)) && count > 0) glintWrite(socket, plan.bytes, count);
        close(socket);
    });
}

- (void)planRequest:(NSString *)context {
    NSDictionary *request = [NSJSONSerialization JSONObjectWithData:[context dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    NSTask *worker = self.worker;
    __block BOOL resolved = NO;
    GlintSuggestion finish = ^(NSString *target, BOOL point) {
        if (resolved || worker != self.worker) return;
        resolved = YES;
        [self.decider forget];
        if (point && target.length) {
            NSDictionary *plan = @{@"steps":@[@{@"action":@"find", @"target":target}]};
            [self sendPlan:[NSJSONSerialization dataWithJSONObject:plan options:0 error:nil] error:0];
            return;
        }
        NSMutableDictionary *input = request.mutableCopy;
        if (target.length) input[@"suggestedControl"] = target;
        NSData *bytes = [NSJSONSerialization dataWithJSONObject:input options:0 error:nil];
        [self askPlanner:[[NSString alloc] initWithData:bytes encoding:NSUTF8StringEncoding]];
    };
    if (!self.decider.ready || !self.localItem.state || [self.taskMode isEqual:@"preview"]) {
        finish(nil, NO);
        return;
    }
    [self.decider predict:request guide:[self.taskMode isEqual:@"guide"] completion:finish];
    // Never queue an extra slow inference in front of Codex.
    if (!resolved) dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250*NSEC_PER_MSEC),
        dispatch_get_main_queue(), ^{ finish(nil, NO); });
}

- (void)askPlanner:(NSString *)context {
    NSTask *worker = self.worker;
    if (![NSUserDefaults.standardUserDefaults objectForKey:@"UseCodex"]) {
        [self askCodex];
        if (worker != self.worker) return;
        [self show];
    }
    if (!self.codexItem.state) { [self sendPlan:nil error:-1]; return; }
    [self message:@"Planning with Codex…" settings:NO];
    [self warmCodex];
    self.planningAt = CACurrentMediaTime();
    NSData *image = self.imageItem.state && ![self.taskMode isEqual:@"preview"] ? [self.watch planningImage] : nil;
    __weak Glint *weakSelf = self;
    [self.planner plan:context image:image completion:^(NSData *plan, int32_t error) {
        Glint *app = weakSelf;
        if (!app || app.worker != worker) return;
        [app closePlanner];
        [app sendPlan:plan error:error];
    }];
}

- (void)toggleWatch {
    [self hide];
    if (self.watch) { [self.watch stop]; return; }
    GlintWatch *watch = [GlintWatch new];
    self.watch = watch;
    self.watchItem.title = @"Stop Watching";
    self.imageItem.hidden = !self.codexItem.state;
    __weak Glint *weakSelf = self;
    watch.ended = ^(NSString *error) {
        Glint *app = weakSelf;
        [app hide];
        app.watch = nil;
        app.watchItem.title = @"Watch Window…";
        app.imageItem.state = NSControlStateValueOff;
        app.imageItem.hidden = YES;
        if (error) {
            [app show];
            [app message:error settings:NO];
        }
    };
    [watch choose];
}


- (NSString *)currentLabel {
    if (self.currentStep < 0 || self.currentStep >= (NSInteger)self.steps.count) return @"";
    return self.steps[self.currentStep];
}
- (void)requestReview:(char)kind {
    if (!self.worker || !self.channel || !self.currentLabel.length) return;
    if (kind != GlintPress && kind != GlintInsert) return;
    self.reviewing = YES;
    self.compact = NO;
    NSString *check = [NSString stringWithFormat:@"%@  ·  %@", self.appName, self.currentLabel];
    [self message:check settings:NO];
    self.approve.title = kind == GlintPress ? @"Confirm Click" : @"Insert Text";
    self.approve.hidden = NO;
    [self refresh];
    [self.panel orderFrontRegardless];
}
- (void)confirm {
    if (self.approve.hidden || !self.reviewing || !self.worker || !self.channel) return;
    if (([self.taskMode isEqual:@"drive"] && self.target.processIdentifier != NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier) ||
        !glintSend(self.channel.fileDescriptor, GlintApprove)) {
        [self cancelWork];
        [self message:@"Target changed. Check the window and try again." settings:NO];
        return;
    }
    self.reviewing = NO;
    [self message:@"Applying action…" settings:NO];
}

- (void)receiveEvent:(NSString *)line {
    if (!line.length || !self.worker) return;
    NSString *value = [line substringFromIndex:1];
    switch ([line characterAtIndex:0]) {
        case 'C': [self planRequest:value]; break;
        case 'L':
            if (!self.steps.count) {
                CFTimeInterval now = CACurrentMediaTime();
                NSLog(@"Glint %@ plan ready %.0f ms after submit (Codex wait %.0f ms)",
                    self.planningAt ? @"Codex" : ([self.taskMode isEqual:@"sample"] ? @"sample" : @"local"), (now-self.submittedAt)*1000,
                    self.planningAt ? (now-self.planningAt)*1000 : 0);
                [self closePlanner];
            }
            [self.steps addObject:value];
            break;
        case 'T': [self message:value settings:NO]; break;
        case 'A':
        case 'D': {
            self.currentStep = value.integerValue;
            NSString *prefix = [line hasPrefix:@"D"] ? @"✓  " : @"";
            [self message:[NSString stringWithFormat:@"%@%ld of %lu   %@", prefix, self.currentStep+1,
                (unsigned long)self.steps.count, self.currentLabel] settings:NO];
            break;
        }
        case GlintPress:
        case GlintInsert: [self requestReview:(char)[line characterAtIndex:0]]; break;
    }
}

// Read on the main queue. A superseded worker can never present a late
// confirmation for a later task, even if its descriptor number is reused.
- (void)drain:(NSFileHandle *)handle {
    if (!handle || handle != self.channel || !self.source || dispatch_source_testcancel(self.source)) return;
    uint8_t bytes[2048];
    for (;;) {
        ssize_t n = recv(handle.fileDescriptor, bytes, sizeof(bytes), MSG_DONTWAIT);
        if (!n && self.source) dispatch_source_cancel(self.source);
        if (n <= 0) break;
        for (ssize_t i = 0; i < n; i++) {
            if (bytes[i] == '\n') {
                NSString *event = [[NSString alloc] initWithData:self.incoming encoding:NSUTF8StringEncoding];
                self.incoming.length = 0;
                [self receiveEvent:event];
            } else if (self.incoming.length < 131073) {
                [self.incoming appendBytes:bytes+i length:1];
            }
        }
    }
}

- (void)finish:(NSTask *)task {
    if (task != self.worker) return;
    [self drain:self.channel];
    [self.decider forget];
    [self closePlanner];
    self.worker = nil;
    [self closeChannel];
    self.compact = NO;
    [self refresh];
    int code = task.terminationReason == NSTaskTerminationReasonExit ? task.terminationStatus : -1;
    if (code == 0) {
        NSString *result;
        if ([self.taskMode isEqual:@"sample"]) result = @"Demo complete. Your clipboard hasn’t changed.";
        else if ([self.taskMode isEqual:@"preview"]) result = [@"Preview   " stringByAppendingString:[self.steps componentsJoinedByString:@" → "]];
        else if ([self.taskMode isEqual:@"guide"] || [self.currentLabel hasPrefix:@"find "]) result = @"Highlighted in the target window.";
        else if ([self.currentLabel.lowercaseString isEqual:@"click copy link"]) result = @"Copy Link pressed. Clipboard updated.";
        else result = [NSString stringWithFormat:@"Finished %lu %@ in %@.", (unsigned long)self.steps.count,
            self.steps.count == 1 ? @"step" : @"steps", self.appName];
        [self message:result settings:NO];
        self.field.stringValue = @"";
        [self refresh];
        return;
    }
    NSDictionary *errors = @{
        @2:@"Guide can show controls. Switch modes to enter text.",
        @3:@"Enable Glint in Accessibility. Already on? Re-add it.",
        @4:@"Target changed. Check the window and try again.",
        @5:@"Window too complex. Try a smaller window.",
        @6:@"No labelled controls in this window.",
        @7:@"No match. Try a visible button name.",
        @8:@"Several matches. Use the full button name.",
        @9:@"Place the caret in an editable field with no selection.",
        @10:@"Confirmation expired. No action was sent.",
        @11:@"Check the app. It didn’t confirm the action.",
        @12:@"Choose Use Codex in the menu to plan this request.",
        @13:@"Run codex login and sign in with ChatGPT.",
        @14:@"Check your connection and Codex usage limits.",
        @15:@"Couldn’t make a supported plan. Try a simpler task.",
        @16:@"Copy Link pressed, but the clipboard didn’t change.",
        @17:@"Bring the target app forward to see its highlight.",
        @18:@"Install the Codex CLI, then sign in with ChatGPT.",
        @19:@"Update Codex to support isolated planning.",
        @20:@"Codex timed out. Please try again.",
        @21:@"Try “find” and the name of the control."
    };
    NSString *note = errors[@(code)] ?: @"Task interrupted. Try again.";
    if (self.currentLabel.length && self.steps.count > 1)
        note = [NSString stringWithFormat:@"Step %ld · %@", self.currentStep+1, note];
    [self message:note settings:code == 3];
    if (self.panel.keyWindow) [self.field selectText:nil];
}

- (void)start:(NSArray<NSString *> *)arguments input:(NSData *)input {
    if (self.worker) return;
    self.submittedAt = CACurrentMediaTime();
    self.planningAt = 0;
    NSTask *task = [NSTask new];
    task.executableURL = self.executable;
    task.arguments = arguments;
    NSPipe *pipe = [NSPipe pipe];
    task.standardInput = pipe;
    __weak Glint *weakSelf = self;
    task.terminationHandler = ^(NSTask *finished) {
        dispatch_async(dispatch_get_main_queue(), ^{ [weakSelf finish:finished]; });
    };
    int fds[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, fds) != 0) {
        [self message:@"Couldn’t start a task." settings:NO];
        return;
    }
    self.incoming = [NSMutableData data];
    self.channel = [[NSFileHandle alloc] initWithFileDescriptor:fds[0] closeOnDealloc:YES];
    NSFileHandle *child = [[NSFileHandle alloc] initWithFileDescriptor:fds[1] closeOnDealloc:YES];
    task.standardOutput = child;
    NSFileHandle *handle = self.channel;
    self.source = dispatch_source_create(DISPATCH_SOURCE_TYPE_READ, fds[0], 0, dispatch_get_main_queue());
    dispatch_source_set_event_handler(self.source, ^{ [weakSelf drain:handle]; });
    dispatch_source_set_cancel_handler(self.source, ^{ [handle closeFile]; });
    dispatch_resume(self.source);
    if (![task launchAndReturnError:nil]) {
        [self closeChannel];
        [self message:@"Couldn’t start the task worker." settings:NO];
        return;
    }
    [child closeFile];
    self.worker = task;
    self.steps = [NSMutableArray array];
    self.currentStep = -1;
    [pipe.fileHandleForWriting writeData:input error:nil];
    [pipe.fileHandleForWriting closeFile];
    [self message:[self.taskMode isEqual:@"sample"] ? @"Opening the sample…" :
        [NSString stringWithFormat:@"Checking %@…", self.appName] settings:NO];
    [self refresh];
    [self.field selectText:nil];
}
- (void)demo {
    [self cancelWork];
    [self show];
    self.field.stringValue = @"demo";
    [self runCommand];
}

- (void)runCommand {
    if (self.worker) return;
    [self endSuggestions];
    [self.voice stop];
    [self refresh];
    [self submitCommand:self.command];
    if (!self.worker) {
        [self.decider forget];
        [self closePlanner];
    }
}

- (void)submitCommand:(NSString *)command {
    if (!command.length) { [self message:nil settings:NO]; return; }
    if ([command.lowercaseString isEqual:@"stop"]) {
        [self.watch stop];
        [self hide];
        return;
    }
    if ([command.lowercaseString isEqual:@"watch"]) {
        if (self.watch) [self message:@"Already watching. Type “stop” to end sharing." settings:NO];
        else [self toggleWatch];
        return;
    }
    if ([command isEqual:@"?"] || [command.lowercaseString isEqual:@"help"]) {
        [self message:@"Try “find Share”, “copy the link”, “type Hello”, or “demo”." settings:NO];
        [self.field selectText:nil];
        return;
    }
    self.taskMode = [command.lowercaseString isEqual:@"demo"] ? @"sample" : self.mode;
    NSData *data = [command dataUsingEncoding:NSUTF8StringEncoding];
    if (data.length > 4096) { [self message:@"Try a shorter task." settings:NO]; return; }
    if (self.watch && !self.watch.windowID) { [self message:@"Choose a window or cancel the picker." settings:NO]; return; }
    if (self.watch) self.target = [NSRunningApplication runningApplicationWithProcessIdentifier:self.watch.owner];
    if ((!self.target || self.target.terminated) && ![self.taskMode isEqual:@"sample"] && ![self.taskMode isEqual:@"preview"]) {
        [self message:@"Choose an app first." settings:NO];
        return;
    }
    if ([self.taskMode isEqual:@"sample"]) self.field.stringValue = @"Find Share and copy the link";
    [self start:@[@"--task", @(self.target.processIdentifier).stringValue, @(self.watch.windowID).stringValue,
                  self.taskMode] input:data];
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.mode = @"background";
    self.executable = NSBundle.mainBundle.executableURL;
    self.voice = [GlintVoice new];
    __weak Glint *weakSelf = self;
    self.voice.changed = ^(NSString *words, NSString *status) {
        Glint *app = weakSelf;
        if (words.length) {
            app.field.stringValue = words;
            [app warmCodex];
            [app suggest];
        } else if (!app.voice.active) {
            [app endSuggestions];
            [app.decider forget];
            [app closePlanner];
        }
        [app message:status settings:NO];
        [app refresh];
    };
    self.voice.submit = ^{ [weakSelf runCommand]; };
    [self registerShortcut];
    [self buildMenu];
    self.decider = [GlintDecider new];
    self.decider.status = ^(NSString *status) { weakSelf.localItem.title = status; };
    if (self.localItem.state) [self.decider start];
    [self buildPanel];
    self.globalMonitor = [NSEvent addGlobalMonitorForEventsMatchingMask:NSEventMaskKeyDown |
        NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown handler:^(NSEvent *event) {
        Glint *app = weakSelf;
        if (!app || (!app.worker && !app.voice.active && !app.watch)) return;
        if (event.type == NSEventTypeKeyDown && event.keyCode == kVK_Escape && !event.isARepeat) {
            if (event.timestamp-app.escapeTime < 1) {
                [app.watch stop];
                [app hide];
            }
            app.escapeTime = event.timestamp;
        } else if (app.worker && [app.taskMode isEqual:@"drive"]) [app stopTask];
    }];
    [self show];
}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    [self show];
    return YES;
}
- (void)applicationWillTerminate:(NSNotification *)note {
    if (self.globalMonitor) [NSEvent removeMonitor:self.globalMonitor];
    [self cancelWork];
    [self.decider stop];
    [self.watch stop];
    if (_key) UnregisterEventHotKey(_key);
    if (_handler) RemoveEventHandler(_handler);
    [NSStatusBar.systemStatusBar removeStatusItem:self.status];
}
@end

uint8_t glint_bar(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        __attribute__((objc_precise_lifetime)) Glint *controller = [Glint new];
        NSApp.delegate = controller;
        [NSApp run];
        return 0;
    }
}
