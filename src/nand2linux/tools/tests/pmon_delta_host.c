/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t u64;
#define PERF_HES_UPTODATE 1
struct hw_perf_event { unsigned state; u64 prev_count,period_left; };
struct perf_event;
struct riscv_pmu { u64 (*ctr_read)(struct perf_event *); };
struct perf_event { struct riscv_pmu *pmu; struct hw_perf_event hw; u64 count; };
#define to_riscv_pmu(p) (p)
#define riscv_pmu_ctr_get_width_mask(e) ((void)(e),UINT64_MAX)
#define local64_read(p) (*(p))
#define local64_add(v,p) (*(p)+=(v))
#define local64_sub(v,p) (*(p)-=(v))
static u64 local64_cmpxchg(u64 *p,u64 old,u64 value) {u64 before=*p;if(before==old)*p=value;return before;}
static u64 next;
static u64 counter_read(struct perf_event *e) {(void)e;return next;}
/* ACTUAL_FUNCTIONS */
int main(void) {
    struct riscv_pmu p={counter_read};struct perf_event e={.pmu=&p};
    next=0x100000007ULL;assert(riscv_pmu_event_update(&e)==next && e.count==next);
    e.hw.prev_count=UINT64_MAX-3;next=4;assert(riscv_pmu_event_update(&e)==8);
    e.hw.state=PERF_HES_UPTODATE;next=100;assert(riscv_pmu_event_update(&e)==0);
    puts("PASS actual RV32 full-width delta >=2^32, modulo64 wrap, stopped-updated guard");
}
