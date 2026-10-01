/* CPU-BENCH-01. Single-source Linux benchmark; contract: cpu-benchmark.md. */
#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <stddef.h>
#include <signal.h>
#include <setjmp.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <string.h>
#include <sys/resource.h>

/* BEGIN embedded src/nand2linux/sw/pmon/perf.h; verbatim for single-file Build. */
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
/* END embedded perf.h */

#if defined(__riscv) && __riscv_xlen == 32
#define TARGET 1
#else
#define TARGET 0
#endif
#define NOINLINE __attribute__((noinline))
static volatile uint32_t memory[12288] __attribute__((aligned(4096)));
static volatile uint32_t sink;
static sigjmp_buf escape;
static volatile sig_atomic_t armed, counters = TARGET;
static struct sigaction old_ill;
static const uint32_t repetitions = 1024;
static char output[8192];
static size_t used;
static int failed;
#define REPORT_LIMIT (128u*1024u)
static size_t report_bytes;
static int report_fd=-1;
static uint64_t wall_resolution, cpu_resolution;
static unsigned wall_resolution_valid, cpu_resolution_valid;
/* Modes own the bank exclusively: never mix CSR reads with perf accounting. */
static unsigned mode=1, nr_events;
static uint32_t events[4];
static struct n2l_perf perf;
static const char *const event_names[36]={
 "NONE","CYCLES","INSTRET","IFETCH_WAIT","DATA_HOLD","LOAD_USE_HOLD",
 "MULDIV_HOLD","ATOMIC_HOLD","DATA_ADMISSION_HOLD","BRANCH_REDIRECT","TRAP_ENTRY",
 "INTERRUPT_ENTRY","ICACHE_DEMAND_ACCESS","ICACHE_DEMAND_MISS","ICACHE_REFILL",
 "DCACHE_READ_ACCESS","DCACHE_READ_MISS","DCACHE_WRITE_MISS","DCACHE_REFILL","DCACHE_WRITEBACK",
 "ITLB_ACCESS","ITLB_MISS","DTLB_ACCESS","DTLB_MISS","WALK_ATTEMPT","WALK_ACTIVE","PTE_RETRY",
 "ICACHE_QUEUE_BLOCKED","DCACHE_FILL_BLOCKED","MEM_FETCH_READ","MEM_DATA_READ","MEM_FILL_READ",
 "MEM_WRITE","MEM_BACKPRESSURE","MEM_READ_SERVICE","MEM_WRITE_PENDING"
};
static const char *event_unit(unsigned id) {
    if (id==2) return "instructions";
    if (id==1 || (id>=3 && id<=8) || id==25 || id==27 || id==28 || id>=33) return "cycles";
    if (id==14 || id==18 || id==19 || (id>=29 && id<=32)) return "lines";
    return "occurrences";
}

static void put(const char *s) {
    while (*s) { if (used == sizeof output) { failed = 1; return; } output[used++] = *s++; }
}
/* Small fixed division avoids pulling in generic 64-bit division runtime. */
static uint64_t quotient(uint64_t n, uint64_t divisor, uint64_t *remainder) {
    uint64_t q=0, r=0;
    for (unsigned bit=64;bit--;) {
        unsigned carry=(unsigned)(r>>63);
        r=(r<<1)|((n>>bit)&1);
        if (carry || r>=divisor) { r-=divisor; q|=(uint64_t)1<<bit; }
    }
    *remainder=r; return q;
}
static void number(uint64_t n) {
    char digits[20]; unsigned count = 0;
    do { uint64_t r; n=quotient(n,10,&r); digits[count++]=(char)('0'+r); } while (n);
    while (count) { char s[2] = {digits[--count], 0}; put(s); }
}
static int flush(int fd) {
    size_t offset = 0;
    if (failed || (fd==report_fd && used>REPORT_LIMIT-report_bytes)) return -1;
    if (fd==report_fd) report_bytes+=used;
    while (offset < used) {
        ssize_t n = write(fd, output + offset, used - offset);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        offset += (size_t)n;
    }
    used = 0; return 0;
}
static int error(const char *s, int code) {
    used = 0; failed = 0; put("cpu-bench: "); put(s); put("\n");
    (void)flush(2); return code;
}
static void illegal(int sig) {
    if (armed) { counters = 0; siglongjmp(escape, 1); }
    _exit(128 + sig);
}
static uint64_t counter(unsigned instructions) {
#if TARGET
    uint32_t hi, lo, again;
    if (instructions) {
        do { __asm__ volatile("rdinstreth %0\nrdinstret %1\nrdinstreth %2"
                             : "=&r"(hi), "=&r"(lo), "=&r"(again) :: "memory"); } while (hi != again);
    } else {
        do { __asm__ volatile("rdcycleh %0\nrdcycle %1\nrdcycleh %2"
                             : "=&r"(hi), "=&r"(lo), "=&r"(again) :: "memory"); } while (hi != again);
    }
    return ((uint64_t)hi << 32) | lo;
#else
    (void)instructions; return 0;
#endif
}
static int now(uint64_t *value) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return -1;
    *value = (uint64_t)ts.tv_sec * 1000000000 + (uint32_t)ts.tv_nsec;
    return 0;
}

#if TARGET
#define LOOP(BODY) __asm__ volatile("1:\n" BODY "addi %[n],%[n],-1\nbnez %[n],1b\n" \
    : [n] "+&r"(n), [a] "+&r"(a), [b] "+&r"(b), [c] "+&r"(c), [d] "+&r"(d) \
    : [p] "r"(memory), [x] "r"(1234567u), [y] "r"(17u) : "t0", "memory")
#define KERNEL(NAME,BODY) static NOINLINE uint32_t NAME(uint32_t n) { \
    uint32_t a=1,b=2,c=3,d=4; LOOP(BODY); return a+b+c+d; }
#define FOUR_IND "addi %[a],%[a],1\naddi %[b],%[b],1\naddi %[c],%[c],1\naddi %[d],%[d],1\n"
KERNEL(alu_ind, FOUR_IND FOUR_IND FOUR_IND FOUR_IND)
#define FOUR_DEP "addi %[a],%[a],1\naddi %[a],%[a],1\naddi %[a],%[a],1\naddi %[a],%[a],1\n"
KERNEL(alu_dep, FOUR_DEP FOUR_DEP FOUR_DEP FOUR_DEP)
#define LOAD "lw t0,0(%[p])\n"
#define USE "add %[a],%[a],t0\n"
#define B "addi %[b],%[b],1\n"
#define C "addi %[c],%[c],1\n"
#define D "addi %[d],%[d],1\n"
KERNEL(load0, LOAD USE B C D)
KERNEL(load1, LOAD B USE C D)
KERNEL(load3, LOAD B C D USE)
#define BR_PATHS "addi %[a],%[a],1\njal zero,3f\n2: addi %[a],%[a],1\njal zero,3f\n3:\n"
KERNEL(taken, "beq zero,zero,2f\n" BR_PATHS)
KERNEL(untaken, "bne zero,zero,2f\n" BR_PATHS)
KERNEL(alternating, "andi t0,%[n],1\nbnez t0,2f\n" BR_PATHS)
KERNEL(direct, "jal zero,2f\nnop\n2: addi %[a],%[a],1\n")
static NOINLINE uint32_t indirect(uint32_t n) {
    uint32_t a=10;
    __asm__ volatile("la t0,2f\n1: jalr zero,0(t0)\nnop\n2: addi %0,%0,1\naddi %1,%1,-1\nbnez %1,1b"
                     : "+&r"(a), "+r"(n) :: "t0", "memory");
    return a;
}
KERNEL(multiply, "mul t0,%[x],%[y]\nadd %[a],%[a],t0\n")
KERNEL(divide, "divu t0,%[x],%[y]\nadd %[a],%[a],t0\n")
KERNEL(remain_op, "remu t0,%[x],%[y]\nadd %[a],%[a],t0\n")
/* Same 1024 adds per pass; large body exceeds the 4 KiB instruction cache. */
__asm__(".text\n.balign 16\n.global code_large\n.type code_large,@function\n"
        "code_large:\n.rept 1024\naddi a0,a0,1\n.endr\nret\n.size code_large,.-code_large\n");
extern uint32_t code_large(uint32_t);
static NOINLINE uint32_t code_small(uint32_t a) {
    uint32_t n=1024;
    __asm__ volatile("1: addi %0,%0,1\naddi %1,%1,-1\nbnez %1,1b"
                     : "+r"(a), "+r"(n) :: "memory");
    return a;
}
#else
/* Native validates work/checksums/output only; it is not a timing substitute. */
static NOINLINE uint32_t host(uint32_t n, unsigned kind) {
    volatile uint32_t a=10;
    while (n--) {
        if (kind == 0) a += 16;
        else if (kind == 1) a += memory[0]+3;
        else if (kind == 2) a += 1;
        else if (kind == 3) a += 1234567u*17u;
        else if (kind == 4) a += 1234567u/17u;
        else a += 1234567u%17u;
    }
    return a;
}
#define HOST(NAME,KIND) static uint32_t NAME(uint32_t n) { return host(n,KIND); }
HOST(alu_ind,0) HOST(alu_dep,0) HOST(load0,1) HOST(load1,1) HOST(load3,1)
HOST(alternating,2) HOST(taken,2) HOST(untaken,2) HOST(direct,2) HOST(indirect,2)
HOST(multiply,3) HOST(divide,4) HOST(remain_op,5)
static NOINLINE uint32_t code_small(uint32_t a) {
    volatile uint32_t v=a; for (unsigned i=0;i<1024;i++) v++; return v;
}
static uint32_t code_large(uint32_t a) { return code_small(a); }
#endif

enum { ALTERNATING=12, EMPTY, WARM, CAPACITY, CONFLICT, DIRTY, HISTORY, TLB, CHASE, CODE, GROUPS };
static const char *const names[GROUPS] = {
    "ALU independent", "ALU dependent", "Load-use gap0", "Load-use gap1", "Load-use gap3",
    "Branch taken", "Branch not-taken", "Jump direct", "Jump indirect", "Multiply", "Divide", "Remainder",
    "Branch alternating", "Empty boundary", "Warm reads", "Capacity bytes", "Conflict lines", "Read/store pressure", "History probes", "TLB pages", "Sequential/chase", "Code small/large"
};
static NOINLINE uint32_t empty(uint32_t n) { (void)n; __asm__ volatile("" ::: "memory"); return 10; }
static uint32_t (*const kernels[])(uint32_t) = {
    alu_ind,alu_dep,load0,load1,load3,taken,untaken,direct,indirect,multiply,divide,remain_op,alternating,empty
};
struct result {
    uint64_t ns, cycles, instructions, cpu_ns, voluntary, involuntary, minor, major;
    uint32_t checksum, work;
    unsigned valid, cpu_valid, usage_valid, counter_data;
    struct n2l_perf_sample pm;
};
#define CASES 47
#define WINDOW 31
#define RAW_WINDOW 5
struct statistics {
    uint64_t ns, cycles, instructions, minimum, maximum, recent[WINDOW];
    uint32_t checksum, work, samples, valid;
    struct result raw[RAW_WINDOW];
    uint64_t cpu_ns, voluntary, involuntary, minor, major;
    unsigned cpu_valid, usage_valid;
};
static struct statistics stats[CASES];
static uint64_t low[GROUPS], high[GROUPS], ipc_low[GROUPS], ipc_high[GROUPS];
static unsigned ipc_valid[GROUPS];
static unsigned variants(unsigned g) {
    if (g==CAPACITY) return 4;
    if (g==CONFLICT) return 8;
    if (g==TLB) return 12;
    return g==DIRTY || g==HISTORY || g==CODE || g==CHASE ? 2 : 1;
}
static unsigned parameter(unsigned g, unsigned v) {
    if (g==CAPACITY) return 1024u << v;
    if (g==WARM) return 64;
    if (g==CONFLICT || g==TLB) return v+1;
    return v;
}
static void prepare(void) {
    for (unsigned i=0;i<12288;i++) memory[i]=i+1;
}
static NOINLINE uint32_t work(unsigned g, unsigned v, uint32_t count) {
    uint32_t sum=0, index=0;
    if (g<WARM) return kernels[g](count);
    if (g==CODE) {
        for (uint32_t i=0;i<count;i++) sum = v ? code_large(sum) : code_small(sum);
        return sum;
    }
    if (g==CHASE) {
        for (uint32_t i=0;i<count;i++) {
            uint32_t next=memory[index]; sum+=next;
            index=v ? next : ((index+1)&1023);
        }
        return sum;
    }
    /* 7 references/history: A B C D (A or D) E A. Cyclic probe, not victim proof. */
    static const unsigned char history[2][7]={{0,1,2,3,0,4,0},{0,1,2,3,3,4,0}};
    unsigned limit = g==WARM ? 4 : g==CAPACITY ? parameter(g,v)/16 :
                     g==CONFLICT || g==TLB ? v+1 : g==HISTORY ? 7 : 512;
    for (uint32_t i=0;i<count;i++) {
        unsigned at;
        if (g==TLB) at=index*1024+index*4;
        else if (g==CONFLICT) at=index*256;
        else if (g==HISTORY) at=history[v][index]*256;
        else at=index*4;
        uint32_t value=memory[at];
        if (g==DIRTY && v) memory[at]=value+1;
        sum += value;
        if (++index==limit) index=0;
    }
    return sum;
}
/* This exact envelope is also compiled by the ideal-memory reference. */
static NOINLINE void measured_work(unsigned g, unsigned v, uint32_t count, struct result *r) {
    uint64_t c0=0, i0=0;
    if (counters) { armed=1; c0=counter(0); i0=counter(1); armed=0; }
    __asm__ volatile("" ::: "memory");
    r->checksum=work(g,v,count);
    __asm__ volatile("" ::: "memory");
    if (counters) { armed=1; r->instructions=counter(1)-i0; r->cycles=counter(0)-c0; armed=0; }
    armed=0;
}
/* Unsupported accounting is data absence, all other API failures are errors. */
static int unsupported(void) { return errno==EINVAL || errno==ENOSYS || errno==ENOTSUP; }
static int cpu_time(uint64_t *value) {
    struct timespec ts;
    if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&ts)) return unsupported() ? 0 : -1;
    *value=(uint64_t)ts.tv_sec*1000000000+(uint32_t)ts.tv_nsec;
    return 1;
}
static int usage(struct rusage *u) {
    if (getrusage(RUSAGE_SELF,u)) return unsupported() ? 0 : -1;
    return 1;
}
static int resolution(clockid_t id,uint64_t *value,unsigned *valid) {
    struct timespec ts;
    if (clock_getres(id,&ts)) { *valid=0; return unsupported() ? 0 : -1; }
    *value=(uint64_t)ts.tv_sec*1000000000+(uint32_t)ts.tv_nsec; *valid=1; return 0;
}
static int measure(unsigned g, unsigned v, struct result *r) {
    uint64_t start, stop, cpu0=0, cpu1=0;
    struct rusage u0, u1;
    uint32_t count = g==CODE ? repetitions/32 : repetitions;
    /* Even denied end snapshots discard and rerun the whole case. */
    (void)sigsetjmp(escape,1);
    armed=0;
    prepare();
    if (g==CHASE) for (unsigned i=0;i<1024;i++) memory[i]=(i+17)&1023;
    sink=work(g,v,count);
    memset(r,0,sizeof *r);
    r->work=g==EMPTY ? 0 : count; r->valid=(unsigned)counters; r->counter_data=r->valid;
    int us0=usage(&u0), cp0=cpu_time(&cpu0);
    if (us0<0 || cp0<0 || now(&start)) return -1;
    if (mode && n2l_perf_start(&perf)) return -1;
    measured_work(g,v,count,r);
    if (mode) {
        if (n2l_perf_stop(&perf,&r->pm)) return -1;
        r->counter_data=1; r->valid=(unsigned)r->pm.complete;
        r->cycles=r->pm.value[0]; r->instructions=r->pm.value[1];
    }
    if (now(&stop) || stop<start) return -1;
    int cp1=cpu_time(&cpu1), us1=usage(&u1);
    if (cp1<0 || us1<0) return -1;
    r->cpu_valid=(unsigned)(cp0 && cp1);
    if (r->cpu_valid) {
        if (cpu1<cpu0) return -1;
        r->cpu_ns=cpu1-cpu0;
    }
    r->usage_valid=(unsigned)(us0 && us1);
    if (r->usage_valid) {
        if (u1.ru_nvcsw<u0.ru_nvcsw || u1.ru_nivcsw<u0.ru_nivcsw ||
            u1.ru_minflt<u0.ru_minflt || u1.ru_majflt<u0.ru_majflt) return -1;
        r->voluntary=(uint64_t)(u1.ru_nvcsw-u0.ru_nvcsw);
        r->involuntary=(uint64_t)(u1.ru_nivcsw-u0.ru_nivcsw);
        r->minor=(uint64_t)(u1.ru_minflt-u0.ru_minflt);
        r->major=(uint64_t)(u1.ru_majflt-u0.ru_majflt);
    }
    r->ns=stop-start; sink=r->checksum;
    return 0;
}
static void metric(uint64_t n, unsigned valid) { if (valid) number(n); else put("N/A"); }
static void accumulate(struct statistics *s,const struct result *r) {
    if (!s->samples || r->ns<s->minimum) s->minimum=r->ns;
    if (!s->samples || r->ns>s->maximum) s->maximum=r->ns;
    s->recent[s->samples%WINDOW]=r->ns;
    s->raw[s->samples%RAW_WINDOW]=*r;
    s->cpu_ns+=r->cpu_ns; s->voluntary+=r->voluntary; s->involuntary+=r->involuntary;
    s->minor+=r->minor; s->major+=r->major;
    s->cpu_valid+=r->cpu_valid; s->usage_valid+=r->usage_valid;
    s->samples++; s->ns+=r->ns; s->cycles+=r->cycles; s->instructions+=r->instructions;
    s->valid+=r->valid; s->checksum=r->checksum; s->work=r->work;
}
static uint64_t median(const struct statistics *s) {
    uint64_t sorted[WINDOW]; unsigned n=s->samples<WINDOW ? s->samples : WINDOW;
    for (unsigned i=0;i<n;i++) {
        unsigned j=i;
        while (j && sorted[j-1]>s->recent[i]) { sorted[j]=sorted[j-1]; j--; }
        sorted[j]=s->recent[i];
    }
    return sorted[n/2];
}
static uint64_t ratio(uint64_t numerator,uint64_t denominator) {
    uint64_t rest;
    return quotient(numerator*1000,denominator,&rest);
}
static void fixed(uint64_t milli,unsigned valid) {
    if (!valid) { put("N/A"); return; }
    uint64_t frac;
    number(quotient(milli,1000,&frac)); put(".");
    unsigned f=(unsigned)frac;
    char digits[4]={(char)('0'+f/100),(char)('0'+f/10%10),(char)('0'+f%10),0};
    put(digits);
}
static void screen_ipc(uint64_t milli,unsigned valid) {
    if (valid && milli>999999) put(">999.999"); else fixed(milli,valid);
}
static void screen_ns(uint64_t ns) {
    if (ns>999999999999ULL) put(">999999999999"); else number(ns);
}
static unsigned available(const struct statistics *s) {
    return s->valid==s->samples && s->cycles && s->instructions<=UINT64_MAX/1000 && s->cycles<=UINT64_MAX/1000;
}
static void detail(unsigned g,unsigned v,const struct statistics *s) {
    put(names[g]); put(" variant="); number(v); put(" param="); number(parameter(g,v));
    put("\n  samples="); number(s->samples); put(" work/sample="); number(s->work);
    put(" checksum/sample="); number(s->checksum);
    put("\n  ns total/min/median_recent31/max="); number(s->ns); put("/"); number(s->minimum);
    put("/"); number(median(s)); put("/"); number(s->maximum);
    put("\n  median_retained="); number(s->samples<WINDOW ? s->samples : WINDOW);
    put("\n  cycles_total="); metric(s->cycles,s->valid==s->samples);
    put(" instret_total="); metric(s->instructions,s->valid==s->samples);
    unsigned valid=available(s);
    put("\n  IPC="); fixed(valid ? ratio(s->instructions,s->cycles) : 0,valid);
    put(" cycles/work="); fixed(valid && s->work ? ratio(s->cycles,(uint64_t)s->samples*s->work) : 0,valid && s->work);
    put("\n");
}
static int raw_detail(int fd,unsigned g,unsigned v,const struct statistics *s) {
    unsigned retained=s->samples<RAW_WINDOW ? s->samples : RAW_WINDOW;
    put("  raw_retained="); number(retained); put(" total="); number(s->samples);
    put(" dropped="); number(s->samples-retained);
    put(" cpu_ns_total="); metric(s->cpu_ns,s->cpu_valid==s->samples);
    put(" switches_vol/invol_total="); metric(s->voluntary,s->usage_valid==s->samples);
    put("/"); metric(s->involuntary,s->usage_valid==s->samples);
    put(" faults_minor/major_total="); metric(s->minor,s->usage_valid==s->samples);
    put("/"); metric(s->major,s->usage_valid==s->samples); put("\n");
    if (flush(fd)) return -1;
    for (unsigned seq=s->samples-retained;seq<s->samples;seq++) {
        const struct result *r=&s->raw[seq%RAW_WINDOW];
        put("raw,"); number(g); put(","); number(v); put(","); number(seq+1);
        put(","); number(r->ns); put(","); metric(r->cycles,r->counter_data);
        put(","); metric(r->instructions,r->counter_data); put(",");
        unsigned valid=r->valid && r->cycles && r->instructions<=UINT64_MAX/1000;
        fixed(valid ? ratio(r->instructions,r->cycles) : 0,valid);
        put(","); metric(r->cpu_ns,r->cpu_valid);
        put(","); metric(r->voluntary,r->usage_valid); put(","); metric(r->involuntary,r->usage_valid);
        put(","); metric(r->minor,r->usage_valid); put(","); metric(r->major,r->usage_valid);
        put(","); number(r->checksum);
        put(","); put(r->valid ? "complete" : r->counter_data ? "partial" : "unavailable");
        put(","); metric(r->pm.enabled,mode && r->counter_data);
        put(","); metric(r->pm.running,mode && r->counter_data);
        for (unsigned i=0;i<4;i++) { put(","); metric(r->pm.value[2+i],mode && r->counter_data && i<nr_events); }
        put("\n");
        if (flush(fd)) return -1;
    }
    return 0;
}
static unsigned decimal(const char *p) {
    unsigned n=0; if (!*p) return 0;
    for (;*p;p++) { if (*p<'0'||*p>'9'||n>900) return 0; n=n*10+(unsigned)(*p-'0'); }
    return n;
}
static int parse_events(const char *p) {
    if (!*p || !mode) return -1;
    while (*p) {
        unsigned id=0;
        if (nr_events==4 || *p<'0' || *p>'9') return -1;
        while (*p>='0' && *p<='9') { id=id*10+(unsigned)(*p++-'0'); if (id>35) return -1; }
        if (!id) return -1;
        for (unsigned i=0;i<nr_events;i++) if (events[i]==id) return -1;
        events[nr_events++]=id;
        if (!*p) break;
        if (*p++!=',' || !*p) return -1;
    }
    return 0;
}
int main(int argc,char **argv) {
    const char *path=argc>1 ? argv[1] : "/tmp/cpu-bench.txt";
    struct sigaction action;
    struct result r={0};
    int fd, status=0;
    const char *profile=argc>2 ? argv[2] : "1m";
    unsigned duration=0, budget=0, samples=0;
    uint64_t beginning, elapsed=0, longest=0, previous;
    if (now(&beginning) || resolution(CLOCK_MONOTONIC,&wall_resolution,&wall_resolution_valid) ||
        resolution(CLOCK_PROCESS_CPUTIME_ID,&cpu_resolution,&cpu_resolution_valid)) return error("clock failed",1);
    if (!strcmp(profile,"1m")) duration=60;
    else if (!strcmp(profile,"5m")) duration=300;
    else if (!strcmp(profile,"15m")) duration=900;
    else if (strcmp(profile,"smoke")) return error("profile must be smoke,1m,5m,15m",2);
    if (argc>4) {
        if (!strcmp(argv[4],"csr")) mode=0;
        else if (!strcmp(argv[4],"task")) mode=1;
        else if (!strcmp(argv[4],"cpu")) mode=2;
        else return error("mode must be csr,task,cpu",2);
    }
    if (argc>5 && parse_events(argv[5])) return error("raw events need 1..4 distinct IDs 1..35 in task/cpu mode",2);
    if (duration) {
        budget=argc>3 ? decimal(argv[3]) : 0;
        if (budget<3 || budget>duration) return error("timed profile requires remaining run seconds 3..profile",2);
    } else if (argc>3 && (argc<5 || strcmp(argv[3],"0"))) return error("explicit smoke mode requires budget placeholder 0",2);
    if (argc>6 || !*path || strlen(path)>60) return error("usage: cpu-bench [new-report-path] [smoke|1m|5m|15m] [remaining-seconds [csr|task|cpu [IDs]]]",2);
    for (const char *p=path;*p;p++)
        if (!((*p>='a'&&*p<='z')||(*p>='A'&&*p<='Z')||(*p>='0'&&*p<='9')||*p=='/'||*p=='.'||*p=='_'||*p=='-'))
            return error("report path needs safe ASCII letters/digits/./_/-",2);
    if (*path=='-') return error("report path must not start with -",2);
    memset(&action,0,sizeof action); action.sa_handler=illegal; sigemptyset(&action.sa_mask);
    if (sigaction(SIGILL,&action,&old_ill)) return error("signal setup failed",1);
    fd=open(path,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);
    if (fd<0) { (void)sigaction(SIGILL,&old_ill,0); return error("report exists or cannot create",1); }
    report_fd=fd;
    if (mode) {
        counters=0;
        if (n2l_perf_open(&perf,mode==2,events,nr_events)) {
            int saved=errno;
            put("PERF_UNAVAILABLE open errno="); number((unsigned)saved); put("; no CSR fallback\n");
            (void)flush(fd); (void)close(fd); (void)sigaction(SIGILL,&old_ill,0);
            return error("perf group unavailable; report records errno",1);
        }
    }
    put("CPU benchmark v2; sequential; seed=index+1; no measured console/report writes\n");
    put(TARGET ? "RV32 controlled kernels\n" : "NATIVE FUNCTIONAL ONLY: not target timing\n");
    put("Counter mode="); put(mode==1 ? "task+kernel/firmware" : mode==2 ? "CPU0-wide" : "legacy CSR hardware-wide");
    put("\n");
    for (unsigned i=0;i<nr_events;i++) {
        put("event"); number(i); put(" id="); number(events[i]); put(" name="); put(event_names[events[i]]);
        put(" unit="); put(event_unit(events[i])); put("\n");
    }
    put(mode ? "Perf exclusive pinned group; no excludes; no concurrent CSR reads.\n" :
        "CSR counters: hardware-wide, kernel/interrupt/other work included; not task IPC.\n");
    put(
        "ns includes control/read/call overhead; counters have boundary overhead; no subtraction.\n"
        "Pressure probes: only selected named perf events are measured; no inferred victims.\n"
        "Cache 16B lines,64 sets,4 ways; congruent stride=1024B. TLB=8 fully associative.\n"
        "TLB 4096B pages +16B/page set spread; physical colors not established.\n"
        "Capacity params=bytes; conflict=lines; TLB=pages; others=variant.\n"
        "Store v0=read-only,v1=read+dirty; histories ABCDAEA/ABCDDEA.\n"
        "Code v0=loop,v1=4100B unrolled; both 1024 adds/pass; loop overhead differs.\n"
        "ALU pairs=16 adds/iter; loads=1 load+use+3 adds; conditional=branch+add+jump; jumps=jump+add.\n"
        "Alternating branches add parity instruction; both outcomes per sample.\n"
        "Sequential/chase v0/v1: same 1024-word permutation, next=(index+17)%1024.\n"
        "M ops: unsigned operands 1234567,17; operation+accumulate/iter.\n"
        "Memory=1 access/iter, dirty adds 1 store; cyclic indices, partial final lap.\n"
        "Init stores then warmup before each case; not clean-cache preparation.\n"
        "Store footprint=8192B exceeds4KiB; pressure does not prove writeback.\n"
        "Code loop overhead/fetch/prefetch/pages confound pure I-cache attribution.\n"
        "No claim of monotonic 4-way or 8-entry knee; other traffic competes.\n"
        "Empty boundary is overhead context, not exact subtractive correction.\n");
    put("CSR nesting: rusage > processCPU > wall > cycle > instret > work.\n"
        "Perf nesting: rusage > processCPU > wall > group enable/work/disable/read.\n"
        "Perf requires qualified coherent-group kernel/firmware, not stock sequential snapshots.\n"
        "Health and stopped reads are outside hardware counting, inside wall/accounting.\n"
        "Group enable/disable overhead stays counted; empty control is not subtracted.\n"
        "Task includes scheduled task+kernel/firmware/interrupts; CPU0 includes all tasks.\n"
        "Perf enabled/running are interval accounting times; task times exclude offCPU.\n"
        "Partial/zero-running raw counts retained, IPC N/A; no scaling or deschedule inference.\n"
        "Raw events count enabled edges, including in-flight/speculative work; not transaction ownership.\n"
        "End order reverses start; CPU/rusage include clock/API overhead outside wall.\n"
        "Process CPU includes this single-threaded task user+system time; not IRQ attribution.\n"
        "Switch/fault deltas show observed outer-interval events, not their cycle cost.\n"
        "Zero switches does not exclude interrupts; coarse/zero CPU deltas are retained.\n"
        "Raw retention=last5/case in chronological order; no quiet-sample filtering.\n"
        "All totals/min/max use all samples; median uses last31 wall samples, not raw5.\n"
        "Raw IPC=selected-scope instret/cycles, truncated3dp, never CPU-time corrected.\n"
        "raw,group,variant,sequence,wall_ns,cycles,instret,ipc,cpu_ns,nvcsw,nivcsw,minflt,majflt,checksum,counter_status,enabled_ns,running_ns,event0,event1,event2,event3\n");
    put("clock_resolution_ns wall="); metric(wall_resolution,wall_resolution_valid);
    put(" processCPU="); metric(cpu_resolution,cpu_resolution_valid);
    put(" rusage_switch_fault=integer_events report_limit_bytes="); number(REPORT_LIMIT); put("\n");
    put("Profile="); put(profile); put(" requested total seconds="); number(duration); put(" run budget seconds="); number(budget);
    put(" caller-supplied setup allowance seconds="); number(duration-budget);
    put("\nGuest does not measure copy; host must time Copy start through summary.\n"
        "Same work/sample in every profile. Median is recent <=31 samples;\n"
        "min/max/totals include all samples; spread is not statistical confidence.\n");
    if (flush(fd)) status=1;
    previous=beginning;
    while (!status) {
        unsigned index=0;
        for (unsigned g=0;g<GROUPS && !status;g++) {
            for (unsigned v=0;v<variants(g);v++,index++) {
                if (measure(g,v,&r)) {
                    int saved=errno; put("MEASUREMENT_ERROR group="); number(g); put(" variant="); number(v);
                    put(" errno="); number((unsigned)saved); put("\n"); status=1; break;
                }
                if (stats[index].samples && stats[index].checksum!=r.checksum) { status=1; break; }
                accumulate(&stats[index],&r);
            }
        }
        uint64_t current;
        if (now(&current) || current<previous) { status=1; break; }
        uint64_t suite=current-previous;
        if (suite>longest) longest=suite;
        previous=current; elapsed=current-beginning; samples++;
        if (!duration) break;
        if (elapsed>(uint64_t)(budget-2)*1000000000) { status=3; break; }
        if (samples==0xffffffffu) { status=3; break; }
        if (elapsed+2*longest>(uint64_t)(budget-2)*1000000000) break;
    }
    unsigned index=0;
    for (unsigned g=0;g<GROUPS;g++) {
        ipc_valid[g]=1;
        for (unsigned v=0;v<variants(g);v++) {
            struct statistics *s=&stats[index++];
            if (!s->samples) continue;
            unsigned valid=available(s);
            uint64_t ipc=valid ? ratio(s->instructions,s->cycles) : 0;
            if (!valid) ipc_valid[g]=0;
            if (!v || ipc<ipc_low[g]) ipc_low[g]=ipc;
            if (!v || ipc>ipc_high[g]) ipc_high[g]=ipc;
            uint64_t ns=median(s);
            if (!v || ns<low[g]) low[g]=ns;
            if (!v || ns>high[g]) high[g]=ns;
            detail(g,v,s);
            if (raw_detail(fd,g,v,s)) { status=1; break; }
        }
        if (flush(fd)) status=1;
    }
    put(status ? "OVERRUN/INCOMPLETE\n" : "MEASUREMENTS_RECORDED suites=");
    number(samples); put(" guest pre-report ns="); number(elapsed);
    put("\nFinal success requires exit 0 and host copy-through-summary timing.\n");
    if (flush(fd)) status=1;
    if (mode && n2l_perf_close(&perf)) status=1;
    if (close(fd)) status=1;
    if (sigaction(SIGILL,&old_ill,0)) status=1;
    if (status==1) return error("measurement/report failed; partial report may remain",1);
    uint64_t before_summary;
    if (now(&before_summary)) return error("clock failed",1);
    if (duration && before_summary-beginning>(uint64_t)budget*1000000000) status=3;
    put("\033[2J\033[HCPU benchmark: aggregate IPC | median ns (sweeps=min..max)\n");
    put(TARGET ? (mode==1 ? "RV32; task + kernel IPC; details in report\n" : mode==2 ?
        "RV32; whole CPU0 IPC; details in report\n" : "RV32; CSR hardware-wide IPC; details in report\n") :
        "NATIVE FUNCTIONAL ONLY; not target performance evidence\n");
    for (unsigned g=0;g<GROUPS;g++) {
        if (g==ALTERNATING) continue;
        put(names[g]); put(": "); screen_ipc(ipc_low[g],ipc_valid[g]);
        if (variants(g)>1) { put(".."); screen_ipc(ipc_high[g],ipc_valid[g]); }
        put(" | "); screen_ns(low[g]);
        if (variants(g)>1) { put(".."); screen_ns(high[g]); }
        if (g==5) { put(" altIPC="); screen_ipc(ipc_low[ALTERNATING],ipc_valid[ALTERNATING]); }
        put("\n");
    }
    put("Guest before summary ns="); number(before_summary-beginning); put("\n");
    put("Suites="); number(samples); put(" profile="); put(profile);
    put(status ? " OVERRUN\nSaved: " : " MEASURED\nSaved: "); put(path);
    put("\nless "); put(path); put("\n");
    if (flush(1)) return error("output failed",1);
    uint64_t finished;
    if (now(&finished)) return error("final clock failed",1);
    if (duration && finished-beginning>(uint64_t)budget*1000000000)
        return error("guest budget exceeded; host total still needs measurement",3);
    return status;
}
