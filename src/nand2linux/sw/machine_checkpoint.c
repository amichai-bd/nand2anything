#include "csr.h"

extern void trap_entry(void);
extern volatile uint32_t signature[8];

/* A small ABI-using program; generated ELF/image/map remain in workdir. */
void checkpoint(void)
{
    volatile int32_t left = -37;
    volatile int32_t right = 5;
    int32_t product = left * right;
    int32_t quotient = left / right;
    int32_t remainder = left % right;
    n2l_csr_write(mtvec, (uint32_t)trap_entry);
    n2l_csr_write(mstatus, 8);
    n2l_csr_write(mscratch, 0x55);
    uint32_t old = n2l_csr_read_set(mscratch, 0xa0);
    n2l_csr_clear(mscratch, 0x0f);
    uint32_t scratch = n2l_csr_read(mscratch);
    __asm__ volatile ("ecall" ::: "memory");
    __asm__ volatile ("fence.i" ::: "memory");
    signature[4] = (uint32_t)product;
    signature[5] = (uint32_t)quotient;
    signature[6] = (uint32_t)remainder;
    signature[7] = n2l_csr_read(mstatus);
    signature[0] = product == -185 && quotient == -7 && remainder == -2 &&
        old == 0x55 && scratch == 0xf0 && signature[1] == 11 && signature[3] == 0
        ? 0x61c0ffee : 0xbad00061;
    for (;;) __asm__ volatile ("j .");
}
