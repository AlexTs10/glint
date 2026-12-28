#import "decision.h"
#import "review.h"

// The helper has one serial request in flight. Its replies contain indexes,
// never executable steps. Cold starts and large screens go straight to Codex.
static NSDictionary *readPrediction(int fd) {
    char bytes[1024];
    for (size_t i = 0; i < sizeof(bytes); ++i) {
        if (recv(fd, &bytes[i], 1, 0) != 1) return nil;
        if (bytes[i] == '\n') {
            NSData *line = [NSData dataWithBytes:bytes length:i];
            id result = [NSJSONSerialization JSONObjectWithData:line options:0 error:nil];
            return [result isKindOfClass:NSDictionary.class] ? result : nil;
        }
    }
    return nil;
}

static BOOL usable(NSDictionary *context) {
    NSArray *controls = context[@"controls"];
    if (!controls.count || controls.count > 24 || [context[@"request"] length] > 512) return NO;
    NSMutableSet *seen = [NSMutableSet setWithObject:@"none"];
    NSUInteger length = 0;
    for (NSString *s in controls) {
        NSString *key = s.lowercaseString;
        length += s.length;
        if (!s.length || length > 800 || [seen containsObject:key] ||
            [s rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return NO;
        [seen addObject:key];
    }
    return YES;
}

static void interpret(NSDictionary *result, NSArray *labels, BOOL guide, GlintSuggestion completion) {
    NSNumber *index = result[@"index"], *prob = result[@"probability"], *confidence = result[@"confidence"];
    NSString *intent = result[@"intent"];
    BOOL find = [intent isEqual:@"find"], click = [intent isEqual:@"click"];
    if (![index isKindOfClass:NSNumber.class] || index.unsignedIntegerValue >= labels.count ||
        index.doubleValue != index.unsignedIntegerValue || ![prob isKindOfClass:NSNumber.class] ||
        !(prob.doubleValue >= .70 && prob.doubleValue <= 1) || ![confidence isKindOfClass:NSNumber.class] ||
        !(confidence.doubleValue >= .50 && confidence.doubleValue <= 1) || !(find || click)) {
        completion(nil, NO);
        return;
    }
    // A confident answer can only produce a highlight. Codex plans all writes.
    completion(labels[index.unsignedIntegerValue], (find || guide) && confidence.doubleValue >= .65);
}

@interface GlintDecider ()
@property(nonatomic) BOOL ready;
@property(atomic) NSUInteger revision;
@property(nonatomic, strong) NSTask *task;
@property(nonatomic, strong) NSFileHandle *channel;
@property(nonatomic, strong) dispatch_queue_t queue;
@property(nonatomic, copy) NSDictionary *context, *answer;
@property(nonatomic, copy) GlintSuggestion pending;
@property(nonatomic) BOOL guide;
@end

@implementation GlintDecider
- (void)forget {
    self.revision++;
    self.context = nil;
    self.answer = nil;
    self.pending = nil;
}

- (void)stop {
    [self forget];
    self.ready = NO;
    if (self.channel) shutdown(self.channel.fileDescriptor, SHUT_RDWR);
    self.channel = nil;
    if (self.task.running) [self.task terminate];
    self.task = nil;
}

- (void)offline {
    GlintSuggestion pending = self.pending;
    [self stop];
    if (self.status) self.status(@"Local suggestions unavailable");
    if (pending) pending(nil, NO);
}

- (void)start {
    if (self.task) return;
    NSString *path = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/Glint/jev-v3/env/bin/python"];
    NSString *script = [NSBundle.mainBundle pathForResource:@"decide" ofType:@"py"];
    if (!script) {
        NSString *dir = NSBundle.mainBundle.executablePath.stringByDeletingLastPathComponent;
        script = [dir stringByAppendingPathComponent:@"decision/decide.py"];
    }
    NSFileManager *fm = NSFileManager.defaultManager;
    if (![fm isExecutableFileAtPath:path] || ![fm isReadableFileAtPath:script]) {
        [self offline];
        return;
    }
    NSTask *task = [NSTask new];
    task.executableURL = [NSURL fileURLWithPath:path];
    task.arguments = @[@"-I", @"-B", script];
    task.environment = @{@"HOME":NSHomeDirectory(), @"PATH":@"/usr/bin:/bin", @"TMPDIR":NSTemporaryDirectory(),
                         @"HF_HUB_OFFLINE":@"1", @"TRANSFORMERS_OFFLINE":@"1", @"HF_HUB_DISABLE_TELEMETRY":@"1"};
    task.standardError = NSFileHandle.fileHandleWithNullDevice;
    int fds[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, fds)) { [self offline]; return; }
    NSFileHandle *handle = [[NSFileHandle alloc] initWithFileDescriptor:fds[0] closeOnDealloc:YES];
    NSFileHandle *child = [[NSFileHandle alloc] initWithFileDescriptor:fds[1] closeOnDealloc:YES];
    task.standardInput = child;
    task.standardOutput = child;
    __weak GlintDecider *weakSelf = self;
    task.terminationHandler = ^(NSTask *finished) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (weakSelf.task == finished) [weakSelf offline];
        });
    };
    if (![task launchAndReturnError:nil]) { [self offline]; return; }
    [child closeFile];
    self.task = task;
    self.channel = handle;
    if (self.status) self.status(@"Loading local suggestions…");
    self.queue = dispatch_queue_create("dev.glint.jev", DISPATCH_QUEUE_SERIAL);
    dispatch_async(self.queue, ^{
        int fd = handle.fileDescriptor;
        struct timeval timeout = {20,0};
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
        BOOL ok = [readPrediction(fd)[@"ready"] isEqual:@YES];
        timeout.tv_sec = 2;
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.channel != handle) return;
            if (!ok) { [self offline]; return; }
            self.ready = YES;
            if (self.status) self.status(@"Local suggestions · Jev 0.8B");
        });
    });
}

- (void)predict:(NSDictionary *)context guide:(BOOL)guide completion:(GlintSuggestion)completion {
    if (!self.ready || !usable(context)) { [self forget]; completion(nil, NO); return; }
    if ([self.context isEqual:context]) {
        if (self.answer) interpret(self.answer, context[@"controls"], guide, completion);
        else { self.pending = completion; self.guide = guide; }
        return;
    }
    [self forget];
    self.context = context;
    self.pending = completion;
    self.guide = guide;
    NSUInteger revision = self.revision;
    NSFileHandle *handle = self.channel;
    dispatch_async(self.queue, ^{
        if (revision != self.revision) return;
        NSData *bytes = [NSJSONSerialization dataWithJSONObject:context options:0 error:nil];
        int fd = handle.fileDescriptor;
        NSDictionary *answer = nil;
        if (bytes.length && glintWrite(fd,bytes.bytes,bytes.length) && glintSend(fd,'\n'))
            answer = readPrediction(fd);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.channel != handle) return;
            if (!answer) { [self offline]; return; }
            if (revision != self.revision) return;
            self.answer = answer;
            GlintSuggestion callback = self.pending;
            self.pending = nil;
            if (callback) interpret(answer, context[@"controls"], self.guide, callback);
        });
    });
}
@end
