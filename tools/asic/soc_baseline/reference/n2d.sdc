# PROPOSAL: n2d_asic_soc, DE2-115 full profile, padless IHP core.
source [file join [file dirname [info script]] common.tcl]
create_clock -name core -period 40.000 -waveform {0.000 20.000} [n2a_ports {clk_i} input_clock]
create_clock -name jtag -period 100.000 -waveform {0.000 50.000} [n2a_ports {scan_tck_i} input_clock]
create_generated_clock -name sdram_device -source [n2a_exact_ports {clk_i}] -divide_by 1 -invert [n2a_ports {sdram_clk_o} output_clock]
create_generated_clock -name vga_dac -source [n2a_exact_ports {clk_i}] -divide_by 1 -invert [n2a_ports {vga_clk_o} output_clock]

# Public-board budgets, inherited unchanged for the split digital DQ buses.
n2a_in [n2a_bus sdram_dq_i 16] sdram_device 1.500 7.000
set sdram_out [concat [n2a_bus sdram_address_o 13] [n2a_bus sdram_bank_o 2] [n2a_bus sdram_dqm_o 2] [n2a_bus sdram_dq_o 16] {sdram_cke_o sdram_cs_n_o sdram_ras_n_o sdram_cas_n_o sdram_we_n_o sdram_dq_oe_o}]
n2a_out $sdram_out sdram_device -1.800 2.800
n2a_out [concat [n2a_bus vga_red_o 4] [n2a_bus vga_green_o 4] [n2a_bus vga_blue_o 4]] vga_dac -2.000 0.700

# Neutral external TAP drives TDI/IR/state controls after the TCK falling edge.
# This extends the board TDI/TMS 0..10 ns source contract to every TAP output.
n2a_in [concat {scan_tdi_i scan_capture_i scan_shift_i scan_update_i scan_update_ir_i} [n2a_bus scan_ir_i 2]] jtag 0.000 10.000 1
n2a_out {scan_tdo_o} jtag 0.000 10.000
n2a_in {reset_ni clock_ready_i uart_rx_i ps2_clk_i ps2_data_i} core 0.000 1.000
n2a_out {uart_tx_o vga_hsync_o vga_vsync_o initialized_o halt_ack_o reset_active_o} core 0.000 10.000
set ::n2a_ref::root_clocks {core jtag}
n2a_common_electrical

# External asynchronous reset assertion/release terminates only at the two
# root reset-synchronizer async-control pins; second D and all synchronized
# reset distribution/recovery/removal stay timed. This narrows the board's
# whole-port reset cut and relies on the verified two-stage release topology.
set_false_path -from [n2a_exact_ports {reset_ni clock_ready_i}] -to [n2a_pins root_reset_async 2]
n2a_pins root_reset_second_d 1
n2a_scalar_cdc [n2a_exact_ports {uart_rx_i}] uart_first_d uart_second_d
n2a_scalar_cdc [n2a_exact_ports {ps2_clk_i}] ps2_clock_first_d ps2_clock_second_d
n2a_scalar_cdc [n2a_exact_ports {ps2_data_i}] ps2_data_first_d ps2_data_second_d
n2a_jtag_exceptions
n2a_port_coverage 30 60 {core jtag sdram_device vga_dac}
