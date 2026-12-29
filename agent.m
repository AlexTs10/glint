#import "agent.h"
#import "web.h"

@interface GlintSession ()
@property(nonatomic, copy) NSString *goal, *reply;
@property(nonatomic, copy) NSDictionary *pending;
@property(nonatomic, strong) NSMutableArray *history, *results;
@property(nonatomic) BOOL awaitingClarification;
@end

@implementation GlintSession
- (void)begin:(NSString *)goal {
    self.goal = goal;
    self.reply = nil;
    self.pending = nil;
    self.imageRevision = 0;
    self.bindingError = 0;
    self.results = [NSMutableArray array];
}

- (NSArray *)actions { return self.results; }

- (void)finish:(NSString *)result {
    if (!self.goal.length) return;
    if (!self.history) self.history = [NSMutableArray array];
    [self.history addObject:@{@"request":self.goal, @"reply":result}];
    if (self.history.count > 6) [self.history removeObjectAtIndex:0];
    self.goal = nil;
    self.pending = nil;
}

- (NSDictionary *)context:(NSDictionary *)snapshot pinned:(BOOL)pinned {
    NSMutableDictionary *input = snapshot.mutableCopy;
    input[@"mode"] = @"drive";
    input[@"pinned"] = @(pinned);
    input[@"canOpenApps"] = @(!pinned && (!self.bindingError || self.bindingError == 4));
    input[@"awaitingClarification"] = @(self.awaitingClarification);
    if (self.bindingError) {
        input[@"windowUnavailable"] = @YES;
        input[@"app"] = @"Unavailable";
    }
    if (self.history.count && !self.results.count) input[@"history"] = self.history.copy;
    if (self.results.count) input[@"previousActions"] = self.results.copy;
    return input;
}

- (BOOL)needsImage {
    return [@[@"move", @"drag", @"double_click", @"click_at"] containsObject:self.pending[@"action"]];
}

// Only steps go to the worker. Text is rendered as plain text in the panel
// and never interpreted as an event or as an action.
- (int32_t)accept:(NSData *)response {
    if (!response.length || response.length > 16384) return 0;
    NSDictionary *d = [NSJSONSerialization JSONObjectWithData:response options:0 error:nil];
    if (![d isKindOfClass:NSDictionary.class] || d.count != 3) return 0;
    NSArray *steps = d[@"steps"];
    NSString *message = d[@"message"], *kind = d[@"kind"];
    if (![steps isKindOfClass:NSArray.class] || ![message isKindOfClass:NSString.class] ||
        ![kind isKindOfClass:NSString.class]) return 0;
    if (![kind isEqual:@"action"]) {
        if (![@[@"answer",@"clarify",@"done"] containsObject:kind] || steps.count ||
            message.length > 1200 || ([kind isEqual:@"done"] && !self.results.count)) return 0;
        NSString *text = [message stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (!text.length) return 0;
        if ([kind isEqual:@"done"] && ![self.results.lastObject[@"result"] isEqual:@"sent"]) return -9;
        self.reply = text;
        self.awaitingClarification = [kind isEqual:@"clarify"];
        return -7;
    }
    if (message.length || steps.count != 1) return 0;
    for (NSDictionary *step in steps) {
        if (![step isKindOfClass:NSDictionary.class] || step.count != 2 ||
            ![step[@"action"] isKindOfClass:NSString.class] || ![step[@"target"] isKindOfClass:NSString.class]) return 0;
    }
    NSDictionary *step = steps.firstObject;
    NSString *verb = step[@"action"];
    NSURL *destination = glintWebAction(verb) ? glintWebURL(step[@"target"]) : nil;
    if (glintWebAction(verb) && !destination) return -11;
    // A blocked write sent no input. Permit one retry after a focus
    // change, never after a delivered write or an ambiguous delivery.
    NSDictionary *last = self.results.lastObject;
    BOOL refocused = [last[@"result"] isEqual:@"sent"] &&
        ([@[@"click", @"click_at", @"open_app"] containsObject:last[@"action"]] ||
         ([last[@"action"] isEqual:@"key"] &&
          [@[@"cmd+l", @"cmd+f", @"tab", @"shift+tab"] containsObject:last[@"target"]]));
    BOOL blockedWrite = NO;
    NSUInteger matches = 0;
    for (NSDictionary *previous in self.results) {
        BOOL sent = [previous[@"result"] isEqual:@"sent"];
        if (destination && glintWebAction(previous[@"action"]) &&
            [destination isEqual:glintWebURL(previous[@"target"])]) return -9;
        if ([previous[@"action"] isEqual:@"type"]) blockedWrite = !sent;
        if (![previous[@"action"] isEqual:verb] || ![previous[@"target"] isEqual:step[@"target"]]) continue;
        if (sent && [verb isEqual:@"scroll"]) continue;
        if (++matches > 1) return -9;
        if (!sent && refocused && [verb isEqual:@"type"]) continue;
        if ([verb isEqual:@"key"] && [step[@"target"] isEqual:@"cmd+l"] &&
            [last[@"action"] isEqual:@"type"] && ![last[@"result"] isEqual:@"sent"]) continue;
        return -9;
    }
    if (blockedWrite && [verb isEqual:@"type"] && !refocused) return -9;
    if (blockedWrite && [verb isEqual:@"key"] && [step[@"target"] isEqual:@"return"]) return -9;
    self.awaitingClarification = NO;
    self.pending = step;
    return 1;
}

- (void)record:(NSString *)result {
    if (!self.pending) return;
    NSMutableDictionary *row = self.pending.mutableCopy;
    row[@"result"] = result;
    [self.results addObject:row];
    self.pending = nil;
}
@end
