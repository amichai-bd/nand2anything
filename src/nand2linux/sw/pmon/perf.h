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
