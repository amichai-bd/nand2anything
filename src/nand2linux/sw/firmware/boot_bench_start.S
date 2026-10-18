/* Distinct host-verified bench boot record, never a DMA manifest status.
 * Hardware fixes entry/DTB and sets format word 1 only at bench commit. */
    .section .text.start, "ax"
    .global _start
_start:
    lui   t0, 0x80001
    addi  t0, t0, -16
    lw    t1, 0(t0)
    lui   t2, 0x31423
    addi  t2, t2, 0x24e
    bne   t1, t2, .Lpark
    lw    t1, 4(t0)
    beq   t1, zero, .Lpark
    lw    t1, 8(t0)
    lw    a1, 12(t0)
    fence
    fence.i
    csrr  a0, mhartid
    jalr  zero, 0(t1)
.Lpark:
    j     .Lpark
