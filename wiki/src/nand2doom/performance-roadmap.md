# nand2doom performance roadmap

This page owns the performance target and optimization plan for bare-metal
Doom. The current phase is **simulation-only at 25 MHz**, tracked by
[#78](https://github.com/amichai-bd/nand2anything/issues/78). It aims for
**10 timing-faithful simulated FPS; around 8 FPS or close is owner-acceptable**.
The [project architecture](../../project/architecture.md) continues to own the
FPGA destination; this phase does not declare that destination achieved.

IPC (instructions retired per clock), cycles per frame and PMON attribution
support performance decisions. The baseline and cache-study numbers below
retain their original measured or projected scope and provenance. They are
not final integrated performance, current-head fit/timing or board measurements.
The [native performance harness](platform/DV.md#native-performance-harness)
owns the measurement contract; FPS is calculated at 25 MHz unless explicitly
labelled as a deferred clock projection.

## Current delivery and deferred hardware

This phase delivers [direct framebuffer rendering #135](https://github.com/amichai-bd/nand2anything/issues/135)
and [the M-extension improvement #70](https://github.com/amichai-bd/nand2anything/issues/70),
plus only justified selected [compiler/software increments #75](https://github.com/amichai-bd/nand2anything/issues/75).
It does not require every optimization in the planning tables. Preserve both
board contracts and DE10-Lite compatibility at 25 MHz, along with the existing
functional, matching-state and pixel assertions. Upstream engine/data and
owner-authored work retain their authorship.

The final #78 delivery update must record the integrated main SHA, exact
source/configuration, compiler and production firmware identities, matching-state
and pixel correctness, and timing-faithful simulated FPS/PMON with commands and
measurement assumptions. Those final results remain pending; the historical
baseline and trace projections below do not satisfy that acceptance.

[Synthesis/fit and physical qualification #126](https://github.com/amichai-bd/nand2anything/issues/126)
remain separate from simulation delivery. The later
[#349](https://github.com/amichai-bd/nand2anything/issues/349) queue explicitly
requires both-board fits at 25 MHz for its RTL changes; those fits qualify
timing and resources, without physical qualification. FPGA programming,
loading, board transports and physical tests remain outside this phase. Actual
DSP mapping, resource use, timing closure and physical FPS remain separate
acceptance there. Retain prior hardware evidence with its original source/image
identity. [50 MHz work #77](https://github.com/amichai-bd/nand2anything/issues/77)
is deferred and is not a dependency of this 25 MHz simulation milestone or #126.

## Demand-priority measurement

The [#348 comparison](performance-demand-prefetch-348.md) retains both
scheduling screens, matched deterministic gain, production state qualification
and the unmet four-raster goal tracked by
[#349](https://github.com/amichai-bd/nand2anything/issues/349).

## Measured drawer follow-up

The [#368 drawer study](performance-drawers-368.md) selects remainder-first
4x loops and bit-equivalent unsigned column coordinates. Fresh useful-work
accounting subtracts polling time, rather than request-to-flip waits that
include concurrent game work. The selected two-frame screen reaches five then
four rasters, but the second game state differs from baseline. Twenty-frame
production cadence averages 1,911,000 cycles/frame (13.08216 simulated FPS),
with eleven five-raster and nine four-raster frames. #349 remains unmet.
The separately coordinated reviewed-main physical baseline is about 11.903 FPS
in three 120-second windows; no candidate physical FPS is claimed.

## Wall-loop global traffic

The [#370 wall-loop study](performance-wall-loop-370.md) audits pinned
callbacks and preserves every consumer-visible global publication while
keeping the index and three accumulators local. Two native candidates show
3,529 and 10,682 fewer useful clocks in the state-matched first frame; the
second is selected. Its twenty-frame production cadence remains eleven
five-raster plus nine four-raster frames, 13.08216 simulated FPS, with no
observed sustained FPS improvement. The separately verified #369 physical
baseline is about 13.129 submitted FPS, still below 14+. #349 remains unmet.

## Fetch-BTB capacity

The [#364 capacity study](performance-btb-capacity-364.md) screens 256 to
2048 fetch-BTB entries with matched deterministic state and selects 1024:
9,636 fewer busy clocks per frame (0.551%), the smallest size at or above
0.5%, for three more M9Ks per board. Production keeps the five/four raster
cadence; the state-matched first frame drops from 1,793,421 to 1,759,679 busy
clocks, still 79,679 above the four-raster boundary. #349 remains unmet.

## Historical measured baseline

The historical design measured is the six-stage pipelined `n2d_rv32im_core`
(one issue per clock, not-taken branches resolved in execute with two refill clocks,
one load-use or multiply-use bubble, a 32-step restoring divider) with the
16 KiB two-way I- and D-caches with single-cycle hits, 128-bit lines, and an
`-Os` Doom image. Two memory backends were run:

- **fast:** a three-cycle line model, i.e. ideal memory.
- **sdram:** the memory controller driving a cycle-level SDRAM model. These
  measurements used the earlier single-beat controller (one closed-row
  32-clock line read). They do not measure the later burst-8, open-row
  controller or the final #135/#70/compiler integration; this baseline
  cannot establish their miss cost or performance.

Each run goes to the first completed scene, then two gameplay frames. The
tables below were measured with the real-time (production) firmware image.
Both runs pass the pinned first-scene framebuffer CRC `9da80229` and VGA CRC
`516470a8`. The two gameplay-frame VGA CRCs (`d4cec909`, `3212b1fe`) and the
gameplay framebuffer CRCs are identical across the two backends.

Comparisons between designs use the deterministic-time image, the harness
default, whose game time counts retired instructions rather than clock cycles
([software MAS](software/MAS.md#deterministic-time-verification-build)). Every
design then renders the same frames, so cycles per frame compare identical game
states, and the frame CRCs are pinned in the
[harness documentation](platform/DV.md#native-performance-harness).

### IPC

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

Instructions per frame do not depend on the memory backend, so IPC alone
sets the frame rate.

### Where the cycles go

Every clock is assigned to exactly one class by the harness's priority rules
over PMON events. A clock without a retirement is attributed to the stall
that emptied its retirement slot. The rules are defined in the [harness
documentation](platform/DV.md#native-performance-harness). The classification
covers 99.85% (fast) and 99.90% (sdram) of gameplay cycles.

| Share of gameplay cycles | fast | sdram |
| --- | --- | --- |
| Instruction retires | 64.9% | 44.4% |
| **D-cache miss stalls** | 11.4% | **37.9%** |
| Execute starved by fetch (branch/jump refill, I-cache misses) | 15.0% | 11.8% |
| Divide | 4.7% | 3.2% |
| Load-use bubbles | 3.6% | 2.5% |
| Multiply-use bubbles | 0.2% | 0.1% |
| Uncached wait, data admission, serialization, halted | 0% | 0% |
| Unattributed | 0.15% | 0.10% |

### Memory behavior (gameplay, per frame, sdram)

| Measure | Value |
| --- | --- |
| I-cache hit ratio | 99.89% (2,883 misses per frame) |
| I-cache lookups | 2.55 M per frame, 16% more than instructions (fetch runs ahead and is discarded on redirects) |
| D-cache hit ratio | 94.32% overall; loads 94.48%, stores 93.88% |
| D-cache accesses | 554 k loads, 206 k stores per frame |
| D-cache misses / dirty writebacks | 43.2 k / 14.1 k per frame (0.33 writebacks per miss) |
| Line read latency, request accepted to response | 32 clocks (fast model: 5) |
| Average D-miss stall | 43 clocks (fast model: 9) |
| Average I-miss stall | 32 clocks, fetch starvation less two refill clocks per taken branch |
| Framebuffer stores | 16,000 per frame, uncached, no wait |
| Divider | 158 k busy clocks per frame, about 4,900 divides of 32 clocks |
| Taken branches and jumps | 246 k per frame, 11% of instructions, two refill clocks each |
| Load-use and multiply-use bubbles | 121 k and 7 k per frame |
| Downstream memory backpressure | 17.7 k clocks per frame |

## Target

The current target is 10 timing-faithful simulated FPS at 25 MHz, with around
8 FPS or close owner-acceptable. At the historical baseline's measured
2.2 M instructions per gameplay frame, the planning arithmetic is:

| System clock | Cycles per frame | Required IPC |
| --- | --- | --- |
| 25 MHz | 2.5 M | 0.88 |
| 50 MHz | 5.0 M | 0.44 |

The 50 MHz row is retained deferred arithmetic, not an enabled clock or
acceptance path. The historical SDRAM figure, with the earlier single-beat
controller, is 0.44 IPC: a 2.0x gap to 10 FPS at 25 MHz. Instruction-count
reductions lower the required IPC in proportion. Final performance must be
measured on the selected integrated production image rather than inferred
from this arithmetic.

## Ranked bottlenecks

Ranked by share of the historical single-beat SDRAM gameplay cycles:

1. **D-cache miss stalls: 38%.** About 43 k misses per frame each wait about
   43 clocks, a 32-clock closed-row line read plus writebacks.
2. **Fetch starvation: 12%.** Dominated by the two refill clocks after each of
   246 k taken branches and jumps; I-cache misses are a small part.
3. **Divide: 3.2%.** The divider is a 32-step restoring unit.
4. **Load-use bubbles: 2.5%.**
5. **Multiply-use bubbles: 0.1%.**

Uncached framebuffer stores, MMIO, data admission and SYSTEM serialization
cost no measurable cycles.

## Planning levers and historical projections

The estimates below are derived from the measured event counts. They are
historical projections for planning, not final integration measurements.
Only selected, justified changes enter the current phase; affected performance
is measured with the harness on the final review inputs.

| Lever | What changes | Expected effect (sdram gameplay) |
| --- | --- | --- |
| SDRAM burst and open row (implemented, not yet measured with this core) | Burst-of-8 line transfers and per-bank open rows; line read 13 clocks to a closed bank, 11 on a row hit and 15 on a row miss, including the arbiter clock (11, 10 and 12 since the datasheet spacing below) | The [cache study](#cache-study) projects 3.87 M cycles per frame for the current caches, IPC 0.57 |
| M-extension unit | Two-stage multiply; early-out divider | Divide cycles fall from 3.2% toward a few tenths of a percent, about 0.15 M cycles per frame |
| Static branch prediction (implemented) | Backward-taken/forward-not-taken plus an early JAL redirect | Removes part of the 0.49 M refill clocks per frame |
| Return-address stack and BTB (implemented; the buffer is replaced by the fetch-stage BTB below) | Eight-entry stack predicting `JALR x0, 0(ra)` returns; 16-entry branch target buffer for forward branches and other JALRs | After static prediction, two-clock redirects were 53% forward taken branches, 20% returns and 23% other JALRs; a trace model projects 64% of them removed |
| Fetch-stage BTB (implemented, [#334](https://github.com/amichai-bd/nand2anything/issues/334); 1024 entries since [#364](performance-btb-capacity-364.md)) | 256-entry direct-mapped [fetch BTB](core/MAS.md#fetch-branch-target-buffer) with two-bit counters in one M9K replaces the 16-entry Q101H buffer: a correct prediction costs no refill clock; static and stack prediction remain the fallback | Measured on production, sdram, full geometry, 2 gameplay frames: still 2.10 M cycles per frame (5 rasters, 11.9 FPS); gameplay IPC 0.736 to 0.789. `ifetch_wait` falls from 10.2% to 3.2% of cycles: predict bubbles from 243.7 k to 7.8 k and mispredict refill from 136.7 k to 79.3 k per two frames. Swap wait rises from 251 k to 361 k cycles per frame, so about 110 k cycles of work per frame are gone. The 4-raster boundary (1.68 M) now needs about 0.06 M fewer cycles |
| SDRAM command spacing at datasheet minimums (implemented, [#335](https://github.com/amichai-bd/nand2anything/issues/335)) | tRCD and tRP at one 40 ns clock (IS42S16320D-7: 15 ns each) instead of two; precharge-all to refresh at one. Read line service 11/9/13 to 10/9/11 clocks (closed/hit/miss), write 10/8/12 to 9/8/10 | Measured on deterministic, sdram, full geometry, 2 gameplay frames (same instruction stream both sides): still 2.10 M cycles per frame; `dmiss_wait` 472.8 k to 444.6 k clocks (-5.9%), line read 10.92 to 10.46 clocks, swap wait 254 k to 270 k cycles per frame (about 15 k cycles of work per frame gone, 0.7%). Production agrees frame for frame: the second gameplay frame runs the same three tics on both sides with `dmiss_wait` 231.7 k to 217.5 k and swap wait 359 k to 373 k; the two-frame production mean is not comparable because the faster scene leaves five tics pending, so the head's first gameplay frame runs seven tics instead of two (identical pixels). Not adopted from nand2linux #253: in-burst precharge and early response (closed-row items; n2d keeps rows open), early refresh (refresh holds 2.5 k of 444.6 k D-miss clocks) and a grant in the response clock (at most one clock per master wait ending at a response, about 0.1%) |
| Dirty-victim write buffer ([#347](https://github.com/amichai-bd/nand2anything/issues/347)) | One displaced dirty line refills first, then drains below demand; full-slot and same-line hazards wait, and maintained halt drains before invalidation ([memory MAS](memory/MAS.md#dirty-victim-write-buffer)) | SDRAM, full geometry, 2 gameplay frames, 25 MHz: deterministic keeps identical frame/VGA CRCs and tics 6/8, still 2.10 M cycles/frame, IPC 0.8094 to 0.8197; `dmiss_writeback` 28,519 to 4,633 clocks/frame (1.358% to 0.221% of all cycles), swap wait 269,612 to 293,498, about 23,886 fewer cycles/frame excluding swap wait (1.30%). Production remains 5 rasters/11.9 FPS; writeback share 1.444% to 0.212%, but scene catch-up changes tics 8/11 to 9/12, so its two-frame mean is not equal-work evidence. Four rasters with margin remains #349's target, with #348 next if needed. |
| Cache geometry and prefetch | D-cache 32 or 64 KiB four-way and next-line prefetch into a two-line buffer; see the [cache study](#cache-study) | With the burst controller and direct framebuffer rendering, about 3.0 M cycles per frame (8.3 to 8.4 FPS) |
| Direct framebuffer rendering | Doom draws straight into the uncached framebuffer instead of two SDRAM screen buffers | Removes 43% of D misses (the screen buffers' own 41% share plus the conflict misses they cause) and the two copy loops (216 k instructions); with the burst controller 3.87 M to 3.19 M cycles per frame |
| Instruction prefetch | Next-line I-cache prefetch while the data side is idle | I-cache misses are a small share of fetch starvation; small gain |
| Register-resident drawers (implemented, [#163](https://github.com/amichai-bd/nand2anything/issues/163)) | `R_DrawColumn`/`R_DrawSpan` keep source and colormap pointers in locals and unroll 4x; [bit-identical pixels](software/MAS.md#register-resident-drawers) | Measured on production, sdram, full geometry, 2 gameplay frames: 2.94 M to 2.52 M cycles per frame (7 to 6 rasters, 8.50 to 9.92 FPS), gameplay IPC 0.735 to 0.746, load-use 5.6% to 3.2% of cycles (the fast backend: 2.73 M to 2.52 M, 9.16 to 9.92 FPS); swap wait falls from 331 k to 81 k cycles per frame, so the next raster boundary (5 rasters, 2.10 M) needs about 0.34 M fewer cycles |
| Status-bar-only persistence and lazy visplanes (implemented, [#164](https://github.com/amichai-bd/nand2anything/issues/164)) | A full-width level view copies only the status-bar rows of the displayed bank; visplanes mark only the `top[]` columns they gain; [bit-identical pixels](software/MAS.md#status-bar-only-persistence) | Measured on production, sdram, full geometry, 2 gameplay frames: still 2.52 M cycles per frame (6 rasters, 9.92 FPS), but the swap wait rises from 81 k to 149 k cycles per frame, so about 68 k cycles of real work per frame are gone (fixed-time ISS: about 51 k fewer instructions per status-bar frame). The 5-raster boundary now needs about 0.27 M fewer cycles |
| Compiler profile (implemented, [#75](https://github.com/amichai-bd/nand2anything/issues/75)) | Production and deterministic build the engine `-O2` with engine-only LTO; render verification stays `-Os` ([software MAS](software/MAS.md#engine-compiler-experiments)) | Measured on production, sdram, full geometry, 2 gameplay frames: 2.52 M to 2.10 M cycles per frame (6 to 5 rasters, 9.92 to 11.9 FPS); gameplay instructions 1.86 M to 1.55 M per frame (-17%), I-cache misses 2.9 k to 1.9 k per frame, gameplay IPC 0.739 to 0.736, swap wait 149 k to 251 k cycles per frame; image 378 KB to 400 KB. A fixed-time ISS screen ranked `-O2` (-5% instructions) and `-O3` (-6%) alone well below `-O2`+LTO (-15%); every profile drew identical frames |
| 50 MHz system clock | Doubles clocks per second | At the measured 0.44 IPC, about 10 FPS; with the SDRAM lever about 12 FPS |

The historical projections identify memory stalls, direct rendering, divide
and instruction count as useful levers. They do not select all cache/prefetch
options or justify raising the clock. The current delivery is #135/#70 plus
only measured, justified selected compiler/software increments at 25 MHz;
50 MHz remains deferred.

## Cache study

This is the retained historical trace/cache projection, not final production
RTL performance or current-head resource qualification. "Current" within the
study refers to its captured baseline configuration. The original trace,
image variant and costing method below define its scope.

A trace-driven study ranks D-side and I-side cache options before any of
them is built. It replays the access stream of three gameplay frames through
the [shared offline cache model](../../tools/cache-model/SPEC.md) and costs
each option with measured SDRAM latencies. All figures are projections, not
RTL measurements; a chosen option is re-measured with the harness once
implemented.

### Method

- **Stream:** the fast backend's `--stream` capture of the real-time
  (production) image, the image the tables above were measured with, from
  the first-scene marker through three gameplay frames: every retired load and store
  (address, byte mask, PC, retired-instruction count), every I-cache request
  that enters a new 16-byte line, the hardware miss events and line traffic.
  The first gameplay frame warms the caches; the figures are the mean of the
  second and third.
- **Timeline:** before replay, each record's time is its cycle less every
  recorded memory stall: the measured D- and I-miss intervals (miss event to
  refill response) plus the clocks the pipeline loses around each miss
  outside that interval, 2.0 per D miss and 1.0 per I miss (harness cycle
  classes less the intervals, both from the fast run). Where a D-miss and an
  I-miss interval overlap, the clock is charged to one class but counted in
  both intervals; that overlap, about 2.4 k clocks per frame (0.08%), is left
  in the residuals. This gives a stall-free base of 3.00 M cycles
  per frame for 2.211 M instructions. The model adds its own stalls to that
  base, so prefetch timeliness and write-buffer draining follow the real,
  stall-free access spacing.
- **Costing:** two SDRAM profiles. The **single-beat** profile is the
  earlier single-beat, closed-row controller that the measured baseline
  above used. It is calibrated from an sdram `--stream` run recorded with
  that controller: measured line services of 32 clocks per read and 26 per
  write, plus
  2.4 clocks of D-miss and 2.8 of I-miss sequencing and restart (a 32-byte
  line costs 24 read or 16 write clocks more). The **burst** profile is the
  current burst-8, open-row controller, costed from the
  [memory MAS](memory/MAS.md#sdram-controller) latency table rather than
  measured: 13 clocks per read and 11 per write (closed-bank latency plus
  the arbiter clock) and 8 clocks more per extra 16 bytes, with the same
  per-miss sequencing. Its row-hit
  and row-miss latencies are two clocks less and more, which moves the
  current configuration's burst cycles per frame by about 2% and the
  recommended configuration's by about 1%.
- **Model:** blocking caches, one memory transaction at a time, LRU for two
  or three ways and tree PLRU for four, write-back write-allocate unless
  stated. Write-no-allocate sends store misses to a coalescing line write
  buffer that drains in order in idle memory time, never before a write was
  buffered. Next-line prefetch reads the following line after each D miss
  into a FIFO prefetch buffer.
- **Screen buffers:** Doom draws into `I_VideoBuffer` (zone), copies it to
  `DG_ScreenBuffer` (heap) and copies that to the uncached framebuffer. Both
  are located from their pointer variables in the ELF symbol table and the
  pointer values loaded in the stream. "No screen buffer" models direct
  framebuffer rendering: all traffic to both buffers is dropped, and so are
  the two copy loops, which retire 216 k instructions (9.8%) in 0.28 M
  stall-free cycles per frame. Those rows therefore run fewer instructions,
  so they are ranked by cycles per frame, not IPC.

### Model validation

For the current 16 KiB caches, the model's per-frame read misses, write
misses, writebacks and I-cache misses equal the fast run's PMON events 16,
17, 19 and 13 exactly for both measured frames, and are within 0.1% (D) and
1.4% (I) of the single-beat sdram run's. D-cache read and write accesses
(events 15 and 64) are within 0.3%. Costed with each run's own measured
latencies, the current caches project 4.96 M cycles per frame against the
4.97 M measured with the single-beat controller (-0.2%) and 3.39 M against
3.40 M on fast (-0.3%).

The burst profile has no such cycle validation yet. The single-beat
calibration cannot be reproduced on the current RTL, because an sdram run
now uses the burst controller. Such a run would measure the burst line
services, which depend on its row-hit rate, and would validate the burst
column of the table below; the miss counts would not change, since they do
not depend on memory timing.

### Where the D misses are

Current configuration, per gameplay frame: 43.4 k misses (30.7 k read,
12.7 k write) and 14.1 k writebacks.

| Address range | Share of D misses | Share of writebacks |
| --- | ---: | ---: |
| Screen buffers (`I_VideoBuffer` 22.2%, `DG_ScreenBuffer` 18.5%) | **40.7%** | **68.1%** |
| Zone, other than texture drawing (level data and other cached lumps) | 19.8% | 6.6% |
| Static data and BSS | 16.4% | 23.1% |
| WAD read in place by the column drawers (wall and sprite textures) | 7.4% | 0% |
| WAD read in place by the span drawers (flats) | 6.1% | 0% |
| Code and read-only data | 5.1% | 0% |
| Zone composite textures, colormaps, other WAD lumps, HUD patches | 3.6% | 0% |
| Stack and heap | 0.9% | 2.2% |

Each 64,000-byte screen buffer is four times the D-cache, so every one of
its lines misses every frame and most are written back.

### Ranked results

Ranked by projected cycles per frame with the burst/open-row controller;
frames per second are at 25 MHz. M9K counts are the I- plus D-cache estimate
(data and tag RAMs per way; the 16 KiB caches use 34). The DE2-115 has 432
M9K blocks, of which the current design uses 168 and leaves 264 (see the
[FPGA embedded-memory budget](fpga/HAS.md#embedded-memory-budget)), which supplied
the study with planning headroom for these options. Those historical counts and
estimates do not prove final-image fit; current resource qualification belongs
to #126. Write misses for write-no-allocate count every store that misses,
since none allocates. D-miss stall is the share of cycles.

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

### Findings

- **Screen-buffer traffic is the largest single cost.** Direct framebuffer
  rendering removes 43% of D misses (the screen buffers' 41% share plus the
  conflict misses they cause to other data), 70% of writebacks and the copy
  loops:
  3.87 M to 3.19 M cycles per frame (-18%, 6.5 to 7.9 FPS) with no hardware
  change.
- **Capacity and associativity give steady gains** once the screen buffers
  stop thrashing the cache: with direct rendering, 32 KiB four-way reaches
  3.08 M cycles and 64 KiB four-way with prefetch 2.97 M. Associativity alone
  at 16 KiB gains under 1%.
- **Next-line prefetch needs a two-line buffer.** A one-line buffer is
  overwritten before use when two streams interleave (a copy's source and
  destination); the two-line buffer turns 56% of prefetches into hits
  (43% with direct rendering). Prefetching two lines ahead costs more
  channel time than it saves.
- **Write-no-allocate with a write buffer** helps mainly by not allocating
  the screen-buffer copy destinations (3.56 M alone). After direct
  framebuffer rendering it saves about 2% and is the most complex option;
  two entries capture nearly all of the benefit.
- **32-byte lines do not pay** without critical-word-first: misses fall by a
  third but each line costs 62% more with the burst controller (neutral)
  and 75% more with the single-beat controller (worse).
- **The I-cache is not the bottleneck:** I-miss stall is about 1.2% of
  cycles. Shrinking it to 8 KiB to fund D capacity quadruples I misses and
  loses; doubling it gains 0.7%.
- **The D-side ceiling is near:** in the best combinations D-miss stall is
  6-7% of cycles; the rest of the frame is retirement, branch refill,
  divide and load-use.

### Historical study recommendation

This recommendation ranks modeled options; it does not require their delivery
in the current phase. In order of value for complexity, after the modeled
burst/open-row controller:

1. **Direct framebuffer rendering** (software): 3.87 M to 3.19 M cycles per
   frame, no M9K.
2. **D-cache 32 KiB four-way, tree PLRU** (52 M9K for I+D; low complexity):
   3.08 M cycles (8.1 FPS) with direct rendering. 64 KiB four-way (84 M9K)
   is the same RTL with a wider index; with prefetch it saves about 2% more
   for 32 more blocks.
3. **Next-line D prefetch into a two-line buffer** (medium complexity):
   3.02 M cycles (8.3 FPS) at 32 KiB and 2.97 M (8.4 FPS) at 64 KiB with
   direct rendering.

Write-no-allocate, 32-byte lines and any change to the I-cache are not
recommended. With the copy loops gone a frame retires about 1.995 M
instructions, so 10 frames per second at 25 MHz (2.5 M cycles) needs IPC
0.80; the best combination projects 0.67 to 0.68. The remaining gap is
outside the D-side: branch refill, divide and instruction count.

## Fast feedback and final evidence

Use the smallest independent check that can disprove each change: deterministic
Python/reference-model checks and assertion-enabled Verilator block checks for
affected interfaces before another full Doom run. Record exact heads, inputs,
commands, seeds, warnings and actual compilation/simulation time separately.
Keep full Doom boot/gameplay out of the inner edit loop; diagnose failures and
slow feedback at the block boundary without weakening original assertions.

Commit, push and independently review coherent increments promptly. Run the
required proportionate scoped regression once on the final review commit;
perform a final integration campaign for acceptance the focused checks cannot
prove. Independent exact-head review remains mandatory. A reviewer can audit a
shared run's frozen inputs, raw results and assertions and rerun proportionate
focused checks; independence alone does not require a duplicate full Doom run.

Reuse unaffected rendering, capture or performance evidence only after proving
its relevant source, configuration, tool/compiler and test dependencies unchanged
at the new head. Rerun affected checks and retain original base/candidate
failures. Preserve prior synthesis/physical evidence as historical evidence,
without treating it as qualification of the new head. The firstmate schedules
bounded heavy work with explicit process ownership and cleanup; do not
silently queue retries. The WSL build host has no heavy lock, so heavy jobs
there run in parallel; board-host coordination is unchanged.

## Reproducing historical measurements and projections

These examples describe the retained harness/study workflow; do not launch a
heavy run for a prose-only roadmap reconciliation. Inspect the current harness
contract and selected firmware variant before a final acceptance run. The
single-beat baseline requires its original inputs and cannot be reproduced by
substituting current burst RTL.

```text
env MAKEFLAGS=-j1 python3 tools/build/build.py compile n2d_perf_sdram
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --frames 2 --check-pins
```

The WSL build host has no heavy lock, so the build example acquires none and
the long simulation may run in parallel with other work there; board-host
coordination is unchanged. The example selects deterministic firmware;
`--check-pins` applies only to that variant. Use `--backend fast` for the
ideal-memory figure. To measure real-time production firmware, select
`--variant production` and omit `--check-pins`; the historical tables require
their original inputs, not simply the current production image. `summary.json` gives IPC
first, then the cycle shares and memory measures under `pmon_gameplay` and
`pmon_total`. On a loaded four-core host, each run takes about 20 minutes.

The cache study records a stream of the production image on each backend
(`--variant production --frames 3 --stream`, output to
`workdir/perf/fast-stream` and `workdir/perf/sdram-stream`), then runs the
commands below. The sdram stream behind the published single-beat profile
and its -0.2% validation was recorded with the earlier single-beat
controller. An sdram stream recorded on the current RTL uses the burst
controller instead: `memory_profiles` then calibrates the first profile
from burst-controller latencies, so the single-beat column is not
reproduced.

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

`study.json` holds every configuration's counts, region attribution, stalls
and the validation; `study.md` is the ranked table. The replays take about
25 minutes with two workers.
