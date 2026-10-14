# Source-only full-SoC readiness geometry; execution qualification is pending.
_N2L_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2L_HERE)/../../n2l_asic_core__dots_firstmate.mk

# No density is inferred from macro count or another project's measured area.
# Choose this from admitted mapped standard-cell area and actual row capacity.
ifeq ($(strip $(N2L_PLACE_DENSITY)),)
$(error N2L_PLACE_DENSITY must be an explicit supported trial in (0,1])
endif
export N2L_PLACE_DENSITY
export PLACE_DENSITY = $(N2L_PLACE_DENSITY)
# admit.tcl rejects non-finite/out-of-range values and conflicting overrides.
export DIE_AREA = 0 0 10200 10200
export CORE_AREA = 100.32 102.06 10100.16 10100.16
export PRE_FLOORPLAN_TCL = $(_N2L_HERE)/admit.tcl
export FOOTPRINT_TCL = $(_N2L_HERE)/io.tcl
export MACRO_PLACEMENT_TCL = $(_N2L_HERE)/macros.tcl
export MACRO_PLACE_HALO = 12 15
export TAPCELL_TCL = $(_N2L_HERE)/rows.tcl
export PDN_TCL = $(_N2L_HERE)/pdn.tcl
export MAX_ROUTING_LAYER = TopMetal2
export GLOBAL_PLACEMENT_ARGS = -initial_place_max_iter 20
export GPL_TIMING_DRIVEN = 0
export GPL_ROUTABILITY_DRIVEN = 0
export DONT_BUFFER_PORTS = 1
# Keep native ORFS dead-logic, tie and electrical/timing repairs. They require
# independent changed-graph preservation proof, not an unchanged-graph waiver.
