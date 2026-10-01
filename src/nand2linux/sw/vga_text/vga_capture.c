/* SPDX-License-Identifier: GPL-2.0-only */
/* Fixed read-only sequential digital-state capture; not an atomic raster. */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stddef.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include "text_window.h"
#include "../include/n2l/memory_map.h"

/* The fixed artifact is deliberately not a configurable MMIO reader. */
_Static_assert(N2L_N2L_VGA_BASE == 0x30000000u &&
               N2L_N2L_VGA_CTRL_SIZE == 4096u &&
               N2L_N2L_VGA_TEXT_BASE == 0x30001000u &&
               N2L_N2L_VGA_TEXT_SIZE == 4096u &&
               N2L_N2L_VGA_FONT_BASE == 0x30002000u &&
               N2L_N2L_VGA_FONT_SIZE == 4096u, "capture map changed");
_Static_assert(N2L_VGA_TEXT_COLUMNS == 80u && N2L_VGA_TEXT_ROWS == 30u &&
               N2L_VGA_TEXT_CELL_BYTES == 1u && N2L_VGA_GLYPH_WIDTH == 8u &&
               N2L_VGA_GLYPH_HEIGHT == 16u && N2L_VGA_GLYPH_COUNT == 256u,
               "capture geometry changed");
_Static_assert(N2L_N2L_VGA_CTRL_OFFSET == 0u && N2L_N2L_VGA_COLOR_OFFSET == 4u &&
               N2L_N2L_VGA_STATUS_OFFSET == 8u && N2L_N2L_VGA_GEOMETRY_OFFSET == 12u,
               "capture registers changed");

enum { SAMPLE_WORDS = 1632, HEADER_BYTES = 64,
       CAPTURE_BYTES = HEADER_BYTES + 2 * SAMPLE_WORDS * 4 };
#define CAPTURE_BASE 0x30000000UL
#define CAPTURE_MAP_BYTES (3 * PAGE)
#define LIMIT_NS UINT64_C(2000000000)
#define GAP_NS UINT64_C(50000000)

static int stamp(uint64_t *n, uint64_t *previous)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) || t.tv_sec < 0 ||
        t.tv_nsec < 0 || t.tv_nsec >= 1000000000L ||
        (uint64_t)t.tv_sec > (UINT64_MAX - 999999999) / 1000000000) return -1;
    *n = (uint64_t)t.tv_sec * 1000000000 + (uint64_t)t.tv_nsec;
    if (*n < *previous) return -1;
    *previous = *n;
    return 0;
}
static void sample(volatile uint32_t *p, uint32_t *out)
{
    for (unsigned i = 0; i < 4; ++i) out[i] = p[i];
    text_words(p + 1024, out + 4); /* Existing 600-word acquisition. */
    for (unsigned i = 0; i < 1024; ++i) out[604 + i] = p[2048 + i];
    for (unsigned i = 0; i < 4; ++i) out[1628 + i] = p[i];
}
static int valid(const uint32_t *p)
{
    for (unsigned at = 0; at <= 1628; at += 1628) {
        if (p[at] & ~1u || p[at + 1] & ~255u || p[at + 2] & ~7u ||
            p[at + 3] != 0x10081e50u) return 0;
    }
    return p[0] == p[1628] && p[1] == p[1629] && p[3] == p[1631];
}
static void little(unsigned char *p, uint64_t n, unsigned bytes)
{
    for (unsigned i = 0; i < bytes; ++i) p[i] = (unsigned char)(n >> (8 * i));
}
int main(int argc, char **argv)
{
    (void)argv;
    if (argc != 1) return 2; /* No arbitrary addresses or output paths. */
    uint32_t a[SAMPLE_WORDS], b[SAMPLE_WORDS];
    uint64_t ticks[4], finished, previous = 0;
    int rc = 1;
    int fd = open("/dev/mem", O_RDONLY | O_SYNC);
    if (fd < 0) return 1;
    void *mapping = mmap(NULL, CAPTURE_MAP_BYTES, PROT_READ, MAP_SHARED,
                         fd, (off_t)CAPTURE_BASE);
    if (mapping == MAP_FAILED) { (void)close(fd); return 1; }
    if (!mapping) { (void)munmap(mapping, CAPTURE_MAP_BYTES); (void)close(fd); return 1; }
    if (stamp(&ticks[0], &previous)) goto cleanup;
    sample(mapping, a);
    if (stamp(&ticks[1], &previous) || ticks[1] - ticks[0] >= LIMIT_NS) goto cleanup;
    const struct timespec gap = { .tv_sec = 0, .tv_nsec = GAP_NS };
    if (nanosleep(&gap, NULL) || stamp(&ticks[2], &previous) ||
        ticks[2] - ticks[1] < GAP_NS || ticks[2] - ticks[0] >= LIMIT_NS) goto cleanup;
    sample(mapping, b);
    if (stamp(&ticks[3], &previous) || ticks[3] - ticks[0] >= LIMIT_NS) goto cleanup;
    if (!valid(a) || !valid(b)) goto cleanup;
    /* STATUS is dynamic; all other sampled words must match exactly. */
    for (unsigned i = 0; i < SAMPLE_WORDS; ++i)
        if (i != 2 && i != 1630 && a[i] != b[i]) goto cleanup;
    rc = 0;
cleanup:
    if (munmap(mapping, CAPTURE_MAP_BYTES)) rc = 1;
    if (close(fd)) rc = 1;
    if (rc || stamp(&finished, &previous) || finished - ticks[0] >= LIMIT_NS) return 1;
    unsigned char bytes[CAPTURE_BYTES] = { 'N','2','L','C','A','P','0','1' };
    little(bytes + 8, CAPTURE_BYTES, 4);
    little(bytes + 12, 2, 4);
    for (unsigned i = 0; i < 4; ++i) little(bytes + 16 + i * 8, ticks[i], 8);
    for (unsigned i = 0; i < SAMPLE_WORDS; ++i) {
        little(bytes + HEADER_BYTES + i * 4, a[i], 4);
        little(bytes + HEADER_BYTES + (SAMPLE_WORDS + i) * 4, b[i], 4);
    }
    /* Acquisition/cleanup complete before any stdout. Short writes progress;
     * zero/error/late completion fails; partial artifact is never accepted. */
    size_t done = 0;
    while (done < sizeof(bytes)) {
        if (stamp(&finished, &previous) || finished - ticks[0] >= LIMIT_NS) return 1;
        ssize_t n = write(1, bytes + done, sizeof(bytes) - done);
        if (n <= 0 || (size_t)n > sizeof(bytes) - done) return 1;
        done += (size_t)n;
    }
    if (stamp(&finished, &previous) || finished - ticks[0] >= LIMIT_NS) return 1;
    return 0;
}
