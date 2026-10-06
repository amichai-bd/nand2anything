# nand2mario serial microarchitecture

## Structure

[`n2m_serial`](../../../../src/nand2mario/rtl/serial/n2m_serial.sv) is one
module with nine registers (all `N2A_DFF_RST`, synchronous reset to zero):

| Register | Width | Role |
| --- | --- | --- |
| `sb_q` | 8 | SB, the shift register. |
| `enable_q`, `clock_q` | 1 each | SC bit 7 and bit 0. |
| `prescale_q` | 7 | Ticks since the last shift (or the SC write); a shift happens on the tick that finds it at 127. |
| `bits_q` | 3 | Shifts done in the current byte. |
| `tx_shift_q` | 8 | The outgoing bits collected so far, MSB first. |
| `tx_data_q` | 8 | The last completed byte. |
| `tx_valid_q`, `interrupt_q` | 1 each | The one-cycle completion pulses. |

Address decode (`io_selected_o` for `$FF01`/`$FF02`), the two write strobes
and the response mux are combinational.

## Edge order

One `always_comb` computes the next state in a fixed order:

1. `active = enable_q && clock_q`; `shift = active && tick &&
   prescale_q == 127`; `complete = shift && bits_q == 7`.
2. On `active && tick` the prescaler increments (wrapping to zero on a
   shift). On `shift`: `sb_d = {sb_q[6:0], 1'b1}`, `tx_shift_d =
   {tx_shift_q[6:0], sb_q[7]}`, `bits_d = bits_q + 1`. On `complete`:
   `enable_d = 0` and `tx_data_d` takes the eight collected bits.
3. Writes land last: `write_sb` replaces `sb_d`; `write_sc` loads
   `enable_d`/`clock_d` from bits 7/0 and zeroes `prescale_d` and `bits_d`.
4. `interrupt_d = tx_valid_d = complete`.

`interrupt_o`, `tx_valid_o` and `tx_data_o` are the registers, so the pulse
is visible during the cycle after the completing edge and the interrupt-flag
register sets bit 3 on the edge that ends that cycle.

## Response

`io_response_o.valid = io_request_i.valid && io_selected_o`; `fault` is
zero; `read_data` is `sb_q` for `$FF01` and `{enable_q, 6'b111111,
clock_q}` otherwise (meaningful only while selected). Nothing depends
combinationally on anything but the registers and the forwarded request, so
the memory map's one-edge latency applies to serial accesses.

## Assertions

Simulation-only fatal assertions require known controls, access fields and
write data; that the prescaler and bit count only change after a tick of an
active transfer or an SC write; and that the interrupt and `tx_valid`
pulses follow exactly a completing edge.

## Source ownership

- [RTL](../../../../src/nand2mario/rtl/serial/n2m_serial.sv)
- [Python model](../../../../src/nand2mario/dv/serial/serial_model.py) and
  [focused test](../../../../src/nand2mario/dv/serial/test_serial.py)
- Registry target `n2m_serial` in
  [`targets.json`](../../../../src/nand2mario/cfg/targets.json)
