/* nand2linux boot stub (issue #46): the four instructions at the reset vector
 * of the firmware image. The core resets with every register zero and starts
 * at the RAM base (N2L_RESET_PC); OpenSBI fw_jump reads a0 = boot hart id and
 * a1 = device-tree address at its _start (firmware/fw_base.S of the pinned
 * clone, `fw_platform_init(a0..a4)` parses the FDT at a1 before anything
 * else). This stub is the platform's zeroth-stage boot loader: it publishes
 * those two values and jumps to the firmware window, the same contract
 * Spike's boot ROM implements. Contract: wiki/src/sw/firmware/opensbi.md,
 * wiki/src/rtl/MAS/MAS_n2l_soc.md "Boot Contract". Every address comes from
 * the generated memory map (n2l/memory_map.h). */

#include <n2l/memory_map.h>

    .section .text.start, "ax"
    .global _start
    .type _start, @function

_start:
    csrr a0, mhartid            /* a0 = boot hart id (0) */
    li   a1, N2L_DTB_BASE      /* a1 = device-tree blob (regions.dtb) */
    li   t0, N2L_FIRMWARE_BASE /* OpenSBI fw_jump _start (FW_TEXT_START) */
    jr   t0

    .size _start, . - _start
