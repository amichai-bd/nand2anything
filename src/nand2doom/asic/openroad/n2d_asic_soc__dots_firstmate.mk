# Logical sources, memory implementation, views and timing belong to #593.
# Select an independently verified neutral prepared bundle, never an RTL subset.
ifeq ($(strip $(N2A_SOC_INPUTS)),)
$(error N2A_SOC_INPUTS must name the neutral prepared n2d bundle)
endif
_N2D_PREPARED := $(abspath $(N2A_SOC_INPUTS))
ifeq ($(wildcard $(_N2D_PREPARED)/prepared.json),)
$(error Missing neutral prepared.json in $(_N2D_PREPARED))
endif
include $(_N2D_PREPARED)/inputs.mk
ifneq ($(DESIGN_NAME),n2d_asic_soc)
$(error Neutral bundle must select the full n2d_asic_soc)
endif
ifneq ($(PLATFORM),ihp-sg13g2)
$(error This physical entry requires the admitted ihp-sg13g2 views)
endif
export DESIGN_NICKNAME = n2d_asic_soc__dots_firstmate
