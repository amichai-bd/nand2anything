# n2l performance history (retroactive, frozen suite)

One frozen workload suite was measured at the merge commit of every merged PR
that changed what the n2l SoC executes, from the first DE2-115 Linux boot (#33)
through #384 (the 25 rows below). Tracked by
[#407](https://github.com/amichai-bd/nand2anything/issues/407), which supersedes
the first pass of [#401](https://github.com/amichai-bd/nand2anything/issues/401).
Machine-readable rows are in [`perf-history.json`](perf-history.json).

Every row runs the **same** workload binaries and the **same** test harness.
Only the RTL under test differs, so rows compare directly. The per-PR Fast-tier
Linux boot-phase records in [`wiki/perf-history/`](../../perf-history/README.md)
are linked here, not re-run (column "Boot IPC").

Tables between `gen:` markers are generated from `perf-history.json`; an
[interactive dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/)
(GitHub Pages, `docs/n2l-perf/`) is generated from the same file. Its
Performance (IPC) tab plots the workloads; its FPGA (DE2-115) tab
(`#fpga`) plots the per-row fits in [FPGA (DE2-115)](#fpga-de2-115).

## Summary

Deltas compare each row with the previous row that has a value.

<!-- gen:SUMMARY -->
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
| 2026-10-07 | [`35ac0ef`](https://github.com/amichai-bd/nand2anything/commit/35ac0ef6a7202daa0503000169ab8d1c7aa9606d) | [#311](https://github.com/amichai-bd/nand2anything/pull/311) | F+D branch predictor (BTB64 + RAS8) | 0.6247 | +33.7% | 0.5275 | 0.5118 | +14.1% | 52.76 | 26.38 | 0.7278 | 0.2492 | [0.4562](../../perf-history/n2l/records/2026-10-07-pr0311.json) |
| 2026-10-07 | [`7b636f1`](https://github.com/amichai-bd/nand2anything/commit/7b636f1f01a9509e10964341e4c5cc8f3f68ab54) | [#340](https://github.com/amichai-bd/nand2anything/pull/340) | I/D TLBs 8 -> 16 entries | 0.6247 | +0.0% | 0.5275 | 0.5118 | +0.0% | 52.76 | 26.38 | 0.7278 | 0.261 | [0.4819](../../perf-history/n2l/records/2026-10-07-pr0340.json) |
| 2026-10-08 | [`549e48a`](https://github.com/amichai-bd/nand2anything/commit/549e48a76b68ab4e793ee8a7e84ea80d79500228) | [#360](https://github.com/amichai-bd/nand2anything/pull/360) | x32 SDRAM, four-beat lines | 0.6247 | +0.0% | 0.5275 | 0.5118 | +0.0% | 52.76 | 26.38 | 0.7824 | 0.2703 | [0.5253](../../perf-history/n2l/records/2026-10-07-pr0360.json) |
| 2026-10-08 | [`2c4606d`](https://github.com/amichai-bd/nand2anything/commit/2c4606dc2d3ccc39e4ea9bb130193d1dbd09783d) | [#367](https://github.com/amichai-bd/nand2anything/pull/367) | SDRAM ctrl and IO at 100 MHz, MC at 25 MHz | 0.6247 | +0.0% | 0.5275 | 0.5118 | +0.0% | 52.76 | 26.38 | 0.7824 | 0.2703 | [0.5596](../../perf-history/n2l/records/2026-10-08-pr0367.json) |
| 2026-10-09 | [`d7bdc37`](https://github.com/amichai-bd/nand2anything/commit/d7bdc37be5afcc88679d8f77fd1ddf9e0788a0e6) | [#384](https://github.com/amichai-bd/nand2anything/pull/384) | Eight fetch lines, two sequential ahead slots | 0.6247 | +0.0% | 0.5275 | 0.5173 | +1.1% | 53.33 | 26.66 | 0.7824 | 0.2723 | [0.5694](../../perf-history/n2l/records/2026-10-08-pr0384.json) |
<!-- /gen:SUMMARY -->

## Core kernels (`n2l_cpu_profile`, ideal memory)

Steady-state IPC per kernel = (instret(n=7) - instret(n=1)) / (cycles(n=7) - cycles(n=1)).
This removes the fixed measurement overhead. The geomean is over these 13 kernels
(the `empty` kernel has no loop body and is left out).

<!-- gen:KERNELS -->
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
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | 1.0093 | 0.973 | 0.7368 | 0.8077 | 0.913 | 0.9677 | 0.9091 | 0.9231 | 0.8889 | 0.6154 | 0.1067 | 0.1067 | 0.8182 | 0.6247 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | 1.0093 | 0.973 | 0.7368 | 0.8077 | 0.913 | 0.9677 | 0.9091 | 0.9231 | 0.8889 | 0.6154 | 0.1067 | 0.1067 | 0.8182 | 0.6247 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | 1.0093 | 0.973 | 0.7368 | 0.8077 | 0.913 | 0.9677 | 0.9091 | 0.9231 | 0.8889 | 0.6154 | 0.1067 | 0.1067 | 0.8182 | 0.6247 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | 1.0093 | 0.973 | 0.7368 | 0.8077 | 0.913 | 0.9677 | 0.9091 | 0.9231 | 0.8889 | 0.6154 | 0.1067 | 0.1067 | 0.8182 | 0.6247 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | 1.0093 | 0.973 | 0.7368 | 0.8077 | 0.913 | 0.9677 | 0.9091 | 0.9231 | 0.8889 | 0.6154 | 0.1067 | 0.1067 | 0.8182 | 0.6247 |
<!-- /gen:KERNELS -->

## Donut

<!-- gen:DONUT -->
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
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | 457567 | 0.5275 | 475385 | 473850 | 0.5118 | 18.95 | 52.76 | 26.38 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | 457567 | 0.5275 | 475385 | 473850 | 0.5118 | 18.95 | 52.76 | 26.38 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | 457567 | 0.5275 | 474944 | 473850 | 0.5118 | 18.95 | 52.76 | 26.38 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | 457567 | 0.5275 | 474944 | 473850 | 0.5118 | 18.95 | 52.76 | 26.38 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | 457567 | 0.5275 | 469897 | 468784 | 0.5173 | 18.75 | 53.33 | 26.66 |
<!-- /gen:DONUT -->

A "slice" is the frozen 768-point donut workload used by `n2l_donut_cpu`. It is
not a full 80x30 frame, so slice FPS = clock / slice cycles is not the board's
frame rate. The board's donut FPS is listed under the Fast records below.

## Cached-SoC memory kernels (`n2l_store_miss_soc`)

<!-- gen:STOREMISS -->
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
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | 0.9343 | 0.6838 | 0.3791 | 0.7442 | 0.9524 | 0.7278 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | 0.9343 | 0.6838 | 0.3791 | 0.7442 | 0.9524 | 0.7278 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | 0.9481 | 0.7767 | 0.5298 | 0.7442 | 0.9524 | 0.7824 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | 0.9481 | 0.7767 | 0.5298 | 0.7442 | 0.9524 | 0.7824 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | 0.9481 | 0.7767 | 0.5298 | 0.7442 | 0.9524 | 0.7824 |
<!-- /gen:STOREMISS -->

## VIPT sections (`n2l_vipt_ipc`)

<!-- gen:VIPT -->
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
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | 11587 | 2887 | 0.2492 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | 11061 | 2887 | 0.261 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | 10682 | 2887 | 0.2703 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | 10682 | 2887 | 0.2703 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | 10601 | 2887 | 0.2723 |
<!-- /gen:VIPT -->

## Linux boot-phase and board numbers (existing records, linked)

<!-- gen:FAST -->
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
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | [2026-10-07-pr0311.json](../../perf-history/n2l/records/2026-10-07-pr0311.json) | 0.4562 | 2.481 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | [2026-10-07-pr0340.json](../../perf-history/n2l/records/2026-10-07-pr0340.json) | 0.4819 | 2.506 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | [2026-10-07-pr0360.json](../../perf-history/n2l/records/2026-10-07-pr0360.json) | 0.5253 | 2.539 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | [2026-10-08-pr0367.json](../../perf-history/n2l/records/2026-10-08-pr0367.json) | 0.5596 | 2.551 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | [2026-10-08-pr0384.json](../../perf-history/n2l/records/2026-10-08-pr0384.json) | 0.5694 | 2.624 |
<!-- /gen:FAST -->

Records made with different calibration snapshots (for example #253 against
#266) differ in the work they measure. Compare them only through each record's
own delta.

### Qualified PLRU follow-up (2026-10-10)

The [fresh-image baseline (#475 record)](../../perf-history/n2l/records/2026-10-10-pr0475.json)
and [PLRU rewrite (#469 record)](../../perf-history/n2l/records/2026-10-10-pr0469.json)
form a matched Fast Q/H comparison: weighted IPC is **0.530371942263511 on
both sides**, a **0% change** (rounded to 0.5304 in the records). All 11
windows passed, and all 11 paired raw counter files were byte-identical.
The [independent review](https://github.com/amichai-bd/nand2anything/pull/469#issuecomment-6099160565)
records the exact unrounded result and the native-fit evidence below.

This establishes a new matched-image baseline. The historical **0.5694**
Boot IPC for #384 used different image/calibration inputs and is not a
direct before/after comparison with this result. The frozen workload suite
was **not rerun** for #475 or #469; neither PR adds a row to the generated
frozen-suite tables or dashboard.

The existing native Quartus evidence, byte-bound to the unchanged fitted
product/staging sources, removes **Warning 10027** with no new warning.
Logic elements increase **67,507 to 67,613 (+106)**; system restricted Fmax
changes **27.43 to 26.80 MHz**, still above the **25 MHz** target. All 87
reported timing checks remain nonnegative. This reuses the reviewed native
fit evidence; it does not claim a new fit invocation or a physical FPGA run.

## FPGA (DE2-115)

Each row's merge commit fitted fresh on the DE2-115 (EP4CE115F29C7) with that
commit's own flow, QSF, SDC and seed, all with Quartus Prime Lite 25.1std.0
Build 1129 ([#428](https://github.com/amichai-bd/nand2anything/issues/428)).
These are not the per-PR record `quartus` sections, which their authors measured
at PR heads. Slack is the worst over all clocks at each corner; a negative
value fails timing. "Unconstrained" sums the setup column of Quartus's
Unconstrained Paths Summary. Fmax is Quartus's unrestricted per-clock Fmax
over same-clock register paths only: it ignores multicycle and cross-clock
exceptions, so the 25 MHz system clock can show a lower Fmax while its slack
is positive, and an almost empty domain such as `clk_50` reports a very high
value. Slack is the sign-off figure.

<!-- gen:FPGA -->
| PR | Fitted | LE | Registers | M9K | Memory bits | Mult 9-bit | PLLs | Setup Slow 85C | Slow 0C | Fast 0C | Hold (min) | Errors / warnings / critical | Unconstrained | Compile |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | [`6967763`](https://github.com/amichai-bd/nand2anything/commit/69677639e642ed9057f63f6b751208f147c87777) | 45,920 (40.1%) | 18,671 (16.3%) | 113 (26.2%) | 844,544 (21.2%) | 8 (1.5%) | 1 (25%) | 4.443 | 9.327 | 14.128 | 0.099 | 0 / 176 / 0 | 0 | 37 min |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | [`c21dcf7`](https://github.com/amichai-bd/nand2anything/commit/c21dcf7b133fa59d35c9c4e8d22561cf0b2f6864) | 46,681 (40.8%) | 18,533 (16.2%) | 113 (26.2%) | 844,544 (21.2%) | 8 (1.5%) | 1 (25%) | 8.647 | 9.545 | 14.080 | 0.092 | 0 / 175 / 0 | 0 | 31 min |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | [`388b84f`](https://github.com/amichai-bd/nand2anything/commit/388b84f7e55ffc1a897f47578fdd2cd2847673bf) | 46,263 (40.4%) | 18,517 (16.2%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 7.664 | 8.565 | 13.520 | 0.114 | 0 / 175 / 0 | 0 | 32 min |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | [`d4c93be`](https://github.com/amichai-bd/nand2anything/commit/d4c93bec0985859b79a48820339881ca5c13a920) | 44,792 (39.1%) | 18,547 (16.2%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 8.957 | 9.747 | 14.330 | 0.102 | 0 / 175 / 0 | 0 | 27 min |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | [`cdd79c9`](https://github.com/amichai-bd/nand2anything/commit/cdd79c998323785f0645e777ac5e080e73c60be9) | 45,214 (39.5%) | 18,715 (16.3%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 9.255 | 10.100 | 14.496 | 0.141 | 0 / 173 / 0 | 0 | 26 min |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | [`14b4684`](https://github.com/amichai-bd/nand2anything/commit/14b4684628cfbbb3e46ea3170545297d8a5457fb) | 45,314 (39.6%) | 18,713 (16.3%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 7.290 | 8.256 | 13.327 | 0.107 | 0 / 175 / 0 | 0 | 23 min |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | [`2bad742`](https://github.com/amichai-bd/nand2anything/commit/2bad7420df9cb8c41376f7d3f55bae9ad451a22b) | 45,139 (39.4%) | 18,744 (16.4%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 7.136 | 8.229 | 13.286 | 0.120 | 0 / 176 / 0 | 0 | 24 min |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | [`fdb0e3a`](https://github.com/amichai-bd/nand2anything/commit/fdb0e3a2ae31ce7a541f47ca07fcb01e5a084655) | 49,151 (42.9%) | 20,216 (17.7%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 7.349 | 8.331 | 13.355 | 0.104 | 0 / 181 / 0 | 0 | 25 min |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | [`e99a6c0`](https://github.com/amichai-bd/nand2anything/commit/e99a6c0482ab9366f0637ea9442d6eca0aaf9a20) | 49,502 (43.2%) | 20,230 (17.7%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 4.811 | 7.808 | 13.816 | 0.147 | 0 / 181 / 0 | 0 | 28 min |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | [`1294fe8`](https://github.com/amichai-bd/nand2anything/commit/1294fe8be79329482a0d13992c1ea315097ff44e) | 49,650 (43.4%) | 20,299 (17.7%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 4.579 | 7.637 | 9.800 | 0.157 | 0 / 181 / 0 | 0 | 32 min |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | [`003fbf4`](https://github.com/amichai-bd/nand2anything/commit/003fbf4a876e25201860338995451136d43d07db) | 49,650 (43.4%) | 20,299 (17.7%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 4.579 | 7.637 | 9.800 | 0.157 | 0 / 181 / 0 | 0 | 33 min |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | [`9b72f02`](https://github.com/amichai-bd/nand2anything/commit/9b72f028a71027135c04b8a8576e4374867bbf71) | 49,593 (43.3%) | 20,301 (17.7%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 4.320 | 7.147 | 9.004 | 0.126 | 0 / 181 / 0 | 0 | 33 min |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | [`a48c7ea`](https://github.com/amichai-bd/nand2anything/commit/a48c7ea4a82c68dc72de54a1f74fb6a2da1eefcb) | 49,593 (43.3%) | 20,301 (17.7%) | 135 (31.2%) | 1,074,688 (27%) | 8 (1.5%) | 1 (25%) | 4.320 | 7.147 | 9.004 | 0.126 | 0 / 181 / 0 | 0 | 32 min |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | [`e80b362`](https://github.com/amichai-bd/nand2anything/commit/e80b362206fb4bd35920f8c0cbe6efb32722b91d) | 57,278 (50%) | 24,478 (21.4%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 4.490 | 7.403 | 9.597 | 0.144 | 0 / 176 / 0 | 0 | 37 min |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | [`45dc5d8`](https://github.com/amichai-bd/nand2anything/commit/45dc5d83387c649985bba9ca8a82457005cddb9c) | 57,293 (50%) | 24,478 (21.4%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 4.652 | 7.255 | 9.102 | 0.114 | 0 / 176 / 0 | 0 | 39 min |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | [`a0379b1`](https://github.com/amichai-bd/nand2anything/commit/a0379b1d91bce42540a5f8aa8054a9b2d7df16a7) | 57,417 (50.2%) | 24,501 (21.4%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 5.816 | 7.276 | 9.124 | 0.102 | 0 / 176 / 0 | 0 | 37 min |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | [`1ce8014`](https://github.com/amichai-bd/nand2anything/commit/1ce80142bc2f3a85d35d5842f264137bf1e04fed) | 56,977 (49.8%) | 24,499 (21.4%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 5.623 | 7.368 | 9.139 | 0.143 | 0 / 176 / 0 | 0 | 32 min |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | [`87aeda2`](https://github.com/amichai-bd/nand2anything/commit/87aeda233869cb7b05dfc507f9d7c3c57eca0dfe) | 57,233 (50%) | 24,575 (21.5%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 4.919 | 7.849 | 9.488 | 0.122 | 0 / 177 / 0 | 0 | 34 min |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | [`458c388`](https://github.com/amichai-bd/nand2anything/commit/458c388667b09cbaf26d88f3976f159a3fb498f3) | 57,413 (50.2%) | 24,614 (21.5%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 4.547 | 5.850 | 8.201 | 0.141 | 0 / 177 / 0 | 0 | 34 min |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | [`35ac0ef`](https://github.com/amichai-bd/nand2anything/commit/35ac0ef6a7202daa0503000169ab8d1c7aa9606d) | 62,111 (54.3%) | 28,077 (24.5%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 5.647 | 7.501 | 9.258 | 0.107 | 0 / 180 / 0 | 0 | 37 min |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | [`7b636f1`](https://github.com/amichai-bd/nand2anything/commit/7b636f1f01a9509e10964341e4c5cc8f3f68ab54) | 63,564 (55.5%) | 28,839 (25.2%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 4.202 | 7.237 | 9.075 | 0.131 | 0 / 180 / 0 | 0 | 38 min |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | [`549e48a`](https://github.com/amichai-bd/nand2anything/commit/549e48a76b68ab4e793ee8a7e84ea80d79500228) | 63,717 (55.7%) | 28,833 (25.2%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 4.096 | 6.882 | 9.444 | 0.109 | 0 / 179 / 0 | 0 | 39 min |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | [`2c4606d`](https://github.com/amichai-bd/nand2anything/commit/2c4606dc2d3ccc39e4ea9bb130193d1dbd09783d) | 63,890 (55.8%) | 29,347 (25.6%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 0.398 | 1.232 | 2.859 | 0.111 | 0 / 178 / 0 | 0 | 39 min |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | [`d7bdc37`](https://github.com/amichai-bd/nand2anything/commit/d7bdc37be5afcc88679d8f77fd1ddf9e0788a0e6) | 67,507 (59%) | 30,370 (26.5%) | 190 (44%) | 1,526,784 (38.3%) | 8 (1.5%) | 1 (25%) | 0.725 | 1.534 | 2.859 | 0.066 | 0 / 179 / 0 | 0 | 43 min |
<!-- /gen:FPGA -->

### Slack and Fmax per clock

<!-- gen:FPGACLOCKS -->
| PR | Clock | Setup Slow 85C | Slow 0C | Fast 0C | Hold Slow 85C | Slow 0C | Fast 0C | Fmax Slow 85C (MHz) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `jtag_tck` | 25.190 | 26.351 | 31.848 | 0.388 | 0.340 | 0.175 | 20.15 |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `sdram_clk` | 26.017 | 26.884 | 31.295 | 42.539 | 41.962 | 40.322 | n/a |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.443 | 10.764 | 29.805 | 0.285 | 0.297 | 0.099 | 13.24 |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.169 | 30.219 | 34.091 | 0.408 | 0.365 | 0.185 | 92.33 |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `vga_dac_clk` | 8.441 | 9.327 | 14.128 | 19.353 | 19.188 | 18.611 | n/a |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `clk_50` | 19.130 | 19.219 | 19.575 | 0.431 | 0.398 | 0.190 | 1149.43 |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `jtag_tck` | 27.921 | 28.834 | 33.313 | 0.402 | 0.354 | 0.180 | 22.65 |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `sdram_clk` | 25.798 | 26.827 | 31.372 | 42.429 | 41.871 | 40.289 | n/a |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 14.260 | 19.546 | 29.812 | 0.274 | 0.284 | 0.092 | 15.21 |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.610 | 30.634 | 34.315 | 0.429 | 0.394 | 0.188 | 96.25 |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `vga_dac_clk` | 8.647 | 9.545 | 14.080 | 19.098 | 18.955 | 18.487 | n/a |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `clk_50` | 19.128 | 19.217 | 19.573 | 0.429 | 0.396 | 0.188 | 1146.79 |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `jtag_tck` | 24.696 | 25.939 | 31.556 | 0.387 | 0.339 | 0.175 | 19.76 |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `sdram_clk` | 23.685 | 24.794 | 29.917 | 42.704 | 42.195 | 40.432 | n/a |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 13.416 | 18.738 | 28.668 | 0.315 | 0.323 | 0.114 | 15.02 |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.401 | 29.485 | 33.615 | 0.430 | 0.395 | 0.189 | 86.21 |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `vga_dac_clk` | 7.664 | 8.565 | 13.520 | 19.929 | 19.709 | 18.877 | n/a |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `jtag_tck` | 26.180 | 27.265 | 32.322 | 0.386 | 0.339 | 0.173 | 20.99 |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `sdram_clk` | 26.338 | 27.256 | 31.574 | 42.533 | 42.011 | 40.321 | n/a |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 19.428 | 23.909 | 29.701 | 0.281 | 0.289 | 0.102 | 16.51 |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.035 | 30.094 | 34.002 | 0.429 | 0.396 | 0.189 | 91.2 |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `vga_dac_clk` | 8.957 | 9.747 | 14.330 | 19.489 | 19.304 | 18.647 | n/a |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `clk_50` | 19.128 | 19.217 | 19.572 | 0.429 | 0.397 | 0.188 | 1146.79 |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `jtag_tck` | 26.584 | 27.640 | 32.578 | 0.403 | 0.355 | 0.182 | 21.35 |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `sdram_clk` | 25.128 | 26.133 | 30.828 | 42.890 | 42.341 | 40.532 | n/a |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 27.549 | 28.036 | 29.545 | 0.349 | 0.338 | 0.141 | 19.47 |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.431 | 31.383 | 34.835 | 0.430 | 0.396 | 0.190 | 104.5 |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `vga_dac_clk` | 9.255 | 10.100 | 14.496 | 19.242 | 19.091 | 18.549 | n/a |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `jtag_tck` | 24.261 | 25.557 | 31.268 | 0.389 | 0.341 | 0.176 | 19.43 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `sdram_clk` | 25.553 | 26.584 | 31.169 | 43.425 | 42.851 | 40.790 | n/a |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 26.862 | 27.395 | 29.100 | 0.286 | 0.292 | 0.107 | 21.77 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 26.561 | 27.779 | 32.607 | 0.428 | 0.395 | 0.187 | 74.41 |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `vga_dac_clk` | 7.290 | 8.256 | 13.327 | 19.289 | 19.127 | 18.564 | n/a |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `clk_50` | 19.128 | 19.216 | 19.574 | 0.429 | 0.395 | 0.189 | 1146.79 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `jtag_tck` | 25.842 | 26.961 | 32.148 | 0.387 | 0.340 | 0.174 | 20.7 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `sdram_clk` | 27.105 | 28.039 | 31.952 | 41.472 | 41.065 | 39.839 | n/a |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 28.757 | 29.109 | 30.187 | 0.328 | 0.330 | 0.120 | 21.97 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 24.785 | 26.096 | 31.645 | 0.428 | 0.396 | 0.187 | 65.72 |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `vga_dac_clk` | 7.136 | 8.229 | 13.286 | 19.662 | 19.459 | 18.759 | n/a |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `clk_50` | 19.127 | 19.216 | 19.571 | 0.430 | 0.397 | 0.189 | 1145.48 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `jtag_tck` | 25.403 | 26.589 | 31.946 | 0.404 | 0.355 | 0.182 | 20.33 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `sdram_clk` | 25.116 | 26.172 | 30.770 | 43.307 | 42.712 | 40.761 | n/a |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 27.147 | 27.661 | 29.270 | 0.286 | 0.291 | 0.104 | 20.95 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.222 | 29.343 | 33.516 | 0.421 | 0.396 | 0.189 | 84.9 |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `vga_dac_clk` | 7.349 | 8.331 | 13.355 | 19.611 | 19.412 | 18.707 | n/a |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `jtag_tck` | 27.575 | 28.521 | 33.116 | 0.402 | 0.354 | 0.180 | 22.3 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `sdram_clk` | 26.035 | 27.064 | 31.367 | 2.846 | 2.257 | 0.514 | n/a |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.811 | 7.808 | 22.496 | 0.355 | 0.335 | 0.147 | 28.42 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.096 | 30.153 | 33.961 | 0.431 | 0.398 | 0.188 | 91.71 |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `vga_dac_clk` | 8.014 | 8.862 | 13.816 | 19.133 | 18.975 | 18.457 | n/a |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `clk_50` | 19.129 | 19.217 | 19.572 | 0.428 | 0.396 | 0.188 | 1148.11 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `jtag_tck` | 25.152 | 26.341 | 31.726 | 0.386 | 0.339 | 0.174 | 20.12 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `sdram_clk` | 7.448 | 8.298 | 12.249 | 22.102 | 21.559 | 20.150 | n/a |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.579 | 7.637 | 9.800 | 0.373 | 0.336 | 0.157 | 28.23 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.005 | 31.020 | 34.510 | 0.410 | 0.368 | 0.188 | 100.05 |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `vga_dac_clk` | 8.183 | 9.112 | 13.899 | 19.840 | 19.604 | 18.790 | n/a |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `clk_50` | 19.129 | 19.217 | 19.572 | 0.428 | 0.396 | 0.188 | 1148.11 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `jtag_tck` | 25.152 | 26.341 | 31.726 | 0.386 | 0.339 | 0.174 | 20.12 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `sdram_clk` | 7.448 | 8.298 | 12.249 | 22.102 | 21.559 | 20.150 | n/a |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.579 | 7.637 | 9.800 | 0.373 | 0.336 | 0.157 | 28.23 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.005 | 31.020 | 34.510 | 0.410 | 0.368 | 0.188 | 100.05 |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `vga_dac_clk` | 8.183 | 9.112 | 13.899 | 19.840 | 19.604 | 18.790 | n/a |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `clk_50` | 19.129 | 19.217 | 19.573 | 0.429 | 0.396 | 0.188 | 1148.11 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `jtag_tck` | 26.539 | 27.593 | 32.536 | 0.404 | 0.355 | 0.181 | 21.31 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `sdram_clk` | 7.425 | 8.265 | 12.230 | 22.547 | 21.984 | 20.408 | n/a |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.320 | 7.147 | 9.004 | 0.317 | 0.324 | 0.126 | 28.03 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.077 | 31.078 | 34.559 | 0.409 | 0.366 | 0.188 | 100.78 |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `vga_dac_clk` | 9.051 | 9.923 | 14.374 | 19.250 | 19.098 | 18.555 | n/a |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `clk_50` | 19.129 | 19.217 | 19.573 | 0.429 | 0.396 | 0.188 | 1148.11 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `jtag_tck` | 26.539 | 27.593 | 32.536 | 0.404 | 0.355 | 0.181 | 21.31 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `sdram_clk` | 7.425 | 8.265 | 12.230 | 22.547 | 21.984 | 20.408 | n/a |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.320 | 7.147 | 9.004 | 0.317 | 0.324 | 0.126 | 28.03 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.077 | 31.078 | 34.559 | 0.409 | 0.366 | 0.188 | 100.78 |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `vga_dac_clk` | 9.051 | 9.923 | 14.374 | 19.250 | 19.098 | 18.555 | n/a |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `jtag_tck` | 24.903 | 26.130 | 31.616 | 0.387 | 0.340 | 0.175 | 19.92 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `sdram_clk` | 6.678 | 7.613 | 11.912 | 21.554 | 21.073 | 19.905 | n/a |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.490 | 7.403 | 9.597 | 0.347 | 0.337 | 0.144 | 28.16 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.275 | 29.418 | 33.526 | 0.408 | 0.365 | 0.188 | 85.29 |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `vga_dac_clk` | 7.164 | 8.072 | 13.179 | 18.956 | 18.825 | 18.435 | n/a |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `jtag_tck` | 25.991 | 27.118 | 32.271 | 0.389 | 0.341 | 0.177 | 20.83 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `sdram_clk` | 6.415 | 7.391 | 11.649 | 22.265 | 21.717 | 20.260 | n/a |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.652 | 7.255 | 9.102 | 0.291 | 0.306 | 0.114 | 28.29 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 27.885 | 29.140 | 33.278 | 0.408 | 0.365 | 0.188 | 82.54 |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `vga_dac_clk` | 7.330 | 8.291 | 13.351 | 19.002 | 18.869 | 18.427 | n/a |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `clk_50` | 19.126 | 19.215 | 19.570 | 0.431 | 0.398 | 0.190 | 1144.16 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `jtag_tck` | 24.971 | 26.188 | 31.671 | 0.403 | 0.355 | 0.182 | 19.98 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `sdram_clk` | 6.755 | 7.639 | 11.811 | 22.437 | 21.871 | 20.329 | n/a |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 5.816 | 7.276 | 9.124 | 0.288 | 0.300 | 0.102 | 29.25 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.037 | 31.029 | 34.549 | 0.408 | 0.366 | 0.189 | 100.37 |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `vga_dac_clk` | 8.742 | 9.566 | 14.168 | 19.076 | 18.937 | 18.463 | n/a |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `jtag_tck` | 26.447 | 27.512 | 32.490 | 0.403 | 0.354 | 0.180 | 21.23 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `sdram_clk` | 7.219 | 8.102 | 12.047 | 21.628 | 21.144 | 19.924 | n/a |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 5.623 | 7.368 | 9.139 | 0.346 | 0.336 | 0.143 | 29.09 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 27.580 | 28.733 | 33.123 | 0.408 | 0.365 | 0.188 | 80.52 |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `vga_dac_clk` | 7.112 | 8.119 | 13.266 | 19.355 | 19.182 | 18.593 | n/a |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `clk_50` | 19.129 | 19.216 | 19.573 | 0.430 | 0.395 | 0.188 | 1148.11 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `jtag_tck` | 24.225 | 25.503 | 31.221 | 0.386 | 0.338 | 0.174 | 19.4 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `sdram_clk` | 7.185 | 8.049 | 12.138 | 21.935 | 21.412 | 20.089 | n/a |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.919 | 7.849 | 9.488 | 0.315 | 0.318 | 0.122 | 28.51 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.986 | 30.035 | 33.963 | 0.359 | 0.365 | 0.150 | 90.79 |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `vga_dac_clk` | 7.930 | 8.865 | 13.752 | 19.259 | 19.096 | 18.553 | n/a |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `clk_50` | 19.128 | 19.217 | 19.572 | 0.429 | 0.396 | 0.188 | 1146.79 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `jtag_tck` | 25.770 | 26.899 | 32.085 | 0.385 | 0.338 | 0.173 | 20.64 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `sdram_clk` | 5.956 | 6.986 | 11.408 | 23.051 | 22.508 | 20.646 | n/a |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.547 | 5.850 | 8.201 | 0.354 | 0.336 | 0.141 | 28.21 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.088 | 29.212 | 33.452 | 0.407 | 0.365 | 0.188 | 83.95 |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `vga_dac_clk` | 7.474 | 8.362 | 13.433 | 19.258 | 19.102 | 18.581 | n/a |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `clk_50` | 19.127 | 19.217 | 19.573 | 0.428 | 0.396 | 0.188 | 1145.48 |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `jtag_tck` | 25.784 | 26.915 | 32.110 | 0.402 | 0.354 | 0.181 | 20.65 |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `sdram_clk` | 8.210 | 8.988 | 12.627 | 21.406 | 20.944 | 19.815 | n/a |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 5.647 | 7.501 | 9.258 | 0.297 | 0.303 | 0.107 | 29.11 |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.799 | 30.806 | 34.425 | 0.409 | 0.366 | 0.188 | 98.03 |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `vga_dac_clk` | 9.075 | 9.863 | 14.324 | 19.498 | 19.325 | 18.683 | n/a |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `clk_50` | 19.129 | 19.218 | 19.573 | 0.428 | 0.395 | 0.187 | 1148.11 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `jtag_tck` | 26.651 | 27.709 | 32.626 | 0.388 | 0.341 | 0.176 | 21.41 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `sdram_clk` | 7.401 | 8.327 | 11.984 | 22.241 | 21.707 | 20.234 | n/a |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.202 | 7.237 | 9.075 | 0.333 | 0.334 | 0.131 | 27.93 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 25.315 | 26.865 | 31.813 | 0.408 | 0.365 | 0.189 | 68.1 |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `vga_dac_clk` | 7.216 | 8.188 | 13.349 | 19.162 | 19.009 | 18.491 | n/a |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `clk_50` | 19.129 | 19.216 | 19.573 | 0.429 | 0.395 | 0.188 | 1148.11 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `jtag_tck` | 25.924 | 27.047 | 32.200 | 0.391 | 0.349 | 0.181 | 20.77 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `sdram_clk` | 7.161 | 8.062 | 12.157 | 21.973 | 21.451 | 20.082 | n/a |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.096 | 6.882 | 9.444 | 0.289 | 0.302 | 0.109 | 27.85 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.629 | 30.660 | 34.357 | 0.409 | 0.367 | 0.189 | 96.42 |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `vga_dac_clk` | 8.616 | 9.542 | 14.096 | 19.907 | 19.687 | 18.881 | n/a |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `clk_50` | 19.125 | 19.215 | 19.570 | 0.429 | 0.398 | 0.190 | 1142.86 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `jtag_tck` | 22.915 | 24.314 | 30.580 | 0.387 | 0.338 | 0.175 | 18.46 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `sdram_clk` | 1.588 | 1.952 | 2.859 | 3.054 | 2.787 | 2.154 | n/a |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 3.180 | 6.246 | 21.478 | 0.307 | 0.316 | 0.111 | 27.16 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[1]` | 0.398 | 1.232 | 2.889 | 0.401 | 0.353 | 0.180 | 104.49 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[3]` | 29.541 | 30.574 | 34.267 | 0.409 | 0.366 | 0.188 | 95.61 |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `vga_dac_clk` | 8.223 | 9.186 | 13.970 | 19.355 | 19.178 | 18.603 | n/a |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `clk_50` | 19.129 | 19.217 | 19.572 | 0.428 | 0.396 | 0.188 | 1148.11 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `jtag_tck` | 22.343 | 23.801 | 30.162 | 0.405 | 0.353 | 0.182 | 18.08 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `sdram_clk` | 1.588 | 1.952 | 2.859 | 3.054 | 2.788 | 2.154 | n/a |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 3.544 | 6.764 | 21.836 | 0.188 | 0.177 | 0.066 | 27.43 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[1]` | 0.725 | 1.534 | 2.889 | 0.402 | 0.354 | 0.181 | 107.82 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[3]` | 28.777 | 29.969 | 33.838 | 0.428 | 0.396 | 0.188 | 89.1 |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `vga_dac_clk` | 6.399 | 7.520 | 12.795 | 20.551 | 20.256 | 19.169 | n/a |
<!-- /gen:FPGACLOCKS -->

### Worst setup path per clock (Slow 1200mV 85C)

<!-- gen:FPGAPATHS -->
| PR | Clock | Slack (ns) | Levels | Data delay (ns) | From | To |
| --- | --- | ---: | ---: | ---: | --- | --- |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.443 | 113 | 75.454 | `...ram:u_ram/altsyncram_9nb1:auto_generated/ram_block1a0~porta_address_reg0` | `n2l_soc:u_n2l_soc/n2l_icache:u_rv_icache/buf_rank_Q1H[3][0]` |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `vga_dac_clk` | 8.441 | 6 | 12.766 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_B[1]` |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `jtag_tck` | 25.190 | 1 | 8.569 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `sdram_clk` | 26.017 | 3 | 11.620 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.count[0]` | `DRAM_DQ[0]` |
| [#33](https://github.com/amichai-bd/nand2anything/pull/33) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.169 | 1 | 6.435 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `vga_dac_clk` | 8.647 | 6 | 12.547 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[5]` |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 14.260 | 95 | 65.192 | `..._pipe_wrap/n2l_cache_pipe:u_rv_cache_pipe/pre_cache_pipe_lu_Q3H.lu_op[0]` | `n2l_soc:u_n2l_soc/n2l_icache:u_rv_icache/buf_rank_Q1H[3][1]` |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `clk_50` | 19.130 | 1 | 0.789 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `sdram_clk` | 25.798 | 5 | 11.863 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.phase[2]` | `DRAM_CAS_N` |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `jtag_tck` | 27.921 | 1 | 7.541 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#60](https://github.com/amichai-bd/nand2anything/pull/60) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.610 | 1 | 5.979 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `vga_dac_clk` | 7.664 | 6 | 13.541 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[5]` |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 13.416 | 98 | 66.488 | `...ache_pipe_wrap/n2l_cache_pipe:u_rv_cache_pipe/pre_cache_pipe_lu_Q3H.miss` | `n2l_soc:u_n2l_soc/n2l_icache:u_rv_icache/buf_rank_Q1H[3][1]` |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `clk_50` | 19.128 | 1 | 0.789 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `sdram_clk` | 23.685 | 2 | 13.952 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.phase[3]` | `DRAM_ADDR[7]` |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `jtag_tck` | 24.696 | 1 | 9.733 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#61](https://github.com/amichai-bd/nand2anything/pull/61) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.401 | 1 | 7.200 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `vga_dac_clk` | 8.957 | 6 | 12.245 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[2]` |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 19.428 | 60 | 59.970 | `..._pipe_wrap/n2l_cache_pipe:u_rv_cache_pipe/pre_cache_pipe_lu_Q3H.lu_op[1]` | `...q_entry:gen_tq_entries[1].u_rv_dcache_tq_entry/merge_buffer_data_Q1H[19]` |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `jtag_tck` | 26.180 | 1 | 9.263 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `sdram_clk` | 26.338 | 3 | 11.311 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.count[1]` | `DRAM_DQ[11]` |
| [#62](https://github.com/amichai-bd/nand2anything/pull/62) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.035 | 1 | 6.569 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `vga_dac_clk` | 9.255 | 6 | 11.975 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[1]` |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `clk_50` | 19.128 | 1 | 0.789 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `sdram_clk` | 25.128 | 3 | 12.471 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.count[1]` | `DRAM_DQ[0]` |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `jtag_tck` | 26.584 | 1 | 8.949 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 27.549 | 2 | 4.779 | `DRAM_DQ[0]` | `...2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.read_data[16]` |
| [#63](https://github.com/amichai-bd/nand2anything/pull/63) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.431 | 1 | 5.168 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `vga_dac_clk` | 7.290 | 6 | 13.891 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_B[1]` |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `jtag_tck` | 24.261 | 1 | 11.237 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `sdram_clk` | 25.553 | 3 | 12.099 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.phase[0]` | `DRAM_ADDR[5]` |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 26.561 | 1 | 9.019 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#127](https://github.com/amichai-bd/nand2anything/pull/127) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 26.862 | 2 | 5.451 | `DRAM_DQ[3]` | `...2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.read_data[51]` |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `vga_dac_clk` | 7.136 | 6 | 14.076 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[2]` |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `clk_50` | 19.128 | 1 | 0.789 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 24.785 | 1 | 10.819 | `.../n2l_vga:u_n2l_vga/n2l_vga_engine:gen_scanout.u_n2l_vga_engine/vsync_Q2H` | `VGA_VS` |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `jtag_tck` | 25.842 | 1 | 9.658 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `sdram_clk` | 27.105 | 6 | 10.539 | `...l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.refresh_age[4]` | `DRAM_CAS_N` |
| [#133](https://github.com/amichai-bd/nand2anything/pull/133) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 28.757 | 2 | 3.565 | `DRAM_DQ[15]` | `...2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.read_data[63]` |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `vga_dac_clk` | 7.349 | 6 | 13.857 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[4]` |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `clk_50` | 19.127 | 1 | 0.790 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `sdram_clk` | 25.116 | 3 | 12.501 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.count[0]` | `DRAM_DQ[0]` |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `jtag_tck` | 25.403 | 1 | 10.135 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 27.147 | 2 | 5.188 | `DRAM_DQ[0]` | `...2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.read_data[16]` |
| [#176](https://github.com/amichai-bd/nand2anything/pull/176) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.222 | 1 | 7.368 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.811 | 40 | 34.651 | `.../n2l_dcache_tq_entry:gen_tq_entries[0].u_rv_dcache_tq_entry/state_Q1H[1]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `vga_dac_clk` | 8.014 | 6 | 13.203 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_B[2]` |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `sdram_clk` | 26.035 | 5 | 11.589 | `...2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/phase_q.PHASE_SAFE_WAIT` | `DRAM_CAS_N` |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `jtag_tck` | 27.575 | 1 | 7.895 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#161](https://github.com/amichai-bd/nand2anything/pull/161) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.096 | 1 | 6.526 | `.../n2l_vga:u_n2l_vga/n2l_vga_engine:gen_scanout.u_n2l_vga_engine/vsync_Q2H` | `VGA_VS` |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.579 | 40 | 34.886 | `.../n2l_dcache_tq_entry:gen_tq_entries[5].u_rv_dcache_tq_entry/state_Q1H[0]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `sdram_clk` | 7.448 | 5 | 9.737 | `...2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/phase_q.PHASE_SAFE_WAIT` | `DRAM_CAS_N` |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `vga_dac_clk` | 8.183 | 6 | 13.090 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_B[0]` |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `jtag_tck` | 25.152 | 1 | 10.329 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#224](https://github.com/amichai-bd/nand2anything/pull/224) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.005 | 1 | 5.648 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.579 | 40 | 34.886 | `.../n2l_dcache_tq_entry:gen_tq_entries[5].u_rv_dcache_tq_entry/state_Q1H[0]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `sdram_clk` | 7.448 | 5 | 9.737 | `...2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/phase_q.PHASE_SAFE_WAIT` | `DRAM_CAS_N` |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `vga_dac_clk` | 8.183 | 6 | 13.090 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_B[0]` |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `jtag_tck` | 25.152 | 1 | 10.329 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#237](https://github.com/amichai-bd/nand2anything/pull/237) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.005 | 1 | 5.648 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.320 | 48 | 35.091 | `..._pipe_wrap/n2l_cache_pipe:u_rv_cache_pipe/pre_cache_pipe_lu_Q3H.lu_op[0]` | `n2l_soc:u_n2l_soc/n2l_icache:u_rv_icache/buf_rank_Q1H[3][0]` |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `sdram_clk` | 7.425 | 5 | 10.185 | `n2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/reset_commit_q` | `DRAM_CAS_N` |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `vga_dac_clk` | 9.051 | 6 | 12.162 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[1]` |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `jtag_tck` | 26.539 | 1 | 8.966 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#253](https://github.com/amichai-bd/nand2anything/pull/253) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.077 | 1 | 5.541 | `.../n2l_vga:u_n2l_vga/n2l_vga_engine:gen_scanout.u_n2l_vga_engine/vsync_Q2H` | `VGA_VS` |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.320 | 48 | 35.091 | `..._pipe_wrap/n2l_cache_pipe:u_rv_cache_pipe/pre_cache_pipe_lu_Q3H.lu_op[0]` | `n2l_soc:u_n2l_soc/n2l_icache:u_rv_icache/buf_rank_Q1H[3][0]` |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `sdram_clk` | 7.425 | 5 | 10.185 | `n2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/reset_commit_q` | `DRAM_CAS_N` |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `vga_dac_clk` | 9.051 | 6 | 12.162 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[1]` |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `jtag_tck` | 26.539 | 1 | 8.966 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#261](https://github.com/amichai-bd/nand2anything/pull/261) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.077 | 1 | 5.541 | `.../n2l_vga:u_n2l_vga/n2l_vga_engine:gen_scanout.u_n2l_vga_engine/vsync_Q2H` | `VGA_VS` |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.490 | 51 | 34.999 | `n2l_soc:u_n2l_soc/n2l_icache:u_rv_icache/owner_Q1H[0].state[0]` | `n2l_soc:u_n2l_soc/n2l_icache:u_rv_icache/buf_rank_Q1H[3][1]` |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `sdram_clk` | 6.678 | 5 | 10.941 | `n2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/reset_commit_q` | `DRAM_RAS_N` |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `vga_dac_clk` | 7.164 | 5 | 14.018 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[2]` |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `jtag_tck` | 24.903 | 1 | 10.559 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#266](https://github.com/amichai-bd/nand2anything/pull/266) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.275 | 1 | 7.308 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.652 | 47 | 35.313 | `.../n2l_dcache_tq_entry:gen_tq_entries[0].u_rv_dcache_tq_entry/state_Q1H[1]` | `n2l_soc:u_n2l_soc/n2l_hostwin:u_n2l_hostwin/mbx_rd_word_Q104H[13]` |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `sdram_clk` | 6.415 | 5 | 10.759 | `...2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/phase_q.PHASE_SAFE_WAIT` | `DRAM_CAS_N` |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `vga_dac_clk` | 7.330 | 6 | 13.879 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[4]` |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `jtag_tck` | 25.991 | 1 | 9.545 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#267](https://github.com/amichai-bd/nand2anything/pull/267) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 27.885 | 1 | 7.694 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 5.816 | 35 | 34.060 | `n2l_soc:u_n2l_soc/n2l_mem_ctrl:u_n2l_mem_ctrl/late_id_Q1H[0]` | `..._icache_tq:gen_fetch_tq.u_rv_icache_tq/gen_tq_state[0].cl_address_Q1H[5]` |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `sdram_clk` | 6.755 | 5 | 10.903 | `n2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/reset_commit_q` | `DRAM_CAS_N` |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `vga_dac_clk` | 8.742 | 6 | 12.473 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[4]` |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `clk_50` | 19.126 | 1 | 0.791 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `jtag_tck` | 24.971 | 1 | 10.514 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#280](https://github.com/amichai-bd/nand2anything/pull/280) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 30.037 | 1 | 5.566 | `.../n2l_vga:u_n2l_vga/n2l_vga_engine:gen_scanout.u_n2l_vga_engine/vsync_Q2H` | `VGA_VS` |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 5.623 | 40 | 34.266 | `.../n2l_dcache_tq_entry:gen_tq_entries[5].u_rv_dcache_tq_entry/state_Q1H[0]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `vga_dac_clk` | 7.112 | 6 | 14.070 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[5]` |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `sdram_clk` | 7.219 | 5 | 10.368 | `n2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/reset_commit_q` | `DRAM_CAS_N` |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `jtag_tck` | 26.447 | 1 | 9.031 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#297](https://github.com/amichai-bd/nand2anything/pull/297) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 27.580 | 1 | 7.992 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.919 | 43 | 35.067 | `.../n2l_dcache_tq_entry:gen_tq_entries[0].u_rv_dcache_tq_entry/state_Q1H[2]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `sdram_clk` | 7.185 | 5 | 10.441 | `n2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/reset_commit_q` | `DRAM_CAS_N` |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `vga_dac_clk` | 7.930 | 6 | 13.280 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_R[6]` |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `clk_50` | 19.129 | 1 | 0.789 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `jtag_tck` | 24.225 | 1 | 11.297 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#307](https://github.com/amichai-bd/nand2anything/pull/307) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.986 | 1 | 6.612 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.547 | 41 | 35.479 | `.../n2l_dcache_tq_entry:gen_tq_entries[1].u_rv_dcache_tq_entry/state_Q1H[0]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `sdram_clk` | 5.956 | 5 | 11.200 | `...2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/phase_q.PHASE_SAFE_WAIT` | `DRAM_CAS_N` |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `vga_dac_clk` | 7.474 | 6 | 13.723 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[4]` |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `clk_50` | 19.128 | 1 | 0.789 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `jtag_tck` | 25.770 | 1 | 9.707 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#328](https://github.com/amichai-bd/nand2anything/pull/328) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 28.088 | 1 | 7.495 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 5.647 | 41 | 33.926 | `.../n2l_dcache_tq_entry:gen_tq_entries[4].u_rv_dcache_tq_entry/state_Q1H[0]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `sdram_clk` | 8.210 | 5 | 9.417 | `...2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/phase_q.PHASE_SAFE_WAIT` | `DRAM_CAS_N` |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `vga_dac_clk` | 9.075 | 6 | 12.126 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[2]` |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `clk_50` | 19.127 | 1 | 0.789 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `jtag_tck` | 25.784 | 1 | 9.689 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#311](https://github.com/amichai-bd/nand2anything/pull/311) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.799 | 1 | 5.803 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.202 | 42 | 35.289 | `.../n2l_dcache_tq_entry:gen_tq_entries[5].u_rv_dcache_tq_entry/state_Q1H[0]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `vga_dac_clk` | 7.216 | 6 | 13.981 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[4]` |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `sdram_clk` | 7.401 | 5 | 9.778 | `...2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/phase_q.PHASE_SAFE_WAIT` | `DRAM_CAS_N` |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 25.315 | 1 | 10.279 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#340](https://github.com/amichai-bd/nand2anything/pull/340) | `jtag_tck` | 26.651 | 1 | 8.891 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 4.096 | 36 | 35.377 | `...l_cache_pipe:u_rv_cache_pipe/pre_cache_pipe_lu_Q3H.data_array_address[1]` | `..._icache_tq:gen_fetch_tq.u_rv_icache_tq/gen_tq_state[1].cl_address_Q1H[0]` |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `sdram_clk` | 7.161 | 5 | 10.409 | `n2l_soc:u_n2l_soc/n2l_warm_reset:u_n2l_warm_reset/reset_commit_q` | `DRAM_CAS_N` |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `vga_dac_clk` | 8.616 | 6 | 12.604 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[2]` |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `jtag_tck` | 25.924 | 1 | 9.541 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#360](https://github.com/amichai-bd/nand2anything/pull/360) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[2]` | 29.629 | 1 | 5.989 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[1]` | 0.398 | 7 | 9.225 | `n2l_reset_sync:u_n2l_reset_sync_soc/rst` | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/pins_q.data[20]` |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `sdram_clk` | 1.588 | 0 | 3.094 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/pins_q.data[10]` | `DRAM_DQ[10]` |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 3.180 | 46 | 36.810 | `.../n2l_dcache_tq_entry:gen_tq_entries[4].u_rv_dcache_tq_entry/state_Q1H[0]` | `n2l_soc:u_n2l_soc/n2l_hostwin:u_n2l_hostwin/mbx_rd_word_Q104H[12]` |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `vga_dac_clk` | 8.223 | 6 | 12.991 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[2]` |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `clk_50` | 19.125 | 1 | 0.791 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `jtag_tck` | 22.915 | 1 | 10.853 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#367](https://github.com/amichai-bd/nand2anything/pull/367) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[3]` | 29.541 | 1 | 6.072 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_VS` |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[1]` | 0.725 | 10 | 9.047 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/state_Q1H.count[12]` | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/pins_q.data[7]` |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `sdram_clk` | 1.588 | 0 | 3.094 | `n2l_soc:u_n2l_soc/n2l_sdram_ctrl:u_n2l_sdram_ctrl/pins_q.data[10]` | `DRAM_DQ[10]` |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[0]` | 3.544 | 40 | 35.926 | `.../n2l_dcache_tq_entry:gen_tq_entries[5].u_rv_dcache_tq_entry/state_Q1H[1]` | `n2l_soc:u_n2l_soc/n2l_uart16550:u_rv_uart16550/uart_irq` |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `vga_dac_clk` | 6.399 | 6 | 14.795 | `...ram:u_ram/altsyncram_vpu1:auto_generated/ram_block1a0~portb_address_reg0` | `VGA_G[7]` |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `clk_50` | 19.129 | 1 | 0.788 | `n2l_reset_sync:u_n2l_reset_sync_ref/reset_meta` | `n2l_reset_sync:u_n2l_reset_sync_ref/rst` |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `jtag_tck` | 22.343 | 1 | 12.031 | `...fab_sldfabric:sldfabric/sld_jtag_hub:\jtag_hub_gen:real_sld_jtag_hub/tdo` | `altera_reserved_tdo` |
| [#384](https://github.com/amichai-bd/nand2anything/pull/384) | `u_n2l_de2_115_pll\|u_altpll\|auto_generated\|pll1\|clk[3]` | 28.777 | 1 | 6.818 | `n2l_soc:u_n2l_soc/n2l_vga:u_n2l_vga/pix_rst_sync_Q2H` | `VGA_HS` |
<!-- /gen:FPGAPATHS -->

## Not measured

<!-- gen:NA -->
- [#262](https://github.com/amichai-bd/nand2anything/pull/262) fpga: Quartus compile failed (exit 3, 4 errors): Error (10170) Verilog HDL syntax error at n2l_cache_pipe_wrap.sv(119) near text: "genvar";  expecting an identifier ("genvar" is a reserved keyword ). [src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv:119]
- [#33](https://github.com/amichai-bd/nand2anything/pull/33) vipt: no such target/fixture at this commit
- [#60](https://github.com/amichai-bd/nand2anything/pull/60) vipt: no such target/fixture at this commit
- [#61](https://github.com/amichai-bd/nand2anything/pull/61) vipt: no such target/fixture at this commit
- [#62](https://github.com/amichai-bd/nand2anything/pull/62) vipt: no such target/fixture at this commit
<!-- /gen:NA -->

## How to add a new commit

After a PR that changes n2l RTL merges, from a fresh worktree of `main`
(Verilator 5.052, pinned riscv64-unknown-elf 13.2.0 on `PATH`, and
`CPU_BENCH_TOOL_PREFIX` set to a riscv32 libc toolchain prefix):

```text
python3 src/nand2linux/tools/n2l_perf_update.py add --pr <N> --category <C> [--category <C2>]
```

It measures the PR merge commit in a detached `worktrees/perf-<sha7>` with that
commit's own targets (about 2 minutes), appends the row to `perf-history.json`,
and regenerates these tables and `docs/n2l-perf/index.html`. Categories are
`Branch/fetch`, `I-cache`, `D-cache`, `TLB/MMU`, `SDRAM/memory`, `Platform`,
`Other`. Commit the three files in a small PR. After a hand edit of the JSON,
`python3 src/nand2linux/tools/n2l_perf_update.py rebuild` regenerates only.
The Pages copy loads plotly.js 4.1.1 from `cdn.plot.ly` with SRI;
`... dashboard --standalone workdir/n2l-perf.html` writes an offline copy with
plotly inlined (needs `pip install plotly==7.1.0`).

To add the row's DE2-115 fit, with Quartus Prime Lite 25.1std on `PATH` (or
`QUARTUS_BIN` set) and the pinned DTC:

```text
python3 src/nand2linux/tools/n2l_perf_update.py fpga --pr <N>
```

It fits the row's merge commit in a detached `worktrees/fpga-<sha7>`, stores
the row's `fpga` section, regenerates the FPGA tables and the dashboard's FPGA
tab, and removes the worktree. A failed fit is stored as `n/a` with the reason;
a parser failure keeps the worktree for a re-parse. A result produced by a
parallel run of the same commit is stored with `--result <fpga-<sha7>.json>`.
The fit takes about 40 minutes on a 4-vCPU host.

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

- **FPGA fits.** Each row's merge commit is checked out as a detached
  worktree and built with that commit's own documented DE2-115 flow and no
  changes: `n2l_boot_build.py --output B` (with `--dtc` when the commit takes
  it), `n2l_quartus.py --stage --boot B --board de2_115 --quartus-root Q` (the
  flags the commit accepts; before #237 `--board` defaulted to the DE10-Lite),
  then `quartus_sh --flow compile n2l_de2_115` in the staged project. The QSF,
  SDC and fitter seed are the commit's own. Quartus Prime Lite 25.1std.0 Build
  1129 on native Linux. A `quartus_sta` query then takes the worst setup path to
  each clock at Slow 1200mV 85C. Utilization comes from the fit summary (M9K
  from the fit report; registers as a share of the LEs, one register each),
  slack, TNS and Fmax per clock and corner from the timing report, and errors,
  warnings and critical warnings from the compile log. Compile time and host
  are recorded per row, because they depend on the machine. Every row so far
  was fitted on a 4-vCPU x86_64 Linux cloud host (`health.host` in the JSON
  records it). A compile over the timeout is killed with its whole process
  group and stored as `n/a`; a parser or query failure keeps the worktree.

## Reproduce

```text
git worktree add --detach worktrees/overlay-main 84eed81   # pinned harness
# PATH: Verilator 5.052 and riscv64-unknown-elf 13.2.0; CPU_BENCH_TOOL_PREFIX=<riscv32 musl prefix>
python3 src/nand2linux/tools/n2l_perf_suite.py --sha <merge sha> --pr <N>
python3 src/nand2linux/tools/n2l_perf_update.py fpga --pr <N>   # DE2-115 fit
```
