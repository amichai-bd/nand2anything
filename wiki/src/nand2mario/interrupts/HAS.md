# nand2mario interrupts high-level architecture

## Purpose

`n2m_interrupts` owns the Game Boy interrupt-flag register IF (`$FF0F`): it
collects the five interrupt sources, lets the CPU read and write the flags
through the memory map's [peripheral port](../memory/HAS.md#peripheral-port)
via the [system I/O fan-out](../system/HAS.md#io-fan-out), drives the core's
`interrupt_flags_i`, and clears the flag the core acknowledges. Priority,
IME, HALT wake and vector entry stay in the [core](../core/HAS.md#complete-cpu-interface).
It is an independent rewrite; the [source lineage](../source-lineage.md)
records the reference evidence.

## IE stays in the memory map

The interrupt-enable register IE (`$FFFF`) remains in
[`n2m_memory`](../memory/HAS.md#system-memory-map). It lies outside the
`$FF00-$FF7F` peripheral window, interacts with IF only inside the CPU (which
already ANDs the two masks), and moving it would widen the peripheral-port
contract that later blocks join. This block therefore owns IF alone.

## Flags

| Bit | Source | Vector |
| --- | --- | --- |
| 0 | VBlank | `$40` |
| 1 | LCD STAT | `$48` |
| 2 | Timer | `$50` |
| 3 | Serial | `$58` |
| 4 | Joypad | `$60` |

A read returns `{3'b111, flags[4:0]}`. A write stores bits `[4:0]` and
ignores `[7:5]`. Reset (active-high, synchronous) leaves only VBlank
pending, the DMG boot-ROM handoff value (IF reads `$E1`; Mooneye
`boot_hwio-dmgABCmgb`).

## Edge rules

On every system edge each flag bit is updated with this priority:

1. an acknowledge of the bit clears it;
2. otherwise a CPU write supplies the written bit;
3. otherwise a source set request raises it;
4. otherwise it holds.

Several sources on one edge set together. A write that clears a bit on the
same edge as a source request for that bit wins; the request is not
remembered, so sources that must not be lost must re-request. Clearing a
flag never creates a request; a source raises the flag again only by
requesting again.

## Interfaces

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input logic | 25 MHz system clock; active-high synchronous reset. |
| `io_request_i` | input `bus_request_t` | The memory map's forwarded request. `kind` is ignored. |
| `io_response_o` | output `bus_response_t` | `valid = io_request_i.valid AND io_selected_o`, `fault = 0`, `read_data = {3'b111, flags}` in the same cycle. |
| `io_selected_o` | output logic | High while the address is `$FF0F`, independent of `valid`. |
| `source_set_i[4:0]` | input logic | Per-bit set requests in flag order. A high sample on an edge sets the bit on that edge; a source presents one-cycle pulses per event (a held level keeps re-setting the bit). |
| `interrupt_ack_i[4:0]` | input logic | The core's `interrupt_ack_o`: one-hot or zero, high during the cycle before the edge that clears the bit. |
| `interrupt_flags_o[4:0]` | output logic | The stored flags, consumed by the core's `interrupt_flags_i`. Registered: a set request is visible to the core one edge after it was sampled. |

A CPU write lands on the edge that samples the response, which the memory
map presents for exactly one cycle. Reads have no side effect.

## Consumers

[`n2m_system`](../system/HAS.md) instantiates one register, wires the
[timer](../timer/HAS.md)'s pulse to bit 2, the [serial port](../serial/HAS.md)'s
to bit 3 and the [joypad](../joypad/HAS.md)'s to bit 4, and ties bits 0 and
1 to zero until the PPU exists; that issue adds its set-request pulses
without changing this block. The [DV plan](DV.md) and [MAS](MAS.md) own verification
and implementation.
