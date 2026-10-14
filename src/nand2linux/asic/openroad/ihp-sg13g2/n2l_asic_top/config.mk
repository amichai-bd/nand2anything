# n2l_asic_top on IHP SG13G2 130 nm (primary open PDK). Design facts:
# ../../n2l_asic_top.mk. Clocks and product exceptions: constraint.sdc.
# Blocked beyond elaboration until the IHP memory backends exist (see the
# shared include); no floorplan or placement knobs are set yet.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../n2l_asic_top.mk

export PLATFORM = ihp-sg13g2
export SDC_FILE = $(_N2A_HERE)/constraint.sdc
