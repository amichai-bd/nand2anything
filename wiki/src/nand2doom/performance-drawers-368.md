# Software drawer study (#368)

Profiles production Doom at 25 MHz and screens at most three drawer variants
on top of direct rendering, status-bar persistence, lazy visplanes,
register-resident drawers and `-O2`/LTO. No RTL or physical action. The
[software HAS](software/HAS.md#register-resident-drawers) owns the pixel
contract and the [software DV](software/DV.md#register-resident-drawer-equivalence)
its checks.

## Fresh production baseline

Source `2c4606dc2d3ccc39e4ea9bb130193d1dbd09783d`; firmware
`75269ca39a64aa5c5e78604e943d0c3915a67c325575be338d12dead7b2264a1` (399,576
bytes); GCC 13.2.0-11ubuntu1+12, binutils 2.42, Verilator 5.052. Full SDRAM
geometry, no input, two frames reproduce #348: 2,100,000 clocks each, tics
8/11, framebuffer `53dfbd59` / `1f829633`, no traps or swap-guard hits.

```text
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant production --frames 2 --game-state --stream --trace-cycles 52000000:60000000 --output workdir/perf/368-base-production-profile
riscv64-unknown-elf-nm -S --defined-only workdir/software/n2d_doom/n2d_doom.elf
riscv64-unknown-elf-objdump -d workdir/software/n2d_doom/n2d_doom.elf
python3 src/nand2doom/tools/n2d_sw_profile.py --trace workdir/perf/368-base-production-profile/trace.txt --symbols workdir/assembly/base-symbols.txt --summary workdir/perf/368-base-production-profile/summary.json --wait-range 0x331f4:0x33200 --output workdir/perf/368-base-production-profile/software-profile.json
```

The wait range is this ELF's three-instruction acquire poll loop. The
profiler clips startup, applies Resume's 130,574-cycle offset, reconciles
retirement counts and attributes each retirement interval to the last retired
function PC (a cost screen, not causal stall attribution); `DG_SleepMs` is
labelled separately. Synthetic parser tests cover offsets, clipping, symbol
boundaries, wait descendants and incomplete traces.

| Per-frame measure | Frame 1 | Frame 2 |
| --- | --- | --- |
| Interval clocks | 2,100,000 | 2,100,000 |
| Request-to-flip clocks (overlaps game work) | 319,941 | 402,380 |
| Poll-to-flip clocks | 259,875 | 318,725 |
| Useful interval minus polling | 1,840,125 | 1,781,275 |
| Useful deficit above 1,680,000 | 160,125 | 101,275 |
| Trace-labelled polling clocks | 259,878 | 318,733 |
| Retired instructions | 1,674,215 | 1,689,561 |

| Function | Mean attributed clocks/frame | Mean instructions/frame |
| --- | --- | --- |
| `R_DrawColumn` | 388,408.5 | 354,751 |
| `R_DrawSpan` | 378,058 | 349,300 |
| `R_StoreWallRange` | 260,868.5 | 198,234 |
| `D_Display.part.0` | 148,914.5 | 116,556 |
| `R_MapPlane` | 95,695.5 | 80,860 |

Drawers average 766,466.5 clocks/frame (~42.3% of useful work); covering the
mean 130,700-clock deficit would need ~17% of combined drawer cost (~21% for
frame one). The four-pixel kernels are 35 (column) / 42 (span) instructions
with grouped loads, no spills and four byte stores; scalar tails rematerialize
position with extra arithmetic. Two frames run 13,664 / 13,422 four-pixel
groups and 5,616 / 2,028 tail pixels.

## Candidate screen and selection

Same RTL and `-O2`/LTO. 8x kernels are 68 / 82 instructions with more I-cache
misses; unsigned column encoding cuts the 4x column kernel to 31.

| Candidate | Frame intervals | Useful cycles (interval minus spin) | Matched-state result |
| --- | --- | --- | --- |
| Baseline | 2,100,000 / 2,100,000 | 1,840,125 / 1,781,275 | tics 8 / 11 |
| Remainder-first 4x | 2,100,000 / 2,100,000 | 1,824,396 / 1,765,439 | saves 15,729 / 15,836; states and CRCs match |
| Remainder-first 8x | 2,100,000 / 2,100,000 | 1,883,361 / 1,826,299 | regresses 43,236 / 45,024; states and CRCs match |
| Encoded column + remainder-first 4x | 2,100,000 / 1,680,000 | 1,804,103 / 1,680,000 | first saves 36,022; second state differs |

Rejected at inspection: both MULHU span masks (texture-to-colormap load
chains) and packed stores (packing cost exceeds saved stores). Scene state
matches everywhere (gametic/leveltime 2, maketic 6, PRNG 55, RNG 66, fuzz 0);
the third candidate's frame one matches baseline (8/8/8, RNG 72), frame two
ends 8/11/8, RNG 72 vs baseline 11/11/11, RNG 75, so it is not equal work.
Fixed-time ISS comparison matches all 38 CRC/state snapshots (24 gameplay
plus scene and wipe, 14 state fields, menu and automap toggles, viewheight
144/168, one wipe init and fourteen melt steps) with strict alignment
controls; this is a software witness, not RTL timing.

## Physical baseline

Board-host baseline of reviewed main `2c4606d`, unchanged 25 MHz SOF (prefix
`eafe3b75`): three uninterrupted 120 s no-input start-room windows, 1,430
submitted frames each, FPS bounds [11.871688, 11.933312], [11.874023,
11.933304], [11.873625, 11.933305] (midpoints ~11.903); counters 376 / 1806 /
3236 / 4666; identity matches; request/state/error zero; webcam shows game
and HUD. Summary SHA-256
`14a2275c5ca487a7fdb8eec07948c65acb28ae28f7a3b6cc79325a52bf93e2a3`. The
unchanged DE2-115 fit passes at 25 MHz: 27,765 LEs, 317 M9Ks, minimum slack
0.149 ns. Not candidate evidence.

## Outcome

The third candidate is selected. Twenty production frames:
5,4,5,4,5,4,5,4,5,4,5,4,5,5,4,5,4,5,4,5 rasters, mean 1,911,000 cycles,
**13.08216 simulated FPS**, gameplay IPC 0.8049; short of 14 FPS and #349.
Final firmware `da512254bfb83c9a7d4312fc0b8bc6fc8f53fb8f445d1e72e4da931ed843e15c`
and the screened `fb54c27e8d65a27c3ab19a3ebbc24ffe8d9477679b70f5e9c184ac23eb8532b4`
(399,440 bytes) differ only in the capture identity at [237232,237264), so
the cadence proof carries over. The full render-verification oracle passes;
four Quartus unit-test failures (BTB-tag node inference, DE2 resource total,
used-port geometry, M9K headroom) reproduce on base `2c4606d` and are
untouched. The fixed-time helper and alignment controls are pinned in
[issue evidence](https://github.com/amichai-bd/nand2anything/issues/368#issuecomment-6053407578).
