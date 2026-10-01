/* Original n2l demo: 76 columns x 24 rows, one frame per second.
 * Usage: ascii_aquarium [frames]; omit frames to run until Ctrl+C. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define WIDTH 76
#define HEIGHT 24

static volatile sig_atomic_t stopped;

static void stop_animation(int signal_number)
{
    (void)signal_number;
    stopped = 1;
}

static int write_all(const char *data, size_t length)
{
    while (length != 0) {
        ssize_t count = write(STDOUT_FILENO, data, length);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0)
            return -1;
        data += count;
        length -= (size_t)count;
    }
    return 0;
}

static int draw_frame(unsigned int tick)
{
    char screen[HEIGHT][WIDTH];
    char output[3 + HEIGHT * (WIDTH + 2)];
    const char title[] = "N2L AQUARIUM | 1 FRAME / SECOND | FRAME ";
    /* Three decimal digits per byte cover every unsigned int value. */
    char digits[3 * sizeof tick];
    char *end = digits + sizeof digits, *first = end;
    unsigned int value = tick;
    const char footer[] = "FPGA Linux is drawing this.  Ctrl+C stops the aquarium.";
    size_t used = 0;
    unsigned int phase = tick % 120;
    unsigned int x = 3 + (phase <= 60 ? phase : 120 - phase);

    memset(screen, ' ', sizeof screen);
    for (int row = 0; row < HEIGHT; ++row) {
        screen[row][0] = '|';
        screen[row][WIDTH - 1] = '|';
    }
    memset(screen[0], '-', WIDTH);
    memset(screen[HEIGHT - 1], '-', WIDTH);
    screen[0][0] = screen[0][WIDTH - 1] = '+';
    screen[HEIGHT - 1][0] = screen[HEIGHT - 1][WIDTH - 1] = '+';
    do {
        *--first = (char)('0' + value % 10);
        value /= 10;
    } while (value);
    memcpy(&screen[2][3], title, sizeof title - 1);
    memcpy(&screen[2][3 + sizeof title - 1], first, (size_t)(end - first));
    for (unsigned int bubble = 0; bubble < 3; ++bubble)
        screen[17 - ((tick + bubble * 4) % 12)][15 + bubble * 22] = 'o';
    memcpy(&screen[9][x], phase < 60 ? "><(((o>" : "<o)))><", 7);
    memcpy(&screen[14][66 - x], phase < 60 ? "<o)))><" : "><(((o>", 7);
    for (int plant = 8; plant < WIDTH - 8; plant += 19) {
        screen[18][plant] = '|';
        screen[19][plant - 1] = '\\';
        screen[19][plant] = '|';
        screen[19][plant + 1] = '/';
    }
    memcpy(&screen[21][3], footer, sizeof footer - 1);
    memcpy(output, "\033[H", 3);
    used = 3;
    for (int row = 0; row < HEIGHT; ++row) {
        memcpy(output + used, screen[row], WIDTH);
        used += WIDTH;
        if (row != HEIGHT - 1) {
            output[used++] = '\r';
            output[used++] = '\n';
        }
    }
    return write_all(output, used);
}

int main(int argc, char **argv)
{
    unsigned int limit = 0;
    struct sigaction action = {0};
    if (argc > 2)
        goto usage;
    if (argc == 2) {
        const char *digit = argv[1];
        if (*digit == '\0')
            goto usage;
        for (; *digit != '\0'; ++digit) {
            if (*digit < '0' || *digit > '9' || limit > 100000)
                goto usage;
            limit = limit * 10 + (unsigned int)(*digit - '0');
            if (limit > 1000000)
                goto usage;
        }
        if (limit == 0)
            goto usage;
    }
    action.sa_handler = stop_animation;
    if (sigemptyset(&action.sa_mask) != 0 ||
        sigaction(SIGINT, &action, NULL) != 0 ||
        sigaction(SIGTERM, &action, NULL) != 0)
        return 1;
    if (write_all("\033[2J\033[H", 7) != 0)
        return 1;
    for (unsigned int tick = 0; !stopped; ++tick) {
        struct timespec remaining = {1, 0};
        if (draw_frame(tick) != 0)
            return 1;
        if (limit != 0 && tick + 1 >= limit)
            break;
        while (!stopped && nanosleep(&remaining, &remaining) != 0) {
            if (errno != EINTR)
                return 1;
        }
    }
    return write_all("\033[25;1HAquarium stopped.\r\n", 26) == 0 ? 0 : 1;
usage:
    (void)fputs("Usage: ", stderr);
    (void)fputs(argv[0], stderr);
    (void)fputs(" [frames: 1..1000000]\n", stderr);
    return 2;
}
