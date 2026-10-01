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

#define WIDTH 30
#define HEIGHT 16
#define CELLS (WIDTH * HEIGHT)
struct point { int x, y; };
static struct point body[CELLS], food;
static int length, dx, dy, pending_dx, pending_dy, score, game_over;

static void place_food(void)
{
    /* Choose among free cells, without an unbounded rejection loop. */
    unsigned int free_index = next_random() % (unsigned int)(CELLS - length);
    for (int y = 0; y < HEIGHT; ++y) {
        for (int x = 0; x < WIDTH; ++x) {
            int occupied = 0;
            for (int i = 0; i < length; ++i)
                occupied |= body[i].x == x && body[i].y == y;
            if (!occupied && free_index-- == 0) {
                food = (struct point){x, y};
                return;
            }
        }
    }
}

static void game_start(void)
{
    length = 3;
    score = game_over = 0;
    dx = pending_dx = 1;
    dy = pending_dy = 0;
    for (int i = 0; i < length; ++i)
        body[i] = (struct point){WIDTH / 2 - i, HEIGHT / 2};
    place_food();
}

static void game_step(void)
{
    struct point head = {body[0].x + pending_dx, body[0].y + pending_dy};
    int eating = head.x == food.x && head.y == food.y;
    dx = pending_dx;
    dy = pending_dy;
    if (head.x < 0 || head.x >= WIDTH || head.y < 0 || head.y >= HEIGHT) {
        game_over = 1;
        return;
    }
    /* The old tail vacates its cell unless this move eats. */
    for (int i = 0; i < length - !eating; ++i) {
        if (body[i].x == head.x && body[i].y == head.y) {
            game_over = 1;
            return;
        }
    }
    if (eating) {
        ++length;
        ++score;
    }
    for (int i = length - 1; i > 0; --i)
        body[i] = body[i - 1];
    body[0] = head;
    if (length == CELLS)
        game_over = 1;
    else if (eating)
        place_food();
}

static void game_key(unsigned char key)
{
    int x = 0, y = 0;
    if (key == 'a' || key == 'A') x = -1;
    if (key == 'd' || key == 'D') x = 1;
    if (key == 'w' || key == 'W') y = -1;
    if (key == 's' || key == 'S') y = 1;
    /* Compare to the last actual move, even if several keys arrive per tick. */
    if ((x || y) && (x != -dx || y != -dy)) {
        pending_dx = x;
        pending_dy = y;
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
    char board[HEIGHT][WIDTH];
    memset(board, ' ', sizeof board);
    board[food.y][food.x] = '*';
    for (int i = length - 1; i >= 0; --i)
        board[body[i].y][body[i].x] = i ? 'o' : '@';
    fputs("\033[HSNAKE  score=", stdout);
    print_number((uint32_t)score);
    fputs(" frame=", stdout);
    print_number(frame);
    fputs("                  \r\n", stdout);
    puts("WASD turn | q quit | Ctrl+C quits\r");
    puts("+------------------------------+\r");
    for (int y = 0; y < HEIGHT; ++y) {
        fputc('|', stdout);
        (void)fwrite(board[y], 1, WIDTH, stdout);
        fputs("|\r\n", stdout);
    }
    puts("+------------------------------+\r");
    const char *footer = game_over ? (length == CELLS ? "YOU WIN!" : "GAME OVER") : "Eat *; avoid walls and your tail.";
    fputs(footer, stdout);
    for (size_t i = strlen(footer); i < 48; ++i)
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
