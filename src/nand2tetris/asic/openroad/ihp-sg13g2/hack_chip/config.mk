# hack_chip on IHP SG13G2: the full proof-of-concept chip with the sg13g2_io
# pad ring, 6 RM_IHPSG13_1P_4096x16 macros (RAM and screen CPU copy) and 8
# RM_IHPSG13_2P_1024x16 macros (screen scan replica). Design facts:
# ../../hack_chip.mk. Clock: constraint.sdc, the 25 MHz n2t product clock on
# the clock pad. Both SRAM macros' views come from one pinned IHP-Open-PDK
# commit: ORFS 26Q2 lacks the 2P macro and its 1P liberty files carry a
# max_capacitance in farads that the resizer reads as 0 pF. `asic.py install`
# fetches them sha256-pinned (cfg/asic.json ihp_sram) and `asic.py run`
# exports their directory as N2A_IHP_SRAM.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../hack_chip.mk

export PLATFORM = ihp-sg13g2
export SDC_FILE = $(_N2A_HERE)/constraint.sdc

_N2A_1P = RM_IHPSG13_1P_4096x16_c3_bm_bist
_N2A_2P = RM_IHPSG13_2P_1024x16_c2_bm_bist
export ADDITIONAL_LEFS += $(N2A_IHP_SRAM)/lef/$(_N2A_1P).lef \
                          $(N2A_IHP_SRAM)/lef/$(_N2A_2P).lef
# ADDITIONAL_LIBS makes synthesis blackbox the macro and pad cells.
export ADDITIONAL_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2A_1P)_typ_1p20V_25C.lib \
                          $(N2A_IHP_SRAM)/lib/$(_N2A_2P)_typ_1p20V_25C.lib \
                          $(PLATFORM_DIR)/lib/sg13g2_io_typ_1p2V_3p3V_25C.lib
export ADDITIONAL_TYP_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2A_1P)_typ_1p20V_25C.lib \
                              $(N2A_IHP_SRAM)/lib/$(_N2A_2P)_typ_1p20V_25C.lib
export ADDITIONAL_SLOW_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2A_1P)_slow_1p08V_125C.lib \
                               $(N2A_IHP_SRAM)/lib/$(_N2A_2P)_slow_1p08V_125C.lib
export ADDITIONAL_FAST_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2A_1P)_fast_1p32V_m55C.lib \
                               $(N2A_IHP_SRAM)/lib/$(_N2A_2P)_fast_1p32V_m55C.lib
export ADDITIONAL_GDS += $(N2A_IHP_SRAM)/gds/$(_N2A_1P).gds \
                         $(N2A_IHP_SRAM)/gds/$(_N2A_2P).gds

# Die 3920 x 2400 um: the pad ring (70 seal ring + 70 bond pad + 180 pad)
# leaves the core 360..3560 x 360..2040, two macro rows facing a logic
# channel (macros.tcl).
export DIE_AREA = 0 0 3920 2400
export CORE_AREA = 360 360 3560 2040
export FOOTPRINT_TCL = $(PLATFORM_DIR)/pad.tcl
export PDN_TCL = $(_N2A_HERE)/pdn.tcl
export MACRO_PLACEMENT_TCL = $(_N2A_HERE)/macros.tcl
export MAX_ROUTING_LAYER = TopMetal2
export PLACE_DENSITY = 0.60
export TNS_END_PERCENT = 100
export USE_FILL = 1

# Pads, 12 per side: north and east left to right / bottom to top.
export IO_NORTH_PINS = \
    sg13g2_IOPad_prog_data_0 sg13g2_IOPad_prog_data_1 sg13g2_IOPad_prog_data_2 sg13g2_IOPad_prog_data_3 \
    sg13g2_IOPad_prog_data_4 sg13g2_IOPad_prog_data_5 sg13g2_IOPad_prog_data_6 sg13g2_IOPad_prog_data_7 \
    sg13g2_IOPad_prog_data_8 sg13g2_IOPad_prog_data_9 sg13g2_IOPad_prog_data_10 sg13g2_IOPad_prog_data_11
export IO_EAST_PINS = \
    sg13g2_IOPad_prog_data_12 sg13g2_IOPad_prog_data_13 sg13g2_IOPad_prog_data_14 sg13g2_IOPad_prog_data_15 \
    sg13g2_IOPad_vdd_0 sg13g2_IOPad_vss_0 sg13g2_IOPad_iovdd_0 sg13g2_IOPad_iovss_0 \
    sg13g2_IOPad_clk sg13g2_IOPad_rst sg13g2_IOPad_ps2_clk sg13g2_IOPad_ps2_data
export IO_SOUTH_PINS = \
    sg13g2_IOPad_prog_addr_0 sg13g2_IOPad_prog_addr_1 sg13g2_IOPad_prog_addr_2 sg13g2_IOPad_prog_addr_3 \
    sg13g2_IOPad_prog_addr_4 sg13g2_IOPad_prog_addr_5 sg13g2_IOPad_prog_addr_6 sg13g2_IOPad_prog_addr_7 \
    sg13g2_IOPad_prog_addr_8 sg13g2_IOPad_prog_addr_9 sg13g2_IOPad_prog_addr_10 sg13g2_IOPad_prog_addr_11
export IO_WEST_PINS = \
    sg13g2_IOPad_prog_addr_12 sg13g2_IOPad_prog_addr_13 sg13g2_IOPad_prog_addr_14 sg13g2_IOPad_uart_rx \
    sg13g2_IOPad_uart_tx sg13g2_IOPad_vga_hs sg13g2_IOPad_vga_vs sg13g2_IOPad_vga_video \
    sg13g2_IOPad_vdd_1 sg13g2_IOPad_vss_1 sg13g2_IOPad_iovdd_1 sg13g2_IOPad_iovss_1
