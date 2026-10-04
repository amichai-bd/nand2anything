# nand2doom performance roadmap

This page records the measured performance of bare-metal Doom on the current
nand2doom design. It sets the playable target and ranks the bottlenecks and
the planned levers that close the gap. IPC (instructions retired per clock)
is the headline metric. All numbers are cycle-accurate RTL simulation from
the [native performance harness](platform/DV.md#native-performance-harness).
They are not board measurements. Frames per second are computed at the
25 MHz system clock.

## Measured baseline

The design measured is the non-pipelined state-machine `n2d_rv32im_core`
(fetch, execute and, for loads and stores, a data-response step for every
instruction) with the 16 KiB two-way I- and D-caches with single-cycle hits,
128-bit lines, and an `-Os` Doom image. Two memory backends were run:

- **fast:** a three-cycle line model, i.e. ideal memory.
- **sdram:** the product memory controller driving a cycle-level SDRAM model.
  This is the timing-faithful number.

Each run goes to the first completed scene, then two gameplay frames. The
tables below were measured with the real-time (production) firmware image.
Both runs pass the pinned first-scene framebuffer CRC `9da80229` and VGA CRC
`516470a8`.

Comparisons between designs use the deterministic-time image, the harness
default, whose game time counts retired instructions rather than clock cycles
([software MAS](software/MAS.md#deterministic-time-verification-build)). Every
design then renders the same frames, so cycles per frame compare identical game
states, and the frame CRCs are pinned in the
[harness documentation](platform/DV.md#native-performance-harness). On the
design measured here that image gives:

| Gameplay, deterministic-time image | fast | sdram |
| --- | --- | --- |
| IPC | 0.277 | 0.233 |
| Clock cycles per frame | 7.87 M | 9.36 M |
| First scene, cycles | 125.1 M | 160.3 M |

### IPC

| IPC | fast | sdram |
| --- | --- | --- |
| Whole run (resume to the end of the second gameplay frame) | 0.279 | 0.229 |
| First scene | 0.279 | 0.229 |
| Gameplay, mean of two frames | **0.277** | **0.232** |
| Gameplay frame 1 / frame 2 | 0.277 / 0.277 | 0.232 / 0.232 |

| Gameplay frame | fast | sdram |
| --- | --- | --- |
| Instructions per frame | 2.198 M | 2.198 M |
| Clock cycles per frame | 7.94 M | 9.48 M |
| Frames per second at 25 MHz | 3.15 | 2.64 |

Instructions per frame do not depend on the memory backend, so IPC alone
sets the frame rate.

### Where the cycles go

Every clock is assigned to exactly one class by the harness's priority rules
over PMON events and core request/response handshakes. The rules are defined
in the [harness documentation](platform/DV.md#native-performance-harness).
The classification covers 99.95% of cycles; the remaining ~0.05% is
unattributed.

| Share of gameplay cycles | fast | sdram |
| --- | --- | --- |
| Instruction retires | 27.7% | 23.2% |
| Instruction fetch issue (request accepted, core waiting) | 27.7% | 23.2% |
| Instruction fetch response (decode step before execute) | 27.7% | 23.2% |
| Load/store issue (data request accepted) | 9.8% | 8.2% |
| **D-cache miss stalls** | 4.9% | **19.6%** |
| Divide | 2.0% | 1.7% |
| I-cache miss stalls | 0.2% | 1.0% |
| Uncached (framebuffer/MMIO) wait, data admission, halted | 0% | 0% |
| Unattributed | 0.06% | 0.05% |

On this core every instruction spends one clock each on fetch issue, fetch
response and retire. Every load and store adds a further issue clock. That
state-machine overhead is 65% of cycles on ideal memory and 55% on SDRAM.

### Memory behavior (gameplay, per frame, sdram)

| Measure | Value |
| --- | --- |
| I-cache hit ratio | 99.88% (2,709 misses per frame) |
| D-cache hit ratio | 94.33% overall; loads 94.50%, stores 93.87% |
| D-cache accesses | 554 k loads, 206 k stores per frame |
| D-cache misses / dirty writebacks | 43.1 k / 14.1 k per frame (0.33 writebacks per miss) |
| Line read latency, request accepted to response | 32 clocks (fast model: 5) |
| Average D-miss stall | 43 clocks (fast model: 9) |
| Average I-miss stall | 34 clocks (fast model: 7) |
| Framebuffer stores | 16,000 per frame, uncached, no wait |
| Divider | 158 k busy clocks per frame, about 4,900 divides of 32 clocks |
| Taken branches and jumps | 246 k per frame, 11% of instructions |
| Downstream memory backpressure | 12.4 k clocks per frame |

Over the whole run, which includes level loading, the D-cache hit ratio is
92.6% and D-miss stalls are 23.0% of SDRAM cycles.

## Target

Playable is defined as **at least 10 frames per second** on the board. At the
measured 2.2 M instructions per gameplay frame, that requires:

| System clock | Cycles per frame | Required IPC |
| --- | --- | --- |
| 25 MHz | 2.5 M | 0.88 |
| 50 MHz | 5.0 M | 0.44 |

The current SDRAM figure is 0.23 IPC, so the gap is 3.8x at 25 MHz or 1.9x at
50 MHz. A lever that reduces the instruction count lowers the required IPC in
proportion.

## Ranked bottlenecks

Ranked by share of SDRAM gameplay cycles:

1. **Non-pipelined execution: 55% of cycles.** Fetch issue, fetch response
   and load/store issue clocks exist only because the core runs one
   instruction at a time.
2. **D-cache miss stalls: 20%.** About 43 k misses per frame each wait about
   43 clocks, a 32-clock closed-row line read plus writebacks.
3. **Taken control transfers: 11% of instructions.** These cost nothing extra
   today, but each becomes a redirect bubble in a pipeline.
4. **Divide: 1.7%.** The divider is a 32-step restoring unit.
5. **I-cache miss stalls: 1.0%.**

Uncached framebuffer stores, MMIO and data admission cost no measurable
cycles.

## Planned levers

The estimates below are derived from the measured event counts. They are
projections for planning, not measurements, and each lever is re-measured
with the same harness once implemented.

| Lever | What changes | Expected effect (sdram gameplay) |
| --- | --- | --- |
| Six-stage pipeline | One instruction can issue per clock; branches resolve in execute with two bubbles; one load-use bubble | Removes most of the 55% overhead. With about 0.5 M branch bubbles and about 0.2 M load-use bubbles, a frame needs about 5.0 M cycles: IPC about 0.44, about 5 FPS at 25 MHz |
| M-extension unit | Two-stage multiply; early-out divider | Divide cycles fall from 1.7% toward a few tenths of a percent. In the pipeline it also limits multiply-use stalls |
| SDRAM burst and open row | Burst-of-8 line transfers and per-bank open rows; line read about 15 clocks closed-row, about 11 on a row hit | Roughly halves D-miss stalls, saving about 0.9 M cycles per frame. This matters more once the pipeline has removed the overhead |
| Instruction prefetch | Next-line I-cache prefetch while the data side is idle | I-miss stalls are 1%, so the gain is small and bounded |
| Cache geometry | More D-cache associativity or capacity within the M9K budget | Each 10% fewer D misses saves about 0.19 M cycles per frame at the current miss cost |
| Compiler flags | Image built with `-O2` or tuned flags instead of `-Os` | Unmeasured. It changes the instruction count and code size, and so I-cache behavior; it must be measured |
| 50 MHz system clock | Doubles clocks per second | Halves the required IPC to 0.44. The pipeline plus SDRAM projection (about 4.1 M cycles per frame) would give about 12 FPS |

The pipeline is the dominant lever and comes first. SDRAM burst and open-row
access then attack the largest remaining stall. Reaching 10 FPS at 25 MHz
needs about 0.88 IPC, which is beyond these projections. The planned path
therefore combines the pipeline and memory levers with the 50 MHz clock, or
with a measured instruction-count reduction.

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
