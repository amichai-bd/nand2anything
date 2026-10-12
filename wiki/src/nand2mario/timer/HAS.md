# nand2mario timer architecture

`n2m_timer` provides DIV, TIMA, TMA and TAC on the
[peripheral port](../memory/HAS.md#peripheral-port), raises IF bit 2 and
supplies the serial clock and APU sequencer bit. It works at
**machine-cycle granularity**: a *tick* is an edge with
[`machine_cycle_enable_i`](../core/HAS.md#initial-timebase-interface) high,
and the 14-bit divider is the DMG T-cycle counter's bits `[15:2]`. Out of
scope: STOP halting the divider, double speed, T-cycle write placement.

## Registers

| Register | Address | Read | Write |
| --- | --- | --- | --- |
| DIV | `$FF04` | Divider `[13:6]` (DMG counter `[15:8]`); +1 every 64 ticks (16,384 Hz), wraps. | Any value zeroes the 14-bit divider. |
| TIMA | `$FF05` | Counter. | Loads, except as in [overflow and reload](#overflow-and-reload). |
| TMA | `$FF06` | Modulo. | Loads; also lands in TIMA during the reload hold. |
| TAC | `$FF07` | `{5'b11111, enable, select[1:0]}` | `[2:0]` stored. |

Reset loads the divider with the DMG ABC boot handoff (`$ABCC` T-cycles =
`$2AF3` machine cycles, DIV reads `$AB`; Mooneye `boot_div-dmgABCmgb`),
zeroes TIMA, TMA, TAC (reads `$F8`), cancels a pending reload and lowers the
interrupt.

## Counting

TAC bit 2 enables; `[1:0]` select the divider bit whose **falling edge**
increments TIMA:

| TAC[1:0] | Divider bit (DMG bit) | Period | Rate |
| --- | --- | --- | --- |
| `00` | 7 (9) | 256 ticks | 4,096 Hz |
| `01` | 1 (3) | 4 ticks | 262,144 Hz |
| `10` | 3 (5) | 16 ticks | 65,536 Hz |
| `11` | 5 (7) | 64 ticks | 16,384 Hz |

## Overflow and reload

An increment from `$FF` leaves TIMA `$00` and the reload **pending** (DMG
cycle A) for the rest of the machine cycle. On the next tick TIMA loads TMA
(after any same-edge TMA write), the reload enters its **hold** machine
cycle (cycle B) and `interrupt_o` pulses for the following system cycle.
The hold ends on the following tick.

## Requirements

| ID | Requirement |
| --- | --- |
| TMR-R1 | The selected signal is `enable && divider[bit]`; TIMA increments once on every edge it falls, whatever the cause: a tick advance, a DIV write or STOP divider reset while the bit is high, or a TAC write that disables or re-selects from a high to a low bit. Rising edges never count. |
| TMR-R2 | On one edge the divider advances first (on a tick), then a coinciding write zeroes or re-selects; a fall across either step counts; at most one increment per edge. IME, IE and HALT never affect counting. |
| TMR-R3 | While pending: TIMA reads `$00`, falls are ignored, a TIMA write cancels the reload and interrupt. |
| TMR-R4 | On the reload edge a TIMA write is ignored. During hold a TIMA write is ignored, a TMA write also lands in TIMA, and counting resumes (TMA = `$FF` reloads on every fall). A software TIMA write alone never interrupts. |
| TMR-R5 | `serial_clock_o` is high for one system cycle per falling edge of divider bit 6 (8192 Hz), including one a divider reset produces. |
| TMR-R6 | Only `$FF04-$FF07` are claimed; reads have no side effect; a write lands once, on the response edge. |

## Interface

| Port | Direction/type | Contract |
| --- | --- | --- |
| `machine_cycle_enable_i` | in | One high sample is one tick. |
| `divider_reset_i` | in | CPU `divider_reset_o` (STOP entry); zeroes the divider like a DIV write; raised only on a tick. |
| `io_request_i` | in `bus_request_t` | Forwarded request; `kind` ignored. |
| `io_response_o` | out `bus_response_t` | `valid = io_request_i.valid && io_selected_o`, `fault = 0`, selected register (`$00` unselected), same cycle. |
| `io_selected_o` | out | Address `$FF04-$FF07`, independent of `valid`. |
| `interrupt_o` | out | IF bit 2 set request, cycle after the reload edge. |
| `sequencer_bit_o` | out | Divider bit 10 (DIV bit 4) for the [APU](../audio/HAS.md) frame sequencer. |
| `serial_clock_o` | out | `divider_q[6] && !divider_d[6]`; the [serial](../serial/HAS.md) shift clock. |

## Architecture

Registers (`N2A_DFF_RST*`): `divider_q[13:0]` (reset `$2AF3`), `tima_q`,
`tma_q`, `tac_q[2:0]`, `reload_q` (`n2m_timer_pkg::timer_reload_t`:
`RELOAD_IDLE`, `RELOAD_PENDING`, `RELOAD_HOLD`), `interrupt_q`. Write
strobes are `valid && selected && write && address match`.

1. `divider_advanced = divider_q + tick`; `divider_d = 0` on `write_div || divider_reset_i`, else `divider_advanced`. `tac_d`, `tma_d` take written bytes.
2. One-hot `select_mask` from old and new TAC; `signal_old`, `signal_advanced`, `signal_new` are `tac[2] && |(divider & mask)` for (`divider_q`, `tac_q`), (`divider_advanced`, `tac_q`), (`divider_d`, `tac_d`); `falling = (old && !advanced) || (advanced && !new)`.
3. `reload_now = PENDING && tick`; `tima_write_accepted = write_tima && reload_q != HOLD && !reload_now`.
   - `reload_now`: `tima_d = tma_d`, `reload_d = HOLD`, `interrupt_d = 1`.
   - `HOLD`: `IDLE` on a tick; base is the written TMA on `write_tma`, else `tima_q`; a fall increments it; `$FF` re-enters `PENDING`.
   - `PENDING`: only an accepted TIMA write acts (load, `IDLE`).
   - `IDLE`: an accepted TIMA write loads; else a fall increments, `$FF` enters `PENDING`.

Fatal assertions: known controls, `divider_reset_i` only on a tick, legal
`reload_q`, interrupt only after a pending reload met a tick.

## Files

| Path | Role |
| --- | --- |
| [`rtl/timer/n2m_timer.sv`](../../../../src/nand2mario/rtl/timer/n2m_timer.sv), [`n2m_timer_pkg.sv`](../../../../src/nand2mario/rtl/timer/n2m_timer_pkg.sv) | RTL and reload type |
| [`dv/timer/timer_model.py`](../../../../src/nand2mario/dv/timer/timer_model.py) | Python model |
| [`dv/timer/test_timer.py`](../../../../src/nand2mario/dv/timer/test_timer.py) | Focused test, registry target `n2m_timer` |
