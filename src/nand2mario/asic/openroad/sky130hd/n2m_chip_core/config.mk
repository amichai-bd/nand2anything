# n2m_chip_core on sky130hd (comparison open PDK), core only: no pad ring.
# Design facts: ../../n2m_chip_core.mk. The platform has no SRAM macro for
# the 8 KiB VRAM and WRAM, so they are mocked to one row (logic and access
# paths only); their area is not part of this estimate. Clock:
# constraint.sdc, the 25 MHz n2m product clock (40 ns) by default.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../n2m_chip_core.mk

export PLATFORM = sky130hd
export SDC_FILE = $(_N2A_HERE)/constraint.sdc
export SYNTH_MOCK_LARGE_MEMORIES = 1

export CORE_UTILIZATION = 40
export PLACE_DENSITY_LB_ADDON = 0.2
export TNS_END_PERCENT = 100
