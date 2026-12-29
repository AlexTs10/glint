#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <Carbon/Carbon.h>
#import "channel.h"
#import "decision.h"
#import "watch.h"

#import "mark.h"

// One short-lived, main-thread session. Live controls are never NSButtons.
static NSPanel *sample;
static NSArray<NSButton *> *buttons;
static NSArray *elements;
static NSArray<NSString *> *labels;
static id focusedWindow;
static pid_t owner;
static uint32_t initialOwner;
static CGWindowID watched;
static CGRect observedWindow;
static BOOL driving, session;
static NSPoint lastSpot;
static BOOL matchesWindow(NSArray *, CGRect, pid_t, CGWindowID, BOOL);
static CGRect boundsOf(id element);
static NSArray *visibleWindows(void);
static NSString *focusedInput(void);

uint8_t glint_event(const uint8_t *bytes, size_t count) {
    return glintWrite(STDOUT_FILENO, bytes, count) && glintSend(STDOUT_FILENO, '\n');
}

static BOOL inFront(void) {
    return NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier == owner;
}

static void displayFor(double seconds) {
    NSDate *end = [NSDate dateWithTimeIntervalSinceNow:seconds];
    while (end.timeIntervalSinceNow > 0) {
        NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:end
                                               inMode:NSDefaultRunLoopMode dequeue:YES];
        if (event) [NSApp sendEvent:event];
        [NSApp updateWindows];
    }
}

static NSPanel *panel(NSRect rect) {
    NSPanel *p = [[NSPanel alloc] initWithContentRect:rect
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    p.hidesOnDeactivate = NO;
    p.ignoresMouseEvents = YES;
    p.opaque = NO;
    p.backgroundColor = NSColor.clearColor;
    p.level = NSFloatingWindowLevel;
    p.contentView.wantsLayer = YES;
    return p;
}

@interface Demo : NSObject
@end
@implementation Demo
+ (void)share:(NSButton *)sender {
    if ([sender.title isEqual:@"Share"]) {
        sender.title = @"Copy Link";
        sender.frame = NSOffsetRect(sender.frame,145,-38);
    } else {
        sender.title = @"Copied";
        sender.enabled = NO;
    }
}
+ (void)toggle:(NSButton *)sender {
    NSView *line = [sample.contentView viewWithTag:sender == buttons[0] ? 10 : 11];
    if (!line) return;
    BOOL wasHidden = line.hidden;
    line.hidden = !wasHidden;
    NSString *section = [sender.title componentsSeparatedByString:@" "].lastObject;
    sender.title = [NSString stringWithFormat:@"%@ %@", wasHidden ? @"Hide" : @"Show", section];
}
@end

static void line(NSString *text, CGFloat y, CGFloat size, NSInteger tag) {
    NSTextField *field = [NSTextField labelWithString:text];
    field.font = [NSFont systemFontOfSize:size weight:tag ? NSFontWeightRegular : NSFontWeightSemibold];
    field.frame = NSMakeRect(26, y, 370, size + 8);
    field.tag = tag;
    field.hidden = tag != 0;
    [sample.contentView addSubview:field];
}

int32_t glint_demo(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        if (!NSScreen.mainScreen) return 0;
        sample = panel(NSMakeRect(0, 0, 420, 190));
        sample.contentView.layer.cornerRadius = 18;
        sample.contentView.layer.backgroundColor = NSColor.windowBackgroundColor.CGColor;
        sample.hasShadow = YES;
        line(@"Glint  /  Sample document", 139, 20, 0);
        line(@"Notes    Check the layout before printing.", 55, 14, 10);
        line(@"Details   Two pages · A4 landscape", 26, 14, 11);
        NSMutableArray *items = [NSMutableArray array];
        for (NSString *title in @[@"Show notes", @"Show details"]) {
            NSButton *b = [NSButton buttonWithTitle:title target:Demo.class action:@selector(toggle:)];
            b.frame = NSMakeRect(20 + 150 * items.count, 90, 144, 36);
            [sample.contentView addSubview:b];
            [items addObject:b];
        }
        buttons = items;
        [sample center];
        [sample orderFrontRegardless];
        displayFor(0.35);
        return (int32_t)buttons.count;
    }
}

static id attribute(id element, NSString *name) {
    CFTypeRef value = NULL;
    AXUIElementCopyAttributeValue((__bridge AXUIElementRef)element, (__bridge CFStringRef)name, &value);
    return CFBridgingRelease(value);
}

static id readWindow(pid_t pid, CGWindowID selection, BOOL allowBackground) {
    id app = CFBridgingRelease(AXUIElementCreateApplication(pid));
    AXUIElementSetMessagingTimeout((__bridge AXUIElementRef)app, 0.15);
    if (selection && allowBackground) {
        NSArray *windows = visibleWindows();
        id available = attribute(app, @"AXWindows");
        if (![available isKindOfClass:NSArray.class]) return nil;
        for (id window in available) {
            if (matchesWindow(windows, boundsOf(window), pid, selection, NO)) return window;
        }
        return nil;
    }
    id window = attribute(app, @"AXFocusedWindow");
    return window ?: attribute(app, @"AXMainWindow");
}

static id currentWindow(void) {
    if (!inFront()) return nil;
    return readWindow(owner, watched, NO);
}

static NSString *nameOf(id element) {
    for (NSString *key in @[@"AXTitle", @"AXDescription"]) {
        id s = attribute(element, key);
        if ([s isKindOfClass:NSString.class] && [s length]) return s;
    }
    return nil;
}

static BOOL readAXValue(id obj, AXValueType type, void *out) {
    return obj && CFGetTypeID((__bridge CFTypeRef)obj) == AXValueGetTypeID() &&
        AXValueGetValue((__bridge AXValueRef)obj, type, out);
}

static CGRect boundsOf(id element) {
    CGRect rect;
    if (!readAXValue(attribute(element, @"AXPosition"), kAXValueCGPointType, &rect.origin) ||
        !readAXValue(attribute(element, @"AXSize"), kAXValueCGSizeType, &rect.size) ||
        !isfinite(rect.origin.x) || !isfinite(rect.origin.y) ||
        !isfinite(rect.size.width) || !isfinite(rect.size.height) ||
        CGRectIsEmpty(rect)) return CGRectNull;
    return rect;
}

// Public AX has no reliable CGWindowID attribute. Require a unique geometry
// match and the frontmost normal window of this PID. Refuse overlapping twins.
static CGWindowID matchingWindow(NSArray *windows, CGRect frame, pid_t pid, BOOL requireFront) {
    if (CGRectIsNull(frame) || CGRectIsEmpty(frame) || pid <= 0) return 0;
    CGWindowID match = 0;
    CGWindowID front = 0;
    for (NSDictionary *info in windows) {
        if ([info[(id)kCGWindowOwnerPID] intValue] != pid ||
            [info[(id)kCGWindowLayer] intValue] != 0 ||
            [info[(id)kCGWindowAlpha] doubleValue] <= 0) continue;
        CGWindowID number = [info[(id)kCGWindowNumber] unsignedIntValue];
        if (!front) front = number;
        CGRect rect;
        if (!info[(id)kCGWindowBounds] || !CGRectMakeWithDictionaryRepresentation(
                (__bridge CFDictionaryRef)info[(id)kCGWindowBounds], &rect))
            return 0;
        if (fabs(rect.origin.x-frame.origin.x) <= 1 && fabs(rect.origin.y-frame.origin.y) <= 1 &&
            fabs(rect.size.width-frame.size.width) <= 1 && fabs(rect.size.height-frame.size.height) <= 1) {
            if (match || (requireFront && number != front)) return 0;
            match = number;
        }
    }
    return match;
}

static BOOL matchesWindow(NSArray *windows, CGRect frame, pid_t pid, CGWindowID selected, BOOL requireFront) {
    return selected && matchingWindow(windows, frame, pid, requireFront) == selected;
}

static NSArray *visibleWindows(void) {
    return CFBridgingRelease(CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
}
static BOOL matchesWatch(void) {
    return !watched || matchesWindow(visibleWindows(), boundsOf(focusedWindow), owner, watched, YES);
}

static BOOL sameWindow(void) {
    if (!focusedWindow) return NO;
    id window = currentWindow();
    return window && CFEqual((__bridge CFTypeRef)window, (__bridge CFTypeRef)focusedWindow) && matchesWatch();
}

static int32_t bindWindow(uint32_t expectedOwner, uint32_t selected) {
    focusedWindow = nil;
    labels = nil;
    elements = nil;
    watched = selected;
    if (!AXIsProcessTrusted()) return -1;
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    owner = expectedOwner ?: NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
    if (owner <= 0) return -2;
    focusedWindow = currentWindow();
    if (focusedWindow && matchesWatch()) return 1;
    focusedWindow = nil;
    return -2;
}

int32_t glint_begin(uint32_t pid, uint32_t selected, const uint8_t *mode, size_t size) {
    @autoreleasepool {
        NSString *name = [[NSString alloc] initWithBytes:mode length:size encoding:NSUTF8StringEncoding];
        session = YES;
        initialOwner = pid;
        driving = [name isEqual:@"drive"];
        if (!driving && ![name isEqual:@"sample"]) return -2;
        if ([name isEqual:@"sample"]) {
            if (glint_demo() != 2) return -2;
            buttons[0].title = @"Share";
            buttons[0].action = @selector(share:);
            buttons[1].hidden = YES;
            [sample setFrameOrigin:NSMakePoint(NSMinX(NSScreen.mainScreen.visibleFrame) + 60,
                                              NSMidY(NSScreen.mainScreen.visibleFrame) - 100)];
            return 1;
        }
        if (!pid) {
            // An unbound request must never fall back to inspecting an arbitrary app.
            [NSApplication sharedApplication];
            [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
            watched = selected;
            return -2;
        }
        return bindWindow(pid, selected);
    }
}

static int32_t collectControls(id window, NSMutableArray *items, NSMutableArray *names) {
    NSSet *roles = [NSSet setWithArray:@[@"AXButton", @"AXCheckBox", @"AXRadioButton",
                                          @"AXPopUpButton", @"AXLink", @"AXMenuButton", @"AXMenuItem"]];
    NSMutableArray *nodes = [NSMutableArray arrayWithObject:window];
    double deadline = NSProcessInfo.processInfo.systemUptime + 2.0;
    for (NSUInteger i = 0; i < nodes.count; ++i) {
        if (NSProcessInfo.processInfo.systemUptime > deadline) return -3;
        id node = nodes[i];
        NSString *role = attribute(node, @"AXRole");
        if (!role || [role isEqual:@"AXTextField"] || [role isEqual:@"AXTextArea"]) continue;
        if ([roles containsObject:role]) {
            NSString *label = nameOf(node);
            if (label.length && [label lengthOfBytesUsingEncoding:NSUTF8StringEncoding] <= 1024) {
                [items addObject:node];
                [names addObject:label];
            }
            // Buttons can expose a newly opened menu among their children.
        }
        NSArray *children = attribute(node, @"AXChildren");
        if (![children isKindOfClass:NSArray.class]) continue;
        if (children.count > 1200 - nodes.count) return -3;
        [nodes addObjectsFromArray:children];
    }
    return (int32_t)names.count;
}

static NSArray<NSString *> *planningLabels(NSArray<NSString *> *controls) {
    NSMutableArray *names = [NSMutableArray array];
    for (NSString *label in controls) {
        if (label.length <= 120) [names addObject:label];
        if (names.count == 150) break;
    }
    return names.copy;
}

// The panel reads a separate snapshot on a background queue for partial
// transcripts. Only the worker below retains live controls for execution.
NSArray<NSString *> *glintCandidateLabels(pid_t pid, uint32_t selection) {
    if (pid <= 0 || !AXIsProcessTrusted()) return nil;
    id window = readWindow(pid, selection, YES);
    if (!window) return nil;
    NSMutableArray *names = [NSMutableArray array];
    if (collectControls(window, nil, names) < 1) return nil;
    return planningLabels(names);
}

int32_t glint_rescan(void) {
    @autoreleasepool {
        if (sample) return 1;
        if (!sameWindow()) return -2;
        NSMutableArray *items = [NSMutableArray array], *names = [NSMutableArray array];
        int32_t count = collectControls(focusedWindow, items, names);
        if (count < 0) return count;
        if (!sameWindow()) return -2;
        elements = items;
        labels = names;
        return (int32_t)items.count;
    }
}

int32_t glint_scan(uint32_t expectedOwner, uint32_t selected) {
    @autoreleasepool {
        int32_t bound = bindWindow(expectedOwner, selected);
        return bound < 0 ? bound : glint_rescan();
    }
}

int32_t glint_plan(const uint8_t *bytes, size_t length, uint8_t *out, size_t capacity) {
    @autoreleasepool {
        // A large accessibility tree can exhaust the scan budget even when
        // the window is stable. Never reuse labels from a previous scan.
        int32_t scan = focusedWindow ? glint_rescan() : 0;
        if (scan < 0 && scan != -3) return -8;
        observedWindow = focusedWindow ? boundsOf(focusedWindow) : CGRectNull;
        NSString *goal = [[NSString alloc] initWithBytes:bytes length:length encoding:NSUTF8StringEncoding];
        NSString *app = focusedWindow ? [NSRunningApplication runningApplicationWithProcessIdentifier:owner].localizedName : nil;
        NSArray *names = scan > 0 ? planningLabels(labels) : @[];
        NSMutableDictionary *request = [@{@"request":goal, @"app":app ?: @"Unavailable", @"controls":names} mutableCopy];
        if (focusedWindow) request[@"focusedInput"] = focusedInput();
        // Local routing only. Bind a screenshot to the same window as the labels.
        if (focusedWindow && !watched && ![request[@"focusedInput"] isEqual:@"protected"])
            request[@"_windowID"] = @(matchingWindow(visibleWindows(), observedWindow, owner, YES));
        if (scan == -3) request[@"controlsUnavailable"] = @YES;
        NSData *data = [NSJSONSerialization dataWithJSONObject:request options:0 error:nil];
        if (focusedWindow && !sameWindow()) return -8;
        if (!data || data.length > 131072) return 0;
        struct timeval deadline = {90,0};
        setsockopt(STDOUT_FILENO, SOL_SOCKET, SO_RCVTIMEO, &deadline, sizeof(deadline));
        int32_t size;
        if (!glintSend(STDOUT_FILENO, 'C') || !glint_event(data.bytes, data.length) ||
            recv(STDOUT_FILENO, &size, sizeof(size), MSG_WAITALL) != sizeof(size)) return -3;
        if (size <= 0) return size;
        if (size > capacity || recv(STDOUT_FILENO, out, size, MSG_WAITALL) != size) return 0;
        return size;
    }
}

uint64_t glint_label(uint64_t index, uint8_t *out, size_t cap) {
    @autoreleasepool {
        if (index >= (sample ? buttons.count : labels.count)) return 0;
        NSString *s = sample ? buttons[index].title : labels[index];
        NSData *bytes = [s dataUsingEncoding:NSUTF8StringEncoding];
        if (!bytes.length || bytes.length > cap) return 0;
        memcpy(out, bytes.bytes, bytes.length);
        return bytes.length;
    }
}

static NSRect screenRect(id element) {
    CGRect bounds = boundsOf(element);
    if (CGRectIsNull(bounds)) return NSZeroRect;
    if ((watched || session) && !CGRectContainsRect(boundsOf(focusedWindow), bounds)) return NSZeroRect;
    CGFloat top = NSMaxY(NSScreen.screens.firstObject.frame);
    bounds.origin.y = top - CGRectGetMaxY(bounds);
    for (NSScreen *screen in NSScreen.screens)
        if (NSContainsRect(screen.frame, bounds)) return bounds;
    return NSZeroRect;
}

static NSRect liveRect(uint64_t index) {
    if (index >= elements.count || !sameWindow()) return NSZeroRect;
    id element = elements[index];
    return [labels[index] isEqual:nameOf(element)] ? screenRect(element) : NSZeroRect;
}

static NSPanel *glintOutline(NSRect rect) {
    NSPanel *ring = panel(NSInsetRect(rect, -5, -5));
    ring.hasShadow = NO;
    ring.level = NSFloatingWindowLevel + 1;
    ring.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                              NSWindowCollectionBehaviorFullScreenAuxiliary;
    ring.contentView.layer.borderColor = NSColor.systemOrangeColor.CGColor;
    ring.contentView.layer.borderWidth = 3;
    ring.contentView.layer.cornerRadius = 10;
    [ring orderFrontRegardless];
    NSPanel *cursor = panel(NSMakeRect(0,0,30,30));
    NSImageView *icon = [NSImageView imageViewWithImage:wing(22, NO)];
    icon.frame = cursor.contentView.bounds;
    [cursor.contentView addSubview:icon];
    cursor.contentView.layer.backgroundColor = NSColor.whiteColor.CGColor;
    cursor.contentView.layer.cornerRadius = 15;
    cursor.hasShadow = YES;
    cursor.level = ring.level + 1;
    NSPoint goal = NSMakePoint(NSMaxX(rect)-8, NSMinY(rect)-16);
    NSPoint start = NSEqualPoints(lastSpot, NSZeroPoint) ? NSMakePoint(goal.x+55,goal.y+45) : lastSpot;
    if (NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion) start = goal;
    [cursor setFrameOrigin:start];
    [ring addChildWindow:cursor ordered:NSWindowAbove];
    [cursor orderFrontRegardless];
    if (!NSEqualPoints(start, goal)) {
        [NSAnimationContext runAnimationGroup:^(NSAnimationContext *context) {
            context.duration = .19;
            [cursor.animator setFrameOrigin:goal];
        } completionHandler:nil];
    }
    lastSpot = goal;
    return ring;
}

int32_t glint_point(uint64_t index) {
    @autoreleasepool {
        NSRect rect;
        if (sample) {
            if (index >= buttons.count) return 0;
            rect = [sample convertRectToScreen:buttons[index].frame];
        } else {
            rect = liveRect(index);
        }
        if (NSIsEmptyRect(rect)) return 0;
        if (!sample && !inFront()) return 2;
        NSPanel *ring = glintOutline(rect);
        for (int i = 0; i < 12; i++) {
            displayFor(0.15);
            if (!sample && (!inFront() || !NSEqualRects(rect, liveRect(index)))) {
                [ring orderOut:nil];
                return 0;
            }
        }
        [ring orderOut:nil];
        return 1;
    }
}

int32_t glint_toggle(uint64_t index, const uint8_t *expected, size_t length) {
    @autoreleasepool {
        if (!sample || index >= buttons.count) return 0;
        NSButton *button = buttons[index];
        NSData *title = [button.title dataUsingEncoding:NSUTF8StringEncoding];
        if (title.length != length || memcmp(title.bytes, expected, length) != 0) return 0;
        [button performClick:nil];
        displayFor(0.85);
        return 1;
    }
}

// Synchronize with the panel so keyboard events go to the app. Check
// the same AX objects both before and after the focus handoff.
static uint8_t prepareInput(BOOL (^valid)(void)) {
    if (!driving || !valid()) return 4;
    char request = GlintPrepareInput, response = 0;
    struct timeval deadline = {2,0};
    if (setsockopt(STDOUT_FILENO, SOL_SOCKET, SO_RCVTIMEO, &deadline, sizeof(deadline)) ||
        !glint_event((const uint8_t *)&request, 1) ||
        recv(STDOUT_FILENO, &response, 1, 0) != 1 || response != GlintInputReady) return 10;
    displayFor(.008);
    return valid() ? 0 : 4;
}

static BOOL belongsToTarget(id element) {
    pid_t pid = 0;
    id window = attribute(element, @"AXWindow");
    return window && CFEqual((__bridge CFTypeRef)window, (__bridge CFTypeRef)focusedWindow) &&
        AXUIElementGetPid((__bridge AXUIElementRef)element, &pid) == kAXErrorSuccess &&
        pid == owner && [attribute(element, @"AXEnabled") boolValue] && sameWindow();
}

// Drive only moves the real pointer to the verified element. Activation
// still uses AXPress so a stale coordinate can never click another window.
static BOOL driveTo(NSRect rect, BOOL (^valid)(void)) {
    if (!driving) return NO;
    CGPoint goal = CGPointMake(NSMidX(rect), NSMaxY(NSScreen.screens.firstObject.frame)-NSMidY(rect));
    NSPoint p = NSEvent.mouseLocation;
    CGPoint origin = CGPointMake(p.x, NSMaxY(NSScreen.screens.firstObject.frame)-p.y);
    for (int i = 1; i <= 10; i++) {
        if (!inFront() || NSEvent.pressedMouseButtons) return NO;
        double t = i / 10.0;
        CGPoint next = CGPointMake(origin.x+(goal.x-origin.x)*t, origin.y+(goal.y-origin.y)*t);
        if (CGWarpMouseCursorPosition(next) != kCGErrorSuccess) return NO;
        displayFor(.014);
        NSPoint now = NSEvent.mouseLocation;
        if (hypot(now.x-next.x, NSMaxY(NSScreen.screens.firstObject.frame)-now.y-next.y) > 4) return NO;
    }
    return valid();
}

uint8_t glint_press(uint64_t index) {
    @autoreleasepool {
        if (sample && session && index == 0) {
            NSButton *b = buttons[0];
            BOOL first = [b.title isEqual:@"Share"];
            NSPanel *ring = glintOutline([sample convertRectToScreen:b.frame]);
            displayFor(.62);
            [ring orderOut:nil];
            [b performClick:nil];
            displayFor(.32);
            return [b.title isEqual:(first ? @"Copy Link" : @"Copied")] ? 0 : 11;
        }
        if (!driving || index >= elements.count) return 4;
        id button = elements[index];
        NSString *role = attribute(button, @"AXRole");
        NSRect rect = liveRect(index);
        BOOL (^valid)(void) = ^BOOL{
            return [role isEqual:attribute(button, @"AXRole")] &&
                [labels[index] isEqual:nameOf(button)] &&
                NSEqualRects(rect, screenRect(button)) && belongsToTarget(button);
        };
        if (NSIsEmptyRect(rect)) return 4;
        uint8_t code = prepareInput(valid);
        if (code) return code;
        if (!valid() || !driveTo(rect, valid)) return 4;
        BOOL copy = [labels[index] caseInsensitiveCompare:@"Copy Link"] == NSOrderedSame;
        NSInteger before = copy ? NSPasteboard.generalPasteboard.changeCount : 0;
        AXError error = AXUIElementPerformAction((__bridge AXUIElementRef)button, kAXPressAction);
        if (error != kAXErrorSuccess) return 11;
        if (copy) {
            for (int i = 0; i < 15; ++i) {
                if (NSPasteboard.generalPasteboard.changeCount != before) return 0;
                displayFor(.06);
            }
            return 16;
        }
        return 0;
    }
}

static id focusedField(void) {
    id app = CFBridgingRelease(AXUIElementCreateApplication(owner));
    return attribute(app, @"AXFocusedUIElement");
}

static BOOL protectedElement(id element) {
    return element && ([attribute(element, @"AXSubrole") isEqual:@"AXSecureTextField"] ||
                       [attribute(element, @"AXProtectedContent") boolValue]);
}

BOOL glintCaptureStillValid(pid_t pid, CGWindowID windowID) {
    if (pid <= 0 || !windowID || NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier != pid) return NO;
    id window = readWindow(pid, 0, NO);
    if (!window || !matchesWindow(visibleWindows(), boundsOf(window), pid, windowID, YES)) return NO;
    id app = CFBridgingRelease(AXUIElementCreateApplication(pid));
    AXUIElementSetMessagingTimeout((__bridge AXUIElementRef)app, 0.15);
    return !IsSecureEventInputEnabled() && !protectedElement(attribute(app, @"AXFocusedUIElement"));
}

static BOOL knownBrowser(NSString *bundle) {
    return bundle && [@[@"com.google.Chrome", @"com.apple.Safari", @"com.microsoft.edgemac",
                        @"com.brave.Browser", @"org.mozilla.firefox"] containsObject:bundle];
}

// Browser chrome lives outside the page's AXWebArea. Do not rely on
// localized field titles, and never trust a toolbar provided by web content.
static BOOL browserToolbarField(id field) {
    NSString *bundle = [NSRunningApplication runningApplicationWithProcessIdentifier:owner].bundleIdentifier;
    if (!knownBrowser(bundle) || ![attribute(field, @"AXRole") isEqual:@"AXTextField"]) return NO;
    BOOL toolbar = NO;
    for (int i = 0; i < 16; i++) {
        field = attribute(field, @"AXParent");
        if (!field) return NO;
        if ([field isEqual:focusedWindow]) return toolbar;
        NSString *role = attribute(field, @"AXRole");
        if (!role || [role isEqual:@"AXWebArea"]) return NO;
        if ([role isEqual:@"AXToolbar"]) toolbar = YES;
    }
    return NO;
}

static BOOL fullAddressSelected(NSString *value, CFRange selection) {
    return [value isKindOfClass:NSString.class] && selection.location == 0 &&
        selection.length >= 0 && (NSUInteger)selection.length == value.length;
}

static uint8_t inputStatus(id field, BOOL address, CFRange *selection) {
    if (IsSecureEventInputEnabled() || protectedElement(field)) return 26;
    if (!field || ![attribute(field, @"AXFocused") boolValue]) return 9;
    NSString *role = attribute(field, @"AXRole");
    if (![role isEqual:@"AXTextField"] && ![role isEqual:@"AXTextArea"]) return 9;
    if (address && !browserToolbarField(field)) return 9;
    if (!readAXValue(attribute(field, @"AXSelectedTextRange"), kAXValueCFRangeType, selection) ||
        selection->location < 0 || selection->length < 0) return 28;
    if (selection->length && !address) return 27;
    Boolean writable = false;
    if (AXUIElementIsAttributeSettable((__bridge AXUIElementRef)field, kAXSelectedTextAttribute, &writable)
        != kAXErrorSuccess || !writable) return 28;
    return 0;
}

static NSString *focusedInput(void) {
    id field = focusedField();
    CFRange range;
    uint8_t status = inputStatus(field, NO, &range);
    if (status == 26) return @"protected";
    if (status == 9) return @"no editable focus";
    if (status == 28) return @"unavailable";
    if (browserToolbarField(field)) return @"browser toolbar";
    return status == 27 ? @"selection" : @"caret";
}

uint8_t glint_insert(uint32_t expectedOwner, uint32_t selected, uint8_t address, const uint8_t *bytes, size_t count) {
    @autoreleasepool {
        if (!driving || !owner || !count || count > 4096) return 2;
        NSString *text = [[NSString alloc] initWithBytes:bytes length:count encoding:NSUTF8StringEncoding];
        if (!text || [text rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return 2;
        // Blood keeps the initial task identity. Only a verified open_app
        // can rebind the worker's current owner and focused window.
        if (expectedOwner != initialOwner || selected != watched || !focusedWindow || !sameWindow()) return 4;
        id field = focusedField();
        CFRange caret;
        uint8_t status = inputStatus(field, address, &caret);
        if (status) return status;
        // Never append to an existing address or replace a partial selection.
        NSString *original = address ? attribute(field, @"AXValue") : nil;
        if (address && !fullAddressSelected(original, caret)) return 27;
        NSRect rect = screenRect(field);
        BOOL (^valid)(void) = ^BOOL{
            CFRange now;
            id current = focusedField();
            return current && CFEqual((__bridge CFTypeRef)field, (__bridge CFTypeRef)current) &&
                !inputStatus(field, address, &now) && now.location == caret.location && now.length == caret.length &&
                (!address || [original isEqual:attribute(field, @"AXValue")]) &&
                NSEqualRects(rect, screenRect(field)) && belongsToTarget(field);
        };
        if (NSIsEmptyRect(rect)) return 4;
        uint8_t code = prepareInput(valid);
        if (code) return code;
        if (!valid()) return 4;
        AXError error = AXUIElementSetAttributeValue((__bridge AXUIElementRef)field,
            kAXSelectedTextAttribute, (__bridge CFStringRef)text);
        if (error != kAXErrorSuccess) return 11;
        if (!address) return 0;
        // A successful AX call may precede the browser's UI update. Don't
        // advance to Return until the requested address is visible locally.
        for (int i = 0; i < 6; ++i) {
            if (i) displayFor(.03);
            if (!sameWindow() || ![field isEqual:focusedField()] || protectedElement(field)) return 4;
            if ([text isEqual:attribute(field, @"AXValue")]) return 0;
        }
        return 11; // Delivery is uncertain. Never retype automatically.
    }
}

#import "controls.h"
