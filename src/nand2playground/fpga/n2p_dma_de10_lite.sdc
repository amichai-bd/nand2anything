# 50 MHz board oscillator; PLL makes 12.5 MHz logic and 180-degree SDRAM clock.
# SDRAM I/O delays follow the reviewed nand2linux DE10-Lite constraint profile.
create_clock -name clk_50 -period 20.000 [get_ports {MAX10_CLK1_50}]
derive_pll_clocks
derive_clock_uncertainty
create_generated_clock -name sdram_clk \
    -source [get_pins -compatibility_mode {*u_n2p_dma_pll*|pll1|clk[1]}] \
    [get_ports {DRAM_CLK}]
set_output_delay -clock sdram_clk -max 2.5 [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQML DRAM_DQMH DRAM_RAS_N DRAM_WE_N}]
set_output_delay -clock sdram_clk -min -1.8 [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQML DRAM_DQMH DRAM_RAS_N DRAM_WE_N}]
set_input_delay -clock sdram_clk -max 7.0 [get_ports {DRAM_DQ[*]}]
set_input_delay -clock sdram_clk -min 1.7 [get_ports {DRAM_DQ[*]}]
# KEY and UART_RX are asynchronous inputs with synchronizers in the design.
set_false_path -from [get_ports {KEY0_N UART_RX}]
set_false_path -to [get_ports {LEDR[*] UART_TX}]
