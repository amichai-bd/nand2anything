# nand2mario display verification

## Oracle

The [display model](../../../../src/nand2mario/dv/video/display_model.py)
gives sync levels and RGB of every coordinate (`expected_frame`,
`expected_line`, `compare_clocks`), the bank policy (`FrameBridgeModel`,
`SnapshotBridgeModel`) and `snapshot_record`.

## Target `n2m_display`

The bench drives a synthetic stream (seeded 0..3 idle cycles), LCD enable
and reset; banks start as garbage; output is sampled on falling edges and
each phase asserts its exact pulse multiset. Seed 83. Bounds 16,000,000
edges, 300 s, 800 ms; about 12 million edges.

| Phase | Requirement | Check |
| --- | --- | --- |
| 1 Blank | DSP-R1, R6 | All 420,000 clocks of one frame equal the blank frame; next `pixel_start_o` 420,000 later; `display_valid_o` low; no pulse. |
| 2 First frame | DSP-R2, R3, R5 | One completion, one swap at the first origin at or after the last pixel, `pixel_start_o` one edge after it; next full frame equals the scaled model (saved `vga_frame1.png`). Flipping one source pixel must fail. |
| 3 Drop | DSP-R5 | Two completions before an origin: one drop, one swap; sampled lines show the second. |
| 4 Repeat | DSP-R5 | One repeat, same frame. |
| 5 Origin boundary | DSP-R5 | Last pixel in the origin cycle swaps there (same edge); a cycle later repeats and swaps 420,000 clocks on. |
| 6 LCD off | DSP-R6 | Off-LCD frame not fresh: next origin blanks with no pulse; LCD on still blank until a new frame swaps in. Brief off after a completion gives one completion and one repeat, previous frame kept. |
| 7 Invalidation priority | DSP-R6 | From a blanked display, last pixel with LCD off and LCD on next cycle, with the origin in that cycle and a frame later: completion only, valid low, white; an LCD-on frame then recovers. |

Every `pixel_start_o` interval is 420,000 clocks.

```sh
python3 tools/build/build.py test n2m_display [--seed <n>]
```

## Target `n2m_display_snapshot`

[`test_display_snapshot.py`](../../../../src/nand2mario/dv/video/test_display_snapshot.py)
reuses the bench with pin/release pulses and held byte requests. Seed 83.
Bounds 8,000,000 edges, 600 s, 900 ms; about 5.1 million edges.

| Step | Requirement | Check |
| --- | --- | --- |
| 1 | SNP-R2, R5 | Pin before any frame does nothing; reads answer zero. |
| 2 | SNP-R1 | A swaps in as ID 1 and pins; header `"NM"`, version 1, on screen, ID 1, bank whose contents equal A. |
| 3 | SNP-R3, R5 | B completes pinned: repeat, no swap. One whole output frame captured while the full record is read (sharing the port) and C drops B: output equals A clock by clock, record equals A, pulses exactly two completions, two repeats, one drop; no pixel byte over 500 edges; one changed pixel must fail. |
| 4 | SNP-R2 | Second pin keeps bank and ID 1. |
| 5 | SNP-R4 | Release: C swaps in as ID 3 in another bank; record reads back. |
| 6 | SNP-R2, R4 | D fresh: pin in the origin cycle holds C; release in the next origin cycle swaps D (ID 4) exactly a frame later. |
| 7 | SNP-R3 | D pinned, LCD off: blank, valid low, pin kept, record D with on-screen clear; after release a pin does nothing; E swaps in as ID 5 and reads. |
| 8 | DSP-R7 | Reset clears the pin; reads answer zero. |

```sh
python3 tools/build/build.py test n2m_display_snapshot [--seed <n>]
```

## System coverage

[`n2m_system_vga`](../system/DV.md#n2m_system-vga-frame) captures one PPU
frame and the following complete VGA frame from the system pins, clock by
clock. The [system snapshot test](../system/DV.md#n2m_system-frame-snapshot)
reads snapshots over the real loader; the record decoder has its
[unit test](../../../tools/n2m-board/SPEC.md#verification). Not covered:
Quartus fit, pins, physical monitor, colour themes, DMG first frame after
LCD-on.
