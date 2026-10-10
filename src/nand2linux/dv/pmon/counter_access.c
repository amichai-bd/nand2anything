/* SPDX-License-Identifier: MIT
 * Bounded Linux guest negative-permission probe for the donut perf check.
 * Direct counter and machine/supervisor CSR reads must SIGILL in U-mode.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <linux/perf_event.h>
#include <setjmp.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

static sigjmp_buf fault;
static void illegal(int number) { (void)number; siglongjmp(fault, 1); }
static int denied(unsigned which)
{
    if (sigsetjmp(fault, 1)) return 1;
#if defined(__riscv) && __riscv_xlen == 32
    unsigned value;
    switch (which) {
    case 0: __asm__ volatile ("rdcycle %0" : "=r"(value)); break;
    case 1: __asm__ volatile ("rdcycleh %0" : "=r"(value)); break;
    case 2: __asm__ volatile ("rdinstret %0" : "=r"(value)); break;
    case 3: __asm__ volatile ("rdinstreth %0" : "=r"(value)); break;
    case 4: __asm__ volatile ("csrr %0, mcounteren" : "=r"(value)); break;
    default: __asm__ volatile ("csrr %0, scounteren" : "=r"(value)); break;
    }
    (void)value;
#else
    (void)which;
#endif
    return 0;
}
int main(int argc, char **argv)
{
    if (argc != 1 && argc != 2) return 2;
    alarm(30);
    struct sigaction sa = {0};
    sa.sa_handler = illegal;
    sigemptyset(&sa.sa_mask);
    if (sigaction(SIGILL, &sa, NULL)) return 1;
    for (unsigned i = 0; i < 6; ++i) {
        if (!denied(i)) { fprintf(stderr, "CSR %u unexpectedly readable\n", i); return 1; }
    }
    puts("N2L_CSR_DENIED:6");
    if (argc == 1) return 0;
    /* Linux setuid from root clears effective/permitted capabilities. No
     * sysctl, counter-enable CSR, file permission or persistent policy edits. */
    if (getuid() != 0 || setgid(65534) || setuid(65534) || getuid() != 65534) return 1;
    struct perf_event_attr a = {0};
    a.size = sizeof(a); a.type = PERF_TYPE_HARDWARE;
    a.config = PERF_COUNT_HW_CPU_CYCLES; a.disabled = 1;
    int fd = (int)syscall(SYS_perf_event_open, &a, -1, 0, -1, PERF_FLAG_FD_CLOEXEC);
    if (fd >= 0) { close(fd); fputs("unprivileged CPU perf unexpectedly allowed\n", stderr); return 1; }
    if (errno != EACCES && errno != EPERM) { perror("unexpected perf error"); return 1; }
    puts("N2L_UNPRIVILEGED_PERF_DENIED");
    if (fflush(stdout)) return 1;
    execl(argv[1], argv[1], "2", "0", (char *)NULL);
    return 1;
}
