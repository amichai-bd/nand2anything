# nand2mario display verification plan

## Oracle

The independent Python [display model](../../../../src/nand2mario/dv/video/display_model.py)
is written from [HAS.md](HAS.md) and never reads the RTL: `sync_levels`
and `expected_rgb` give, for every raster coordinate of the 800x525 frame,
the sync levels of the common contract and the RGB of a displayed frame
(border, blanking, white when blank, the palette shade of
`((x - 80) // 3, (y - 24) // 3)`); `expected_frame`/`expected_line` list
every output clock; `compare_clocks` names the first mismatching
coordinate; `FrameBridgeModel` states the bank policy as events;
`SnapshotBridgeModel` adds the frame IDs and the snapshot pin;
`snapshot_record` encodes the record of a frame (header and four shades per
byte); `write_rgb_png` saves a captured frame.

## Focused target `n2m_display`

The cocotb target elaborates the product top `n2m_display` directly with
the common timing and portable RAM. The bench drives only its ports: a
synthetic PPU pixel stream (one-cycle pulses in raster order with seeded
0..3 idle cycles between pixels, far faster than the PPU, which the bridge
must not care about), the LCD enable, and reset. Phases that must finish
their stimulus before the next raster origin begin at an output frame
start. It fills every bank with
seeded garbage through the simulator before the first edge because the
store has no power-up value. Output is sampled on falling edges; the
observation pulses and `pixel_start_o` are recorded by edge-triggered
watchers with their edge index. Seed 83 is the registry default; any seed
is accepted and printed.

Phases, each asserting its own pulse record (the exact multiset of
`frame_complete_o`/`frame_swapped_o`/`frame_dropped_o`/`frame_repeated_o`
pulses since the phase began) and the edges that matter:

1. **Blank frame and sync timing.** From the first `pixel_start_o`, all
   420,000 output clocks of one frame equal the model's blank frame
   (white window, black border, black blanking, syncs at the contract
   positions) and the next `pixel_start_o` is exactly 420,000 clocks
   later. `display_valid_o` is low; no pulse.
2. **First frame.** LCD on, one random frame driven; exactly one
   completion and one swap, the swap at the first origin at or after the
   cycle the last pixel was presented in, `pixel_start_o` one edge after
   the swap pulse, and the following full frame equals the model's scaled
   image of that frame. The frame is saved as `vga_frame1.png`. A
   negative control flips one source pixel and requires the comparison to
   fail.
3. **Drop.** From a frame start, two frames complete before the next
   origin: two completions, one drop, one swap at that origin, and sampled
   lines (image edges, border, blanking, random image lines) show the
   second frame.
4. **Repeat.** A frame with nothing new: one repeat pulse at the origin and
   the same frame on the sampled lines.
5. **Origin boundary.** A frame whose last pixel is presented in the
   origin cycle swaps at that origin (completion and swap pulses in one
   edge); one presented a cycle later makes that origin repeat and swaps
   at the next, 420,000 clocks on. Sampled lines show each frame.
6. **LCD off.** With the LCD off a complete frame is not fresh: the next
   origin has no pulse, blanks the display (white window on the sampled
   lines, `display_valid_o` low). LCD on again: the next frame is still
   blank with no pulse; a new complete frame swaps in and shows. A brief
   LCD-off inside one frame after a completion yields one completion and
   one repeat, and the sampled lines still show the previous frame.
7. **LCD-off invalidation priority.** Starting from a display blanked by
   an origin with the LCD off, a frame's last pixel is sampled with the LCD
   off and the LCD is enabled in the very next cycle, once with the raster
   origin in that same cycle and once with the origin a whole frame later.
   Each case records only the completion pulse (no swap, no repeat), keeps
   `display_valid_o` low and shows white on the sampled lines; a frame
   completed with the LCD on then swaps in and shows, proving recovery.

Finally every recorded `pixel_start_o` interval is 420,000 clocks. The RTL
assertions (bank roles distinct, display bank changes only at the origin,
writes never hit the display bank, pixel and read index bounds, common
event consistency) are active and fatal.

Bounds: 16,000,000 counted edges, the builder's 300-second wall timeout
and an 800 ms simulated-time guard; the run is about 12 million edges
(two output frames captured in full, the rest sampled) and about a minute
and a half.

Run:

```sh
python3 tools/build/build.py test n2m_display
python3 tools/build/build.py test n2m_display --seed <n>
```

## Focused target `n2m_display_snapshot`

The same top and sources under
[`test_display_snapshot.py`](../../../../src/nand2mario/dv/video/test_display_snapshot.py),
reusing the display bench (seeded garbage store, synthetic pixel stream,
pulse watchers, origin arithmetic) and driving the snapshot ports: pin and
release as one-cycle pulses, optionally presented in an exact cycle, and
the byte port as a request held until an edge samples it with ready high,
then one response checked to last one cycle. Seed 83 is the registry
default; any seed is accepted and printed. Checks, against the model:

1. **First frame.** Before any complete frame a pin leaves
   `snapshot_pinned_o` low and reads answer zero.
2. **Identity.** Frame A completes and swaps in as frame ID 1; the pin
   holds it; the header carries `"NM"`, version 1, on screen, ID 1 and a
   bank whose store contents (read through the simulator) equal A.
3. **Held under production.** Frame B completes while pinned: the origin
   repeats (no swap) although B is fresh. One whole output frame is then
   captured while the entire 5,768-byte record is read concurrently (so
   the reader shares the read port during image lines) and frame C
   completes, dropping B: the output frame equals A clock by clock, the
   record equals the model's record of A, the pulse record is exactly two
   completions, two repeats and one drop, and the pinned bank still equals A.
   No pixel byte takes more than 500 edges. A record check against A with
   one changed pixel must fail (negative control).
4. **Idempotence.** A second pin keeps bank and ID 1.
5. **Release.** The next origin swaps C in as ID 3 (B, ID 2, was dropped),
   in a different bank; C's whole record reads back.
6. **Origin cycle.** With D fresh, a pin presented in the origin cycle
   holds C (that origin repeats); a release presented in the next origin
   cycle lets that origin swap D in (ID 4): the swap pulse lands exactly
   one frame later and the output shows D.
7. **LCD off while pinned.** D pinned, the LCD goes off: the next origin
   blanks the window and lowers `display_valid_o`; the pin stays and the
   record still reads as D with the on-screen flag clear. After the release
   a pin has no effect (nothing displayed). LCD on, E completes and swaps in
   as ID 5 and can be pinned and read.
8. **Reset.** A reset clears the pin; reads answer zero.

The RTL assertions are active and fatal, among them that the pinned display
bank and ID never change, that the reader never takes a read the scanout
consumes, and that pin and release never coincide. A mutant bridge that
swaps while pinned fails this target at the pinned-bank assertion.

Bounds: 8,000,000 counted edges, the builder's 600-second wall timeout and a
900 ms simulated-time guard; the run is about 5.1 million edges and under a
minute.

```sh
python3 tools/build/build.py test n2m_display_snapshot
python3 tools/build/build.py test n2m_display_snapshot --seed <n>
```

The host decoder of the record is covered by its
[unit test](../../../tools/n2m-board/SPEC.md#verification).

## System VGA frame

The [`n2m_system_vga`](../system/DV.md#n2m_system-vga-frame) target runs
the background program on the real system, captures one PPU frame on the
public pixel stream (compared with the PPU renderer) and then one complete
VGA frame from the system's output pins after the swap that followed it,
clock by clock against `expected_frame` of the captured PPU frame; it is
the integration consumer of this block.

## Limits

Quartus fit of the three banks, the DE10-Lite pins, a physical monitor,
colour themes and the DMG first-frame-after-LCD-on behavior are not
covered; the board tier owns the first three. The
[system snapshot test](../system/DV.md#n2m_system-frame-snapshot) reads
snapshots over the real loader; physical snapshot acquisition is not
simulated here.
