#import "watch.h"
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#import <CoreImage/CoreImage.h>
#import <QuartzCore/QuartzCore.h>

@interface GlintWatch () <SCContentSharingPickerObserver, SCStreamDelegate, SCStreamOutput>
@property(nonatomic, strong) id pending, latestPixels;
@property(nonatomic) BOOL scheduled;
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
    @synchronized (self) { self.pending = nil; }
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
    CGSize size = filter.contentRect.size;
    if (size.width < 1 || size.height < 1) { [self end:@"Window is unavailable."]; return; }
    CGFloat scale = MIN(filter.pointPixelScale, 1440.0 / MAX(size.width, size.height));
    SCStreamConfiguration *config = [SCStreamConfiguration new];
    config.width = MAX(2, round(size.width * scale));
    config.height = MAX(2, round(size.height * scale));
    config.minimumFrameInterval = CMTimeMake(1, 15);
    config.queueDepth = 3;
    config.pixelFormat = kCVPixelFormatType_32BGRA;
    config.capturesAudio = NO;
    config.showsCursor = NO;
    config.ignoreShadowsSingleWindow = YES;
    config.preservesAspectRatio = YES;
    config.scalesToFit = YES;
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
    if (!CMSampleBufferIsValid(sample)) return;
    NSArray *attachments = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample, false);
    NSNumber *state = attachments.firstObject[SCStreamFrameInfoStatus];
    if (!state || state.integerValue == SCFrameStatusIdle) return;
    CVPixelBufferRef pixels = CMSampleBufferGetImageBuffer(sample);
    if (state.integerValue != SCFrameStatusComplete && state.integerValue != SCFrameStatusStarted) pixels = NULL;
    [self enqueue:(__bridge id)pixels stream:stream];
}

- (void)enqueue:(id)pixels stream:(SCStream *)stream {
    @synchronized (self) {
        self.pending = pixels;
        if (self.scheduled) return;
        self.scheduled = YES;
    }
    dispatch_async(dispatch_get_main_queue(), ^{
        id latest;
        @synchronized (self) {
            latest = self.pending;
            self.pending = nil;
            self.scheduled = NO;
        }
        if (self.stopped || stream != self.stream) return;
        [self display:(__bridge CVPixelBufferRef)latest];
    });
}
// Render for the model only on explicit request. No frame history or disk cache.
- (NSData *)planningImage {
    if (!self.ready || !self.latestPixels) return nil;
    CIImage *frame = [CIImage imageWithCVPixelBuffer:(__bridge CVPixelBufferRef)self.latestPixels];
    CGImageRef image = [self.context createCGImage:frame fromRect:frame.extent];
    if (!image) return nil;
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithCGImage:image];
    CGImageRelease(image);
    return [bitmap representationUsingType:NSBitmapImageFileTypeJPEG
                               properties:@{NSImageCompressionFactor:@.8}];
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
