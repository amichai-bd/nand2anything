current_design n2m_chip

# The 25 MHz n2m product clock (wiki/src/nand2mario/system/HAS.md) enters
# through the clock pad; the clock is defined on its p2c pin, the root of
# the clock tree. 40.0 ns; tools/asic/asic.py may set N2A_CLOCK_PERIOD (in
# ns) for a study clock sweep, an estimate, never a product clock change.
set clk_name core_clock
set clk_period 40.0
if { [info exists ::env(N2A_CLOCK_PERIOD)] } {
  set clk_period $::env(N2A_CLOCK_PERIOD)
}
set clk_io_pct 0.2

# No set_ideal_network: clocks are ideal until CTS, set_propagated_clock
# follows it, and write_sdc would drop the command from 4_cts.sdc anyway.
# Power: OpenSTA seeds activity only at ports, so the default report gives
# this clock data activity; power.tcl reports with the clock-pad input
# seeded as the clock.
create_clock -name $clk_name -period $clk_period [get_pins sg13g2_IOPad_clk/p2c]
set clk_io_name vclk_$clk_name
create_clock -name $clk_io_name -period $clk_period

# Every other pad is synchronous to the clock: the cartridge device shares
# it; reset, buttons and the UART line are synchronized inside the core.
set io_pads {}
foreach port [get_ports *] {
  if { [get_full_name $port] ne "clk_pad" } {
    lappend io_pads $port
  }
}
set_input_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name $io_pads
set_output_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name $io_pads
set_load -pin_load 5 [all_outputs]
