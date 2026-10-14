# Power of the finished hack_chip at the product clock with its clock pad
# seeded as a clock. constraint.sdc defines the clock on the clock pad's
# core-side pin (sg13g2_IOPad_clk/p2c, the clock tree root), and OpenSTA
# seeds switching activity only at ports: the flow's own report_power
# (6_finish.rpt, summary.json power_w) gives the clk_pad input the default
# data activity (0.1 transitions per period), which propagates through the
# pad into the whole clock tree and undercounts sequential, clock and macro
# power. This report sets the clk_pad input to the clock's own activity (two
# transitions per period, 50% duty); every other input keeps the default.
# write_sdc drops set_power_activity, so the flow's report cannot carry it.
# Run after `asic.py run` on the same work directory through ORFS `make run`
# (wiki/src/nand2tetris/chip/HAS.md, "Reproduce and pin").
source $::env(SCRIPTS_DIR)/load.tcl
load_design 6_final.odb 6_final.sdc
read_spef $::env(RESULTS_DIR)/6_final.spef
set_power_activity -input_ports [get_ports clk_pad] -activity 2 -duty 0.5
puts "clk_pad activity: [get_property [get_ports clk_pad] activity]"
report_power
