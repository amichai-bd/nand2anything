# nand2mario timer microarchitecture

## Structure

[`n2m_timer`](../../../../src/nand2mario/rtl/timer/n2m_timer.sv) is one
module with six registers (all `N2A_DFF_RST*`, synchronous reset to zero):

| Register | Width | Role |
| --- | --- | --- |
| `divider_q` | 14 | Machine-cycle divider; DIV is `[13:6]`. |
| `tima_q`, `tma_q` | 8 | Counter and modulo. |
| `tac_q` | 3 | Enable and selection. |
| `reload_q` | 2 (`n2m_timer_pkg::timer_reload_t`) | `RELOAD_IDLE`, `RELOAD_PENDING` (cycle A), `RELOAD_HOLD` (cycle B). |
| `interrupt_q` | 1 | The one-cycle interrupt pulse. |

Address decode, the four write strobes (`write_div`, `write_tima`,
`write_tma`, `write_tac`, each `io_request_i.valid && io_selected_o &&
io_request_i.write && address match`) and the response mux are combinational.

## Edge order

Three `always_comb` blocks compute the next state in a fixed order:

1. **Divider and control.** `divider_advanced = divider_q + tick`;
   `divider_d` is zero when `write_div || divider_reset_i`, otherwise
   `divider_advanced`. `tac_d` and `tma_d` take the written byte on their
   strobes.
2. **Falling-edge detection.** A one-hot `select_mask` is derived from
   `tac[1:0]` for both the old and the new TAC. `signal_old`,
   `signal_advanced` and `signal_new` are `tac[2] && |(divider & mask)` for
   (`divider_q`, `tac_q`), (`divider_advanced`, `tac_q`) and (`divider_d`,
   `tac_d`). `falling = (old && !advanced) || (advanced && !new)`.
3. **TIMA and reload.** `reload_now = reload_q == PENDING && tick`;
   `tima_write_accepted = write_tima && reload_q != HOLD && !reload_now`.
   - `reload_now`: `tima_d = tma_d`, `reload_d = HOLD`, `interrupt_d = 1`.
   - `HOLD`: `reload_d = IDLE` on a tick; the base value is the written TMA
     byte if `write_tma` else `tima_q`; a falling edge increments it, and a
     base of `$FF` re-enters `PENDING`.
   - `PENDING`: only an accepted TIMA write acts, loading the byte and
     returning to `IDLE`; falling edges are ignored.
   - `IDLE`: an accepted TIMA write loads the byte; otherwise a falling edge
     increments, and `$FF` enters `PENDING`.

`interrupt_o = interrupt_q`, so the pulse is visible during the cycle after
the reload edge and the interrupt-flag register sets bit 2 on the edge that
ends that cycle.

## Response

`io_response_o.valid = io_request_i.valid && io_selected_o`; `fault` is
zero; `read_data` is `divider_q[13:6]`, `tima_q`, `tma_q` or
`{5'b11111, tac_q}` by address and `$00` for an unselected address (the
fan-out ignores it). Nothing depends combinationally on anything but the
registers and the forwarded request, so the memory map's one-edge latency
applies to timer accesses.

## Assertions

Simulation-only fatal assertions require known controls and access fields,
a `divider_reset_i` only on a tick, a legal `reload_q` encoding, and an
interrupt pulse only in the cycle after a pending reload met a tick.

## Source ownership

- [RTL](../../../../src/nand2mario/rtl/timer/n2m_timer.sv) and its type
  [package](../../../../src/nand2mario/rtl/timer/n2m_timer_pkg.sv)
- [Python model](../../../../src/nand2mario/dv/timer/timer_model.py) and
  [focused test](../../../../src/nand2mario/dv/timer/test_timer.py)
- Registry target `n2m_timer` in
  [`targets.json`](../../../../src/nand2mario/cfg/targets.json)
