# Capture the STA process stdout as the report bundle; named markers delimit
# each report. OpenSTA report_units/clock reports do not accept > redirection.
# Source after the common reference SDC, mapped binding checks and (for final
# physical evidence) read_parasitics + set_propagated_clock [all_clocks].
if {![info exists ::n2a_report_dir]} {error "Set ::n2a_report_dir to a generated report directory"}
file mkdir $::n2a_report_dir
puts "N2A_REPORT_BEGIN units.rpt"
report_units
puts "N2A_REPORT_END units.rpt"
puts "N2A_REPORT_BEGIN clocks.rpt"
report_clock_properties
puts "N2A_REPORT_END clocks.rpt"
puts "N2A_REPORT_BEGIN clock_latency.rpt"
report_clock_latency
puts "N2A_REPORT_END clock_latency.rpt"
puts "N2A_REPORT_BEGIN clock_skew_setup.rpt"
report_clock_skew -setup
puts "N2A_REPORT_END clock_skew_setup.rpt"
puts "N2A_REPORT_BEGIN clock_skew_hold.rpt"
report_clock_skew -hold
puts "N2A_REPORT_END clock_skew_hold.rpt"
puts "N2A_REPORT_BEGIN coverage.rpt"
check_setup -verbose -no_input_delay -no_output_delay -multiple_clock -no_clock -unconstrained_endpoints -loops -generated_clocks
puts "N2A_REPORT_END coverage.rpt"
puts "N2A_REPORT_BEGIN setup.rpt"
report_checks -path_delay max -format full_clock_expanded -fields {slew capacitance fanout input_pin net} -group_path_count 100 -digits 6
puts "N2A_REPORT_END setup.rpt"
puts "N2A_REPORT_BEGIN hold.rpt"
report_checks -path_delay min -format full_clock_expanded -fields {slew capacitance fanout input_pin net} -group_path_count 100 -digits 6
puts "N2A_REPORT_END hold.rpt"
puts "N2A_REPORT_BEGIN endpoint_paths.rpt"
report_checks -unconstrained -path_delay min_max -format end -group_path_count 1000000 -endpoint_path_count 1
puts "N2A_REPORT_END endpoint_paths.rpt"
puts "N2A_REPORT_BEGIN violations.rpt"
report_check_types -violators -verbose -max_delay -min_delay -recovery -removal -clock_gating_setup -clock_gating_hold -min_pulse_width -min_period -max_slew -max_capacitance -max_fanout
puts "N2A_REPORT_END violations.rpt"
puts "N2A_REPORT_BEGIN wns_setup.rpt"
report_wns -max
puts "N2A_REPORT_END wns_setup.rpt"
puts "N2A_REPORT_BEGIN wns_hold.rpt"
report_wns -min
puts "N2A_REPORT_END wns_hold.rpt"
puts "N2A_REPORT_BEGIN tns_setup.rpt"
report_tns -max
puts "N2A_REPORT_END tns_setup.rpt"
puts "N2A_REPORT_BEGIN tns_hold.rpt"
report_tns -min
puts "N2A_REPORT_END tns_hold.rpt"
puts "N2A_REPORT_BEGIN disabled_edges.rpt"
report_disabled_edges
puts "N2A_REPORT_END disabled_edges.rpt"
write_sdc -no_timestamp [file join $::n2a_report_dir expanded_reference.sdc]
set stream [open [file join $::n2a_report_dir port_roles.tcl] w]
puts $stream [list set port_roles $::n2a_ref::roles]
puts $stream [list set io_budgets $::n2a_ref::io_records]
puts $stream [list set exact_bound_pins $::n2a_ref::used_bindings]
close $stream
# Reports are evidence, not the pass/fail evaluator. The caller MUST parse
# coverage and violations fail-closed. See ../README.md for the only expected
# check_setup data-endpoint exclusions: the two forwarded-clock output ports.
