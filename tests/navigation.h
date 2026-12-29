// Stand-in for Launch Services. Never send a URL to a real browser in tests.
@interface TestWorkspace : NSObject
@property(nonatomic, strong) NSRunningApplication *frontmostApplication;
@property(nonatomic, strong) NSURL *application, *link;
@end

@implementation TestWorkspace
- (NSURL *)URLForApplicationToOpenURL:(NSURL *)url {
    assert([url.host isEqual:@"example.invalid"] && !url.query);
    return [NSURL fileURLWithPath:@"/Applications/Test.app"];
}
- (void)openURLs:(NSArray<NSURL *> *)links withApplicationAtURL:(NSURL *)application
    configuration:(NSWorkspaceOpenConfiguration *)config
    completionHandler:(void (^)(NSRunningApplication *, NSError *))completion {
    assert(links.count == 1 && config.activates && !config.createsNewApplicationInstance && !config.promptsUserIfNeeded);
    self.application = application;
    self.link = links.firstObject;
    completion(nil, nil);
}
@end

static void testNavigation(void) {
    for (NSString *bad in @[@"", @"mailto:a@example.com", @"javascript:alert(1)", @"data:text/plain,abc",
                            @"file:///Applications/Test.app", @"//example.test", @"https:///missing",
                            @"https://user:pass@example.com/", @"https://@example.com", @"https://host:65536",
                            @"https://host:0", @"https://host/invalid path", @"https://host/\n",
                            @"https://host/%XX", @"https://a%2fb.test", @"https://host\\bad"])
        assert(!glintWebURL(bad));
    NSURL *url = glintWebURL(@"HTTPS://Example.TEST:443/Mail?q=Ab%20Cd#Inbox");
    assert([url.absoluteString isEqual:@"https://example.test/Mail?q=Ab%20Cd#Inbox"]);
    assert([glintWebURL(@"http://example.test:8080").absoluteString isEqual:@"http://example.test:8080/"]);
    TestWorkspace *ws = [TestWorkspace new];
    NSURL *app = browserApplication((id)ws, url);
    __block BOOL called = NO;
    launchDestination((id)ws, app, url, ^(NSRunningApplication *running, NSError *error) { called = YES; });
    assert(called && [ws.application.path isEqual:@"/Applications/Test.app"] && [ws.link isEqual:url]);

    GlintSession *session = [GlintSession new];
    [session begin:@"Go to Gmail and search"];
    assert([session accept:replyData(@"action", @"", @[@{@"action":@"open_url", @"target":@"file:///tmp/x"}])] == -11);
    assert([session accept:replyData(@"action", @"", @[@{@"action":@"open_url_continue", @"target":@"https://Mail.Google.com"}])] == 1);
    [session record:@"sent"];
    assert([session accept:replyData(@"action", @"", @[@{@"action":@"open_url", @"target":@"https://mail.google.com:443/"}])] == -9);
    Glint *bar = [Glint new];
    bar.worker = [NSTask new];
    bar.steps = [NSMutableArray arrayWithObject:@"open_app Browser"];
    [bar receiveEvent:@"Lopen_url_continue https://example.test/private?query=hidden"];
    assert([bar.steps.lastObject isEqual:@"open_url example.test"]);
    puts("URL validation, browser dispatch, duplicate prevention and display passed.");
}

// Exercise the planner only. There is deliberately no action executor here.
static void testLiveNavigation(void) {
    GlintPlanner *planner = [GlintPlanner new];
    for (NSString *request in @[@"Go to Gmail", @"Open Gmail and search for receipts"]) {
        GlintSession *session = [GlintSession new];
        [session begin:request];
        NSDictionary *snapshot = @{@"app":@"Google Chrome", @"controls":@[], @"request":request};
        NSData *json = [NSJSONSerialization dataWithJSONObject:[session context:snapshot pinned:NO] options:0 error:nil];
        __block BOOL replied = NO;
        [planner plan:[[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding] image:nil
           completion:^(NSData *response, int32_t error) {
            assert(!error && [session accept:response] == 1);
            NSString *expected = [request isEqual:@"Go to Gmail"] ? @"open_url" : @"open_url_continue";
            NSURL *url = glintWebURL(session.pending[@"target"]);
            NSLog(@"Synthetic navigation: %@ → %@ (%@)", request, session.pending[@"action"], url.host);
            assert([session.pending[@"action"] isEqual:expected]);
            assert([url.scheme isEqual:@"https"] && [url.host isEqual:@"mail.google.com"]);
            replied = YES;
        }];
        for (int i=0; i<600 && !replied; i++) pump(.05);
        assert(replied);
    }
    [planner cancel];
}
