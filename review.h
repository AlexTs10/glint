#import <sys/socket.h>
#import <unistd.h>

enum { GlintPress = 'P', GlintInsert = 'I', GlintApprove = 'Y' };
static inline BOOL glintWrite(int fd, const void *bytes, size_t count) {
    int yes = 1;
    if (setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes))) return NO;
    while (count) {
        ssize_t sent = send(fd, bytes, count, 0);
        if (sent <= 0) return NO;
        bytes = (const uint8_t *)bytes + sent;
        count -= sent;
    }
    return YES;
}
static inline BOOL glintSend(int fd, char value) {
    return glintWrite(fd, &value, 1);
}
