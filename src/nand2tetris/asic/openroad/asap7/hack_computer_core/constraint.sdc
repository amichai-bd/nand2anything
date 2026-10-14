current_design hack_computer_core

# The 25 MHz n2t product clock on clk_i (wiki/src/nand2tetris/core/HAS.md):
# 40000 ps. tools/asic/asic.py may set N2A_CLOCK_PERIOD (in ps) for a study
# clock sweep; that is an estimate, never a product clock change.
set clk_name core_clock
set clk_port_name clk_i
set clk_period 40000
if { [info exists ::env(N2A_CLOCK_PERIOD)] } {
  set clk_period $::env(N2A_CLOCK_PERIOD)
}
set clk_io_pct 0.2

set clk_port [get_ports $clk_port_name]

create_clock -name $clk_name -period $clk_period $clk_port
set clk_io_name vclk_$clk_name
create_clock -name $clk_io_name -period $clk_period

set non_clock_inputs [all_inputs -no_clocks]

set_input_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name $non_clock_inputs
set_output_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name [all_outputs]
