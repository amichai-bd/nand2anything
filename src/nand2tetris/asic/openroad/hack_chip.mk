# hack_chip design facts for the IHP SG13G2 full-chip config in
# ./ihp-sg13g2/hack_chip/config.mk. Run through tools/asic/asic.py
# (wiki/tools/asic/SPEC.md).
#
# The Hack computer chip: the sg13g2_io pad ring (hack_chip), the same
# hack_computer_core as the FPGA build, the write-through RAM and screen copy
# on IHP 1P SRAM macros, the screen scan replica on IHP 2P macros, and an
# external program memory over pads. The memory backends selected here are
# the IHP ones (wiki/src/common/memory/HAS.md); the pad and macro cells are
# liberty blackboxes. SYNTHESIS drops the simulation-only assertion macros.

export DESIGN_NICKNAME = hack_chip
export DESIGN_NAME = hack_chip

# This file lives at src/nand2tetris/asic/openroad/.
_N2A_DESIGN_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
N2A_ROOT := $(abspath $(_N2A_DESIGN_HERE)/../../../../)

export VERILOG_FILES = \
    $(N2A_ROOT)/src/common/rtl/n2a_types_pkg.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_cdc_bit_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_reset_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_ps2_rx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_rx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_tx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_vga_timing.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sync_ram_wt_ihp.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sdp_ram_ihp.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_alu.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_cpu.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_system_pkg.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_ps2_keys.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_uart_mmio.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_uart_bridge.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_vga.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_computer_core.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_chip_computer.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_chip.sv
export VERILOG_INCLUDE_DIRS = $(N2A_ROOT)
export VERILOG_DEFINES = -DSYNTHESIS
export SYNTH_HDL_FRONTEND = slang
