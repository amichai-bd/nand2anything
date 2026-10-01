.section .text.start
.globl _start
_start:
    li sp, 0x400
    call checkpoint
1:  j 1b

.section .text
.balign 4
.globl trap_entry
trap_entry:
    addi sp, sp, -16
    sw t0, 0(sp)
    sw t1, 4(sp)
    csrr t0, mcause
    sw t0, 0x304(zero)
    csrr t0, mepc
    sw t0, 0x308(zero)
    addi t0, t0, 4
    csrw mepc, t0
    csrr t1, mtval
    sw t1, 0x30c(zero)
    lw t0, 0(sp)
    lw t1, 4(sp)
    addi sp, sp, 16
    mret
