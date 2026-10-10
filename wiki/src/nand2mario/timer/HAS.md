# nand2mario timer high-level architecture

## Purpose

`n2m_timer` provides the Game Boy timer registers DIV (`$FF04`), TIMA
(`$FF05`), TMA (`$FF06`) and TAC (`$FF07`) to programs running on the
[core](../core/HAS.md) and raises the timer interrupt into the
[interrupt-flag register](../interrupts/HAS.md). It attaches to the memory
map's [peripheral port](../memory/HAS.md#peripheral-port) through the
[system I/O fan-out](../system/HAS.md#io-fan-out) and counts the machine-cycle
enable of the [timebase](../core/HAS.md#initial-timebase-interface). It is
an independent rewrite; the [source lineage](../source-lineage.md) records
the reference evidence.

## Timebase and granularity

The block works at **machine-cycle granularity** in the 25 MHz system domain:
every event happens on a system edge, and the counter advances only on edges
where `machine_cycle_enable_i` is sampled high (a *tick*, 1,048,576 per
second). The DMG system counter is a 16-bit T-cycle counter whose low two
bits never reach a register; this block keeps its bits `[15:2]` as a 14-bit
divider that increments once per tick. Behavior that real hardware resolves
at T-cycle (sub-machine-cycle) resolution is therefore collapsed onto the
machine-cycle tick, as documented below; the model has no T-cycle phase.

## Registers

| Register | Address | Read | Write |
| --- | --- | --- | --- |
| DIV | `$FF04` | Divider bits `[13:6]` (DMG system-counter bits `[15:8]`); increments every 64 ticks (16,384 Hz) and wraps. | Any value zeroes the whole 14-bit divider. |
| TIMA | `$FF05` | The counter. | Loads the value, with the exceptions in [overflow and reload](#overflow-and-reload). |
| TMA | `$FF06` | The modulo. | Loads the value; also lands in TIMA during the reload hold. |
| TAC | `$FF07` | `{5'b11111, enable, select[1:0]}`. | Bits `[2:0]` are stored; bits `[7:3]` are ignored. |

Reset (active-high, synchronous) loads the divider with the DMG ABC
boot-ROM handoff value (internal counter `$ABCC` T-cycles, `$2AF3` machine
cycles, so DIV reads `$AB`; Mooneye `boot_div-dmgABCmgb`), zeroes TIMA, TMA
and TAC, cancels a pending reload and lowers the interrupt output.

`serial_clock_o` pulses for one system cycle on each falling edge of divider
bit 6 (8192 Hz), including one a divider reset produces; it is the serial
port's internal shift clock.

## Counting

TAC bit 2 enables TIMA. TAC bits `[1:0]` select the divider bit whose
**falling edge** increments TIMA:

| TAC[1:0] | Divider bit (DMG counter bit) | Period | Rate |
| --- | --- | --- | --- |
| `00` | 7 (9) | 256 ticks | 4,096 Hz |
| `01` | 1 (3) | 4 ticks | 262,144 Hz |
| `10` | 3 (5) | 16 ticks | 65,536 Hz |
| `11` | 5 (7) | 64 ticks | 16,384 Hz |

The *selected signal* is `enable AND divider[bit]`. TIMA increments once on
every edge at which the selected signal falls, whatever caused the fall:

- the natural advance of the divider on a tick;
- a DIV write or the CPU's STOP divider reset zeroing the divider while the
  selected bit is high (the DMG "DIV write increments TIMA" behavior);
- a TAC write that disables the timer, or changes the selection from a high
  bit to a low bit, while the signal was high.

A rising edge never increments. On one edge the divider is first advanced
(if the edge is a tick) and then zeroed or re-selected by a coinciding
write, and a fall across either step counts; at most one increment occurs per
edge. IME, IE and HALT never affect counting.

## Overflow and reload

An increment from `$FF` leaves TIMA at `$00`. The reload is **pending** for
the rest of that machine cycle: TIMA reads `$00`, falling edges are ignored,
and a TIMA write cancels the reload (TIMA takes the written value, no
interrupt). On the **next tick** TIMA is loaded with TMA (the TMA value
after any TMA write applied on that same edge), the reload enters its
**hold** machine cycle, and `interrupt_o` pulses for one system cycle after
that edge. A TIMA write on the reload edge is ignored. During the hold cycle
a TIMA write is ignored and a TMA write also lands in TIMA; counting resumes
normally (so TMA=`$FF` reloads on every falling edge). The hold ends on the
following tick.

In DMG terms: cycle A (TIMA `$00`) and cycle B (TIMA just reloaded) each last
one machine cycle; the T-cycle placement of a write inside those cycles is
not modelled. A software TIMA write alone never raises the interrupt.

## Interfaces

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input logic | 25 MHz system clock; active-high synchronous reset. |
| `machine_cycle_enable_i` | input logic | The timebase enable; one high sample is one tick. |
| `divider_reset_i` | input logic | The CPU's `divider_reset_o` (STOP entry). Zeroes the divider on this edge like a DIV write; the CPU raises it only on a tick. |
| `io_request_i` | input `bus_request_t` | The memory map's forwarded request. `kind` is ignored. |
| `io_response_o` | output `bus_response_t` | `valid = io_request_i.valid AND io_selected_o`, `fault = 0`, `read_data` the selected register in the same cycle. |
| `io_selected_o` | output logic | High while `io_request_i.address` is `$FF04-$FF07`, independent of `valid`. |
| `interrupt_o` | output logic | One-system-cycle pulse after the edge that reloaded TIMA; set request for IF bit 2. |
| `sequencer_bit_o` | output logic | Divider bit 10 (DIV bit 4) for the APU frame sequencer. |
| `serial_clock_o` | output logic | One-system-cycle pulse on each falling edge of divider bit 6 (8192 Hz): the serial internal shift clock. |

A write is applied on the edge that samples the response, which is the only
cycle the memory map presents an answered request, so each CPU write lands
exactly once. Reads have no side effect.

## Consumers

[`n2m_system`](../system/HAS.md) instantiates one timer, routes it through the
I/O fan-out and feeds `interrupt_o` to the interrupt-flag register. The
[DV plan](DV.md) owns the focused and composed verification; the
[MAS](MAS.md) owns the implementation.

## Out of scope

Stopping the divider while the CPU is in STOP (the DMG oscillator halts; it
arrives with the wake source), double-speed mode, the APU frame sequencer
and any T-cycle-exact write placement are not modelled here.
