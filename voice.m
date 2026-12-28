#import "voice.h"
#import <AVFoundation/AVFoundation.h>
#import <Speech/Speech.h>

@interface GlintVoice ()
@property(nonatomic) BOOL active;
@property(nonatomic) NSUInteger generation, utterance;
@property(nonatomic, strong) AVAudioEngine *engine;
@property(nonatomic, strong) SFSpeechRecognizer *recognizer;
@property(atomic, strong) SFSpeechAudioBufferRecognitionRequest *request;
@property(nonatomic, strong) SFSpeechRecognitionTask *recognition;
@end

@implementation GlintVoice
- (void)stop {
    self.generation++;
    self.active = NO;
    [self.engine stop];
    [self.engine.inputNode removeTapOnBus:0];
    [self.request endAudio];
    [self.recognition cancel];
    self.recognition = nil;
    self.engine = nil;
    self.request = nil;
    self.recognizer = nil;
}

- (void)fail:(NSString *)message {
    [self stop];
    if (self.changed) self.changed(nil, message);
}

// Only submit the most recent transcript. An edit, a mic toggle or a
// new session invalidates every pending silence timer.
- (void)transcript:(NSString *)words final:(BOOL)final {
    if (!self.active || !words.length) return;
    NSUInteger generation = self.generation, revision = ++self.utterance;
    self.changed(words, @"Listening… Pause to run, or tap the mic to edit.");
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, final ? 0 : 700*NSEC_PER_MSEC),
                   dispatch_get_main_queue(), ^{
        if (generation != self.generation || revision != self.utterance || !self.active) return;
        [self submitPhrase];
    });
}

- (void)submitPhrase {
    if (!self.active) return;
    [self beginSegment];
    if (self.submit) self.submit();
}

// Keep the microphone tap running while splitting speech into requests.
// Each recognizer has its own generation so late corrections cannot replace
// a more recent phrase or submit a cancelled request.
- (void)beginSegment {
    NSUInteger generation = ++self.generation;
    SFSpeechRecognitionTask *old = self.recognition;
    SFSpeechAudioBufferRecognitionRequest *request = [SFSpeechAudioBufferRecognitionRequest new];
    request.requiresOnDeviceRecognition = YES;
    request.shouldReportPartialResults = YES;
    self.request = request;
    [old cancel];
    __weak GlintVoice *weakSelf = self;
    self.recognition = [self.recognizer recognitionTaskWithRequest:request resultHandler:
        ^(SFSpeechRecognitionResult *result, NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                GlintVoice *voice = weakSelf;
                if (!voice || voice.generation != generation) return;
                if (error) { [voice fail:@"Dictation stopped. Check the text or try again."]; return; }
                if (!result) return;
                [voice transcript:result.bestTranscription.formattedString final:result.final];
            });
        }];
    NSUInteger initial = self.utterance;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 45*NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        GlintVoice *voice = weakSelf;
        if (!voice || voice.generation != generation) return;
        // An in-progress phrase will rotate the request when it settles.
        if (voice.utterance == initial) [voice beginSegment];
    });
}

- (void)listen {
    self.recognizer = [[SFSpeechRecognizer alloc] initWithLocale:NSLocale.currentLocale];
    if (!self.recognizer.available) {
        [self fail:@"Speech recognition is unavailable. Try typing instead."];
        return;
    }
    if (!self.recognizer.supportsOnDeviceRecognition) {
        [self fail:@"On-device dictation unavailable for this language. Try typing."];
        return;
    }
    AVAudioEngine *engine = [AVAudioEngine new];
    AVAudioFormat *format = [engine.inputNode outputFormatForBus:0];
    if (!format.channelCount || !format.sampleRate) { [self fail:@"No microphone is available."]; return; }
    __weak GlintVoice *weakSelf = self;
    AVAudioNodeTapBlock tap = ^(AVAudioPCMBuffer *buffer, AVAudioTime *time) {
        [weakSelf.request appendAudioPCMBuffer:buffer];
    };
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 270000
    if (@available(macOS 27, *)) {
        NSError *tapError = nil;
        if (![engine.inputNode installTapOnBus:0 bufferSize:1024 format:format error:&tapError block:tap]) {
            [self fail:@"Couldn’t open the microphone."];
            return;
        }
    } else
#endif
    {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
        [engine.inputNode installTapOnBus:0 bufferSize:1024 format:format block:tap];
#pragma clang diagnostic pop
    }
    self.engine = engine;
    [self beginSegment];
    NSError *error = nil;
    if (![engine startAndReturnError:&error]) { [self fail:@"Couldn’t start the microphone."]; return; }
    self.changed(nil, @"Listening… Pause to run, or tap the mic to edit.");
}

- (void)start {
    if (self.active) return;
    self.active = YES;
    NSUInteger generation = ++self.generation;
    self.changed(nil, @"Starting dictation…");
    [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio completionHandler:^(BOOL granted) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.generation != generation) return;
            if (!granted) { [self fail:@"Allow microphone access in System Settings."]; return; }
            [SFSpeechRecognizer requestAuthorization:^(SFSpeechRecognizerAuthorizationStatus status) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (self.generation != generation) return;
                    if (status != SFSpeechRecognizerAuthorizationStatusAuthorized) {
                        [self fail:@"Allow Speech Recognition in System Settings."];
                        return;
                    }
                    [self listen];
                });
            }];
        });
    }];
}
@end
