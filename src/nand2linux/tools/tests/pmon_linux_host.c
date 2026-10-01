/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#define SBI_EXT_PMU 0x504d55
#define SBI_EXT_PMU_COUNTER_STOP 2
#define SBI_EXT_PMU_COUNTER_START 3
#define SBI_EXT_PMU_COUNTER_CFG_MATCH 4
#define SBI_ERR_ALREADY_STOPPED -8
#define SBI_PMU_STOP_FLAG_RESET 1
#define SBI_PMU_CFG_FLAG_SKIP_MATCH 1
#define SBI_PMU_CFG_FLAG_CLEAR_VALUE 2
#define CONFIG_32BIT 1
#define IS_ENABLED(x) (x)
#define BIT(x) (1UL<<(x))
#define WRITE_ONCE(x,y) ((x)=(y))
#define READ_ONCE(x) (x)
#define this_cpu_ptr(x) (x)
#define local64_set(p,v) (*(p)=(v))
#define pr_err(...) ((void)0)
struct pmu { int dummy; };
struct hw_perf_event { int idx; unsigned flags; uint64_t config, event_base, prev_count; };
struct perf_event { struct pmu *pmu; struct hw_perf_event hw; };
struct n2l_pmu_batch { unsigned long desired; bool disabled; } n2l_batch;
static bool n2l_pmu_fault, n2l_coherent;
#define SYSCTL_NO_USER_ACCESS 0
#define SYSCTL_USER_ACCESS 1
#define PERF_EVENT_FLAG_NO_USER_ACCESS BIT(0)
#define PERF_EVENT_FLAG_USER_ACCESS BIT(1)
#define PERF_EVENT_FLAG_LEGACY BIT(2)
static int sysctl_perf_user_access;
struct sbiret { long error,value; };
static unsigned long hw_running;
static int starts,stops,prepares,fail_op;
static struct sbiret sbi_ecall(unsigned ext,unsigned op,unsigned base,unsigned long mask,unsigned flags,uint64_t a,uint64_t b,uint64_t c) {
    (void)a;(void)b;(void)c;assert(ext==SBI_EXT_PMU);
    if ((int)op==fail_op) return (struct sbiret){-1,0};
    if(op==SBI_EXT_PMU_COUNTER_STOP) {hw_running&=~(mask<<base);stops++;}
    if(op==SBI_EXT_PMU_COUNTER_START) {assert(!(hw_running&(mask<<base)));hw_running|=mask<<base;starts++;}
    if(op==SBI_EXT_PMU_COUNTER_CFG_MATCH) {assert(flags==3 && mask==1 && !(hw_running&BIT(base)));prepares++;return(struct sbiret){0,base};}
    return(struct sbiret){0,0};
}
/* ACTUAL_FUNCTIONS */
int main(void) {
    struct pmu pmu={0}; struct perf_event a={.pmu=&pmu,.hw.idx=0},b={.pmu=&pmu,.hw.idx=2};
    for (sysctl_perf_user_access=0;sysctl_perf_user_access<3;sysctl_perf_user_access++) {
        n2l_coherent=true;a.hw.flags=0;pmu_sbi_event_init(&a);
        assert(a.hw.flags==PERF_EVENT_FLAG_NO_USER_ACCESS);
    }
    n2l_coherent=false;sysctl_perf_user_access=1;a.hw.flags=0;pmu_sbi_event_init(&a);
    assert(a.hw.flags==PERF_EVENT_FLAG_USER_ACCESS);
    n2l_pmu_disable(&pmu); n2l_ctr_start(&a); n2l_ctr_start(&b);
    assert(starts==0 && prepares==2 && n2l_batch.desired==5);
    n2l_pmu_enable(&pmu); assert(starts==1 && hw_running==5);
    n2l_pmu_disable(&pmu);assert(stops==1 && !hw_running);
    n2l_ctr_stop(&a,1);n2l_ctr_stop(&b,1);n2l_pmu_enable(&pmu);assert(starts==1);
    /* Core failed group allocation rolls prepared members out before enable. */
    n2l_pmu_disable(&pmu);n2l_ctr_start(&a);n2l_ctr_stop(&a,1);n2l_pmu_enable(&pmu);
    assert(starts==1 && !hw_running && !n2l_pmu_fault);
    /* Unrelated already running event remains in desired mask. */
    n2l_batch.desired=8;hw_running=8;n2l_pmu_disable(&pmu);n2l_ctr_start(&a);
    n2l_ctr_stop(&a,1);n2l_pmu_enable(&pmu);assert(hw_running==8);
    n2l_pmu_disable(&pmu);fail_op=SBI_EXT_PMU_COUNTER_CFG_MATCH;n2l_ctr_start(&a);
    assert(n2l_pmu_fault && n2l_batch.desired==0 && !hw_running);
    int before=starts;n2l_pmu_enable(&pmu);assert(starts==before);
    /* Sticky failure also prevents future preparation. */
    fail_op=0;n2l_ctr_start(&b);assert(starts==before && !hw_running);
    /* START failure: no unqualified running interval or future resume. */
    n2l_pmu_fault=false;n2l_batch.desired=5;n2l_batch.disabled=true;hw_running=0;
    fail_op=SBI_EXT_PMU_COUNTER_START;n2l_pmu_enable(&pmu);
    assert(n2l_pmu_fault && n2l_batch.desired==0 && !hw_running);
    /* STOP can fail in hardware: sticky error is visible even if best-effort
     * stopping also fails; never pretend these values are valid. */
    n2l_pmu_fault=false;n2l_batch.desired=5;hw_running=5;
    fail_op=SBI_EXT_PMU_COUNTER_STOP;n2l_pmu_disable(&pmu);
    before=starts;n2l_pmu_enable(&pmu);assert(n2l_pmu_fault && starts==before);
    /* Mapping release failure also poisons campaign and prevents resume. */
    n2l_pmu_fault=false;n2l_batch.desired=5;n2l_batch.disabled=true;hw_running=0;
    n2l_ctr_stop(&a,SBI_PMU_STOP_FLAG_RESET);
    assert(n2l_pmu_fault && n2l_batch.desired==0);n2l_pmu_enable(&pmu);assert(starts==before);
    puts("PASS actual Linux group batching, partial rollback, unrelated event, visible sticky failure");
}
