/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t u64;
#define CONFIG_32BIT 1
#define IS_ENABLED(x) (x)
static unsigned cursor;
static const unsigned sequence[]={0,0xffffffff,1,1,3,1};
static unsigned long riscv_pmu_ctr_read_csr(unsigned csr) {
    assert(cursor<6);assert(csr==((cursor%3)==1?0xc00:0xc80));return sequence[cursor++];
}
static u64 read_value(void) {
    struct { unsigned csr; } info={0xc00};u64 val=0;
/* ACTUAL_FUNCTIONS */
    return val;
}
int main(void) {assert(read_value()==0x100000003ULL && cursor==6);puts("PASS actual RV32 high-low-high carry retry");}
