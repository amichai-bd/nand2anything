/* SPDX-License-Identifier: GPL-2.0-only */
/* One read-only page mapping, 600 volatile word reads, no font access.
 * Both backends share acquisition and framing. See README.md for Linux ABI. */
#ifndef _DEFAULT_SOURCE
#define _DEFAULT_SOURCE
#endif
#include <stdint.h>
#include <stddef.h>

#include "text_window.h"

#ifdef N2L_VGA_FREESTANDING
/* Linux asm-generic: nr in a7, args a0..a5, result/negative errno in a0.
 * mmap2 uses 4096-byte offset units, not libc mmap's byte offset. */
#ifdef N2L_VGA_TEST
static long linux_call(long, long, long, long, long, long, long);
#else
#if !defined(__riscv) || __riscv_xlen != 32
#error "The freestanding backend requires RV32 Linux ILP32"
#endif
_Static_assert(sizeof(long) == 4 && sizeof(void *) == 4, "RV32 ILP32 required");
static long linux_call(long nr, long x0, long x1, long x2,
                       long x3, long x4, long x5)
{
    register long a0 __asm__("a0") = x0;
    register long a1 __asm__("a1") = x1;
    register long a2 __asm__("a2") = x2;
    register long a3 __asm__("a3") = x3;
    register long a4 __asm__("a4") = x4;
    register long a5 __asm__("a5") = x5;
    register long a7 __asm__("a7") = nr;
    __asm__ volatile ("ecall" : "+r"(a0) : "r"(a1), "r"(a2), "r"(a3),
                      "r"(a4), "r"(a5), "r"(a7) : "memory");
    return a0;
}
#endif
static int mem_open(void)
{
    return (int)linux_call(56, -100, (long)"/dev/mem", 04010000, 0, 0, 0);
}
static volatile uint32_t *mem_map(int fd)
{
    long r = linux_call(222, 0, PAGE, 1, 1, fd, TEXT_BASE / 4096);
    return (unsigned long)r >= (unsigned long)-4095 ? NULL : (void *)r;
}
static int mem_unmap(volatile uint32_t *p)
{
    return (int)linux_call(215, (long)p, PAGE, 0, 0, 0, 0);
}
static int mem_close(int fd) { return (int)linux_call(57, fd, 0, 0, 0, 0, 0); }
static long output_write(int fd, const char *p, size_t n)
{
    return linux_call(64, fd, (long)p, (long)n, 0, 0, 0);
}
#else
#include <errno.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
static int mem_open(void) { return open("/dev/mem", O_RDONLY | O_SYNC); }
static volatile uint32_t *mem_map(int fd)
{
    void *p = mmap(NULL, PAGE, PROT_READ, MAP_SHARED, fd, (off_t)TEXT_BASE);
    return p == MAP_FAILED ? NULL : p;
}
static int mem_unmap(volatile uint32_t *p) { return munmap((void *)p, PAGE); }
static int mem_close(int fd) { return close(fd); }
static long output_write(int fd, const char *p, size_t n)
{
    long r = write(fd, p, n);
    return r < 0 ? -errno : r;
}
#endif

/* Short writes progress; zero/error (including EINTR) fails without retries.
 * A partial stdout frame is invalid and must be rejected by the host. */
static int write_all(int fd, const char *p, size_t n)
{
    while (n) {
        long r = output_write(fd, p, n);
        if (r <= 0 || (unsigned long)r > n) return -1;
        p += r;
        n -= (size_t)r;
    }
    return 0;
}
static int fail(const char *message, size_t n)
{
    (void)write_all(2, message, n);
    return 1;
}
#define FAIL(message) fail("vga_text_read: " message "\n", sizeof("vga_text_read: " message "\n") - 1)

int main(void)
{
    int fd = mem_open();
    if (fd < 0) return FAIL("open /dev/mem failed");
    volatile uint32_t *win = mem_map(fd);
    if (!win) { (void)mem_close(fd); return FAIL("mmap of text window failed"); }
    uint32_t words[TEXT_WORDS];
    text_words(win, words);                                     /* 600 volatile 32-bit reads */
    int unmap_result = mem_unmap(win);
    int close_result = mem_close(fd);
    if (unmap_result != 0 || close_result != 0) return FAIL("unmap/close failed");
    static const char begin[] = "VGA-TEXT-BEGIN 600\n";
    static const char end[] = "VGA-TEXT-END\n";
    if (write_all(1, begin, sizeof(begin) - 1)) return FAIL("write failed");
    for (int i = 0; i < TEXT_WORDS; i++) {
        char line[11];
        line[0] = '0'; line[1] = 'x'; line[10] = '\n';
        for (int j = 0; j < 8; j++)
            line[2 + j] = "0123456789ABCDEF"[(words[i] >> (28 - 4*j)) & 15];
        if (write_all(1, line, sizeof(line))) return FAIL("write failed");
    }
    if (write_all(1, end, sizeof(end) - 1)) return FAIL("write failed");
    return 0;
}

#if defined(N2L_VGA_FREESTANDING) && !defined(N2L_VGA_TEST)
/* No runtime/TLS/constructors or gp relaxation. Linux provides the stack. */
__asm__(".text\n.globl _start\n.type _start,@function\n_start:\n"
        "andi sp, sp, -16\ncall main\nli a7, 93\necall\n1: j 1b\n"
        ".size _start, .-_start\n");
#endif
