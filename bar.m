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
        if ([key isEqual:@"q"]) { [NSApp terminate:nil]; return YES; }
        if (commands[key] && mods == NSEventModifierFlagCommand)
            return [NSApp sendAction:NSSelectorFromString(commands[key]) to:self.firstResponder from:self];
    }
    return [super performKeyEquivalent:event];
}
@end

@interface Glint : NSObject <NSApplicationDelegate, NSWindowDelegate, NSTextFieldDelegate>
@property(strong) GlintPanel *panel;
@property(strong) NSStatusItem *status;
@property(strong) NSTextField *field, *note;
@property(strong) NSButton *submit, *settings;
@property(strong) NSProgressIndicator *spinner;
@property(strong) NSTask *worker;
@property(strong) GlintWatch *watch;
@property(strong) NSMenuItem *watchItem;
@property(strong) NSButton *approve;
@property(strong) NSFileHandle *channel;
@property(strong) NSURL *executable;
@property(strong) NSRunningApplication *target;
@property EventHotKeyRef key;
@property EventHandlerRef handler;
@property(copy) NSString *shortcut;
- (void)toggle;
@end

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
    self.watchItem = [menu addItemWithTitle:@"Watch Window…" action:@selector(toggleWatch) keyEquivalent:@""];
    self.watchItem.target = self;
    [menu addItemWithTitle:@"Try Sample Document" action:@selector(demo) keyEquivalent:@""].target = self;
    [menu addItemWithTitle:@"Accessibility Settings…" action:@selector(openSettings) keyEquivalent:@""].target = self;
    [menu addItem:NSMenuItem.separatorItem];
    [menu addItemWithTitle:@"Quit Glint" action:@selector(terminate:) keyEquivalent:@"q"].target = NSApp;
    self.status.menu = menu;
}

- (void)buildPanel {
    CGFloat w = 584, h = 70;
    self.panel = [[GlintPanel alloc] initWithContentRect:NSMakeRect(0,0,w,h)
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    self.panel.title = @"Glint";
    self.panel.delegate = self;
    self.panel.hidesOnDeactivate = NO;
    self.panel.level = NSFloatingWindowLevel;
    self.panel.opaque = NO;
    self.panel.backgroundColor = NSColor.clearColor;
    self.panel.hasShadow = YES;
    self.panel.animationBehavior = NSWindowAnimationBehaviorNone;
    self.panel.collectionBehavior = NSWindowCollectionBehaviorMoveToActiveSpace |
                                   NSWindowCollectionBehaviorFullScreenAuxiliary |
                                   NSWindowCollectionBehaviorTransient;
    NSVisualEffectView *surface = [[NSVisualEffectView alloc] initWithFrame:self.panel.contentView.bounds];
    surface.material = NSVisualEffectMaterialPopover;
    surface.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    surface.state = NSVisualEffectStateActive;
    surface.wantsLayer = YES;
    surface.layer.cornerRadius = 21;
    surface.layer.cornerCurve = kCACornerCurveContinuous;
    surface.layer.masksToBounds = YES;
    surface.layer.borderWidth = 1;
    surface.layer.borderColor = [NSColor colorWithWhite:.6 alpha:.28].CGColor;
    self.panel.contentView = surface;

    NSImageView *logo = [NSImageView imageViewWithImage:wing(30, NO)];
    logo.frame = NSMakeRect(21,20,30,30);
    logo.autoresizingMask = NSViewMinYMargin;
    [surface addSubview:logo];
    self.field = [[NSTextField alloc] initWithFrame:NSMakeRect(65,20,w-134,30)];
    self.field.bordered = NO;
    self.field.drawsBackground = NO;
    self.field.focusRingType = NSFocusRingTypeNone;
    self.field.usesSingleLineMode = YES;
    self.field.cell.scrollable = YES;
    self.field.font = [NSFont systemFontOfSize:22 weight:NSFontWeightRegular];
    self.field.autoresizingMask = NSViewWidthSizable | NSViewMinYMargin;
    self.field.delegate = self;
    self.field.maximumNumberOfLines = 1;
    [self.field setAccessibilityLabel:@"Glint command"];
    [surface addSubview:self.field];

    NSImage *symbol = [NSImage imageWithSystemSymbolName:@"return" accessibilityDescription:@"Run command"];
    symbol = [symbol imageWithSymbolConfiguration:
              [NSImageSymbolConfiguration configurationWithPointSize:17 weight:NSFontWeightSemibold]];
    self.submit = [NSButton buttonWithImage:symbol target:self action:@selector(runCommand)];
    self.submit.bordered = NO;
    self.submit.frame = NSMakeRect(w-55,16,39,38);
    self.submit.toolTip = @"Run command (Return)";
    self.submit.autoresizingMask = NSViewMinXMargin | NSViewMinYMargin;
    self.submit.wantsLayer = YES;
    self.submit.layer.cornerRadius = 12;
    self.submit.layer.cornerCurve = kCACornerCurveContinuous;
    [surface addSubview:self.submit];

    self.spinner = [[NSProgressIndicator alloc] initWithFrame:NSMakeRect(w-45,25,20,20)];
    self.spinner.style = NSProgressIndicatorStyleSpinning;
    self.spinner.displayedWhenStopped = NO;
    self.spinner.autoresizingMask = NSViewMinXMargin | NSViewMinYMargin;
    [surface addSubview:self.spinner];
    self.note = [NSTextField labelWithString:@""];
    self.note.font = [NSFont systemFontOfSize:13 weight:NSFontWeightMedium];
    self.note.textColor = NSColor.secondaryLabelColor;
    self.note.lineBreakMode = NSLineBreakByTruncatingTail;
    self.note.hidden = YES;
    [surface addSubview:self.note];
    self.settings = [NSButton buttonWithTitle:@"Open Settings…" target:self action:@selector(openSettings)];
    self.settings.bezelStyle = NSBezelStyleAccessoryBarAction;
    self.settings.hidden = YES;
    [surface addSubview:self.settings];
    self.approve = [NSButton buttonWithTitle:@"Confirm Click" target:self action:@selector(confirm)];
    self.approve.hidden = YES;
    self.approve.bezelColor = ink();
    [surface addSubview:self.approve];
}

- (void)message:(NSString *)text settings:(BOOL)settings {
    NSRect frame = self.panel.frame;
    CGFloat height = text.length ? 101 : 70;
    frame.origin.y = NSMaxY(frame) - height;
    frame.size.height = height;
    [self.panel setFrame:frame display:YES];
    self.note.stringValue = text ?: @"";
    self.note.frame = NSMakeRect(23,14,frame.size.width-(settings ? 175 : 46),18);
    self.note.hidden = !text.length;
    self.settings.frame = NSMakeRect(frame.size.width-146, 10, 126, 28);
    self.settings.hidden = !settings;
    self.approve.hidden = YES;
    self.approve.frame = self.settings.frame;
    if (text.length) NSAccessibilityPostNotification(self.note, NSAccessibilityValueChangedNotification);
}

- (NSString *)command {
    return [self.field.stringValue stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
}

- (void)refresh {
    BOOL active = self.command.length != 0;
    self.submit.enabled = active;
    self.submit.layer.backgroundColor = (active ? ink() : [NSColor colorWithWhite:.5 alpha:.13]).CGColor;
    self.submit.contentTintColor = active ? NSColor.whiteColor : NSColor.secondaryLabelColor;
    self.submit.hidden = self.worker != nil;
    if (self.worker) [self.spinner startAnimation:nil]; else [self.spinner stopAnimation:nil];
}

- (void)closeChannel {
    self.channel.readabilityHandler = nil;
    [self.channel closeFile];
    self.channel = nil;
    self.approve.hidden = YES;
}

- (void)cancelWork {
    [self closeChannel];
    NSTask *task = self.worker;
    self.worker = nil;
    if (task.running) [task terminate];
}

- (void)hide {
    [self cancelWork];
    [self.panel orderOut:nil];
    [self.field abortEditing];
    self.field.stringValue = @"";
    self.target = nil;
}

- (void)show {
    if (self.panel.visible) { [self.panel makeKeyAndOrderFront:nil]; return; }
    self.target = NSWorkspace.sharedWorkspace.frontmostApplication;
    NSString *name = self.target.localizedName ?: @"this app";
    NSString *prompt = self.watch.name ? [NSString stringWithFormat:@"Control %@…", self.watch.name] :
        [NSString stringWithFormat:@"Find a control in %@…", name];
    self.field.placeholderAttributedString = [[NSAttributedString alloc] initWithString:prompt
        attributes:@{NSForegroundColorAttributeName:NSColor.secondaryLabelColor, NSFontAttributeName:self.field.font}];
    NSScreen *screen = NSScreen.mainScreen;
    for (NSScreen *s in NSScreen.screens)
        if (NSPointInRect(NSEvent.mouseLocation, s.frame)) { screen = s; break; }
    NSRect bounds = screen.visibleFrame;
    CGFloat width = MIN(584, NSWidth(bounds)-32);
    NSRect frame = NSMakeRect(round(NSMidX(bounds)-width/2), round(NSMinY(bounds)+NSHeight(bounds)*(self.watch ? .84 : .64)-35),width,70);
    [self.panel setFrame:frame display:NO];
    [self message:nil settings:NO];
    if (!self.shortcut) [self message:@"Shortcut unavailable. Use the Glint menu to reopen." settings:NO];
    else if (![self.shortcut isEqual:@"⌥ Space"]) [self message:@"⌥ Space is taken. Use ⌃⌥ Space for Glint." settings:NO];
    [self refresh];
    [self.panel makeKeyAndOrderFront:nil];
    [self.panel makeFirstResponder:self.field];
    NSTextView *editor = (NSTextView *)self.field.currentEditor;
    editor.automaticQuoteSubstitutionEnabled = NO;
    editor.automaticDashSubstitutionEnabled = NO;
    editor.automaticSpellingCorrectionEnabled = NO;
    editor.insertionPointColor = ink();
    if (!NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion) {
        CABasicAnimation *fade = [CABasicAnimation animationWithKeyPath:@"opacity"];
        fade.fromValue = @.74;
        fade.toValue = @1;
        fade.duration = .105;
        [self.panel.contentView.layer addAnimation:fade forKey:@"reveal"];
    }
}

- (void)toggle {
    if (self.panel.visible) [self hide]; else [self show];
}
- (void)windowDidResignKey:(NSNotification *)note {
    if (self.panel.visible) [self hide];
}
- (void)controlTextDidChange:(NSNotification *)note {
    [self cancelWork];
    if (!self.note.hidden) [self message:nil settings:NO];
    [self refresh];
}
- (BOOL)control:(NSControl *)control textView:(NSTextView *)view doCommandBySelector:(SEL)action {
    if (action == @selector(cancelOperation:)) { [self hide]; return YES; }
    if (action == @selector(insertNewline:)) { [self runCommand]; return YES; }
    return NO;
}
- (void)openSettings {
    [self hide];
    [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:
        @"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"]];
}

- (void)finish:(NSTask *)task {
    if (task != self.worker) return;
    self.worker = nil;
    [self closeChannel];
    [self refresh];
    // Exit codes are produced by bar_find in main.blood.
    int code = task.terminationReason == NSTaskTerminationReasonExit ? task.terminationStatus : -1;
    if (code == 0) { [self hide]; return; }
    NSDictionary *errors = @{
        @2:@"Type “watch” to control a window, or “find Share” to highlight.",
        @3:@"Allow Glint in Accessibility to find controls, or type “demo”.",
        @4:@"Target changed. Focus the selected window and try again.",
        @5:@"This window took too long to scan. Try a smaller window.",
        @6:@"No labelled controls found in the focused window.",
        @7:@"No match. Try a visible button name or type “demo”.",
        @8:@"Several controls match. Try a more specific name.",
        @9:@"Place the caret in an editable field with no text selected.",
        @10:@"Confirmation expired. No action was sent.",
        @11:@"The app didn’t confirm the action. Check the window before retrying."
    };
    [self message:errors[@(code)] ?: @"Glint couldn’t finish the command. Try again." settings:code == 3];
    [self.field selectText:nil];
}

- (void)toggleWatch {
    [self hide];
    if (self.watch) { [self.watch stop]; return; }
    GlintWatch *watch = [GlintWatch new];
    self.watch = watch;
    self.watchItem.title = @"Stop Watching";
    __weak Glint *weakSelf = self;
    watch.ended = ^(NSString *error) {
        Glint *app = weakSelf;
        [app hide];
        app.watch = nil;
        app.watchItem.title = @"Watch Window…";
        if (error) {
            [app show];
            [app message:error settings:NO];
        }
    };
    [watch choose];
}

- (void)requestReview:(char)kind from:(NSFileHandle *)channel {
    if (!channel || self.channel != channel || !self.worker || !self.watch.ready) return;
    if (kind != GlintPress && kind != GlintInsert) return;
    [self.spinner stopAnimation:nil];
    [self message:@"Check the orange outline. Esc cancels." settings:NO];
    self.approve.title = kind == GlintPress ? @"Confirm Click" : @"Insert Text";
    self.approve.hidden = NO;
    self.note.frame = NSMakeRect(23,14,self.panel.frame.size.width-175,18);
}

- (void)confirm {
    if (self.approve.hidden || !self.worker || !self.channel) return;
    if (!self.watch.ready || self.watch.owner != NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier ||
        !glintSend(self.channel.fileDescriptor, GlintApprove)) {
        [self cancelWork];
        [self refresh];
        [self message:@"Window unavailable. Check the target and try again." settings:NO];
        return;
    }
    self.approve.hidden = YES;
    [self message:nil settings:NO];
    [self refresh];
}

- (void)start:(NSArray<NSString *> *)arguments input:(NSData *)input {
    if (self.worker) return;
    NSTask *task = [NSTask new];
    task.executableURL = self.executable;
    task.arguments = arguments;
    task.standardOutput = NSFileHandle.fileHandleWithNullDevice;
    NSPipe *pipe = [NSPipe pipe];
    task.standardInput = pipe;
    __weak Glint *weakSelf = self;
    task.terminationHandler = ^(NSTask *finished) {
        dispatch_async(dispatch_get_main_queue(), ^{ [weakSelf finish:finished]; });
    };
    NSFileHandle *child = nil;
    if ([arguments.firstObject isEqual:@"--bar-find"] && arguments.count == 3) {
        int fds[2];
        if (socketpair(AF_UNIX, SOCK_STREAM, 0, fds) != 0) {
            [self message:@"Couldn’t open the confirmation channel." settings:NO];
            return;
        }
        self.channel = [[NSFileHandle alloc] initWithFileDescriptor:fds[0] closeOnDealloc:YES];
        child = [[NSFileHandle alloc] initWithFileDescriptor:fds[1] closeOnDealloc:YES];
        task.standardOutput = child;
        self.channel.readabilityHandler = ^(NSFileHandle *handle) {
            char kind;
            ssize_t n = recv(handle.fileDescriptor, &kind, 1, MSG_DONTWAIT);
            if (n < 0 && (errno == EAGAIN || errno == EINTR)) return;
            handle.readabilityHandler = nil;
            if (n == 1) dispatch_async(dispatch_get_main_queue(), ^{
                [weakSelf requestReview:kind from:handle];
            });
        };
    }
    if (![task launchAndReturnError:nil]) {
        [self closeChannel];
        [self message:@"Glint couldn’t start its command worker." settings:NO];
        return;
    }
    [child closeFile];
    self.worker = task;
    // At most 4 KiB, under the pipe capacity. An early child exit is harmless.
    if (input.length) [pipe.fileHandleForWriting writeData:input error:nil];
    [pipe.fileHandleForWriting closeFile];
    [self message:nil settings:NO];
    [self refresh];
}

- (void)demo {
    [self show];
    self.field.stringValue = @"demo";
    [self runCommand];
}
- (void)runCommand {
    if (self.worker || !self.command.length) return;
    NSString *command = self.command;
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
    if ([command.lowercaseString isEqual:@"demo"]) {
        [self start:@[@"--demo", @"click Show notes", @"find Hide notes"] input:nil];
        return;
    }
    if ([command isEqual:@"?"] || [command.lowercaseString isEqual:@"help"]) {
        [self message:self.watch ? @"Try “find Share”, “click Share”, “type Hello”, or “stop”." : @"Try “watch” to control a window, “find Share”, or “demo”." settings:NO];
        [self.field selectText:nil];
        return;
    }
    NSData *data = [command dataUsingEncoding:NSUTF8StringEncoding];
    if (data.length > 4096) {
        [self message:@"Try a shorter command." settings:NO];
        return;
    }
    if (self.watch) {
        if (!self.watch.ready || self.target.processIdentifier != self.watch.owner) {
            [self message:@"Focus the watched window, then reopen Glint." settings:NO];
            return;
        }
        [self start:@[@"--bar-find", @(self.watch.owner).stringValue, @(self.watch.windowID).stringValue] input:data];
    } else {
        [self start:@[@"--bar-find", @(self.target.processIdentifier).stringValue] input:data];
    }
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.executable = NSBundle.mainBundle.executableURL;
    [self registerShortcut];
    [self buildMenu];
    [self buildPanel];
    [self show];
}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    [self show];
    return YES;
}
- (void)applicationWillTerminate:(NSNotification *)note {
    [self cancelWork];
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
