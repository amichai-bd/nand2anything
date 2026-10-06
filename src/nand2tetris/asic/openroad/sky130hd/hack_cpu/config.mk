# First OpenROAD-flow-scripts design config for hack_cpu on sky130hd.
# Run from an ORFS flow/ checkout (this repo does not vendor ORFS or the PDK):
#   make DESIGN_CONFIG=<absolute path of this file> synth floorplan
# Do not commit results/ or any generated ORFS objects.
#
# Clock: hack_cpu clk_i is the 25 MHz integration clock in
# wiki/src/nand2tetris/core/HAS.md (period 40 ns). The DE2-115 oscillator is
# 50 MHz; the board PLL produces this 25 MHz domain. The SDC constrains
# clk_i, not CLOCK_50.
#
# Inputs are hack_cpu and its ALU only. The 256x16 smoke RAM is not part of
# this floorplan. SYNTHESIS drops the simulation-only assertion macros; the
# RAM backends are not edited to do that.

export DESIGN_NICKNAME = hack_cpu
export DESIGN_NAME = hack_cpu
export PLATFORM = sky130hd

# This file lives at src/nand2tetris/asic/openroad/sky130hd/hack_cpu/.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
N2A_ROOT := $(abspath $(_N2A_HERE)/../../../../../../)

export VERILOG_FILES = \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_alu.sv \
    $(N2A_ROOT)/src/nand2tetris/rtl/core/hack_cpu.sv
export VERILOG_INCLUDE_DIRS = $(N2A_ROOT)
export VERILOG_DEFINES = -DSYNTHESIS
export SYNTH_HDL_FRONTEND = slang

export SDC_FILE = $(_N2A_HERE)/constraint.sdc

export CORE_UTILIZATION = 40
export PLACE_DENSITY_LB_ADDON = 0.2
export TNS_END_PERCENT = 100
