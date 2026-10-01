/* Spinning ASCII torus for the nand2linux 80x30 VGA console (issue #109).
 *
 * The rendering approach follows the widely published ASCII-torus technique
 * (a parametric torus rotated about two axes, perspective projection with a
 * per-cell 1/depth buffer, luminance from the surface normal against a fixed
 * light, a character ramp). The constants, ramp, fixed-point arithmetic and
 * code here are this repository's own; no code was copied and no third-party
 * license applies. Single self-contained file. All arithmetic is Q12 fixed
 * point from a 65-entry quarter-wave sine table, so no libm is needed and the
 * torus geometry is bit-identical on every host and on the RV32IMA/ILP32
 * musl target. The HUD reports measured, host-dependent performance.
 *
 * Usage: donut [frames] [period_ms]   (defaults 300 frames, 33 ms; exit 0)
 */
/* --- shared 80x30 frame contract (kept inline: the TUI Build tab compiles
 * exactly one snapshot source file, so no sibling header may be included;
 * framing and operand behavior are shared with matrix.c) ---
 * Target terminal: the guest Linux VT on the VGA text console (TERM=linux,
 * fixed 80x30; the host TUI only samples the 2400-cell text memory). Exactly
 * four ECMA-48 sequences are used: ESC[?25l and ESC[2J once at start, ESC[H
 * before every frame, ESC[?25h once at exit. A frame is thirty rows of exactly
 * DEMO_COLS printable ASCII bytes separated by newlines; the last row carries
 * no newline so the console never scrolls. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdint.h>
#include <setjmp.h>
#include <signal.h>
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

/* Fixed delay: sleep period_ms after each emitted frame; an interrupted or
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

#define Q 12
#define ONE (1 << Q)
#define STEPS 256                      /* angle units per turn */

static const int SIN_QUARTER[65] = {
    0, 101, 201, 301, 401, 501, 601, 700, 799, 897, 995, 1092, 1189, 1285, 1380, 1474,
    1567, 1660, 1751, 1842, 1931, 2019, 2106, 2191, 2276, 2359, 2440, 2520, 2598, 2675, 2751, 2824,
    2896, 2967, 3035, 3102, 3166, 3229, 3290, 3349, 3406, 3461, 3513, 3564, 3612, 3659, 3703, 3745,
    3784, 3822, 3857, 3889, 3920, 3948, 3973, 3996, 4017, 4036, 4052, 4065, 4076, 4085, 4091, 4095, 4096};

static int fsin(int angle)
{
    angle &= STEPS - 1;
    if (angle < 64) return SIN_QUARTER[angle];
    if (angle < 128) return SIN_QUARTER[128 - angle];
    if (angle < 192) return -SIN_QUARTER[angle - 128];
    return -SIN_QUARTER[256 - angle];
}

static int fcos(int angle) { return fsin(angle + 64); }

_Static_assert(sizeof(int) == 4, "renderer requires 32-bit int");
_Static_assert((-1 >> 1) == -1, "renderer requires arithmetic signed right shift");

static int fmul(int a, int b) { return (a * b) >> Q; }

/* Geometry in Q12 (ONE = 1.0): a tube of radius 0.9 around a ring of radius
 * 2.4, viewed from distance 6.5, projected with 26 columns per unit and half
 * that many rows (2:1 cell aspect); light L = (1, 2, -2)/3 (unit length).
 * Conservative integer bounds (no exact sine-table identities assumed):
 * |sin|,|cos| <= 4096; multiplying by either in Q12 cannot enlarge magnitude.
 * |x0|,|z0| <= 13516; |y0| <= 3686; |y1|,|z1| <= 17202;
 * |x2|,|y2| <= 30718. Thus depth >= 26624 - 17202 = 9422,
 * inv_depth <= 1780, SCALE_COLS * inv_depth <= 189562880,
 * and ((SCALE_COLS * inv_depth) >> Q) * |x2| <= 1421629040.
 * The row scale is half the column scale. Largest fmul input product is
 * 17202 * 4096 = 70459392. All fit signed 32 bits; positive reciprocal
 * numerator 1<<24 fits unsigned 32 bits. Normal components are bounded by
 * 1,2,3 Q12 units through successive rotations; luminance arithmetic also
 * stays far inside signed 32 bits.
 * Qualified arithmetic signed shifts preserve the original Q12 rounding. */
static void render(char cells[DEMO_ROWS][DEMO_COLS], int spin_x, int spin_z)
{
    static int inv_depth_buf[DEMO_ROWS][DEMO_COLS];
    static const char SHADE[] = " .'`^,:;~-+=<>xX*%#&@";   /* 21 levels, dark to bright */
    enum { LEVELS = sizeof(SHADE) - 1 };
    const int TUBE_R = (ONE * 9) / 10, RING_R = (ONE * 24) / 10, VIEW_DIST = (ONE * 65) / 10;
    const int SCALE_COLS = 26 * ONE, SCALE_ROWS = 13 * ONE;
    const int sx = fsin(spin_x), cx = fcos(spin_x), sz = fsin(spin_z), cz = fcos(spin_z);

    memset(cells, ' ', sizeof(char) * DEMO_ROWS * DEMO_COLS);
    memset(inv_depth_buf, 0, sizeof(inv_depth_buf));
    for (int u = 0; u < STEPS; u += 2) {                        /* around the tube */
        const int cu = fcos(u), su = fsin(u);
        const int ring_x = RING_R + fmul(TUBE_R, cu), ring_y = fmul(TUBE_R, su);
        for (int v = 0; v < STEPS; v++) {                       /* around the ring */
            const int cv = fcos(v), sv = fsin(v);
            /* sweep the tube circle around the y axis by v, then spin about x and z */
            const int x0 = fmul(ring_x, cv), z0 = fmul(ring_x, sv), y0 = ring_y;
            const int y1 = fmul(y0, cx) - fmul(z0, sx);
            const int z1 = fmul(y0, sx) + fmul(z0, cx);
            const int x2 = fmul(x0, cz) - fmul(y1, sz);
            const int y2 = fmul(x0, sz) + fmul(y1, cz);
            const int depth = VIEW_DIST + z1;
            if (depth <= 0) continue;
            const int inv_depth = (int)((UINT32_C(1) << 24) / (unsigned)depth);   /* 1/depth in Q12 */
            const int col = DEMO_COLS / 2 + ((SCALE_COLS * inv_depth >> Q) * x2 >> (2 * Q));
            const int row = DEMO_ROWS / 2 - ((SCALE_ROWS * inv_depth >> Q) * y2 >> (2 * Q));
            if (col < 0 || col >= DEMO_COLS || row < 0 || row >= DEMO_ROWS) continue;
            /* the surface normal is the tube circle direction (cu, su, 0) under the same rotations */
            const int nx0 = fmul(cu, cv), nz0 = fmul(cu, sv), ny0 = su;
            const int ny1 = fmul(ny0, cx) - fmul(nz0, sx);
            const int nz1 = fmul(ny0, sx) + fmul(nz0, cx);
            const int nx2 = fmul(nx0, cz) - fmul(ny1, sz);
            const int ny2 = fmul(nx0, sz) + fmul(ny1, cz);
            /* luminance = N . L with L = (1, 2, -2)/3, in [-1, 1] */
            const int lum = (nx2 + 2 * ny2 - 2 * nz1) / 3;
            if (inv_depth > inv_depth_buf[row][col]) {
                inv_depth_buf[row][col] = inv_depth;
                int level = ((lum + ONE) * (LEVELS - 1) + ONE) / (2 * ONE);   /* [-1, 1] -> 0..LEVELS-1 */
                if (level < 0) level = 0;
                if (level >= LEVELS) level = LEVELS - 1;
                cells[row][col] = SHADE[level];
            }
        }
    }
}

/* Counter CSRs count the whole hart, including kernel/other scheduled work.
 * Each RV32 counter uses high/low/high to reject a low-word rollover. The two
 * counters are sampled in sequence, not atomically as a pair. */
struct counters { uint64_t cycles, instructions; };

static int counters_raw(struct counters *sample)
{
#if defined(__riscv) && __riscv_xlen == 32
    uint32_t high, low, again;
    do {
        __asm__ volatile ("rdcycleh %0\nrdcycle %1\nrdcycleh %2"
                          : "=&r"(high), "=&r"(low), "=&r"(again) :: "memory");
    } while (high != again);
    sample->cycles = ((uint64_t)high << 32) | low;
    do {
        __asm__ volatile ("rdinstreth %0\nrdinstret %1\nrdinstreth %2"
                          : "=&r"(high), "=&r"(low), "=&r"(again) :: "memory");
    } while (high != again);
    sample->instructions = ((uint64_t)high << 32) | low;
    return 0;
#else
    (void)sample;
    return -1;
#endif
}

/* Single-threaded, temporary SIGILL guard on EVERY sample: unsupported CSRs
 * or revoked user access must not kill the demo. Restore the signal mask and
 * old disposition even after a trap. No counter-enable/privilege changes. */
static sigjmp_buf counter_jump;
static void counter_fault(int signal_number)
{
    (void)signal_number;
    siglongjmp(counter_jump, 1);
}

static int counters_read(struct counters *sample)
{
    struct sigaction action = {0}, previous;
    action.sa_handler = counter_fault;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGILL, &action, &previous) != 0)
        return -1;
    int result = -1;
    if (sigsetjmp(counter_jump, 1) == 0)
        result = counters_raw(sample);
    if (sigaction(SIGILL, &previous, NULL) != 0)
        return -1;
    return result;
}

static int clock_us(uint64_t *value)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return -1;
    *value = (uint64_t)now.tv_sec * UINT64_C(1000000) + (uint64_t)now.tv_nsec / 1000;
    return 0;
}

struct metrics {
    uint64_t wall, render, output, sleep, cycles, instructions;
    uint32_t completed;
    int timing_ok, counters_ok;
};

/* Bounded ASCII insertion and integer-only decimal formatting avoid pulling
 * printf's floating-point formatter into the static RV32 executable. */
struct hud_line { char *row; unsigned used; };
static void hud_text(struct hud_line *line, const char *text)
{
    while (*text && line->used < DEMO_COLS)
        line->row[line->used++] = *text++;
}
static void hud_number(struct hud_line *line, uint64_t value)
{
    char digits[21];
    unsigned pos = sizeof digits - 1;
    digits[pos] = '\0';
    do {
        digits[--pos] = (char)('0' + value % 10);
        value /= 10;
    } while (value);
    hud_text(line, digits + pos);
}
static void hud_ms(struct hud_line *line, uint64_t total, const struct metrics *m)
{
    if (!m->completed || !m->timing_ok) {
        hud_text(line, "N/A");
        return;
    }
    uint64_t tenths = total / m->completed / 100;
    if (tenths > UINT64_C(99999999)) {
        hud_text(line, ">9999999.9");
        return;
    }
    hud_number(line, tenths / 10);
    hud_text(line, ".");
    hud_number(line, tenths % 10);
}
static void hud(char cells[DEMO_ROWS][DEMO_COLS], uint32_t frame, uint32_t frames,
                uint32_t period_ms, const struct metrics *m)
{
    const int rows[] = {0, 1, DEMO_ROWS - 2, DEMO_ROWS - 1};
    for (unsigned i = 0; i < sizeof rows / sizeof rows[0]; ++i)
        memset(cells[rows[i]], ' ', DEMO_COLS);
    struct hud_line line = {cells[0], 0};
    hud_text(&line, "Donut frame "); hud_number(&line, frame);
    hud_text(&line, "/"); hud_number(&line, frames);
    hud_text(&line, " | completed "); hud_number(&line, m->completed);
    line = (struct hud_line){cells[1], 0};
    hud_text(&line, "avg ms: wall "); hud_ms(&line, m->wall, m);
    hud_text(&line, " render "); hud_ms(&line, m->render, m);
    hud_text(&line, " output "); hud_ms(&line, m->output, m);
    line = (struct hud_line){cells[DEMO_ROWS - 2], 0};
    hud_text(&line, "sleep ms: requested "); hud_number(&line, period_ms);
    hud_text(&line, " avg "); hud_ms(&line, m->sleep, m);
    line = (struct hud_line){cells[DEMO_ROWS - 1], 0};
    hud_text(&line, "HW-wide render IPC: ");
    if (!m->completed || !m->counters_ok || !m->cycles) {
        hud_text(&line, "N/A");
    } else {
        hud_number(&line, m->instructions / m->cycles);
        hud_text(&line, ".");
        uint64_t remainder = m->instructions % m->cycles;
        for (int place = 0; place < 2; ++place) {
            /* Decimal long division without overflowing remainder * 10. */
            uint64_t next = 0;
            unsigned digit = 0;
            for (int i = 0; i < 10; ++i) {
                if (next >= m->cycles - remainder) {
                    next -= m->cycles - remainder;
                    ++digit;
                } else {
                    next += remainder;
                }
            }
            hud_number(&line, digit);
            remainder = next;
        }
    }
    hud_text(&line, " (includes kernel; N/A if denied)");
}

int main(int argc, char **argv)
{
    static char cells[DEMO_ROWS][DEMO_COLS];
    long frames, period_ms;
    int status = demo_parse_args(argc, argv, 2, &frames, &period_ms, NULL);
    if (status != 0)
        return status;
    if (fputs(DEMO_ESC_BEGIN, stdout) == EOF)
        return 1;
    struct metrics m = {.timing_ok = 1, .counters_ok = 1};
    for (long frame = 0; frame < frames; frame++) {
        uint64_t begin = 0, render_begin = 0, render_end = 0, output_begin = 0, output_end = 0, end = 0;
        struct counters before = {0}, after = {0};
        if (clock_us(&begin) != 0) m.timing_ok = 0;
        if (m.counters_ok && counters_read(&before) != 0) m.counters_ok = 0;
        if (clock_us(&render_begin) != 0) m.timing_ok = 0;
        render(cells, (int)(frame * 3), (int)(frame * 5));
        if (clock_us(&render_end) != 0) m.timing_ok = 0;
        if (m.counters_ok && counters_read(&after) != 0) m.counters_ok = 0;
        hud(cells, (uint32_t)frame + 1, (uint32_t)frames, (uint32_t)period_ms, &m);
        if (clock_us(&output_begin) != 0) m.timing_ok = 0;
        if (demo_emit(cells) != 0)
            return 1;
        if (clock_us(&output_end) != 0) m.timing_ok = 0;
        demo_pace(period_ms);
        if (clock_us(&end) != 0) m.timing_ok = 0;
        if (m.timing_ok) {
            m.wall += end - begin;
            m.render += render_end - render_begin;
            m.output += output_end - output_begin;
            m.sleep += end - output_end;
        }
        if (m.counters_ok) {
            m.cycles += after.cycles - before.cycles;
            m.instructions += after.instructions - before.instructions;
        }
        ++m.completed;
    }
    return fputs(DEMO_ESC_END, stdout) == EOF || fflush(stdout) != 0;
}
