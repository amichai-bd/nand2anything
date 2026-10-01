# Raw PS/2 receiver

Consumer: Linux [`n2l_ps2`](../../nand2linux/input/HAS.md) inside the canonical `n2l_soc` (receiving clock `SOC_CLK_HZ`: 25 MHz simulation, 12.5 MHz DE10-Lite). Receive-only, asynchronous active-high reset; release
must be synchronized by the integrating domain. Two-stage common synchronizers
sample both pins, falling edges sample start=0, eight LSB-first bits, odd parity,
stop=1. Pins must meet PS/2 stable-data timing around clock edges; this is not a
glitch filter. Idle is high. No host clock inhibition, transmit or command ACK.

Every complete frame emits one cycle of byte_valid, including malformed parity
or stop with separate error tags. Invalid start emits frame_error without a byte.
Missing edges for ceil(CLOCK_HZ * TIMEOUT_US / 1e6) clocks abort a partial frame
and pulse timeout without a byte. A falling edge at the deadline wins. Disable,
abort and reset discard partial frames without emitting a byte/error. Outputs
are event strobes sampled on clk rising edges, not held ready/valid traffic.
Raw E0/F0 bytes are preserved. No keyboard layout or scan-set conversion.
