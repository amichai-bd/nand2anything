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
| Cache geometry | More D-cache associativity or capacity within the M9K budget | Each 10% fewer D misses saves about 0.19 M cycles per frame at the current miss cost |
| Instruction prefetch | Next-line I-cache prefetch while the data side is idle | I-cache misses are a small share of fetch starvation; small gain |
| Compiler flags | Image built with `-O2` or tuned flags instead of `-Os` | Unmeasured. It changes the instruction count and code size, and so I-cache behavior; it must be measured |
| 50 MHz system clock | Doubles clocks per second | At the measured 0.44 IPC, about 10 FPS; with the SDRAM lever about 12 FPS |

SDRAM burst and open-row access attack the largest remaining stall; they are
implemented and are the next measurement. Reaching 10 FPS at 25 MHz needs about 0.88 IPC, which is beyond these
projections, so the planned path combines the memory levers with the 50 MHz
clock or a measured instruction-count reduction.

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
