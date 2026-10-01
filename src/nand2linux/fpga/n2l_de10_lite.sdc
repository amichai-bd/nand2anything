# nand2linux DE10-Lite timing constraints (issue #52, wiki/src/fpga/n2l-de10-lite.md).
# 50 MHz board oscillator; the PLL makes the 25 MHz SoC clock (c0) and the
# 180-degree SDRAM device clock (c1) that leaves on DRAM_CLK.

create_clock -name clk_50 -period 20.000 [get_ports {MAX10_CLK1_50}]
derive_pll_clocks

# The SoC clock (c0) and the VGA pixel clock (c2) are separate domains joined
# by two-flop synchronisers and dual-clock RAMs (n2l_vga, #74): no timed paths
set_clock_groups -asynchronous \
    -group [get_clocks {u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[0] u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[1] sdram_clk}] \
    -group [get_clocks {u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[2]}]

# The SDRAM device clock as it appears at the pin: the PLL's c1 output
create_generated_clock -name sdram_clk \
    -source [get_pins -compatibility_mode {*u_n2l_de10_pll*|pll1|clk[1]}] \
    [get_ports {DRAM_CLK}]

# IS42S16320D-7 at 25 MHz against the device clock (n2l-de10-lite.md "SDRAM
# Timing"): command/address/data setup tIS 1.5 ns, hold tIH 0.8 ns, read data
# access tAC 6.0 ns (CL2) and hold tOH 2.7 ns, each with 1 ns of board margin.
# The controller launches on the SoC clock (0 degrees), the device samples on
# the 180-degree clock: 20 ns of launch-to-latch on both directions.
set_output_delay -clock sdram_clk -max 2.5 [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQML DRAM_DQMH DRAM_RAS_N DRAM_WE_N}]
set_output_delay -clock sdram_clk -min -1.8 [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQML DRAM_DQMH DRAM_RAS_N DRAM_WE_N}]
set_input_delay -clock sdram_clk -max 7.0 [get_ports {DRAM_DQ[*]}]
set_input_delay -clock sdram_clk -min 1.7 [get_ports {DRAM_DQ[*]}]

# Asynchronous board inputs are synchronised by their consumers (n2l_reset_sync,
# n2l_uart_phy, n2a_ps2_rx's n2a_cdc_bit_sync pair for PS2_CLK/PS2_DAT, #74);
# LEDs and the console TX are not timed.
set_false_path -from [get_ports {KEY[*] UART_RX PS2_CLK PS2_DAT}]
set_false_path -to [get_ports {LEDR[*] UART_TX}]
set_output_delay -clock [get_clocks {u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[2]}] 0 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_HS VGA_VS}]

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
    -group [get_clocks {u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[0] u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[1] sdram_clk}] \
    -group [get_clocks {u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[2]}]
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
