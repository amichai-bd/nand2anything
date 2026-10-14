# n2m_chip design facts: the IHP pad-ring chip top around n2m_chip_core.
# The core facts and sources come from ./n2m_chip_core.mk; this file adds the
# chip top and selects the IHP SRAM backend, so its only config is IHP
# (./ihp-sg13g2/n2m_chip/config.mk), which adds the macro and pad views.

export DESIGN_NICKNAME = n2m_chip
export DESIGN_NAME = n2m_chip

_N2A_CHIP_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_CHIP_HERE)/n2m_chip_core.mk

# The IHP backend of n2a_sync_ram_wt replaces the portable one (one
# RM_IHPSG13_1P_4096x16 macro per 8 KiB store, two bytes per row).
export VERILOG_FILES := $(filter-out %/n2a_sync_ram_wt.sv,$(VERILOG_FILES)) \
    $(N2A_ROOT)/src/common/rtl/n2a_sync_ram_wt_ihp.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/system/n2m_chip.sv
