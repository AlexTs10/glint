// Feed synthetic buffers to the watch without creating a picker or stream.
static void paintWindow(GlintWatch *watch, uint8_t shade) {
    CVPixelBufferRef pixels;
    assert(CVPixelBufferCreate(NULL, 120, 60, kCVPixelFormatType_32BGRA, NULL, &pixels) == kCVReturnSuccess);
    assert(CVPixelBufferLockBaseAddress(pixels, 0) == kCVReturnSuccess);
    uint8_t *base = CVPixelBufferGetBaseAddress(pixels);
    memset(base, 255, CVPixelBufferGetDataSize(pixels));
    for (size_t y = 16; y < 25; y++) {
        uint8_t *row = base + y*CVPixelBufferGetBytesPerRow(pixels);
        for (size_t x = 25; x < 42; x++) memset(row + 4*x, shade, 3);
    }
    CVPixelBufferUnlockBaseAddress(pixels, 0);
    [watch enqueue:(__bridge id)pixels stream:nil];
    CVPixelBufferRelease(pixels);
}

static void testPerception(void) {
    GlintWatch *watch = [GlintWatch new];
    watch.context = [CIContext contextWithOptions:nil];
    watch.name = @"Sample";
    assert(!watch.revision);
    frame(watch, 120, SCFrameStatusComplete);
    pump(.05);
    NSUInteger first = watch.revision;
    assert(watch.ready && first);
    __block NSData *initial = nil;
    __block int calls = 0;
    for (int i = 0; i < 2; i++) {
        [watch observeAfterRevision:0 completion:^(NSData *jpeg, NSUInteger revision) {
            assert(NSThread.isMainThread && jpeg.length > 10 && revision == first);
            if (initial) assert(initial == jpeg); // Shared in-flight encode.
            initial = jpeg;
            calls++;
        }];
    }
    for (int i = 0; i < 100 && calls < 2; i++) pump(.01);
    assert(calls == 2);
    paintWindow(watch, 247); // Low-level noise.
    pump(.04);
    frame(watch, 120, SCFrameStatusIdle);
    [watch observeAfterRevision:first completion:^(NSData *jpeg, NSUInteger revision) {
        assert(!jpeg && revision == first);
        calls++;
    }];
    for (int i = 0; i < 60 && calls < 3; i++) pump(.01);
    assert(calls == 3 && watch.revision == first);
    [watch observeAfterRevision:first completion:^(NSData *jpeg, NSUInteger revision) {
        assert(jpeg.length > 10 && ![jpeg isEqual:initial]);
        assert(revision == watch.revision && revision == first+2);
        calls++;
    }];
    paintWindow(watch, 125);
    pump(.04);
    assert(watch.revision == first+1);
    paintWindow(watch, 5);
    for (int i = 0; i < 100 && calls < 4; i++) pump(.01);
    assert(calls == 4);
    NSUInteger previous = watch.revision;
    frame(watch, 120, SCFrameStatusBlank);
    paintWindow(watch, 5);
    pump(.05);
    NSUInteger dark = watch.revision;
    assert(watch.ready && dark > previous);
    [watch observeAfterRevision:dark completion:^(NSData *jpeg, NSUInteger revision) {
        assert(!jpeg && !revision);
        calls++;
    }];
    frame(watch, 120, SCFrameStatusSuspended);
    pump(.08);
    assert(calls == 5 && !watch.ready && ![watch planningImage]);
    paintWindow(watch, 5);
    pump(.04);
    assert(watch.ready && watch.revision > dark);
    [watch observeAfterRevision:0 completion:^(NSData *jpeg, NSUInteger revision) {
        assert(!jpeg && !revision);
        calls++;
    }];
    [watch stop];
    for (int i = 0; i < 100 && calls < 6; i++) pump(.01);
    assert(calls == 6 && !watch.ready);
    puts("Selective screenshots, visual changes, settling and cancellation passed.");
}

// No desktop access. Only the image carries the number used in the live test.
static NSData *sampleWindowJPEG(void) {
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
        pixelsWide:640 pixelsHigh:180 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    [NSColor.whiteColor setFill];
    NSRectFill(NSMakeRect(0,0,640,180));
    [@"Inbox   3872" drawAtPoint:NSMakePoint(40,50)
        withAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:64], NSForegroundColorAttributeName:NSColor.blackColor}];
    [NSGraphicsContext restoreGraphicsState];
    return [bitmap representationUsingType:NSBitmapImageFileTypeJPEG properties:@{}];
}

@interface ObservationBar : Glint
@property BOOL denied, finished;
@property NSUInteger captures;
@property(copy) NSData *sampleImage;
@end
@implementation ObservationBar
- (BOOL)isActive { return YES; }
- (NSRunningApplication *)target { return (id)self; }
- (BOOL)hasCaptureAccess { return !self.denied; }
- (void)captureWindow:(CGWindowID)windowID completion:(GlintObservation)completion {
    assert(windowID == 42);
    self.captures++;
    completion(self.sampleImage, 0);
}
- (void)sendPlan:(NSData *)plan error:(int32_t)error { self.finished = YES; }
- (void)message:(NSString *)message settings:(BOOL)settings {}
@end

static void testWindowRequests(void) {
    [NSUserDefaults.standardUserDefaults registerDefaults:@{@"UseCodex":@YES}];
    ObservationBar *app = [ObservationBar new];
    app.codexItem = [NSMenuItem new];
    app.codexItem.state = NSControlStateValueOn;
    app.imageItem = [NSMenuItem new];
    app.worker = [NSTask new];
    app.sampleImage = sampleWindowJPEG();
    [app resetSession];
    [app.session begin:@"Read the inbox count"];
    for (NSString *mode in @[@"image", @"disabled", @"protected", @"denied", @"unavailable", @"failed"]) {
        app.finished = NO;
        app.denied = [mode isEqual:@"denied"];
        app.imageItem.state = ![mode isEqual:@"disabled"];
        ScriptedPlanner *p = scripted(@"chatgpt", YES, @"completed", @"find");
        app.planner = p;
        NSMutableDictionary *request = [@{@"request":app.session.goal, @"app":@"Browser",
            @"controls":@[@"Εισερχόμενα", @"Share", @"Share"], @"_windowID":@42} mutableCopy];
        if ([mode isEqual:@"protected"]) request[@"focusedInput"] = @"protected";
        if ([mode isEqual:@"unavailable"]) {
            request[@"_windowID"] = @0;
            request[@"controls"] = @[];
            request[@"controlsUnavailable"] = @YES;
        }
        NSDictionary *prior = app.lastRequest;
        if ([mode isEqual:@"failed"]) p.failure = -3;
        NSData *json = [NSJSONSerialization dataWithJSONObject:request options:0 error:nil];
        [app planRequest:[[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding]];
        for (int i=0; i<100 && !app.finished; i++) pump(.01);
        assert(app.finished);
        if (p.failure) { assert(app.lastRequest == prior); continue; }
        assert([app.lastRequest isEqual:p.submittedContext] && !p.submittedContext[@"_windowID"]);
        assert([app.lastRequest[@"controls"] isEqual:request[@"controls"]]);
        assert([mode isEqual:@"image"] ? [app.lastImage isEqual:app.sampleImage] : !app.lastImage);
        assert(app.captures == 1 && app.imageStatus.length);
        assert([p.submittedInput isEqual:planInput(p.submittedInput[0][@"text"], app.lastImage)]);
        app.inspector = [[NSPanel alloc] initWithContentRect:NSMakeRect(0,0,660,600)
            styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:YES];
        app.inspector.releasedWhenClosed = NO;
        [app updateInspector];
        NSScrollView *scroll = app.inspector.contentView.subviews.lastObject;
        NSTextView *text = scroll.documentView;
        assert([text.string containsString:app.imageStatus]);
        assert([text.string containsString:request[@"controlsUnavailable"] ? @"scan stopped" : @"Εισερχόμενα"]);
        assert(app.inspector.contentView.subviews.count == (app.lastImage ? 2 : 1));
    }
    [app resetSession];
    assert(!app.lastRequest && !app.lastImage && !app.inspector);
    puts("Window image routing, privacy fallbacks and exact request inspection passed.");
}

static void testLiveVision(void) {
    GlintPlanner *planner = [GlintPlanner new];
    __block BOOL replied = NO;
    [planner plan:@"{\"request\":\"What number is shown beside Inbox? Reply with digits only.\",\"app\":\"Sample\",\"controls\":[],\"pinned\":false}"
        image:sampleWindowJPEG() completion:^(NSData *response, int32_t error) {
            assert(!error && response.length);
            NSDictionary *reply = [NSJSONSerialization JSONObjectWithData:response options:0 error:nil];
            NSLog(@"Synthetic window reading: %@", reply[@"message"]);
            assert([reply[@"kind"] isEqual:@"answer"] && [reply[@"message"] containsString:@"3872"]);
            replied = YES;
        }];
    for (int i=0; i<600 && !replied; i++) pump(.05);
    assert(replied);
    [planner cancel];
}
