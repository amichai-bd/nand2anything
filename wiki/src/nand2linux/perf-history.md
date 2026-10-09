# n2l simulated performance history (retroactive)

Simulated IPC of the n2l core and cached SoC at the merge commit of every
merged PR that changed what the SoC executes, from the first DE2-115 Linux
boot (#33) onward. Backfilled by [#401](https://github.com/amichai-bd/nand2anything/issues/401).
Machine-readable rows: [`perf-history.json`](perf-history.json).

This page complements the per-PR Fast-tier records in
[`wiki/perf-history/n2l/records/`](../../perf-history/README.md), which exist
from #224 onward and measure Linux boot-phase snapshots. The two workloads here
are small, run on every revision back to #33, and take under a minute per
commit, so they give one continuous series. They are microbenchmarks, not boot
or board numbers; board donut FPS lives in the Fast records' `board` sections.

## History

Delta columns compare against the previous row.

| Date | Merge | PR | Change | Donut cycles | Donut IPC | Slice ms @12.5 MHz | Slice FPS @12.5 MHz | Slice FPS @25 MHz | Donut IPC (tree renderer) | VIPT cycles | VIPT IPC | Δ donut IPC | Δ VIPT IPC |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-10-02 | [`6967763`](https://github.com/amichai-bd/nand2anything/commit/69677639e642ed9057f63f6b751208f147c87777) | [#33](https://github.com/amichai-bd/nand2anything/pull/33) | First DE2-115 Linux boot (baseline) | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | n/a | n/a |  |  |
| 2026-10-03 | [`c21dcf7`](https://github.com/amichai-bd/nand2anything/commit/c21dcf7b133fa59d35c9c4e8d22561cf0b2f6864) | [#60](https://github.com/amichai-bd/nand2anything/pull/60) | Interrupt acceptance from registered state | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | n/a | n/a | +0.0% |  |
| 2026-10-03 | [`388b84f`](https://github.com/amichai-bd/nand2anything/commit/388b84f7e55ffc1a897f47578fdd2cd2847673bf) | [#61](https://github.com/amichai-bd/nand2anything/pull/61) | I/D caches grow to 16 KB, 4-way VIPT-ready | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | n/a | n/a | +0.0% |  |
| 2026-10-03 | [`d4c93be`](https://github.com/amichai-bd/nand2anything/commit/d4c93bec0985859b79a48820339881ca5c13a920) | [#62](https://github.com/amichai-bd/nand2anything/pull/62) | I-cache redirected line out of LRU/owner arbitration | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | n/a | n/a | +0.0% |  |
| 2026-10-03 | [`cdd79c9`](https://github.com/amichai-bd/nand2anything/commit/cdd79c998323785f0645e777ac5e080e73c60be9) | [#63](https://github.com/amichai-bd/nand2anything/pull/63) | Data-side VIPT, Q103 late verdict and replay | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 13191 | 0.2189 | +0.0% |  |
| 2026-10-04 | [`14b4684`](https://github.com/amichai-bd/nand2anything/commit/14b4684628cfbbb3e46ea3170545297d8a5457fb) | [#127](https://github.com/amichai-bd/nand2anything/pull/127) | D-cache TQ admits from registered Q2 lookup | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 13191 | 0.2189 | +0.0% | +0.0% |
| 2026-10-05 | [`2bad742`](https://github.com/amichai-bd/nand2anything/commit/2bad7420df9cb8c41376f7d3f55bae9ad451a22b) | [#133](https://github.com/amichai-bd/nand2anything/pull/133) | Sv32 walker registers each PTE, own port | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 13312 | 0.2169 | +0.0% | -0.9% |
| 2026-10-05 | [`fdb0e3a`](https://github.com/amichai-bd/nand2anything/commit/fdb0e3a2ae31ce7a541f47ca07fcb01e5a084655) | [#176](https://github.com/amichai-bd/nand2anything/pull/176) | Four pending store misses, early load forwarding | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 13272 | 0.2175 | +0.0% | +0.3% |
| 2026-10-06 | [`e99a6c0`](https://github.com/amichai-bd/nand2anything/commit/e99a6c0482ab9366f0637ea9442d6eca0aaf9a20) | [#161](https://github.com/amichai-bd/nand2anything/pull/161) | SoC at 25 MHz on DE2-115 | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 13272 | 0.2175 | +0.0% | +0.0% |
| 2026-10-06 | [`1294fe8`](https://github.com/amichai-bd/nand2anything/commit/1294fe8be79329482a0d13992c1ea315097ff44e) | [#224](https://github.com/amichai-bd/nand2anything/pull/224) | 180-degree SDRAM clock, physical CL2 capture window | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 13272 | 0.2175 | +0.0% | +0.0% |
| 2026-10-06 | [`003fbf4`](https://github.com/amichai-bd/nand2anything/commit/003fbf4a876e25201860338995451136d43d07db) | [#237](https://github.com/amichai-bd/nand2anything/pull/237) | DE2-115 only (DE10-Lite retired) | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 13272 | 0.2175 | +0.0% | +0.0% |
| 2026-10-07 | [`9b72f02`](https://github.com/amichai-bd/nand2anything/commit/9b72f028a71027135c04b8a8576e4374867bbf71) | [#253](https://github.com/amichai-bd/nand2anything/pull/253) | SDRAM controller cleanup: exact tRCD, in-burst precharge | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12883 | 0.2241 | +0.0% | +3.0% |
| 2026-10-07 | [`a48c7ea`](https://github.com/amichai-bd/nand2anything/commit/a48c7ea4a82c68dc72de54a1f74fb6a2da1eefcb) | [#261](https://github.com/amichai-bd/nand2anything/pull/261) | CL2 beat 0 at part edge; one CL-1 capture | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12793 | 0.2257 | +0.0% | +0.7% |
| 2026-10-07 | [`0b80f3f`](https://github.com/amichai-bd/nand2anything/commit/0b80f3fdc5bb59d817e75eb81ac310137f9a62d5) | [#262](https://github.com/amichai-bd/nand2anything/pull/262) | I-cache tree-PLRU, 1-cycle fence.i invalidate | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12793 | 0.2257 | +0.0% | +0.0% |
| 2026-10-07 | [`e80b362`](https://github.com/amichai-bd/nand2anything/commit/e80b362206fb4bd35920f8c0cbe6efb32722b91d) | [#266](https://github.com/amichai-bd/nand2anything/pull/266) | Product I-cache 64 KiB 8-way PIPT | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12793 | 0.2257 | +0.0% | +0.0% |
| 2026-10-07 | [`45dc5d8`](https://github.com/amichai-bd/nand2anything/commit/45dc5d83387c649985bba9ca8a82457005cddb9c) | [#267](https://github.com/amichai-bd/nand2anything/pull/267) | Speculative I-cache owner credit returned at delivery | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12795 | 0.2256 | +0.0% | -0.0% |
| 2026-10-07 | [`a0379b1`](https://github.com/amichai-bd/nand2anything/commit/a0379b1d91bce42540a5f8aa8054a9b2d7df16a7) | [#280](https://github.com/amichai-bd/nand2anything/pull/280) | fence.i cleans D-cache back to back | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12795 | 0.2256 | +0.0% | +0.0% |
| 2026-10-07 | [`1ce8014`](https://github.com/amichai-bd/nand2anything/commit/1ce80142bc2f3a85d35d5842f264137bf1e04fed) | [#297](https://github.com/amichai-bd/nand2anything/pull/297) | I-miss D-cache probe removed | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12692 | 0.2275 | +0.0% | +0.8% |
| 2026-10-07 | [`87aeda2`](https://github.com/amichai-bd/nand2anything/commit/87aeda233869cb7b05dfc507f9d7c3c57eca0dfe) | [#307](https://github.com/amichai-bd/nand2anything/pull/307) | Back-to-back (II1) D-cache admission | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12561 | 0.2298 | +0.0% | +1.0% |
| 2026-10-07 | [`458c388`](https://github.com/amichai-bd/nand2anything/commit/458c388667b09cbaf26d88f3976f159a3fb498f3) | [#328](https://github.com/amichai-bd/nand2anything/pull/328) | Selective TLB invalidation | 522896 | 0.4616 | 41.83 | 23.91 | 47.81 | 0.4837 | 12561 | 0.2298 | +0.0% | +0.0% |
| 2026-10-07 | [`35ac0ef`](https://github.com/amichai-bd/nand2anything/commit/35ac0ef6a7202daa0503000169ab8d1c7aa9606d) | [#311](https://github.com/amichai-bd/nand2anything/pull/311) | F+D branch predictor (BTB64 + RAS8) | 457567 | 0.5275 | 36.61 | 27.32 | 54.64 | 0.6094 | 11587 | 0.2492 | +14.3% | +8.4% |
| 2026-10-07 | [`7b636f1`](https://github.com/amichai-bd/nand2anything/commit/7b636f1f01a9509e10964341e4c5cc8f3f68ab54) | [#340](https://github.com/amichai-bd/nand2anything/pull/340) | I/D TLBs 8 -> 16 entries | 457567 | 0.5275 | 36.61 | 27.32 | 54.64 | 0.6094 | 11061 | 0.2610 | +0.0% | +4.7% |
| 2026-10-08 | [`549e48a`](https://github.com/amichai-bd/nand2anything/commit/549e48a76b68ab4e793ee8a7e84ea80d79500228) | [#360](https://github.com/amichai-bd/nand2anything/pull/360) | x32 SDRAM, four-beat lines | 457567 | 0.5275 | 36.61 | 27.32 | 54.64 | 0.6094 | 10682 | 0.2703 | +0.0% | +3.6% |
| 2026-10-08 | [`2c4606d`](https://github.com/amichai-bd/nand2anything/commit/2c4606dc2d3ccc39e4ea9bb130193d1dbd09783d) | [#367](https://github.com/amichai-bd/nand2anything/pull/367) | SDRAM ctrl and IO at 100 MHz, MC at 25 MHz | 457567 | 0.5275 | 36.61 | 27.32 | 54.64 | 0.6094 | 10682 | 0.2703 | +0.0% | +0.0% |
| 2026-10-09 | [`d7bdc37`](https://github.com/amichai-bd/nand2anything/commit/d7bdc37be5afcc88679d8f77fd1ddf9e0788a0e6) | [#384](https://github.com/amichai-bd/nand2anything/pull/384) | Eight fetch lines, two sequential ahead slots | 457567 | 0.5275 | 36.61 | 27.32 | 54.64 | 0.6094 | 10601 | 0.2723 | +0.0% | +0.7% |

## Method

- **Donut** (`n2l_donut_cpu`): the real n2l core on ideal (deterministic,
  uncached) memory runs a 768-point slice of the donut renderer. "Donut" columns
  use the frozen `baseline` program, identical in every revision, so they compare
  revisions directly; IPC = retired / cycles from the fixture counters. The
  "tree renderer" column is the `current` program of that revision, whose
  source changed over time. "Slice" is one 768-point donut workload, the unit
  the donut docs time: slice ms = cycles / clock, slice FPS = clock / cycles,
  given at the 12.5 MHz clock the donut docs use and at the 25 MHz DE2-115 SoC
  clock (since #161). It is a simulated, ideal-memory figure, not the board's
  full-frame donut FPS (board FPS is in the Fast records' `board` sections).
  Donut cycles are flat from #33 to #328 and drop at #311 (branch predictor):
  the ideal-memory fixture has no caches, TLB walks or SDRAM, so only core
  pipeline changes move it. Each row's log confirms the worktree was checked out
  at that row's SHA.
- **VIPT** (`n2l_vipt_ipc`): one fixed program on the cached SoC over the
  pin-level SDRAM model (cache hits, CSR/mul behind memory ops, AMOs, lr/sc,
  MMIO stores, Sv32 hits, a D-TLB-thrashing loop, trapped misaligned loads).
  Cycles run from load to the stop instruction and include cold misses. The test
  already collects every retirement; #401 adds `total_retired` and per-section
  retired counts to `vipt-ipc.json`. Older revisions get the same change as a
  DV-only overlay applied by the driver; no historical RTL is changed. The
  program is byte-identical in every measured revision and retires the same
  instruction count each time (2,887, verified in all 21 VIPT rows). The target first exists at #63; earlier rows are
  donut-only.
- **Selection**: merged PRs touching `src/nand2linux/rtl/` with a behavior
  change. Excluded as non-performance: init, #4, #22, #31, #47, #113, #146,
  #244, #255 (no behavior change by its own claim), #293 (package moves).
- Host: shared 8 vCPU box, Verilator 5.052, cocotb 2.1, riscv64-unknown-elf-gcc
  13.2.0. Simulation is cycle-deterministic, so the host does not affect the numbers.

## Assumptions

- Each row is measured at the squash-merge commit on `main`, not the PR head.
- Cross-revision comparison uses the frozen donut baseline program and the
  unchanged VIPT program; the tree-renderer column is informational.
- Rows were measured in one pass on 2026-10-09/10 and merged in five batches
  (#402 to #406) without an independent reviewer, as authorized by the owner.
- Earlier batches labelled the slice time at 25 MHz only; batch 5 adds the
  12.5 MHz figures and slice FPS to every row.

## Reproduce

```text
python3 src/nand2linux/tools/n2l_perf_backfill.py measure --sha <merge sha> --pr <N> --out workdir/perf-history
python3 src/nand2linux/tools/n2l_perf_backfill.py summarize workdir/perf-history/results.json
```

`measure` checks the commit out in `worktrees/perf-<sha7>`, applies the overlay
when needed, runs both targets, appends the row to `results.json` and removes
the worktree.
