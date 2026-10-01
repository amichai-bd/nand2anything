/* nand2linux boot ROM entry (issue #52): the reset vector of the DE10-Lite.
 * The core resets with every register zero and starts at the RAM base, where
 * n2l_boot_rom overlays this program. Set up a stack in the n2l_data window
 * (SDRAM; the first access waits for the controller's power-up), park traps
 * on the C reporter, and run the UART loader (boot_loader.c). The loader
 * never returns: its `G` command jumps to the loaded firmware with the boot
 * stub's contract (a0 = mhartid, a1 = the DTB address). Contract:
 * wiki/src/fpga/n2l-de10-lite.md "Image Loading". */

    .section .text.start, "ax"
    .global _start
    .type _start, @function

_start:
    la   sp, __stack_top
    la   t0, boot_loader_trap_entry
    csrw mtvec, t0
    /* .bss (the CRC table) lives in the n2l_data window: clear it */
    la   t0, __bss_start
    la   t1, __bss_end
1:  bgeu t0, t1, 2f
    sw   zero, 0(t0)
    addi t0, t0, 4
    j    1b
2:  call boot_loader_main
3:  j    3b

    .size _start, . - _start

    .align 2
    .global boot_loader_trap_entry
    .type boot_loader_trap_entry, @function
boot_loader_trap_entry:
    csrr a0, mcause
    csrr a1, mepc
    csrr a2, mtval
    call boot_loader_trap
4:  j    4b

    .size boot_loader_trap_entry, . - boot_loader_trap_entry

/* The jump into the loaded image: a0 = mhartid, a1 = dtb, every cache line
 * the loader wrote is visible through the caches, the I-cache is swept. */
    .global boot_loader_jump
    .type boot_loader_jump, @function
boot_loader_jump:
    mv   t0, a0
    mv   a1, a1
    fence
    fence.i
    csrr a0, mhartid
    jr   t0

    .size boot_loader_jump, . - boot_loader_jump
