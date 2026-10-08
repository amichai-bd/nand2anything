# nand2linux DE2-115 timing: CPU/MC c0 25 MHz, controller c1 100 MHz,
# device c2 100 MHz/-3ns; pixel/DAC c3/c4 25 MHz/0,180 degrees.

create_clock -name clk_50 -period 20.000 [get_ports {CLOCK_50}]
derive_pll_clocks

# The ADV7123 sampling clock as it appears at the VGA_CLK pin: the PLL's c4
# output (25 MHz, 180 degrees) through its general-routing output path
create_generated_clock -name vga_dac_clk \
    -source [get_pins -compatibility_mode {*u_n2l_de2_115_pll*|pll1|clk[4]}] \
    [get_ports {VGA_CLK}]

# The SDRAM device clock as it appears at the pin: the PLL's c2 output
create_generated_clock -name sdram_clk \
    -source [get_pins -compatibility_mode {*u_n2l_de2_115_pll*|pll1|clk[2]}] \
    [get_ports {DRAM_CLK}]

# The SoC clock (c0) and the VGA pixel clock (c3) are separate domains joined
# by two-flop synchronisers and dual-clock RAMs (n2l_vga): no timed paths
set_clock_groups -asynchronous \
    -group [get_clocks {u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0] u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[1] u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[2] sdram_clk}] \
    -group [get_clocks {u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[3] u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[4] vga_dac_clk}]

# IS42S16320D -7 and conservative board margin, against device c2 (-3 ns).
# Commands arrive for the next device edge (+7 ns). Input capture is a full
# cycle after the next controller edge (13 ns after its launch edge).
set_output_delay -clock sdram_clk -max 2.5 [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQM[*] DRAM_RAS_N DRAM_WE_N}]
set_output_delay -clock sdram_clk -min -1.8 [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQM[*] DRAM_RAS_N DRAM_WE_N}]
set_input_delay -clock sdram_clk -max 7.0 [get_ports {DRAM_DQ[*]}]
set_input_delay -clock sdram_clk -min 1.7 [get_ports {DRAM_DQ[*]}]

# Only registered mailbox request sources have the aligned 40 ns budget.
# The phase toggle/copy/counter, reset recovery and warm quiesce/pending
# controls retain actual 10 ns paths: no clock-wide multicycle exception.
set clk_cpu {u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0]}
set clk_mem {u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[1]}
proc n2l_memory_required {collection description} {
    set synthesis [expr {[info exists ::TimeQuestInfo(nameofexecutable)] &&
                         $::TimeQuestInfo(nameofexecutable) eq "quartus_map"}]
    if {[get_collection_size $collection] == 0 && !$synthesis} {
        error "Missing memory timing collection: $description"
    }
    return $collection
}
set qualified [n2l_memory_required [get_registers {*u_crossing*request_q*}] registered_request]
set views [n2l_memory_required [get_registers {*u_crossing*xdom_hold_view*}] aligned_hold_view]
set captures [n2l_memory_required [get_registers {*u_n2l_sdram_ctrl*g_fast_io*dq_input_q*}] dq_input_capture]
set_multicycle_path -setup -end 4 -from $qualified -to [get_clocks $clk_mem]
set_multicycle_path -hold -end 3 -from $qualified -to [get_clocks $clk_mem]
set_multicycle_path -setup -start 4 -from $views -to [get_clocks $clk_cpu]
set_multicycle_path -hold -start 3 -from $views -to [get_clocks $clk_cpu]
set_multicycle_path -setup -end 2 -from [get_clocks sdram_clk] -to $captures
# No DQ hold multicycle. The NEXT beat launch/capture relationship is +3 ns.

# Asynchronous board inputs are synchronised by their consumers (n2l_reset_sync,
# n2l_uart_phy, n2a_ps2_rx's n2a_cdc_bit_sync pair for PS2_CLK/PS2_DAT);
# LEDs, 7-segment digits, the console TX and the constant DAC controls are not timed.
set_false_path -from [get_ports {KEY[*] UART_RX PS2_CLK PS2_DAT}]
set_false_path -to [get_ports {LEDR[*] LEDG[*] HEX0[*] HEX1[*] HEX2[*] HEX3[*] HEX4[*] HEX5[*] HEX6[*] HEX7[*] UART_TX VGA_BLANK_N VGA_SYNC_N}]
# ADV7123 (3.3 V) RGB inputs against the DAC clock at the pin: data setup
# 0.2 ns and hold 1.5 ns, each with 0.5 ns of board skew. The raster launches
# on c3 and the DAC samples on the 180-degree VGA_CLK, half a pixel later.
set_output_delay -clock vga_dac_clk -max 0.7 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*]}]
set_output_delay -clock vga_dac_clk -min -2.0 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*]}]
# HS/VS go straight to the monitor, which tolerates far more skew; they stay
# registered pixel-clock outputs with a zero external budget
set_output_delay -clock [get_clocks {u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[3]}] 0 [get_ports {VGA_HS VGA_VS}]

# JTAG mailbox buses stay timed: no asynchronous clock group for this pair.
# Vendor hub SDC creates a global group; remove it and restore only the existing
# SoC/pixel split. Missing mailbox/scalar endpoints are a constraint failure in
# the fitter and timing analyzer. Synthesis-stage physical synthesis evaluates
# this file before the JTAG debug fabric exists; failing there only disables
# its timing-driven optimization, so the check is skipped under quartus_map.
proc n2l_jtag_required {collection description} {
    set synthesis [expr {[info exists ::TimeQuestInfo(nameofexecutable)] &&
                         $::TimeQuestInfo(nameofexecutable) eq "quartus_map"}]
    if {[get_collection_size $collection] == 0 && !$synthesis} {
        error "Missing JTAG timing collection: $description"
    }
    return $collection
}
remove_clock_groups -all
set_clock_groups -asynchronous \
    -group [get_clocks {u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0] u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[1] u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[2] sdram_clk}] \
    -group [get_clocks {u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[3] u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[4] vga_dac_clk}]
remove_clock [n2l_jtag_required [get_clocks {altera_reserved_tck}] vendor_tck]
create_clock -name jtag_tck -period 100.000 [n2l_jtag_required [get_ports {altera_reserved_tck}] tck]
set_max_delay 80.000 -from [n2l_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.command[*]}] command_hold] -to [n2l_jtag_required [get_registers {*u_jtag_keyboard*|q.command[*]}] command_capture]
set_min_delay 0.000 -from [n2l_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.command[*]}] command_hold] -to [n2l_jtag_required [get_registers {*u_jtag_keyboard*|q.command[*]}] command_capture]
set_max_delay 100.000 -from [n2l_jtag_required [get_registers {*u_jtag_keyboard*|q.response[*]}] response_hold] -to [n2l_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.response[*]}] response_capture]
set_min_delay 0.000 -from [n2l_jtag_required [get_registers {*u_jtag_keyboard*|q.response[*]}] response_hold] -to [n2l_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.response[*]}] response_capture]
foreach instance {u_req u_ack u_sys_reset u_scan_reset} {
    set_false_path -to [n2l_jtag_required [get_registers "*u_jtag_keyboard*|${instance}|stages_q\[0\]"] "$instance first stage"]
    n2l_jtag_required [get_registers "*u_jtag_keyboard*|${instance}|stages_q\[1\]"] "$instance second stage"
}
set jtag_inputs [n2l_jtag_required [get_ports {altera_reserved_tdi altera_reserved_tms}] jtag_inputs]
set_input_delay -clock jtag_tck -clock_fall -max 10.000 $jtag_inputs
set_input_delay -clock jtag_tck -clock_fall -min 0.000 $jtag_inputs
set jtag_output [n2l_jtag_required [get_ports {altera_reserved_tdo}] jtag_output]
set_output_delay -clock jtag_tck -max 10.000 $jtag_output
set_output_delay -clock jtag_tck -min 0.000 $jtag_output

# Include the explicitly owned JTAG clock and its timed mailbox relationships.
derive_clock_uncertainty
