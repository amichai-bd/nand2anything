/* Integration-only fake perf syscalls. Never linked into a delivery artifact. */
#include <stdarg.h>
#ifndef MOCK_PARTIAL
#define MOCK_PARTIAL 0
#endif
#ifndef MOCK_FAILURE
#define MOCK_FAILURE 0
#endif
static unsigned mock_count, mock_state, mock_samples, mock_cpu;
static int mock_health_open(const char *path, int flags) {
    if (strcmp(path,"/sys/bus/event_source/devices/cpu/n2l_coherent") || flags!=(O_RDONLY|O_CLOEXEC)) _exit(90);
    return 99;
}
static ssize_t mock_health_read(int fd, void *buffer, size_t bytes, off_t offset) {
    if (fd!=99 || bytes!=3 || offset) _exit(91);
    if (MOCK_FAILURE==1) { errno=EOPNOTSUPP; return -1; }
    memcpy(buffer,"1\n",2); return 2;
}
static long mock_open(long number, struct perf_event_attr *a, int pid, int cpu,
                      int group, unsigned long flags) {
    if (number!=SYS_perf_event_open || flags!=PERF_FLAG_FD_CLOEXEC ||
        !((pid==0 && cpu==-1) || (pid==-1 && cpu==0)) ||
        a->exclude_user || a->exclude_kernel || a->exclude_hv || a->exclude_idle ||
        a->exclude_host || a->exclude_guest || a->inherit || a->sample_period ||
        a->disabled!=(mock_count==0) || a->pinned!=(mock_count==0) || a->exclusive!=(mock_count==0) ||
        group!=(mock_count ? 100 : -1)) _exit(92);
    if (mock_count<2 && (a->type!=PERF_TYPE_HARDWARE || a->config!=(mock_count ? PERF_COUNT_HW_INSTRUCTIONS : PERF_COUNT_HW_CPU_CYCLES))) _exit(93);
    if (mock_count>=2 && (a->type!=PERF_TYPE_RAW || a->config<1 || a->config>35)) _exit(94);
    mock_cpu=(unsigned)(cpu==0);
    return 100+mock_count++;
}
static int mock_ioctl(int fd, unsigned long request, ...) {
    va_list ap; va_start(ap,request);
    if (request==PERF_EVENT_IOC_ID) {
        uint64_t *id=va_arg(ap,uint64_t *); *id=1000+(unsigned)(fd-100);
    } else {
        unsigned flag=va_arg(ap,unsigned);
        if (fd!=100 || flag!=PERF_IOC_FLAG_GROUP) _exit(95);
        if (MOCK_FAILURE==2) { va_end(ap); errno=EIO; return -1; }
        if (request==PERF_EVENT_IOC_RESET && mock_state==0) mock_state=1;
        else if (request==PERF_EVENT_IOC_ENABLE && mock_state==1) mock_state=2;
        else if (request==PERF_EVENT_IOC_DISABLE && mock_state==2) mock_state=3;
        else _exit(96);
    }
    va_end(ap); return 0;
}
static ssize_t mock_read(int fd, void *buffer, size_t bytes) {
    if (fd!=100 || mock_state!=3 || bytes!=(3+2*mock_count)*8) _exit(97);
    mock_state=0; mock_samples++;
    if (MOCK_FAILURE==3) return 0;
    uint64_t *data=buffer;
    data[0]=mock_count; data[1]=(uint64_t)mock_samples*1000;
    data[2]=(uint64_t)mock_samples*(MOCK_PARTIAL ? 500 : 1000);
    /* Reverse ID order: the application must not assume read order. */
    for (unsigned i=0;i<mock_count;i++) {
        unsigned j=mock_count-1-i;
        data[3+2*i]=j==0 ? (mock_cpu ? 600 : 300) : j==1 ? 100 : j*10;
        data[4+2*i]=1000+j;
    }
    return (ssize_t)bytes;
}
static int mock_close(int fd) { if (fd<99 || fd>=106) _exit(98); return 0; }
