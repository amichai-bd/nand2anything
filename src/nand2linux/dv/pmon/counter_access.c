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
    /* Literal CSRRS t0,csr,x0 keeps this negative-test ELF within the same
     * strict user-program attribute profile as donut. CSR mnemonics add
     * privilege-spec attributes rejected by that adapter; do not weaken it. */
    switch (which) {
    case 0: __asm__ volatile (".word 0xc00022f3" ::: "t0"); break; /* cycle */
    case 1: __asm__ volatile (".word 0xc80022f3" ::: "t0"); break; /* cycleh */
    case 2: __asm__ volatile (".word 0xc02022f3" ::: "t0"); break; /* instret */
    case 3: __asm__ volatile (".word 0xc82022f3" ::: "t0"); break; /* instreth */
    case 4: __asm__ volatile (".word 0x306022f3" ::: "t0"); break; /* mcounteren */
    default: __asm__ volatile (".word 0x106022f3" ::: "t0"); break; /* scounteren */
    }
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
        if (!denied(i)) { fputs("CSR unexpectedly readable\n", stderr); return 1; }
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
    if (errno != EACCES && errno != EPERM) { fputs("unexpected perf error\n", stderr); return 1; }
    puts("N2L_UNPRIVILEGED_PERF_DENIED");
    if (fflush(stdout)) return 1;
    execl(argv[1], argv[1], "2", "0", (char *)NULL);
    return 1;
}
