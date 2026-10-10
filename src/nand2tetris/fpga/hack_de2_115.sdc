# nand2tetris DE2-115 timing constraints (wiki/src/nand2tetris/fpga/DE2-115.md).
# 50 MHz board oscillator; the PLL makes the 25 MHz system clock (c0) that
# runs all of hack_computer and its 180-degree copy (c1) that leaves on VGA_CLK.
# One system clock domain; the only other clock is the JTAG TCK of the keyboard
# endpoint, whose mailbox buses stay timed against the system clock below.

create_clock -name clk_50 -period 20.000 [get_ports {CLOCK_50}]
derive_pll_clocks

# The ADV7123 sampling clock as it appears at the VGA_CLK pin (c1)
create_generated_clock -name vga_dac_clk \
    -source [get_pins -compatibility_mode {*u_hack_de2_115_pll*|pll1|clk[1]}] \
    [get_ports {VGA_CLK}]

# Asynchronous board inputs are synchronised by their consumers
# (n2a_reset_sync for KEY[0], n2a_uart_rx and n2a_ps2_rx); the UART TX line
# and the constant VGA_SYNC_N, LEDs and 7-segment digits are not timed.
set_false_path -from [get_ports {KEY[*] UART_RX PS2_CLK PS2_DAT}]
set_false_path -to [get_ports {UART_TX VGA_SYNC_N LEDR[*] LEDG[*] HEX0[*] HEX1[*] HEX2[*] HEX3[*] HEX4[*] HEX5[*] HEX6[*] HEX7[*]}]

# ADV7123 (3.3 V) RGB and BLANK inputs against the DAC clock at the pin: the
# DAC samples both on the rising CLOCK edge; setup 0.2 ns and hold 1.5 ns, each
# with 0.5 ns of board skew (the n2l budget). BLANK_N follows the raster blank
# here, so unlike n2l (tied high) it is a timed changing input.
set_output_delay -clock vga_dac_clk -max 0.7 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_BLANK_N}]
set_output_delay -clock vga_dac_clk -min -2.0 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_BLANK_N}]
# HS/VS go straight to the monitor; registered system-clock outputs with a zero budget
set_output_delay -clock [get_clocks {*u_hack_de2_115_pll*|pll1|clk[0]}] 0 [get_ports {VGA_HS VGA_VS}]

# JTAG keyboard endpoint (n2a_jtag_keyboard): the Virtual JTAG hub's TCK is
# the endpoint's scan clock. The command/response mailbox buses between the
# TCK and system domains stay timed (the nand2linux DE2-115 budget); only the
# first stages of the explicitly named scalar/reset synchronizers are cut.
# Every collection must exist in the fitter and timing analyzer; only
# synthesis (quartus_map) evaluates this file before the debug fabric exists.
proc hack_jtag_required {collection description} {
    set synthesis [expr {[info exists ::TimeQuestInfo(nameofexecutable)] &&
                         $::TimeQuestInfo(nameofexecutable) eq "quartus_map"}]
    if {[get_collection_size $collection] == 0 && !$synthesis} {
        error "Missing JTAG timing collection: $description"
    }
    return $collection
}
# The vendor hub SDC makes TCK a separate asynchronous group; drop that so the
# mailbox bus constraints below are honoured (no other groups exist here).
remove_clock_groups -all
remove_clock [hack_jtag_required [get_clocks {altera_reserved_tck}] vendor_tck]
create_clock -name jtag_tck -period 100.000 [hack_jtag_required [get_ports {altera_reserved_tck}] tck]
set_max_delay 80.000 -from [hack_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.command[*]}] command_hold] -to [hack_jtag_required [get_registers {*u_jtag_keyboard*|q.command[*]}] command_capture]
set_min_delay 0.000 -from [hack_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.command[*]}] command_hold] -to [hack_jtag_required [get_registers {*u_jtag_keyboard*|q.command[*]}] command_capture]
set_max_delay 100.000 -from [hack_jtag_required [get_registers {*u_jtag_keyboard*|q.response[*]}] response_hold] -to [hack_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.response[*]}] response_capture]
set_min_delay 0.000 -from [hack_jtag_required [get_registers {*u_jtag_keyboard*|q.response[*]}] response_hold] -to [hack_jtag_required [get_registers {*u_jtag_keyboard*|scan_q.response[*]}] response_capture]
foreach instance {u_req u_ack u_sys_reset u_scan_reset} {
    set_false_path -to [hack_jtag_required [get_registers "*u_jtag_keyboard*|${instance}|stages_q\[0\]"] "$instance first stage"]
    hack_jtag_required [get_registers "*u_jtag_keyboard*|${instance}|stages_q\[1\]"] "$instance second stage"
}
set jtag_inputs [hack_jtag_required [get_ports {altera_reserved_tdi altera_reserved_tms}] jtag_inputs]
set_input_delay -clock jtag_tck -clock_fall -max 10.000 $jtag_inputs
set_input_delay -clock jtag_tck -clock_fall -min 0.000 $jtag_inputs
set jtag_output [hack_jtag_required [get_ports {altera_reserved_tdo}] jtag_output]
set_output_delay -clock jtag_tck -max 10.000 $jtag_output
set_output_delay -clock jtag_tck -min 0.000 $jtag_output

derive_clock_uncertainty
