# Raw PS/2 receiver

`n2a_ps2_rx` is a receive-only PS/2 frame receiver. Consumers: nand2linux
[`n2l_ps2`](../../nand2linux/input/HAS.md) in `n2l_soc` (`SOC_CLK_HZ`: 25 MHz
simulation, 12.5 MHz DE10-Lite) and the nand2tetris
[Hack computer](../../nand2tetris/system/HAS.md#keyboard). Asynchronous
active-high reset; the integrating domain synchronizes its release.

## Interface and behavior

- Two-stage common synchronizers (`n2a_cdc_bit_sync`, idle-high reset) sample
  both pins. Synchronized falling clock edges sample start=0, eight LSB-first
  bits, odd parity, stop=1. Idle is high. Pins must meet PS/2 stable-data
  timing; this is not a glitch filter. No host inhibition, transmit or ACK.
- Every complete frame emits one cycle of `byte_valid`, including malformed
  parity or stop with separate error tags. An invalid start emits
  `frame_error` without a byte.
- No edge for `ceil(CLOCK_HZ * TIMEOUT_US / 1e6)` clocks aborts a partial frame
  and pulses timeout without a byte; a falling edge at the deadline wins.
  200 us is 5000 clocks at 25 MHz and 2500 at 12.5 MHz. The caller MUST pass
  its actual `CLOCK_HZ`; the default is not board evidence.
- Disable, abort and reset discard partial frames silently. Outputs are
  one-cycle event strobes, not held ready/valid. Raw E0/F0 bytes are
  preserved; no layout or scan-set conversion.

## Architecture

A packed `n2a_types_pkg::ps2_rx_state_t` register holds edge history, partial
byte, parity and bit index; the elapsed-clock counter, sized by the timeout
parameters, is a separate register reset to zero. Timeout arithmetic uses
64-bit constant multiplication and ceiling division.

Provenance: assembly adapted from this repository's
`src/nand2doom/rtl/other/n2d_ps2_keyboard.sv` at `16b5046`, SHA-256
`1dd7838c66fb6382971ef959d4d13e3831cfd8661e9d90e15f4a5f5e6d24682f`; no external
source copied and Doom unchanged. Prefix decoding, event ABI, injection and
Doom registers are deliberately absent.
