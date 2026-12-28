#import <Foundation/Foundation.h>

@interface GlintVoice : NSObject
@property(nonatomic, readonly) BOOL active;
@property(nonatomic) BOOL continuous;
@property(nonatomic, copy) void (^changed)(NSString *words, NSString *status);
@property(nonatomic, copy) void (^submit)(void);
- (void)start;
- (void)stop;
@end
