# Both board wrappers use the same divide-by-two clock and c2c contract.
create_clock -name reference_50 -period 20.000 [get_ports {CLOCK_50}]
create_generated_clock -name system_25 -source [get_ports {CLOCK_50}] \
    -divide_by 2 [get_registers {*u_board|clk_q}]
derive_clock_uncertainty

# All asynchronous inputs enter only reset or explicit scalar synchronizers.
# These exceptions start at pins; synchronizer inter-stage and all engine
# paths remain timed. No asynchronous parallel data bus enters the engine.
set asynchronous_inputs [get_ports {KEY0_N C2C_PEER_READY_N C2C_RX_REQ C2C_RX_D[*] C2C_TX_ACK}]
set_input_delay -clock reference_50 -max 0.000 $asynchronous_inputs
set_input_delay -clock reference_50 -min 0.000 $asynchronous_inputs
set_false_path -from $asynchronous_inputs
# UART exists only on the host image (the far node UART is tied idle).
set uart_rx [get_ports -nowarn {UART_RX}]
if {[get_collection_size $uart_rx] > 0} {
    set_input_delay -clock reference_50 -max 0.000 $uart_rx
    set_input_delay -clock reference_50 -min 0.000 $uart_rx
    set_false_path -from $uart_rx
}

# Outputs are asynchronous handshakes, a UART line, or human-visible LEDs.
# C2C data is registered one full system cycle before REQ toggles and held
# until ACK returns through a synchronizer. No peer clock reaches this FPGA.
set asynchronous_outputs [all_outputs]
set_output_delay -clock system_25 -max 0.000 $asynchronous_outputs
set_output_delay -clock system_25 -min 0.000 $asynchronous_outputs
set_false_path -to $asynchronous_outputs
