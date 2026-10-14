# n2d_asic_top: the frozen full-SoC nand2doom ASIC top, shared by every
# OpenROAD-flow-scripts entry (wiki/src/nand2doom/platform/HAS.md "ASIC top").
# An entry's ./<platform>/<design>/config.mk includes this file and adds only
# its platform, SDC, macro views and placement knobs. The reference
# constraint is ./ihp-sg13g2/n2d_asic_top/constraint.sdc (ns).
#
# The ordered closure below is the DE2-115 simulation closure with the board
# top, clock backend and lint config replaced by n2d_asic_top, and one
# backend per memory contract:
#   n2a_sync_ram  -> n2a_sync_ram_asic.sv     (I-cache ways, framebuffer CPU
#                    copies, UART bulk staging)
#   n2a_sdp_ram, n2a_sdp_ram_enabled -> n2a_sdp_ram_portable.sv (D-cache
#                    data/set, framebuffer scan copies, stream payload, BTB)
#   n2a_tdp_ram   -> n2a_tdp_ram_portable.sv  (palette low/high)
#   n2d_jtag_tap  -> n2d_jtag_tap_portable.sv (kept as an instance; the
#                    scan bus comes from the top's jtag_* ports)
# All are behavioral arrays: an entry maps them to macros or flops and proves
# the contract (wiki/src/common/memory/HAS.md). SYNTHESIS drops the
# simulation-only assertion macros; ORFS adds the slang flags
# --compat=vcs --keep-hierarchy --ignore-assertions.

export DESIGN_NICKNAME = n2d_asic_top
export DESIGN_NAME = n2d_asic_top

# This file lives at src/nand2doom/asic/openroad/.
_N2A_DESIGN_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
N2A_ROOT := $(abspath $(_N2A_DESIGN_HERE)/../../../../)

export VERILOG_FILES = \
    $(N2A_ROOT)/src/common/rtl/n2a_sdp_ram_portable.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_rv32_regfile.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_cdc_bit_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_reset_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_types_pkg.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_rx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_tx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_vga_timing.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_pkg.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_core_pkg.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_rv32i_decode_alu.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_core_types_pkg.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_pmon.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_dec.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_exe.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_csr.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_muldiv.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_if.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_ma.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_wb.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_ctrl.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/core/n2d_rv32im_core.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/ls/n2d_ls_types_pkg.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/ls/n2d_icache.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/ls/n2d_dcache.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/ls/n2d_debug_memory_adapter.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_types_pkg.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_uart_debug_engine.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sync_ram_asic.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_uart_bulk.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_uart_stream.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_uart_debug.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_ps2_keyboard.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_tdp_ram_portable.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_framebuffer_vga.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_debug_device_line_bridge.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_pmon_platform_events.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_system.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_jtag_keyboard.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_jtag_tap_portable.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/ls/n2d_memory_arbiter.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/ls/n2d_sdram_controller.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/ls/n2d_memory_controller.sv \
    $(N2A_ROOT)/src/nand2doom/rtl/other/n2d_asic_top.sv
export VERILOG_INCLUDE_DIRS = $(N2A_ROOT)
export VERILOG_DEFINES = -DSYNTHESIS
export SYNTH_HDL_FRONTEND = slang
