#import "../mac.m"
#import "../planner.m"
#import "../decision.m"
#import "../watch.m"

// In the child test process, exercise the real outline and review socket
// against the disposable AppKit sample. No other application's AX is used.
static int reviewSample(void) {
    NSData *input = [NSFileHandle.fileHandleWithStandardInput readDataToEndOfFile];
    NSString *command = [[NSString alloc] initWithData:input encoding:NSUTF8StringEncoding];
    if (glint_demo() != 2) return 1;
    watched = 101;
    mayAct = YES;
    NSString *event = [NSString stringWithFormat:@"L%@\nA0", command];
    glint_event((const uint8_t *)event.UTF8String, strlen(event.UTF8String));
    NSRect rect = [sample convertRectToScreen:buttons[0].frame];
    BOOL changed = [command isEqual:@"click Changed"];
    __block int checks = 0;
    int result = review([command hasPrefix:@"type "] ? GlintInsert : GlintPress, rect, ^BOOL{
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

static void waitForReview(Glint *app) {
    for (int i = 0; i < 80 && app.approve.hidden && app.worker; i++) pump(.035);
    assert(app.worker && !app.approve.hidden);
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
    waitForReview(app);
    assert([app.approve.title isEqual:@"Confirm Click"]);
    render(app.panel.contentView, @"review.png");
    [app.approve performClick:nil];
    waitForWorker(app);
    assert(app.panel.visible && [app.note.stringValue containsString:@"Finished"]);
    [app show];
    input(app, @"type Sample");
    [app runCommand];
    waitForReview(app);
    assert([app.approve.title isEqual:@"Insert Text"]);
    input(app, @"click Changed");
    assert(app.approve.hidden && !app.worker && !app.channel);
    [app runCommand];
    waitForWorker(app);
    assert([app.note.stringValue containsString:@"Target changed"]);
    frame(watch, 150, SCFrameStatusComplete);
    input(app, @"stop");
    [app runCommand];
    pump(.1);
    assert(![watch planningImage]);
    assert(!watch.ready && !watch.panel && !watch.preview.layer.contents && !app.panel.visible);
    puts("Window binding, frame coalescing, review and cancellation passed.");
}

// Feed only synthetic events through the real request and response validators.
@interface ScriptedPlanner : GlintPlanner
@property(nonatomic, strong) NSMutableArray *script;
@property(nonatomic, copy) NSDictionary *submittedContext;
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
        NSString *text = message[@"params"][@"input"][0][@"text"];
        self.submittedContext = [NSJSONSerialization JSONObjectWithData:[text dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    }
    return YES;
}
@end

static ScriptedPlanner *scripted(NSString *account, BOOL isolated, NSString *status, NSString *verb) {
    ScriptedPlanner *p = [ScriptedPlanner new];
    p.queue = dispatch_queue_create("dev.glint.test", DISPATCH_QUEUE_SERIAL);
    NSString *json = [NSString stringWithFormat:@"{\"kind\":\"action\",\"message\":\"\",\"steps\":[{\"action\":\"%@\",\"target\":\"Find\"}]}", verb];
    p.script = [@[
        @{@"id":@1, @"result":@{}},
        @{@"id":@2, @"result":@{@"account":@{@"type":account}}},
        @{@"id":@3, @"result":@{@"isolatedDynamicTools":@(isolated), @"modelProvider":@"openai", @"thread":@{@"id":@"t"}}},
        @{@"id":@4, @"result":@{@"turn":@{@"id":@"r"}}},
        @{@"method":@"item/completed", @"params":@{@"threadId":@"t", @"turnId":@"r",
            @"item":@{@"type":@"agentMessage", @"text":json}}},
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
    app.mode = @"preview";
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
    assert([app.note.stringValue isEqual:@"Preview   find Find"]);
    [app resetSession];
    if (getenv("GLINT_TEST_CODEX")) {
        input(app, @"Hey there");
        [app runCommand];
        for (int i=0; i<600 && app.worker; i++) pump(.05);
        assert(!app.worker && app.session.reply.length && !app.steps.count);
        GlintPlanner *warm = app.planner;
        input(app, @"Type Hey there");
        [app runCommand];
        for (int i=0; i<600 && app.worker; i++) pump(.05);
        assert(!app.worker && warm == app.planner && [app.note.stringValue isEqual:@"Preview   type Hey there"]);
        // This path uses no desktop, user transcript, or microphone.
        [app.voice setValue:@YES forKey:@"active"];
        [app.voice transcript:@"Which button" final:NO];
        pump(.55);
        [app.voice transcript:ask final:NO];
        CFTimeInterval start = CACurrentMediaTime();
        for (int i=0; i<600 && (app.voice.active || app.worker); ++i) pump(.05);
        NSLog(@"Synthetic last partial to live preview %.0f ms, %@", (CACurrentMediaTime()-start)*1000, app.note.stringValue);
        assert([app.note.stringValue.lowercaseString containsString:@"preview   find find"]);
    }
    [app resetSession];
    app.codexItem.state = NSControlStateValueOff;
    app.mode = @"background";
}

static NSDictionary *planOverSocket(Glint *app, NSDictionary *context, NSString *mode) {
    int fds[2];
    assert(!socketpair(AF_UNIX, SOCK_STREAM, 0, fds));
    app.worker = [NSTask new];
    app.channel = [[NSFileHandle alloc] initWithFileDescriptor:fds[0] closeOnDealloc:YES];
    app.taskMode = mode;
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
    NSDictionary *plan = planOverSocket(app, context, @"background");
    assert(([plan isEqual:@{@"steps":@[@{@"action":@"find",@"target":@"Find"}]}]));
    NSMutableDictionary *expected = context.mutableCopy;
    expected[@"mode"] = @"background";
    expected[@"pinned"] = @NO;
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
    interpret(likely, controls, NO, ^(NSString *label, BOOL point) {
        assert([label isEqual:@"Share"] && !point);
    });
    interpret(likely, controls, YES, ^(NSString *label, BOOL point) {
        assert([label isEqual:@"Share"] && point);
    });
    for (NSDictionary *bad in @[@{@"index":@8}, @{@"intent":@"plan"}, @{@"confidence":@.2},
                                @{@"probability":@.1}, @{@"intent":@"type"}]) {
        NSMutableDictionary *r = likely.mutableCopy;
        [r addEntriesFromDictionary:bad];
        interpret(r, controls, YES, ^(NSString *label, BOOL point) { assert(!label && !point); });
    }
    testHandoff(app, click, likely, @"Share");
    testHandoff(app, click, @{}, nil);
    testHandoff(app, click, nil, nil); // A pending prediction times out.
    if (!getenv("GLINT_TEST_JEV")) return;
    for (int i=0; i<400 && !app.decider.ready; i++) pump(.05);
    assert(app.decider.ready);
    [app show];
    app.mode = @"guide";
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
    [app.decider predict:click guide:NO completion:^(NSString *target, BOOL point) {
        assert([target isEqual:@"Share"] && !point);
        called = YES;
    }];
    assert(called); // Synchronous reuse for an unchanged transcript and controls.
    NSDictionary *plan = planOverSocket(app, click, @"guide");
    assert(([plan isEqual:@{@"steps":@[@{@"action":@"find",@"target":@"Share"}]}]));
    NSMutableDictionary *changed = click.mutableCopy;
    changed[@"controls"] = @[@"Save", @"New", @"Delete"];
    called = NO;
    [app.decider predict:changed guide:YES completion:^(NSString *target, BOOL point) {
        assert(![target isEqual:@"Share"]);
        called = YES;
    }];
    assert(!called);
    for (int i=0; i<100 && !called; i++) pump(.02);
    assert(called);
    [app.decider predict:click guide:NO completion:^(NSString *t, BOOL p) { assert(0); }];
    [app cancelWork];
    pump(.3);
    assert(!app.worker && app.approve.hidden);
    app.mode = @"background";
    puts("Live Jev correction, cache, read-only plan, target changes and cancellation passed.");
}
