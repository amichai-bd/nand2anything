# nand2mario joypad architecture

`n2m_joypad` provides P1 (`$FF00`) on the
[peripheral port](../memory/HAS.md#peripheral-port), raises IF bit 4 and
drives the [core's](../core/HAS.md#complete-cpu-interface) STOP level and
wake. 25 MHz, synchronous reset. Out of scope: switches, debounce, analog
settling, CGB.

## Button input

`buttons_i[7:0]` is active-high, already debounced, in the 25 MHz domain and
sampled every edge; a change is visible to reads one edge later. No
machine-cycle alignment is required.

| Bit | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Button | Right | Left | Up | Down | A | B | Select | Start |
| Row | directions | directions | directions | directions | actions | actions | actions | actions |

## Register

| Bit | Read | Write |
| --- | --- | --- |
| 7:6 | 1 | ignored |
| 5 | Select actions row (0 selects) | stored |
| 4 | Select directions row (0 selects) | stored |
| 3:0 | Down/Start, Up/Select, Left/B, Right/A lines; 0 = pressed | ignored |

## Requirements

| ID | Requirement |
| --- | --- |
| JOY-R1 | Each line is the OR of the selected rows' buttons; with no row selected the lines read 1. |
| JOY-R2 | Reset clears the sampled buttons and selects both rows: P1 reads `$CF` with nothing pressed (DMG post-boot). |
| JOY-R3 | A *fall* is an edge after which a selected line is pressed that was not pressed or not selected before: a selected press, or a P1 write exposing a pressed button. |
| JOY-R4 | `interrupt_o` and `wake_o` pulse high for exactly one cycle, the cycle after a fall. Several lines on one edge make one pulse; holds, releases, unselected presses and hiding writes make none. A button held through reset falls on the first edge after release. |
| JOY-R5 | `selected_active_o` is high while any selected line is pressed. |
| JOY-R6 | Only `$FF00` is claimed; reads have no side effect; a write lands on the one edge the memory map answers. |

## Interface

| Port | Direction/type | Contract |
| --- | --- | --- |
| `buttons_i[7:0]` | in | Buttons in the order above. |
| `io_request_i` | in `bus_request_t` | Forwarded request; `kind` ignored. |
| `io_response_o` | out `bus_response_t` | `valid = io_request_i.valid && io_selected_o`, `fault = 0`, `read_data` P1, same cycle. |
| `io_selected_o` | out | `address == $FF00`, independent of `valid`. |
| `selected_active_o` | out | Core `joyp_selected_active_i`. |
| `interrupt_o` | out | IF bit 4 set request. |
| `wake_o` | out | Same pulse; core `wake_i`. |

## Architecture

Three `N2A_DFF_RST` registers (reset to zero): `buttons_q[7:0]`,
`select_q[1:0]` (P1 `[5:4]`) and `event_q`.

1. `buttons_d = buttons_i`; `select_d = write_data[5:4]` on `write_p1`, else `select_q`.
2. `pressed = ({4{~select[0]}} & buttons[3:0]) | ({4{~select[1]}} & buttons[7:4])`, for the stored (`pressed_q`) and next (`pressed_d`) pair.
3. `event_d = |(pressed_d & ~pressed_q)`, so presses, select writes and their coincidence make at most one pulse.

`interrupt_o = wake_o = event_q`; `selected_active_o = |pressed_q`;
`read_data = {2'b11, select_q, ~pressed_q}`. Outputs depend only on
registers and the forwarded request, so buttons never reach the CPU
combinationally. Fatal simulation assertions require known controls
(including `buttons_i`), access fields and write data, and that a pulse only
follows a fall.

## Files

| Path | Role |
| --- | --- |
| [`rtl/joypad/n2m_joypad.sv`](../../../../src/nand2mario/rtl/joypad/n2m_joypad.sv) | RTL |
| [`dv/joypad/joypad_model.py`](../../../../src/nand2mario/dv/joypad/joypad_model.py) | Python model |
| [`dv/joypad/test_joypad.py`](../../../../src/nand2mario/dv/joypad/test_joypad.py) | Focused test, registry target `n2m_joypad` |
