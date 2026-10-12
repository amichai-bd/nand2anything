# nand2mario serial architecture

`n2m_serial` provides SB and SC on the
[peripheral port](../memory/HAS.md#peripheral-port), performs
internal-clock transfers without a partner, raises IF bit 3 and presents
each sent byte on an observation port. 25 MHz, synchronous reset. Out of
scope: link partner, CGB fast serial, UART forwarding.

## Registers

| Register | Address | Read | Write |
| --- | --- | --- | --- |
| SB | `$FF01` | Shift register: the byte to send, then the bits shifted so far with ones shifted in. | Loads the byte. |
| SC | `$FF02` | `{enable, 6'b111111, clock}` | Bit 7 enable and bit 0 clock select stored; `[6:1]` ignored. |

Reset zeroes SB and both SC bits (SC reads `$7E`), cancels any transfer and
lowers the outputs (DMG post-boot direct-entry state).

## Requirements

| ID | Requirement |
| --- | --- |
| SER-R1 | With SC bits 7 and 0 set, each `shift_clock_i` pulse shifts SB left, shifting in 1, and collects the outgoing bit 7, MSB first. |
| SER-R2 | The shift clock free-runs with the divider: an SC write does not restart it, so the first shift lands 1 to 128 machine cycles after the write (Mooneye `serial/boot_sclk_align`); a DIV write that drops divider bit 6 also pulses. |
| SER-R3 | The eighth shift completes: SC bit 7 clears (bit 0 stays), `interrupt_o` and `tx_valid_o` pulse for the next cycle, `tx_data_o` carries the byte and holds until the next completion; SB reads `$FF`. A completed transfer does not repeat. |
| SER-R4 | With bit 0 clear (external clock) an enabled transfer never shifts or completes; SC reads `$FE`. |
| SER-R5 | An SB write always lands, replacing a same-edge shift (the shifted-out bit was the old bit 7). |
| SER-R6 | An SC write loads enable and clock and zeroes the bit count. Bit 7 = 0 cancels without interrupt; bit 7 = 1 during a transfer restarts from current SB, completing on the eighth following shift. An SC write on the completing edge keeps the completion; its bits apply after it. |
| SER-R7 | Only `$FF01`/`$FF02` are claimed; reads have no side effect; a write lands once, on the edge that samples the one-cycle response. |

## Interface

| Port | Direction/type | Contract |
| --- | --- | --- |
| `shift_clock_i` | in | Timer `serial_clock_o`: falling edge of divider bit 6, every 128 machine cycles (1,048,576 / 8192). |
| `io_request_i` | in `bus_request_t` | Forwarded request; `kind` ignored. |
| `io_response_o` | out `bus_response_t` | `valid = io_request_i.valid && io_selected_o`, `fault = 0`, selected register, same cycle. |
| `io_selected_o` | out | Address `$FF01` or `$FF02`, independent of `valid`. |
| `interrupt_o` | out | IF bit 3 set request. |
| `tx_valid_o` | out | Same cycle as `interrupt_o`. |
| `tx_data_o[7:0]` | out | Transmitted byte. |

## Architecture

`N2A_DFF_RST` registers (reset zero): `sb_q[7:0]`, `enable_q`, `clock_q`,
`bits_q[2:0]`, `tx_shift_q[7:0]`, `tx_data_q[7:0]`, `tx_valid_q`,
`interrupt_q`. One `always_comb`, in order:

1. `active = enable_q && clock_q`; `shift = active && shift_clock_i`; `complete = shift && bits_q == 7`.
2. On `shift`: `sb_d = {sb_q[6:0], 1'b1}`, `tx_shift_d = {tx_shift_q[6:0], sb_q[7]}`, `bits_d = bits_q + 1`. On `complete`: `enable_d = 0`, `tx_data_d` = the eight collected bits.
3. Writes last: `write_sb` replaces `sb_d`; `write_sc` loads `enable_d`/`clock_d` from bits 7/0 and zeroes `bits_d`.
4. `interrupt_d = tx_valid_d = complete`.

`read_data` is `sb_q` for `$FF01`, else `{enable_q, 6'b111111, clock_q}`.
Outputs depend only on registers and the forwarded request. Fatal
simulation assertions require known controls, access fields and write
data; the bit count moves only on a shift or SC write; the pulses follow
exactly a completion.

## Files

| Path | Role |
| --- | --- |
| [`rtl/serial/n2m_serial.sv`](../../../../src/nand2mario/rtl/serial/n2m_serial.sv) | RTL |
| [`dv/serial/serial_model.py`](../../../../src/nand2mario/dv/serial/serial_model.py) | Python model |
| [`dv/serial/test_serial.py`](../../../../src/nand2mario/dv/serial/test_serial.py) | Focused test, registry target `n2m_serial` |
