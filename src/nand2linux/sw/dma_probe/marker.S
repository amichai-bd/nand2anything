/* Boot-DMA release witness: a 4 KiB firmware-role image for the physical
 * WRONG_DIGEST / BAD_CRC_RETRY probes. The verified-record ROM stub is the
 * only way to reach this code at the firmware base. It selects the board's
 * exact-average 2 Mbaud 16550 mode (divisor 6 with LCR[3:0] = 8N1), then
 * transmits MARKER MARKER_COUNT times and parks with no further UART output,
 * so any marker byte at the host proves CPU release. The bounded output stays
 * far below the console's post-DMA boot transcript cap.
 * The ns16550a window is regions.uart16550 with reg-shift 0; the marker text
 * avoids the boot engine's "N2DMA" identification bytes. */
    .equ  MARKER_COUNT, 16
    .section .text.start, "ax"
    .global _start
_start:
    lui   t0, 0x10000              /* regions.uart16550 base 0x10000000 */
    li    t1, 0x83                 /* LCR: DLAB, 8 data bits, no parity, 1 stop */
    sb    t1, 3(t0)
    li    t1, 6                    /* DLL = 6: exact 2 Mbaud board PHY mode */
    sb    t1, 0(t0)
    sb    zero, 1(t0)              /* DLM = 0 */
    li    t1, 0x03                 /* LCR: 8N1, DLAB clear */
    sb    t1, 3(t0)
    sb    zero, 1(t0)              /* IER: no interrupts */
    li    t1, 0x07                 /* FCR: enable and clear RX/TX FIFOs */
    sb    t1, 2(t0)
    li    t5, MARKER_COUNT
.Lframe:
    beq   t5, zero, .Lpark
    addi  t5, t5, -1
    la    t2, marker
.Lbyte:
    lbu   t3, 0(t2)
    beq   t3, zero, .Lframe
.Lwait:
    lbu   t4, 5(t0)                /* LSR */
    andi  t4, t4, 0x20             /* THRE: THR/FIFO accepts a byte */
    beq   t4, zero, .Lwait
    sb    t3, 0(t0)                /* THR */
    addi  t2, t2, 1
    j     .Lbyte
.Lpark:
    j     .Lpark                   /* silent park: no UART access */
marker:
    .asciz "<<N2L-DMA-03-6-CPU-RELEASED>>\r\n"
    .org  4096, 0                  /* exact 4 KiB firmware role image */
