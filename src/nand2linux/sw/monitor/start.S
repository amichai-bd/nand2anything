/* nand2linux bring-up monitor entry (issue #171). The boot ROM's `G` command
 * jumps here (N2L_FIRMWARE_BASE, a0 = mhartid, a1 = DTB pointer, both
 * ignored) with every loaded line visible through the caches and the
 * I-cache swept. Set up the stack at the top of the monitor region, park
 * traps on the handler below, clear .bss and run monitor_main, which never
 * returns. Contract: wiki/src/nand2linux/monitor/HAS.md "Placement". */

#include <n2l/memory_map.h>

    .section .text.start, "ax"
    .global _start
    .type _start, @function

_start:
    la   sp, __stack_top
    la   t0, monitor_trap_entry
    csrw mtvec, t0
    la   t0, __bss_start
    la   t1, __bss_end
1:  bgeu t0, t1, 2f
    sw   zero, 0(t0)
    addi t0, t0, 4
    j    1b
2:  call monitor_main
3:  j    3b

    .size _start, . - _start

/* Trap entry (direct mode). A machine timer interrupt parks mtimecmp at its
 * reset value (all ones, so the level drops), counts itself in
 * monitor_timer_irqs and returns; the `clint` check reads that counter.
 * Anything else is reported by monitor_trap (C) which never returns. */
    .align 2
    .global monitor_trap_entry
    .type monitor_trap_entry, @function
monitor_trap_entry:
    addi sp, sp, -16
    sw   t0, 0(sp)
    sw   t1, 4(sp)
    sw   t2, 8(sp)
    csrr t0, mcause
    li   t1, 0x80000007
    bne  t0, t1, 1f
    li   t1, N2L_CLINT_BASE + N2L_CLINT_MTIMECMP_LO_OFFSET
    li   t2, -1
    sw   t2, 0(t1)
    sw   t2, 4(t1)
    la   t1, monitor_timer_irqs
    lw   t2, 0(t1)
    addi t2, t2, 1
    sw   t2, 0(t1)
    lw   t0, 0(sp)
    lw   t1, 4(sp)
    lw   t2, 8(sp)
    addi sp, sp, 16
    mret
1:  csrr a0, mcause
    csrr a1, mepc
    csrr a2, mtval
    call monitor_trap
2:  j    2b

    .size monitor_trap_entry, . - monitor_trap_entry
