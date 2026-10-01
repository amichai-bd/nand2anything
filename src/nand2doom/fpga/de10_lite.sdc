create_clock -name reference -period 20.000 [get_ports MAX10_CLK1_50]
derive_pll_clocks
derive_clock_uncertainty
set system_clock [get_clocks {*u_pll*|clk[0]}]
if {[get_collection_size $system_clock] != 1} {error "expected one 25 MHz PLL clock"}
set pll_target [get_clock_info -targets $system_clock]
if {[get_collection_size $pll_target] != 1} {error "expected one PLL clock target"}
set sdram_clock_port [get_ports DRAM_CLK]
if {[get_collection_size $sdram_clock_port] != 1} {error "expected one SDRAM clock port"}
create_generated_clock -name sdram_clock -source $pll_target -invert $sdram_clock_port
# ISSI IS42S16320D CL2 with 1 ns board allowance: tAC=6, tOH=2.5,
# tIS=1.8, tIH=0.8 ns. System captures reads on the following rising edge.
set_input_delay -clock sdram_clock -max 7.0 [get_ports {DRAM_DQ[*]}]
set_input_delay -clock sdram_clock -min 1.5 [get_ports {DRAM_DQ[*]}]
set sdram_outputs [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_LDQM DRAM_UDQM DRAM_RAS_N DRAM_WE_N}]
set_output_delay -clock sdram_clock -max 2.8 $sdram_outputs
set_output_delay -clock sdram_clock -min -1.8 $sdram_outputs
# Asynchronous connector inputs terminate in the protocol/reset synchronizers.
set_input_delay -clock reference -max 1.0 [get_ports {RESET_N UART_RXD PS2_CLK PS2_DAT}]
set_input_delay -clock reference -min 0.0 [get_ports {RESET_N UART_RXD PS2_CLK PS2_DAT}]
set_false_path -from [get_ports {RESET_N UART_RXD PS2_CLK PS2_DAT}]
# VGA resistor DAC and status/serial outputs have no external capture clock.
# Bound pad delay to 10 ns (one quarter pixel); model no external hold need.
set_output_delay -clock $system_clock -source_latency_included -max 10.0 [get_ports {VGA_* LEDR[*] UART_TXD}]
set_output_delay -clock $system_clock -source_latency_included -min 0.0 [get_ports {VGA_* LEDR[*] UART_TXD}]
