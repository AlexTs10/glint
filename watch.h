#import <AppKit/AppKit.h>

typedef void (^GlintObservation)(NSData *jpeg, NSUInteger revision);

BOOL glintCaptureStillValid(pid_t pid, CGWindowID windowID);
/// Capture one foreground window. Completion runs once on main, with revision zero.
void glintCaptureWindow(pid_t pid, CGWindowID windowID, GlintObservation completion);

/// One picker and at most one stream. All UI state is confined to the main thread.
@interface GlintWatch : NSObject
@property(nonatomic, readonly) pid_t owner;
@property(nonatomic, readonly) CGWindowID windowID;
@property(nonatomic, readonly, copy) NSString *name;
@property(nonatomic, readonly) BOOL ready;
@property(nonatomic, copy) void (^ended)(NSString *error);
@property(nonatomic, readonly) NSUInteger revision;
/// Call on main after image sharing consent. Pass 0 for the first frame.
/// Completion runs once on main. Unchanged returns (nil, prior revision),
/// unavailable returns (nil, 0). Reset the caller's revision on session change.
- (void)observeAfterRevision:(NSUInteger)revision completion:(GlintObservation)completion;
- (NSData *)planningImage;
- (void)choose;
- (void)stop;
@end
