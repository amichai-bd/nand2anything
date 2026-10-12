# nand2linux performance roadmap and decisions

Owner-selected performance directions, decisions, their expected gains and the
measured outcomes. This is a record, not a contract: the
[platform HAS](../platform/HAS.md), [MAS](../platform/MAS.md) and
[DV](../platform/DV.md) own implemented behaviour, and every implementation
needs its own specification, validation and review. Gains are weighted Linux
boot IPC from the [simulation regression](HAS.md) unless stated; "modeled" is an
offline upper bound, "measured" a committed
[history record](../../../perf-history/README.md) or cited run. Per-commit IPC
and FPS: [dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/)
([data](../perf-history.md)).

## Evidence rules

- Improve **runtime** (boot, shell responsiveness, selected programs: retired
  instructions, cycles, attributed stalls) and **loading** (host transfer start
  through verified admission and handoff; relay startup apart) independently.
- Report simulation, Quartus fit/timing and board results in separate columns
  with RTL revision, image hashes, clock, UART rate, workload, counter
  definitions and interval. Owner priority plus a resource estimate may select
  a target; measured behaviour decides success.
- A proposal names its expected metric movement and cites base and candidate
  summaries of the same work with the explaining per-phase CPI-group deltas.
  Board [PMON](../pmon/HAS.md) intervals are the physical counterpart; the
  [CPU benchmark](../cpu-benchmark.md) is the software baseline.
- Each change records benefit, M9K/logic cost, timing margin, power when
  available, compatibility and fallback. No hard FPGA resource budget exists.
- Add a decision here, with its study page, before the delivering PR merges
  ([agent-flow](../../../../.agents/skills/agent-flow/SKILL.md)): question,
  decision and date, who decided, expected effect, measured outcome, links.

## Directions

| Priority | Direction | Acceptance evidence |
| --- | --- | --- |
| 1 | CPU/SoC domain at 25 MHz (done: [platform HAS](../platform/HAS.md)). | Quartus timing; UART, SDRAM, CLINT, reset/CDC and Linux on the board. A faster clock alone is not higher IPC. |
| 2 | SDRAM arbitration, read latency, burst efficiency, separate read/write queues; selected: the [100 MHz memory domain](../platform/MAS.md#100-mhz-controller-side-crossing) ([D6](#d6-a-100-mhz-sdram-and-memory-controller-domain-with-a-32-bit-bus-2026-10-07)). | Board PMON and same-workload Verilator A/B; ordering, refresh and write drain preserved. |
| 3 | Multiply and divide latency. | Latency, timing/resource cost, architectural vectors, Linux impact (M-heavy tests do not represent Linux IPC). |
| 4 | Size or reshape I/D caches only after board PMON data. | Miss rate, IPC, M9K use and timing on the same workload. |

Investigation topics only: associativity, line size, fetch buffering and
prefetch, branch stalls, TLB/walks, writeback policy. Hardware counters not in
the PMON catalog (per-owner arbitration wait, write-queue occupancy, refresh
interference, useful burst length) remain candidates.

**Loading.** The 2 Mbaud-only [N2DMA profile](../../../tools/n2l-console/SPEC.md)
writes SDRAM only before CPU release ([boot tool](../../../tools/n2l-boot/SPEC.md));
the [host bridge](../hostbridge/HAS.md) has no runtime SDRAM path. For a
21,769,632-byte image the payload-only wire floor is 108.85 s; the qualified
board transaction took 139.12 s (131.30 s payload write, 3.59 s hardware scan).
A 500 kbaud CPU-loader image of the same size took 729.74 s for its first
verified Load (Go reread the image); different SOFs and paths, so not a
baud-only ratio. Next: account for frame/ACK, USB, credit and SDRAM gaps on one
image; compression only after a verified receiver design (gzip-9 kernel about
2.57 MB vs 21.50 MB raw; the loader takes no compressed images); measure relay
startup (126,632-byte static relay took about 25–30 minutes on the older
115200 path). Stay on UART (no JTAG or USB host link); track verified bytes per
second as well as wall time.

## Studies

| Study | Topic | Decisions |
| --- | --- | --- |
| [#235](studies/235.md) | Instruction fetch, prefetch and I-cache capacity | D1, D2 |
| [#304](studies/304.md) | Back-to-back D-cache admission | owner direction on #304 |
| [#306](studies/306.md) | FE_ADMIT, FE_L1 and XLATE_REPLAY split | D4 follow-ups |
| [#308](studies/308.md) | Branch predictor (BTB + RAS) | D3, D4 |
| [#316](studies/316.md) | Translation (TLB reach, flushes, walker) | D5, D7 |
| [#312](studies/312.md) | SDRAM and memory-controller clock domain | D6 |
| [#354](studies/354.md) | Fetch-buffer capacity and registered fetch-ahead | D10 |
| [#371](studies/371.md) | Eight retained vs fixed 8+2 after controller100 / MC25 | D10 |
| [#362](studies/362.md) | Memory controller at 50 MHz (cancelled) | D11 |
| [#392](studies/392.md) | Validation duplication and evidence reuse | D12 |

## D1: fence.i owns I/D coherence; the I-miss D-cache probe is removed (2026-10-06)

- **Question.** Each I-miss probed the D-cache for a dirty copy: 6.6 % of Long
  cycles (`CPI_FE_PROBE`), one hit in 4.89 M probes.
- **Decision (owner).** Fetch sees earlier stores only after `FENCE.I`, which
  drains store fills, cleans every dirty line back to back under write-back
  credit (keep valid; memory-controller backpressure allowed, not
  one-line-at-a-time), then invalidates the I-cache; I-misses read SDRAM.
- **Expected.** About +5–6 % net. **Measured.** [PR #280](https://github.com/amichai-bd/nand2anything/pull/280)
  (clean, probe kept) -0.22 % Fast; [PR #297](https://github.com/amichai-bd/nand2anything/pull/297)
  (probe removed) **+5.51 %** Fast.
- **Links.** [#241](https://github.com/amichai-bd/nand2anything/issues/241),
  [#242](https://github.com/amichai-bd/nand2anything/issues/242), study [#235](studies/235.md) (C4).

## D2: 64 KiB 8-way physically indexed I-cache, tree-PLRU, flop valid bits, LH1 (2026-10-06)

- **Question.** Front end 44 % of boot cycles, mostly `CPI_FE_MEM`; the code
  footprint far exceeded 16 KiB.
- **Decision (owner).** I-cache 64 KiB, 8-way, 16-byte lines, PIPT, tree-PLRU,
  flop valid bits (one-cycle invalidate); I/D geometry decoupled; D-cache keeps
  16 KiB 4-way VIPT; LH1 returns the speculative owner credit at delivery. The
  I-side VIPT goal of #39 is retired (no gain at a fixed 25 MHz clock); stream
  and sectored fetch buffers dropped.
- **Expected.** Modeled +20.4 % plus about +2 % (LH1). **Measured.**
  [PR #266](https://github.com/amichai-bd/nand2anything/pull/266) **+42.1 %**
  Fast (initramfs +77 %); LH1 [PR #267](https://github.com/amichai-bd/nand2anything/pull/267)
  +0.01 %; [PR #255](https://github.com/amichai-bd/nand2anything/pull/255) and
  [PR #262](https://github.com/amichai-bd/nand2anything/pull/262) no change at the old default.
- **Links.** [#235](https://github.com/amichai-bd/nand2anything/issues/235), study [#235](studies/235.md).

## D3: implement a simple branch predictor (2026-10-07)

Every taken transfer costs 2 redirect bubbles (`CPI_REDIRECT_BRANCH` 0.174).
The owner chose a BTB plus RAS gated by an offline model, reusing the
nand2doom #264 design where it fits
([#308](https://github.com/amichai-bd/nand2anything/issues/308), study [#308](studies/308.md)).

## D4: branch predictor v1 is the F+D hybrid with a 64-entry BTB (2026-10-07)

- **Decision (owner, #308 gate 1).** Fetch-stage BTB of 64 entries (parameter;
  32 only if 25 MHz fails, after telling the owner), direct mapped, 14-bit
  partial tag, 1- or 2-bit counters, trained at Q104; decode fallback (RAS for
  returns, `pc + imm` for direct calls/jumps); no static backward-taken rule;
  never cleared on `sfence.vma`/`satp` (optional on `fence.i`); Q102 checks
  direction, target and non-control "taken". #306 option A later rejected
  (D10).
- **Expected.** Modeled **+4.25 %** (BTB32 +3.73 %; +6.52 % with #306 A,
  +7.45 % with early lookup).
- **Measured (PR #311 at `b26a36c`, base `a0ba0fd`).** Fast IPC 0.4312 → 0.4520
  (**+4.82 %**), `CPI_REDIRECT_BRANCH` 0.180 → 0.080; DE2-115 25 MHz at all
  corners, +5.521 ns slow 85C, +4,161 LE vs #307; board donut 2.474 FPS (#307
  2.325), `donut_ipc` ipc_milli 517 (475).
- **Links.** [gate 1](https://github.com/amichai-bd/nand2anything/issues/308#issuecomment-6036348251),
  [PR #311](https://github.com/amichai-bd/nand2anything/pull/311), studies [#308](studies/308.md), [#306](studies/306.md).

## D5: permanent study probes, the TLB/page-walk study, and this decision log (2026-10-07)

Proven root-cause breakdowns become permanent, non-perturbing simulation
counters that sum to their class; the translation study (misses by cause and
privilege, `sfence.vma` forms, walk states, offline TLB sweep,
`CONFIG_STRICT_KERNEL_RWX=n` A/B) is done that way without product RTL before
approval; models live in [`perf_models/`](../../../../src/nand2linux/tools/perf_models/)
and decisions are recorded before merge
([#315](https://github.com/amichai-bd/nand2anything/issues/315),
[#316](https://github.com/amichai-bd/nand2anything/issues/316)).

## D6: a 100 MHz SDRAM and memory-controller domain with a 32-bit bus (2026-10-07)

- **Question.** Memory-bound CPI was 22 % of Fast cycles with SDRAM and MC at
  25 MHz on half the bus.
- **Decision (owner).** Move `n2l_mem_ctrl`, `n2l_sdram_ctrl` and SDRAM I/O to
  100 MHz `clk_mem` (4× core, same PLL), 32-bit bus, -3 ns device clock,
  I/O-element capture; core, caches, TLBs and MMU stay 25 MHz; MC at 50 MHz is
  the fallback.
- **Expected.** #312 prototype: +22.0 % Fast (0.4312 → 0.5260) implementable,
  +23.1 % ideal crossing, +22.4 % Standard on `4bb8734`; standalone Quartus
  closed all corners at Slow 85C +0.097 ns (thin margin).
- **Links.** [#312](https://github.com/amichai-bd/nand2anything/issues/312),
  [study](studies/312.md), [specification](../platform/MAS.md#100-mhz-controller-side-crossing),
  [PR #343](https://github.com/amichai-bd/nand2anything/pull/343).

## D7: megapage kernel and selective TLB invalidation (2026-10-07)

- **Question.** Translation 11 % of Fast cycles: 95 % supervisor, 84 % capacity
  misses on 4 KiB kernel leaves, 13–15 % lost to whole-TLB flushes.
- **Decision (owner).** Approved contingent on #316: `CONFIG_STRICT_KERNEL_RWX=n`
  megapages ([#322](https://github.com/amichai-bd/nand2anything/issues/322),
  modeled +10.6 %) and selective invalidation
  ([#323](https://github.com/amichai-bd/nand2anything/issues/323), +1.4 %).
- **Measured.** rv32 Linux 6.12 `best_map_size()` still maps 4 KiB pages: no
  IPC gain, only `Image` 21.5 → 5.67 MB. The owner rejected kernel patching
  (stock Linux only) and closed #322; #323 stands. Study [#316](studies/316.md).

## D8: selective TLB invalidation design, ASIDLEN = 0 (2026-10-07)

- **Decision (owner and firstmate).** Spec-selective forms with ASIDLEN 0
  (matching the pinned Spike): a `satp` write drops only non-global entries, a
  `satp` read nothing; the request registers one edge after the fence with both
  TLBs masked that cycle ([MAS](../platform/MAS.md#tlb-invalidation)).
- **Expected.** Modeled +1.3 %. **Measured.** Fast +0.60 % vs `a0ba0fd`
  (0.4312 → 0.4338): walks -11 %, translation CPI 0.263 → 0.242, megapage walks
  8025 → 155 ([record](../../../perf-history/n2l/records/2026-10-07-pr0328.json),
  [PR #328](https://github.com/amichai-bd/nand2anything/pull/328)).

## D9: 16-entry I/D TLBs, round-robin (2026-10-07)

Capacity misses dominated after D8. The owner chose 16 fully associative
round-robin entries per TLB (modeled +4.5 %; 32 entries +7.1 %, LRU ≤ +0.7
points, separate decisions). Measured: the record of
[PR #340](https://github.com/amichai-bd/nand2anything/pull/340) (timing and cost
in its GATE 1) ([#329](https://github.com/amichai-bd/nand2anything/issues/329)).

## D10: preserve the two-cycle I-cache lookup; study the fetch buffer (2026-10-07)

- **Decision (owner).** Reject #306 option A (+4.21 % attribution bound): keep
  the two-cycle lookup, geometry and 25 MHz; study buffering first.
- **Study bounds.** Admission is already II1 with a full 128-bit line; paired
  delivery +0.99 % (deferred). 16 retained + 2 ahead: 0.05057 CPI / +2.50 %;
  with a same-page BTB target slot +2.63 %; 8 + 2: +1.99 %; target alone
  +0.23 %. Clean `7b636f1` Fast/16k: IPC 0.4819, FE_ADMIT 0.07533, FE_L1
  0.09655 CPI.
- **Follow-up (2026-10-08).** [Study #371](studies/371.md) on `a75895c`
  (x32/controller100, MC25): baseline 0.559601; retention8 +1.14 %, fixed 8+2
  +2.22 % (ahead covers 0.01874 CPI), little margin over the ~2 % net gate.
- **Authorization (2026-10-08).** Implement fixed 8 retained + 2 registered
  sequential ahead slots in [#374](https://github.com/amichai-bd/nand2anything/issues/374)
  with retention-8 as control; keep two-cycle lookup, 25 MHz, demand priority
  and next-line prefetch; ahead is same-page L1-hit-only with one speculative
  lookup, and a matching demand promotes before Q3 cancellation returns credit;
  no runtime partitions, BTB target storage, wider delivery or software change.
  Matched Fast/Standard, joint full fit and board evidence are required; below
  ~2 % net or a material phase regression returns to the owner.
- **Links.** [#354](https://github.com/amichai-bd/nand2anything/issues/354),
  studies [#354](studies/354.md), [#306](studies/306.md).

## D11: cancel the 50 MHz memory controller (2026-10-10)

With controller and I/O at 100 MHz (#361), the owner declined moving MC and
boot-DMA mux to `CLOCK_50`: #362 and PR #398 closed unmerged (branch
`362-n2l-mc50-integration` kept); MC stays 25 MHz. Measured +2.79 % Fast
(0.5694 → 0.5853, `d323791` vs `7b3bb73`), about +2 % with the round-3 request
register; three RTL rounds failed timing (best Slow 85C setup -1.294 ns at
`964026d`; hold, recovery, removal and DQ positive); `CLOCK_50` skew costs about
3.4 ns of each 10 ns path ([#362](https://github.com/amichai-bd/nand2anything/issues/362),
[PR #398](https://github.com/amichai-bd/nand2anything/pull/398),
[study](studies/362.md), [#465](https://github.com/amichai-bd/nand2anything/issues/465)).

## D12: preserve contracts while reducing repeated validation (2026-10-11)

- **Decision (firstmate, owner-authorized amendment).** Keep Fast11/Standard18;
  consolidate six directed targets into two keepers with transferred timing
  witnesses and hostile mutations; only newly qualified version-3 records may
  advance across verified outside-closure changes (legacy keep strict
  ancestry); build reuse stays same-host, non-hermetic.
- **Measured.** Cold selected invocation 69.758 s → 23.689 s (66.0 %); all
  three behavioural mutations failed; Fast11 passed in 438.801 s, so the
  120/600/900 s goals are retired; a one-window reuse diagnostic passed with
  zero precompile (no tier receipt).
- **Links.** [#392](https://github.com/amichai-bd/nand2anything/issues/392),
  [PR #538](https://github.com/amichai-bd/nand2anything/pull/538), [study](studies/392.md).
