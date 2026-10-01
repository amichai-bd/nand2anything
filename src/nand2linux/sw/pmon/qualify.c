/* SPDX-License-Identifier: MIT
 * Bounded Linux perf qualification; firstmate executes on the qualified guest.
 * Compile with -D_GNU_SOURCE -O2 -static; no device, UART or CSR access.
 */
#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <sys/wait.h>
#include "perf.h"

static void die(const char *stage) { perror(stage); exit(1); }
static void byte_io(int fd, int write_byte)
{
    char b = 1;
    ssize_t n;
    do { n = write_byte ? write(fd, &b, 1) : read(fd, &b, 1); } while (n < 0 && errno == EINTR);
    if (n != 1) { errno = EIO; die("pipe"); }
}
static void work(unsigned loops)
{
#if defined(__riscv)
    __asm__ volatile("1: addi %0,%0,-1\n bnez %0,1b" : "+r"(loops) :: "memory");
#else
    for (volatile unsigned i = 0; i < loops; ++i) {}
#endif
}
static void rejected(struct perf_event_attr *a, const char *name, int expected)
{
    int fd = (int)syscall(SYS_perf_event_open, a, 0, -1, -1, PERF_FLAG_FD_CLOEXEC);
    if (fd >= 0) { close(fd); fprintf(stderr, "unexpected acceptance: %s\n", name); exit(1); }
    if (errno != expected) { fprintf(stderr, "%s expected errno%d got%d\n", name, expected, errno); exit(1); }
    printf("reject,%s,%d\n", name, expected);
}
static void negatives(void)
{
    struct perf_event_attr a = {.size = sizeof(a), .type = PERF_TYPE_HARDWARE,
                               .config = PERF_COUNT_HW_CPU_CYCLES, .disabled = 1};
#define EXCLUDE(field) a.field = 1; rejected(&a, #field, EINVAL); a.field = 0
    EXCLUDE(exclude_user); EXCLUDE(exclude_kernel); EXCLUDE(exclude_hv);
    EXCLUDE(exclude_idle); EXCLUDE(exclude_host); EXCLUDE(exclude_guest);
#undef EXCLUDE
    a.sample_period = 1; rejected(&a, "sampling", EOPNOTSUPP); a.sample_period = 0;
    a.type = PERF_TYPE_RAW; a.config = 36; rejected(&a, "raw36", EINVAL);
    a.config = (1ULL << 48) | 1; rejected(&a, "raw-reserved-alias", EINVAL);

    /* Bypass helper's <=4 guard to exercise actual kernel allocation rollback. */
    int fd[5];
    for (int i = 0; i < 5; ++i) {
        a.config = (uint64_t)i + 1; a.disabled = i == 0;
        a.pinned = i == 0; a.exclusive = i == 0;
        fd[i] = (int)syscall(SYS_perf_event_open, &a, 0, -1, i ? fd[0] : -1, PERF_FLAG_FD_CLOEXEC);
        if (fd[i] < 0) die("overcapacity setup");
    }
    if (ioctl(fd[0], PERF_EVENT_IOC_ENABLE, PERF_IOC_FLAG_GROUP) != 0) die("overcapacity enable");
    uint64_t value;
    ssize_t n = read(fd[0], &value, sizeof(value));
    if (n != 0) { fprintf(stderr, "five raw pinned events must be unscheduled EOF; got%zd\n", n); exit(1); }
    for (int i = 4; i >= 0; --i) if (close(fd[i])) die("overcapacity close");
    puts("reject,five-raw-pinned,EOF");
}
static struct n2l_perf_sample campaign(int cpu, unsigned loops, unsigned repetition)
{
    int go[2], done[2], status;
    if (pipe(go) || pipe(done)) die("pipe setup");
    pid_t child = fork();
    if (child < 0) die("fork");
    if (!child) {
        close(go[1]); close(done[0]); byte_io(go[0], 0);
        work(loops); byte_io(done[1], 1); _exit(0);
    }
    close(go[0]); close(done[1]);
    struct n2l_perf p;
    struct n2l_perf_sample sample;
    const uint32_t raw[] = {1, 2, 13, 21};
    if (n2l_perf_open(&p, cpu, raw, 4)) die("perf open");
    if (n2l_perf_start(&p)) die("perf start");
    byte_io(go[1], 1); byte_io(done[0], 0);
    if (n2l_perf_stop(&p, &sample)) die("perf stop");
    if (!sample.complete || !sample.value[0] || !sample.value[1]) {
        fprintf(stderr, "incomplete pinned sample\n"); exit(1);
    }
    /* Fixed and programmable mirrors share actual CSR mask boundaries. */
    if (sample.value[0] != sample.value[2] || sample.value[1] != sample.value[3]) {
        fprintf(stderr, "coherent fixed/raw mirror mismatch\n"); exit(1);
    }
    uint64_t first[15], second[15];
    if (read(p.fd[0], first, sizeof(first)) != (ssize_t)sizeof(first)) die("stopped read");
    work(loops / 10 + 1);
    if (read(p.fd[0], second, sizeof(second)) != (ssize_t)sizeof(second)) die("stopped reread");
    if (memcmp(first, second, sizeof(first))) { fprintf(stderr, "disabled group changed\n"); exit(1); }
    /* Re-enable the same descriptors to exercise stopped preparation again. */
    struct n2l_perf_sample resumed;
    if (n2l_perf_start(&p)) die("resume");
    work(loops / 10 + 1);
    if (n2l_perf_stop(&p, &resumed) || !resumed.complete || !resumed.value[1]) die("resume read");
    if (n2l_perf_close(&p)) die("perf close");
    close(go[1]); close(done[0]);
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) die("child");
#if defined(__riscv)
    if (cpu && sample.value[1] < 2ULL * loops) { fprintf(stderr, "CPU lost known child retirement\n"); exit(1); }
#endif
    printf("sample,%s,%u,%u,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu\n",
           cpu ? "cpu" : "task+kernel", repetition, loops,
           (unsigned long long)sample.value[0], (unsigned long long)sample.value[1],
           (unsigned long long)sample.enabled, (unsigned long long)sample.running,
           (unsigned long long)sample.value[2], (unsigned long long)sample.value[3],
           (unsigned long long)sample.value[4], (unsigned long long)sample.value[5]);
    return sample;
}
int main(int argc, char **argv)
{
    unsigned loops = 250000;
    if (argc > 2) return 2;
    if (argc == 2) {
        char *end; errno = 0; unsigned long value = strtoul(argv[1], &end, 10);
        if (errno || !*argv[1] || *end || value < 10000 || value > 1000000) return 2;
        loops = (unsigned)value;
    }
    alarm(120);
    struct n2l_perf p;
    if (n2l_perf_open(&p, 0, NULL, 0)) die("qualified PMU prerequisite");
    if (n2l_perf_close(&p)) die("prerequisite close");
    negatives();
    puts("schema,pmon-qualify-v1,raw=1:CYCLES:cycles|2:INSTRET:instructions|13:ICACHE_DEMAND_MISS:occurrences|21:ITLB_MISS:occurrences");
    puts("columns,scope,repetition,child_loops,cycles,instructions,enabled_ns,running_ns,raw1,raw2,raw13,raw21");
    for (unsigned i = 0; i < 2; ++i) {
        struct n2l_perf_sample task = campaign(0, loops, i), cpu = campaign(1, loops, i);
        /* This observation depends on parent/interrupt overhead. It is NOT an
         * architectural ratio bound or proof that an interval is IRQ-free. */
        printf("observation,task_below_child_min,%d,task_below_cpu,%d\n",
               task.value[1] < 2ULL * loops, task.value[1] < cpu.value[1]);
    }
    puts("PASS,strict discovery/rejection/coherence/stop/resume invariants; assess attribution observations separately");
    return 0;
}
