# Padless full-SoC readiness geometry. Eligibility remains blocked on #593/#601.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../n2d_asic_soc__dots_firstmate.mk

export DIE_AREA = 0 0 9200 9200
export CORE_AREA = 100.32 102.06 9099.84 9102.24
export PRE_FLOORPLAN_TCL = $(_N2A_HERE)/admit.tcl
# FOOTPRINT_TCL also prevents the later ORFS IO stage from replacing these pins.
export FOOTPRINT_TCL = $(_N2A_HERE)/io.tcl
export MACRO_PLACEMENT_TCL = $(_N2A_HERE)/macros.tcl
export MACRO_PLACE_HALO = 12 15
export TAPCELL_TCL = $(_N2A_HERE)/rows.tcl
export PDN_TCL = $(_N2A_HERE)/pdn.tcl
export MAX_ROUTING_LAYER = TopMetal2
export PLACE_DENSITY = 0.15
export GLOBAL_PLACEMENT_ARGS = -initial_place_max_iter 20
export GPL_TIMING_DRIVEN = 0
export GPL_ROUTABILITY_DRIVEN = 0
export DONT_BUFFER_PORTS = 1
# ORFS still performs its normal dead-logic, tie and timing/design repairs.
# This is not an unchanged-graph checkpoint or an equivalence waiver.
