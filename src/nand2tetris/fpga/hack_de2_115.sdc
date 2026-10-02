# nand2tetris DE2-115 timing constraints (wiki/src/nand2tetris/fpga/DE2-115.md).
# 50 MHz board oscillator; the PLL makes the 25 MHz system clock (c0) that
# runs all of hack_computer and its 180-degree copy (c1) that leaves on VGA_CLK.
# One clock domain: no clock groups are needed.

create_clock -name clk_50 -period 20.000 [get_ports {CLOCK_50}]
derive_pll_clocks

# The ADV7123 sampling clock as it appears at the VGA_CLK pin (c1)
create_generated_clock -name vga_dac_clk \
    -source [get_pins -compatibility_mode {*u_hack_de2_115_pll*|pll1|clk[1]}] \
    [get_ports {VGA_CLK}]

# Asynchronous board inputs are synchronised by their consumers
# (n2a_reset_sync for KEY[0], n2a_uart_rx and n2a_ps2_rx); the UART TX line
# and the constant VGA_SYNC_N are not timed.
set_false_path -from [get_ports {KEY[*] UART_RX PS2_CLK PS2_DAT}]
set_false_path -to [get_ports {UART_TX VGA_SYNC_N}]

# ADV7123 (3.3 V) RGB and BLANK inputs against the DAC clock at the pin: the
# DAC samples both on the rising CLOCK edge; setup 0.2 ns and hold 1.5 ns, each
# with 0.5 ns of board skew (the n2l budget). BLANK_N follows the raster blank
# here, so unlike n2l (tied high) it is a timed changing input.
set_output_delay -clock vga_dac_clk -max 0.7 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_BLANK_N}]
set_output_delay -clock vga_dac_clk -min -2.0 [get_ports {VGA_R[*] VGA_G[*] VGA_B[*] VGA_BLANK_N}]
# HS/VS go straight to the monitor; registered system-clock outputs with a zero budget
set_output_delay -clock [get_clocks {*u_hack_de2_115_pll*|pll1|clk[0]}] 0 [get_ports {VGA_HS VGA_VS}]

derive_clock_uncertainty
