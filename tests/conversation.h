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

static void testConversation(Glint *app) {
    GlintSession *session = [GlintSession new];
    [session begin:@"Share this"];
    NSArray *click = @[@{@"action":@"click", @"target":@"Share"}];
    assert(![session accept:replyData(@"answer", @"Hello", click) preview:NO]);
    assert(![session accept:replyData(@"action", @"", @[]) preview:NO]);
    assert(![session accept:replyData(@"done", @"Done", @[]) preview:NO]);
    assert(![session accept:replyData(@"action", @"", [click arrayByAddingObjectsFromArray:click]) preview:NO]);
    assert([session accept:replyData(@"action", @"", click) preview:NO] == 1);
    [session record:@"sent"];
    assert([session accept:replyData(@"action", @"", click) preview:NO] == -9);
    NSDictionary *next = [session context:@{} mode:@"drive" pinned:YES];
    assert([next[@"previousActions"][0][@"target"] isEqual:@"Share"]);
    assert([session accept:replyData(@"done", @"Shared", @[]) preview:NO] == -7);
    [session finish:session.reply];
    [session begin:@"Actually, the other one"];
    assert([session accept:replyData(@"clarify", @"Which one?", @[]) preview:NO] == -7);
    [session finish:session.reply];
    [session begin:@"Notes"];
    next = [session context:@{} mode:@"drive" pinned:YES];
    assert(session.awaitingClarification && [next[@"history"] count] == 2 && !next[@"previousActions"]);
    assert([session accept:replyData(@"action", @"", @[@{@"action":@"drag",@"target":@"1,2,3,4"}]) preview:NO] == 1);
    assert(session.needsImage);

    [app resetSession];
    app.session = session;
    assert(![app currentImageValid]);
    [app newConversation];
    assert(!app.session.awaitingClarification && !app.session.goal);
    // Exercise the real Blood worker with no bound app. Text still works,
    // but no plan may deliver input.
    app.codexItem.state = NSControlStateValueOn;
    app.taskMode = @"background";
    ScriptedPlanner *chat = scripted(@"chatgpt", YES, @"completed", @"find");
    NSString *question = @"Which document?";
    NSString *reply = [[NSString alloc] initWithData:replyData(@"clarify", question, @[]) encoding:NSUTF8StringEncoding];
    chat.script[1] = @{@"method":@"item/completed", @"params":@{@"threadId":@"t", @"turnId":@"r",
        @"item":@{@"type":@"agentMessage", @"text":reply}}};
    app.planner = chat;
    [app start:@[@"--task", @"0", @"0", @"background"] input:[@"Open it" dataUsingEncoding:NSUTF8StringEncoding]];
    waitForWorker(app);
    assert([app.note.stringValue isEqual:question] && app.session.awaitingClarification);
    assert([chat.submittedContext[@"desktopUnavailable"] boolValue] && !app.steps.count);
    ScriptedPlanner *blocked = scripted(@"chatgpt", YES, @"completed", @"click");
    app.planner = blocked;
    [app start:@[@"--task", @"0", @"0", @"background"] input:[@"Find" dataUsingEncoding:NSUTF8StringEncoding]];
    waitForWorker(app);
    assert([app.note.stringValue containsString:@"Target changed"] && !app.steps.count);
    assert([blocked.submittedContext[@"history"][0][@"reply"] isEqual:question]);
    [app newConversation];
    GlintVoice *real = app.voice;
    SimulatedVoice *voice = [SimulatedVoice new];
    voice.changed = real.changed;
    voice.submit = real.submit;
    app.voice = voice;
    app.mode = @"preview";
    app.codexItem.state = NSControlStateValueOn;
    app.planner = scripted(@"chatgpt", YES, @"completed", @"find");
    [app toggleContinuous];
    assert(voice.continuous);
    [voice start];
    [voice transcript:@"Point to Find" final:YES];
    pump(.03);
    waitForWorker(app);
    assert(voice.active && [app.note.stringValue isEqual:@"Preview   find Find"]);
    app.worker = [NSTask new];
    [voice transcript:@"Actually, stop" final:NO];
    assert(!app.worker && voice.active && [app.command isEqual:@"Actually, stop"]);
    [app dictate];
    pump(.76);
    assert(!voice.active && !app.worker);
    app.voice = real;
    app.continuousItem.state = NSControlStateValueOff;
    app.codexItem.state = NSControlStateValueOff;
    [app newConversation];
    puts("Conversation, strict responses, repeat guard and continuous voice interruption passed.");
}
