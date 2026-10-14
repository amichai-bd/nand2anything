# PROPOSAL: n2l_asic_core, DE2-115 full profile, padless IHP core.
source [file join [file dirname [info script]] common.tcl]
# PLL is external. Related PRIMARY clocks share the declared zero-time epoch;
# no fabricated generated-clock path is drawn between unrelated input pins.
# CPU/memory are related 4:1. Device -3 ns is equivalent to {7,12} modulo 10.
create_clock -name core -period 40.000 -waveform {0.000 20.000} [n2a_ports {clk} input_clock]
create_clock -name mem -period 10.000 -waveform {0.000 5.000} [n2a_ports {clk_mem} input_clock]
create_clock -name sdram_in -period 10.000 -waveform {7.000 12.000} [n2a_ports {clk_sdram} input_clock]
create_clock -name pixel -period 40.000 -waveform {0.000 20.000} [n2a_ports {clk_vga} input_clock]
create_clock -name dac_in -period 40.000 -waveform {20.000 40.000} [n2a_ports {clk_vga_dac} input_clock]
create_clock -name jtag -period 100.000 -waveform {0.000 50.000} [n2a_ports {jtag_tck} input_clock]
create_generated_clock -name sdram_device -source [n2a_exact_ports {clk_sdram}] -divide_by 1 [n2a_ports {DRAM_CLK} output_clock]
create_generated_clock -name vga_dac -source [n2a_exact_ports {clk_vga_dac}] -divide_by 1 [n2a_ports {VGA_CLK} output_clock]

n2a_in [n2a_bus DRAM_DQ_i 32] sdram_device 1.700 7.000
set sdram_out [concat [n2a_bus DRAM_ADDR 13] [n2a_bus DRAM_BA 2] [n2a_bus DRAM_DQM 4] [n2a_bus DRAM_DQ_o 32] {DRAM_CKE DRAM_CS_N DRAM_RAS_N DRAM_CAS_N DRAM_WE_N DRAM_DQ_oe}]
n2a_out $sdram_out sdram_device -1.800 2.500
n2a_out [concat [n2a_bus VGA_R 8] [n2a_bus VGA_G 8] [n2a_bus VGA_B 8]] vga_dac -2.000 0.700
n2a_out {VGA_HS VGA_VS} pixel 0.000 0.000
n2a_in [concat {jtag_tdi jtag_capture jtag_shift jtag_update jtag_update_ir} [n2a_bus jtag_ir 2]] jtag 0.000 10.000 1
n2a_out {jtag_tdo} jtag 0.000 10.000
n2a_in {async_reset clocks_valid status_key UART_RX PS2_CLK PS2_DAT} core 0.000 1.000
set slow_out [concat {UART_TX VGA_BLANK_N VGA_SYNC_N} [n2a_bus LEDR 18] [n2a_bus LEDG 9]]
foreach segment {HEX0 HEX1 HEX2 HEX3 HEX4 HEX5 HEX6 HEX7} {set slow_out [concat $slow_out [n2a_bus $segment 7]]}
# Declared common 10 ns presentation/serial budget replaces the board's
# unconstrained/false-pathed slow outputs, including constant outputs.
n2a_out $slow_out core 0.000 10.000
set ::n2a_ref::root_clocks {core mem sdram_in pixel dac_in jtag}
n2a_common_electrical

set_false_path -from [n2a_exact_ports {async_reset clocks_valid}] -to [n2a_pins root_reset_async 2]
n2a_pins root_reset_second_d 1
# UART_RX fans into TWO live PHY synchronizers: boot and console.
n2a_scalar_cdc [n2a_exact_ports {UART_RX}] uart_first_d uart_second_d 2
n2a_scalar_cdc [n2a_exact_ports {PS2_CLK}] ps2_clock_first_d ps2_clock_second_d
n2a_scalar_cdc [n2a_exact_ports {PS2_DAT}] ps2_data_first_d ps2_data_second_d
n2a_jtag_exceptions

# Board/MAS pixel CDC intent, narrowed to actual first-stage endpoints.
# Nominal clocks retain their specified equal frequency/phase. No clock-wide
# group masks an accidental unreviewed CPU/pixel path. Dual-clock RAM views
# must preserve their independent ports; see ../README.md for memory coverage.
n2a_scalar_cdc [get_clocks core] pixel_settings_first_d pixel_settings_second_d 9
n2a_scalar_cdc [get_clocks pixel] pixel_status_first_d pixel_status_second_d 3
n2a_scalar_cdc [get_clocks core] pixel_reset_first_d pixel_reset_second_d

# Exact existing registered protocol sources only; no clock-wide multicycle.
set request_q [n2a_launch memory_request_q]
set hold_view_q [n2a_launch memory_hold_view_q]
set dq_capture_d [n2a_pins sdram_dq_capture_d 32]
set_multicycle_path -setup -end 4 -from $request_q -to [get_clocks mem]
set_multicycle_path -hold -end 3 -from $request_q -to [get_clocks mem]
set_multicycle_path -setup -start 4 -from $hold_view_q -to [get_clocks core]
set_multicycle_path -hold -start 3 -from $hold_view_q -to [get_clocks core]
set_multicycle_path -setup -end 2 -from [get_clocks sdram_device] -to $dq_capture_d
# Deliberately NO DQ hold multicycle. Expected launch/capture 13 ns setup,
# next-beat hold relationship +3 ns; phase/reset/quiesce paths remain 10 ns.
n2a_port_coverage 51 172 {core mem sdram_in pixel dac_in jtag sdram_device vga_dac}
