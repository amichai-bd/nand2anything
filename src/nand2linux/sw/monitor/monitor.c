/* nand2linux bare-metal bring-up monitor (issue #171): the fast test loop.
 *
 * One static rv32ima image the boot ROM loads into the firmware window in
 * seconds. It prints `MONITOR 1 <digest>` on the 16550 console, runs the
 * check table below (one `<name> PASS|FAIL <detail>` line each), then
 * `SUMMARY pass=<n> fail=<n>` and `REPORT <sha256>` over every line so far,
 * and idles: VGA status line, UART echo, PS/2 key echo and host drops through
 * the shared window and mailbox (`DROP <name> <size> ok|bad`, `ACK <seq>`).
 * The same bytes run in Verilator (dv/platform/test_monitor.py) and on the
 * DE10-Lite. Every address comes from the generated memory map; the report
 * format, budgets and PASS/FAIL semantics are owned by
 * wiki/src/nand2linux/monitor/HAS.md. No dynamic allocation, no libc: the
 * only external code is the workbench SHA-256 (sw/workbench/sha256.c).
 *
 * Rules this image obeys: it never writes WARM_RESET.REQUEST, never touches
 * the loader reservations (bootrom, n2l_data, firmware outside itself,
 * kernel, dtb, payload_data), and every check is bounded by a loop count or
 * an mtime budget so a broken device produces a FAIL line, not a hang. */

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include <n2l/memory_map.h>
#include <n2l/uart16550.h>

#include "sha256.h"

#define MONITOR_VERSION      1u
#define MONITOR_BAUD         500000u

#define REG32(address) (*(volatile uint32_t *)(uintptr_t)(address))
#define REG8(address)  (*(volatile uint8_t *)(uintptr_t)(address))

/* Devices (word registers unless noted). */
#define CLINT_MTIME_LO   (N2L_CLINT_BASE + N2L_CLINT_MTIME_LO_OFFSET)
#define CLINT_MTIME_HI   (N2L_CLINT_BASE + N2L_CLINT_MTIME_HI_OFFSET)
#define CLINT_MTIMECMP_LO (N2L_CLINT_BASE + N2L_CLINT_MTIMECMP_LO_OFFSET)
#define CLINT_MTIMECMP_HI (N2L_CLINT_BASE + N2L_CLINT_MTIMECMP_HI_OFFSET)
#define PLIC_PRIORITY(source) (N2L_PLIC_BASE + N2L_PLIC_PRIORITY_BASE_OFFSET + 4u * (source))
#define PLIC_PENDING     (N2L_PLIC_BASE + N2L_PLIC_PENDING_OFFSET)
#define PLIC_ENABLE0     (N2L_PLIC_BASE + N2L_PLIC_ENABLE_BASE_OFFSET)
#define PLIC_THRESHOLD0  (N2L_PLIC_BASE + N2L_PLIC_THRESHOLD_BASE_OFFSET)
#define PLIC_CLAIM0      (N2L_PLIC_BASE + N2L_PLIC_CLAIM_COMPLETE_BASE_OFFSET)
#define PS2_DATA         (N2L_N2L_PS2_BASE + N2L_MMIO_PS2_DATA_OFFSET)
#define PS2_STATUS       (N2L_N2L_PS2_BASE + N2L_MMIO_PS2_STATUS_OFFSET)
#define PS2_CONTROL      (N2L_N2L_PS2_BASE + N2L_MMIO_PS2_CONTROL_OFFSET)
#define MAILBOX(offset)  (N2L_N2L_MAILBOX_BASE + (offset))
#define WARM_CAPABILITY  (N2L_N2L_WARM_RESET_BASE + N2L_WARM_RESET_CAPABILITY_OFFSET)
#define WARM_STATUS      (N2L_N2L_WARM_RESET_BASE + N2L_WARM_RESET_STATUS_OFFSET)
#define WARM_CAPABILITY_VALUE 0x57520100u /* reset/HAS.md "CAPABILITY" */
#define VGA_TEXT         N2L_N2L_VGA_TEXT_BASE
#define VGA_COLUMNS      N2L_VGA_TEXT_COLUMNS
#define VGA_ROWS         N2L_VGA_TEXT_ROWS

/* Budgets in mtime ticks (SoC clocks at N2L_CLINT_TIMEBASE_HZ on the board;
 * the 25 MHz simulation runs the same tick counts in half the wall time). */
#define TICKS_PER_SECOND   N2L_CLINT_TIMEBASE_HZ
#define UART_ECHO_WAIT     (TICKS_PER_SECOND / 50u)   /* 20 ms for one host byte */
#define TIMER_ARM_TICKS    2000u                       /* mtimecmp = mtime + this */
#define TIMER_WAIT_TICKS   (TICKS_PER_SECOND / 100u)  /* 10 ms for the interrupt */
#define STATUS_PERIOD      (TICKS_PER_SECOND / 2u)     /* idle status line refresh */

/* SDRAM check: 1 MiB inside the free range 0x8241_0000..0x82F0_0000 (above
 * payload_data, below the dtb), never a loader reservation. */
#define SDRAM_TEST_BASE    0x82410000u
#define SDRAM_TEST_BYTES   0x00100000u
#define SDRAM_LINE_BYTES   16u   /* n2l_pkg::CACHE_LINE_BYTES */

/* Shared window slice for the `window` check: the last 4 KiB, away from the
 * drop area at the window base the host convention uses. */
#define WINDOW_TEST_OFFSET 0xF000u
#define WINDOW_TEST_WORDS  1024u

/* The build digest slot: n2l_monitor_build finds the marker in the linked
 * image, hashes the image with the placeholder in place and fills the eight
 * hex digits. Volatile so the compiler reads the patched bytes at run time. */
static const volatile char build_digest_slot[] = "N2LMON-DIGEST:00000000";
#define BUILD_DIGEST_MARKER_LEN 14u

/* Shared with start.S. */
volatile uint32_t monitor_timer_irqs;
void monitor_main(void) __attribute__((noreturn));
void monitor_trap(uint32_t mcause, uint32_t mepc, uint32_t mtval) __attribute__((noreturn));

static struct wb_sha256 report_sha;
static uint32_t pass_count, fail_count, drop_count, key_count, last_seq;
static uint32_t window_save[WINDOW_TEST_WORDS];
static uint32_t vga_row;   /* next free VGA row for report lines */
static int echo_pending;   /* idle echo left the console mid-line */

/*-------------------------------------------------------------------------
 * Freestanding helpers (sha256.c calls memcpy; -fno-builtin keeps them calls)
 *-----------------------------------------------------------------------*/
void *memcpy(void *dst, const void *src, size_t n)
{
    uint8_t *d = dst;
    const uint8_t *s = src;
    while (n--)
        *d++ = *s++;
    return dst;
}

void *memset(void *dst, int value, size_t n)
{
    uint8_t *d = dst;
    while (n--)
        *d++ = (uint8_t)value;
    return dst;
}

static size_t str_len(const char *s)
{
    size_t n = 0;
    while (s[n] != '\0')
        n++;
    return n;
}

/* Bounded appenders into a line buffer: they never overrun `cap`. */
static void append(char *buf, size_t cap, const char *s)
{
    size_t n = str_len(buf);
    while (*s != '\0' && n + 1 < cap)
        buf[n++] = *s++;
    buf[n] = '\0';
}

static void append_hex(char *buf, size_t cap, uint32_t value, unsigned digits)
{
    char text[9];
    for (unsigned i = 0; i < digits; i++)
        text[digits - 1u - i] = "0123456789abcdef"[(value >> (4u * i)) & 0xfu];
    text[digits] = '\0';
    append(buf, cap, text);
}

static void append_dec(char *buf, size_t cap, uint32_t value)
{
    char text[11];
    unsigned n = 0;
    do {
        text[n++] = (char)('0' + value % 10u);
        value /= 10u;
    } while (value != 0u);
    text[n] = '\0';
    for (unsigned i = 0; i < n / 2u; i++) {
        char t = text[i];
        text[i] = text[n - 1u - i];
        text[n - 1u - i] = t;
    }
    append(buf, cap, text);
}

static void append_sha(char *buf, size_t cap, const unsigned char digest[32])
{
    for (unsigned i = 0; i < 32u; i++)
        append_hex(buf, cap, digest[i], 2u);
}

/*-------------------------------------------------------------------------
 * Time, CSRs, cache maintenance
 *-----------------------------------------------------------------------*/
static uint64_t now(void)
{
    uint32_t hi = REG32(CLINT_MTIME_HI);
    uint32_t lo = REG32(CLINT_MTIME_LO);
    uint32_t hi2 = REG32(CLINT_MTIME_HI);
    if (hi != hi2) {
        lo = REG32(CLINT_MTIME_LO);
        hi = hi2;
    }
    return ((uint64_t)hi << 32) | lo;
}

static inline void fence(void)
{
    __asm__ volatile("fence" ::: "memory");
}

static inline void csr_set_mstatus_mie(int on)
{
    if (on)
        __asm__ volatile("csrs mstatus, %0" :: "r"(8u));
    else
        __asm__ volatile("csrc mstatus, %0" :: "r"(8u));
}

static inline void csr_set_mie_mtie(int on)
{
    if (on)
        __asm__ volatile("csrs mie, %0" :: "r"(0x80u));
    else
        __asm__ volatile("csrc mie, %0" :: "r"(0x80u));
}

/*-------------------------------------------------------------------------
 * Console and VGA output
 *-----------------------------------------------------------------------*/
static void uart_puts(const char *s)
{
    n2l_uart16550_puts(s);
}

/* Byte cells, row-major, cell (row, col) at row * 80 + col; spaces pad. */
static void vga_write_row(uint32_t row, const char *s)
{
    if (row >= VGA_ROWS)
        return;
    for (uint32_t col = 0; col < VGA_COLUMNS; col++) {
        char c = (*s != '\0') ? *s++ : ' ';
        REG8(VGA_TEXT + row * VGA_COLUMNS + col) = (uint8_t)c;
    }
}

static void vga_clear(void)
{
    for (uint32_t row = 0; row < VGA_ROWS; row++)
        vga_write_row(row, "");
}

/* One report line: on the UART with CR LF, in the running report digest with
 * a bare LF, and on the next free VGA row. The REPORT line itself bypasses
 * the digest (report_line_raw). */
static void report_line_raw(const char *line)
{
    if (echo_pending) {
        uart_puts("\r\n");   /* keep echoed typing on its own line */
        echo_pending = 0;
    }
    uart_puts(line);
    uart_puts("\r\n");
    if (vga_row < VGA_ROWS - 1u)
        vga_write_row(vga_row++, line);
}

static void report_line(const char *line)
{
    wb_sha_update(&report_sha, line, str_len(line));
    wb_sha_update(&report_sha, "\n", 1u);
    report_line_raw(line);
}

/*-------------------------------------------------------------------------
 * Host drop through the shared window and mailbox (hostbridge/HAS.md
 * "Mailbox"): read the descriptor, hash the window bytes, compare with the
 * eight little-endian SHA-256 words, ACK the SEQ. Returns 1 when the digest
 * matches; fills name (NUL-terminated, at most 32 characters) and size.
 *-----------------------------------------------------------------------*/
struct drop {
    char name[33];
    uint32_t size, offset, seq;
    int ok;
};

static void process_drop(struct drop *d)
{
    struct wb_sha256 sha;
    unsigned char digest[32];

    d->size = REG32(MAILBOX(N2L_MAILBOX_SIZE_OFFSET));
    d->offset = REG32(MAILBOX(N2L_MAILBOX_OFFSET_OFFSET));
    d->seq = REG32(MAILBOX(N2L_MAILBOX_SEQ_OFFSET));
    for (unsigned w = 0; w < 8u; w++) {
        uint32_t word = REG32(MAILBOX(N2L_MAILBOX_NAME_OFFSET + 4u * w));
        for (unsigned b = 0; b < 4u; b++) {
            char c = (char)(word >> (8u * b));
            d->name[4u * w + b] = (c >= ' ' && c < 0x7f) ? c : (c == '\0' ? '\0' : '?');
        }
    }
    d->name[32] = '\0';
    for (unsigned i = 0; i < 32u; i++)
        if (d->name[i] == ' ')
            d->name[i] = '_';   /* keep the report line's fields space-separated */
    d->ok = 0;
    if ((d->offset & 3u) == 0u && d->size <= N2L_N2L_HOSTWIN_SIZE &&
        d->offset <= N2L_N2L_HOSTWIN_SIZE - d->size) {
        wb_sha_init(&sha);
        for (uint32_t done = 0; done < d->size; done += 4u) {
            uint32_t word = REG32(N2L_N2L_HOSTWIN_BASE + d->offset + done);
            unsigned char bytes[4] = { (unsigned char)word, (unsigned char)(word >> 8),
                                       (unsigned char)(word >> 16), (unsigned char)(word >> 24) };
            uint32_t take = d->size - done;
            wb_sha_update(&sha, bytes, take < 4u ? take : 4u);
        }
        wb_sha_final(&sha, digest);
        d->ok = 1;
        for (unsigned w = 0; w < 8u; w++) {
            uint32_t expected = REG32(MAILBOX(N2L_MAILBOX_SHA256_OFFSET + 4u * w));
            uint32_t actual = (uint32_t)digest[4u * w] | ((uint32_t)digest[4u * w + 1u] << 8) |
                              ((uint32_t)digest[4u * w + 2u] << 16) | ((uint32_t)digest[4u * w + 3u] << 24);
            if (expected != actual)
                d->ok = 0;
        }
    }
    REG32(MAILBOX(N2L_MAILBOX_ACK_OFFSET)) = d->seq;   /* consumed, good or bad */
    drop_count++;
    last_seq = d->seq;
}

static int mailbox_pending(void)
{
    return (REG32(MAILBOX(N2L_MAILBOX_STATUS_OFFSET)) & 1u) != 0u;
}

/*-------------------------------------------------------------------------
 * Checks. Each returns 1 (PASS) or 0 (FAIL) and fills `detail`.
 *-----------------------------------------------------------------------*/
#define DETAIL_CAP 96u

static int check_uart(char *detail)
{
    uint8_t lsr;
    int ok = 1;

    N2L_UART16550_SCR = 0x5au;
    ok &= N2L_UART16550_SCR == 0x5au;
    N2L_UART16550_SCR = 0xa5u;
    ok &= N2L_UART16550_SCR == 0xa5u;
    N2L_UART16550_SCR = 0u;
    lsr = N2L_UART16550_LSR;
    ok &= (lsr & N2L_UART16550_LSR_THRE) != 0u;
    ok &= (lsr & N2L_UART16550_LSR_OE) == 0u;
    append(detail, DETAIL_CAP, "scr=ok lsr=");
    append_hex(detail, DETAIL_CAP, lsr, 2u);
    {
        uint64_t deadline = now() + UART_ECHO_WAIT;
        while (now() < deadline) {
            if (n2l_uart16550_rx_ready()) {
                uint8_t byte = N2L_UART16550_RBR;
                n2l_uart16550_putc((char)byte);
                uart_puts("\r\n");
                append(detail, DETAIL_CAP, " echo=");
                append_hex(detail, DETAIL_CAP, byte, 2u);
                return ok;
            }
        }
    }
    append(detail, DETAIL_CAP, " no input");
    return ok;
}

static int check_vga(char *detail)
{
    const uint32_t base = VGA_TEXT + (VGA_ROWS - 1u) * VGA_COLUMNS;   /* last row, 16 cells */
    uint8_t saved[16];
    int ok = 1;

    for (unsigned i = 0; i < 16u; i++)
        saved[i] = REG8(base + i);
    for (unsigned i = 0; i < 16u; i++)
        REG8(base + i) = (uint8_t)(0x41u + i * 3u);
    for (unsigned i = 0; i < 16u; i++)
        ok &= REG8(base + i) == (uint8_t)(0x41u + i * 3u);
    for (unsigned i = 0; i < 16u; i++)
        REG8(base + i) = saved[i];
    append(detail, DETAIL_CAP, "cells=16 geometry=");
    append_hex(detail, DETAIL_CAP, REG32(N2L_N2L_VGA_CTRL_BASE + N2L_N2L_VGA_GEOMETRY_OFFSET), 8u);
    return ok;
}

static int check_ps2(char *detail)
{
    uint32_t status = REG32(PS2_STATUS);
    uint32_t pending = (status & N2L_MMIO_PS2_STATUS_COUNT_MASK) >> N2L_MMIO_PS2_STATUS_COUNT_SHIFT;
    uint32_t control;

    REG32(PS2_CONTROL) = N2L_MMIO_PS2_CONTROL_ENABLE_MASK;   /* enable, keep queued bytes */
    control = REG32(PS2_CONTROL);
    for (uint32_t i = 0; i < pending && i < N2L_PS2_FIFO_DEPTH; i++)
        (void)REG32(PS2_DATA);
    append(detail, DETAIL_CAP, "ctrl=");
    append_hex(detail, DETAIL_CAP, control, 1u);
    append(detail, DETAIL_CAP, " pending=");
    append_dec(detail, DETAIL_CAP, pending);
    append(detail, DETAIL_CAP, " status=");
    append_hex(detail, DETAIL_CAP, status, 3u);
    return control == N2L_MMIO_PS2_CONTROL_ENABLE_MASK;
}

static int check_mailbox(char *detail)
{
    uint32_t capability = REG32(MAILBOX(N2L_MAILBOX_CAPABILITY_OFFSET));
    struct drop d;

    append(detail, DETAIL_CAP, "cap=");
    append_hex(detail, DETAIL_CAP, capability, 8u);
    if (capability != N2L_MAILBOX_CAPABILITY_VALUE)
        return 0;
    if (!mailbox_pending()) {
        append(detail, DETAIL_CAP, " pending=0");
        return 1;
    }
    append(detail, DETAIL_CAP, " pending=1 plic=");
    append_hex(detail, DETAIL_CAP, (REG32(PLIC_PENDING) >> N2L_MAILBOX_PLIC_SOURCE) & 1u, 1u);
    process_drop(&d);
    append(detail, DETAIL_CAP, " name=");
    append(detail, DETAIL_CAP, d.name);
    append(detail, DETAIL_CAP, " size=");
    append_dec(detail, DETAIL_CAP, d.size);
    append(detail, DETAIL_CAP, d.ok ? " sha=ok" : " sha=bad");
    append(detail, DETAIL_CAP, " seq=");
    append_dec(detail, DETAIL_CAP, d.seq);
    append(detail, DETAIL_CAP, mailbox_pending() ? " ack=stuck" : " ack=clear");
    return d.ok && !mailbox_pending();
}

static int check_window(char *detail)
{
    const uint32_t base = N2L_N2L_HOSTWIN_BASE + WINDOW_TEST_OFFSET;
    uint32_t errors = 0;

    for (uint32_t i = 0; i < WINDOW_TEST_WORDS; i++)
        window_save[i] = REG32(base + 4u * i);
    for (uint32_t i = 0; i < WINDOW_TEST_WORDS; i++)
        REG32(base + 4u * i) = (base + 4u * i) ^ 0xa5a5a5a5u;
    for (uint32_t i = 0; i < WINDOW_TEST_WORDS; i++)
        errors += REG32(base + 4u * i) != ((base + 4u * i) ^ 0xa5a5a5a5u);
    /* Byte lanes: four byte stores per word, read back as one word. */
    for (uint32_t i = 0; i < WINDOW_TEST_WORDS; i++)
        for (uint32_t lane = 0; lane < 4u; lane++)
            REG8(base + 4u * i + lane) = (uint8_t)(i + 0x11u * lane);
    for (uint32_t i = 0; i < WINDOW_TEST_WORDS; i++) {
        uint32_t expected = 0;
        for (uint32_t lane = 0; lane < 4u; lane++)
            expected |= (uint32_t)(uint8_t)(i + 0x11u * lane) << (8u * lane);
        errors += REG32(base + 4u * i) != expected;
    }
    for (uint32_t i = 0; i < WINDOW_TEST_WORDS; i++)
        REG32(base + 4u * i) = window_save[i];
    append(detail, DETAIL_CAP, "words=");
    append_dec(detail, DETAIL_CAP, WINDOW_TEST_WORDS);
    append(detail, DETAIL_CAP, " lanes=4 errors=");
    append_dec(detail, DETAIL_CAP, errors);
    return errors == 0u;
}

/* Address-in-data and inverted patterns over the whole slice (every word
 * travels through the write-back data cache: fills, evictions, write-backs),
 * then one word per cache line so the line-granular path is exercised with
 * a fence between the writes and the reads. */
static int check_sdram(char *detail)
{
    volatile uint32_t *ram = (volatile uint32_t *)(uintptr_t)SDRAM_TEST_BASE;
    const uint32_t words = SDRAM_TEST_BYTES / 4u;
    const uint32_t stride = SDRAM_LINE_BYTES / 4u;
    uint32_t errors = 0;

    for (uint32_t i = 0; i < words; i++)
        ram[i] = SDRAM_TEST_BASE + 4u * i;
    fence();
    for (uint32_t i = 0; i < words; i++)
        errors += ram[i] != SDRAM_TEST_BASE + 4u * i;
    for (uint32_t i = 0; i < words; i++)
        ram[i] = ~(SDRAM_TEST_BASE + 4u * i);
    fence();
    for (uint32_t i = 0; i < words; i++)
        errors += ram[i] != ~(SDRAM_TEST_BASE + 4u * i);
    for (uint32_t i = 0; i < words; i += stride)
        ram[i] = i * 0x9e3779b9u;
    fence();
    for (uint32_t i = 0; i < words; i += stride)
        errors += ram[i] != i * 0x9e3779b9u;
    append(detail, DETAIL_CAP, "bytes=");
    append_dec(detail, DETAIL_CAP, SDRAM_TEST_BYTES);
    append(detail, DETAIL_CAP, " passes=3 stride=");
    append_dec(detail, DETAIL_CAP, SDRAM_LINE_BYTES);
    append(detail, DETAIL_CAP, " errors=");
    append_dec(detail, DETAIL_CAP, errors);
    return errors == 0u;
}

static int check_clint(char *detail)
{
    uint64_t start = now();
    uint64_t t = start;
    uint64_t armed, deadline, taken = 0;
    uint32_t irqs_before = monitor_timer_irqs;
    int advanced = 0, ok;

    for (uint32_t i = 0; i < 1000u && !advanced; i++) {
        t = now();
        advanced = t > start;
    }
    /* Program mtimecmp (hi first so the compare never trips on a stale lo),
     * enable MTIE and MIE, wait bounded for the handler in start.S. */
    armed = now() + TIMER_ARM_TICKS;
    REG32(CLINT_MTIMECMP_HI) = (uint32_t)(armed >> 32);
    REG32(CLINT_MTIMECMP_LO) = (uint32_t)armed;
    csr_set_mie_mtie(1);
    csr_set_mstatus_mie(1);
    deadline = armed + TIMER_WAIT_TICKS;
    while (monitor_timer_irqs == irqs_before && now() < deadline) {
    }
    taken = now();
    csr_set_mstatus_mie(0);
    csr_set_mie_mtie(0);
    ok = advanced && monitor_timer_irqs == irqs_before + 1u && taken >= armed;
    append(detail, DETAIL_CAP, "mtime=");
    append_hex(detail, DETAIL_CAP, (uint32_t)t, 8u);
    append(detail, DETAIL_CAP, advanced ? " advance=ok" : " advance=stuck");
    append(detail, DETAIL_CAP, " irq=");
    append_dec(detail, DETAIL_CAP, monitor_timer_irqs - irqs_before);
    append(detail, DETAIL_CAP, " latency=");
    append_dec(detail, DETAIL_CAP, (uint32_t)(taken - armed));
    return ok;
}

static int check_plic(char *detail)
{
    const uint32_t source = N2L_MAILBOX_PLIC_SOURCE;
    uint32_t priority, enable, pending, claim = 0;
    int ok;

    REG32(PLIC_PRIORITY(source)) = 1u;
    REG32(PLIC_ENABLE0) = 1u << source;
    REG32(PLIC_THRESHOLD0) = 0u;
    priority = REG32(PLIC_PRIORITY(source));
    enable = REG32(PLIC_ENABLE0);
    pending = REG32(PLIC_PENDING);
    ok = priority == 1u && enable == (1u << source);
    if ((pending >> source) & 1u) {
        claim = REG32(PLIC_CLAIM0);          /* the gateway closes */
        REG32(PLIC_CLAIM0) = claim;          /* complete: reopens it */
        ok &= claim == source;
    } else {
        claim = REG32(PLIC_CLAIM0);
        ok &= claim == 0u;
    }
    REG32(PLIC_ENABLE0) = 0u;   /* the idle loop polls; no external interrupt is taken */
    append(detail, DETAIL_CAP, "prio=");
    append_dec(detail, DETAIL_CAP, priority);
    append(detail, DETAIL_CAP, " en=");
    append_hex(detail, DETAIL_CAP, enable, 2u);
    append(detail, DETAIL_CAP, " pending=");
    append_hex(detail, DETAIL_CAP, pending, 2u);
    append(detail, DETAIL_CAP, " claim=");
    append_dec(detail, DETAIL_CAP, claim);
    return ok;
}

static int check_warm_reset(char *detail)
{
    uint32_t capability = REG32(WARM_CAPABILITY);
    uint32_t status = REG32(WARM_STATUS);

    append(detail, DETAIL_CAP, "cap=");
    append_hex(detail, DETAIL_CAP, capability, 8u);
    append(detail, DETAIL_CAP, " status=");
    append_hex(detail, DETAIL_CAP, status, 8u);
    return capability == WARM_CAPABILITY_VALUE;   /* REQUEST is never written */
}

struct check {
    const char *name;
    int (*run)(char *detail);
};

static const struct check checks[] = {
    { "uart", check_uart },
    { "vga", check_vga },
    { "ps2", check_ps2 },
    { "mailbox", check_mailbox },
    { "window", check_window },
    { "sdram", check_sdram },
    { "clint", check_clint },
    { "plic", check_plic },
    { "warm_reset", check_warm_reset },
};

static void run_check(const struct check *c)
{
    char detail[DETAIL_CAP];
    char line[128];
    int ok;

    detail[0] = '\0';
    ok = c->run(detail);
    line[0] = '\0';
    append(line, sizeof line, c->name);
    append(line, sizeof line, ok ? " PASS " : " FAIL ");
    append(line, sizeof line, detail);
    report_line(line);
    if (ok)
        pass_count++;
    else
        fail_count++;
}

/*-------------------------------------------------------------------------
 * Idle loop: status line, UART echo, key echo, host drops.
 *-----------------------------------------------------------------------*/
static void status_line(void)
{
    char line[96];

    line[0] = '\0';
    append(line, sizeof line, "up=");
    append_dec(line, sizeof line, (uint32_t)(now() / TICKS_PER_SECOND));
    append(line, sizeof line, "s pass=");
    append_dec(line, sizeof line, pass_count);
    append(line, sizeof line, " fail=");
    append_dec(line, sizeof line, fail_count);
    append(line, sizeof line, " drops=");
    append_dec(line, sizeof line, drop_count);
    append(line, sizeof line, " seq=");
    append_dec(line, sizeof line, last_seq);
    append(line, sizeof line, " keys=");
    append_dec(line, sizeof line, key_count);
    append(line, sizeof line, " pending=");
    append_dec(line, sizeof line, mailbox_pending() ? 1u : 0u);
    vga_write_row(1u, line);
}

static void idle(void) __attribute__((noreturn));
static void idle(void)
{
    uint64_t next_status = 0;
    char line[96];

    for (;;) {
        if (now() >= next_status) {
            status_line();
            next_status = now() + STATUS_PERIOD;
        }
        if (n2l_uart16550_rx_ready()) {
            n2l_uart16550_putc((char)N2L_UART16550_RBR);
            echo_pending = 1;
        }
        if ((REG32(PS2_STATUS) & N2L_MMIO_PS2_STATUS_VALID_MASK) != 0u) {
            uint32_t data = REG32(PS2_DATA);
            key_count++;
            line[0] = '\0';
            append(line, sizeof line, "KEY ");
            append_hex(line, sizeof line, data & N2L_MMIO_PS2_DATA_MASK, 3u);
            report_line_raw(line);
        }
        if (mailbox_pending()) {
            struct drop d;
            process_drop(&d);
            line[0] = '\0';
            append(line, sizeof line, "DROP ");
            append(line, sizeof line, d.name);
            append(line, sizeof line, " ");
            append_dec(line, sizeof line, d.size);
            append(line, sizeof line, d.ok ? " ok" : " bad");
            report_line_raw(line);
            line[0] = '\0';
            append(line, sizeof line, "ACK ");
            append_dec(line, sizeof line, d.seq);
            report_line_raw(line);
        }
    }
}

/*-------------------------------------------------------------------------
 * Entry and trap reporter
 *-----------------------------------------------------------------------*/
void monitor_trap(uint32_t mcause, uint32_t mepc, uint32_t mtval)
{
    char line[96];

    line[0] = '\0';
    append(line, sizeof line, "TRAP cause=");
    append_hex(line, sizeof line, mcause, 8u);
    append(line, sizeof line, " epc=");
    append_hex(line, sizeof line, mepc, 8u);
    append(line, sizeof line, " tval=");
    append_hex(line, sizeof line, mtval, 8u);
    report_line_raw(line);
    for (;;) {
    }
}

void monitor_main(void)
{
    char line[128];
    char digest8[9];
    unsigned char digest[32];

    /* The loader hands over a programmed 16550 (possibly at the load baud);
     * the monitor owns the console from here at the documented rate. */
    n2l_uart16550_init(MONITOR_BAUD, N2L_UART16550_FCR_TRIGGER_1);
    wb_sha_init(&report_sha);
    vga_clear();
    vga_row = 3u;

    for (unsigned i = 0; i < 8u; i++)
        digest8[i] = build_digest_slot[BUILD_DIGEST_MARKER_LEN + i];
    digest8[8] = '\0';
    line[0] = '\0';
    append(line, sizeof line, "MONITOR ");
    append_dec(line, sizeof line, MONITOR_VERSION);
    append(line, sizeof line, " ");
    append(line, sizeof line, digest8);
    vga_write_row(0u, line);
    uart_puts("\r\n");
    report_line(line);

    for (size_t i = 0; i < sizeof checks / sizeof checks[0]; i++)
        run_check(&checks[i]);

    line[0] = '\0';
    append(line, sizeof line, "SUMMARY pass=");
    append_dec(line, sizeof line, pass_count);
    append(line, sizeof line, " fail=");
    append_dec(line, sizeof line, fail_count);
    report_line(line);

    wb_sha_final(&report_sha, digest);
    line[0] = '\0';
    append(line, sizeof line, "REPORT ");
    append_sha(line, sizeof line, digest);
    report_line_raw(line);
    status_line();
    idle();
}
