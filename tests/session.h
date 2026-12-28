#import "../mac.m"
#import "../watch.m"

// In the child test process, exercise the real outline and review socket
// against the disposable AppKit sample. No other application's AX is used.
static int reviewSample(void) {
    NSData *input = [NSFileHandle.fileHandleWithStandardInput readDataToEndOfFile];
    NSString *command = [[NSString alloc] initWithData:input encoding:NSUTF8StringEncoding];
    if (glint_demo() != 2) return 1;
    watched = 101;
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
    assert(matchesWindow(@[first], rect, 42, 1));
    assert(!matchesWindow(@[first], rect, 43, 1));
    assert(!matchesWindow(@[first], CGRectOffset(rect, 5, 0), 42, 1));
    NSArray *behind = @[second, first];
    assert(!matchesWindow(behind, rect, 42, 1));
    NSArray *twins = @[first, windowInfo(3, rect)];
    assert(!matchesWindow(twins, rect, 42, 1));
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
    GlintWatch *watch = [GlintWatch new];
    watch.name = @"Sample";
    watch.windowID = 101;
    watch.owner = NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
    watch.context = [CIContext contextWithOptions:nil];
    [watch showPreview];
    frame(watch, 80, SCFrameStatusComplete);
    frame(watch, 120, SCFrameStatusComplete);
    pump(.15);
    assert(watch.ready);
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
    [app.approve performClick:nil];
    waitForWorker(app);
    assert(!app.panel.visible);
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
    assert(!watch.ready && !watch.panel && !watch.preview.layer.contents && !app.panel.visible);
    puts("Window binding, frame coalescing, review and cancellation passed.");
}
