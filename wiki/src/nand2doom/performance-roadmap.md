# nand2doom performance roadmap

Target: **10 timing-faithful simulated FPS at 25 MHz; around 8 FPS is
owner-acceptable** ([#78](https://github.com/amichai-bd/nand2anything/issues/78)),
simulation only. The [project architecture](../../project/architecture.md)
owns the FPGA destination. The
[native performance harness](platform/DV.md#native-performance-harness) owns
measurement; FPS is at 25 MHz unless labelled a projection. Numbers below keep
their original scope and are not current-head fit, timing or board results.

<!-- wiki-budget: record page; the ranked cache-study table is the retained evidence for the shipped cache geometry -->

## Scope

Delivery is direct rendering ([#135](https://github.com/amichai-bd/nand2anything/issues/135)),
the M-extension ([#70](https://github.com/amichai-bd/nand2anything/issues/70))
and measured compiler/software increments
([#75](https://github.com/amichai-bd/nand2anything/issues/75)), keeping both
boards at 25 MHz and every functional, state and pixel assertion; the final
#78 update records identities, correctness and FPS/PMON with commands.
Synthesis and physical qualification are
[#126](https://github.com/amichai-bd/nand2anything/issues/126);
[#349](https://github.com/amichai-bd/nand2anything/issues/349) (four rasters
with margin) needs both-board 25 MHz fits for RTL changes; 50 MHz
([#77](https://github.com/amichai-bd/nand2anything/issues/77)) is deferred.

## Studies

Each leaves the #349 four-raster goal unmet:
[#348 demand priority](performance-demand-prefetch-348.md),
[#368 drawers](performance-drawers-368.md) (20-frame cadence 13.08216 FPS;
physical baseline ~11.903 FPS),
[#370 wall loop](performance-wall-loop-370.md) (cadence unchanged; #369
physical ~13.129 FPS) and
[#364 BTB capacity](performance-btb-capacity-364.md) (1024 entries, 0.551%).

## Historical measured baseline

Six-stage `n2d_rv32im_core` (two refill clocks per taken transfer, one
load/mul-use bubble, 32-step divider), 16 KiB two-way I and D caches,
128-bit lines, `-Os` production image, first scene plus two gameplay frames.
**fast**: three-cycle line model. **sdram**: the earlier single-beat
controller (32-clock closed-row line read), not the later burst/open-row
controller. Both pass scene CRCs `9da80229`/`516470a8`; gameplay VGA CRCs
`d4cec909`, `3212b1fe` match across backends. Design comparisons use the
deterministic image ([time contract](software/HAS.md#deterministic-time-verification-build)).

| IPC | fast | sdram |
| --- | --- | --- |
| Whole run (resume to the end of the second gameplay frame) | 0.559 | 0.388 |
| First scene | 0.549 | 0.382 |
| Gameplay, mean of two frames | **0.649** | **0.444** |
| Gameplay frame 1 / frame 2 | 0.649 / 0.650 | 0.444 / 0.445 |

| Gameplay frame | fast | sdram |
| --- | --- | --- |
| Instructions per frame | 2.198 M | 2.198 M |
| Clock cycles per frame | 3.38 M | 4.95 M |
| Frames per second at 25 MHz | 7.39 | 5.06 |

| Share of gameplay cycles (coverage 99.85% / 99.90%) | fast | sdram |
| --- | --- | --- |
| Instruction retires | 64.9% | 44.4% |
| **D-cache miss stalls** | 11.4% | **37.9%** |
| Execute starved by fetch (branch/jump refill, I-cache misses) | 15.0% | 11.8% |
| Divide | 4.7% | 3.2% |
| Load-use bubbles | 3.6% | 2.5% |
| Multiply-use bubbles | 0.2% | 0.1% |
| Uncached wait, data admission, serialization, halted | 0% | 0% |
| Unattributed | 0.15% | 0.10% |

| Memory, gameplay per frame, sdram | Value |
| --- | --- |
| I-cache | 99.89% hits (2,883 misses); 2.55 M lookups, 16% above instructions |
| D-cache | 94.32% hits (loads 94.48%, stores 93.88%); 554 k loads, 206 k stores; 43.2 k misses, 14.1 k writebacks |
| Line read / D-miss stall / I-miss stall | 32 / 43 / 32 clocks (fast: 5 / 9) |
| Framebuffer stores | 16,000, uncached, no wait |
| Divider | 158 k busy clocks, ~4,900 divides of 32 clocks |
| Taken transfers | 246 k (11% of instructions), two refill clocks each |
| Load-use / mul-use bubbles | 121 k / 7 k |
| Downstream backpressure | 17.7 k clocks |

At 2.2 M instructions per frame, 10 FPS needs 2.5 M cycles (IPC 0.88) at
25 MHz, or 5.0 M (IPC 0.44) at the deferred 50 MHz. Ranked bottlenecks
(sdram): D-miss stalls 38%, fetch starvation 12%, divide 3.2%, load-use 2.5%,
mul-use 0.1%.

## Levers

Production, sdram, full width, two gameplay frames unless stated;
projections are planning only.

| Lever | Effect |
| --- | --- |
| SDRAM burst, open row | Projected 3.87 M cycles/frame, IPC 0.57 ([cache study](#cache-study)) |
| M-extension (two-stage multiply, early-out divide) | Projected divide 3.2% → a few tenths |
| Static prediction, RAS, 16-entry BTB | Projected 64% of two-clock redirects removed |
| [Fetch BTB](core/HAS.md#fetch-branch-target-buffer) ([#334](https://github.com/amichai-bd/nand2anything/issues/334)) | 2.10 M cycles/frame (5 rasters, 11.9 FPS); IPC 0.736 → 0.789; `ifetch_wait` 10.2% → 3.2%; swap wait 251 k → 361 k |
| tRCD/tRP at one clock ([#335](https://github.com/amichai-bd/nand2anything/issues/335)): read 11/9/13 → 10/9/11, write 10/8/12 → 9/8/10 | Deterministic: `dmiss_wait` 472.8 k → 444.6 k (−5.9%), line read 10.92 → 10.46, ~15 k work cycles/frame (0.7%). Not adopted from nand2linux #253: in-burst precharge, early response, early refresh, grant in the response clock |
| [Dirty-victim buffer](memory/HAS.md#dirty-victim-buffer) ([#347](https://github.com/amichai-bd/nand2anything/issues/347)) | Deterministic: same CRCs, IPC 0.8094 → 0.8197, `dmiss_writeback` 28,519 → 4,633 clocks/frame, ~23,886 fewer cycles (1.30%) |
| 32 KiB four-way D-cache, two-line prefetch | Projected ~3.0 M (8.3 FPS) with direct rendering |
| Direct rendering ([#135](https://github.com/amichai-bd/nand2anything/issues/135)) | Projected −43% D misses, −216 k instructions, 3.87 M → 3.19 M |
| Instruction prefetch | Small |
| [Drawers](software/HAS.md#register-resident-drawers) ([#163](https://github.com/amichai-bd/nand2anything/issues/163)) | 2.94 M → 2.52 M (7 → 6 rasters, 8.50 → 9.92 FPS); load-use 5.6% → 3.2% |
| [Status-bar copy](software/HAS.md#status-bar-only-persistence), lazy visplanes ([#164](https://github.com/amichai-bd/nand2anything/issues/164)) | Still 2.52 M; swap wait 81 k → 149 k (~68 k work cycles gone) |
| [`-O2` + engine LTO](software/HAS.md#engine-compiler-experiments) ([#75](https://github.com/amichai-bd/nand2anything/issues/75)) | 2.52 M → 2.10 M (6 → 5 rasters, 9.92 → 11.9 FPS); instructions 1.86 M → 1.55 M; I misses 2.9 k → 1.9 k; image 378 → 400 KB; `-O2` −5%, `-O3` −6%, `-O2`+LTO −15% instructions |
| 50 MHz (deferred) | ~10 FPS at 0.44 IPC |

## Cache study

Historical trace projection, not production RTL or resource qualification.
Three gameplay frames of the production fast-backend `--stream` replayed
through the [shared cache model](../../tools/cache-model/SPEC.md).

- **Timeline.** Each record's time is its cycle minus recorded stalls (miss
  intervals plus 2.0 clocks per D miss and 1.0 per I miss): a stall-free base
  of 3.00 M cycles for 2.211 M instructions per frame; overlap ~2.4 k clocks
  (0.08%). Frame 1 warms; figures average frames 2 and 3.
- **Costing.** Single-beat: measured 32 clocks per read, 26 per write, plus
  2.4 (D) and 2.8 (I) sequencing; +24 read / +16 write per 32-byte line.
  Burst: 13 per read, 11 per write (closed bank plus arbiter), +8 per extra
  16 bytes, from the [latency table](memory/HAS.md#sdram-controller); row
  hits/misses shift results by ~1-2%.
- **Model.** Blocking, one transaction, LRU (two/three ways) or tree PLRU
  (four), write-back allocate unless stated; no-allocate uses an in-order
  coalescing write buffer; prefetch into a FIFO buffer.
- **No screen buffer** drops all traffic to `I_VideoBuffer` and
  `DG_ScreenBuffer` and the two copy loops (216 k instructions, 0.28 M
  cycles); such rows rank by cycles, not IPC.
- **Validation.** Miss counts equal PMON 16, 17, 19 and 13 exactly on fast and
  within 0.1% (D) / 1.4% (I) on single-beat sdram; accesses within 0.3%;
  cycles 4.96 M vs 4.97 M measured (−0.2%) and 3.39 M vs 3.40 M (−0.3%). The
  burst column is unvalidated.

D misses per frame (43.4 k: 30.7 k read, 12.7 k write; 14.1 k writebacks):
screen buffers 40.7% of misses and 68.1% of writebacks (`I_VideoBuffer`
22.2%, `DG_ScreenBuffer` 18.5%); other zone 19.8% / 6.6%; static data and BSS
16.4% / 23.1%; column-drawer WAD 7.4%; span-drawer WAD 6.1%; code and rodata
5.1%; composite textures, colormaps, lumps, HUD 3.6%; stack and heap 0.9% /
2.2%.

M9K counts are I+D estimates (16 KiB caches: 34); the DE2-115 then had 264
of 432 blocks free.

| Rank | Configuration | Cycles/frame, burst SDRAM | FPS, burst | IPC, burst | IPC, single-beat SDRAM | D-miss stall, burst | D misses/frame: read / write / writeback | I+D M9K | Complexity |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |
| 1 | D 64K/4w + prefetch + no-allocate/4 + no screen buffer \* | 2.94 M | 8.51 | 0.679 | 0.611 | 6.0% | 13.5k / 11.8k / 1.2k | 84 | high+software |
| 2 | D 64K/4w + prefetch (2-line) + no screen buffer \* | 2.97 M | 8.43 | 0.673 | 0.601 | 6.8% | 12.8k / 2.5k / 3.0k | 84 | medium+software |
| 3 | D 32K/4w + prefetch (2-line) + no screen buffer \* | 3.02 M | 8.28 | 0.661 | 0.578 | 8.5% | 15.9k / 2.7k / 3.5k | 52 | medium+software |
| 4 | D 64K/4w, 32 B + no screen buffer \* | 3.02 M | 8.27 | 0.660 | 0.577 | 8.7% | 8.4k / 1.3k / 1.8k | 80 | low+software |
| 5 | D 32K/4w + no screen buffer \* | 3.08 M | 8.11 | 0.647 | 0.563 | 10.5% | 15.9k / 2.7k / 3.5k | 52 | low+software |
| 6 | D prefetch (2-line) + no screen buffer \* | 3.12 M | 8.01 | 0.639 | 0.536 | 11.5% | 21.6k / 3.0k / 4.3k | 34 | medium+software |
| 7 | D no-allocate/4 + no screen buffer \* | 3.13 M | 7.98 | 0.637 | 0.544 | 11.8% | 22.3k / 13.3k / 1.9k | 34 | medium+software |
| 8 | no screen-buffer traffic \* | 3.19 M | 7.85 | 0.626 | 0.529 | 13.4% | 21.6k / 3.0k / 4.3k | 34 | software |
| 9 | D 64K/4w + prefetch + no-allocate/4 | 3.24 M | 7.71 | 0.682 | 0.552 | 6.0% | 21.7k / 90.8k / 1.2k | 84 | high |
| 10 | D 32K/4w + prefetch + no-allocate/4 | 3.29 M | 7.60 | 0.672 | 0.535 | 7.3% | 24.6k / 90.9k / 1.6k | 52 | high |
| 11 | D 64K/4w + prefetch (2-line) | 3.42 M | 7.30 | 0.646 | 0.538 | 11.0% | 20.8k / 11.1k / 11.6k | 84 | medium |
| 12 | D 32K/4w + prefetch (2-line) | 3.50 M | 7.15 | 0.632 | 0.513 | 12.9% | 24.6k / 11.8k / 12.7k | 52 | medium |
| 13 | D write-no-allocate, 8-entry write buffer | 3.56 M | 7.02 | 0.621 | 0.487 | 14.4% | 30.4k / 91.9k / 1.9k | 34 | medium |
| 14 | D write-no-allocate, 4-entry write buffer | 3.56 M | 7.02 | 0.621 | 0.482 | 14.4% | 30.4k / 91.9k / 1.9k | 34 | medium |
| 15 | D write-no-allocate, 2-entry write buffer | 3.56 M | 7.02 | 0.621 | 0.479 | 14.5% | 30.4k / 91.9k / 1.9k | 34 | medium |
| 16 | D 64K/4w, 32 B lines | 3.60 M | 6.94 | 0.614 | 0.496 | 15.5% | 12.4k / 6.1k / 6.6k | 80 | low |
| 17 | D next-line prefetch, 2-line buffer | 3.62 M | 6.90 | 0.610 | 0.476 | 15.9% | 30.7k / 12.7k / 14.1k | 34 | medium |
| 18 | D 64K/2w | 3.65 M | 6.85 | 0.605 | 0.494 | 16.6% | 19.9k / 11.2k / 11.7k | 84 | low |
| 19 | D 64K/4w | 3.66 M | 6.82 | 0.604 | 0.491 | 16.9% | 20.8k / 11.1k / 11.6k | 84 | low |
| 20 | D 32K/4w | 3.74 M | 6.68 | 0.591 | 0.472 | 18.7% | 24.6k / 11.8k / 12.7k | 52 | low |
| 21 | D 32K/2w | 3.76 M | 6.65 | 0.588 | 0.469 | 19.0% | 25.5k / 11.8k / 12.7k | 50 | low |
| 22 | D next-line prefetch, 1-line buffer | 3.77 M | 6.63 | 0.586 | 0.443 | 19.2% | 30.7k / 12.7k / 14.1k | 34 | medium |
| 23 | I32K/2w, D16K/2w | 3.84 M | 6.51 | 0.576 | 0.451 | 21.4% | 30.7k / 12.7k / 14.1k | 50 | low |
| 24 | D 16K/4w | 3.85 M | 6.50 | 0.575 | 0.450 | 20.9% | 29.8k / 12.5k / 13.8k | 36 | low |
| 25 | current: I16K/2w, D16K/2w, 16 B lines | 3.87 M | 6.46 | 0.572 | 0.446 | 21.3% | 30.7k / 12.7k / 14.1k | 34 | none |
| 26 | I+D 32 B lines | 3.89 M | 6.43 | 0.569 | 0.428 | 21.7% | 20.8k / 7.8k / 9.2k | 34 | low |
| 27 | D 32 B lines | 3.89 M | 6.43 | 0.569 | 0.429 | 21.7% | 20.8k / 7.8k / 9.2k | 34 | low |
| 28 | split I8K/2w, D32K/4w | 3.89 M | 6.43 | 0.568 | 0.442 | 18.0% | 24.6k / 11.8k / 12.7k | 44 | low |
| 29 | D next-line prefetch x2, 2-line buffer | 3.93 M | 6.36 | 0.563 | 0.396 | 22.3% | 30.7k / 12.7k / 14.1k | 34 | medium |
| 30 | split I8K/2w, D24K/3w | 3.94 M | 6.35 | 0.561 | 0.433 | 19.0% | 27.1k / 12.0k / 13.2k | 35 | low |

\* Direct framebuffer rendering: the program also drops the two copy loops, 216 k instructions and 0.28 M stall-free cycles per frame; its IPC counts only the instructions that remain.

Findings: direct rendering is the largest single gain (−43% D misses, −70%
writebacks, 3.87 M → 3.19 M, 6.5 → 7.9 FPS); capacity and associativity then
pay (32 KiB four-way 3.08 M; 64 KiB four-way with prefetch 2.97 M), while
associativity alone at 16 KiB gains under 1%; prefetch needs a two-line
buffer (56% useful, 43% with direct rendering; two lines ahead loses);
no-allocate saves ~2% after direct rendering at the highest complexity;
32-byte lines do not pay without critical word first (+62% burst, +75%
single-beat line cost); the I-cache is ~1.2% of cycles (8 KiB loses, 32 KiB
gains 0.7%); the D-side ceiling is near (6-7% stall at best). Recommendation,
in order: direct rendering; 32 KiB four-way tree-PLRU D-cache (52 M9Ks); a
two-line next-line D prefetch. At ~1.995 M instructions per frame, 10 FPS
needs IPC 0.80; the best projection is 0.67-0.68, leaving branch refill,
divide and instruction count.

## Reproducing

The single-beat baseline needs its original inputs; current RTL uses the
burst controller. Each run takes about 20 minutes on a loaded four-core host;
the study replays about 25 minutes with two workers.

```text
env MAKEFLAGS=-j1 python3 tools/build/build.py compile n2d_perf_sdram
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --frames 2 --check-pins
```

`--check-pins` applies only to the deterministic reference image; use
`--variant production` without it for production. The study records
`--variant production --frames 3 --stream` into `workdir/perf/fast-stream`
and `workdir/perf/sdram-stream`, then:

```text
python3 src/nand2doom/tools/n2d_cache_study.py convert \
  --stream workdir/perf/fast-stream/stream.bin.gz \
  --report workdir/perf/fast-stream/report.txt --output workdir/cache-study/fast
python3 src/nand2doom/tools/n2d_cache_study.py convert \
  --stream workdir/perf/sdram-stream/stream.bin.gz \
  --report workdir/perf/sdram-stream/report.txt --output workdir/cache-study/sdram
python3 src/nand2doom/tools/n2d_cache_study.py study \
  --fast workdir/cache-study/fast --sdram workdir/cache-study/sdram \
  --fast-report workdir/perf/fast-stream/report.txt \
  --sdram-report workdir/perf/sdram-stream/report.txt --output workdir/cache-study/results
```

`study.json` holds every configuration's counts, attribution, stalls and
validation; `study.md` is the ranked table.
