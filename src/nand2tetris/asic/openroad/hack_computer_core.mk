# hack_computer_core design facts shared by every OpenROAD-flow-scripts
# platform config in ./<platform>/hack_computer_core/config.mk. Run through
# tools/asic/asic.py (wiki/tools/asic/SPEC.md).
#
# The Hack computer's logic without its memories or pads (CPU, decode, PS/2,
# UART, VGA scan-out, debug bridge); the memory ports are block pins. It is
# the like-for-like logic estimate on every platform; the IHP full chip with
# SRAM macros and pads is ./hack_chip.mk. SYNTHESIS drops the
# simulation-only assertion macros.

export DESIGN_NICKNAME = hack_computer_core
export DESIGN_NAME = hack_computer_core

# This file lives at src/nand2tetris/asic/openroad/.
_N2A_DESIGN_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
N2A_ROOT := $(abspath $(_N2A_DESIGN_HERE)/../../../../)

export VERILOG_FILES = \
    $(N2A_ROOT)/src/common/rtl/n2a_types_pkg.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_cdc_bit_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_ps2_rx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_rx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_tx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_vga_timing.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_alu.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_cpu.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_system_pkg.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_ps2_keys.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_uart_mmio.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_uart_bridge.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_vga.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/system/hack_computer_core.sv
export VERILOG_INCLUDE_DIRS = $(N2A_ROOT)
export VERILOG_DEFINES = -DSYNTHESIS
export SYNTH_HDL_FRONTEND = slang
