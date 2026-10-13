# n2m_chip design facts: the IHP pad-ring chip top around n2m_chip_core.
# The core facts and sources come from ./n2m_chip_core.mk; this file adds the
# chip top. The pad cells and SRAM macros are platform views, so the IHP
# config (./ihp-sg13g2/n2m_chip/config.mk) adds their Verilog stubs and
# selects the IHP SRAM backend.

export DESIGN_NICKNAME = n2m_chip
export DESIGN_NAME = n2m_chip

_N2A_CHIP_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_CHIP_HERE)/n2m_chip_core.mk

export VERILOG_FILES += $(N2A_ROOT)/src/nand2mario/rtl/system/n2m_chip.sv
