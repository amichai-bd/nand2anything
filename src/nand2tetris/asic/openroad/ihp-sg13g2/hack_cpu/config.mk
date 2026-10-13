# hack_cpu on IHP SG13G2 130 nm (primary open PDK). Design facts:
# ../../hack_cpu.mk. Clock: constraint.sdc, the 25 MHz n2t product clock
# (40 ns) by default.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../hack_cpu.mk

export PLATFORM = ihp-sg13g2
export SDC_FILE = $(_N2A_HERE)/constraint.sdc

export CORE_UTILIZATION = 40
export PLACE_DENSITY_LB_ADDON = 0.2
export TNS_END_PERCENT = 100
