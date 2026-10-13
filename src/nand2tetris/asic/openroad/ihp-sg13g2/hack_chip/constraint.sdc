current_design hack_chip

# The 25 MHz n2t product clock (wiki/src/nand2tetris/core/HAS.md), 40.0 ns,
# defined on the clock input pad's core-side pin. tools/asic/asic.py may set
# N2A_CLOCK_PERIOD (in ns) for a study clock sweep; that is an estimate,
# never a product clock change.
set clk_name core_clock
set clk_pin_name sg13g2_IOPad_clk/p2c
set clk_period 40.0
if { [info exists ::env(N2A_CLOCK_PERIOD)] } {
  set clk_period $::env(N2A_CLOCK_PERIOD)
}
set clk_io_pct 0.2

create_clock -name $clk_name -period $clk_period [get_pins $clk_pin_name]
set clk_io_name vclk_$clk_name
create_clock -name $clk_io_name -period $clk_period

# Board-level IO budgets at the pad pins: 20% of the period in and out, as
# in the block configs. The external program memory sees the rest of the
# cycle (pad out, memory access, pad in).
set non_clock_inputs [lsearch -inline -all -not -exact [all_inputs] [get_ports clk_pad]]
set_input_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name $non_clock_inputs
set_output_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name [all_outputs]
set_driving_cell -lib_cell sg13g2_IOPadIn -pin pad [all_inputs]
set_load -pin_load 5 [all_outputs]
