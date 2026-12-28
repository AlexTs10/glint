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
