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
    if (*event == 'R') puts("missing");
    return 1;
}
uint8_t glint_press(uint64_t index) {
    assert(!index);
    printf("press %s\n", label);
    label = !strcmp(label, "Share") ? "Copy Link" : "Copied";
    return 0;
}
uint8_t glint_control(const uint8_t *verb, size_t n, const uint8_t *target, size_t m) {
    if (n == 8 && !memcmp(verb, "open_app", 8)) {
        assert(m == 13 && !memcmp(target, "Google Chrome", 13));
        puts("open Google Chrome");
        label = "Chrome";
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
    if (*goal == 'C') {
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
void glint_insert(void) { __builtin_trap(); }
void glint_point(void) { __builtin_trap(); }
void glint_toggle(void) { __builtin_trap(); }
