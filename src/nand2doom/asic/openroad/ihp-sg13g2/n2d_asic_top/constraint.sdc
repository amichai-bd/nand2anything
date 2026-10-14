# Shared reference constraint for the full-SoC n2d_asic_top
# (wiki/src/nand2doom/platform/HAS.md "ASIC top"), in ns. It is the baseline
# every ihp-sg13g2 entry reads unchanged, not an entry: entries add no false
# paths, multicycles or disabled arcs. It translates the product constraint
# src/nand2doom/fpga/n2d_de2_115.sdc 1:1; the PLL becomes the clk_25_i pad.
#
# Every IO budget below is FPGA-derived (DE2-115 board, Cyclone IV E pads)
# and is to be re-derived for IHP pads; the values stay until that issue.
current_design n2d_asic_top

# The 25 MHz product clock (40 ns). It is named core_clock because
# tools/asic/asic.py reads the ORFS timing__fmax__clock:core_clock metric.
# N2A_CLOCK_PERIOD sets a study period for estimates only; it never changes
# the product clock, and the absolute IO budgets below do not scale with it.
set clk_period 40.0
if { [info exists ::env(N2A_CLOCK_PERIOD)] } {
  set clk_period $::env(N2A_CLOCK_PERIOD)
}
create_clock -name core_clock -period $clk_period [get_ports clk_25_i]

# Forwarded clocks: DRAM_CLK and VGA_CLK are the inverted 25 MHz clock, so
# the SDRAM and the VGA DAC sample half a cycle after the rising launch.
create_generated_clock -name sdram_clock -source [get_ports clk_25_i] \
  -divide_by 1 -invert [get_ports dram_clk_o]
create_generated_clock -name vga_dac_clock -source [get_ports clk_25_i] \
  -divide_by 1 -invert [get_ports vga_clk_o]

# --- Product exceptions (carried 1:1 from n2d_de2_115.sdc) ---------------
# JTAG keyboard endpoint (n2a_jtag_keyboard in n2d_system, io/HAS.md): TCK is
# the scan clock. No clock groups: the command/response mailbox buses between
# the TCK and system domains stay timed by max-delay; only the first stages
# of the named scalar/reset synchronizers are cut. Each collection must
# exist, so a renamed or removed endpoint fails here instead of going
# unconstrained.
create_clock -name jtag_tck -period 100.0 [get_ports jtag_tck_i]

# Endpoint flops by their synthesized name, <path>u_jtag_keyboard<sep><reg>[bit]
# (Yosys rename -wire, any hierarchy separator). Packed-struct field names do
# not survive synthesis, so the mailbox fields are bit ranges of the
# n2a_types_pkg records: jtag_keyboard_scan_t scan_q (206 bits) has command
# [141:78] and response [77:14]; jtag_keyboard_system_t q (254 bits) has
# command [250:187] and response [122:59].
proc n2d_jtag_cells {pattern lo hi description} {
  set picked {}
  foreach cell [get_cells -hierarchical -quiet *] {
    if { [regexp "u_jtag_keyboard\[./\]${pattern}\\\[(\[0-9\]+)\\\]" \
            [get_full_name $cell] -> bit] && $bit >= $lo && $bit <= $hi } {
      lappend picked $cell
    }
  }
  if { [llength $picked] == 0 } {
    error "Missing JTAG timing collection: $description"
  }
  return $picked
}
set scan_command [n2d_jtag_cells {scan_q} 78 141 command_hold]
set system_command [n2d_jtag_cells {q} 187 250 command_capture]
set system_response [n2d_jtag_cells {q} 59 122 response_hold]
set scan_response [n2d_jtag_cells {scan_q} 14 77 response_capture]
set_max_delay 80.0 -from $scan_command -to $system_command
set_min_delay 0.0 -from $scan_command -to $system_command
set_max_delay 100.0 -from $system_response -to $scan_response
set_min_delay 0.0 -from $system_response -to $scan_response
foreach instance {u_req u_ack u_sys_reset u_scan_reset} {
  set_false_path -to [n2d_jtag_cells "${instance}\[./\]stages_q" 0 0 "$instance first stage"]
  n2d_jtag_cells "${instance}\[./\]stages_q" 1 1 "$instance second stage"
}

# Scan-port IO against TCK (FPGA-derived: the hub's TDI/TMS and TDO pins).
set jtag_inputs [get_ports {jtag_tdi_i jtag_capture_i jtag_shift_i jtag_update_i
                            jtag_update_ir_i jtag_ir_i[*]}]
set_input_delay -clock jtag_tck -clock_fall -max 10.0 $jtag_inputs
set_input_delay -clock jtag_tck -clock_fall -min 0.0 $jtag_inputs
set_output_delay -clock jtag_tck -max 10.0 [get_ports jtag_tdo_o]
set_output_delay -clock jtag_tck -min 0.0 [get_ports jtag_tdo_o]

# Asynchronous inputs terminate in the protocol/reset synchronizers
# (product false paths; FPGA-derived 1 ns input budget).
set async_inputs [get_ports {reset_n_i uart_rx_i ps2_clk_i ps2_data_i}]
set_input_delay -clock core_clock -max 1.0 $async_inputs
set_input_delay -clock core_clock -min 0.0 $async_inputs
set_false_path -from $async_inputs

# --- IO budgets (FPGA-derived, to be re-derived for IHP pads) -------------
# ISSI IS42S16320D CL2 with 1 ns board allowance: tAC=6, tOH=2.5, tIS=1.8,
# tIH=0.8 ns. Reads are captured on the following rising edge.
set_input_delay -clock sdram_clock -max 7.0 [get_ports {dram_dq_i[*]}]
set_input_delay -clock sdram_clock -min 1.5 [get_ports {dram_dq_i[*]}]
set sdram_outputs [get_ports {dram_addr_o[*] dram_ba_o[*] dram_cas_n_o
                              dram_cke_o dram_cs_n_o dram_dq_o[*] dram_dq_oe_o
                              dram_dqm_o[*] dram_ras_n_o dram_we_n_o}]
set_output_delay -clock sdram_clock -max 2.8 $sdram_outputs
set_output_delay -clock sdram_clock -min -1.8 $sdram_outputs
# ADV7123 RGB inputs against the DAC clock: setup 0.2 ns and hold 1.5 ns,
# each with 0.5 ns board skew.
set rgb_outputs [get_ports {vga_r_o[*] vga_g_o[*] vga_b_o[*]}]
set_output_delay -clock vga_dac_clock -max 0.7 $rgb_outputs
set_output_delay -clock vga_dac_clock -min -2.0 $rgb_outputs
# Sync and serial outputs have no external capture clock: a 10 ns pad bound
# (one quarter pixel) and no external hold need.
set slow_outputs [get_ports {vga_hs_o vga_vs_o uart_tx_o}]
set_output_delay -clock core_clock -source_latency_included -max 10.0 $slow_outputs
set_output_delay -clock core_clock -source_latency_included -min 0.0 $slow_outputs
