# Receiver implementation and provenance

n2a_ps2_rx instantiates n2a_cdc_bit_sync twice with idle-high reset. A packed
`n2a_types_pkg::ps2_rx_state_t` register holds edge history, partial byte,
parity and bit index; the elapsed-clock counter, whose width follows the
timeout parameters, is a separate register reset to zero.
Timeout arithmetic uses 64-bit constant multiplication and ceiling division;
200us is 2500 clocks at 12.5MHz and 5000 at 25MHz. The caller MUST supply its
actual clock frequency; the default is not board-frequency evidence.

Physical assembly is adapted from this repository's
src/nand2doom/rtl/other/n2d_ps2_keyboard.sv at 16b5046,
SHA256 1dd7838c66fb6382971ef959d4d13e3831cfd8661e9d90e15f4a5f5e6d24682f.
No external product source copied. Doom is unchanged. Prefix decoding, event ABI,
injection and Doom registers are deliberately absent. Linux is a concrete RTL
consumer, not a proposed future consumer.
