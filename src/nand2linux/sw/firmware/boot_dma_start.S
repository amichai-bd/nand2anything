/* Boot-only DMA reset stub. The ROM exposes its verified record at the final
 * 16-byte line: status, generation, entry, DTB (little-endian words). The
 * CPU is held in reset until hardware has verified stored SDRAM and drained
 * the UART. No N2L1 command is accepted in this mode. */
    .section .text.start, "ax"
    .global _start
_start:
    lui   t0, 0x80001
    addi  t0, t0, -16              /* 0x80000ff0 */
    lw    t1, 0(t0)
    lui   t2, 0x32443
    addi  t2, t2, 0x24e            /* verified status 0x3244324e */
    bne   t1, t2, .Lpark
    lw    t1, 4(t0)                /* nonzero manifest generation */
    beq   t1, zero, .Lpark
    lw    t1, 8(t0)                /* manifest-pinned entry */
    lw    a1, 12(t0)               /* manifest-pinned DTB */
    fence
    fence.i
    csrr  a0, mhartid
    jalr  zero, 0(t1)
.Lpark:
    j     .Lpark
