#import <Foundation/Foundation.h>

// A session belongs to one open panel, mode, and target. Keep the last few
// exchanges in memory so an idle Codex restart doesn't lose a clarification.
@interface GlintSession : NSObject
@property(nonatomic, copy) NSString *scope;
@property(nonatomic, readonly, copy) NSString *goal, *reply;
@property(nonatomic, readonly, copy) NSDictionary *pending;
@property(nonatomic, readonly) NSArray *actions;
@property(nonatomic, readonly) BOOL awaitingClarification;
@property(nonatomic) NSUInteger imageRevision;
@property(nonatomic) NSInteger bindingError;
- (void)begin:(NSString *)goal;
- (void)finish:(NSString *)result;
- (NSDictionary *)context:(NSDictionary *)snapshot mode:(NSString *)mode pinned:(BOOL)pinned;
- (int32_t)accept:(NSData *)response preview:(BOOL)preview;
- (BOOL)needsImage;
- (void)record:(NSString *)result;
@end
