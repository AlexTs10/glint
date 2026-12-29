#import <Foundation/Foundation.h>

static inline BOOL glintWebAction(NSString *action) {
    return [action isEqual:@"open_url"] || [action isEqual:@"open_url_continue"];
}

// Use the same strict parser before accepting a plan and at the OS boundary.
// Only normalize the origin and empty path. Preserve path case, query and fragment.
static inline NSURL *glintWebURL(NSString *text) {
    if (![text isKindOfClass:NSString.class] || !text.length ||
        [text lengthOfBytesUsingEncoding:NSUTF8StringEncoding] > 512) return nil;
    NSURLComponents *parts = [NSURLComponents componentsWithString:text encodingInvalidCharacters:NO];
    NSString *scheme = parts.scheme.lowercaseString;
    if (!([scheme isEqual:@"https"] || [scheme isEqual:@"http"]) ||
        !parts.host.length || parts.user != nil || parts.password != nil ||
        [parts.percentEncodedHost containsString:@"%"]) return nil;
    if (parts.port && (parts.port.integerValue < 1 || parts.port.integerValue > 65535)) return nil;
    if (([scheme isEqual:@"https"] && parts.port.integerValue == 443) ||
        ([scheme isEqual:@"http"] && parts.port.integerValue == 80)) parts.port = nil;
    parts.scheme = scheme;
    parts.percentEncodedHost = parts.percentEncodedHost.lowercaseString;
    if (!parts.percentEncodedPath.length) parts.path = @"/";
    return parts.URL;
}
