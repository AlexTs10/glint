#import <AppKit/AppKit.h>

/// One picker and at most one stream. All UI state is confined to the main thread.
@interface GlintWatch : NSObject
@property(nonatomic, readonly) pid_t owner;
@property(nonatomic, readonly) CGWindowID windowID;
@property(nonatomic, readonly, copy) NSString *name;
@property(nonatomic, readonly) BOOL ready;
@property(nonatomic, copy) void (^ended)(NSString *error);
- (NSData *)planningImage;
- (void)choose;
- (void)stop;
@end
