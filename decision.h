#import <Foundation/Foundation.h>

// Read-only observations. No action may be requested through this interface.
NSArray<NSString *> *glintCandidateLabels(pid_t pid, uint32_t window);

typedef void (^GlintSuggestion)(NSString *target, BOOL point);
@interface GlintDecider : NSObject
@property(nonatomic, readonly) BOOL ready;
@property(nonatomic, copy) void (^status)(NSString *);
- (void)start;
- (void)predict:(NSDictionary *)context guide:(BOOL)guide completion:(GlintSuggestion)completion;
- (void)forget;
- (void)stop;
@end
