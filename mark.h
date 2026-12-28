#import <AppKit/AppKit.h>

static NSColor *ink(void) {
    return [NSColor colorWithSRGBRed:1 green:.38 blue:.18 alpha:1];
}

// Three cut strokes form the same wing at menu and panel sizes.
static NSImage *wing(CGFloat size, BOOL monochrome) {
    NSImage *image = [NSImage imageWithSize:NSMakeSize(size,size) flipped:NO
                            drawingHandler:^BOOL(NSRect rect) {
        NSAffineTransform *t = NSAffineTransform.transform;
        [t scaleBy:rect.size.width / 32];
        [t concat];
        [(monochrome ? NSColor.blackColor : ink()) setFill];
        for (NSInteger i = 0; i < 3; i++) {
            CGFloat x = 1 + i * 6, y = 24 - i * 8;
            NSBezierPath *path = NSBezierPath.bezierPath;
            [path moveToPoint:NSMakePoint(x, y + 5)];
            [path lineToPoint:NSMakePoint(32 - i * 3, y + 5)];
            [path lineToPoint:NSMakePoint(28 - i * 3, y - 1)];
            [path lineToPoint:NSMakePoint(x + 4, y - 1)];
            [path closePath];
            [path fill];
        }
        return YES;
    }];
    image.template = monochrome;
    return image;
}
