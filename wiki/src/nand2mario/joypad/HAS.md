# nand2mario joypad high-level architecture

## Purpose

`n2m_joypad` provides the Game Boy joypad register P1/JOYP (`$FF00`) to
programs running on the [core](../core/HAS.md), raises the joypad interrupt
into the [interrupt-flag register](../interrupts/HAS.md), and supplies the
core's STOP policy input and qualified wake request
([core HAS](../core/HAS.md#complete-cpu-interface)). It attaches to the
memory map's [peripheral port](../memory/HAS.md#peripheral-port) through the
[system I/O fan-out](../system/HAS.md#io-fan-out). It is an independent
rewrite; the [source lineage](../source-lineage.md) records the reference
evidence.

## Button input

`buttons_i[7:0]` is an active-high, already debounced button byte in the
25 MHz domain, sampled into a register on every system edge:

| Bit | Button | Row |
| --- | --- | --- |
| 0 | Right | directions |
| 1 | Left | directions |
| 2 | Up | directions |
| 3 | Down | directions |
| 4 | A | actions |
| 5 | B | actions |
| 6 | Select | actions |
| 7 | Start | actions |

No timing relation to the machine cycle is required; a change becomes
visible to reads one edge after it was sampled. Debounce and the board
mapping of physical switches belong to a later board wrapper; the system
test drives the byte directly.

## Register

| Bit | Read | Write |
| --- | --- | --- |
| 7:6 | 1 | ignored |
| 5 | Select actions row: 0 selects | stored |
| 4 | Select directions row: 0 selects | stored |
| 3 | Down / Start line, 0 = pressed | ignored |
| 2 | Up / Select line, 0 = pressed | ignored |
| 1 | Left / B line, 0 = pressed | ignored |
| 0 | Right / A line, 0 = pressed | ignored |

The four lines are the OR of the selected rows' buttons: a row whose select
bit is 0 contributes its four buttons, so with both rows selected a line
reads 0 when either of its buttons is pressed, and with no row selected the
lines read 1 regardless of the buttons. Reset (active-high, synchronous)
clears the sampled buttons and selects both rows (bits `[5:4]` = `00`), so
P1 reads `$CF` with nothing pressed, the DMG post-boot value. The
boot-ROM-era contents of other registers are not modelled elsewhere; this
reset value is the zero of the select bits.

## Interrupt and wake

A *fall* is a system edge at which a line of the selected rows becomes
pressed: it was not pressed (or not selected) before the edge and is
pressed and selected after it. Both causes count:

- a button of a selected row is sampled pressed;
- a P1 write selects a row that has a pressed button.

On the cycle after a fall, `interrupt_o` and `wake_o` are high for exactly
one system cycle. Several lines falling on one edge make one pulse; a held
button, a release, a press on an unselected row and a select write that
hides a pressed button make none. A button held while reset releases is a
fall on the first edge after release (the reset state is nothing pressed).
`interrupt_o` is the set request of IF bit 4; `wake_o` is the qualified
digital wake request of the core's STOP state, so a selected-line fall both
flags the interrupt and releases STOP. `selected_active_o` is the level the
core's STOP policy samples: high while any selected line is pressed.

## Interfaces

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input logic | 25 MHz system clock; active-high synchronous reset. |
| `buttons_i[7:0]` | input logic | Active-high buttons in the order above, sampled every edge. |
| `io_request_i` | input `bus_request_t` | The memory map's forwarded request. `kind` is ignored. |
| `io_response_o` | output `bus_response_t` | `valid = io_request_i.valid AND io_selected_o`, `fault = 0`, `read_data` the P1 byte in the same cycle. |
| `io_selected_o` | output logic | High while `io_request_i.address` is `$FF00`, independent of `valid`. |
| `selected_active_o` | output logic | High while a selected line is pressed (the core's `joyp_selected_active_i`). |
| `interrupt_o` | output logic | One-system-cycle pulse after a fall; set request for IF bit 4. |
| `wake_o` | output logic | The same pulse; the core's `wake_i`. |

A write is applied on the edge that samples the response, which is the only
cycle the memory map presents an answered request, so each CPU write lands
exactly once; a fall it causes pulses on the following cycle. Reads have no
side effect.

## Consumers

[`n2m_system`](../system/HAS.md) instantiates one joypad, routes it through
the I/O fan-out, feeds `interrupt_o` to the interrupt-flag register and
`selected_active_o`/`wake_o` to the core, and exposes `buttons_i` as a
system input. The [DV plan](DV.md) owns the focused and composed
verification; the [MAS](MAS.md) owns the implementation.

## Out of scope

Physical switches, debouncing, a host (UART) button source, the DMG's
analog line settling and the CGB's input differences are not modelled here.
