/* Spinning ASCII torus for the nand2linux 80x30 VGA console.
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
#define _GNU_SOURCE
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

/* BEGIN embedded src/nand2linux/sw/pmon/perf.h; verbatim for single-file Build. */
/* SPDX-License-Identifier: MIT
 * nand2linux counting-only perf API. Single-threaded, exclusive campaign.
 * May be embedded verbatim in a single-file demo; no machine CSR access.
 */
#ifndef N2L_PERF_H
#define N2L_PERF_H
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <linux/perf_event.h>

#define N2L_PERF_MAX 6
struct n2l_perf {
    int fd[N2L_PERF_MAX], count, active, health_fd;
    uint64_t id[N2L_PERF_MAX], enabled, running;
};
struct n2l_perf_sample {
    uint64_t value[N2L_PERF_MAX], enabled, running;
    int complete;
};

/* Patched-driver capability AND sticky SBI failure status. Read outside ROI.
 * Missing node rejects an unqualified/stock kernel; a driver fault returns EIO.
 */
static int n2l_perf_health(struct n2l_perf *p)
{
    char value[3];
    ssize_t n;
    do { n = pread(p->health_fd, value, sizeof(value), 0); } while (n < 0 && errno == EINTR);
    if (n < 0) return -1;
    if (n != 2 || value[0] != '1' || value[1] != '\n') {
        errno = EOPNOTSUPP; return -1;
    }
    return 0;
}

static int n2l_perf_close(struct n2l_perf *p)
{
    int error = 0;
    for (int i = p->count - 1; i >= 0; --i) {
        if (close(p->fd[i]) != 0 && !error) error = errno;
        p->fd[i] = -1;
    }
    if (p->health_fd >= 0 && close(p->health_fd) != 0 && !error) error = errno;
    p->health_fd = -1;
    p->count = p->active = 0;
    if (error) { errno = error; return -1; }
    return 0;
}

/* cpu_scope=0: calling task, 1: CPU0. Raw IDs1..35, at most4.
 * cycles/instructions consume fixed counters0/2; raw uses counters3..6.
 * Run only against the qualified coherent-group kernel/firmware campaign.
 */
static int n2l_perf_open(struct n2l_perf *p, int cpu_scope,
                         const uint32_t *raw, unsigned nr_raw)
{
    memset(p, 0, sizeof(*p));
    p->health_fd = -1;
    for (int i = 0; i < N2L_PERF_MAX; ++i) p->fd[i] = -1;
    if ((cpu_scope != 0 && cpu_scope != 1) || nr_raw > 4 || (nr_raw && !raw)) {
        errno = EINVAL; return -1;
    }
    for (unsigned i = 0; i < nr_raw; ++i) {
        if (raw[i] < 1 || raw[i] > 35) { errno = EINVAL; return -1; }
        for (unsigned j = 0; j < i; ++j)
            if (raw[i] == raw[j]) { errno = EINVAL; return -1; }
    }
    p->health_fd = open("/sys/bus/event_source/devices/cpu/n2l_coherent", O_RDONLY | O_CLOEXEC);
    if (p->health_fd < 0 || n2l_perf_health(p) != 0) goto fail;
    for (unsigned i = 0; i < 2 + nr_raw; ++i) {
        struct perf_event_attr a;
        memset(&a, 0, sizeof(a));
        a.size = sizeof(a);
        a.type = i < 2 ? PERF_TYPE_HARDWARE : PERF_TYPE_RAW;
        a.config = i < 2 ? (i ? PERF_COUNT_HW_INSTRUCTIONS : PERF_COUNT_HW_CPU_CYCLES)
                         : raw[i - 2];
        a.disabled = i == 0;
        a.pinned = i == 0;
        a.exclusive = i == 0;
        a.read_format = PERF_FORMAT_GROUP | PERF_FORMAT_ID |
                        PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
        /* All exclude, inherit, freq and sample fields deliberately zero. */
        int fd = (int)syscall(SYS_perf_event_open, &a, cpu_scope ? -1 : 0,
                             cpu_scope ? 0 : -1, i ? p->fd[0] : -1,
                             PERF_FLAG_FD_CLOEXEC);
        if (fd < 0) goto fail;
        p->fd[p->count++] = fd;
        if (ioctl(fd, PERF_EVENT_IOC_ID, &p->id[i]) != 0) goto fail;
    }
    return 0;
fail: {
        int error = errno;
        (void)n2l_perf_close(p);
        errno = error;
        return -1;
    }
}

static int n2l_perf_start(struct n2l_perf *p)
{
    if (p->count < 2 || p->active) { errno = EINVAL; return -1; }
    if (n2l_perf_health(p) != 0) return -1;
    if (ioctl(p->fd[0], PERF_EVENT_IOC_RESET, PERF_IOC_FLAG_GROUP) != 0) return -1;
    if (ioctl(p->fd[0], PERF_EVENT_IOC_ENABLE, PERF_IOC_FLAG_GROUP) != 0) return -1;
    p->active = 1;
    return 0;
}

/* Returns0 for well-formed data; complete=0 means unavailable as an unscaled
 * sample. Retain values/times, do not scale. Returns-1 for operation/protocol
 * error with errno. Close the group after any -1, never fallback to raw CSRs.
 * Perf times accumulate across RESET; return interval deltas. Task context
 * clock excludes offCPU time, so ordinary descheduling does not itself lower
 * running/enabled. These are perf accounting times, not exact CSR gate time.
 */
static int n2l_perf_stop(struct n2l_perf *p, struct n2l_perf_sample *sample)
{
    uint64_t data[3 + 2 * N2L_PERF_MAX];
    unsigned seen = 0;
    memset(sample, 0, sizeof(*sample));
    if (p->count < 2 || !p->active) { errno = EINVAL; return -1; }
    if (ioctl(p->fd[0], PERF_EVENT_IOC_DISABLE, PERF_IOC_FLAG_GROUP) != 0) return -1;
    p->active = 0;
    size_t bytes = (3 + 2 * (size_t)p->count) * sizeof(uint64_t);
    ssize_t n;
    do { n = read(p->fd[0], data, bytes); } while (n < 0 && errno == EINTR);
    if (n < 0) return -1;
    if (n2l_perf_health(p) != 0) return -1;
    if (n == 0) { errno = ENODATA; return -1; }
    if ((size_t)n != bytes || data[0] != (uint64_t)p->count ||
        data[1] < p->enabled || data[2] < p->running) { errno = EPROTO; return -1; }
    for (int i = 0; i < p->count; ++i) {
        int j;
        for (j = 0; j < p->count && data[4 + 2*i] != p->id[j]; ++j) {}
        if (j == p->count || (seen & (1u << j))) { errno = EPROTO; return -1; }
        seen |= 1u << j;
        sample->value[j] = data[3 + 2*i];
    }
    sample->enabled = data[1] - p->enabled;
    sample->running = data[2] - p->running;
    p->enabled = data[1]; p->running = data[2];
    if (sample->running > sample->enabled) { errno = EPROTO; return -1; }
    sample->complete = sample->running > 0 && sample->running == sample->enabled;
    return 0;
}
#endif
/* END embedded perf.h */

/* CPU0 scope preserves hart-wide attribution: all scheduled U/S work and
 * firmware during each enabled render interval. Linux owns counter access;
 * failure never retries raw CSRs or changes perf permissions. */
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
    hud_text(&line, " (CPU0 perf; U+S+M; N/A if denied)");
}

int main(int argc, char **argv)
{
    static char cells[DEMO_ROWS][DEMO_COLS];
    long frames, period_ms;
    int status = demo_parse_args(argc, argv, 2, &frames, &period_ms, NULL);
    if (status != 0)
        return status;
    struct n2l_perf perf;
    struct metrics m = {.timing_ok = 1, .counters_ok = 0};
    /* No counter setup for an empty stream. Open failure already closes every
     * descriptor. A later failure closes once and latches IPC unavailable. */
    if (frames > 0)
        m.counters_ok = n2l_perf_open(&perf, 1, NULL, 0) == 0;
    if (fputs(DEMO_ESC_BEGIN, stdout) == EOF) {
        if (m.counters_ok) (void)n2l_perf_close(&perf);
        return 1;
    }
    for (long frame = 0; frame < frames; frame++) {
        uint64_t begin = 0, render_begin = 0, render_end = 0, output_begin = 0, output_end = 0, end = 0;
        struct n2l_perf_sample sample = {0};
        if (clock_us(&begin) != 0) m.timing_ok = 0;
        if (m.counters_ok && n2l_perf_start(&perf) != 0) {
            (void)n2l_perf_close(&perf);
            m.counters_ok = 0;
        }
        if (clock_us(&render_begin) != 0) m.timing_ok = 0;
        render(cells, (int)(frame * 3), (int)(frame * 5));
        if (clock_us(&render_end) != 0) m.timing_ok = 0;
        if (m.counters_ok && (n2l_perf_stop(&perf, &sample) != 0 ||
                              !sample.complete || !sample.value[0])) {
            (void)n2l_perf_close(&perf);
            m.counters_ok = 0;
        }
        hud(cells, (uint32_t)frame + 1, (uint32_t)frames, (uint32_t)period_ms, &m);
        if (clock_us(&output_begin) != 0) m.timing_ok = 0;
        if (demo_emit(cells) != 0) {
            if (m.counters_ok) (void)n2l_perf_close(&perf);
            return 1;
        }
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
            m.cycles += sample.value[0];
            m.instructions += sample.value[1];
        }
        ++m.completed;
    }
    status = fputs(DEMO_ESC_END, stdout) == EOF || fflush(stdout) != 0;
    if (m.counters_ok && n2l_perf_close(&perf) != 0) status = 1;
    return status;
}
