#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import "review.h"

// One short-lived, main-thread session. Live controls are never NSButtons.
static NSPanel *sample;
static NSArray<NSButton *> *buttons;
static NSArray *elements;
static NSArray<NSString *> *labels;
static id focusedWindow;
static pid_t owner;
static CGWindowID watched;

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

static id currentWindow(void) {
    if (NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier != owner) return nil;
    id app = CFBridgingRelease(AXUIElementCreateApplication(owner));
    AXUIElementSetMessagingTimeout((__bridge AXUIElementRef)app, 0.15);
    return attribute(app, @"AXFocusedWindow");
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
static BOOL matchesWindow(NSArray *windows, CGRect frame, pid_t pid, CGWindowID selected) {
    if (CGRectIsNull(frame) || !selected || pid <= 0) return NO;
    NSUInteger matches = 0;
    CGWindowID front = 0;
    for (NSDictionary *info in windows) {
        if ([info[(id)kCGWindowOwnerPID] intValue] != pid ||
            [info[(id)kCGWindowLayer] intValue] != 0 ||
            [info[(id)kCGWindowAlpha] doubleValue] <= 0) continue;
        CGWindowID number = [info[(id)kCGWindowNumber] unsignedIntValue];
        if (!front) front = number;
        if (front != selected) return NO;
        CGRect rect;
        if (!CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)info[(id)kCGWindowBounds], &rect))
            return NO;
        if (fabs(rect.origin.x-frame.origin.x) <= 1 && fabs(rect.origin.y-frame.origin.y) <= 1 &&
            fabs(rect.size.width-frame.size.width) <= 1 && fabs(rect.size.height-frame.size.height) <= 1) {
            if (number != selected) return NO;
            matches++;
        }
    }
    return matches == 1;
}

static BOOL matchesWatch(void) {
    if (!watched) return YES;
    NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
    return matchesWindow(windows, boundsOf(focusedWindow), owner, watched);
}

static BOOL sameWindow(void) {
    id window = currentWindow();
    return window && CFEqual((__bridge CFTypeRef)window, (__bridge CFTypeRef)focusedWindow) && matchesWatch();
}

static int32_t bindWindow(uint32_t expectedOwner, uint32_t selected) {
        watched = selected;
        if (!AXIsProcessTrusted()) return -1;
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        owner = NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
        if (expectedOwner && expectedOwner != (uint32_t)owner) return -2;
        focusedWindow = currentWindow();
        return focusedWindow && matchesWatch() ? 1 : -2;
}

int32_t glint_scan(uint32_t expectedOwner, uint32_t selected) {
    @autoreleasepool {
        int32_t bound = bindWindow(expectedOwner, selected);
        if (bound < 0) return bound;

        NSSet *roles = [NSSet setWithArray:@[@"AXButton", @"AXCheckBox", @"AXRadioButton",
                                              @"AXPopUpButton", @"AXLink", @"AXMenuButton"]];
        NSMutableArray *nodes = [NSMutableArray arrayWithObject:focusedWindow];
        NSMutableArray *items = [NSMutableArray array], *names = [NSMutableArray array];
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
                continue;
            }
            NSArray *children = attribute(node, @"AXChildren");
            if (![children isKindOfClass:NSArray.class]) continue;
            if (children.count > 1200 - nodes.count) return -3;
            [nodes addObjectsFromArray:children];
        }
        if (!sameWindow()) return -2;
        elements = items;
        labels = names;
        return (int32_t)items.count;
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
    if (watched && !CGRectContainsRect(boundsOf(focusedWindow), bounds)) return NSZeroRect;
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
        NSPanel *ring = glintOutline(rect);
        for (int i = 0; i < 12; i++) {
            displayFor(0.15);
            if (!sample && !NSEqualRects(rect, liveRect(index))) {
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

// The worker retains the actual AX object during review. A new search with
// the same text cannot silently substitute a different control.
static uint8_t review(char action, NSRect rect, BOOL (^valid)(void)) {
    if (!watched || NSIsEmptyRect(rect) || !valid()) return 4;
    NSPanel *ring = glintOutline(rect);
    uint8_t result = 10;
    if (glintSend(STDOUT_FILENO, action)) {
        double until = NSProcessInfo.processInfo.systemUptime + 12;
        while (NSProcessInfo.processInfo.systemUptime < until) {
            displayFor(.08);
            char choice = 0;
            ssize_t n = recv(STDOUT_FILENO, &choice, 1, MSG_DONTWAIT);
            if (!n || (n < 0 && errno != EAGAIN && errno != EINTR)) break;
            if (!valid()) { result = 4; break; }
            if (n == 1) {
                if (choice == GlintApprove && NSProcessInfo.processInfo.systemUptime < until) result = 0;
                break;
            }
        }
    }
    [ring orderOut:nil];
    return result;
}

static BOOL belongsToTarget(id element) {
    pid_t pid = 0;
    id window = attribute(element, @"AXWindow");
    return window && CFEqual((__bridge CFTypeRef)window, (__bridge CFTypeRef)focusedWindow) &&
        AXUIElementGetPid((__bridge AXUIElementRef)element, &pid) == kAXErrorSuccess &&
        pid == owner && [attribute(element, @"AXEnabled") boolValue] && sameWindow();
}

uint8_t glint_press(uint64_t index) {
    @autoreleasepool {
        if (!watched || index >= elements.count) return 4;
        id button = elements[index];
        NSString *role = attribute(button, @"AXRole");
        NSRect rect = liveRect(index);
        BOOL (^valid)(void) = ^BOOL{
            return [role isEqual:attribute(button, @"AXRole")] &&
                [labels[index] isEqual:nameOf(button)] &&
                NSEqualRects(rect, screenRect(button)) && belongsToTarget(button);
        };
        uint8_t code = review(GlintPress, rect, valid);
        if (code) return code;
        if (!valid()) return 4;
        AXError error = AXUIElementPerformAction((__bridge AXUIElementRef)button, kAXPressAction);
        return error == kAXErrorSuccess ? 0 : 11;
    }
}

static id focusedField(void) {
    id app = CFBridgingRelease(AXUIElementCreateApplication(owner));
    return attribute(app, @"AXFocusedUIElement");
}

static BOOL editable(id field, CFRange *selection) {
    NSString *role = attribute(field, @"AXRole");
    if (![role isEqual:@"AXTextField"] && ![role isEqual:@"AXTextArea"]) return NO;
    NSString *subrole = attribute(field, @"AXSubrole");
    if ([subrole isEqual:@"AXSecureTextField"] || [attribute(field, @"AXProtectedContent") boolValue]) return NO;
    Boolean writable = false;
    return [attribute(field, @"AXFocused") boolValue] &&
        readAXValue(attribute(field, @"AXSelectedTextRange"), kAXValueCFRangeType, selection) &&
        selection->length == 0 && selection->location >= 0 &&
        AXUIElementIsAttributeSettable((__bridge AXUIElementRef)field, kAXSelectedTextAttribute, &writable)
            == kAXErrorSuccess && writable;
}

uint8_t glint_insert(uint32_t expectedOwner, uint32_t selected, const uint8_t *bytes, size_t count) {
    @autoreleasepool {
        if (!selected || !expectedOwner || !count || count > 4096) return 9;
        NSString *text = [[NSString alloc] initWithBytes:bytes length:count encoding:NSUTF8StringEncoding];
        if (!text || [text rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return 9;
        int32_t bound = bindWindow(expectedOwner, selected);
        if (bound < 0) return bound == -1 ? 3 : 4;
        id field = focusedField();
        CFRange caret;
        if (!field || !editable(field, &caret)) return 9;
        NSRect rect = screenRect(field);
        BOOL (^valid)(void) = ^BOOL{
            CFRange now;
            id current = focusedField();
            return current && CFEqual((__bridge CFTypeRef)field, (__bridge CFTypeRef)current) &&
                editable(field, &now) && now.location == caret.location &&
                NSEqualRects(rect, screenRect(field)) && belongsToTarget(field);
        };
        uint8_t code = review(GlintInsert, rect, valid);
        if (code) return code;
        if (!valid()) return 4;
        AXError error = AXUIElementSetAttributeValue((__bridge AXUIElementRef)field,
            kAXSelectedTextAttribute, (__bridge CFStringRef)text);
        return error == kAXErrorSuccess ? 0 : 11;
    }
}
