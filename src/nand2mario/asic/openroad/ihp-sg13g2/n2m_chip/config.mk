# n2m_chip on IHP SG13G2 (primary open PDK): the full chip with the
# sg13g2_io pad ring and the VRAM/WRAM SRAM macros. Design facts:
# ../../n2m_chip.mk. Clock: constraint.sdc, the 25 MHz n2m product clock
# (40 ns) on the clock pad's p2c pin by default.
#
# Pads (wiki/src/nand2mario/chip/HAS.md): 59 signal pads and
# 8 supply pads; ORFS pad.tcl places them by instance name per side, then
# corners, fillers and bond pads. The die is core-limited (logic plus two
# 4096x16 macros), not pad-limited.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../n2m_chip.mk

export PLATFORM = ihp-sg13g2
export SDC_FILE = $(_N2A_HERE)/constraint.sdc

# IHP views. VRAM and WRAM are one RM_IHPSG13_1P_4096x16 macro each (two
# bytes per row through the bit mask) behind the common write-through
# single-port contract. The macro views come from the pinned IHP-Open-PDK
# commit that `asic.py install` fetches (N2A_IHP_SRAM, cfg/asic.json
# ihp_sram); the pad views from the platform when FOOTPRINT_TCL is set.
# ADDITIONAL_LIBS makes synthesis black-box the macro and pad cells; no
# Verilog of either is read.
_N2M_1P = RM_IHPSG13_1P_4096x16_c3_bm_bist
export ADDITIONAL_LEFS += $(N2A_IHP_SRAM)/lef/$(_N2M_1P).lef
export ADDITIONAL_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2M_1P)_typ_1p20V_25C.lib \
                          $(PLATFORM_DIR)/lib/sg13g2_io_typ_1p2V_3p3V_25C.lib
export ADDITIONAL_TYP_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2M_1P)_typ_1p20V_25C.lib
export ADDITIONAL_SLOW_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2M_1P)_slow_1p08V_125C.lib
export ADDITIONAL_FAST_LIBS += $(N2A_IHP_SRAM)/lib/$(_N2M_1P)_fast_1p32V_m55C.lib
export ADDITIONAL_GDS += $(N2A_IHP_SRAM)/gds/$(_N2M_1P).gds

# The pad liberty gives the signal pads a buffer function, so technology
# mapping would otherwise use spare pads as core buffers.
export DONT_USE_CELLS += sg13g2_IOPadIn sg13g2_IOPadOut4mA sg13g2_IOPadOut16mA \
    sg13g2_IOPadOut30mA sg13g2_IOPadTriOut4mA sg13g2_IOPadTriOut16mA sg13g2_IOPadTriOut30mA \
    sg13g2_IOPadInOut4mA sg13g2_IOPadInOut16mA sg13g2_IOPadInOut30mA

export FOOTPRINT_TCL = $(FLOW_HOME)/platforms/ihp-sg13g2/pad.tcl
export PDN_TCL = $(_N2A_HERE)/pdn.tcl
export DIE_AREA = 0 0 2400 2400
export CORE_AREA = 380 380 2020 2020
export MAX_ROUTING_LAYER = TopMetal2
export PLACE_DENSITY = 0.60
export MACRO_PLACE_HALO = 30 30
export TNS_END_PERCENT = 100
# The SRAM macros need 0.40 ns data hold at A_CLK; repair hold with margin
# before routing so routed parasitics do not leave hold violations there.
# Routing has cost up to 0.36 ns of hold slack at the macro inputs (0.3
# left -0.06 ns at A_ADDR after routing), so the margin is 0.6 ns.
export HOLD_SLACK_MARGIN = 0.6

# Pad order: south and north left to right, east and west bottom to top.
export IO_SOUTH_PINS = \
    sg13g2_IOPad_vdd_0 \
    sg13g2_IOPad_vss_0 \
    sg13g2_IOPad_clk \
    sg13g2_IOPad_reset \
    sg13g2_IOPad_uart_rx \
    sg13g2_IOPad_uart_tx \
    sg13g2_IOPad_buttons_0 \
    sg13g2_IOPad_buttons_1 \
    sg13g2_IOPad_buttons_2 \
    sg13g2_IOPad_buttons_3 \
    sg13g2_IOPad_buttons_4 \
    sg13g2_IOPad_buttons_5 \
    sg13g2_IOPad_buttons_6 \
    sg13g2_IOPad_buttons_7 \
    sg13g2_IOPad_iovdd_0 \
    sg13g2_IOPad_iovss_0 \
    sg13g2_IOPad_pixel_valid
export IO_EAST_PINS = \
    sg13g2_IOPad_pixel_shade_0 \
    sg13g2_IOPad_pixel_shade_1 \
    sg13g2_IOPad_line_start \
    sg13g2_IOPad_frame_start \
    sg13g2_IOPad_cart_valid \
    sg13g2_IOPad_cart_write \
    sg13g2_IOPad_cart_ram \
    sg13g2_IOPad_cart_ready \
    sg13g2_IOPad_cart_response_valid \
    sg13g2_IOPad_cart_read_data_0 \
    sg13g2_IOPad_cart_read_data_1 \
    sg13g2_IOPad_cart_read_data_2 \
    sg13g2_IOPad_cart_read_data_3 \
    sg13g2_IOPad_cart_read_data_4 \
    sg13g2_IOPad_cart_read_data_5 \
    sg13g2_IOPad_cart_read_data_6 \
    sg13g2_IOPad_cart_read_data_7
export IO_NORTH_PINS = \
    sg13g2_IOPad_vdd_1 \
    sg13g2_IOPad_vss_1 \
    sg13g2_IOPad_cart_address_0 \
    sg13g2_IOPad_cart_address_1 \
    sg13g2_IOPad_cart_address_2 \
    sg13g2_IOPad_cart_address_3 \
    sg13g2_IOPad_cart_address_4 \
    sg13g2_IOPad_cart_address_5 \
    sg13g2_IOPad_cart_address_6 \
    sg13g2_IOPad_cart_address_7 \
    sg13g2_IOPad_cart_address_8 \
    sg13g2_IOPad_cart_address_9 \
    sg13g2_IOPad_cart_address_10 \
    sg13g2_IOPad_cart_address_11 \
    sg13g2_IOPad_cart_address_12 \
    sg13g2_IOPad_cart_address_13 \
    sg13g2_IOPad_cart_address_14
export IO_WEST_PINS = \
    sg13g2_IOPad_cart_address_15 \
    sg13g2_IOPad_cart_address_16 \
    sg13g2_IOPad_cart_address_17 \
    sg13g2_IOPad_cart_address_18 \
    sg13g2_IOPad_cart_address_19 \
    sg13g2_IOPad_cart_address_20 \
    sg13g2_IOPad_cart_write_data_0 \
    sg13g2_IOPad_cart_write_data_1 \
    sg13g2_IOPad_cart_write_data_2 \
    sg13g2_IOPad_cart_write_data_3 \
    sg13g2_IOPad_cart_write_data_4 \
    sg13g2_IOPad_cart_write_data_5 \
    sg13g2_IOPad_cart_write_data_6 \
    sg13g2_IOPad_cart_write_data_7 \
    sg13g2_IOPad_iovdd_1 \
    sg13g2_IOPad_iovss_1
