# Logical sources, memory implementation, views and timing belong to #593.
# Select an independently verified neutral prepared bundle, never an RTL subset.
ifeq ($(strip $(N2A_SOC_INPUTS)),)
$(error N2A_SOC_INPUTS must name the neutral prepared n2l bundle)
endif
_N2L_PREPARED := $(abspath $(N2A_SOC_INPUTS))
ifeq ($(wildcard $(_N2L_PREPARED)/prepared.json),)
$(error Missing neutral prepared.json in $(_N2L_PREPARED))
endif
include $(_N2L_PREPARED)/inputs.mk
ifneq ($(DESIGN_NAME),n2l_asic_core)
$(error Neutral bundle must select the full n2l_asic_core)
endif
ifneq ($(PLATFORM),ihp-sg13g2)
$(error This physical entry requires the admitted ihp-sg13g2 views)
endif
export DESIGN_NICKNAME = n2l_asic_core__dots_firstmate
