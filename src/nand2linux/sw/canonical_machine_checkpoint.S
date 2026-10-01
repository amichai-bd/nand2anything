.section .text.start
.globl _start
_start:
    la sp, checkpoint_stack
    call checkpoint
1:  j 1b

.section .text
.balign 4
.globl trap_entry
trap_entry:
    addi sp, sp, -16
    sw t0, 0(sp)
    sw t1, 4(sp)
    # t1 is saved before using it as the relocated signature pointer.
    la t1, signature
    csrr t0, mcause
    sw t0, 4(t1)
    csrr t0, mepc
    sw t0, 8(t1)
    addi t0, t0, 4
    csrw mepc, t0
    csrr t0, mtval
    sw t0, 12(t1)
    lw t0, 0(sp)
    lw t1, 4(sp)
    addi sp, sp, 16
    mret
