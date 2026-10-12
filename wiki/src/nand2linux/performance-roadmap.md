# nand2linux hardware performance roadmap

Measured per-commit IPC and FPS: [interactive n2l performance dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/) (data: [perf-history](perf-history.md)).

This page records owner-selected performance directions for the canonical
nand2linux platform. It is a roadmap, not a claim that the proposed hardware
exists. The [platform HAS](platform/HAS.md), [MAS](platform/MAS.md), and
[DV plan](platform/DV.md) remain the contracts for implemented behavior. Each
implementation needs its own bounded specification, validation, and review.

## Goals and evidence

Improve two outcomes independently:

1. **Runtime:** Linux boot, interactive shell responsiveness, and selected user
   programs, measured with retired instructions, cycles, and attributed stalls.
2. **Loading:** elapsed time from host transfer start through verified image
   admission, including transfer, SDRAM writes, verification, and handoff.
   Measure file-service relay startup separately.

Report simulation, Quartus fit/timing, and physical board results in separate
columns. Record the exact RTL revision, image hashes, clock, UART rate, workload,
counter definitions, and measurement interval. A simulation speedup is not a
board speedup. Owner priority plus a resource estimate can select an
implementation target; measured behavior determines whether it succeeded.

The DE2-115, the only nand2linux board, uses a 25 MHz CPU/MC/cache/peripheral
domain, 100 MHz SDRAM controller/IO and 100 MHz device clock nominally -3 ns
relative to the controller, with 25 MHz pixels; see the
[platform HAS](platform/HAS.md) and [DE2-115 clock table](fpga/DE2-115.md#board-facts). Existing `mcycle` and
`minstret` permit basic IPC measurement. The selected
[N2DMA production profile](../../tools/n2l-console/SPEC.md) is 2 Mbaud-only:
it identifies and transfers at exact 2 Mbaud, scans stored SDRAM and releases the
CPU to a 2 Mbaud Linux DTB. N2L1/PMON 500 kbaud profiles remain
separate recovery inputs. For a 21,769,632-byte source image, the 2 Mbaud
8N1 payload-only wire floor is 108.85 seconds; frame/ACK and scan time add to
it. The qualified board transaction took 139.12 seconds, including a 131.30
second payload write and 3.59 second hardware scan. A 500 kbaud CPU-loader
image of the same byte count took 729.74 seconds for its first verified Load,
and Go separately read the image again. The two measurements use different
SOFs and verification paths, so their ratio is a system comparison, not a
same-hardware baud-only speedup.

The [Linux CPU benchmark](cpu-benchmark.md) provides a sequential software
baseline with hardware-wide cycle/instret intervals and pressure probes. Its
1/5/15-minute budgets include copying and setup; native checks do not establish
physical timing or hardware miss/stall attribution.

## Measurement methodology

Simulation evidence for every runtime item below comes from the
[performance-analysis regression](perf/HAS.md): full-fidelity passive telemetry
(all PMON sources, an exclusive CPI stack, per-structure occupancy, latency and
backpressure, SDRAM command behavior, TLB/walker work) per boot phase, Fast,
Standard and Long-calibration tiers over architectural snapshots, a versioned
`summary.json`, and A/B `compare` and tier `convergence` reports. A proposal
names its expected metric movement; its issue cites the base and candidate
summaries of the same work and the per-phase CPI-group deltas that explain the
result. Board PMON intervals remain the physical counterpart. Every
performance-relevant PR also commits a per-PR record to the
[performance history](../../perf-history/README.md), so the measured trajectory
accumulates with the code. The retroactive
[simulated IPC history](perf-history.md) gives one continuous donut and VIPT
IPC series over every performance-relevant merge since #33.
Owner decisions, their studies (including rejected options) and their
measured outcomes are in the [performance decision log](perf/decisions.md).

## First measurement foundation: CSR performance monitor

The [PMON contract](pmon/HAS.md) specifies four 64-bit programmable counters
alongside fixed cycle/retirement, standard CSR access, software start/stop and
mcountinhibit group stop/read/resume. Its finite catalog distinguishes what is
observable now from the broader candidates below. [PMON DV](pmon/DV.md) separates
simulation checks from physical qualification.

The first event catalog should distinguish:

| Area | Candidate events |
| --- | --- |
| CPU | Instruction fetch unavailable; data-cache hold; MMU, replay, atomic, and multiply/divide stall cycles; retired instructions. |
| Caches | I-cache demand misses, D-cache read/write misses, refill requests, writebacks. |
| Translation | I-TLB and D-TLB misses, page-walk requests and waiting cycles. |
| Queues | I/D transaction-queue full or blocked cycles and requests rejected by downstream backpressure. |
| SDRAM path | Read requests by owner, read service cycles, arbitration wait, write-queue occupancy, refresh interference, and useful burst length. |

Specify whether each event is a one-cycle pulse, a transaction count, or a
cycle occupancy count. Count an event once at a named acceptance point; avoid
double-counting retries. Stall categories can overlap, so software must not
sum them as though they partition all cycles. Verify counter programming,
privilege access, snapshot consistency, wraparound, and event counts with
focused Verilator tests. Compare board counter deltas with a bounded known
workload before using them to choose cache sizes.

## Runtime performance sequence

| Priority | Proposed work | Decision and acceptance evidence |
| --- | --- | --- |
| 1 | Make the CPU/SoC domain run at **25 MHz** as an explicit target. | Update the platform clock specification; close timing in Quartus and validate UART, SDRAM, CLINT, reset/CDC, and Linux behavior on the board. A faster clock alone does not establish higher IPC. |
| 2 | Measure and improve SDRAM arbitration, read latency, and burst efficiency; investigate separate read and write queues. The selected direction is the [100 MHz memory clock domain](platform/MAS.md#100-mhz-controller-side-crossing) with the 32-bit bus ([D6](perf/decisions.md#d6-a-100-mhz-sdram-and-memory-controller-domain-with-a-32-bit-bus-2026-10-07)). | Compare board PMON intervals and same-workload Verilator A/B runs. Preserve ordering, refresh, and write-drain correctness. |
| 3 | Improve hardware multiply **and** divide latency. | Compare operation latency, timing/resource cost, architectural vectors, and representative Linux workload impact. The registered multiply path takes two wait cycles; division/remainder use a registered setup, quotient-width restoring iterations and completed-pair reuse (see platform MAS). M-heavy tests do not represent Linux IPC. |
| 4 | Size or reshape I/D caches and their tags only after board PMON data. | Compare miss rate, IPC, Quartus M9K use, and timing for the same workload. Allocate scarce M9Ks by measured benefit rather than a preset cache multiplier. |

Further candidates, if PMON points to them, include cache associativity and
line size, fetch buffering/prefetch, branch/control stalls, TLB/page-walk
behavior, and writeback policy. These are investigation topics, not selected
implementation targets.

## Loading and host-bandwidth sequence

The [boot tool](../../tools/n2l-boot/SPEC.md) and
[host-bridge contract](hostbridge/HAS.md) own current behavior. Negotiated bulk
The boot-only DMA path writes SDRAM only before CPU release; the host bridge
has no runtime SDRAM write path.
The next loading investigations are:

1. **Account for the remaining wire and host gaps.** Compare frame/ACK latency,
   USB scheduling, credit windows and SDRAM wait cycles on the same image.
   The measured 131.30 second payload write exceeds the 108.85 second raw
   payload-only floor; keep the matched profile and all error checks fixed.
2. **Compression after a verified receiver design.** Compare compressed byte
   count, decompressor area/timing, decompression time, and full-size SDRAM
   verification. The measured gzip-9 kernel size is about 2.57 MB versus a
   21.50 MB raw kernel, but today's loader does not accept compressed images.
3. **File-service relay startup.** The owner reported a 126,632-byte static
   RV32 relay taking roughly 25–30 minutes on the older 115200-baud upload
   path. Measure startup with the current profile and pinned inputs before
   comparing embedding it in the Linux image or compressed relay transfer.

The roadmap focuses on UART rather than adding JTAG or a new USB host link.
Track throughput as useful verified image bytes per second as well as total
wall time; a higher baud rate or DMA bandwidth does not by itself prove faster
verified boot.

## Resource and promotion rules

For each proposed change, record expected benefit, M9K/logic cost, timing
margin, power observations when available, software/protocol compatibility,
and fallback behavior. No hard FPGA resource budget is selected yet. Split
implementation targets into scoped work items when the delivery workflow is
available; keep unselected candidates here as roadmap choices rather than
claims of implemented capability.
