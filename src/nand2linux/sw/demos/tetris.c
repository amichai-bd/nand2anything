/* Original repository implementation. See README.md and ../PROVENANCE.md.
 * Standalone C snapshot: terminal helpers are intentionally local to each game. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stopped;
static struct termios saved_terminal;
static int terminal_changed;
static uint32_t random_state;

static void stop_game(int signal_number)
{
    (void)signal_number;
    stopped = 1;
}

static uint32_t next_random(void)
{
    random_state ^= random_state << 13;
    random_state ^= random_state >> 17;
    random_state ^= random_state << 5;
    return random_state;
}

static int number(const char *s, uint32_t max, uint32_t *out)
{
    uint32_t value = 0;
    if (!*s)
        return -1;
    for (; *s; ++s) {
        if (*s < '0' || *s > '9')
            return -1;
        uint32_t digit = (uint32_t)(*s - '0');
        if (value > (max - digit) / 10)
            return -1;
        value = value * 10 + digit;
    }
    *out = value;
    return 0;
}

static int terminal_start(void)
{
    struct sigaction action = {0};
    action.sa_handler = stop_game;
    if (sigemptyset(&action.sa_mask) != 0 ||
        sigaction(SIGINT, &action, NULL) != 0 ||
        sigaction(SIGTERM, &action, NULL) != 0 ||
        sigaction(SIGHUP, &action, NULL) != 0 ||
        sigaction(SIGPIPE, &action, NULL) != 0)
        return -1;
    if (isatty(STDIN_FILENO)) {
        struct termios mode;
        if (tcgetattr(STDIN_FILENO, &saved_terminal) != 0)
            return -1;
        mode = saved_terminal;
        mode.c_lflag &= (tcflag_t)~(ICANON | ECHO | ECHONL);
        mode.c_lflag |= ISIG;
        mode.c_cc[VMIN] = 1;
        mode.c_cc[VTIME] = 0;
        if (tcsetattr(STDIN_FILENO, TCSANOW, &mode) != 0)
            return -1;
        terminal_changed = 1;
    }
    return fputs("\033[?25l\033[2J", stdout) == EOF ? -1 : 0;
}

static int terminal_finish(int status)
{
    if (terminal_changed && tcsetattr(STDIN_FILENO, TCSANOW, &saved_terminal) != 0)
        status = 1;
    if (fputs("\033[?25h\r\n", stdout) == EOF || fflush(stdout) != 0)
        status = 1;
    return status;
}

static int64_t now_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return -1;
    return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/* One byte per wakeup keeps queued input from starving the automatic tick.
 * EOF disables stdin; poll then sleeps on the timer alone. */
static int wait_key(int milliseconds, int *input_open, unsigned char *key)
{
    struct pollfd fd = {STDIN_FILENO, POLLIN, 0};
    int ready = poll(&fd, *input_open ? 1 : 0, milliseconds);
    if (ready < 0)
        return errno == EINTR ? 0 : -1;
    if (!ready)
        return 0;
    if (fd.revents & POLLNVAL)
        return -1;
    if (fd.revents & (POLLIN | POLLHUP | POLLERR)) {
        ssize_t count = read(STDIN_FILENO, key, 1);
        if (count < 0)
            return errno == EINTR ? 0 : -1;
        if (count == 1)
            return 1;
        *input_open = 0;
    }
    return 0;
}

#define WIDTH 10
#define HEIGHT 16
static unsigned char board[HEIGHT][WIDTH];
/* Four cells in each 4x4 mask: I, O, T, S, Z, J, L. */
static const uint16_t shapes[7] = {0x00f0, 0x0066, 0x0072, 0x0036, 0x0063, 0x0071, 0x0074};
static int kind, rotation, piece_x, piece_y, lines, game_over;

static int cell(int x, int y, int turn)
{
    if (kind == 1)
        turn = 0;
    for (int i = 0; i < turn; ++i) {
        int old_x = x;
        x = y;
        y = 3 - old_x;
    }
    return (shapes[kind] >> (y * 4 + x)) & 1;
}

static int fits(int x, int y, int turn)
{
    for (int row = 0; row < 4; ++row) {
        for (int col = 0; col < 4; ++col) {
            if (!cell(col, row, turn))
                continue;
            int bx = x + col, by = y + row;
            if (bx < 0 || bx >= WIDTH || by < 0 || by >= HEIGHT || board[by][bx])
                return 0;
        }
    }
    return 1;
}

static void spawn_piece(void)
{
    kind = (int)(next_random() % 7);
    rotation = 0;
    piece_x = 3;
    piece_y = 0;
    if (!fits(piece_x, piece_y, rotation))
        game_over = 1;
}

static void clear_lines(void)
{
    for (int y = HEIGHT - 1; y >= 0; --y) {
        int full = 1;
        for (int x = 0; x < WIDTH; ++x)
            full &= board[y][x] != 0;
        if (!full)
            continue;
        for (int row = y; row > 0; --row)
            memcpy(board[row], board[row - 1], WIDTH);
        memset(board[0], 0, WIDTH);
        ++lines;
        ++y; /* Recheck the shifted row for consecutive completed lines. */
    }
}

static void game_start(void)
{
    memset(board, 0, sizeof board);
    lines = game_over = 0;
    spawn_piece();
}

static void game_step(void)
{
    if (fits(piece_x, piece_y + 1, rotation)) {
        ++piece_y;
        return;
    }
    for (int y = 0; y < 4; ++y)
        for (int x = 0; x < 4; ++x)
            if (cell(x, y, rotation))
                board[piece_y + y][piece_x + x] = 1;
    clear_lines();
    spawn_piece();
}

static void game_key(unsigned char key)
{
    int shift = (key == 'd' || key == 'D') - (key == 'a' || key == 'A');
    if (shift && fits(piece_x + shift, piece_y, rotation))
        piece_x += shift;
    if ((key == 'w' || key == 'W') && fits(piece_x, piece_y, (rotation + 1) % 4))
        rotation = (rotation + 1) % 4;
    if (key == 's' || key == 'S')
        game_step();
    if (key == ' ') {
        while (fits(piece_x, piece_y + 1, rotation))
            ++piece_y;
        game_step();
    }
}

/* Ten digits cover uint32_t, including zero. Keep integer-only output from
 * pulling the general printf formatter into this standalone static binary. */
static void print_number(uint32_t value)
{
    char digits[10];
    char *end = digits + sizeof digits, *first = end;
    do {
        *--first = (char)('0' + value % 10);
        value /= 10;
    } while (value);
    (void)fwrite(first, 1, (size_t)(end - first), stdout);
}

static int game_draw(uint32_t frame)
{
    char screen[HEIGHT][WIDTH];
    for (int y = 0; y < HEIGHT; ++y)
        for (int x = 0; x < WIDTH; ++x)
            screen[y][x] = board[y][x] ? '#' : ' ';
    if (!game_over) {
        for (int y = 0; y < 4; ++y)
            for (int x = 0; x < 4; ++x)
                if (cell(x, y, rotation))
                    screen[piece_y + y][piece_x + x] = '@';
    }
    fputs("\033[HTETRIS  lines=", stdout);
    print_number((uint32_t)lines);
    fputs(" frame=", stdout);
    print_number(frame);
    fputs("                 \r\n", stdout);
    puts("A/D move W rotate S down Space drop | q quit | Ctrl+C\r");
    puts("+----------+\r");
    for (int y = 0; y < HEIGHT; ++y) {
        fputc('|', stdout);
        (void)fwrite(screen[y], 1, WIDTH, stdout);
        fputs("|\r\n", stdout);
    }
    puts("+----------+\r");
    const char *footer = game_over ? "GAME OVER" : "Fill a row to clear it; rotation needs free space.";
    fputs(footer, stdout);
    for (size_t i = strlen(footer); i < 56; ++i)
        fputc(' ', stdout);
    return fflush(stdout) != 0 || ferror(stdout) ? -1 : 0;
}

int main(int argc, char **argv)
{
    uint32_t frames = 300, period = 1000, seed = 1, frame = 1;
    int status = 0, input_open = 1;
    if (argc > 4 || (argc > 1 && (number(argv[1], 1000000, &frames) || !frames)) ||
        (argc > 2 && (number(argv[2], 10000, &period) || !period)) ||
        (argc > 3 && number(argv[3], UINT32_MAX, &seed))) {
        fputs("Usage: ", stderr);
        fputs(argv[0], stderr);
        fputs(" [frames:1..1000000] [period_ms:1..10000] [seed:0..4294967295]\n", stderr);
        return 2;
    }
    random_state = seed ? seed : 1;
    game_start();
    if (terminal_start() != 0)
        return terminal_finish(1);
    int64_t deadline = now_ms();
    if (deadline < 0 || game_draw(frame) != 0)
        return terminal_finish(1);
    deadline += period;
    while (!stopped && !game_over && frame < frames) {
        int64_t now = now_ms();
        if (now < 0) {
            status = 1;
            break;
        }
        if (now >= deadline) {
            game_step();
            ++frame;
            /* No burst of catch-up moves after a slow terminal write. */
            deadline = now + period;
        } else {
            unsigned char key = 0;
            int got = wait_key((int)(deadline - now), &input_open, &key);
            if (got < 0) {
                status = 1;
                break;
            }
            if (!got || stopped)
                continue;
            if (key == 'q' || key == 'Q' || key == 3)
                break;
            game_key(key);
        }
        if (game_draw(frame) != 0) {
            status = 1;
            break;
        }
    }
    return terminal_finish(status);
}
