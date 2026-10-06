current_design hack_cpu

# 25 MHz integration clock on clk_i (wiki/src/nand2tetris/core/HAS.md).
# 40 ns is that contract, not a relaxed stand-in for a missing n2t spec.
# First floorplan constraint only; not a closed sky130 timing signoff.
set clk_name core_clock
set clk_port_name clk_i
set clk_period 40.0
set clk_io_pct 0.2

set clk_port [get_ports $clk_port_name]

create_clock -name $clk_name -period $clk_period $clk_port
set clk_io_name vclk_$clk_name
create_clock -name $clk_io_name -period $clk_period

set non_clock_inputs [all_inputs -no_clocks]

set_input_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name $non_clock_inputs
set_output_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name [all_outputs]
