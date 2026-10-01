/* Falling-glyph "rain" for the nand2linux 80x30 VGA console (issue #109).
 *
 * Original implementation for this repository (no third-party rain code):
 * every column owns at most one drop with a head row, a trail length and a
 * speed (frames per step); the head is drawn bright and the trail fades by
 * character choice only (no colour or attribute escapes), cells behind the
 * trail are blank. Glyphs and spawn decisions come from a seeded xorshift32
 * generator, so a given seed produces the same frames everywhere.
 *
 * Usage: matrix [frames] [period_ms] [seed]   (defaults 300, 33 ms, seed 1)
 */
/* --- shared 80x30 frame contract (kept inline: the TUI Build tab compiles
 * exactly one snapshot source file, so no sibling header may be included;
 * this block is identical in donut.c and matrix.c) ---
 * Target terminal: the guest Linux VT on the VGA text console (TERM=linux,
 * fixed 80x30; the host TUI only samples the 2400-cell text memory). Exactly
 * four ECMA-48 sequences are used: ESC[?25l and ESC[2J once at start, ESC[H
 * before every frame, ESC[?25h once at exit. A frame is thirty rows of exactly
 * DEMO_COLS printable ASCII bytes separated by newlines; the last row carries
 * no newline so the console never scrolls. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define DEMO_COLS 80
#define DEMO_ROWS 30
#define DEMO_DEFAULT_FRAMES 300
#define DEMO_DEFAULT_PERIOD_MS 33

static const char DEMO_ESC_BEGIN[] = "\x1b[?25l\x1b[2J";
static const char DEMO_ESC_HOME[] = "\x1b[H";
static const char DEMO_ESC_END[] = "\x1b[?25h\n";

/* Operand limits are explicit 32-bit unsigned values: the parser must behave
 * identically on the 64-bit host and on the RV32 ILP32 target (32-bit long). */
#define DEMO_MAX_FRAMES UINT32_C(1000000)
#define DEMO_MAX_PERIOD_MS UINT32_C(10000)    /* ten seconds per frame at most */
#define DEMO_MAX_SEED UINT32_C(4294967295)
_Static_assert(sizeof(uint32_t) == 4, "uint32_t must be exactly 32 bits");

/* One unsigned decimal operand: digits only (no sign, blank or prefix), at
 * most ten digits, within [0, limit]. Returns 0 and stores the value, or -1.
 * The bound is checked before each multiply-add, so the accumulator never
 * wraps for any digit count (e.g. "4294967296" is rejected, not read as 0). */
static int demo_number(const char *text, uint32_t limit, uint32_t *out)
{
    uint32_t value = 0;
    size_t length = strlen(text);
    if (length == 0 || length > 10)
        return -1;
    for (size_t i = 0; i < length; i++) {
        if (text[i] < '0' || text[i] > '9')
            return -1;
        uint32_t digit = (uint32_t)(text[i] - '0');
        if (digit > limit || value > (limit - digit) / 10)
            return -1;
        value = value * 10 + digit;
    }
    *out = value;
    return 0;
}

/* Parse "frames [period_ms [seed]]" with at most `max_args` operands (donut
 * takes two, matrix three); any extra, empty, signed, blank-padded or
 * out-of-range operand prints the usage line and returns 2. */
static int demo_parse_args(int argc, char **argv, int max_args, long *frames, long *period_ms,
                           uint32_t *seed)
{
    static const uint32_t limits[3] = {DEMO_MAX_FRAMES, DEMO_MAX_PERIOD_MS, DEMO_MAX_SEED};
    uint32_t values[3] = {DEMO_DEFAULT_FRAMES, DEMO_DEFAULT_PERIOD_MS, 1};
    int bad = argc - 1 > max_args;
    for (int i = 1; !bad && i < argc; i++)
        bad = demo_number(argv[i], limits[i - 1], &values[i - 1]) != 0;
    if (bad) {
        fputs("usage: ", stderr);
        fputs(argv[0], stderr);
        fputs(max_args == 3 ? " [frames] [period_ms] [seed]\n" : " [frames] [period_ms]\n", stderr);
        return 2;
    }
    *frames = (long)values[0];        /* <= 1000000: fits a 32-bit long */
    *period_ms = (long)values[1];     /* <= 10000 */
    if (seed != NULL)
        *seed = values[2];
    return 0;
}

/* Fixed pacing: sleep the remainder of the frame period; an interrupted or
 * unavailable sleep falls back to returning at once (the demo still ends after
 * its frame count, which is the runtime bound). */
static void demo_pace(long period_ms)
{
    if (period_ms <= 0)
        return;
    struct timespec request = {period_ms / 1000, (period_ms % 1000) * 1000000L};
    while (nanosleep(&request, &request) != 0 && errno == EINTR) {
        /* resume the remainder */
    }
}

/* Emit one frame from a DEMO_ROWS x DEMO_COLS cell buffer. */
static int demo_emit(const char cells[DEMO_ROWS][DEMO_COLS])
{
    if (fputs(DEMO_ESC_HOME, stdout) == EOF)
        return -1;
    for (int row = 0; row < DEMO_ROWS; row++) {
        if (fwrite(cells[row], 1, DEMO_COLS, stdout) != DEMO_COLS)
            return -1;
        if (row + 1 < DEMO_ROWS && fputc('\n', stdout) == EOF)
            return -1;
    }
    return fflush(stdout) == 0 ? 0 : -1;
}
/* --- end of the shared frame contract --- */

static uint32_t rng_state;

static uint32_t rng_next(void)
{
    uint32_t x = rng_state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return rng_state;
}

struct drop {
    int active;
    int head;          /* row of the head; may run past the last row while the trail drains */
    int length;        /* trail cells behind the head */
    int speed;         /* frames per row step */
    int wait;          /* frames until the next step */
};

static const char GLYPHS[] = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ#$%&*+=<>?";
static const char FADE[] = "@#%&*+=-:.";          /* head first, then the fading trail */

int main(int argc, char **argv)
{
    static char cells[DEMO_ROWS][DEMO_COLS];
    static char glyph[DEMO_ROWS][DEMO_COLS];       /* the glyph each cell shows while lit */
    static struct drop drops[DEMO_COLS];
    long frames, period_ms;
    uint32_t seed;
    int status = demo_parse_args(argc, argv, 3, &frames, &period_ms, &seed);
    if (status != 0)
        return status;
    rng_state = (seed == 0) ? UINT32_C(0x9e3779b9) : seed;
    for (int row = 0; row < DEMO_ROWS; row++)
        for (int col = 0; col < DEMO_COLS; col++)
            glyph[row][col] = GLYPHS[rng_next() % (sizeof(GLYPHS) - 1)];
    if (fputs(DEMO_ESC_BEGIN, stdout) == EOF)
        return 1;
    for (long frame = 0; frame < frames; frame++) {
        for (int col = 0; col < DEMO_COLS; col++) {
            struct drop *d = &drops[col];
            if (!d->active) {
                if (rng_next() % 40 == 0) {           /* spawn a new drop at the top */
                    d->active = 1;
                    d->head = 0;
                    d->length = 4 + (int)(rng_next() % 12);
                    d->speed = 1 + (int)(rng_next() % 3);
                    d->wait = d->speed;
                }
                continue;
            }
            if (--d->wait > 0)
                continue;
            d->wait = d->speed;
            d->head++;
            if (d->head - d->length >= DEMO_ROWS)      /* the whole trail has left the screen */
                d->active = 0;
            else if (d->head < DEMO_ROWS && rng_next() % 4 == 0)
                glyph[d->head][col] = GLYPHS[rng_next() % (sizeof(GLYPHS) - 1)];   /* flicker the new head */
        }
        for (int row = 0; row < DEMO_ROWS; row++) {
            for (int col = 0; col < DEMO_COLS; col++) {
                const struct drop *d = &drops[col];
                char c = ' ';
                if (d->active && row <= d->head && row > d->head - d->length) {
                    int behind = d->head - row;        /* 0 at the head */
                    int fade = behind * (int)(sizeof(FADE) - 1) / d->length;
                    c = behind == 0 ? FADE[0] : (behind < 3 ? glyph[row][col] : FADE[fade]);
                }
                cells[row][col] = c;
            }
        }
        if (demo_emit(cells) != 0)
            return 1;
        demo_pace(period_ms);
    }
    return fputs(DEMO_ESC_END, stdout) == EOF || fflush(stdout) != 0;
}
