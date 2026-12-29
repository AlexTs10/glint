// Drive commands share mac.m's worker and its current verified window.
// New operations are allowlisted here even when the planner supplies valid JSON.
#import <signal.h>
#import "web.h"

typedef struct {
    NSString *__unsafe_unretained name;
    CGKeyCode code;
    CGEventFlags flags;
} GlintShortcut;

static const GlintShortcut *shortcutFor(NSString *name) {
    static const GlintShortcut keys[] = {
        {@"return", kVK_Return, 0}, {@"escape", kVK_Escape, 0}, {@"space", kVK_Space, 0},
        {@"tab", kVK_Tab, 0}, {@"shift+tab", kVK_Tab, kCGEventFlagMaskShift},
        {@"left", kVK_LeftArrow, 0}, {@"right", kVK_RightArrow, 0},
        {@"up", kVK_UpArrow, 0}, {@"down", kVK_DownArrow, 0},
        {@"home", kVK_Home, 0}, {@"end", kVK_End, 0}, {@"backspace", kVK_Delete, 0},
        {@"pageup", kVK_PageUp, 0}, {@"pagedown", kVK_PageDown, 0},
        {@"cmd+f", kVK_ANSI_F, kCGEventFlagMaskCommand}, {@"cmd+l", kVK_ANSI_L, kCGEventFlagMaskCommand},
        {@"cmd+a", kVK_ANSI_A, kCGEventFlagMaskCommand}, {@"cmd+c", kVK_ANSI_C, kCGEventFlagMaskCommand},
        {@"cmd+s", kVK_ANSI_S, kCGEventFlagMaskCommand}, {@"cmd+n", kVK_ANSI_N, kCGEventFlagMaskCommand},
        {@"cmd+o", kVK_ANSI_O, kCGEventFlagMaskCommand}, {@"cmd+t", kVK_ANSI_T, kCGEventFlagMaskCommand},
        {@"cmd+z", kVK_ANSI_Z, kCGEventFlagMaskCommand},
        {@"cmd+shift+z", kVK_ANSI_Z, kCGEventFlagMaskCommand | kCGEventFlagMaskShift},
        {@"cmd+plus", kVK_ANSI_Equal, kCGEventFlagMaskCommand | kCGEventFlagMaskShift},
        {@"cmd+minus", kVK_ANSI_Minus, kCGEventFlagMaskCommand},
        {@"cmd+0", kVK_ANSI_0, kCGEventFlagMaskCommand}
    };
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); ++i)
        if ([name isEqual:keys[i].name]) return &keys[i];
    return NULL;
}

// Coordinates refer to the unshadowed window, independent of Retina scale.
// Keep 1000 inside the last pixel. Never clamp a malformed request.
static BOOL drivePoints(NSString *text, CGRect window, BOOL drag, CGPoint *start, CGPoint *end) {
    if (CGRectIsNull(window) || window.size.width < 2 || window.size.height < 2) return NO;
    NSArray *parts = [text componentsSeparatedByString:@","];
    if (parts.count != (drag ? 4 : 2)) return NO;
    CGFloat values[4] = {0};
    for (NSUInteger i = 0; i < parts.count; ++i) {
        NSString *s = parts[i];
        if (!s.length || s.length > 4) return NO;
        for (NSUInteger j = 0; j < s.length; ++j) {
            unichar c = [s characterAtIndex:j];
            if (c < '0' || c > '9') return NO;
        }
        if (s.integerValue > 1000) return NO;
        BOOL y = i % 2;
        CGFloat span = y ? window.size.height : window.size.width;
        values[i] = (y ? window.origin.y : window.origin.x) + round((span-1)*s.integerValue/1000.);
    }
    *start = CGPointMake(values[0], values[1]);
    *end = drag ? CGPointMake(values[2], values[3]) : *start;
    return !drag || !CGPointEqualToPoint(*start, *end);
}

static BOOL driveScroll(NSString *text, int32_t *vertical, int32_t *horizontal) {
    *vertical = [text isEqual:@"up"] ? 5 : [text isEqual:@"down"] ? -5 : 0;
    *horizontal = [text isEqual:@"left"] ? 5 : [text isEqual:@"right"] ? -5 : 0;
    return *vertical || *horizontal;
}

static BOOL appNameAllowed(NSString *name) {
    NSCharacterSet *invalid = [NSCharacterSet characterSetWithCharactersInString:@"/:\\"];
    return name.length && name.length <= 128 && ![name hasPrefix:@"."] &&
        [name rangeOfCharacterFromSet:invalid].location == NSNotFound &&
        [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location == NSNotFound;
}

// Only resolve a unique application name from standard installation directories.
// No shell, URL handlers, documents, arguments or planner-controlled paths.
static NSURL *installedApplication(NSString *name) {
    if (!appNameAllowed(name)) return nil;
    if ([name caseInsensitiveCompare:@"Finder"] == NSOrderedSame)
        return [NSURL fileURLWithPath:@"/System/Library/CoreServices/Finder.app" isDirectory:YES];
    NSFileManager *fm = NSFileManager.defaultManager;
    NSURL *found = nil;
    NSArray *directories = @[@"/Applications", @"/System/Applications", @"/Applications/Utilities",
                              @"/System/Applications/Utilities", [NSHomeDirectory() stringByAppendingPathComponent:@"Applications"]];
    for (NSString *dir in directories) {
        NSURL *folder = [NSURL fileURLWithPath:dir isDirectory:YES];
        for (NSURL *url in [fm contentsOfDirectoryAtURL:folder includingPropertiesForKeys:nil
                                            options:NSDirectoryEnumerationSkipsHiddenFiles error:nil]) {
            if (![url.pathExtension isEqual:@"app"]) continue;
            NSString *file = url.lastPathComponent.stringByDeletingPathExtension;
            NSString *display = [fm displayNameAtPath:url.path];
            if ([display.pathExtension isEqual:@"app"]) display = display.stringByDeletingPathExtension;
            if ([file caseInsensitiveCompare:name] != NSOrderedSame &&
                [display caseInsensitiveCompare:name] != NSOrderedSame) continue;
            if (![url.URLByResolvingSymlinksInPath.path isEqual:url.path]) continue;
            NSBundle *bundle = [NSBundle bundleWithURL:url];
            if (![bundle.infoDictionary[@"CFBundlePackageType"] isEqual:@"APPL"] ||
                !bundle.bundleIdentifier.length || [bundle.bundleIdentifier isEqual:@"dev.glint.commandbar"] ||
                [bundle.infoDictionary[@"LSBackgroundOnly"] boolValue] || !bundle.executableURL) continue;
            if (found) return nil;
            found = url;
        }
    }
    return found;
}

// Prefer the active browser. Resolve the default scheme handler without
// passing the requested path/query to Launch Services during lookup.
static NSURL *browserApplication(NSWorkspace *workspace, NSURL *url) {
    NSRunningApplication *front = workspace.frontmostApplication;
    if (knownBrowser(front.bundleIdentifier)) return front.bundleURL;
    NSURL *probe = [NSURL URLWithString:[url.scheme stringByAppendingString:@"://example.invalid/"]];
    return [workspace URLForApplicationToOpenURL:probe];
}

static void launchDestination(NSWorkspace *workspace, NSURL *application, NSURL *webURL,
                              void (^completion)(NSRunningApplication *, NSError *)) {
    NSWorkspaceOpenConfiguration *config = NSWorkspaceOpenConfiguration.configuration;
    config.activates = YES;
    config.createsNewApplicationInstance = NO;
    config.promptsUserIfNeeded = NO;
    if (webURL) {
        [workspace openURLs:@[webURL] withApplicationAtURL:application configuration:config completionHandler:completion];
    } else {
        [workspace openApplicationAtURL:application configuration:config completionHandler:completion];
    }
}

static uint8_t openDestination(NSString *action, NSString *target) {
    if (watched) return 2;
    BOOL web = glintWebAction(action);
    NSURL *url = web ? glintWebURL(target) : nil;
    if (web && !url) return 29;
    NSWorkspace *workspace = NSWorkspace.sharedWorkspace;
    NSURL *application = web ? browserApplication(workspace, url) : installedApplication(target);
    if (!application) return web ? 30 : 24;
    pid_t source = NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
    BOOL (^valid)(void) = ^BOOL{
        if (IsSecureEventInputEnabled() || (owner && source != owner) ||
            NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier != source) return NO;
        if (owner && protectedElement(focusedField())) return NO;
        return !focusedWindow || (sameWindow() && CGRectEqualToRect(observedWindow, boundsOf(focusedWindow)));
    };
    uint8_t result = prepareInput(valid);
    if (result) return result;
    if (!web && ![installedApplication(target) isEqual:application]) return 4;
    if (!valid()) return 4;
    __block NSRunningApplication *app = nil;
    __block BOOL replied = NO;
    launchDestination(workspace, application, url, ^(NSRunningApplication *launched, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            app = error ? nil : launched;
            replied = YES;
        });
    });
    for (int i = 0; i < 120 && !replied; ++i) displayFor(.05);
    if (!app || app.terminated || app.processIdentifier <= 0 ||
        ![app.bundleURL.URLByResolvingSymlinksInPath.path isEqual:application.URLByResolvingSymlinksInPath.path]) return 11;
    // A standalone open only promises delivery. Further input requires a
    // fresh, verified foreground window in the destination process.
    if ([action isEqual:@"open_url"]) {
        NSString *message = [NSString stringWithFormat:@"B%d", app.processIdentifier];
        return glint_event((const uint8_t *)message.UTF8String, strlen(message.UTF8String)) ? 0 : 1;
    }
    for (int i = 0; i < 60; ++i) {
        displayFor(.05);
        if (!app.active) continue;
        int32_t binding = bindWindow(app.processIdentifier, 0);
        if (binding == -1) return 3;
        if (binding > 0) {
            NSString *message = [NSString stringWithFormat:@"B%d", owner];
            return glint_event((const uint8_t *)message.UTF8String, strlen(message.UTF8String)) ? 0 : 1;
        }
    }
    return 25;
}

// Do not accept a point merely because it lies in the target rectangle.
// The topmost hit must still belong to this window, even on a second display.
static id elementAtPoint(CGPoint p) {
    AXUIElementRef root = AXUIElementCreateSystemWide();
    AXUIElementRef raw = NULL;
    AXError status = AXUIElementCopyElementAtPosition(root, p.x, p.y, &raw);
    CFRelease(root);
    id hit = CFBridgingRelease(raw);
    pid_t pid = 0;
    if (status != kAXErrorSuccess || !hit || protectedElement(hit) ||
        AXUIElementGetPid((__bridge AXUIElementRef)hit, &pid) != kAXErrorSuccess || pid != owner) return nil;
    if ([hit isEqual:focusedWindow] || [attribute(hit, @"AXWindow") isEqual:focusedWindow]) return hit;
    return nil;
}

static NSRect pointerRect(CGPoint p) {
    return NSMakeRect(p.x - 9, NSMaxY(NSScreen.screens.firstObject.frame) - p.y - 9, 18, 18);
}

static void markDriveEvent(CGEventRef event, CGEventFlags flags) {
    CGEventSetFlags(event, flags);
    CGEventSetIntegerValueField(event, kCGEventSourceUserData, 0x474C494E54);
}

static void postDriveEvent(CGEventRef event, CGEventFlags flags) {
    markDriveEvent(event, flags);
    CGEventPostToPid(owner, event);
}

// The panel terminates workers with SIGTERM on interruption. While a mouse
// button or key is down, finish its matching up event before terminating.
static volatile sig_atomic_t driveInterrupted;
static void interruptDrive(int signalNumber) {
    driveInterrupted = signalNumber;
}

static BOOL inputIdle(void) {
    CGEventFlags flags = CGEventSourceFlagsState(kCGEventSourceStateHIDSystemState);
    return !(flags & (kCGEventFlagMaskCommand | kCGEventFlagMaskShift | kCGEventFlagMaskControl | kCGEventFlagMaskAlternate)) &&
        !CGEventSourceButtonState(kCGEventSourceStateHIDSystemState, kCGMouseButtonLeft) &&
        !CGEventSourceButtonState(kCGEventSourceStateHIDSystemState, kCGMouseButtonRight);
}

static BOOL cursorAt(CGPoint p) {
    NSPoint pos = NSEvent.mouseLocation;
    return hypot(pos.x-p.x, NSMaxY(NSScreen.screens.firstObject.frame)-pos.y-p.y) <= 4;
}

static uint8_t sendPair(const GlintShortcut *key, CGPoint start, CGPoint end, int clickCount) {
    BOOL drag = !CGPointEqualToPoint(start, end);
    CGEventRef down = key ? CGEventCreateKeyboardEvent(NULL, key->code, true) :
        CGEventCreateMouseEvent(NULL, kCGEventLeftMouseDown, start, kCGMouseButtonLeft);
    CGEventRef up = key ? CGEventCreateKeyboardEvent(NULL, key->code, false) :
        CGEventCreateMouseEvent(NULL, kCGEventLeftMouseUp, start, kCGMouseButtonLeft);
    if (!down || !up) {
        if (down) CFRelease(down);
        if (up) CFRelease(up);
        return 11;
    }
    if (!key) {
        CGEventSetIntegerValueField(down, kCGMouseEventClickState, clickCount);
        CGEventSetIntegerValueField(up, kCGMouseEventClickState, clickCount);
    }
    struct sigaction action = {0}, previous;
    action.sa_handler = interruptDrive;
    sigemptyset(&action.sa_mask);
    driveInterrupted = 0;
    uint8_t result = 11;
    if (sigaction(SIGTERM, &action, &previous) == 0) {
        result = 4;
        if (!driveInterrupted && inFront() && inputIdle() && !IsSecureEventInputEnabled()) {
            postDriveEvent(down, key ? key->flags : 0);
            result = 0;
            CGPoint current = start;
            if (drag) {
                for (int i = 1; i <= 14; ++i) {
                    displayFor(.012);
                    if (driveInterrupted || !inputIdle() || !cursorAt(current) || !inFront() || IsSecureEventInputEnabled() ||
                        !sameWindow() || !CGRectEqualToRect(observedWindow, boundsOf(focusedWindow))) {
                        result = 4;
                        break;
                    }
                    double t = i / 14.;
                    CGPoint next = CGPointMake(start.x+(end.x-start.x)*t, start.y+(end.y-start.y)*t);
                    if (!elementAtPoint(next) || driveInterrupted || !cursorAt(current)) { result = 4; break; }
                    CGEventRef move = CGEventCreateMouseEvent(NULL, kCGEventLeftMouseDragged, next, kCGMouseButtonLeft);
                    if (!move || CGWarpMouseCursorPosition(next) != kCGErrorSuccess) {
                        if (move) CFRelease(move);
                        result = 11;
                        break;
                    }
                    postDriveEvent(move, 0);
                    CFRelease(move);
                    current = next;
                }
                CGEventSetLocation(up, current);
            }
            postDriveEvent(up, key ? key->flags : 0);
        }
        sigaction(SIGTERM, &previous, NULL);
        if (driveInterrupted) _exit(128 + SIGTERM);
    }
    CFRelease(down);
    CFRelease(up);
    return result;
}

static uint8_t keyAction(const GlintShortcut *key, CGRect window) {
    id field = focusedField();
    if (protectedElement(field)) return 26;
    if (!field) return 9;
    NSRect rect = screenRect(field);
    if (NSIsEmptyRect(rect)) rect = screenRect(focusedWindow);
    BOOL (^valid)(void) = ^BOOL{
        return inFront() && sameWindow() && CGRectEqualToRect(window, boundsOf(focusedWindow)) &&
            !IsSecureEventInputEnabled() && !protectedElement(field) && [field isEqual:focusedField()];
    };
    if (NSIsEmptyRect(rect)) return 4;
    uint8_t result = prepareInput(valid);
    if (result) return result;
    if (!valid()) return 4;
    return sendPair(key, CGPointZero, CGPointZero, 0);
}

static uint8_t pointerAction(NSString *action, NSString *target, CGRect window) {
    BOOL scroll = [action isEqual:@"scroll"], drag = [action isEqual:@"drag"];
    BOOL move = [action isEqual:@"move"], twice = [action isEqual:@"double_click"];
    CGPoint start, end;
    int32_t vertical = 0, horizontal = 0;
    if (scroll) {
        if (!driveScroll(target, &vertical, &horizontal)) return 2;
        start = end = CGPointMake(CGRectGetMidX(window), CGRectGetMidY(window));
    } else {
        if (!watched || !(drag || move || twice || [action isEqual:@"click_at"]) ||
            !drivePoints(target, window, drag, &start, &end)) return 2;
    }
    id first = elementAtPoint(start);
    id last = drag ? elementAtPoint(end) : first;
    if (!first || !last) return 4;
    NSRect rect = pointerRect(start);
    BOOL (^valid)(void) = ^BOOL{
        return inFront() && sameWindow() && CGRectEqualToRect(window, boundsOf(focusedWindow)) &&
            !IsSecureEventInputEnabled() && !protectedElement(focusedField()) &&
            [first isEqual:elementAtPoint(start)] && (!drag || [last isEqual:elementAtPoint(end)]);
    };
    uint8_t result = prepareInput(valid);
    if (result) return result;
    if (!valid() || !inputIdle() || !driveTo(rect, valid) || !cursorAt(start)) return 4;
    if (move || scroll) {
        CGEventRef event = scroll ?
            CGEventCreateScrollWheelEvent(NULL, kCGScrollEventUnitLine, 2, vertical, horizontal) :
            CGEventCreateMouseEvent(NULL, kCGEventMouseMoved, start, kCGMouseButtonLeft);
        if (!event) return 11;
        CGEventSetLocation(event, start);
        postDriveEvent(event, 0);
        CFRelease(event);
        return 0;
    }
    result = sendPair(NULL, start, end, 1);
    if (!twice || result) return result;
    displayFor(.045);
    if (!valid() || !cursorAt(start)) return 4;
    return sendPair(NULL, start, end, 2);
}

uint8_t glint_control(const uint8_t *verb, size_t len, const uint8_t *target, size_t count) {
    @autoreleasepool {
        if (!driving || !session || sample ||
            !len || len > 32 || !count || count > 512) return 2;
        NSString *action = [[NSString alloc] initWithBytes:verb length:len encoding:NSUTF8StringEncoding];
        NSString *value = [[NSString alloc] initWithBytes:target length:count encoding:NSUTF8StringEncoding];
        if (!action || !value) return 2;
        if ([action isEqual:@"open_app"] || glintWebAction(action)) return openDestination(action, value);
        if (!focusedWindow || !inFront() || !sameWindow() || CGRectIsNull(observedWindow) ||
            !CGRectEqualToRect(observedWindow, boundsOf(focusedWindow))) return 4;
        if (IsSecureEventInputEnabled() || protectedElement(focusedField())) return 26;
        if ([action isEqual:@"key"]) {
            const GlintShortcut *key = shortcutFor(value);
            return key ? keyAction(key, observedWindow) : 2;
        }
        return pointerAction(action, value, observedWindow);
    }
}
