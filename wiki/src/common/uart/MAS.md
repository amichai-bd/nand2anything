# Common UART byte-PHY microarchitecture

## Transmitter

`n2a_uart_tx` uses four states: idle, start, data, and stop. A counter advances
each state for `CLKS_PER_BIT` rising-edge intervals, plus one when the bit is
stretched (see [fractional period](#fractional-period)). Acceptance in idle
latches the byte and enters start. A three-bit index selects latched data bits
zero through seven. Combinational output decode drives low in start, the
selected bit in data, and high in stop or idle.

Asynchronous reset has priority and returns the state, counter, bit index, and
byte storage to deterministic values. Reset is released synchronously to the
functional clock. No generated clock or divided-clock domain exists.
Invalid `CLKS_PER_BIT < 2` configurations fail elaboration/simulation.

## Receiver

`n2a_uart_rx` first passes `rx_i` through the common two-stage scalar
synchronizer with idle-high reset. Protocol state remains explicit in the UART
module; the synchronizer does not detect edges or interpret frames.

Receiver protocol state uses the same asynchronous assertion and synchronous
release reset contract as the transmitter and input synchronizer.

The receiver uses idle, start, data, and stop states. Idle detects a synchronized
low level. Start waits `floor(P / 2)` clocks, where `P` is the full
fractional bit period, and rejects the candidate if the line has returned
high. Data then samples one bit every full (possibly stretched) bit period
into positions zero through seven. Stop waits the same full-bit interval and
samples the stop level. A high stop copies the assembled
byte to `byte_o` and pulses valid; a low stop leaves `byte_o` unchanged and
pulses framing error. Both pulses default low every active clock.

The input synchronizer may delay recognition by two or more functional-clock
edges, but it does not alter bit width. The sender and receiver therefore need
compatible baud timing and enough per-bit clocks for synchronization and
center sampling; the initial contract requires at least two.

## Fractional period

Each module keeps a remainder accumulator register beside its protocol struct. Entering
every full bit adds `FRAC_NUM`; when the sum reaches `FRAC_DEN`, that bit is
stretched by one clock and `FRAC_DEN` is subtracted. The transmitter seeds the
accumulator with one share at the start bit, the receiver clears it at each
start detection, so every frame repeats the same pattern and no error carries
between frames. At 3 Mbaud from 25 MHz (8 1/3 clocks) transmitted bit `k`
therefore starts exactly `floor(25k/3)` clocks after acceptance, within one
clock of the ideal grid, and a frame lasts 83 clocks. With the default zero
fraction no bit is ever stretched and timing is the integer divisor.

## Invariants

- TX ready and busy are complementary.
- TX remains idle high outside an active frame.
- RX valid and framing-error pulses never overlap.
- Each module's protocol state (phase, bit index, shift byte and stretch
  flag) is one packed `n2a_types_pkg::uart_protocol_t` struct register held by
  `N2A_DFF_ARST_VAL` with an explicit reset constant. The bit clock and the
  fractional remainder, whose widths follow `CLKS_PER_BIT` and `FRAC_DEN`, are
  two further asynchronous-reset registers that reset to zero; the receiver's
  byte, valid, and framing-error outputs are three more. Next values are blocking
  `always_comb` logic; no module owns a clocked process.
- `N2A_ASSERT_CLOCKED_ARST_FATAL` / `_FATAL_WHEN` forms check known accepted
  TX inputs, synchronized RX, and exclusive RX completion pulses at every
  clock edge outside reset with the original active-region sampling and
  `$fatal` severity; Python checks observable framing and data behavior.
- Parameter rejection uses `N2A_ASSERT_PARAM(g_invalid_clks_per_bit, ...)`
  with the original message.
