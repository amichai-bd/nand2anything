# n2m_chip_core on IHP SG13G2, core only (no pad ring), the like-for-like
# row for the sky130hd and ASAP7 core-only estimates. Design facts:
# ../../n2m_chip_core.mk. The 8 KiB VRAM and WRAM are mocked to one row as
# on the other platforms; the full chip (../n2m_chip/) places the real
# SRAM macros. Clock: constraint.sdc, the 25 MHz n2m product clock (40 ns).
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../n2m_chip_core.mk

export PLATFORM = ihp-sg13g2
export SDC_FILE = $(_N2A_HERE)/constraint.sdc
export SYNTH_MOCK_LARGE_MEMORIES = 1

export CORE_UTILIZATION = 40
export PLACE_DENSITY_LB_ADDON = 0.2
export TNS_END_PERCENT = 100
