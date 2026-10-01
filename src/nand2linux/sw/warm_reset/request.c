/* Issue88: fixed warm-reset request. No retry, generic address, or recovery. */
#include <stdint.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/mman.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
#include "../include/n2l/memory_map.h"

#ifndef N2L_RESET_READ
#define N2L_RESET_READ(p) (*(p))
#define N2L_RESET_WRITE(p, v) (*(p) = (v))
#endif
#ifndef N2L_RESET_ANNOUNCE
static int announce_request(const char *marker, size_t length)
{
    if (write(STDOUT_FILENO, marker, length) != (ssize_t)length)
        return -1;
    if (tcdrain(STDOUT_FILENO) != 0) return -1;
    // The 8250 drain may exclude 1024 bytes in the mux, 16 in the PHY FIFO,
    // and one active shifter: at 2 Mbaud all 1041 need at most 5.205 ms.
    struct timespec tail = {.tv_sec = 0, .tv_nsec = 10000000};
    while (nanosleep(&tail, &tail) != 0) {
        if (errno != EINTR) return -1;
    }
    return 0;
}
#define N2L_RESET_ANNOUNCE(marker, length) announce_request(marker, length)
#endif

static int valid_nonce(const char *nonce)
{
    if (strlen(nonce) != 32) return 0;
    for (unsigned i = 0; i < 32; ++i)
        if (!((nonce[i] >= '0' && nonce[i] <= '9') ||
              (nonce[i] >= 'a' && nonce[i] <= 'f'))) return 0;
    return 1;
}

/* The foreground helper alone reads the host's one-time commit line. */
static int wait_for_commit(const char *nonce)
{
    static const char commit_prefix[] = "N2L_RESET_COMMIT ";
    static const char marker_prefix[] = "N2L_RESET_ARMING 57520100 00000040 ";
    struct termios old_tty, quiet_tty;
    char expected[sizeof(commit_prefix)-1 + 32 + 1];
    char received[sizeof(expected) + 1];
    memcpy(expected, commit_prefix, sizeof(commit_prefix)-1);
    memcpy(expected + sizeof(commit_prefix)-1, nonce, 32);
    expected[sizeof(expected)-1] = '\n';
    if (tcgetattr(STDIN_FILENO, &old_tty) != 0) return -1;
    quiet_tty = old_tty;
    quiet_tty.c_lflag = (tcflag_t)((quiet_tty.c_lflag | ICANON) & ~(ECHO | ECHONL));
    if (tcsetattr(STDIN_FILENO, TCSANOW, &quiet_tty) != 0) return -1;
    int ok = 0;
    if (tcflush(STDIN_FILENO, TCIFLUSH) == 0) {
        char marker[sizeof(marker_prefix)-1 + 32 + 1];
        memcpy(marker, marker_prefix, sizeof(marker_prefix)-1);
        memcpy(marker + sizeof(marker_prefix)-1, nonce, 32);
        marker[sizeof(marker)-1] = '\n';
        if (N2L_RESET_ANNOUNCE(marker, sizeof(marker)) == 0) {
            struct pollfd input = {.fd = STDIN_FILENO, .events = POLLIN};
            if (poll(&input, 1, 10000) == 1 && input.revents == POLLIN) {
                ssize_t count = read(STDIN_FILENO, received, sizeof(received));
                ok = count == (ssize_t)sizeof(expected) &&
                     memcmp(received, expected, sizeof(expected)) == 0;
            }
        }
    }
    if (tcsetattr(STDIN_FILENO, TCSANOW, &old_tty) != 0) return -1;
    return ok ? 0 : -1;
}

static void io_fence(void)
{
#ifdef __riscv
    __asm__ volatile ("fence iorw, iorw" ::: "memory");
#else
    __asm__ volatile ("" ::: "memory"); /* Host logic tests only. */
#endif
}

/* 0 checks, 1 legacy request, 2 no-store probe, 3 host-confirmed request. */
static int request_once(volatile uint32_t *regs, int mode, const char *nonce)
{
    io_fence();
    if (N2L_RESET_READ(regs + N2L_WARM_RESET_CAPABILITY_OFFSET / 4) != 0x57520100u ||
        N2L_RESET_READ(regs + N2L_WARM_RESET_STATUS_OFFSET / 4) != 0x40u)
        return 1;
    io_fence();
    if (!mode) return 0;
    /* The host must see a completely transmitted marker before we reset UART. */
    if (mode == 3) {
        if (!nonce || wait_for_commit(nonce) != 0) return 1;
    } else {
        static const char marker[] = "N2L_RESET_ARMING 57520100 00000040\n";
        if (N2L_RESET_ANNOUNCE(marker, sizeof(marker)-1) != 0) return 1;
    }
    if (mode == 2) return 0;
    N2L_RESET_WRITE(regs + N2L_WARM_RESET_REQUEST_OFFSET / 4, N2L_WARM_RESET_REQUEST_KEY);
    io_fence();
    /* Even if still executing, acceptance cannot be inferred. Never store again. */
    return 2;
}

int main(int argc, char **argv)
{
    int mode;
    if (argc < 2 || argc > 3 ||
        (strcmp(argv[1], "--check") && strcmp(argv[1], "--request") &&
         strcmp(argv[1], "--probe-arming") && strcmp(argv[1], "--request-ack")) ||
        (strcmp(argv[1], "--request-ack") ? argc != 2 : argc != 3 || !valid_nonce(argv[2])))
        return 64;
    mode = !strcmp(argv[1], "--request") ? 1 : !strcmp(argv[1], "--probe-arming") ? 2 :
           !strcmp(argv[1], "--request-ack") ? 3 : 0;
    int fd = open("/dev/mem", O_RDWR | O_SYNC | O_CLOEXEC);
    if (fd < 0) return 1;
    long page = sysconf(_SC_PAGESIZE);
    if (page != 4096) { close(fd); return 1; }
    void *base = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd,
                      N2L_N2L_WARM_RESET_BASE & ~4095u);
    if (base == MAP_FAILED) { close(fd); return 1; }
    volatile uint32_t *regs = (volatile uint32_t *)((char *)base +
                              (N2L_N2L_WARM_RESET_BASE & 4095u));
    int rc = request_once(regs, mode, mode == 3 ? argv[2] : NULL);
    if (!mode && rc == 0) {
        static const char ready[] = "N2L_RESET_READY 57520100 00000040\n";
        if (write(STDOUT_FILENO, ready, sizeof(ready)-1) != (ssize_t)(sizeof(ready)-1)) rc = 1;
    }
    munmap(base, 4096);
    close(fd);
    return rc;
}
