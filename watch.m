#import "watch.h"
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#import <CoreImage/CoreImage.h>
#import <QuartzCore/QuartzCore.h>

// Sample BGRA on the stream queue, capped at 15 Hz. Keep only a small
// RGB grid for comparison with the last meaningful change, never a video.
enum { WatchColumns = 96, WatchRows = 64 };
typedef struct {
    size_t width, height;
    uint8_t rgb[WatchRows * WatchColumns][3];
} GlintGrid;

static NSData *watchGrid(CVPixelBufferRef pixels) {
    if (!pixels || CVPixelBufferGetPixelFormatType(pixels) != kCVPixelFormatType_32BGRA ||
        CVPixelBufferLockBaseAddress(pixels, kCVPixelBufferLock_ReadOnly) != kCVReturnSuccess) return nil;
    const uint8_t *base = CVPixelBufferGetBaseAddress(pixels);
    size_t stride = CVPixelBufferGetBytesPerRow(pixels);
    NSMutableData *data = [NSMutableData dataWithLength:sizeof(GlintGrid)];
    GlintGrid *grid = data.mutableBytes;
    grid->width = CVPixelBufferGetWidth(pixels);
    grid->height = CVPixelBufferGetHeight(pixels);
    if (base && grid->width && grid->height) {
        for (size_t y = 0; y < WatchRows; y++) {
            size_t row = (2*y+1) * grid->height / (2*WatchRows);
            for (size_t x = 0; x < WatchColumns; x++) {
                size_t col = (2*x+1) * grid->width / (2*WatchColumns);
                memcpy(grid->rgb[y*WatchColumns + x], base + row*stride + col*4, 3);
            }
        }
    } else data = nil;
    CVPixelBufferUnlockBaseAddress(pixels, kCVPixelBufferLock_ReadOnly);
    return data;
}

static BOOL watchChanged(NSData *prior, NSData *current) {
    const GlintGrid *a = prior.bytes, *b = current.bytes;
    if (!a || !b || a->width != b->width || a->height != b->height) return YES;
    int changed = 0;
    for (size_t i = 0; i < WatchRows * WatchColumns; i++) {
        for (int c = 0; c < 3; c++) {
            if (abs(a->rgb[i][c] - b->rgb[i][c]) < 24) continue;
            if (++changed >= 3) return YES;
            break;
        }
    }
    return NO;
}

static NSData *watchJPEG(CIContext *context, id pixels) {
    if (!context || !pixels) return nil;
    CIImage *frame = [CIImage imageWithCVPixelBuffer:(__bridge CVPixelBufferRef)pixels];
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    NSData *jpeg = [context JPEGRepresentationOfImage:frame colorSpace:space options:@{}];
    CGColorSpaceRelease(space);
    return jpeg;
}

static SCStreamConfiguration *windowConfiguration(SCContentFilter *filter) {
    CGSize size = filter.contentRect.size;
    if (size.width < 1 || size.height < 1) return nil;
    CGFloat scale = MIN(filter.pointPixelScale, 1440.0 / MAX(size.width, size.height));
    SCStreamConfiguration *config = [SCStreamConfiguration new];
    config.width = MAX(2, round(size.width * scale));
    config.height = MAX(2, round(size.height * scale));
    config.pixelFormat = kCVPixelFormatType_32BGRA;
    config.capturesAudio = NO;
    config.showsCursor = NO;
    config.ignoreShadowsSingleWindow = YES;
    // Avoid letterboxing on resize. Normalized coordinates always correspond
    // to the full window, even if the stream has a different aspect ratio.
    config.preservesAspectRatio = NO;
    config.scalesToFit = YES;
    return config;
}

void glintCaptureWindow(pid_t pid, CGWindowID windowID, GlintObservation completion) {
    if (!windowID || pid <= 0 || pid == getpid()) { completion(nil, 0); return; }
    // A slow capture must never delay a text-only request indefinitely.
    __block GlintObservation pending = completion;
    void (^finish)(NSData *) = ^(NSData *jpeg) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!pending) return;
            GlintObservation callback = pending;
            pending = nil;
            callback(jpeg, 0);
        });
    };
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 750*NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        finish(nil);
    });
    [SCShareableContent getShareableContentExcludingDesktopWindows:YES onScreenWindowsOnly:YES
        completionHandler:^(SCShareableContent *content, NSError *error) {
        for (SCWindow *window in content.windows) {
            if (window.windowID != windowID || window.owningApplication.processID != pid || !window.isOnScreen) continue;
            SCContentFilter *filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:window];
            SCStreamConfiguration *config = windowConfiguration(filter);
            if (!config) break;
            [SCScreenshotManager captureImageWithFilter:filter configuration:config
                completionHandler:^(CGImageRef image, NSError *failure) {
                if (!image || failure) { finish(nil); return; }
                NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithCGImage:image];
                NSData *jpeg = [bitmap representationUsingType:NSBitmapImageFileTypeJPEG
                    properties:@{NSImageCompressionFactor:@0.82}];
                finish(glintCaptureStillValid(pid, windowID) ? jpeg : nil);
            }];
            return;
        }
        finish(nil);
    }];
}

@interface GlintWatch () <SCContentSharingPickerObserver, SCStreamDelegate, SCStreamOutput>
@property(nonatomic, strong) id pending, latestPixels;
@property(nonatomic) BOOL scheduled, interrupted;
@property(nonatomic, strong) NSData *pendingGrid, *grid;
@property(nonatomic) NSUInteger revision;
@property(nonatomic) CFTimeInterval changedAt;
@property(nonatomic, strong) NSMutableArray<GlintObservation> *encoding;
@property(nonatomic) pid_t owner;
@property(nonatomic) CGWindowID windowID;
@property(nonatomic, copy) NSString *name;
@property(nonatomic) BOOL ready, picking, stopped;
@property(nonatomic, strong) SCStream *stream;
@property(nonatomic, strong) NSPanel *panel;
@property(nonatomic, strong) NSView *preview;
@property(nonatomic, strong) NSTextField *caption;
@property(nonatomic, strong) CIContext *context;
@end

@implementation GlintWatch
- (void)choose {
    if (self.picking || self.stream || self.stopped) return;
    if (@available(macOS 15.2, *)) {
        SCContentSharingPicker *picker = SCContentSharingPicker.sharedPicker;
        SCContentSharingPickerConfiguration *config = [SCContentSharingPickerConfiguration new];
        config.allowedPickerModes = SCContentSharingPickerModeSingleWindow;
        config.allowsChangingSelectedContent = NO;
        config.excludedBundleIDs = @[NSBundle.mainBundle.bundleIdentifier ?: @"dev.glint.commandbar"];
        picker.defaultConfiguration = config;
        self.picking = YES;
        [picker addObserver:self];
        picker.active = YES;
        [picker presentPickerUsingContentStyle:SCShareableContentStyleWindow];
    } else {
        [self end:@"Window watching requires macOS 15.2 or newer."];
    }
}

- (void)end:(NSString *)message {
    if (self.stopped) return;
    self.stopped = YES;
    if (self.picking) {
        SCContentSharingPicker *picker = SCContentSharingPicker.sharedPicker;
        [picker removeObserver:self];
        picker.active = NO;
        self.picking = NO;
    }
    SCStream *stream = self.stream;
    self.stream = nil;
    self.ready = NO;
    @synchronized (self) {
        self.pending = nil;
        self.pendingGrid = nil;
    }
    self.grid = nil;
    self.windowID = 0;
    self.owner = 0;
    [self.panel orderOut:nil];
    self.preview.layer.contents = nil;
    self.latestPixels = nil;
    self.panel = nil;
    self.context = nil;
    [stream stopCaptureWithCompletionHandler:nil];
    if (self.ended) self.ended(message);
    self.ended = nil;
}
- (void)stop { [self end:nil]; }

- (void)contentSharingPicker:(SCContentSharingPicker *)picker didCancelForStream:(SCStream *)stream {
    dispatch_async(dispatch_get_main_queue(), ^{ if (!self.stream) [self stop]; });
}
- (void)contentSharingPickerStartDidFailWithError:(NSError *)error {
    dispatch_async(dispatch_get_main_queue(), ^{ [self end:@"Couldn’t open the window picker."]; });
}
- (void)contentSharingPicker:(SCContentSharingPicker *)picker didUpdateWithFilter:(SCContentFilter *)filter
                   forStream:(SCStream *)stream {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self.stopped) return;
        if (self.stream || stream) { [self stop]; return; }
        if (@available(macOS 15.2, *)) {
            SCWindow *window = filter.includedWindows.firstObject;
            if (filter.style != SCShareableContentStyleWindow || filter.includedWindows.count != 1 ||
                !window.windowID || window.owningApplication.processID <= 0 ||
                window.owningApplication.processID == getpid()) {
                [self end:@"Choose one window from another app."];
                return;
            }
            self.owner = window.owningApplication.processID;
            self.windowID = window.windowID;
            self.name = window.owningApplication.applicationName ?: @"Window";
            [self start:filter];
        }
    });
}
- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (stream == self.stream) [self end:@"Window sharing ended."];
    });
}

- (void)showPreview {
    NSRect screen = NSScreen.mainScreen.visibleFrame;
    NSRect rect = NSMakeRect(NSMaxX(screen)-312, NSMinY(screen)+20, 292, 206);
    self.panel = [[NSPanel alloc] initWithContentRect:rect
        styleMask:NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        backing:NSBackingStoreBuffered defer:NO];
    self.panel.hidesOnDeactivate = NO;
    self.panel.becomesKeyOnlyIfNeeded = YES;
    self.panel.movableByWindowBackground = YES;
    self.panel.level = NSFloatingWindowLevel;
    self.panel.collectionBehavior = NSWindowCollectionBehaviorCanJoinAllSpaces |
                                   NSWindowCollectionBehaviorFullScreenAuxiliary;
    self.panel.opaque = NO;
    self.panel.backgroundColor = NSColor.clearColor;
    self.panel.hasShadow = YES;
    NSView *root = self.panel.contentView;
    root.wantsLayer = YES;
    root.layer.cornerRadius = 16;
    root.layer.cornerCurve = kCACornerCurveContinuous;
    root.layer.backgroundColor = [NSColor colorWithWhite:.115 alpha:1].CGColor;
    self.preview = [[NSView alloc] initWithFrame:NSMakeRect(7,44,278,155)];
    self.preview.wantsLayer = YES;
    self.preview.layer.contentsGravity = kCAGravityResizeAspect;
    self.preview.layer.cornerRadius = 11;
    self.preview.layer.masksToBounds = YES;
    self.preview.layer.backgroundColor = NSColor.blackColor.CGColor;
    [root addSubview:self.preview];
    self.caption = [NSTextField labelWithString:@"Starting capture…"];
    self.caption.frame = NSMakeRect(13,13,195,18);
    self.caption.lineBreakMode = NSLineBreakByTruncatingTail;
    self.caption.textColor = NSColor.whiteColor;
    self.caption.font = [NSFont systemFontOfSize:13 weight:NSFontWeightMedium];
    [root addSubview:self.caption];
    NSButton *stop = [NSButton buttonWithTitle:@"Stop" target:self action:@selector(stop)];
    stop.frame = NSMakeRect(210,7,74,30);
    stop.bezelColor = NSColor.systemOrangeColor;
    [stop setAccessibilityLabel:@"Stop watching this window"];
    [root addSubview:stop];
    [self.panel orderFrontRegardless];
}

- (void)start:(SCContentFilter *)filter {
    SCStreamConfiguration *config = windowConfiguration(filter);
    if (!config) { [self end:@"Window is unavailable."]; return; }
    config.minimumFrameInterval = CMTimeMake(1, 15);
    config.queueDepth = 3;
    self.stream = [[SCStream alloc] initWithFilter:filter configuration:config delegate:self];
    self.context = [CIContext contextWithOptions:@{kCIContextCacheIntermediates:@NO}];
    dispatch_queue_t frames = dispatch_queue_create("dev.glint.frames", DISPATCH_QUEUE_SERIAL);
    if (![self.stream addStreamOutput:self type:SCStreamOutputTypeScreen sampleHandlerQueue:frames error:nil]) {
        [self end:@"Couldn’t connect to the selected window."];
        return;
    }
    [self showPreview];
    SCStream *starting = self.stream;
    [starting startCaptureWithCompletionHandler:^(NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.stopped || self.stream != starting) {
                // A stop can race the system's asynchronous start.
                if (!error) [starting stopCaptureWithCompletionHandler:nil];
            } else if (error) {
                [self end:@"Couldn’t start window sharing."];
            }
        });
    }];
}

// ScreenCaptureKit invokes this on a serial queue. Only the newest sample is
// retained while the main thread is busy, including during window dragging.
- (void)stream:(SCStream *)stream didOutputSampleBuffer:(CMSampleBufferRef)sample
        ofType:(SCStreamOutputType)type {
    if (type == SCStreamOutputTypeScreen) [self receive:sample stream:stream];
}
- (void)receive:(CMSampleBufferRef)sample stream:(SCStream *)stream {
    if (!CMSampleBufferIsValid(sample)) { [self enqueue:nil stream:stream]; return; }
    NSArray *attachments = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample, false);
    NSNumber *state = attachments.firstObject[SCStreamFrameInfoStatus];
    // Idle means the display did not change. Reuse its last complete frame.
    if ([state isEqual:@(SCFrameStatusIdle)]) return;
    CVPixelBufferRef pixels = CMSampleBufferGetImageBuffer(sample);
    if (!state || (state.integerValue != SCFrameStatusComplete && state.integerValue != SCFrameStatusStarted)) pixels = NULL;
    [self enqueue:(__bridge id)pixels stream:stream];
}

- (void)enqueue:(id)pixels stream:(SCStream *)stream {
    NSData *grid = watchGrid((__bridge CVPixelBufferRef)pixels);
    @synchronized (self) {
        // Preserve the interruption even if a matching frame arrives
        // before main processes the pause. It starts a new revision.
        if (!pixels) self.interrupted = YES;
        self.pending = pixels;
        self.pendingGrid = grid;
        if (self.scheduled) return;
        self.scheduled = YES;
    }
    dispatch_async(dispatch_get_main_queue(), ^{
        id latest;
        NSData *signature;
        BOOL interrupted;
        @synchronized (self) {
            interrupted = self.interrupted;
            self.interrupted = NO;
            latest = self.pending;
            signature = self.pendingGrid;
            self.pending = nil;
            self.pendingGrid = nil;
            self.scheduled = NO;
        }
        if (self.stopped || stream != self.stream) return;
        [self display:(__bridge CVPixelBufferRef)latest];
        if (!self.ready) self.grid = nil;
        else if (interrupted || watchChanged(self.grid, signature)) {
            self.grid = signature;
            self.revision++;
            self.changedAt = CACurrentMediaTime();
        }
    });
}
// The planning path below only encodes when explicitly asked. Limit
// concurrent encodes to one retained stream buffer, even during cancellation.
- (void)encodeCurrent:(GlintObservation)completion {
    if (self.encoding) {
        [self.encoding addObject:completion];
        return;
    }
    self.encoding = [NSMutableArray arrayWithObject:completion];
    NSUInteger revision = self.revision;
    id pixels = self.latestPixels;
    CIContext *context = self.context;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSData *jpeg = watchJPEG(context, pixels);
        dispatch_async(dispatch_get_main_queue(), ^{
            NSArray<GlintObservation> *callbacks = self.encoding;
            self.encoding = nil;
            for (GlintObservation callback in callbacks) {
                callback(jpeg, revision);
            }
        });
    });
}

- (void)observeAfterRevision:(NSUInteger)prior completion:(GlintObservation)completion {
    [self observeAfterRevision:prior until:CACurrentMediaTime()+.32 completion:completion];
}

- (void)observeAfterRevision:(NSUInteger)prior until:(CFTimeInterval)deadline completion:(GlintObservation)completion {
    if (self.stopped || (!self.ready && self.revision)) { completion(nil, 0); return; }
    CFTimeInterval now = CACurrentMediaTime();
    BOOL changed = self.ready && self.revision != prior;
    // Wait through short animations after an action. The first request
    // already has a current image, so it needn't wait for a quiet interval.
    if (now < deadline && (!changed || (prior && now-self.changedAt < .09))) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 20*NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            [self observeAfterRevision:prior until:deadline completion:completion];
        });
        return;
    }
    if (!changed) { completion(nil, self.ready ? prior : 0); return; }
    [self encodeCurrent:^(NSData *jpeg, NSUInteger revision) {
        if (!self.ready || !jpeg.length) { completion(nil, 0); return; }
        if (self.revision == revision) { completion(jpeg, revision); return; }
        // A newer change landed during encoding. Never deliver obsolete pixels.
        if (CACurrentMediaTime() >= deadline) { completion(nil, 0); return; }
        [self observeAfterRevision:prior until:deadline completion:completion];
    }];
}

- (NSData *)planningImage {
    return self.ready ? watchJPEG(self.context, self.latestPixels) : nil;
}

- (void)display:(CVPixelBufferRef)pixels {
    self.latestPixels = (__bridge id)pixels;
    CIImage *frame = pixels ? [CIImage imageWithCVPixelBuffer:pixels] : nil;
    if (frame) {
        // Only render the preview at display resolution.
        CGFloat scale = MIN(1, MIN(556 / frame.extent.size.width, 310 / frame.extent.size.height));
        frame = [frame imageByApplyingTransform:CGAffineTransformMakeScale(scale, scale)];
    }
    CGImageRef image = frame ? [self.context createCGImage:frame fromRect:frame.extent] : NULL;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    self.preview.layer.contents = (__bridge id)image;
    [CATransaction commit];
    BOOL ready = image != NULL;
    if (image) CGImageRelease(image);
    if (ready != self.ready || !ready) {
        self.ready = ready;
        self.caption.stringValue = ready ? [@"Watching " stringByAppendingString:self.name] : @"Window paused";
    }
}
@end
