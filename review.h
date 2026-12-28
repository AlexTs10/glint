#import <sys/socket.h>
#import <unistd.h>

// Worker stdout is a private socket. Direction matters: the worker announces
// the outlined action, then accepts exactly one explicit approval from the bar.
enum { GlintPress = 'P', GlintInsert = 'I', GlintApprove = 'Y' };
static inline BOOL glintSend(int fd, char value) {
    int yes = 1;
    return setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes)) == 0 &&
           send(fd, &value, 1, 0) == 1;
}
