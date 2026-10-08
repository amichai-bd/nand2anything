# nand2mario display microarchitecture

## Decomposition

The tier is four small modules plus two packages under
`src/nand2mario/rtl/video/`, composed by `n2m_display`:

- [`n2m_snapshot_pkg`](../../../../src/nand2mario/rtl/video/n2m_snapshot_pkg.sv):
  the snapshot record facts (header size, record size, magic, version,
  frame-ID width), the `frame_id_t`, `snapshot_offset_t`,
  `snapshot_request_t` and `snapshot_response_t` types and the pure helpers
  `snapshot_header_byte` (record header) and `snapshot_range_valid`
  (SNAP_READ range). It is the contract shared with the
  [UART loader](../uart/MAS.md#blocks), whose target compiles it without
  the display package.
- [`n2m_display_pkg`](../../../../src/nand2mario/rtl/video/n2m_display_pkg.sv):
  frame geometry, bank count and depth, the image window, the `rgb_t`
  type, the `frame_bridge_state_t`, `scanout_address_t`,
  `scanout_pipe_t` and `frame_snapshot_state_t` register structs,
  border/blank colours, the white shade and the pure helpers
  `frame_index` (row-major index `y * 160 + x`) and `shade_rgb` (palette).
- [`n2m_frame_bridge`](../../../../src/nand2mario/rtl/video/n2m_frame_bridge.sv):
  the pixel write port, the bank roles, the frame IDs and the snapshot pin.
- [`n2m_frame_ram`](../../../../src/nand2mario/rtl/video/n2m_frame_ram.sv):
  three common `n2a_sdp_ram` banks behind one write port and one read port.
- [`n2m_vga_scanout`](../../../../src/nand2mario/rtl/video/n2m_vga_scanout.sv):
  the common timing, the scaled source address, the palette and the
  output pipeline.
- [`n2m_frame_snapshot`](../../../../src/nand2mario/rtl/video/n2m_frame_snapshot.sv):
  the snapshot byte port: header bytes and four-pixel reads of the pinned
  bank in clocks the scanout leaves free.
- [`n2m_display`](../../../../src/nand2mario/rtl/video/n2m_display.sv):
  structure, the read-index selection and two composition assertions.

Every register is a canonical macro form with blocking next-state logic;
the RAM is the common contract's inferred template (portable backend in
every Verilator target, Intel backend only in a Quartus source list).

## Frame bridge

State is one packed struct (`frame_bridge_state_t`): `write_bank`, `ready_bank`, `display_bank`
(reset 0, 1, 2), `ready_fresh`, `display_valid` and `pinned` (reset 0),
`frame_count` (the ID of the newest completion) and `display_id` (the ID of
the displayed frame), both 32 bits and reset 0. Per cycle:

1. `complete = pixel_valid_i && x == 159 && y == 143`.
2. On `complete`: `dropped = ready_fresh` (the registered value); the write
   and ready banks exchange; `ready_fresh = 1`; `frame_count` increments.
3. If `lcd_enable_i` is low, `ready_fresh` is cleared (after step 2, so a
   completion with the LCD off is never fresh, whatever follows).
4. `snapshot_release_i` clears `pinned`; `snapshot_pin_i` sets it when
   `display_valid` (registered) is high, and a set pin stays set.
5. On `vga_frame_start_i` (the timing's origin event): with the LCD off,
   `display_valid = 0`; else with `ready_fresh` (after step 3) and not
   `pinned` (after step 4), the ready and display banks exchange,
   `display_id = frame_count` (after step 2), `ready_fresh = 0`,
   `display_valid = 1`, `swapped = 1`; else `repeated = display_valid`.

Step 2 before step 5 is what makes a completion in the origin cycle visible
to that origin; step 3 between them is the HAS's priority of LCD-off
invalidation over completion freshness; step 4 before step 5 makes a pin in
the origin cycle hold the frame displayed before it and a release in the
origin cycle let that origin swap. A fresh ready frame always holds the
newest completion (only a completion makes a bank ready and fresh), so the
swap takes its ID from `frame_count` and no per-bank ID is stored. The write port is combinational from the inputs
(`write_enable = pixel_valid_i`, bank = `write_bank`, index =
`frame_index(x, y)`); the four observation pulses are registered copies of
`complete`, `swapped`, `dropped`, `repeated`, so they are clean one-cycle
pulses whatever the input timing. `snapshot_pinned_o`, `display_bank_o`
and `display_id_o` are the registered state. Assertions: the three roles
are distinct, the display bank changes only with the origin event and never
while pinned (nor its ID), a write never targets the display bank, pin and
release never coincide, pixels are inside the frame, the controls are known.

## Snapshot reader

`n2m_frame_snapshot` holds one `frame_snapshot_state_t`: `busy`, `issued`
and `captured` (0 to 4 frame-store reads), the base `index` of the pixel
quad, the assembled `data` byte and the registered response. An accepted
request (`ready = !busy`):

- not pinned (checked first): the response is `$00`, registered at the
  accepting edge, so it is valid in the next cycle;
- offset below 8: the response is registered at the accepting edge with
  `snapshot_header_byte(offset, bank, display_valid, id)` (magic, version,
  on-screen flag and bank, frame ID bytes), also valid in the next cycle;
- otherwise `busy` is set with `index = 4 * (offset - 8)`. Each cycle with
  `issued < 4` and the scanout idle (`scan_busy_i` low) presents read
  `index + issued` (`read_enable_o`) and increments `issued`; one cycle later
  (`capture` registered from the enable) the store's shade lands in bits
  `[2 captured + 1 : 2 captured]` of `data`. After the fourth capture the
  response carries `data` and `busy` clears.

The bank is not an input of the reads: the pinned bank is the displayed
bank, which the scanout already selects on the read port. Assertions: an
enabled read happens only while pinned and the scanout is idle, the pixel
index stays inside the frame, the request offset is inside the record, at
most one request is outstanding.

The scanout exposes `read_busy_o`, its unregistered `in_image` level: the
store read it presents in that cycle is consumed one cycle later by stage 2.
In any other cycle its read result is discarded, so the reader may take the
port.

## Frame store

`g_banks[k]` is `n2a_sdp_ram #(DATA_WIDTH 2, DEPTH 32768)` with
`write_enable = write_enable_i && write_bank_i == k`; all banks read the
same index every edge and the registered `read_bank_q` selects the output,
so `read_shade_o` names the bank addressed on the read edge. The common
contract gives one-edge read-first latency, no reset and no initialization.
Every bank's read port is active on every edge, including the bank being
written, so a same-edge same-address read and write does occur on the
writing bank; its read-first result is simply discarded because the bank
select never names a bank that is written (ownership keeps the displayed
bank and the writing bank distinct). The guarantee is therefore the
narrower one: the **selected** display read never collides with a write.
Assertions bound the bank numbers and the write index.

## Scanout

`n2a_vga_timing` runs with its defaults. Let `x`, `y` be its coordinates in
cycle `t`; `h_image = 80 <= x < 560`, `v_image = 24 <= y < 456`.

Source address without a divider, one register struct (`scanout_address_t`):

- `column` (0..159) and `repeat_x` (0..2) are held at zero while
  `!h_image`; inside the image columns `repeat_x` counts 0, 1, 2 and the
  wrap advances `column`, so cycle `x = 80 + 3 k + r` reads column `k`.
- `line_base` (index of source pixel `(0, sy)`) and `repeat_y` are held at
  zero while `y < 24`; at every `line_end` of an image line `repeat_y`
  counts 0, 1, 2 and the wrap adds 160 to `line_base`, so lines
  `24 + 3 sy .. 26 + 3 sy` read row `sy`.
- `read_index = line_base + column`; `read_bank = display_bank_i`. The
  store is read every cycle; only image cycles are consumed.

Output pipeline (`scanout_pipe_t`), two stages after the timing coordinate:

| Stage | Registered at edge `t+1` | Registered at edge `t+2` |
| --- | --- | --- |
| Timing | `in_image`, `visible`, `hsync`, `vsync`, `frame_start` | `hsync`, `vsync`, `frame_start` (→ `pixel_start_o`) |
| Pixel | store read of `read_index(t)` | `rgb`: blank if not visible, border if not in the image, else `shade_rgb(display_valid ? shade : 0)` |

`display_valid_i` and `display_bank_i` change only in the origin cycle,
which is 24 lines before the first image read, so stage 2 samples
`display_valid_i` directly. Reset values put the syncs idle and RGB black.
Assertions consume the common events (a frame end is a line end, the origin
is a line start) and bound the read index and column inside one frame.

## Composition

`n2m_display` wires the bridge's write port into the store, the scanout's
read port out of it, the bridge's `vga_frame_start_i` from the scanout's
unregistered origin event and the display bank/valid into the scanout. The
store's read index is the reader's when `read_enable` is high and the
scanout's otherwise; the read bank is always the scanout's (the displayed
bank). The selection is one 15-bit two-way multiplexer after the scanout's
adder; it does not touch the PPU path. Assertions: the write bank and the
read bank differ whenever a write happens, and the reader never takes the
port in a cycle the scanout consumes. The system connects the PPU's pixel stream and
`lcd_enable_o` and exports the VGA pins and observation
([system MAS](../system/MAS.md#current-n2m_system-structure)).

## Source ownership

- [Package](../../../../src/nand2mario/rtl/video/n2m_display_pkg.sv),
  [snapshot package](../../../../src/nand2mario/rtl/video/n2m_snapshot_pkg.sv),
  [frame bridge](../../../../src/nand2mario/rtl/video/n2m_frame_bridge.sv),
  [frame store](../../../../src/nand2mario/rtl/video/n2m_frame_ram.sv),
  [scanout](../../../../src/nand2mario/rtl/video/n2m_vga_scanout.sv),
  [snapshot reader](../../../../src/nand2mario/rtl/video/n2m_frame_snapshot.sv) and
  [top](../../../../src/nand2mario/rtl/video/n2m_display.sv)
- Common [VGA timing](../../../../src/common/rtl/n2a_vga_timing.sv) and
  [simple-dual-port RAM](../../../../src/common/rtl/n2a_sdp_ram_portable.sv)
- [Python model](../../../../src/nand2mario/dv/video/display_model.py),
  [focused test](../../../../src/nand2mario/dv/video/test_display.py),
  [snapshot test](../../../../src/nand2mario/dv/video/test_display_snapshot.py),
  [system VGA test](../../../../src/nand2mario/dv/system/test_system_vga.py) and
  [system snapshot test](../../../../src/nand2mario/dv/system/test_system_snapshot.py)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
