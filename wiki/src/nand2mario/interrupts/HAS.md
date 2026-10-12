# nand2mario interrupts architecture

`n2m_interrupts` owns IF (`$FF0F`) on the
[peripheral port](../memory/HAS.md#peripheral-port): it collects five
sources, drives the core's `interrupt_flags_i` and clears acknowledged
flags. Priority, IME and dispatch are the [core's](../core/HAS.md#complete-cpu-interface);
IE stays in [`n2m_memory`](../memory/HAS.md#system-memory-map) (outside the
peripheral window). 25 MHz, synchronous reset.

## Flags

| Bit | Source | Vector |
| --- | --- | --- |
| 0 | VBlank | `$40` |
| 1 | LCD STAT | `$48` |
| 2 | Timer | `$50` |
| 3 | Serial | `$58` |
| 4 | Joypad | `$60` |

A read returns `{3'b111, flags[4:0]}`; a write stores `[4:0]`. Reset leaves
only VBlank pending (IF reads `$E1`, the DMG boot-ROM handoff; Mooneye
`boot_hwio-dmgABCmgb`).

## Requirements

| ID | Requirement |
| --- | --- |
| INT-R1 | Each bit updates per edge with priority: acknowledge clears > CPU write supplies the bit > source request sets > hold. |
| INT-R2 | Several sources set together on one edge. A write clearing a bit wins over a same-edge request, which is not remembered. Clearing never creates a request. |
| INT-R3 | Only `$FF0F` is claimed; reads have no side effect. |
| INT-R4 | Reset value `5'h01`. |

## Interface

| Port | Direction/type | Contract |
| --- | --- | --- |
| `io_request_i` | in `bus_request_t` | Forwarded request; `kind` ignored. |
| `io_response_o` | out `bus_response_t` | `valid = io_request_i.valid && io_selected_o`, `fault = 0`, `read_data = {3'b111, flags}`, same cycle. |
| `io_selected_o` | out | `address == 16'hFF0F`, independent of `valid`. |
| `source_set_i[4:0]` | in | Per-bit set requests in flag order; one-cycle pulse per event (a held level keeps setting). |
| `interrupt_ack_i[4:0]` | in | Core `interrupt_ack_o`: one-hot or zero, high the cycle before the clearing edge. |
| `interrupt_flags_o[4:0]` | out | Registered flags; a request is visible to the core one edge after it is sampled. |

A CPU write lands on the edge that samples the one-cycle response.

## Architecture

One five-bit `N2A_DFF_RST_VAL` register `flags_q`:

```text
flags_d = flags_q | source_set_i
if (write_if) flags_d = io_request_i.write_data[4:0]
flags_d = flags_d & ~interrupt_ack_i
```

`write_if = io_request_i.valid && io_selected_o && io_request_i.write`.
Simulation-only fatal assertions require known controls, access fields and
write data, and a one-hot-or-zero acknowledge.
[`n2m_system`](../system/HAS.md) wires VBlank and STAT from the
[PPU](../video/HAS.md), the [timer](../timer/HAS.md) to bit 2, the
[serial port](../serial/HAS.md) to bit 3 and the [joypad](../joypad/HAS.md)
to bit 4.

## Files

| Path | Role |
| --- | --- |
| [`rtl/interrupts/n2m_interrupts.sv`](../../../../src/nand2mario/rtl/interrupts/n2m_interrupts.sv) | RTL |
| [`dv/interrupts/interrupts_model.py`](../../../../src/nand2mario/dv/interrupts/interrupts_model.py) | Python model |
| [`dv/interrupts/test_interrupts.py`](../../../../src/nand2mario/dv/interrupts/test_interrupts.py) | Focused test, registry target `n2m_interrupts` |
