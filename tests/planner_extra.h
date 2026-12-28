// Feed a second turn over the same connection. Delayed events, timeouts
// and a concurrent submit must never replace the current answer.
static void testPlannerExtra(void) {
    ScriptedPlanner *p = scripted(@"chatgpt", YES, @"completed", @"find");
    NSString *reply = @"{\"kind\":\"answer\",\"message\":\"Hello!\",\"steps\":[]}";
    NSDictionary *stale = @{@"type":@"agentMessage", @"text":@"stale"};
    [p.script addObjectsFromArray:@[
        @{@"id":@5, @"result":@{@"turn":@{@"id":@"second"}}},
        @{@"method":@"item/completed", @"params":@{@"threadId":@"t", @"turnId":@"second",
            @"item":@{@"type":@"agentMessage", @"text":reply}}},
        @{@"method":@"item/completed", @"params":@{@"threadId":@"t", @"turnId":@"second",
            @"item":@{@"type":@"agentMessage", @"phase":@"commentary", @"text":@"not the final answer"}}},
        @{@"method":@"item/completed", @"params":@{@"threadId":@"t", @"turnId":@"r", @"item":stale}},
        @{@"method":@"item/completed", @"params":@{@"threadId":@"wrong", @"turnId":@"second", @"item":stale}},
        @{@"method":@"turn/completed", @"params":@{@"threadId":@"t", @"turn":@{@"id":@"r", @"status":@"failed"}}},
        @{@"method":@"turn/completed", @"params":@{@"threadId":@"t", @"turn":@{@"id":@"second", @"status":@"completed"}}}
    ]];
    __block NSUInteger callbacks = 0;
    [p plan:@"{}" image:nil completion:^(NSData *first, int32_t error) {
        assert(first.length && !error && !p.cancelled);
        callbacks++;
        NSUInteger previous = p.generation;
        [p plan:@"{}" image:nil completion:^(NSData *second, int32_t failure) {
            assert(!failure && [second isEqual:[reply dataUsingEncoding:NSUTF8StringEncoding]]);
            callbacks++;
        }];
        [p finishTurn:previous data:nil error:-6];
        assert(!p.cancelled);
    }];
    [p plan:@"{}" image:nil completion:^(NSData *data, int32_t error) {
        assert(!data && error == -3);
        callbacks++;
    }];
    for (int i=0; i<100 && callbacks < 3; i++) pump(.01);
    assert(callbacks == 3 && !p.cancelled && !p.pending && p.rpcNumber == 5);
    // A turn deadline racing a late transport result completes exactly once.
    [p plan:@"{}" image:nil completion:^(NSData *data, int32_t error) {
        assert(!data && error == -6);
        callbacks++;
    }];
    [p finishTurn:p.generation data:nil error:-6];
    pump(.03);
    assert(callbacks == 4 && p.cancelled && !p.pending);
    // Large image echoes and a second event may arrive together.
    GlintPlanner *transport = [GlintPlanner new];
    transport.buffer = [[@"{\"image\":\"" dataUsingEncoding:NSUTF8StringEncoding] mutableCopy];
    [transport.buffer appendData:[[@"" stringByPaddingToLength:1100000 withString:@"A" startingAtIndex:0]
                                 dataUsingEncoding:NSUTF8StringEncoding]];
    [transport.buffer appendData:[@"\"}\n{\"id\":5}\n" dataUsingEncoding:NSUTF8StringEncoding]];
    assert([[transport nextEvent][@"image"] length] == 1100000);
    assert([[transport nextEvent][@"id"] isEqual:@5]);
    puts("Persistent planner turn isolation, overlap, image events and timeout passed.");
}
