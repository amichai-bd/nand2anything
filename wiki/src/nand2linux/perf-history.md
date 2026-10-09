# n2l performance history (retroactive, frozen suite)

One frozen workload suite was measured at the merge commit of every merged PR
that changed what the n2l SoC executes, from the first DE2-115 Linux boot (#33)
to current `main`. Tracked by
[#407](https://github.com/amichai-bd/nand2anything/issues/407), which supersedes
the first pass of [#401](https://github.com/amichai-bd/nand2anything/issues/401).
Machine-readable rows are in [`perf-history.json`](perf-history.json).

Every row runs the **same** workload binaries and the **same** test harness.
Only the RTL under test differs, so rows compare directly. The per-PR Fast-tier
Linux boot-phase records in [`wiki/perf-history/`](../../perf-history/README.md)
are linked here, not re-run (column "Boot IPC").

This page is generated from `workdir/perf-history/results2.json` and is written
in five-row batches; rows not yet landed are added by later batch PRs.

## Summary

Deltas compare each row with the previous row that has a value.

| Date | Merge | PR | Change | Core IPC (geomean) | Δ | Donut IPC, ideal mem | Donut IPC, cached SoC (warm) | Δ | Donut slice FPS @25 MHz | @12.5 MHz | Store-miss SoC IPC | VIPT IPC | Boot IPC (Fast) |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-10-02 | [`6967763`](https://github.com/amichai-bd/nand2anything/commit/69677639e642ed9057f63f6b751208f147c87777) | [#33](https://github.com/amichai-bd/nand2anything/pull/33) | First DE2-115 Linux boot (baseline) | 0.4674 |  | 0.4616 | 0.4374 |  | 45.09 | 22.54 | 0.3397 | n/a | - |
| 2026-10-03 | [`c21dcf7`](https://github.com/amichai-bd/nand2anything/commit/c21dcf7b133fa59d35c9c4e8d22561cf0b2f6864) | [#60](https://github.com/amichai-bd/nand2anything/pull/60) | Interrupt acceptance from registered state | 0.4674 | +0.0% | 0.4616 | 0.4374 | +0.0% | 45.09 | 22.54 | 0.3397 | n/a | - |
| 2026-10-03 | [`388b84f`](https://github.com/amichai-bd/nand2anything/commit/388b84f7e55ffc1a897f47578fdd2cd2847673bf) | [#61](https://github.com/amichai-bd/nand2anything/pull/61) | I/D caches grow to 16 KB, 4-way VIPT-ready | 0.4674 | +0.0% | 0.4616 | 0.4461 | +2.0% | 45.99 | 22.99 | 0.3397 | n/a | - |
| 2026-10-03 | [`d4c93be`](https://github.com/amichai-bd/nand2anything/commit/d4c93bec0985859b79a48820339881ca5c13a920) | [#62](https://github.com/amichai-bd/nand2anything/pull/62) | I-cache redirected line out of LRU/owner arbitration | 0.4674 | +0.0% | 0.4616 | 0.4461 | +0.0% | 45.99 | 22.99 | 0.3397 | n/a | - |
| 2026-10-03 | [`cdd79c9`](https://github.com/amichai-bd/nand2anything/commit/cdd79c998323785f0645e777ac5e080e73c60be9) | [#63](https://github.com/amichai-bd/nand2anything/pull/63) | Data-side VIPT, Q103 late verdict and replay | 0.4674 | +0.0% | 0.4616 | 0.4461 | +0.0% | 45.99 | 22.99 | 0.3397 | 0.2189 | - |
| 2026-10-04 | [`14b4684`](https://github.com/amichai-bd/nand2anything/commit/14b4684628cfbbb3e46ea3170545297d8a5457fb) | [#127](https://github.com/amichai-bd/nand2anything/pull/127) | D-cache TQ admits from registered Q2 lookup | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.1% | 46.03 | 23.01 | 0.3397 | 0.2189 | - |
| 2026-10-05 | [`2bad742`](https://github.com/amichai-bd/nand2anything/commit/2bad7420df9cb8c41376f7d3f55bae9ad451a22b) | [#133](https://github.com/amichai-bd/nand2anything/pull/133) | Sv32 walker registers each PTE, own port | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.3397 | 0.2169 | - |
| 2026-10-05 | [`fdb0e3a`](https://github.com/amichai-bd/nand2anything/commit/fdb0e3a2ae31ce7a541f47ca07fcb01e5a084655) | [#176](https://github.com/amichai-bd/nand2anything/pull/176) | Four pending store misses, early load forwarding | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.4931 | 0.2175 | - |
| 2026-10-06 | [`e99a6c0`](https://github.com/amichai-bd/nand2anything/commit/e99a6c0482ab9366f0637ea9442d6eca0aaf9a20) | [#161](https://github.com/amichai-bd/nand2anything/pull/161) | SoC at 25 MHz on DE2-115 | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.4931 | 0.2175 | - |
| 2026-10-06 | [`1294fe8`](https://github.com/amichai-bd/nand2anything/commit/1294fe8be79329482a0d13992c1ea315097ff44e) | [#224](https://github.com/amichai-bd/nand2anything/pull/224) | 180-degree SDRAM clock, physical CL2 capture window | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.4931 | 0.2175 | [-](../../perf-history/n2l/records/2026-10-06-pr0224.json) |
| 2026-10-06 | [`003fbf4`](https://github.com/amichai-bd/nand2anything/commit/003fbf4a876e25201860338995451136d43d07db) | [#237](https://github.com/amichai-bd/nand2anything/pull/237) | DE2-115 only (DE10-Lite retired) | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.4931 | 0.2175 | - |
| 2026-10-07 | [`9b72f02`](https://github.com/amichai-bd/nand2anything/commit/9b72f028a71027135c04b8a8576e4374867bbf71) | [#253](https://github.com/amichai-bd/nand2anything/pull/253) | SDRAM controller cleanup: exact tRCD, in-burst precharge | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.5375 | 0.2241 | [0.2649](../../perf-history/n2l/records/2026-10-06-pr0253.json) |
| 2026-10-07 | [`a48c7ea`](https://github.com/amichai-bd/nand2anything/commit/a48c7ea4a82c68dc72de54a1f74fb6a2da1eefcb) | [#261](https://github.com/amichai-bd/nand2anything/pull/261) | CL2 beat 0 at part edge; one CL-1 capture | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.5448 | 0.2257 | - |
| 2026-10-07 | [`0b80f3f`](https://github.com/amichai-bd/nand2anything/commit/0b80f3fdc5bb59d817e75eb81ac310137f9a62d5) | [#262](https://github.com/amichai-bd/nand2anything/pull/262) | I-cache tree-PLRU, 1-cycle fence.i invalidate | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.5448 | 0.2257 | - |
| 2026-10-07 | [`e80b362`](https://github.com/amichai-bd/nand2anything/commit/e80b362206fb4bd35920f8c0cbe6efb32722b91d) | [#266](https://github.com/amichai-bd/nand2anything/pull/266) | Product I-cache 64 KiB 8-way PIPT | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.5448 | 0.2257 | [0.3885](../../perf-history/n2l/records/2026-10-07-pr0266.json) |
| 2026-10-07 | [`45dc5d8`](https://github.com/amichai-bd/nand2anything/commit/45dc5d83387c649985bba9ca8a82457005cddb9c) | [#267](https://github.com/amichai-bd/nand2anything/pull/267) | Speculative I-cache owner credit returned at delivery | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.5436 | 0.2256 | [0.3885](../../perf-history/n2l/records/2026-10-07-pr0267.json) |
| 2026-10-07 | [`a0379b1`](https://github.com/amichai-bd/nand2anything/commit/a0379b1d91bce42540a5f8aa8054a9b2d7df16a7) | [#280](https://github.com/amichai-bd/nand2anything/pull/280) | fence.i cleans D-cache back to back | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.5436 | 0.2256 | [0.3877](../../perf-history/n2l/records/2026-10-07-pr0280.json) |
| 2026-10-07 | [`1ce8014`](https://github.com/amichai-bd/nand2anything/commit/1ce80142bc2f3a85d35d5842f264137bf1e04fed) | [#297](https://github.com/amichai-bd/nand2anything/pull/297) | I-miss D-cache probe removed | 0.4674 | +0.0% | 0.4616 | 0.4465 | +0.0% | 46.03 | 23.01 | 0.5897 | 0.2275 | [0.409](../../perf-history/n2l/records/2026-10-07-pr0297.json) |
| 2026-10-07 | [`87aeda2`](https://github.com/amichai-bd/nand2anything/commit/87aeda233869cb7b05dfc507f9d7c3c57eca0dfe) | [#307](https://github.com/amichai-bd/nand2anything/pull/307) | Back-to-back (II1) D-cache admission | 0.4674 | +0.0% | 0.4616 | 0.4485 | +0.4% | 46.23 | 23.12 | 0.5959 | 0.2298 | [0.4312](../../perf-history/n2l/records/2026-10-07-pr0307.json) |
| 2026-10-07 | [`458c388`](https://github.com/amichai-bd/nand2anything/commit/458c388667b09cbaf26d88f3976f159a3fb498f3) | [#328](https://github.com/amichai-bd/nand2anything/pull/328) | Selective TLB invalidation | 0.4674 | +0.0% | 0.4616 | 0.4485 | +0.0% | 46.23 | 23.12 | 0.5959 | 0.2298 | [0.4338](../../perf-history/n2l/records/2026-10-07-pr0328.json) |

## Core kernels (`n2l_cpu_profile`, ideal memory)

Steady-state IPC per kernel = (instret(n=7) - instret(n=1)) / (cycles(n=7) - cycles(n=1)).
This removes the fixed measurement overhead. The geomean is over these 13 kernels
(the `empty` kernel has no loop body and is left out).

| PR | alu_ind | alu_dep | load0 | load1 | load3 | taken | untaken | direct | indirect | multiply | divide | remain_op | alternating | geomean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#262](https://github.com/amichai-bd/nand2anything/pull/262) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | 0.9 | 0.9 | 0.6364 | 0.7 | 0.7778 | 0.4545 | 0.5556 | 0.5 | 0.5 | 0.5 | 0.1026 | 0.1026 | 0.5455 | 0.4674 |

## Donut

| PR | Ideal cycles | Ideal IPC | Cached SoC cold cycles | Warm cycles | Warm IPC | Warm ms @25 MHz | Slice FPS @25 MHz | Slice FPS @12.5 MHz |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | 522896 | 0.4616 | 556622 | 554480 | 0.4374 | 22.18 | 45.09 | 22.54 |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | 522896 | 0.4616 | 556622 | 554480 | 0.4374 | 22.18 | 45.09 | 22.54 |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | 522896 | 0.4616 | 546097 | 543608 | 0.4461 | 21.74 | 45.99 | 22.99 |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | 522896 | 0.4616 | 546067 | 543608 | 0.4461 | 21.74 | 45.99 | 22.99 |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | 522896 | 0.4616 | 546067 | 543608 | 0.4461 | 21.74 | 45.99 | 22.99 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | 522896 | 0.4616 | 545614 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | 522896 | 0.4616 | 545614 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | 522896 | 0.4616 | 545615 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | 522896 | 0.4616 | 545615 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | 522896 | 0.4616 | 545615 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | 522896 | 0.4616 | 545615 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | 522896 | 0.4616 | 545155 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | 522896 | 0.4616 | 545032 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#262](https://github.com/amichai-bd/nand2anything/pull/262) | 522896 | 0.4616 | 545032 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | 522896 | 0.4616 | 545032 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | 522896 | 0.4616 | 544981 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | 522896 | 0.4616 | 544981 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | 522896 | 0.4616 | 544666 | 543171 | 0.4465 | 21.73 | 46.03 | 23.01 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | 522896 | 0.4616 | 542264 | 540761 | 0.4485 | 21.63 | 46.23 | 23.12 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | 522896 | 0.4616 | 542264 | 540761 | 0.4485 | 21.63 | 46.23 | 23.12 |

A "slice" is the frozen 768-point donut workload used by `n2l_donut_cpu`. It is
not a full 80x30 frame, so slice FPS = clock / slice cycles is not the board's
frame rate. The board's donut FPS is listed under the Fast records below.

## Cached-SoC memory kernels (`n2l_store_miss_soc`)

| PR | cold_zero | mixed_store | forward_load | cold_copy | hot_control | total IPC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | 0.3689 | 0.3448 | 0.1509 | 0.4017 | 0.4396 | 0.3397 |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | 0.3689 | 0.3448 | 0.1509 | 0.4017 | 0.4396 | 0.3397 |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | 0.3689 | 0.3448 | 0.1509 | 0.4017 | 0.4396 | 0.3397 |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | 0.3689 | 0.3448 | 0.1509 | 0.4017 | 0.4396 | 0.3397 |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | 0.3689 | 0.3448 | 0.1509 | 0.4017 | 0.4396 | 0.3397 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | 0.3689 | 0.3448 | 0.1509 | 0.4017 | 0.4396 | 0.3397 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | 0.3689 | 0.3448 | 0.1509 | 0.4017 | 0.4396 | 0.3397 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | 0.6275 | 0.4638 | 0.2703 | 0.5363 | 0.4396 | 0.4931 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | 0.6275 | 0.4638 | 0.2703 | 0.5363 | 0.4396 | 0.4931 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | 0.6275 | 0.4638 | 0.2703 | 0.5363 | 0.4396 | 0.4931 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | 0.6275 | 0.4638 | 0.2703 | 0.5363 | 0.4396 | 0.4931 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | 0.6337 | 0.5861 | 0.3463 | 0.5455 | 0.4598 | 0.5375 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | 0.6352 | 0.5948 | 0.3687 | 0.5478 | 0.4651 | 0.5448 |
| [#262](https://github.com/amichai-bd/nand2anything/pull/262) | 0.6352 | 0.5948 | 0.3687 | 0.5478 | 0.4651 | 0.5448 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | 0.6352 | 0.5948 | 0.3687 | 0.5478 | 0.4651 | 0.5448 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | 0.6384 | 0.6038 | 0.3524 | 0.5478 | 0.4651 | 0.5436 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | 0.6384 | 0.6038 | 0.3524 | 0.5478 | 0.4651 | 0.5436 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | 0.6432 | 0.64 | 0.3774 | 0.6 | 0.625 | 0.5897 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | 0.6432 | 0.64 | 0.3791 | 0.6 | 0.7143 | 0.5959 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | 0.6432 | 0.64 | 0.3791 | 0.6 | 0.7143 | 0.5959 |

## VIPT sections (`n2l_vipt_ipc`)

| PR | Cycles | Retired | IPC |
| --- | ---: | ---: | ---: |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | n/a | n/a | n/a |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | n/a | n/a | n/a |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | n/a | n/a | n/a |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | n/a | n/a | n/a |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | 13191 | 2887 | 0.2189 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | 13191 | 2887 | 0.2189 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | 13312 | 2887 | 0.2169 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | 13272 | 2887 | 0.2175 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | 13272 | 2887 | 0.2175 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | 13272 | 2887 | 0.2175 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | 13272 | 2887 | 0.2175 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | 12883 | 2887 | 0.2241 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | 12793 | 2887 | 0.2257 |
| [#262](https://github.com/amichai-bd/nand2anything/pull/262) | 12793 | 2887 | 0.2257 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | 12793 | 2887 | 0.2257 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | 12795 | 2887 | 0.2256 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | 12795 | 2887 | 0.2256 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | 12692 | 2887 | 0.2275 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | 12561 | 2887 | 0.2298 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | 12561 | 2887 | 0.2298 |

## Linux boot-phase and board numbers (existing records, linked)

| PR | Record | Fast weighted IPC | Board donut FPS |
| --- | --- | ---: | ---: |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | [2026-10-06-pr0224.json](../../perf-history/n2l/records/2026-10-06-pr0224.json) | - | 1.74 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | [2026-10-06-pr0253.json](../../perf-history/n2l/records/2026-10-06-pr0253.json) | 0.2649 | 1.86 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | [2026-10-07-pr0266.json](../../perf-history/n2l/records/2026-10-07-pr0266.json) | 0.3885 | 2.24 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | [2026-10-07-pr0267.json](../../perf-history/n2l/records/2026-10-07-pr0267.json) | 0.3885 | - |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | [2026-10-07-pr0280.json](../../perf-history/n2l/records/2026-10-07-pr0280.json) | 0.3877 | 2.23 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | [2026-10-07-pr0297.json](../../perf-history/n2l/records/2026-10-07-pr0297.json) | 0.409 | 2.25 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | [2026-10-07-pr0307.json](../../perf-history/n2l/records/2026-10-07-pr0307.json) | 0.4312 | 2.325 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | [2026-10-07-pr0328.json](../../perf-history/n2l/records/2026-10-07-pr0328.json) | 0.4338 | 2.33 |

Records made with different calibration snapshots (for example #253 against
#266) differ in the work they measure. Compare them only through each record's
own delta.

## Not measured

- [#33](https://github.com/amichai-bd/nand2anything/pull/33) vipt: no such target/fixture at this commit
- [#60](https://github.com/amichai-bd/nand2anything/pull/60) vipt: no such target/fixture at this commit
- [#61](https://github.com/amichai-bd/nand2anything/pull/61) vipt: no such target/fixture at this commit
- [#62](https://github.com/amichai-bd/nand2anything/pull/62) vipt: no such target/fixture at this commit

## Method

- **Frozen suite, historical core.** For each row, the merge commit is checked
  out as a detached worktree (`worktrees/perf-<sha7>`), and the row records the
  worktree HEAD. A DV-only overlay then copies every DV Python, C, assembly and
  linker file (`src/nand2linux/dv/**`, `src/nand2doom/dv/**`) plus
  `src/nand2linux/sw/demos/cpu_benchmark.c` from the pinned overlay commit
  (`84eed81`, current `main` at the time) over the tree. RTL and the `.sv`/`.v`
  fixtures stay those of the row, so the harness drives each revision's own
  fixture through its public ports. A temporary registry reuses the row's own
  RTL source lists: the `n2l_vipt_ipc` (or another `n2l_halt_fixture`) list for
  the SoC workloads, and the tree's own list for `n2l_cpu_profile` and
  `n2l_donut_cpu`.
- **Workloads.** (a) `n2l_cpu_profile` / `cpu_benchmark.c` kernels on ideal
  memory. (b) The frozen donut baseline renderer on ideal memory
  (`n2l_donut_cpu`). (c) `n2l_donut_soc` (new, overlay-only): the same frozen
  renderer compiled for SDRAM at `0x80000000` and rendered three times on the
  cached SoC over the pin-level SDRAM model, with the frozen digest checked on
  every pass. Pass 0 is cold and pass 2 is reported as warm. (d)
  `n2l_store_miss_soc`: five fixed memory kernels on the cached SoC, using the
  current main harness and its 16 KiB 4-way geometry parameters when the row's
  SoC accepts them. Otherwise the row's default geometry is used, which was the
  same 16 KiB 4-way before #266. (e) `n2l_vipt_ipc`, with retired counts added
  by #401.
- **Clocks.** Simulation is cycle-based. Times and FPS are given at the 25 MHz
  DE2-115 SoC clock (#161 on) and at the 12.5 MHz clock the donut docs use.
- **Toolchains.** riscv64-unknown-elf-gcc 13.2.0 (pinned) builds donut, VIPT
  and store-miss. `cpu_benchmark.c` needs libc headers, so it is built with the
  Buildroot riscv32 musl gcc 13.4.0 (`CPU_BENCH_TOOL_PREFIX`). Every row uses the
  same binary from that compiler. Verilator 5.052, cocotb 2.1.0.
- **Assumptions.** The merge commit, not the PR head, represents each PR.
  Trees are excluded when they only add docs, tests or refactors (init, #4, #22,
  #31, #47, #113, #146, #244, #255, #293). A cell is `n/a` when the row's
  fixture or registry cannot run the current harness; the reason is listed
  above. These rows replace the first-pass rows from #402 to #406. The batches
  are merged by the author under owner authorization, without an independent
  reviewer.

## Reproduce

```text
git worktree add --detach worktrees/overlay-main 84eed81   # pinned harness
# PATH: Verilator 5.052 and riscv64-unknown-elf 13.2.0; CPU_BENCH_TOOL_PREFIX=<riscv32 musl prefix>
python3 src/nand2linux/tools/n2l_perf_suite.py --sha <merge sha> --pr <N>
```
