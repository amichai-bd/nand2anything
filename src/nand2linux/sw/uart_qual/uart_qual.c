/* Bounded console-path byte qualification for the 2 Mbaud Linux console.
 * n2l-console alone owns ttyS0 and forwards its bytes through the shell PTY.
 * The child uses that inherited PTY; the waiting shell cannot consume input.
 */
#define _DEFAULT_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define MAX_BYTES 65536u
#define IO_BURST 32u
#define RX_BURST 8u
#define DEADLINE_BASE_MS 40000u
#define DEADLINE_PER_BYTE_MS 40u
#define ACK 0x06u

static uint32_t next_random(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return x;
}

static int decimal(const char *s, uint32_t min, uint32_t max, uint32_t *out)
{
    uint32_t value = 0;
    if (*s == '\0')
        return -1;
    for (; *s != '\0'; s++) {
        uint32_t digit;
        if (*s < '0' || *s > '9')
            return -1;
        digit = (uint32_t)(*s - '0');
        if (value > (max - digit) / 10u)
            return -1;
        value = value * 10u + digit;
    }
    if (value < min || value > max)
        return -1;
    *out = value;
    return 0;
}

static int64_t monotonic_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int ready_io(int fd, short events, int64_t end)
{
    struct pollfd pfd = {.fd = fd, .events = events};
    for (;;) {
        int64_t left = end - monotonic_ms();
        if (left <= 0)
            return -1;
        int rc = poll(&pfd, 1, left > 1000 ? 1000 : (int)left);
        if (rc > 0)
            return (pfd.revents & events) != 0 && (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)) == 0 ? 0 : -1;
        if (rc < 0 && errno != EINTR)
            return -1;
    }
}

static int write_all(int fd, const uint8_t *data, size_t len, int64_t end)
{
    size_t done = 0;
    while (done < len) {
        if (ready_io(fd, POLLOUT, end) != 0)
            return -1;
        ssize_t n = write(fd, data + done, len - done);
        if (n > 0)
            done += (size_t)n;
        else if (n != -1 || (errno != EINTR && errno != EAGAIN))
            return -1;
    }
    return 0;
}

static int receive(int fd, uint32_t *state, uint32_t *done, size_t want,
                   int64_t end)
{
    uint8_t data[IO_BURST];
    if (want == 0 || want > sizeof(data))
        return -1;
    size_t received = 0;
    while (received < want) {
        if (received >= sizeof(data))
            return -1;
        if (ready_io(fd, POLLIN, end) != 0)
            return -1;
        size_t available = sizeof(data) - received;
        if (available > want - received)
            available = want - received;
        ssize_t n = read(fd, data + received, available);
        if (n > 0) {
            received += (size_t)n;
        } else if (n != -1 || (errno != EINTR && errno != EAGAIN))
            return -1;
    }
    for (size_t i = 0; i < want; i++) {
        if (data[i] != (uint8_t)next_random(state))
            return -2;
    }
    *done += (uint32_t)want;
    return 0;
}

static int transmit(int fd, uint32_t *state, uint32_t *done, uint32_t count,
                    size_t limit, int64_t end, int terminal_safe)
{
    uint8_t data[IO_BURST];
    size_t n = count - *done;
    if (n > limit)
        n = limit;
    if (n > sizeof(data))
        n = sizeof(data);
    for (size_t i = 0; i < n; i++) {
        uint8_t value = (uint8_t)next_random(state);
        /* Duplex output is mirrored to Linux VT. Escape sequences there can
         * synthesize keyboard replies and contaminate the guest's raw input. */
        data[i] = terminal_safe ? (uint8_t)(32u + value % 95u) : value;
    }
    if (write_all(fd, data, n, end) != 0)
        return -1;
    *done += (uint32_t)n;
    return 0;
}

int main(int argc, char **argv)
{
    uint32_t count, seed, rx_count = 0, tx_count = 0;
    uint32_t rx_state, tx_state;
    int rx_mode, tx_mode, result = 1;
    struct termios saved, raw;
    int64_t end;
    char line[96];

    if (argc != 4 || decimal(argv[2], 1, MAX_BYTES, &count) != 0 ||
        decimal(argv[3], 1, UINT32_MAX, &seed) != 0 ||
        (strcmp(argv[1], "rx") && strcmp(argv[1], "tx") && strcmp(argv[1], "duplex"))) {
        fputs("usage: uart_qual rx|tx|duplex COUNT(1..65536) SEED(1..4294967295)\n", stderr);
        return 2;
    }
    rx_mode = strcmp(argv[1], "tx") != 0;
    tx_mode = strcmp(argv[1], "rx") != 0;
    rx_state = seed;
    tx_state = seed ^ UINT32_C(0xa5c39e71);
    if (!isatty(STDIN_FILENO) || !isatty(STDOUT_FILENO) ||
        tcgetattr(STDIN_FILENO, &saved) != 0) {
        return 3;
    }
    raw = saved;
    cfmakeraw(&raw);
    raw.c_cc[VMIN] = 0;
    raw.c_cc[VTIME] = 0;
    if (tcsetattr(STDIN_FILENO, TCSANOW, &raw) != 0) {
        return 3;
    }
    /* Physical duplex credit exchange is dominated by host round trips, not
     * the 2 Mbaud wire. Keep the job finite while allowing its full count. */
    end = monotonic_ms() + DEADLINE_BASE_MS +
          (int64_t)count * DEADLINE_PER_BYTE_MS;
    int ready_len = snprintf(line, sizeof(line), "N2Q_READY %s %u %u\n", argv[1], count, seed);
    if (ready_len < 0 || ready_len >= (int)sizeof(line) ||
        tcflush(STDIN_FILENO, TCIFLUSH) != 0 ||
        write_all(STDOUT_FILENO, (const uint8_t *)line, (size_t)ready_len, end) != 0)
        goto restore;

    while (rx_count < (rx_mode ? count : 0u) || tx_count < (tx_mode ? count : 0u)) {
        size_t width = count - rx_count;
        size_t limit = rx_mode && !tx_mode ? RX_BURST : IO_BURST;
        if (width > limit)
            width = limit;
        if (rx_mode && tx_mode) {
            /* Each four received bytes release only the matching four TX
             * bytes. Native Q cannot use prequeued TX as credit to send the
             * next host piece before this process has drained the last one. */
            for (size_t left = width; left > 0;) {
                size_t piece = left < 4u ? left : 4u;
                if (receive(STDIN_FILENO, &rx_state, &rx_count, piece, end) != 0)
                    goto restore;
                if (transmit(STDOUT_FILENO, &tx_state, &tx_count, count, piece, end, 1) != 0)
                    goto restore;
                left -= piece;
            }
        } else if (tx_mode) {
            if (transmit(STDOUT_FILENO, &tx_state, &tx_count, count, IO_BURST, end, 0) != 0)
                goto restore;
        } else {
            if (receive(STDIN_FILENO, &rx_state, &rx_count, width, end) != 0)
                goto restore;
        }
        if (rx_mode) {
            const uint8_t ack = ACK;
            if (write_all(STDOUT_FILENO, &ack, 1, end) != 0)
                goto restore;
        }
    }
    result = 0;
restore:
    if (tcsetattr(STDIN_FILENO, TCSANOW, &saved) != 0)
        result = 4;
    int done_len = snprintf(line, sizeof(line), "N2Q_DONE %u %u %d\n",
                            rx_count, tx_count, result);
    if (done_len < 0 || done_len >= (int)sizeof(line) ||
        write_all(STDOUT_FILENO, (const uint8_t *)line, (size_t)done_len, monotonic_ms() + 1000) != 0)
        result = 4;
    return result;
}
