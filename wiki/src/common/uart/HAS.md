# Common UART byte PHY

`n2a_uart_tx` and `n2a_uart_rx` provide 8-N-1 serialization and reception with
no packet, FIFO, register, address-map, console, loader or debug policy.
Consumers (nand2mario debug/loader, nand2doom debug, nand2linux console,
nand2tetris) own their protocol and buffering above the byte boundary. The RTL
is an independent rewrite; reference UARTs are behavior evidence only.

## Configuration

One functional clock (default 25 MHz) and active-high reset per module. Bit
period is `CLKS_PER_BIT + FRAC_NUM / FRAC_DEN` clocks.

| Parameter | Default | Rule |
| --- | --- | --- |
| `CLKS_PER_BIT` | 217 (about 115200 baud at 25 MHz) | At least 2; otherwise `N2A_ASSERT_PARAM(g_invalid_clks_per_bit, ...)` fails |
| `FRAC_NUM`, `FRAC_DEN` | 0, 1 (plain integer divisor) | `FRAC_NUM < FRAC_DEN` |

A nonzero fraction gives an exact average rate with bits of `CLKS_PER_BIT` or
`CLKS_PER_BIT + 1` clocks, e.g. 3 Mbaud from 25 MHz as `CLKS_PER_BIT=8`,
`FRAC_NUM=1_000_000`, `FRAC_DEN=3_000_000`. A consumer may pass the clock
remainder and baud directly. Both ends of a link use the same values. Frames:
one low start bit, eight data bits LSB first, no parity, one high stop bit;
the line idles high.

## Transmitter interface

[`n2a_uart_tx`](../../../../src/common/rtl/n2a_uart_tx.sv) accepts a byte when
`byte_valid_i && byte_ready_o` at a rising edge.

| Port | Dir | Width | Contract |
| --- | --- | ---: | --- |
| `clk_i` | in | 1 | Functional clock. |
| `reset_i` | in | 1 | Asynchronous active-high reset, synchronous release. |
| `byte_valid_i` | in | 1 | Request to send `byte_i`. |
| `byte_ready_o` | out | 1 | High only when a byte can be accepted. |
| `byte_i` | in | 8 | Captured on acceptance. |
| `busy_o` | out | 1 | High through start, data and stop; complement of `byte_ready_o`. |
| `tx_o` | out | 1 | Serial output, high while idle or in reset. |

Input changes after acceptance do not affect the frame; the next byte is
accepted only after the complete stop bit.

## Receiver interface

[`n2a_uart_rx`](../../../../src/common/rtl/n2a_uart_rx.sv) synchronizes `rx_i`,
validates the start level near its center and samples each data and stop bit
near its center.

| Port | Dir | Width | Contract |
| --- | --- | ---: | --- |
| `clk_i` | in | 1 | Functional clock. |
| `reset_i` | in | 1 | Asynchronous active-high reset, synchronous release; synchronizer resets idle high. |
| `rx_i` | in | 1 | Asynchronous serial input. |
| `byte_o` | out | 8 | Most recent valid byte. |
| `byte_valid_o` | out | 1 | One-clock pulse when a frame ends with a high stop bit. |
| `busy_o` | out | 1 | High while validating or receiving a frame. |
| `framing_error_o` | out | 1 | One-clock pulse instead of valid when stop is low. |

A low pulse that is high again at the start-center check is rejected silently.
Reset clears state, data and pulses. Valid and framing error never overlap.

## Architecture

- **TX:** idle, start, data, stop, each `CLKS_PER_BIT` clocks (plus one when
  stretched); acceptance latches the byte; output is low, data bit, or high.
- **RX:** `rx_i` passes a two-stage `n2a_cdc_bit_sync` (idle-high reset).
  Start waits `floor(P / 2)` clocks (`P` the full fractional period) and
  rejects a high line; data and stop sample once per period. A low stop leaves
  `byte_o` unchanged. Synchronization delays recognition, not bit width.
- **State:** one packed `n2a_types_pkg::uart_protocol_t` register (phase, bit
  index, shift byte, stretch flag; `N2A_DFF_ARST_VAL`) plus zero-reset bit
  clock, remainder and RX output registers; next values in `always_comb`.
- **Assertions:** `N2A_ASSERT_CLOCKED_ARST_FATAL` / `_FATAL_WHEN` check known
  accepted TX inputs, synchronized RX and exclusive RX pulses outside reset.

## Fractional period

Each module keeps a remainder accumulator. Entering every full bit adds
`FRAC_NUM`; reaching `FRAC_DEN` stretches that bit by one clock and subtracts
`FRAC_DEN`. TX seeds the accumulator with one share at the start bit and RX
clears it at each start detection, so every frame repeats the same pattern. At
3 Mbaud from 25 MHz, TX bit `k` starts exactly `floor(25k/3)` clocks after
acceptance and a frame lasts 83 clocks. A zero fraction never stretches.

No flow control, oversampling, autobaud, runtime rate, parity, extra stop bits,
FIFO, packets or registers. Changing frame format, handshake, pulse timing or
errors updates every consumer spec and regression.
