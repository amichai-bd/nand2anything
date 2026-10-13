# hack_computer_core (Hack logic only, no memories or pads) on ASAP7 7 nm
# predictive PDK: timing and area estimate only, never fabricable. Design
# facts: ../../hack_computer_core.mk. Clock: constraint.sdc, the 25 MHz n2t
# product clock (40000 ps; ASAP7 time unit is ps) by default.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../hack_computer_core.mk

export PLATFORM = asap7
export SDC_FILE = $(_N2A_HERE)/constraint.sdc
# Typical corner, comparable with IHP typ and sky130hd tt (ORFS default: BC).
export CORNER = TC

export CORE_UTILIZATION = 40
export PLACE_DENSITY_LB_ADDON = 0.2
export TNS_END_PERCENT = 100
