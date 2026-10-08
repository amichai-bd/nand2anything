# Software drawer study (#368)

This bounded study profiles production Doom at 25 MHz and screens at most
three small drawer variants. Existing direct framebuffer rendering, status-bar
persistence, lazy visplanes, register-resident four-pixel drawers and engine
`-O2`/LTO remain the baseline. No product RTL or physical action is part of
this study. [Software MAS](software/MAS.md#register-resident-drawers) owns the
pixel contract; [software DV](software/DV.md#register-resident-drawer-equivalence)
owns correctness requirements.

## Fresh production baseline

Source: `2c4606dc2d3ccc39e4ea9bb130193d1dbd09783d`. Firmware SHA-256:
`75269ca39a64aa5c5e78604e943d0c3915a67c325575be338d12dead7b2264a1`,
399,576 bytes. GCC 13.2.0-11ubuntu1+12, binutils 2.42, Verilator 5.052.
The full SDRAM geometry, unchanged production clock, no input, two gameplay
frames reproduce the #348 result: 2,100,000 clocks each, game tics 8/11,
framebuffer CRCs `53dfbd59` / `1f829633`, zero traps and swap guards.

```text
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant production --frames 2 --game-state --stream --trace-cycles 52000000:60000000 --output workdir/perf/368-base-production-profile
riscv64-unknown-elf-nm -S --defined-only workdir/software/n2d_doom/n2d_doom.elf
riscv64-unknown-elf-objdump -d workdir/software/n2d_doom/n2d_doom.elf
python3 src/nand2doom/tools/n2d_sw_profile.py --trace workdir/perf/368-base-production-profile/trace.txt --symbols workdir/assembly/base-symbols.txt --summary workdir/perf/368-base-production-profile/summary.json --wait-range 0x331f4:0x33200 --output workdir/perf/368-base-production-profile/software-profile.json
```

The explicit wait range is from this actual ELF's three-instruction acquire
poll loop, not its useful framebuffer-copy body. The profiler clips startup,
applies Resume's 130,574-cycle offset to report windows, and reconciles frame
retirement counts. It attributes intervals between retirements to the last
retired function PC; pipeline/call-boundary costs are not causal per-instruction
stall measurements. `DG_SleepMs` and its descendants are separately labelled
when present. Synthetic parser tests cover offsets, clipped accounting,
symbol boundaries, wait descendants and incomplete traces.

| Per-frame measure | Frame 1 | Frame 2 |
| --- | --- | --- |
| Interval clocks | 2,100,000 | 2,100,000 |
| Request-to-flip clocks (overlaps game work) | 319,941 | 402,380 |
| Poll-to-flip clocks | 259,875 | 318,725 |
| Useful interval minus polling | 1,840,125 | 1,781,275 |
| Useful deficit above 1,680,000 | 160,125 | 101,275 |
| Trace-labelled polling clocks | 259,878 | 318,733 |
| Retired instructions | 1,674,215 | 1,689,561 |

[The #348 decision](performance-demand-prefetch-348.md#useful-work-correction-from-368)
corrects its earlier optimistic request-to-flip subtraction explicitly.

## Hot functions and assembly opportunities

| Function | Mean attributed clocks/frame | Mean instructions/frame |
| --- | --- | --- |
| `R_DrawColumn` | 388,408.5 | 354,751 |
| `R_DrawSpan` | 378,058 | 349,300 |
| `R_StoreWallRange` | 260,868.5 | 198,234 |
| `D_Display.part.0` | 148,914.5 | 116,556 |
| `R_MapPlane` | 95,695.5 | 80,860 |

Both drawer main loops already group four texture loads then four colormap
loads. Simple source rescheduling duplicates an existing compiler result.
The main four-pixel kernels have 35 column / 42 span instructions, no hot-loop
stack spills, and four byte stores. Scalar-tail setup rematerializes position
and destination with extra arithmetic, including multiplication. The two
frames execute 13,664 column / 13,422 span four-pixel groups and 5,616 column /
2,028 span scalar tail pixels.

Drawers average 766,466.5 attributed clocks/frame, about 42.3% of useful work.
The mean useful deficit is 130,700 clocks: roughly 17% combined drawer
improvement, or about 21% of that mean drawer cost to cover the first frame,
if other work stayed fixed. This is a profiling ceiling requirement, not a
claim that any candidate can remove that cost. `R_StoreWallRange` is the next
dominant function outside this bounded drawer scope.

Selected screen scope: remainder-first four-pixel loops to avoid post-loop
rematerialization, and bounded eight-pixel loops if actual lowering avoids
spills. Aligned packed span stores are considered only after comparing their
additional packing arithmetic with the stores removed; framebuffer stores
have no uncached-wait cost in this baseline. No blind full candidate matrix or
full-profile retuning is justified by the historical drawer percentage.

## Outcome

Candidate measurements, matching-state correctness and the decision remain
pending. #349 is not achieved by this baseline or by a projection. Actual
production per-frame results, a winning twenty-frame extension, and separately
coordinated physical evidence determine subsequent acceptance.
