# Hack computer microarchitecture

## Composition

`hack_computer` is a thin composition: the project CPU, four common blocks
(`n2a_rom`, `n2a_sync_ram`, `n2a_tdp_ram`, and through the peripheral
modules `n2a_vga_timing`, `n2a_ps2_rx`, `n2a_uart_tx`) and three small
project modules in
[`src/nand2tetris/rtl/system/`](../../../../src/nand2tetris/rtl/system/):

| Module | Role |
| --- | --- |
| `hack_computer` | Phase register, data-port ownership and decode, read mux, instances. |
| `hack_vga` | Screen word fetch, letterbox, registered RGB/sync/blank, FRAME counter. |
| `hack_ps2_keys` | Set-2 make/break/E0/shift tracking and the Hack code table. |
| `hack_uart_mmio` | UART_TX holding register, busy, bridge-priority arbitration. |

Address-map, timing and I/O policy stay in these wrappers; no common block
is parameterised into a Hack-specific design.

## Phase and stall

One register `phase_q` alternates 0, 1. `step_i` of the CPU is `phase_q`,
so state and writes change only at phase-1 edges. The next phase is
`phase_q ? 0 : !dbg_stall_i`: a stall request keeps the machine in phase 0,
and `dbg_stalled_o = !phase_q && dbg_stall_i`. The CPU's instruction and
operand ports are driven every cycle by the registered ROM and data reads;
because PC and A are stable through phase 0 and phase 1, the words read at
the phase-0 edge are exactly the words the phase-1 edge consumes. A stall
only lengthens phase 0, so releasing it needs no re-fetch: the cycle in
which `dbg_stall_i` falls is an ordinary phase 0 with the CPU's address.

## Data port

One address, write-data and write-enable triple is multiplexed between the
CPU (`memory_address_o`, ALU result, `memory_write_enable_o`) and the debug
inputs, selected by `dbg_stalled_o`; the write enable is additionally
qualified with `!rst_i`. Decode is by address bits: bit 14 clear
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

The decoder is one packed struct: `break_pending`, `extended_pending`, two
shift flags, and the held key identity `{held_extended, held_scan}`. On an
accepted byte: `F0` sets break, `E0` sets extended, any other byte consumes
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

## Reset

`rst_i` is the synchronous system reset of every project register. The
common PS/2 receiver, UART transmitter and their synchronizers assert reset
asynchronously by their own contracts; the same net is used because its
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
