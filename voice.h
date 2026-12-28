#import <Foundation/Foundation.h>

@interface GlintVoice : NSObject
@property(nonatomic, readonly) BOOL active;
@property(nonatomic, copy) void (^changed)(NSString *words, NSString *status);
@property(nonatomic, copy) void (^submit)(void);
- (void)start;
- (void)submitPhrase;
- (void)stop;
@end
