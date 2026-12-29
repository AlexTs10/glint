#import "../mac.m"
#import "../planner.m"
#import "../decision.m"
#import "../watch.m"

// In the child test process, exercise the automatic focus handoff
// against the disposable AppKit sample. No other application's AX is used.
static int driveSample(void) {
    NSData *input = [NSFileHandle.fileHandleWithStandardInput readDataToEndOfFile];
    NSString *command = [[NSString alloc] initWithData:input encoding:NSUTF8StringEncoding];
    if (glint_demo() != 2) return 1;
    watched = 101;
    driving = YES;
    NSString *event = [NSString stringWithFormat:@"L%@\nA0", command];
    glint_event((const uint8_t *)event.UTF8String, strlen(event.UTF8String));
    BOOL changed = [command isEqual:@"click Changed"];
    __block int checks = 0;
    int result = prepareInput(^BOOL{
        return !changed || ++checks == 1;
    });
    if (result) return result;
    [buttons[0] performClick:nil];
    return [buttons[0].title isEqual:@"Hide notes"] ? 0 : 1;
}

static NSDictionary *windowInfo(CGWindowID number, CGRect frame) {
    return @{(id)kCGWindowOwnerPID:@42, (id)kCGWindowNumber:@(number),
             (id)kCGWindowLayer:@0, (id)kCGWindowAlpha:@1,
             (id)kCGWindowBounds:CFBridgingRelease(CGRectCreateDictionaryRepresentation(frame))};
}

static void testBinding(void) {
    CGRect rect = CGRectMake(50,20,400,300);
    NSDictionary *first = windowInfo(1, rect);
    NSDictionary *second = windowInfo(2, CGRectOffset(rect, 5, 0));
    assert(matchesWindow(@[first], rect, 42, 1, YES));
    assert(!matchesWindow(@[first], rect, 43, 1, YES));
    assert(!matchesWindow(@[first], CGRectOffset(rect, 5, 0), 42, 1, YES));
    NSArray *behind = @[second, first];
    assert(!matchesWindow(behind, rect, 42, 1, YES));
    assert(matchesWindow(behind, rect, 42, 1, NO));
    NSArray *twins = @[first, windowInfo(3, rect)];
    assert(!matchesWindow(twins, rect, 42, 1, YES));
    assert(matchingWindow(@[first], rect, 42, YES) == 1);
    assert(!matchingWindow(behind, rect, 42, YES));
    assert(!matchingWindow(twins, rect, 42, YES));
}

static void frame(GlintWatch *watch, int width, SCFrameStatus status) {
    CVPixelBufferRef pixels;
    assert(CVPixelBufferCreate(NULL, width, 60, kCVPixelFormatType_32BGRA, NULL, &pixels) == kCVReturnSuccess);
    CVPixelBufferLockBaseAddress(pixels, 0);
    memset(CVPixelBufferGetBaseAddress(pixels), 255, CVPixelBufferGetDataSize(pixels));
    CVPixelBufferUnlockBaseAddress(pixels, 0);
    CMVideoFormatDescriptionRef description;
    assert(CMVideoFormatDescriptionCreateForImageBuffer(NULL, pixels, &description) == noErr);
    CMSampleBufferRef sample;
    CMSampleTimingInfo timing = {CMTimeMake(1,15), kCMTimeZero, kCMTimeInvalid};
    assert(CMSampleBufferCreateReadyWithImageBuffer(NULL, pixels, description, &timing, &sample) == noErr);
    NSArray *attachments = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample, true);
    NSMutableDictionary *meta = attachments.firstObject;
    meta[SCStreamFrameInfoStatus] = @(status);
    [watch receive:sample stream:nil];
    CFRelease(sample);
    CFRelease(description);
    CVPixelBufferRelease(pixels);
}

static void testSession(Glint *app) {
    testBinding();
    assert([threadOptions()[@"isolatedDynamicTools"] boolValue]);
    assert([threadOptions()[@"dynamicTools"] count] == 0);
    assert([planInput(@"Sample", nil) count] == 1);
    GlintWatch *watch = [GlintWatch new];
    watch.name = @"Sample";
    watch.windowID = 101;
    watch.owner = getpid(); // Simulate a pinned app distinct from the frontmost one.
    watch.context = [CIContext contextWithOptions:nil];
    [watch showPreview];
    frame(watch, 80, SCFrameStatusComplete);
    frame(watch, 120, SCFrameStatusComplete);
    pump(.15);
    assert(watch.ready);
    NSData *jpeg = [watch planningImage];
    assert(jpeg.length > 10);
    NSArray *vision = planInput(@"show", jpeg);
    assert([vision[1][@"url"] hasPrefix:@"data:image/jpeg;base64,"]);
    assert(CGImageGetWidth((__bridge CGImageRef)watch.preview.layer.contents) == 120);
    frame(watch, 80, SCFrameStatusIdle);
    pump(.04);
    assert(watch.ready);
    frame(watch, 80, SCFrameStatusSuspended);
    pump(.05);
    assert(!watch.ready && !watch.preview.layer.contents);
    frame(watch, 120, SCFrameStatusComplete);
    pump(.1);
    assert(watch.ready);
    app.watch = watch;
    app.executable = NSBundle.mainBundle.executableURL;
    [app show];
    input(app, @"click Show notes");
    [app runCommand];
    // Simulate foreground identity only in the panel. This fixture never
    // touches a real app or its accessibility tree.
    app.target = NSWorkspace.sharedWorkspace.frontmostApplication;
    waitForWorker(app);
    assert(app.panel.visible && [app.note.stringValue containsString:@"Finished"]);
    [app show];
    input(app, @"type Sample");
    [app runCommand];
    assert(app.worker);
    input(app, @"click Changed");
    assert(!app.worker && !app.channel);
    [app runCommand];
    app.target = NSWorkspace.sharedWorkspace.frontmostApplication;
    waitForWorker(app);
    assert([app.note.stringValue containsString:@"shared window"]);
    frame(watch, 150, SCFrameStatusComplete);
    input(app, @"stop");
    [app runCommand];
    pump(.1);
    assert(![watch planningImage]);
    assert(!watch.ready && !watch.panel && !watch.preview.layer.contents && !app.panel.visible);
    puts("Window binding, frame coalescing, automatic input and cancellation passed.");
}

// Feed only synthetic events through the real request and response validators.
@interface ScriptedPlanner : GlintPlanner
@property(nonatomic, strong) NSMutableArray *script;
@property(nonatomic, copy) NSDictionary *submittedContext;
@property(nonatomic, copy) NSArray *submittedInput;
@end
@implementation ScriptedPlanner
- (void)prepare {}
- (NSDictionary *)nextEvent {
    NSDictionary *event = self.script.firstObject;
    if (event) [self.script removeObjectAtIndex:0];
    return event;
}
- (BOOL)send:(NSDictionary *)message {
    if ([message[@"method"] isEqual:@"turn/start"] && [message[@"params"][@"input"] count]) {
        self.submittedInput = message[@"params"][@"input"];
        NSString *text = message[@"params"][@"input"][0][@"text"];
        self.submittedContext = [NSJSONSerialization JSONObjectWithData:[text dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    }
    return YES;
}
@end

static NSDictionary *chatEvent(NSString *json) {
    return @{@"method":@"item/completed", @"params":@{@"threadId":@"t", @"turnId":@"r",
        @"item":@{@"type":@"agentMessage", @"text":json}}};
}

static ScriptedPlanner *scripted(NSString *account, BOOL isolated, NSString *status, NSString *verb) {
    ScriptedPlanner *p = [ScriptedPlanner new];
    p.queue = dispatch_queue_create("dev.glint.test", DISPATCH_QUEUE_SERIAL);
    NSString *json = [NSString stringWithFormat:@"{\"kind\":\"action\",\"message\":\"\",\"steps\":[{\"action\":\"%@\",\"target\":\"Find\"}]}", verb];
    p.script = [@[
        @{@"id":@1, @"result":@{}},
        @{@"id":@2, @"result":@{@"account":@{@"type":account}}},
        @{@"id":@3, @"result":@{@"isolatedDynamicTools":@(isolated), @"modelProvider":@"openai", @"thread":@{@"id":@"t"}}},
        @{@"id":@4, @"result":@{@"turn":@{@"id":@"r"}}},
        chatEvent(json),
        @{@"method":@"turn/completed", @"params":@{@"threadId":@"t", @"turn":@{@"id":@"r", @"status":status}}}
    ] mutableCopy];
    p.failure = [p handshake];
    return p;
}

static void testPlanner(Glint *app) {
    [app resetSession];
    assert(scripted(@"apiKey", YES, @"completed", @"find").failure == -2);
    assert(scripted(@"chatgpt", NO, @"completed", @"find").failure == -5);
    assert(![scripted(@"chatgpt", YES, @"failed", @"find") responseFor:@[]]);
    ScriptedPlanner *old = scripted(@"chatgpt", YES, @"completed", @"find");
    [old plan:@"synthetic" image:nil completion:^(NSData *plan, int32_t error) { assert(0); }];
    [old cancel];
    pump(.05);
    [app show];
    app.codexItem.state = NSControlStateValueOn;
    NSString *ask = @"Which button should I use to locate a word? Point to Find.";
    app.planner = scripted(@"chatgpt", YES, @"completed", @"click");
    input(app, ask);
    [app runCommand];
    waitForWorker(app);
    assert([app.note.stringValue containsString:@"Try “find”"]);
    app.planner = scripted(@"chatgpt", YES, @"completed", @"find");
    input(app, ask);
    [app runCommand];
    waitForWorker(app);
    assert([app.note.stringValue containsString:@"active window"] && !app.steps.count);
    [app resetSession];
    if (getenv("GLINT_TEST_CODEX")) {
        [app submitCommand:@"Hey there"];
        for (int i=0; i<600 && app.worker; i++) pump(.05);
        assert(!app.worker && app.session.reply.length && !app.steps.count);
        GlintPlanner *warm = app.planner;
        // Test actual Drive proposals with synthetic controls, without an executor.
        for (NSString *request in @[@"Type the exact text “Hey there” at the current caret", ask, @"Chrome"]) {
            [app.session begin:request];
            BOOL launch = [request isEqual:@"Chrome"];
            if (launch) app.session.bindingError = 4;
            NSDictionary *snapshot = @{@"app":@"TextEdit", @"controls":launch ? @[] : @[@"Find"], @"request":request};
            NSDictionary *context = [app.session context:snapshot pinned:NO];
            NSData *json = [NSJSONSerialization dataWithJSONObject:context options:0 error:nil];
            __block BOOL replied = NO;
            [warm plan:[[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding] image:nil
                 completion:^(NSData *response, int32_t error) {
                NSLog(@"Synthetic Drive response error %d, %@", error, [[NSString alloc] initWithData:response encoding:NSUTF8StringEncoding]);
                assert(!error && [app.session accept:response] == 1);
                NSString *verb = launch ? @"open_app" : [request isEqual:ask] ? @"find" : @"type";
                NSString *target = launch ? @"Google Chrome" : [request isEqual:ask] ? @"Find" : @"Hey there";
                assert([app.session.pending[@"action"] isEqual:verb] && [app.session.pending[@"target"] isEqual:target]);
                replied = YES;
            }];
            for (int i=0; i<600 && !replied; i++) pump(.05);
            assert(replied && !warm.cancelled);
        }
    }
    [app resetSession];
    app.codexItem.state = NSControlStateValueOff;
}

static NSDictionary *planOverSocket(Glint *app, NSDictionary *context) {
    int fds[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, fds));
    app.worker = [NSTask new];
    app.channel = [[NSFileHandle alloc] initWithFileDescriptor:fds[0] closeOnDealloc:YES];
    app.steps = [NSMutableArray array];
    [app.session begin:context[@"request"]];
    NSData *request = [NSJSONSerialization dataWithJSONObject:context options:0 error:nil];
    [app planRequest:[[NSString alloc] initWithData:request encoding:NSUTF8StringEncoding]];
    for (int i=0; i<100 && app.planner && !app.session.pending; i++) pump(.01);
    struct timeval limit = {2,0};
    setsockopt(fds[1], SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit));
    int32_t n;
    assert(recv(fds[1], &n, sizeof(n), MSG_WAITALL) == sizeof(n) && n > 0 && n < 1024);
    NSMutableData *data = [NSMutableData dataWithLength:n];
    assert(recv(fds[1], data.mutableBytes, n, MSG_WAITALL) == n);
    NSDictionary *plan = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    close(fds[1]);
    [app cancelWork];
    return plan;
}

// Simulate a cached prediction and check what actually reaches a Codex turn.
static void testHandoff(Glint *app, NSDictionary *context, NSDictionary *prediction, NSString *hint) {
    [app resetSession];
    GlintDecider *previous = app.decider;
    NSInteger enabled = app.localItem.state;
    app.localItem.state = NSControlStateValueOn;
    app.codexItem.state = NSControlStateValueOn;
    app.decider = [GlintDecider new];
    app.decider.ready = YES;
    app.decider.context = context;
    app.decider.answer = prediction;
    ScriptedPlanner *planner = scripted(@"chatgpt", YES, @"completed", @"find");
    app.planner = planner;
    NSDictionary *plan = planOverSocket(app, context);
    assert(([plan isEqual:@{@"steps":@[@{@"action":@"find",@"target":@"Find"}]}]));
    NSMutableDictionary *expected = context.mutableCopy;
    expected[@"mode"] = @"drive";
    expected[@"pinned"] = @NO;
    expected[@"canOpenApps"] = @YES;
    expected[@"awaitingClarification"] = @NO;
    if (hint) expected[@"suggestedControl"] = hint;
    assert([planner.submittedContext isEqual:expected]);
    app.decider = previous;
    app.localItem.state = enabled;
    app.codexItem.state = NSControlStateValueOff;
}

static void testDecider(Glint *app) {
    NSArray *controls = @[@"Save", @"Share", @"New", @"Delete", @"Search", @"Print"];
    NSDictionary *click = @{@"app":@"Notes", @"request":@"Click Share", @"controls":controls};
    assert(usable(click));
    assert(!usable(@{@"controls":@[]}));
    assert(!usable(@{@"controls":@[@"Save", @"SAVE"]}));
    NSDictionary *likely = @{@"index":@1, @"probability":@.95, @"intent":@"click", @"confidence":@.92};
    interpret(likely, controls, ^(NSString *label, BOOL point) {
        assert([label isEqual:@"Share"] && !point);
    });
    NSMutableDictionary *find = likely.mutableCopy;
    find[@"intent"] = @"find";
    interpret(find, controls, ^(NSString *label, BOOL point) {
        assert([label isEqual:@"Share"] && point);
    });
    for (NSDictionary *bad in @[@{@"index":@8}, @{@"intent":@"plan"}, @{@"confidence":@.2},
                                @{@"probability":@.1}, @{@"intent":@"type"}]) {
        NSMutableDictionary *r = likely.mutableCopy;
        [r addEntriesFromDictionary:bad];
        interpret(r, controls, ^(NSString *label, BOOL point) { assert(!label && !point); });
    }
    testHandoff(app, click, likely, @"Share");
    testHandoff(app, click, @{}, nil);
    testHandoff(app, click, nil, nil); // A pending prediction times out.
    [app resetSession];
    GlintDecider *previous = app.decider;
    NSInteger enabled = app.localItem.state;
    app.localItem.state = NSControlStateValueOn;
    app.decider = [GlintDecider new];
    app.decider.ready = YES;
    NSDictionary *point = @{@"app":@"Notes", @"request":@"Find Share", @"controls":controls};
    app.decider.context = point;
    app.decider.answer = find;
    NSDictionary *plan = planOverSocket(app, point);
    assert(([plan isEqual:@{@"steps":@[@{@"action":@"find",@"target":@"Share"}]}]));
    app.localItem.state = enabled;
    app.decider = previous;
    if (!getenv("GLINT_TEST_JEV")) return;
    for (int i=0; i<400 && !app.decider.ready; i++) pump(.05);
    assert(app.decider.ready);
    [app show];
    app.candidates = controls;
    app.candidateApp = @"Notes";
    [app.voice setValue:@YES forKey:@"active"];
    app.voice.changed(@"Click Save", @"Listening…");
    pump(.13);
    CFTimeInterval correctedAt = CACurrentMediaTime();
    app.voice.changed(@"Click Share", @"Listening…");
    for (int i=0; i<135 && ![app.note.stringValue containsString:@"Share"]; i++) pump(.015);
    assert(app.voice.active && !app.worker && [app.note.stringValue containsString:@"Share"]);
    NSLog(@"Corrected partial to Jev hint %.0f ms", (CACurrentMediaTime()-correctedAt)*1000);
    [app.voice stop];
    [app endSuggestions];
    __block BOOL called = NO;
    [app.decider predict:click completion:^(NSString *target, BOOL point) {
        assert([target isEqual:@"Share"] && !point);
        called = YES;
    }];
    assert(called); // Synchronous reuse for an unchanged transcript and controls.
    NSMutableDictionary *changed = click.mutableCopy;
    changed[@"controls"] = @[@"Save", @"New", @"Delete"];
    called = NO;
    [app.decider predict:changed completion:^(NSString *target, BOOL point) {
        assert(![target isEqual:@"Share"]);
        called = YES;
    }];
    assert(!called);
    for (int i=0; i<100 && !called; i++) pump(.02);
    assert(called);
    [app.decider predict:click completion:^(NSString *t, BOOL p) { assert(0); }];
    [app cancelWork];
    pump(.3);
    assert(!app.worker && !app.channel);
    puts("Live Jev correction, cache, read-only plan, target changes and cancellation passed.");
}
