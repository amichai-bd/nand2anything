project_open n2l_study312
create_timing_netlist
read_sdc
update_timing_netlist
set mem {u_altpll|auto_generated|pll1|clk[1]}
set cpu {u_altpll|auto_generated|pll1|clk[0]}
foreach {corner cond} {slow_85c 7_slow_1200mv_85c slow_0c 7_slow_1200mv_0c fast_0c MIN_fast_1200mv_0c} {
  set_operating_conditions $cond
  update_timing_netlist
  report_timing -setup -from [get_ports {DRAM_DQ[*]}] -npaths 5 -detail summary -file focus_${corner}_dqin_setup.txt
  report_timing -hold  -from [get_ports {DRAM_DQ[*]}] -npaths 5 -detail summary -file focus_${corner}_dqin_hold.txt
  report_timing -setup -to [get_ports {DRAM_*}] -npaths 5 -detail summary -file focus_${corner}_out_setup.txt
  report_timing -hold  -to [get_ports {DRAM_*}] -npaths 5 -detail summary -file focus_${corner}_out_hold.txt
  report_timing -setup -from_clock $cpu -to_clock $mem -npaths 5 -detail summary -file focus_${corner}_cpu2mem_setup.txt
  report_timing -hold  -from_clock $cpu -to_clock $mem -npaths 5 -detail summary -file focus_${corner}_cpu2mem_hold.txt
  report_timing -setup -from_clock $mem -to_clock $cpu -npaths 5 -detail summary -file focus_${corner}_mem2cpu_setup.txt
  report_timing -hold  -from_clock $mem -to_clock $cpu -npaths 5 -detail summary -file focus_${corner}_mem2cpu_hold.txt
  report_timing -setup -from_clock $mem -to_clock $mem -npaths 30 -detail summary -file focus_${corner}_mem_setup.txt
  report_timing -hold  -from_clock $mem -to_clock $mem -npaths 5 -detail summary -file focus_${corner}_mem_hold.txt
}
project_close
