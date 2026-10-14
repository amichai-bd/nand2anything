# hack_computer_core (Hack logic only, no memories or pads) on IHP SG13G2
# 130 nm. Design facts: ../../hack_computer_core.mk. Clock: constraint.sdc,
# the 25 MHz n2t product clock (40 ns) by default. The full chip with SRAM
# macros and pads is ../hack_chip/.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../hack_computer_core.mk

export PLATFORM = ihp-sg13g2
export SDC_FILE = $(_N2A_HERE)/constraint.sdc

export CORE_UTILIZATION = 40
export PLACE_DENSITY_LB_ADDON = 0.2
export TNS_END_PERCENT = 100
