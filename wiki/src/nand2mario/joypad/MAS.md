# nand2mario joypad microarchitecture

## Structure

[`n2m_joypad`](../../../../src/nand2mario/rtl/joypad/n2m_joypad.sv) is one
module with three registers (all `N2A_DFF_RST`, synchronous reset to zero):

| Register | Width | Role |
| --- | --- | --- |
| `buttons_q` | 8 | The button byte sampled on the previous edge. |
| `select_q` | 2 | P1 bits `[5:4]`; zero selects both rows. |
| `event_q` | 1 | The one-cycle interrupt/wake pulse. |

Address decode (`io_selected_o = address == 16'hFF00`), the write strobe
`write_p1` and the response mux are combinational.

## Edge order

1. **Next inputs.** `buttons_d = buttons_i`; `select_d` is the written
   `write_data[5:4]` on `write_p1`, else `select_q`.
2. **Lines.** `pressed = ({4{~select[0]}} & buttons[3:0]) |
   ({4{~select[1]}} & buttons[7:4])` is evaluated for both the stored pair
   (`pressed_q`) and the next pair (`pressed_d`).
3. **Fall.** `event_d = |(pressed_d & ~pressed_q)`: a line pressed after
   the edge that was not pressed before it. Presses, select writes and their
   coincidence all resolve through the same comparison, so one edge makes at
   most one pulse.

`interrupt_o = wake_o = event_q`; `selected_active_o = |pressed_q`.

## Response

`io_response_o.valid = io_request_i.valid && io_selected_o`; `fault` is
zero; `read_data = {2'b11, select_q, ~pressed_q}`. Nothing depends
combinationally on anything but the registers and the forwarded request, so
the memory map's one-edge latency applies to P1 accesses and the button
input never reaches the CPU combinationally.

## Assertions

Simulation-only fatal assertions require known controls (including
`buttons_i`), known access fields and write data, and that an event pulse
only follows an edge at which a line became pressed.

## Source ownership

- [RTL](../../../../src/nand2mario/rtl/joypad/n2m_joypad.sv)
- [Python model](../../../../src/nand2mario/dv/joypad/joypad_model.py) and
  [focused test](../../../../src/nand2mario/dv/joypad/test_joypad.py)
- Registry target `n2m_joypad` in
  [`targets.json`](../../../../src/nand2mario/cfg/targets.json)
