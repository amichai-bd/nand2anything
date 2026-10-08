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

## Candidate screen and selection

All three production screens used unchanged RTL/constraints and the same
O2/LTO compiler profile. Remainder-first 4x keeps the grouped four texture
loads and four colormap loads; its kernels remain 35 column / 42 span
instructions per four pixels. The 8x kernels use 68 / 82 instructions and
increase I-cache misses. Unsigned column encoding removes four ANDs from the
4x kernel (31 instructions), with no hot-loop stack spills.

| Candidate | Frame intervals | Useful cycles (interval minus spin) | Matched-state result |
| --- | --- | --- | --- |
| Baseline | 2,100,000 / 2,100,000 | 1,840,125 / 1,781,275 | tics 8 / 11 |
| Remainder-first 4x | 2,100,000 / 2,100,000 | 1,824,396 / 1,765,439 | saves 15,729 / 15,836; states and CRCs match |
| Remainder-first 8x | 2,100,000 / 2,100,000 | 1,883,361 / 1,826,299 | regresses 43,236 / 45,024; states and CRCs match |
| Encoded column + remainder-first 4x | 2,100,000 / 1,680,000 | 1,804,103 / 1,680,000 | first saves 36,022; second state differs |

The third candidate preserves the original span arithmetic and grouped loads.
Both proposed MULHU span masks were rejected at assembly inspection: despite
fewer ALU instructions, lowering introduces immediate texture-load to
colormap-load dependency chains. Neither received an additional production
screen. Packed stores were also rejected before screening because their
packing arithmetic has no credible gain against the existing byte stores.

First scene state matches every candidate (gametic/leveltime 2, maketic 6,
PRNG 55, RNG 66, fuzz 0). Third-candidate first-frame end state matches baseline
(gametic/leveltime/maketic 8, RNG 72). Its second ends at gametic/leveltime 8,
maketic 11, RNG 72, versus baseline 11/11/11, RNG 75. Equal CRCs there do not
justify an equal-work saving. This is the first four-raster production frame,
but frame one still takes five rasters; #349 remains unmet. The twenty-frame extension measures sustained cadence and catch-up behavior.

Matching fixed-time software execution compares all 38 CRC/state snapshots
(24 gameplay plus scene/wipe), including 14 state fields. Menu and automap
both toggle, viewheight includes 144/168, and ELF-resolved watches confirm one
wipe initialization and fourteen melt steps before scene. Baseline and third
candidate match every snapshot. The pinned scratch ISS has strict alignment
rejection, verified by odd halfword store, misaligned word store/load and legal
unaligned byte controls. It is a software witness, not RTL timing or a physical
oracle. Native render-verification and scoped regression remain required.

The valid-input pinned upstream drawer oracle remains unchanged (20,000
columns and 20,000 spans). A separate scalar prior-main contract checks 6,804
boundary cases, guard bytes, wrapping and remainder lengths, and no writes
for nonpositive counts. Unsafe upstream do/while spans are never called with
empty/negative spans. Encoding-shift and empty-guard mutations are detected.

## Physical baseline

The firstmate separately delegated the reviewed-main baseline to the board
host: source `2c4606d`, unchanged 25 MHz SOF (SHA prefix `eafe3b75`). Three
uninterrupted 120-second no-input start-room windows each submit 1,430 frames.
Measured FPS bounds are [11.871688, 11.933312], [11.874023, 11.933304] and
[11.873625, 11.933305], with midpoints about 11.903 FPS. Endpoint counters are
376 / 1806 / 3236 / 4666, identity matches, and request/state/error are zero.
The board webcam confirms game/HUD. Cache-maintained endpoint halts and
cold-cache/catch-up boundary effects are included; there are no interior reads
or input events. This is baseline physical evidence, not candidate validation.

Compact physical summary SHA-256:
`14a2275c5ca487a7fdb8eec07948c65acb28ae28f7a3b6cc79325a52bf93e2a3`.
The separately authorized unchanged-RTL DE2-115 full fit passes at 25 MHz,
27,765 LEs / 317 M9Ks, minimum all-analysis slack 0.149 ns. Its 46 source,
header and constraint hashes and original SOF are retained for exact later
physical delegation; no programming was performed by this implementer.

## Outcome

The selected third candidate's twenty-frame production extension passes with
no traps or errors: eleven five-raster and nine four-raster frames, in order
5,4,5,4,5,4,5,4,5,4,5,4,5,5,4,5,4,5,4,5. Mean interval is 1,911,000 cycles,
13.08216 simulated FPS at 25 MHz, gameplay IPC 0.8049. The repeated first frame
retains the measured state-qualified saving; later differing tic schedules
are cadence observations, not equal-work savings. This falls short of 14 FPS
and #349. Final-identity production two-frame timing, spins, retirement and states reproduce
those screened values exactly. Final production firmware SHA-256 is
`da512254bfb83c9a7d4312fc0b8bc6fc8f53fb8f445d1e72e4da931ed843e15c`;
the frozen screened image is
`fb54c27e8d65a27c3ab19a3ebbc24ffe8d9477679b70f5e9c184ac23eb8532b4`.
Both are 399,440 bytes and match byte-for-byte outside the manifest-derived
32-byte read-only capture identity at [237232,237264). The builder upgrade
changes source identity, not drawer execution. This qualifies reuse of the
frozen twenty-frame cadence proof, independently checked by the firstmate.

The unchanged native full-geometry render-verification oracle passes with
zero errors. Final scoped level0 head/base both report 17 PASS and one known
#192 Python-3.12 zstd skip. Changed drawer tool tests report 31 PASS plus that
skip; all six profiler tests pass. A broader 335-test discovery run exposes
four pre-existing Quartus test failures; all four reproduce on base 2c4606d
(42 Quartus tests), with unchanged test/tool sources. These are BTB-tag node
inference, DE2 resource total, used-port geometry rejection, and fitter M9K
headroom expectations. They are not suppressed or modified in this software
issue. Half-geometry oracle qualification is recorded in delivery evidence.

The fixed-time helper source, preparation script and strict alignment controls
are pinned durably in [issue evidence](https://github.com/amichai-bd/nand2anything/issues/368#issuecomment-6053407578).
The separate next wall-loop observation is deferred beyond this issue; no
wider optimization scope is inferred from these results.
