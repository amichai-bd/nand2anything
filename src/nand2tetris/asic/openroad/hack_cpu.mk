# hack_cpu design facts shared by every OpenROAD-flow-scripts platform config
# in ./<platform>/hack_cpu/config.mk. Run through tools/asic/asic.py
# (wiki/tools/asic/SPEC.md); this repo vendors neither ORFS nor a PDK.
#
# Inputs are hack_cpu and its ALU only (no on-chip memory). SYNTHESIS drops
# the simulation-only assertion macros.

export DESIGN_NICKNAME = hack_cpu
export DESIGN_NAME = hack_cpu

# This file lives at src/nand2tetris/asic/openroad/.
_N2A_DESIGN_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
N2A_ROOT := $(abspath $(_N2A_DESIGN_HERE)/../../../../)

export VERILOG_FILES = \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_alu.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_cpu.sv
export VERILOG_INCLUDE_DIRS = $(N2A_ROOT)
export VERILOG_DEFINES = -DSYNTHESIS
export SYNTH_HDL_FRONTEND = slang
