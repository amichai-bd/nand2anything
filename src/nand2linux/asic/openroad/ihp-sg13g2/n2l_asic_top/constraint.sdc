current_design n2l_asic_top

# nand2linux ASIC top timing (wiki/src/nand2linux/platform/HAS.md "ASIC top
# and clocking"). Product clocks: clk_mem 100 MHz from its pad, clk_cpu its
# divide-by-4 with rising edges aligned (the CPU/MC 25 MHz domain),
# DRAM_CLK the forwarded ~clk_mem, clk_pix 25 MHz from its own pad with
# the DAC clock ~clk_pix, and the JTAG keyboard endpoint's TCK.
# tools/asic/asic.py may set N2A_CLOCK_PERIOD (ns) for a study sweep: it is
# the clk_cpu period and clk_mem keeps the 4:1 ratio; the pixel and JTAG
# clocks stay at their product periods. That is an estimate, never a
# product clock change.
#
# Exceptions marked "PRODUCT EXCEPTION" are carried 1:1 from the Quartus
# product SDC src/nand2linux/fpga/n2l_de2_115.sdc; no other exception is
# added here. IO budgets marked "FPGA-DERIVED" are the DE2-115 board values
# and must be re-derived for IHP pads and a package.

set cpu_period 40.0
if { [info exists ::env(N2A_CLOCK_PERIOD)] } {
  set cpu_period $::env(N2A_CLOCK_PERIOD)
}
set mem_period [expr {$cpu_period / 4.0}]
set pix_period 40.0
set tck_period 100.0

# A named endpoint set that matches nothing is a constraint failure, as in
# the product SDC.
proc n2l_required {collection description} {
  if { [llength $collection] == 0 } {
    error "n2l_asic_top: missing timing collection: $description"
  }
  return $collection
}

# Registers of one packed field: cells driving <prefix>[low..high].
proc n2l_field {prefix low high} {
  set cells {}
  for {set bit $low} {$bit <= $high} {incr bit} {
    foreach cell [get_cells -quiet "${prefix}\\\[${bit}\\\]*"] {
      lappend cells $cell
    }
  }
  return $cells
}

#----------------------------------------------------------
# Clocks
#----------------------------------------------------------

create_clock -name clk_mem -period $mem_period [get_ports clk_mem]

# The divider output: the clk_mem-selected multiplexer that drives clk_cpu
set clk_cpu_source [n2l_required \
  [get_pins -of_objects [get_nets clk_cpu] -filter "direction == output"] clk_cpu_driver]
create_generated_clock -name clk_cpu -source [get_ports clk_mem] -divide_by 4 $clk_cpu_source

# Forwarded device clock: the device edge half a controller cycle after
# each launch (replaces the board's c2 at -3 ns, device edge +7 ns)
create_generated_clock -name sdram_clk -source [get_ports clk_mem] -divide_by 1 -invert \
  [get_ports DRAM_CLK]

create_clock -name clk_pix -period $pix_period [get_ports clk_pix]
create_generated_clock -name vga_dac_clk -source [get_ports clk_pix] -divide_by 1 -invert \
  [get_ports VGA_CLK]

create_clock -name jtag_tck -period $tck_period [get_ports jtag_tck]

# PRODUCT EXCEPTION: the CPU/memory group and the pixel group are
# asynchronous (two-flop synchronizers and dual-clock RAMs in n2l_vga).
# JTAG stays timed against both, as in the product SDC.
set_clock_groups -asynchronous \
  -group [get_clocks {clk_mem clk_cpu sdram_clk}] \
  -group [get_clocks {clk_pix vga_dac_clk}]

#----------------------------------------------------------
# SDRAM (FPGA-DERIVED budgets; the capture relationship is the ASIC one)
#----------------------------------------------------------

# FPGA-DERIVED: IS42S16320D -7 with the DE2-115 board margin.
set dram_outputs [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQM[*] DRAM_RAS_N DRAM_WE_N}]
set_output_delay -clock sdram_clk -max 2.5 $dram_outputs
set_output_delay -clock sdram_clk -min -1.8 $dram_outputs
set_input_delay -clock sdram_clk -max 7.0 [get_ports {DRAM_DQ[*]}]
set_input_delay -clock sdram_clk -min 1.7 [get_ports {DRAM_DQ[*]}]

# PRODUCT EXCEPTION: read data launched by a device edge is captured one
# full controller cycle after the next controller edge. With the device
# edge at +5 ns (board: +7 ns) the setup window is 15 ns (board: 13 ns)
# and the default hold check sits 5 ns after the device edge (board: 3 ns).
set captures [n2l_required \
  [get_cells -quiet {*u_n2l_sdram_ctrl.g_fast_io.dq_input_q*}] dq_input_capture]
set_multicycle_path -setup -end 2 -from [get_clocks sdram_clk] -to $captures

#----------------------------------------------------------
# 4:1 synchronous crossing (n2l_sdram_crossing)
#----------------------------------------------------------

# PRODUCT EXCEPTION: only the registered mailbox request has the aligned
# 40 ns budget into clk_mem, and only the aligned hold view into clk_cpu.
# The phase toggle/copy/counter, reset release and warm controls keep
# 10 ns paths.
set qualified [n2l_required [get_cells -quiet {*u_crossing.request_q*}] registered_request]
set views [n2l_required [get_cells -quiet {*u_crossing.xdom_hold_view*}] aligned_hold_view]
set_multicycle_path -setup -end 4 -from $qualified -to [get_clocks clk_mem]
set_multicycle_path -hold -end 3 -from $qualified -to [get_clocks clk_mem]
set_multicycle_path -setup -start 4 -from $views -to [get_clocks clk_cpu]
set_multicycle_path -hold -start 3 -from $views -to [get_clocks clk_cpu]

#----------------------------------------------------------
# JTAG keyboard endpoint (n2a_jtag_keyboard)
#----------------------------------------------------------

# PRODUCT EXCEPTION: the held command and response buses cross between
# TCK and clk_cpu under the request/acknowledge synchronizers. Field bit
# ranges are those of n2a_types_pkg jtag_keyboard_scan_t (scan_q: command
# [141:78], response [77:14]) and jtag_keyboard_system_t (q: command
# [250:187], response [122:59]).
set kbd *u_jtag_keyboard
set scan_command [n2l_required [n2l_field ${kbd}.scan_q 78 141] command_hold]
set sys_command [n2l_required [n2l_field ${kbd}.q 187 250] command_capture]
set sys_response [n2l_required [n2l_field ${kbd}.q 59 122] response_hold]
set scan_response [n2l_required [n2l_field ${kbd}.scan_q 14 77] response_capture]
set_max_delay 80.0 -from $scan_command -to $sys_command
set_min_delay 0.0 -from $scan_command -to $sys_command
set_max_delay 100.0 -from $sys_response -to $scan_response
set_min_delay 0.0 -from $sys_response -to $scan_response
foreach instance {u_req u_ack u_sys_reset u_scan_reset} {
  set_false_path -to [n2l_required [n2l_field ${kbd}.${instance}.stages_q 0 0] "$instance first stage"]
  n2l_required [n2l_field ${kbd}.${instance}.stages_q 1 1] "$instance second stage"
}

# PRODUCT EXCEPTION (mapped): the hub's scan signals arrive like the board's
# TDI/TMS against the falling TCK edge and TDO leaves like the board's TDO.
set jtag_inputs [get_ports {jtag_tdi jtag_ir[*] jtag_capture jtag_shift jtag_update jtag_update_ir}]
set_input_delay -clock jtag_tck -clock_fall -max 10.0 $jtag_inputs
set_input_delay -clock jtag_tck -clock_fall -min 0.0 $jtag_inputs
set_output_delay -clock jtag_tck -max 10.0 [get_ports jtag_tdo]
set_output_delay -clock jtag_tck -min 0.0 [get_ports jtag_tdo]

#----------------------------------------------------------
# Other IO
#----------------------------------------------------------

# PRODUCT EXCEPTION: asynchronous inputs are synchronized by their
# consumers (n2l_reset_sync, n2l_uart_phy, n2a_ps2_rx's n2a_cdc_bit_sync
# pair); the console TX is not timed.
set_false_path -from [get_ports {rst_n UART_RX PS2_CLK PS2_DAT}]
set_false_path -to [get_ports UART_TX]

# FPGA-DERIVED: ADV7123 RGB setup 0.2 ns / hold 1.5 ns with 0.5 ns board
# skew against the DAC clock at the pin; HS/VS registered pixel outputs
# with a zero external budget.
set_output_delay -clock vga_dac_clk -max 0.7 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*]}]
set_output_delay -clock vga_dac_clk -min -2.0 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*]}]
set_output_delay -clock clk_pix 0.0 [get_ports {VGA_HS VGA_VS}]
