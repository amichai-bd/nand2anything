# nand2mario serial high-level architecture

## Purpose

`n2m_serial` provides the Game Boy serial port registers SB (`$FF01`) and
SC (`$FF02`) to programs running on the [core](../core/HAS.md), performs
internal-clock transfers without a link partner, raises the serial
interrupt into the [interrupt-flag register](../interrupts/HAS.md), and
presents every transmitted byte on an observation port that later host/UART
work forwards. It attaches to the memory map's
[peripheral port](../memory/HAS.md#peripheral-port) through the
[system I/O fan-out](../system/HAS.md#io-fan-out) and counts the
machine-cycle enable of the [timebase](../core/HAS.md#initial-timebase-interface).
It is an independent rewrite; the [source lineage](../source-lineage.md)
records the reference evidence.

## Registers

| Register | Address | Read | Write |
| --- | --- | --- | --- |
| SB | `$FF01` | The shift register: the byte to send, then the bits shifted so far with ones shifted in. | Loads the byte. |
| SC | `$FF02` | `{enable, 6'b111111, clock}`. | Bit 7 enable and bit 0 clock select are stored; bits `[6:1]` are ignored. |

Reset (active-high, synchronous) zeroes SB and both SC bits (SC reads
`$7E`), cancels any transfer and lowers the outputs: the direct-entry state
matching the DMG post-boot values.

## Transfer

The DMG serial clock select is bit 0: 1 selects the **internal** clock of
8192 Hz, 0 the external clock of a partner. There is no partner:

- **Internal clock.** While SC bit 7 and bit 0 are both set, the transfer is
  *active*: on each `shift_clock_i` pulse SB shifts left one bit, shifting
  in 1 (the idle line of an absent partner), and the outgoing bit 7 is
  collected, most significant bit first. The pulse is the timer's falling
  edge of divider bit 6, every 128 machine cycles (1,048,576 Hz / 8192 Hz).
  It free-runs with the divider, as on the DMG, so the first shift lands
  1 to 128 machine cycles after the SC write depending on the divider phase
  (Mooneye `serial/boot_sclk_align`), and a DIV write that drops bit 6 also
  produces a pulse. The eighth shift *completes* the byte: bit 7 clears (bit 0 stays), `interrupt_o` pulses for
  one system cycle after that edge, and `tx_valid_o` presents the eight
  collected bits on `tx_data_o` for the same cycle (`tx_data_o` then holds
  until the next completion). SB reads `$FF` after a completed byte.
- **External clock.** With bit 0 clear, an enabled transfer waits forever:
  nothing shifts, SB keeps its value, SC reads `$FE`, no interrupt occurs,
  until software writes SC again.

Write rules on one edge:

- An SB write always lands, replacing a shift on the same edge (the bit
  shifted out on that edge was the old bit 7).
- An SC write loads the enable and clock bits and restarts the bit count
  (not the free-running shift clock). Writing bit 7 = 0 cancels an active
  transfer without an interrupt; writing bit 7 = 1 during an active
  transfer restarts it from the current SB contents, completing on the
  eighth following shift clock with the bits shifted from the restart. An SC write on the
  completing tick does not suppress the completion; its control bits apply
  after it.
- A completed transfer does not repeat; only a new SC write with bit 7 set
  starts another.

In DMG terms the bit clock is a phase of the system counter, so a real
transfer completes between 1024 and about 1152 machine cycles after the
write; this block always takes exactly 1024 ticks from the SC write. Ticks
are the timebase enable; idle system edges never advance the transfer.
CGB fast serial is not modelled.

## Interfaces

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input logic | 25 MHz system clock; active-high synchronous reset. |
| `shift_clock_i` | input logic | The timer's `serial_clock_o`: one high sample per bit period (falling edge of divider bit 6, every 128 machine cycles). |
| `io_request_i` | input `bus_request_t` | The memory map's forwarded request. `kind` is ignored. |
| `io_response_o` | output `bus_response_t` | `valid = io_request_i.valid AND io_selected_o`, `fault = 0`, `read_data` the selected register in the same cycle. |
| `io_selected_o` | output logic | High while `io_request_i.address` is `$FF01` or `$FF02`, independent of `valid`. |
| `interrupt_o` | output logic | One-system-cycle pulse after the completing edge; set request for IF bit 3. |
| `tx_valid_o` | output logic | High for the same cycle as `interrupt_o`. |
| `tx_data_o[7:0]` | output logic | The transmitted byte, stable while `tx_valid_o` and until the next completion. |

A write is applied on the edge that samples the response, which is the only
cycle the memory map presents an answered request, so each CPU write lands
exactly once. Reads have no side effect.

## Consumers

[`n2m_system`](../system/HAS.md) instantiates one serial port, routes it
through the I/O fan-out, feeds `interrupt_o` to the interrupt-flag register
and exposes `tx_valid_o`/`tx_data_o` as `serial_tx_valid_o`/
`serial_tx_data_o` for the bench today and the host UART later. The
[DV plan](DV.md) owns the focused and composed verification; the
[MAS](MAS.md) owns the implementation.

## Out of scope

A link-cable partner (external clock input, received data), CGB fast serial,
the DMG divider-phase coupling of the bit clock, and UART forwarding of the
observed bytes are not modelled here.
