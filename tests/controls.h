// Exercise parsing and safety boundaries without posting any desktop events.
static void testControls(void) {
    const GlintShortcut *key = shortcutFor(@"cmd+f");
    assert(key && key->code == kVK_ANSI_F && key->flags == kCGEventFlagMaskCommand);
    assert(shortcutFor(@"shift+tab")->flags == kCGEventFlagMaskShift);
    assert(shortcutFor(@"return")->flags == 0);
    CGEventRef synthetic = CGEventCreateKeyboardEvent(NULL, key->code, true);
    assert(synthetic);
    markDriveEvent(synthetic, key->flags);
    assert(CGEventGetIntegerValueField(synthetic, kCGEventSourceUserData) == 0x474C494E54);
    assert(CGEventGetIntegerValueField(synthetic, kCGKeyboardEventKeycode) == kVK_ANSI_F);
    assert(CGEventGetFlags(synthetic) == kCGEventFlagMaskCommand);
    CFRelease(synthetic);
    for (NSString *s in @[@"cmd+q", @"cmd+v", @"cmd+space", @"cmd+f\n", @"ctrl+option+delete", @""]) {
        assert(!shortcutFor(s));
    }
    CGRect rect = CGRectMake(-800, 15, 800, 500);
    CGPoint start, end;
    assert(drivePoints(@"0,0,1000,1000", rect, YES, &start, &end));
    assert(CGPointEqualToPoint(start, CGPointMake(-800, 15)));
    assert(CGPointEqualToPoint(end, CGPointMake(-1, 514)));
    assert(drivePoints(@"500,500", rect, NO, &start, &end));
    assert(CGPointEqualToPoint(start, CGPointMake(-400, 265)) && CGPointEqualToPoint(start, end));
    for (NSString *s in @[@"500", @"1,2,3", @"2,", @",1", @"1001,250", @"-1,0", @"0.2,0.2",
                           @"x,y", @"1,2\n", @"1 2,3", @"01e2,0", @"0,0,0,0"]) {
        assert(!drivePoints(s, rect, NO, &start, &end));
        assert(!drivePoints(s, rect, YES, &start, &end));
    }
    assert(!drivePoints(@"2,3", CGRectNull, NO, &start, &end));
    int32_t x, y;
    assert(driveScroll(@"down", &y, &x) && y < 0 && !x);
    assert(driveScroll(@"left", &y, &x) && x > 0 && !y);
    assert(!driveScroll(@"1000", &y, &x));
    NSString *address = @"https://example.test/";
    assert(fullAddressSelected(address, CFRangeMake(0, address.length)));
    assert(fullAddressSelected(@"", CFRangeMake(0, 0)));
    assert(!fullAddressSelected(nil, CFRangeMake(0, 0)));
    assert(!fullAddressSelected(address, CFRangeMake(1, address.length-1)));
    assert(!fullAddressSelected(address, CFRangeMake(0, address.length-1)));
    assert(!fullAddressSelected(address, CFRangeMake(address.length, 0)));
    assert(appNameAllowed(@"TextEdit"));
    for (NSString *s in @[@"", @".hidden", @"file:///Applications/X.app", @"../X", @"Foo\n", @"example:42"])
        assert(!appNameAllowed(s));
    assert(glint_control((const uint8_t *)"key", 3, (const uint8_t *)"return", 6) == 2);
    puts("Drive control parsing, bounds and mode restrictions passed.");
}
