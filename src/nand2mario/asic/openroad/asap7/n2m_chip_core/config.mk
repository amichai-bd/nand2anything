# n2m_chip_core on ASAP7 7 nm predictive PDK, core only: timing and area
# estimate, never fabricable, no pad ring. Design facts:
# ../../n2m_chip_core.mk. The 8 KiB VRAM and WRAM are mocked to one row
# (logic and access paths only); their area is not part of this estimate.
# Clock: constraint.sdc, the 25 MHz n2m product clock (40000 ps; ASAP7 time
# unit is ps) by default.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../n2m_chip_core.mk

export PLATFORM = asap7
export SDC_FILE = $(_N2A_HERE)/constraint.sdc
# Typical corner, comparable with IHP typ and sky130hd tt (ORFS default: BC).
export CORNER = TC
export SYNTH_MOCK_LARGE_MEMORIES = 1

export CORE_UTILIZATION = 40
export PLACE_DENSITY_LB_ADDON = 0.2
export TNS_END_PERCENT = 100
