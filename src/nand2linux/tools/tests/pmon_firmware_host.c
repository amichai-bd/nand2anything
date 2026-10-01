/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#define __riscv_xlen 32
#define BITS_PER_LONG 32
#define SBI_PMU_HW_CTR_MAX 32
#define SBI_HART_PRIV_VER_1_11 11
#define SBI_HART_EXT_SSCOFPMF 1
#define SBI_PMU_EVENT_TYPE_FW 3
#define SBI_PMU_START_FLAG_SET_INIT_VALUE 1
#define SBI_PMU_STOP_FLAG_RESET 1
#define SBI_PMU_EVENT_IDX_INVALID 0xffffffffu
#define SBI_PMU_FW_PLATFORM 0xffff
#define SBI_EINVAL -3
#define SBI_EALREADY_STARTED -7
#define SBI_EALREADY_STOPPED -8
#define CSR_MCOUNTINHIBIT 0x320
#define CSR_MCYCLE 0xb00
#define CSR_MCYCLEH 0xb80
#define CSR_INSTRET 0xc02
#define CSR_CYCLE 0xc00
#define for_each_set_bit(i, mask, limit) for ((i)=0; (i)<(int)(limit); ++(i)) if (*(mask) & (1UL<<(i)))
struct sbi_scratch { int dummy; } fake_scratch;
struct sbi_pmu_hart_state { uint32_t active_events[32]; uint64_t fw_counters_data[16]; } state;
static unsigned num_hw_ctrs=7, total_ctrs=23;
static void *pmu_dev;
static unsigned long inhibited=0x7d;
static uint64_t counters[7];
static unsigned boundaries, writes;
#define sbi_scratch_thishart_ptr() (&fake_scratch)
#define pmu_thishart_state_ptr() (&state)
#define sbi_hart_priv_version(p) ((void)(p),11)
#define sbi_hart_has_extension(p,e) ((void)(p),(void)(e),0)
static int sbi_fls(unsigned long x) { return x ? 63-__builtin_clzl(x) : -1; }
static unsigned long csr_read(unsigned n) { assert(n==CSR_MCOUNTINHIBIT); return inhibited; }
static void csr_write(unsigned n,unsigned long x) { assert(n==CSR_MCOUNTINHIBIT); inhibited=x; boundaries++; }
static void csr_write_num(unsigned n,unsigned long x) {
    unsigned i=(n&0x7f); assert(i<7); assert(inhibited&(1UL<<i)); writes++;
    if (n>=CSR_MCYCLEH) counters[i]=(counters[i]&0xffffffffu)|((uint64_t)(uint32_t)x<<32);
    else counters[i]=(counters[i]&0xffffffff00000000ULL)|(uint32_t)x;
}
static int pmu_ctr_validate(struct sbi_pmu_hart_state *p,unsigned i,uint32_t *code) {
    *code=0; return i>=7 || i==1 || p->active_events[i]==SBI_PMU_EVENT_IDX_INVALID ? -3 : 0;
}
#define pmu_ctr_start_fw(p,i,e,d,v,u) ((void)(p),(void)(i),(void)(e),(void)(d),(void)(v),(void)(u),assert(!"unexpected firmware fallback"),-3)
#define pmu_ctr_start_hw(...) (assert(!"unexpected hardware fallback"),-3)
#define pmu_ctr_stop_fw(...) (assert(!"unexpected firmware fallback"),-3)
#define pmu_ctr_stop_hw(...) (assert(!"unexpected hardware fallback"),-3)
#define pmu_reset_hw_mhpmevent(i) ((void)(i))
/* ACTUAL_FUNCTIONS */
int main(void) {
    const unsigned mask=0x7d;
    for(unsigned i=0;i<7;i++) state.active_events[i]=1;
    /* Every RV32 half-write stopped, only one resume boundary. */
    assert(sbi_pmu_ctr_start(0,mask,1,0x12345678ffffffffULL)==0);
    assert(boundaries==1 && writes==18 && inhibited==0);
    for(unsigned i=0;i<7;i++) if(mask&(1u<<i)) assert(counters[i]==0x12345678ffffffffULL);
    unsigned saved=writes; assert(sbi_pmu_ctr_start(0,mask,1,0)==-7); assert(writes==saved && boundaries==1);
    assert(sbi_pmu_ctr_stop(0,mask,0)==0); assert(boundaries==2 && inhibited==mask);
    /* Invalid member: no half initialization or unintended boundary. */
    state.active_events[6]=SBI_PMU_EVENT_IDX_INVALID;
    assert(sbi_pmu_ctr_start(0,mask,1,0)==-3); assert(writes==saved && boundaries==2);
    state.active_events[6]=1;
    /* An unrelated active counter remains running at a subset boundary. */
    inhibited=0x75;
    assert(sbi_pmu_ctr_start(0,0x5,1,9)==0); assert(inhibited==0x70);
    assert(sbi_pmu_ctr_stop(0,0x5,0)==0); assert(inhibited==0x75);
    assert(sbi_pmu_ctr_stop(3,1,1)==0); assert(state.active_events[3]==SBI_PMU_EVENT_IDX_INVALID);
    puts("PASS actual firmware group boundaries, stopped halves, invalid group, unrelated preservation");
}
