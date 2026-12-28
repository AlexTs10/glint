#import <Foundation/Foundation.h>

// A single request gets an isolated Codex process. Start the handshake during
// dictation so no transcript or screen data leaves Glint until submission.
@interface GlintPlanner : NSObject
@property(nonatomic, readonly) BOOL cancelled;
- (void)prepare;
- (void)plan:(NSString *)context image:(NSData *)image completion:(void (^)(NSData *plan, int32_t error))completion;
- (void)cancel;
@end
