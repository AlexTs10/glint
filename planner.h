#import <Foundation/Foundation.h>

enum { GlintImageLimit = 4000000 };

// Main-thread API. Each instance owns one ephemeral Codex conversation.
// Prepare sends no transcript or screen data. Submit one observation at a time.
// After cancellation, transport failure or idle expiry, create a new planner.
@interface GlintPlanner : NSObject
@property(nonatomic, readonly) BOOL cancelled;
/// Called on main once the Codex app server accepts a turn.
@property(nonatomic, copy) void (^turnStarted)(void);
- (void)prepare;
- (void)plan:(NSString *)context image:(NSData *)image completion:(void (^)(NSData *plan, int32_t error))completion;
- (void)cancel;
@end
