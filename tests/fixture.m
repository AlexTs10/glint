#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>

static const char *label = "Share";
static int rounds;
int32_t glint_begin(uint32_t owner, uint32_t window, const uint8_t *mode, size_t n) {
    if (!owner) return -2;
    if (owner == 2) return -1;
    return 1;
}
int32_t glint_rescan(void) { return 1; }
uint64_t glint_label(uint64_t i, uint8_t *out, size_t capacity) {
    assert(!i && strlen(label) <= capacity);
    memcpy(out, label, strlen(label));
    return strlen(label);
}
uint8_t glint_event(const uint8_t *event, size_t n) {
    if (*event == 'R') {
        if (n == 2 && event[1] == '9') puts("no editable focus");
        else if (n == 3) printf("blocked %.*s\n", (int)n-1, event+1);
        else puts("missing");
    }
    return 1;
}
uint8_t glint_press(uint64_t index) {
    assert(!index);
    printf("press %s\n", label);
    label = !strcmp(label, "Share") ? "Copy Link" : "Copied";
    return 0;
}
uint8_t glint_control(const uint8_t *verb, size_t n, const uint8_t *target, size_t m) {
    if ((n == 8 && !memcmp(verb, "open_url", 8)) ||
        (n == 17 && !memcmp(verb, "open_url_continue", 17))) {
        assert(m == strlen("https://mail.google.com/") && !memcmp(target, "https://mail.google.com/", m));
        puts("open website");
        label = "Browser";
        return 0;
    }
    if (n == 8 && !memcmp(verb, "open_app", 8)) {
        assert(m == 13 && !memcmp(target, "Google Chrome", 13));
        puts("open Google Chrome");
        label = "Chrome";
        return 0;
    }
    if (m == 5 && !memcmp(target,"cmd+l",5)) {
        puts("key cmd+l");
        label = "Address bar";
        return 0;
    }
    assert(n == 3 && !memcmp(verb,"key",3) && m == 5 && !memcmp(target,"cmd+f",5));
    puts("key cmd+f");
    label = "Search";
    return 0;
}
int32_t glint_plan(const uint8_t *goal, size_t n, uint8_t *out, size_t cap) {
    printf("observe %s\n", label);
    ++rounds;
    const char *verb = "click", *target = rounds == 1 ? "Missing" : label;
    if (*goal == 'U') {
        if (rounds > 2) return -7;
        verb = rounds == 1 ? (n == 3 ? "open_url" : "open_url_continue") : "key";
        target = rounds == 1 ? "https://mail.google.com/" : "cmd+f";
    } else if (*goal == 'G') {
        if (rounds > 3) return -7;
        verb = rounds == 2 ? "key" : "type";
        target = rounds == 2 ? "cmd+l" : "https://mail.google.com/";
    } else if (*goal == 'C') {
        if (rounds > 2) return -7;
        verb = rounds == 1 ? "open_app" : "key";
        target = rounds == 1 ? "Google Chrome" : "cmd+f";
    } else if (*goal == 'l' || *goal == 's') {
        if (*goal == 's' && rounds > 1) return -7;
        verb = "key";
        target = "cmd+f";
    } else if (!strcmp(label, "Copied")) return -7;
    return snprintf((char *)out, cap, "{\"steps\":[{\"action\":\"%s\",\"target\":\"%s\"}]}", verb, target);
}
void glint_bar(void) { __builtin_trap(); }
void glint_scan(void) { __builtin_trap(); }
void glint_demo(void) { __builtin_trap(); }
uint8_t glint_insert(uint32_t owner, uint32_t window, uint8_t address, const uint8_t *text, size_t count) {
    if (rounds == 1) {
        assert(!address);
        return (uint8_t)owner;
    }
    assert(rounds == 3 && address && !strcmp(label, "Address bar"));
    printf("type %.*s\n", (int)count, text);
    label = "URL entered";
    return 0;
}
void glint_point(void) { __builtin_trap(); }
void glint_toggle(void) { __builtin_trap(); }
