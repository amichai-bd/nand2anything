# nand2doom performance roadmap

This page records the measured performance of bare-metal Doom on the current
nand2doom design. It sets the playable target and ranks the bottlenecks and
the planned levers that close the gap. IPC (instructions retired per clock)
is the headline metric. All numbers are cycle-accurate RTL simulation from
the [native performance harness](platform/DV.md#native-performance-harness).
They are not board measurements. Frames per second are computed at the
25 MHz system clock.

## Measured baseline

The design measured is the six-stage pipelined `n2d_rv32im_core` (one issue
per clock, not-taken branches resolved in execute with two refill clocks,
one load-use or multiply-use bubble, a 32-step restoring divider) with the
16 KiB two-way I- and D-caches with single-cycle hits, 128-bit lines, and an
`-Os` Doom image. Two memory backends were run:

- **fast:** a three-cycle line model, i.e. ideal memory.
- **sdram:** the memory controller driving a cycle-level SDRAM model. These
  measurements used the earlier single-beat controller (one closed-row
  32-clock line read); the current burst-8, open-row controller has not been
  measured with the pipelined core, so the sdram figures below are an upper
  bound on its miss cost, not its result.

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

Playable is defined as **at least 10 frames per second** on the board. At the
measured 2.2 M instructions per gameplay frame, that requires:

| System clock | Cycles per frame | Required IPC |
| --- | --- | --- |
| 25 MHz | 2.5 M | 0.88 |
| 50 MHz | 5.0 M | 0.44 |

The current SDRAM figure is 0.44 IPC, so the gap is 2.0x at 25 MHz; at 50 MHz
the measured IPC meets the requirement. A lever that reduces the instruction
count lowers the required IPC in proportion.

## Ranked bottlenecks

Ranked by share of SDRAM gameplay cycles:

1. **D-cache miss stalls: 38%.** About 43 k misses per frame each wait about
   43 clocks, a 32-clock closed-row line read plus writebacks.
2. **Fetch starvation: 12%.** Dominated by the two refill clocks after each of
   246 k taken branches and jumps; I-cache misses are a small part.
3. **Divide: 3.2%.** The divider is a 32-step restoring unit.
4. **Load-use bubbles: 2.5%.**
5. **Multiply-use bubbles: 0.1%.**

Uncached framebuffer stores, MMIO, data admission and SYSTEM serialization
cost no measurable cycles.

## Planned levers

The estimates below are derived from the measured event counts. They are
projections for planning, not measurements, and each lever is re-measured
with the same harness once implemented.

| Lever | What changes | Expected effect (sdram gameplay) |
| --- | --- | --- |
| SDRAM burst and open row (implemented, not yet measured with this core) | Burst-of-8 line transfers and per-bank open rows; line read about 15 clocks closed-row, about 11 on a row hit | Roughly halves D-miss stalls, saving about 0.9 M cycles per frame: about 4.0 M cycles, IPC about 0.55 |
| M-extension unit | Two-stage multiply; early-out divider | Divide cycles fall from 3.2% toward a few tenths of a percent, about 0.15 M cycles per frame |
| Static branch prediction | Backward-taken/forward-not-taken plus an early JAL redirect | Removes part of the 0.49 M refill clocks per frame |
| Cache geometry and prefetch | D-cache 32 or 64 KiB four-way and next-line prefetch into a two-line buffer; see the [cache study](#cache-study) | With the burst controller and direct framebuffer rendering, IPC about 0.74 to 0.75 |
| Direct framebuffer rendering | Doom draws straight into the uncached framebuffer instead of two SDRAM screen buffers | Removes 41% of D misses and the two copy loops; burst IPC 0.572 to 0.699 |
| Instruction prefetch | Next-line I-cache prefetch while the data side is idle | I-cache misses are a small share of fetch starvation; small gain |
| Compiler flags | Image built with `-O2` or tuned flags instead of `-Os` | Unmeasured. It changes the instruction count and code size, and so I-cache behavior; it must be measured |
| 50 MHz system clock | Doubles clocks per second | At the measured 0.44 IPC, about 10 FPS; with the SDRAM lever about 12 FPS |

SDRAM burst and open-row access attack the largest remaining stall; they are
implemented and are the next measurement. Reaching 10 FPS at 25 MHz needs about 0.88 IPC, which is beyond these
projections, so the planned path combines the memory levers with the 50 MHz
clock or a measured instruction-count reduction.

## Cache study

A trace-driven study ranks D-side and I-side cache options before any of
them is built. It replays the access stream of three gameplay frames through
the [shared offline cache model](../../tools/cache-model/SPEC.md) and costs
each option with measured SDRAM latencies. All figures are projections, not
RTL measurements; a chosen option is re-measured with the harness once
implemented.

### Method

- **Stream:** the fast backend's `--stream` capture from the first-scene
  marker through three gameplay frames: every retired load and store
  (address, byte mask, PC), every I-cache request that enters a new 16-byte
  line, the hardware miss events and line traffic. The first gameplay frame
  warms the caches; the figures are the mean of the second and third.
- **Timeline:** each record's time is its cycle less the measured D- and
  I-miss stall intervals, giving a stall-free base of 3.00 M cycles per frame
  for 2.211 M instructions. The model adds its own stalls to that base, so
  prefetch timeliness and write-buffer draining follow the real access
  spacing. A further 2.0 clocks per D miss and 1.0 per I miss that the
  pipeline loses outside the measured interval (detection and restart) is
  moved from the base into the per-miss cost.
- **Costing:** the current closed-row controller is costed with the sdram
  run's measured line services, 32 clocks per read and 26 per write, plus
  2.4 clocks of D-miss and 2.8 of I-miss sequencing (a 32-byte line costs 24
  read or 16 write clocks more). The burst/open-row controller is costed at
  13 clocks per read and 11 per write (its closed-bank latency plus the
  arbiter clock) and 8 clocks more per extra 16 bytes. Its row-hit and
  row-miss latencies are two clocks less and more; each two clocks of read
  latency moves the current configuration's burst IPC by about 2.5% and the
  recommended one's by about 1%.
- **Model:** blocking caches, one memory transaction at a time, LRU for two
  ways and tree PLRU for four, write-back write-allocate unless stated.
  Write-no-allocate sends store misses to a coalescing line write buffer
  that drains in idle memory time. Next-line prefetch reads the following
  line after each D miss into a FIFO prefetch buffer.
- **Screen buffers:** Doom draws into `I_VideoBuffer` (zone), copies it to
  `DG_ScreenBuffer` (heap) and copies that to the uncached framebuffer. Both
  are located from their pointer variables in the ELF symbol table and the
  pointer values loaded in the stream. "No screen buffer" models direct
  framebuffer rendering by dropping all traffic to both buffers; the figure
  in parentheses also removes the two copy loops, 0.31 M stall-free cycles
  per frame.

### Model validation

For the current configuration, the model's per-frame read misses, write
misses, writebacks and I-cache misses equal the fast run's PMON events 16,
17, 19 and 13 exactly for both measured frames, and are within 0.1% (D) and
1.4% (I) of the sdram run's. D-cache read and write accesses (events 15 and
64) are within 0.3%. Costed with each backend's own measured latencies, the
current configuration projects 4.96 M cycles per frame against the measured
4.97 M on sdram (-0.2%) and 3.39 M against 3.40 M on fast (-0.4%).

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

Ranked by IPC with the burst/open-row controller. M9K counts are the I- plus
D-cache estimate (data and tag RAMs per way; the 16 KiB caches use 34). The
DE2-115 has 432 M9K blocks, of which the current design uses about 166, so
every option fits. Write misses for write-no-allocate count every store that
misses, since none allocates. D-miss stall is the share of cycles.

| Rank | Configuration | IPC, current SDRAM | IPC, burst SDRAM | Cycles/frame, burst | D-miss stall, burst | D misses/frame: read / write / writeback | I+D M9K | Complexity |
| ---: | --- | ---: | ---: | ---: | ---: | --- | ---: | --- |
| 1 | D 64K/4w + prefetch + no-allocate/4 + no screen buffer | 0.627 (0.687) | 0.688 (0.761) | 3.21 M (2.91 M) | 5.2% | 13.5k / 11.8k / 1.2k | 84 | high+software |
| 2 | D 64K/4w + prefetch + no-allocate/4 | 0.562 | 0.685 | 3.23 M | 5.7% | 21.7k / 90.8k / 1.2k | 84 | high |
| 3 | D 64K/4w + prefetch (2-line) + no screen buffer | 0.616 (0.673) | 0.682 (0.753) | 3.24 M (2.94 M) | 6.1% | 12.8k / 2.5k / 3.0k | 84 | medium+software |
| 4 | D 32K/4w + prefetch + no-allocate/4 | 0.544 | 0.675 | 3.28 M | 7.0% | 24.6k / 90.9k / 1.6k | 52 | high |
| 5 | D 32K/4w + prefetch (2-line) + no screen buffer | 0.594 (0.647) | 0.671 (0.740) | 3.30 M (2.99 M) | 7.6% | 15.9k / 2.7k / 3.5k | 52 | medium+software |
| 6 | D 64K/4w, 32 B + no screen buffer | 0.591 (0.644) | 0.669 (0.738) | 3.30 M (3.00 M) | 7.9% | 8.4k / 1.3k / 1.8k | 80 | low+software |
| 7 | D 32K/4w + no screen buffer | 0.577 (0.628) | 0.657 (0.723) | 3.37 M (3.06 M) | 9.6% | 15.9k / 2.7k / 3.5k | 52 | low+software |
| 8 | D prefetch (2-line) + no screen buffer | 0.555 (0.601) | 0.651 (0.716) | 3.40 M (3.09 M) | 10.3% | 21.6k / 3.0k / 4.3k | 34 | medium+software |
| 9 | D no-allocate/4 + no screen buffer | 0.563 (0.611) | 0.648 (0.713) | 3.41 M (3.10 M) | 10.7% | 22.3k / 13.3k / 1.9k | 34 | medium+software |
| 10 | D 64K/4w + prefetch (2-line) | 0.541 | 0.647 | 3.42 M | 10.8% | 20.8k / 11.1k / 11.6k | 84 | medium |
| 11 | no screen-buffer traffic | 0.545 (0.590) | 0.637 (0.699) | 3.47 M (3.16 M) | 12.3% | 21.6k / 3.0k / 4.3k | 34 | software |
| 12 | D 32K/4w + prefetch (2-line) | 0.517 | 0.634 | 3.49 M | 12.6% | 24.6k / 11.8k / 12.7k | 52 | medium |
| 13 | D write-no-allocate, 8-entry write buffer | 0.496 | 0.625 | 3.54 M | 14.0% | 30.4k / 91.9k / 1.9k | 34 | medium |
| 14 | D write-no-allocate, 4-entry write buffer | 0.491 | 0.625 | 3.54 M | 14.0% | 30.4k / 91.9k / 1.9k | 34 | medium |
| 15 | D write-no-allocate, 2-entry write buffer | 0.488 | 0.624 | 3.54 M | 14.0% | 30.4k / 91.9k / 1.9k | 34 | medium |
| 16 | D 64K/4w, 32 B lines | 0.496 | 0.614 | 3.60 M | 15.5% | 12.4k / 6.1k / 6.6k | 80 | low |
| 17 | D next-line prefetch, 2-line buffer | 0.480 | 0.613 | 3.61 M | 15.5% | 30.7k / 12.7k / 14.1k | 34 | medium |
| 18 | D 64K/2w | 0.494 | 0.606 | 3.65 M | 16.6% | 19.9k / 11.2k / 11.7k | 84 | low |
| 19 | D 64K/4w | 0.491 | 0.604 | 3.66 M | 16.9% | 20.8k / 11.1k / 11.6k | 84 | low |
| 20 | D 32K/4w | 0.472 | 0.591 | 3.74 M | 18.7% | 24.6k / 11.8k / 12.7k | 52 | low |
| 21 | D next-line prefetch, 1-line buffer | 0.447 | 0.589 | 3.75 M | 18.8% | 30.7k / 12.7k / 14.1k | 34 | medium |
| 22 | D 32K/2w | 0.469 | 0.588 | 3.76 M | 19.0% | 25.5k / 11.8k / 12.7k | 50 | low |
| 23 | I32K/2w, D16K/2w | 0.451 | 0.576 | 3.84 M | 21.4% | 30.7k / 12.7k / 14.1k | 50 | low |
| 24 | D 16K/4w | 0.450 | 0.575 | 3.85 M | 20.9% | 29.8k / 12.5k / 13.8k | 36 | low |
| 25 | current: I16K/2w, D16K/2w, 16 B lines | 0.446 | 0.572 | 3.87 M | 21.3% | 30.7k / 12.7k / 14.1k | 34 | none |
| 26 | I+D 32 B lines | 0.428 | 0.569 | 3.89 M | 21.7% | 20.8k / 7.8k / 9.2k | 34 | low |
| 27 | D 32 B lines | 0.429 | 0.569 | 3.89 M | 21.7% | 20.8k / 7.8k / 9.2k | 34 | low |
| 28 | D next-line prefetch x2, 2-line buffer | 0.399 | 0.569 | 3.89 M | 21.5% | 30.7k / 12.7k / 14.1k | 34 | medium |
| 29 | split I8K/2w, D32K/4w | 0.442 | 0.568 | 3.89 M | 18.0% | 24.6k / 11.8k / 12.7k | 44 | low |
| 30 | split I8K/2w, D24K/3w | 0.433 | 0.562 | 3.94 M | 19.0% | 27.1k / 12.0k / 13.2k | 35 | low |

### Findings

- **Screen-buffer traffic is the largest single cost.** Removing it cuts D
  misses by 43% and writebacks by 70%; with the copy loops gone it lifts
  burst IPC from 0.572 to 0.699 (+22%) with no hardware change.
- **Capacity and associativity give steady gains** once the screen buffers
  stop thrashing the cache: with no screen buffer, 32 KiB four-way reaches
  0.723 and 64 KiB four-way with prefetch 0.753. Associativity alone at
  16 KiB gains under 1%.
- **Next-line prefetch needs a two-line buffer.** A one-line buffer is
  overwritten before use when two streams interleave (a copy's source and
  destination); the two-line buffer turns about 56% of prefetches into hits.
  Prefetching two lines ahead costs more channel time than it saves.
- **Write-no-allocate with a write buffer** helps mainly by not allocating
  the screen-buffer copy destinations (0.625 alone). After direct
  framebuffer rendering it adds about 0.01 IPC and is the most complex
  option; two entries already capture nearly all of the benefit.
- **32-byte lines do not pay** without critical-word-first: misses fall by a
  third but each line costs 62% more with the burst controller (neutral
  IPC) and 75% more with the closed-row controller (worse).
- **The I-cache is not the bottleneck:** I-miss stall is about 1.2% of
  cycles. Shrinking it to 8 KiB to fund D capacity quadruples I misses and
  loses; doubling it gains 0.7%.
- **The D-side ceiling is near:** in the best combinations D-miss stall is
  5-6% of cycles; the rest of the frame is retirement, branch refill, divide
  and load-use.

### Recommendation

In order of value for complexity, after the burst/open-row controller:

1. **Direct framebuffer rendering** (software): +22% burst IPC, no M9K.
2. **D-cache 32 KiB four-way, tree PLRU** (52 M9K for I+D; low complexity):
   0.723 with direct rendering. 64 KiB four-way (84 M9K) is the same RTL
   with a wider index; with prefetch it adds about 2% over 32 KiB for 32
   more blocks.
3. **Next-line D prefetch into a two-line buffer** (medium complexity):
   0.740 at 32 KiB and 0.753 at 64 KiB with direct rendering.

Write-no-allocate, 32-byte lines and any change to the I-cache are not
recommended. The combined projection, about 0.75 IPC (about 2.94 M cycles
or 8.5 frames per second at 25 MHz), still falls short of the 0.88 IPC
target, so the remaining gap is outside the D-side: branch refill, divide
and instruction count.

## Reproducing

```text
flock /tmp/n2l-heavy.lock env MAKEFLAGS=-j1 \
  python3 tools/build/build.py compile n2d_perf_sdram
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --frames 2 --check-pins
```

The build runs under the shared heavy lock; the long simulation does not need
it. Use `--backend fast` for the ideal-memory figure and `--variant production`
to reproduce the real-time tables above. `summary.json` gives IPC
first, then the cycle shares and memory measures under `pmon_gameplay` and
`pmon_total`. On a loaded four-core host, each run takes about 20 minutes.

The cache study records a stream of the production image on each backend
(`--variant production --frames 3 --stream`, output to
`workdir/perf/fast-stream` and `workdir/perf/sdram-stream`), then:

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
