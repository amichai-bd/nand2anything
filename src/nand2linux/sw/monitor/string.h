/* Freestanding <string.h> for the bring-up monitor (issue #171): the pinned
 * riscv64-unknown-elf toolchain ships no libc headers, and the monitor links
 * with -nostdlib. Only the two routines monitor.c defines (and sha256.c
 * calls) are declared; anything else is a link error by design. */
#ifndef N2L_MONITOR_STRING_H
#define N2L_MONITOR_STRING_H

#include <stddef.h>

void *memcpy(void *dst, const void *src, size_t n);
void *memset(void *dst, int value, size_t n);

#endif /* N2L_MONITOR_STRING_H */
