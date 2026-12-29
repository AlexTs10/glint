@interface SimulatedVoice : GlintVoice
@end
@implementation SimulatedVoice
- (void)start { [self setValue:@YES forKey:@"active"]; }
- (void)beginSegment { [self setValue:@([[self valueForKey:@"generation"] unsignedIntegerValue]+1) forKey:@"generation"]; }
@end

static NSData *replyData(NSString *kind, NSString *message, NSArray *steps) {
    return [NSJSONSerialization dataWithJSONObject:@{@"kind":kind, @"message":message, @"steps":steps}
        options:0 error:nil];
}

static void testInputRecovery(void) {
    Glint *bar = [Glint new];
    bar.worker = [NSTask new]; // Only route synthetic worker events.
    bar.session = [GlintSession new];
    GlintSession *session = bar.session;
    NSData *type = replyData(@"action", @"", @[@{@"action":@"type", @"target":@"https://mail.google.com/"}]);
    NSData *focus = replyData(@"action", @"", @[@{@"action":@"key", @"target":@"cmd+l"}]);
    NSData *enter = replyData(@"action", @"", @[@{@"action":@"key", @"target":@"return"}]);
    NSDictionary *failures = @{@"R9":@"no editable focus", @"R27":@"selection blocked", @"R28":@"field not writable"};
    for (NSString *event in failures) {
        [session begin:@"Go to Gmail"];
        assert([session accept:type] == 1);
        [bar receiveEvent:event];
        NSDictionary *ctx = [session context:@{@"focusedInput":@"no editable focus"} pinned:NO];
        assert([ctx[@"previousActions"][0][@"result"] isEqual:failures[event]]);
        assert([ctx[@"focusedInput"] isEqual:@"no editable focus"]);
        assert([session accept:replyData(@"done", @"Opened", @[])] == -9);
        assert([session accept:type] == -9 && [session accept:enter] == -9);
        assert([session accept:focus] == 1);
        [session record:@"sent"];
        assert([session accept:enter] == -9);
        assert([session accept:type] == 1);
        [session record:@"sent"];
        assert([session accept:type] == -9 && [session accept:enter] == 1);
    }
    [session begin:@"Go to Gmail"];
    for (int attempt = 0; attempt < 2; ++attempt) {
        assert([session accept:focus] == 1);
        [session record:@"sent"];
        assert([session accept:type] == 1);
        [bar receiveEvent:@"R27"];
    }
    assert([session accept:focus] == -9 && [session accept:type] == -9);
    [session begin:@"Type once"];
    assert([session accept:type] == 1);
    [session record:@"sent"];
    assert([session accept:focus] == 1);
    [session record:@"sent"];
    assert([session accept:type] == -9);
    puts("Input feedback, focus recovery, blocked Return and repeat limits passed.");
}

static void testConversation(Glint *app) {
    GlintSession *session = [GlintSession new];
    [session begin:@"Share this"];
    NSArray *click = @[@{@"action":@"click", @"target":@"Share"}];
    assert(![session accept:replyData(@"answer", @"Hello", click)]);
    assert(![session accept:replyData(@"action", @"", @[])]);
    assert(![session accept:replyData(@"done", @"Done", @[])]);
    assert(![session accept:replyData(@"action", @"", [click arrayByAddingObjectsFromArray:click])]);
    assert([session accept:replyData(@"action", @"", click)] == 1);
    [session record:@"sent"];
    assert([session accept:replyData(@"action", @"", click)] == -9);
    NSDictionary *next = [session context:@{} pinned:YES];
    assert([next[@"previousActions"][0][@"target"] isEqual:@"Share"]);
    assert([session accept:replyData(@"done", @"Shared", @[])] == -7);
    [session finish:session.reply];
    [session begin:@"Actually, the other one"];
    assert([session accept:replyData(@"clarify", @"Which one?", @[])] == -7);
    [session finish:session.reply];
    [session begin:@"Notes"];
    next = [session context:@{} pinned:YES];
    assert([next[@"awaitingClarification"] boolValue] && ![next[@"canOpenApps"] boolValue]);
    assert(session.awaitingClarification && [next[@"history"] count] == 2 && !next[@"previousActions"]);
    assert([session accept:replyData(@"action", @"", @[@{@"action":@"drag",@"target":@"1,2,3,4"}])] == 1);
    assert(session.needsImage);

    [app resetSession];
    app.session = session;
    assert(![app currentImageValid]);
    [app newConversation];
    assert(!app.session.awaitingClarification && !app.session.goal);
    // Exercise the real Blood worker with no bound app. Text still works,
    // but no plan may deliver input.
    app.codexItem.state = NSControlStateValueOn;
    ScriptedPlanner *chat = scripted(@"chatgpt", YES, @"completed", @"find");
    NSString *question = @"Which document?";
    NSString *reply = [[NSString alloc] initWithData:replyData(@"clarify", question, @[]) encoding:NSUTF8StringEncoding];
    chat.script[1] = chatEvent(reply);
    app.planner = chat;
    [app start:@[@"--task", @"0", @"0", @"drive"] input:[@"Open it" dataUsingEncoding:NSUTF8StringEncoding]];
    waitForWorker(app);
    assert([app.note.stringValue isEqual:question] && app.session.awaitingClarification);
    assert([chat.submittedContext[@"windowUnavailable"] boolValue] && !app.steps.count);
    ScriptedPlanner *blocked = scripted(@"chatgpt", YES, @"completed", @"click");
    app.planner = blocked;
    [app start:@[@"--task", @"0", @"0", @"drive"] input:[@"Find" dataUsingEncoding:NSUTF8StringEncoding]];
    waitForWorker(app);
    assert([app.note.stringValue containsString:@"active window"] && !app.steps.count);
    assert([blocked.submittedContext[@"history"][0][@"reply"] isEqual:question]);
    // A real unbound worker can reach app resolution. Use a rejected
    // path so this test can never launch an app on the host.
    [app newConversation];
    ScriptedPlanner *launch = scripted(@"chatgpt", YES, @"completed", @"open_app");
    launch.script[1] = chatEvent([[NSString alloc] initWithData:replyData(@"action", @"",
        @[@{@"action":@"open_app", @"target":@"invalid/path"}]) encoding:NSUTF8StringEncoding]);
    app.planner = launch;
    [app submitCommand:@"Chrome"];
    waitForWorker(app);
    assert([app.note.stringValue containsString:@"unique app"] && app.steps.count == 1);
    assert([launch.submittedContext[@"windowUnavailable"] boolValue] && [launch.submittedContext[@"canOpenApps"] boolValue]);
    [app newConversation];
    GlintVoice *real = app.voice;
    SimulatedVoice *voice = [SimulatedVoice new];
    voice.changed = real.changed;
    voice.submit = real.submit;
    app.voice = voice;
    app.codexItem.state = NSControlStateValueOn;
    ScriptedPlanner *spoken = scripted(@"chatgpt", YES, @"completed", @"find");
    spoken.script[1] = chatEvent(reply);
    app.planner = spoken;
    pressShortcut();
    assert(voice.active);
    [voice transcript:@"Open it" final:YES];
    pump(.03);
    waitForWorker(app);
    assert(voice.active && [app.note.stringValue isEqual:question]);
    [voice transcript:@"help" final:NO];
    [app runCommand];
    assert(voice.active && [app.note.stringValue containsString:@"demo"] && !app.submit.enabled);
    app.worker = [NSTask new];
    [voice transcript:@"Actually, stop" final:NO];
    assert(!app.worker && voice.active && [app.command isEqual:@"Actually, stop"]);
    pressShortcut();
    pump(.76);
    assert(!voice.active && !app.worker);
    app.voice = real;
    app.codexItem.state = NSControlStateValueOff;
    [app newConversation];
    puts("Conversation, strict responses, repeat guard and continuous voice interruption passed.");
}
