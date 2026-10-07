# #312 study: 100 MHz memory domain feasibility (DE2-115 device, no board)
create_clock -name clk_50 -period 20.000 [get_ports {CLOCK_50}]
derive_pll_clocks
derive_clock_uncertainty
set clk_cpu  {u_altpll|auto_generated|pll1|clk[0]}
set clk_mem  {u_altpll|auto_generated|pll1|clk[1]}
set clk_dram {u_altpll|auto_generated|pll1|clk[2]}
create_generated_clock -name sdram_clk -source [get_pins -compatibility_mode {*u_altpll*|pll1|clk[2]}] [get_ports {DRAM_CLK}]
# The SDRAM I/O budget of n2l_de2_115.sdc (IS42S16320 -7), against the shifted device clock
set_output_delay -clock sdram_clk -max 2.5  [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQM[*] DRAM_RAS_N DRAM_WE_N}]
set_output_delay -clock sdram_clk -min -1.8 [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQM[*] DRAM_RAS_N DRAM_WE_N}]
set_input_delay  -clock sdram_clk -max 7.0  [get_ports {DRAM_DQ[*]}]
set_input_delay  -clock sdram_clk -min 1.7  [get_ports {DRAM_DQ[*]}]
# Slow-to-fast: a clk_cpu launch is consumed only in the last clk_mem cycle of
# the slow period (xdom_last), so it has the full 40 ns
# Only the mem_last-qualified request registers (the TQ-side stand-ins); the
# phase toggle, reset release and quiesce keep their single-cycle check
set qualified [get_registers {fetch_q* data_q* fill_q* fetch_id_q* fill_id_q* fill_demand_q promote_q promote_line_q* wr_q* wr_line_q*}]
set_multicycle_path -setup -end 4 -from $qualified -to [get_clocks $clk_mem]
set_multicycle_path -hold  -end 3 -from $qualified -to [get_clocks $clk_mem]
# Read capture: the device launches a beat on its edge (-3 ns relative to
# clk_mem); it is latched by the clk_mem edge one full period after the next
# one (13 ns later), the standard DE2-115 100 MHz relationship
set_multicycle_path -setup -end 2 -from [get_clocks sdram_clk] -to [get_clocks $clk_mem]
# No hold multicycle: DQ changes every 10 ns, so the hold check stays against
# the next beat (launched +7 ns, captured +10 ns: a +3 ns relationship)
# Fast to slow: only the aligned-edge view registers (loaded in the mem_last
# cycle, stable for the whole next clk_cpu period)
set_multicycle_path -setup -start 4 -from [get_registers {*xdom_hold_view*}] -to [get_clocks $clk_cpu]
set_multicycle_path -hold  -start 3 -from [get_registers {*xdom_hold_view*}] -to [get_clocks $clk_cpu]
