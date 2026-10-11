/* Native syscall-boundary oracle for the actual embedded perf helper. */
#include <assert.h>
#include <stdarg.h>
static unsigned perf_opened, perf_closed, perf_started, perf_reads, perf_health_reads;
static int perf_mock_open(const char *path, int flags)
{
    assert(strcmp(path, "/sys/bus/event_source/devices/cpu/n2l_coherent") == 0);
    assert(flags == (O_RDONLY | O_CLOEXEC));
    if (TEST_CASE == 1) { errno = ENOENT; return -1; }
    ++perf_opened; return 40;
}
static int perf_mock_close(int fd)
{
    assert(fd >= 40 && fd <= 42);
    ++perf_closed; return 0;
}
static ssize_t perf_mock_pread(int fd, void *buf, size_t size, off_t offset)
{
    assert(fd == 40 && size == 3 && offset == 0);
    ++perf_health_reads;
    if (TEST_CASE == 10 && perf_reads) { errno = EIO; return -1; }
    memcpy(buf, "1\n", 2); return 2;
}
static long perf_mock_syscall(long number, ...)
{
    va_list ap; va_start(ap, number);
    struct perf_event_attr *a = va_arg(ap, struct perf_event_attr *);
    assert(number == SYS_perf_event_open && a->size == sizeof(*a));
    assert(va_arg(ap, int) == -1 && va_arg(ap, int) == 0); /* CPU0, all tasks */
    assert(va_arg(ap, int) == (perf_opened == 1 ? -1 : 41));
    assert(va_arg(ap, unsigned long) == PERF_FLAG_FD_CLOEXEC);
    va_end(ap);
    assert(a->type == PERF_TYPE_HARDWARE);
    assert(a->config == (perf_opened == 1 ? PERF_COUNT_HW_CPU_CYCLES : PERF_COUNT_HW_INSTRUCTIONS));
    assert(a->disabled == (perf_opened == 1) && a->pinned == (perf_opened == 1));
    assert(a->exclusive == (perf_opened == 1));
    assert(a->read_format == (PERF_FORMAT_GROUP | PERF_FORMAT_ID |
                             PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING));
    assert(!a->exclude_user && !a->exclude_kernel && !a->exclude_hv &&
           !a->exclude_idle && !a->exclude_host && !a->exclude_guest &&
           !a->inherit && !a->sample_period && !a->freq);
    if (TEST_CASE == 2 || (TEST_CASE == 3 && perf_opened == 2)) {
        errno = TEST_CASE == 2 ? EACCES : EBUSY; return -1;
    }
    return 40 + perf_opened++;
}
static int perf_mock_ioctl(int fd, unsigned long command, ...)
{
    va_list ap; va_start(ap, command);
    if (command == PERF_EVENT_IOC_ID) {
        assert(fd == 41 || fd == 42);
        *va_arg(ap, uint64_t *) = (uint64_t)fd;
    } else {
        assert(fd == 41 && va_arg(ap, int) == PERF_IOC_FLAG_GROUP);
        assert(command == PERF_EVENT_IOC_RESET || command == PERF_EVENT_IOC_ENABLE ||
               command == PERF_EVENT_IOC_DISABLE);
        if (command == PERF_EVENT_IOC_ENABLE) {
            ++perf_started;
            if (TEST_CASE == 4 || (TEST_CASE == 11 && perf_started == 2)) {
                va_end(ap); errno = EACCES; return -1;
            }
        }
        if (command == PERF_EVENT_IOC_DISABLE && TEST_CASE == 5) {
            va_end(ap); errno = EIO; return -1;
        }
    }
    va_end(ap); return 0;
}
static ssize_t perf_mock_read(int fd, void *buf, size_t bytes)
{
    const uint64_t cycles[] = {200, 400, 200};
    assert(fd == 41 && bytes == 7 * sizeof(uint64_t) && perf_reads < 3);
    uint64_t times = 100 * (perf_reads + 1);
    uint64_t data[] = {2, times, times, cycles[perf_reads], 41, 100, 42};
    ++perf_reads;
    if (TEST_CASE == 6) data[2] = times / 2; /* never scale multiplexed data */
    if (TEST_CASE == 8) data[6] = 41;        /* duplicate ID */
    if (TEST_CASE == 9) data[3] = 0;         /* cannot divide by zero */
    memcpy(buf, data, bytes);
    return (ssize_t)bytes - (TEST_CASE == 7 ? 8 : 0);
}
