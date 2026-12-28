#import <AppKit/AppKit.h>
BOOL glintCloudEnabled(void);
BOOL glintSetKey(NSString *value);
int32_t glintCloudPlan(NSString *goal, NSArray *labels, NSString *app, NSData *image, uint8_t *out, size_t capacity);
