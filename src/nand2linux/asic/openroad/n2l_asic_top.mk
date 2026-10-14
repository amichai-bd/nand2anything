# n2l_asic_top design facts shared by every OpenROAD-flow-scripts platform
# config in ./<platform>/n2l_asic_top/config.mk. Run through tools/asic/asic.py
# (wiki/tools/asic/SPEC.md); this repo vendors neither ORFS nor a PDK.
#
# The full nand2linux SoC at its padless ASIC boundary
# (wiki/src/nand2linux/platform/HAS.md "ASIC top and clocking"). The closure
# is the DE2-115 QSF closure in its order, with three changes: n2l_asic_top
# replaces n2l_de2_115, the PLL and Virtual JTAG wrappers are gone, and each
# Intel memory backend is replaced by the ASIC or portable file of the same
# contract (wiki/src/common/memory/HAS.md). SYNTHESIS and
# N2A_DISABLE_ASSERTIONS drop the simulation-only assertion macros, as in
# the QSF.
#
# Open dependency: no IHP memory backend exists for these contracts yet
# (#584 owns the common IHP memory contract, #593 the qualified boundary), so
# ORFS synthesis stops at SYNTH_MEMORY_MAX_BITS, and yosys-slang ignores the
# boot ROM's $readmemh image, so a synthesized ROM is empty.

export DESIGN_NICKNAME = n2l_asic_top
export DESIGN_NAME = n2l_asic_top

# This file lives at src/nand2linux/asic/openroad/.
_N2A_DESIGN_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
N2A_ROOT := $(abspath $(_N2A_DESIGN_HERE)/../../../../)

export VERILOG_FILES = \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_asic_top.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_reset_sync.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_pkg.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_cache_pkg.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_sdram_pkg.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_pkg.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_types_pkg.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sync_ram_asic.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sync_ram_held.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sdp_ram_dc_portable.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sdp_ram_portable.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_tdp_ram_portable.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_rom_portable.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_cdc_bit_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_types_pkg.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_ps2_rx.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_regfile.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_ctrl.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_if.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_dec.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_exe.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_muldiv.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_atomic.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_tlb.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_mmu.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_csr.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_ma.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_wb.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/core/n2l_cpu.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_cache_array.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_cache_pipe.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_dcache_tq.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_icache_tq.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_cache_top.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_icache.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_dcache.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_sdram_crossing.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_mc_types_pkg.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_mc_read_queue.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_mem_ctrl.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_manifest_check.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_epoch.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_manifest_rx.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_dispatch.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_status.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_replies.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_verify.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_readback.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_release.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_write_check.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_rx.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_writer.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_scan.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_sdram_mux.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/ls/n2l_boot_dma_engine.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_boot_dma_board.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_boot_uart_handoff.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_boot_rom.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_bus.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_clint.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_plic.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_uart16550.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_uart_phy.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_vga_ram.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_vga_sync_gen.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_vga_engine.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_vga.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_ps2_pkg.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_ps2.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_warm_reset.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_uart_mux.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_hostbridge.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_hostwin.sv \
    $(N2A_ROOT)/src/nand2linux/rtl/other/n2l_soc.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_reset_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_jtag_keyboard.sv
export VERILOG_INCLUDE_DIRS = $(N2A_ROOT)
export VERILOG_DEFINES = -DSYNTHESIS -DN2A_DISABLE_ASSERTIONS
export SYNTH_HDL_FRONTEND = slang

# Boot ROM image: the product loader ROM built from the current sources by
#   python3 -B src/nand2linux/tools/n2l_boot_build.py --output workdir/asic/nand2linux/boot
# (the builder pins its tool versions; record the image sha256 with each run).
N2L_ASIC_BOOT_ROM_HEX ?= $(N2A_ROOT)/workdir/asic/nand2linux/boot/n2l_boot_rom.hex
export VERILOG_TOP_PARAMS = BOOT_ROM_HEX_NAME {"$(N2L_ASIC_BOOT_ROM_HEX)"}
