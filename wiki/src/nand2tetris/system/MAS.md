# Hack computer microarchitecture

## Composition

`hack_computer` is a thin composition: the project CPU, four common blocks
(`n2a_rom`, `n2a_sync_ram`, `n2a_tdp_ram`, and through the peripheral
modules `n2a_vga_timing`, `n2a_ps2_rx`, `n2a_uart_tx`, `n2a_uart_rx`) and
four small project modules in
[`src/nand2tetris/rtl/system/`](../../../../src/nand2tetris/rtl/system/):

| Module | Role |
| --- | --- |
| `hack_computer` | Phase register, debug-hook arbitration, data-port ownership and decode, read mux, instances. |
| `hack_vga` | Screen word fetch, letterbox, registered RGB/sync/blank, FRAME counter. |
| `hack_ps2_keys` | Set-2 make/break/E0/shift tracking and the Hack code table. |
| `hack_uart_mmio` | UART_TX holding register, busy, bridge-priority arbitration. |
| `hack_uart_bridge` | Command receiver state machine, one stalled access per word, response bytes. |

Address-map, timing and I/O policy stay in these wrappers; no common block
is parameterised into a Hack-specific design.
Their state types (`computer_read_source_t`, `ps2_keys_decoder_t`,
`uart_bridge_state_t`, `uart_bridge_t`) live in the type-only package
`hack_system_pkg`, which every source list names before these modules.

## Phase and stall

One register `phase_q` alternates 0, 1. `step_i` of the CPU is `phase_q`,
so state and writes change only at phase-1 edges. The stall request is the
OR of the bridge's `stall_o` and `dbg_stall_i`. The next phase is
`phase_q ? 0 : !stall_request`: a stall request keeps the machine in phase
0, and `dbg_stalled_o = !phase_q && stall_request`. The CPU's instruction and
operand ports are driven every cycle by the registered ROM and data reads;
because PC and A are stable through phase 0 and phase 1, the words read at
the phase-0 edge are exactly the words the phase-1 edge consumes. A stall
only lengthens phase 0, so releasing it needs no re-fetch: the cycle in
which `dbg_stall_i` falls is an ordinary phase 0 with the CPU's address.

## Data port

One address, write-data and write-enable triple is multiplexed between the
CPU (`memory_address_o`, ALU result, `memory_write_enable_o`) and the debug
side, selected by `dbg_stalled_o`. The debug side is the bridge's address,
data and write while the bridge's `stall_o` is high, otherwise the external
`dbg_*` inputs; the same rule selects the transmitter request (`tx_valid`,
byte) and gates `dbg_tx_ready_o` low while the bridge offers a byte. The
write enable is additionally qualified with `!rst_i`. Decode is by address
bits: bit 14 clear
is RAM, bits `14:13 == 10` SCREEN, `11` I/O; the I/O word is bits `12:0`
(0 KBD, 1 UART_TX, 2 FRAME). RAM and screen write enables are the
qualified port write; the UART write strobe is the port write at I/O word 1.

The RAM is `n2a_sync_ram` 16384x16 (one port, read-first). The screen is
`n2a_tdp_ram` 8192x16: port A is the data port, port B the read-only VGA
fetch. Both read on every edge. The I/O read value is registered at the same
edge together with a two-bit source select (`SOURCE_RAM`, `SOURCE_SCREEN`,
`SOURCE_IO`); the read mux applies the registered select to the two RAM
outputs and the registered I/O word, giving one uniform one-cycle read for
the CPU and `dbg_read_data_o`. The read-first RAM template means a same-edge
write is not visible to that edge's read.

## hack_vga

`n2a_vga_timing` runs with its 640x480 defaults. From the raster position
the block derives `in_box` (x 64..575, y 112..367), `box_x = x - 64`,
`box_y = y - 112`, the screen word `{box_y, box_x[8:4]}` and the bit index
`box_x[3:0]`. The word address goes to the screen RAM port B; `in_box`,
`visible`, the sync levels and the bit index are registered once so they
line up with the fetched word, then `pixel = in_box_q && word[bit_q]`
becomes the registered 8-bit level and the sync/blank outputs are
registered once more. All outputs lag the raster counters by two clocks and
are aligned with each other. Reading one word per pixel clock is the
simplest correct scheme; it costs one 16-bit read per pixel and no FIFO.

`frame_o` is a 16-bit counter enabled by the timing block's `frame_end_o`
pulse, so it increments once per complete raster.

## hack_ps2_keys

The decoder consumes one byte stream merged from two sources: a complete
error-free frame from `n2a_ps2_rx`, or the injected byte when `inject_valid_i`
is high and no frame event lands that cycle (`inject_ready_o = !rx_valid`;
a malformed frame also owns its cycle and is dropped). The decoder is one
packed struct: `break_pending`, `extended_pending`, two shift flags, and the
held key identity `{held_extended, held_scan}`. On an accepted byte: `F0` sets break, `E0` sets extended, any other byte consumes
both flags. A shift scan (without `E0`) sets or clears its flag on make or
break. Any other make stores the raw identity; a break clears the identity
only when it matches. The key code is a combinational table from the held
identity, selecting the shifted column when either shift flag is set. Keeping
the raw identity rather than the code makes a release match its press even
when shift changed in between.

## hack_uart_mmio

`pending_q` and `byte_q` hold at most one CPU byte. The transmitter's
`byte_valid_i` is `dbg_tx_valid_i || pending_q` and its byte is the bridge
byte whenever the bridge is valid; the CPU byte is accepted only when the
bridge is idle and the transmitter is ready, which clears `pending_q`. A new
CPU write sets `pending_q` and replaces `byte_q` (a write in the acceptance
cycle wins, leaving the new byte pending). `busy_o = pending_q || uart busy`
and `dbg_tx_ready_o` is the transmitter's ready.

## hack_uart_bridge

One packed struct register holds the state, the command kind (`is_write`,
`is_block`), the 15-bit address, one 16-bit `word` that carries the poke
data and then, for a read, the read word, and a 16-bit block `count`. A
separate `idle` clock counter sits beside it, because its width follows the
`CLKS_PER_BIT` and `IDLE_LIMIT_BITS` parameters. The receiver is the common `n2a_uart_rx`; its
`byte_valid_o` pulse advances the state machine through `IDLE` (only
`'R'`, `'W'` or `'B'` leave it), `ADDR_HI`, `ADDR_LO`, and for a write or a
block `DATA_HI`, `DATA_LO`, which load the poke data into `word` or the
block count into `count`. In those four collecting states `idle` counts
clocks since the last byte and is cleared by every byte; reaching
`IDLE_LIMIT_BITS * CLKS_PER_BIT - 1` returns the machine to `IDLE`,
dropping the partial command. Elsewhere the counter is held at zero, so it
adds no state to a complete command. A block whose count is zero returns
to `IDLE` from `DATA_LO` without an access. `ACCESS` asserts `stall_o` and
waits for `stalled_i`; in that cycle the address is on the data port and
`write_o` is `is_write`, so the access lands at the edge. For a read,
`CAPTURE` follows with `stall_o` already low: the registered read path
holds the word for one cycle whichever requester now owns the port, and it
is loaded into `word`. A poke goes straight to `SEND_HI`, so its `'K'` is
offered in the cycle after the write lands, the same cycle in which a poked
UART_TX byte becomes pending, and the acknowledge wins. `SEND_HI` and
`SEND_LO` hold `tx_valid_o` with `'K'` or `word[15:8]`, then `word[7:0]`,
each until a `tx_ready_i` edge; a poke returns to `IDLE` after the `'K'`.
Because the low byte is offered in the cycle after the high byte is
accepted, the pair is consecutive on the line ahead of any pending CPU
byte. When a block's low byte is accepted with `count` above one, the
address is incremented (wrapping at 15 bits), `count` decremented and the
machine returns to `ACCESS`; the next word is captured and offered within a
few cycles, long before the transmitter is idle again, so a block's bytes
are consecutive and a pending CPU byte waits for the whole block. The last
word (`count` one) returns to `IDLE`. Bytes received outside the receiving
states are ignored. The stall therefore lasts one phase-0 cycle per word
accessed; nothing in the bridge depends on the CPU's instruction. `write_o` is additionally gated by `rst_i`: the reset is
synchronous, so the state still reads `ACCESS` during the reset cycle and
the gate keeps that cycle from landing a write.

## Reset

`rst_i` is the synchronous system reset of every project register. The
common PS/2 receiver, UART transmitter and receiver and their synchronizers
assert reset asynchronously by their own contracts; the same net is used because its
release is already synchronous to `clk_i`. The Verilator `SYNCASYNCNET`
notice is waived at file scope in `hack_computer.sv` for this reason, as in
the Doom system top. Unused common outputs (CPU A/D, PS/2 strobes, VGA line
events) are left unconnected under scoped `PINCONNECTEMPTY` waivers.

## Invariants

- The CPU never writes while `dbg_stalled_o` is high (asserted).
- A phase-1 edge always follows a phase-0 edge with the same PC and A.
- The RGB level is zero whenever blank is high (asserted in `hack_vga`).
- Exactly one requester's byte enters the transmitter per acceptance, and a
  pending CPU byte is only cleared by its own acceptance.
- The bridge writes only while `stalled_i` is high and never during reset,
  and holds its offered byte stable until the transmitter accepts it
  (asserted in `hack_uart_bridge`).
