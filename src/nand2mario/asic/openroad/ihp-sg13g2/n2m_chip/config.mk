# n2m_chip on IHP SG13G2 (primary open PDK): the full chip with the
# sg13g2_io pad ring and the VRAM/WRAM SRAM macros. Design facts:
# ../../n2m_chip.mk. Clock: constraint.sdc, the 25 MHz n2m product clock
# (40 ns) on the clock pad's p2c pin by default.
#
# Pads (wiki/src/nand2mario/system/HAS.md, "ASIC chip"): 59 signal pads and
# 8 supply pads; ORFS pad.tcl places them by instance name per side, then
# corners, fillers and bond pads. The die is core-limited (logic plus four
# 4096x8 macros), not pad-limited.
_N2A_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
include $(_N2A_HERE)/../../n2m_chip.mk

export PLATFORM = ihp-sg13g2
export SDC_FILE = $(_N2A_HERE)/constraint.sdc

# IHP views: the pad cells, the SRAM macro and its single-port backend.
N2M_IHP_RAM_BACKEND ?= $(N2A_ROOT)/src/common/rtl/n2a_sync_ram_ihp.sv
N2M_IHP_MACRO = RM_IHPSG13_1P_4096x8_c3_bm_bist
export VERILOG_FILES := $(filter-out %/n2a_sync_ram_asic.sv,$(VERILOG_FILES)) \
    $(N2M_IHP_RAM_BACKEND) \
    $(FLOW_HOME)/platforms/ihp-sg13g2/verilog/sg13g2_io.v \
    $(FLOW_HOME)/platforms/ihp-sg13g2/verilog/$(N2M_IHP_MACRO).v
_N2M_IHP_VIEWS = $(FLOW_HOME)/platforms/ihp-sg13g2
export ADDITIONAL_LEFS = $(_N2M_IHP_VIEWS)/lef/$(N2M_IHP_MACRO).lef
export ADDITIONAL_GDS = $(_N2M_IHP_VIEWS)/gds/$(N2M_IHP_MACRO).gds
export ADDITIONAL_TYP_LIBS = $(_N2M_IHP_VIEWS)/lib/$(N2M_IHP_MACRO)_typ_1p20V_25C.lib
export ADDITIONAL_SLOW_LIBS = $(_N2M_IHP_VIEWS)/lib/$(N2M_IHP_MACRO)_slow_1p08V_125C.lib
export ADDITIONAL_FAST_LIBS = $(_N2M_IHP_VIEWS)/lib/$(N2M_IHP_MACRO)_fast_1p32V_m55C.lib
# Liberty cells listed here are black boxes to synthesis: the macro and the
# pad cells keep their instances instead of their Verilog bodies.
export ADDITIONAL_LIBS = $(ADDITIONAL_TYP_LIBS) \
    $(_N2M_IHP_VIEWS)/lib/sg13g2_io_typ_1p2V_3p3V_25C.lib

export FOOTPRINT_TCL = $(FLOW_HOME)/platforms/ihp-sg13g2/pad.tcl
export PDN_TCL = $(_N2A_HERE)/pdn.tcl
export DIE_AREA = 0 0 2400 2400
export CORE_AREA = 380 380 2020 2020
export MAX_ROUTING_LAYER = TopMetal2
export PLACE_DENSITY = 0.60
export MACRO_PLACE_HALO = 30 30
export TNS_END_PERCENT = 100

# Pad order: south and north left to right, east and west bottom to top.
export IO_SOUTH_PINS = \
    u_pad_vdd_0 \
    u_pad_vss_0 \
    u_pad_clk \
    u_pad_reset \
    u_pad_uart_rx \
    u_pad_uart_tx \
    u_pad_buttons_0 \
    u_pad_buttons_1 \
    u_pad_buttons_2 \
    u_pad_buttons_3 \
    u_pad_buttons_4 \
    u_pad_buttons_5 \
    u_pad_buttons_6 \
    u_pad_buttons_7 \
    u_pad_iovdd_0 \
    u_pad_iovss_0 \
    u_pad_pixel_valid
export IO_EAST_PINS = \
    u_pad_pixel_shade_0 \
    u_pad_pixel_shade_1 \
    u_pad_line_start \
    u_pad_frame_start \
    u_pad_cart_valid \
    u_pad_cart_write \
    u_pad_cart_ram \
    u_pad_cart_ready \
    u_pad_cart_response_valid \
    u_pad_cart_read_data_0 \
    u_pad_cart_read_data_1 \
    u_pad_cart_read_data_2 \
    u_pad_cart_read_data_3 \
    u_pad_cart_read_data_4 \
    u_pad_cart_read_data_5 \
    u_pad_cart_read_data_6 \
    u_pad_cart_read_data_7
export IO_NORTH_PINS = \
    u_pad_vdd_1 \
    u_pad_vss_1 \
    u_pad_cart_address_0 \
    u_pad_cart_address_1 \
    u_pad_cart_address_2 \
    u_pad_cart_address_3 \
    u_pad_cart_address_4 \
    u_pad_cart_address_5 \
    u_pad_cart_address_6 \
    u_pad_cart_address_7 \
    u_pad_cart_address_8 \
    u_pad_cart_address_9 \
    u_pad_cart_address_10 \
    u_pad_cart_address_11 \
    u_pad_cart_address_12 \
    u_pad_cart_address_13 \
    u_pad_cart_address_14
export IO_WEST_PINS = \
    u_pad_cart_address_15 \
    u_pad_cart_address_16 \
    u_pad_cart_address_17 \
    u_pad_cart_address_18 \
    u_pad_cart_address_19 \
    u_pad_cart_address_20 \
    u_pad_cart_write_data_0 \
    u_pad_cart_write_data_1 \
    u_pad_cart_write_data_2 \
    u_pad_cart_write_data_3 \
    u_pad_cart_write_data_4 \
    u_pad_cart_write_data_5 \
    u_pad_cart_write_data_6 \
    u_pad_cart_write_data_7 \
    u_pad_iovdd_1 \
    u_pad_iovss_1
