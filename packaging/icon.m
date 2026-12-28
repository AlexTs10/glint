#import "../mark.h"

// Rasterize the same vector mark used by the panel at each iconset scale.
int main(int argc, char **argv) {
    @autoreleasepool {
        for (NSNumber *points in @[@16, @32, @128, @256, @512]) {
            for (int scale = 1; scale <= 2; scale++) {
                NSInteger n = points.integerValue * scale;
                NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
                    pixelsWide:n pixelsHigh:n bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES
                    isPlanar:NO colorSpaceName:NSCalibratedRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
                [NSGraphicsContext saveGraphicsState];
                NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
                NSBezierPath *tile = [NSBezierPath bezierPathWithRoundedRect:NSMakeRect(.095*n,.095*n,.81*n,.81*n)
                    xRadius:.19*n yRadius:.19*n];
                [[NSColor colorWithSRGBRed:.095 green:.086 blue:.08 alpha:1] setFill];
                [tile fill];
                [wing(.56*n, NO) drawAtPoint:NSMakePoint(.21*n,.19*n) fromRect:NSZeroRect
                                  operation:NSCompositingOperationSourceOver fraction:1];
                [NSGraphicsContext restoreGraphicsState];
                NSString *path = [NSString stringWithFormat:@"%s/icon_%@x%@%@.png",
                    argv[1], points, points, scale == 1 ? @"" : @"@2x"];
                if (![[bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
                    writeToFile:path atomically:YES]) return 1;
            }
        }
    }
    return 0;
}
