# Simulation performance-analysis verification

## Strategy

The [HAS](HAS.md) is the oracle. Monitors are checked against independent
Python counting and public SDRAM pins; SoC-level conservation and equivalence
checks run on every `n2l_perf.py` run. Verilator only, 25 MHz, assertions on,
seed 221 unless noted; output under the worktree `workdir/`; nothing here is a
board or Quartus result. The `n2l_perf_linux*` targets need `N2L_PERF_SPEC`
and the pinned images and run through `n2l_perf.py`.

```sh
export N2L_SHELL_IMAGES=<pinned 25 MHz shell image directory>   # cfg/shell_image.json
export N2L_SHELL_VMLINUX=<pinned vmlinux>                       # cfg/perf.json
python3 tools/build/build.py --workdir workdir/perf/monitor test n2l_perf_monitor
python3 tools/build/build.py --workdir workdir/perf/directed test n2l_perf_directed
python3 -m unittest src.nand2linux.tools.tests.test_n2l_perf
python3 src/nand2linux/tools/n2l_perf.py equivalence --out workdir/perf/equivalence
python3 src/nand2linux/tools/n2l_perf.py run --tier long --out workdir/perf/long
python3 src/nand2linux/tools/n2l_perf.py gate --snapshots workdir/perf/long/snapshots --index <n> --out workdir/perf/gate
python3 src/nand2linux/tools/n2l_perf.py run --tier standard --snapshots workdir/perf/long/snapshots --out workdir/perf/standard
python3 src/nand2linux/tools/n2l_perf.py run --tier fast --snapshots workdir/perf/long/snapshots --out workdir/perf/fast
python3 src/nand2linux/tools/n2l_perf.py convergence --long workdir/perf/long --standard workdir/perf/standard --fast workdir/perf/fast --out workdir/perf/convergence
```

For A/B run the same tiers with `--profile 4k` (Long from reset, windows from
the 16 KiB snapshots), `compare --allow-profile-change` each pair and pass the
outputs as `--ab-long/--ab-standard/--ab-fast`. Record commands, seeds, SHA,
wall times and results.

## Test map

| Requirement | Test |
| --- | --- |
| PERF-R2 | `n2l_perf_monitor`; [consistency](#soc-level-checks) |
| PERF-R1 | `equivalence`; [per-request trace](#per-request-trace); [translation non-perturbation](#translation-non-perturbation) |
| PERF-R3 | Snapshot continuity, restore `gate` |
| PERF-R4 | `n2l_perf_directed`; consistency on every run |
| PERF-R5 | `convergence` |
| PERF-R6 | `test_perf_evidence_reuse.py` |

## Monitor DV

`n2l_perf_monitor` ([test](../../../../src/nand2linux/dv/performance/test_perf_monitor.py),
[fixture](../../../../src/nand2linux/dv/performance/n2l_perf_unit_fixture.sv))
drives every primitive and the classifier through ports against independent
Python counting of the seeded stimulus:

| Check | Obligation |
| --- | --- |
| Primitives | Counters, linear/log2 histograms (bins, sums, maxima), run counters and histograms, handshake valid/accept/idle/blocked, occupancy with one sample per cycle and full runs, banks, recent-line outputs: exact per phase, including a phase change every cycle and a disabled window |
| CPI classes | A reference slot model with the `n2l_ctrl` enables drives fetch stalls (L1, memory, I-TLB), branch/trap/refetch redirects, load-use, mul/div, data-walk, admission and CSR stalls, D-miss, store-quota and halt; each costs its hand-derived cycles, classes sum to cycles, nothing else appears, zero mismatches |
| Sub-tags | Front-end memory, FE_L1, I-TLB, data-walk, admission and D-miss bubbles keep the sub-tag from creation |
| Self-check | A one-cycle slot-valid disagreement increments the mismatch count |

## Directed SoC exactness

`n2l_perf_directed` ([test](../../../../src/nand2linux/dv/performance/test_perf_directed.py))
runs the two [G2 programs](../../../../src/nand2linux/dv/platform/g2_programs.py)
in separate phase banks. An independent oracle decodes the public SDRAM pins
(command, bank, ACTIVATE row, column) into lines, splitting data lines and
code. Without replacement-policy assumptions the monitor must report: every
command count; MC grants equal to closed-row column commands and activates;
D read + write + atomic-warm misses minus merged misses (`dc.read_miss_merged`,
`dc.write_miss_merged`) equal to data-line reads and fill grants; I-cache far
reads equal to code reads and fetch grants; writebacks equal to SDRAM writes and
posted line writes; five write misses; no TLB access when bare. The Sv32
program shows one logical D-TLB miss and two accesses, walk attempts = PTE
retries + 1, retries = PTE read misses = dropped walks, one 4 KiB leaf, no
megapage, one latency sample per attempt, two serializing refetches and nonzero
atomic cycles.

The controller100 profile adds an independent pin observer on the fast device
edge scoring all four lanes and the #239 geometry, comparing fast-domain counts
with the monitor; a unit case distinguishes 400 controller cycles from 100 CPU
cycles and checks the utilization, refresh and busy denominators. The SV model's
12 ns DQ publication delay is a functional stress case; physical capture is
qualified by the [platform pin campaign](../platform/DV.md#100-mhz-controller-and-io-verification).

## SoC-level checks

| Check | Obligation |
| --- | --- |
| Consistency (every run) | All [HAS consistency](HAS.md#run-identity-and-artifacts) checks. From reset, 18 monitor totals equal SoC DV and SDRAM-model counters (qualified fetches, demand lookups, refills, prefetch fills and hits, fetch waits, fence.i, evictions, D refills, MC grants per class, posted line writes, merges, refreshes, reads, writes); grants = ACT + 1 = columns + 1 or grants = ACT = columns + 1 at a cutoff. |
| `equivalence` | `TELEMETRY = 0` and `1` produce identical retirement (content and timing) and SDRAM-command signatures; with both streams on, counters and histograms are identical and streams hold records; the wall ratio is the recorded overhead. |
| Snapshot continuity | First restored boundary equals the snapshot except dead and free-running fields; minstret continuous; next PC is the snapshot PC. |
| `gate` | A restored kernel-phase and a user_init snapshot of the current Long run reach the prompt, finish every command and pass `verify_reply` per command and `verify_transcript` over prefix plus output. |
| Phase boundaries | Banks add to totals; `P` entries are monotonic. |
| `convergence` | Per gating phase (≥ 2 %) and weighted: dominant stall group equals Long's or ties within 10 %; top three within Long's top three or tie its third within 10 %; A/B (16 vs 4 KiB) IPC direction matches. Standard passes all; Fast passes dominant and A/B, its initramfs/user_init top-three failures stay visible. |
| Tier runtime | Fast/Standard wall time, parallelism and per-job peak memory in `run.json`; exceeding the HAS contract is a tier or telemetry defect. |

## Analysis unit tests

| Test | Coverage |
| --- | --- |
| [`test_n2l_perf.py`](../../../../src/nand2linux/tools/tests/test_n2l_perf.py) | Parsing (duplicates add, malformed/inconsistent fail), bins, percentiles, distance, CPI groups, weighting, occupancy, merging, 32-bit wrap, compare direction and different-work rejection, convergence, event/retire decoding and miss lifetimes, stub layout and minstret offset, record format, restored-state classes, identity rejection, window selection, Long capture, output-path restriction, CLI help; `translation_causes`, exact sums failing on a one-cycle shortfall, the walk partition edge allowance, runs without the monitor, v1 summaries |
| [`test_n2l_tlb_sweep.py`](../../../../src/nand2linux/tools/tests/test_n2l_tlb_sweep.py) | Record decoding, RTL round-robin victim order (lowest invalid first), LRU, megapage region as one entry, full and selective flush, estimates relative to RTL with warmup excluded |
| [`test_n2l_perf_trace.py`](../../../../src/nand2linux/tools/tests/test_n2l_perf_trace.py) | Field decoding, torn tails, lifetimes with capture-derived data beats, row reuse with/without refresh, fence.i and redirect summaries, replay (exact I-cache counts, latency within edge allowance, mismatch rejected) |
| [`test_perf_models.py`](../../../../src/nand2linux/tools/tests/test_perf_models.py) | Committed study models: trace decoding, transfer classes, 2-bubble cost, scheme ranking, BTB clear policy, branch-model determinism, I-fetch replay (skipped without numpy); #354 model guards (retained capacity, lead time, invalid fetch/miss/page/fence guards, paired delivery, offer lifetimes, overlapping gains, target and direct-only preview residency, invalid traces, phase weighting) |
| `test_perf_retained_occupancy.py` | Independent rows: five lines of capacity 8 partial, 4–7 partial, 8+ full, warmup excluded; capacity 4 keeps its interpretation; schema 1 readable; missing/zero/negative/boolean/string/noninteger capacity refused; maximum bin never selects capacity; reparsing writes a separately pinned derived summary |
| `test_perf_evidence_reuse.py` | Real temporary Git histories: outside-closure follow-ups, transitive includes and the Doom encoder, driver/report/registry changes, new initializers, missing/unsupported dependencies, forged hashes, unknown receipt/record versions, strict legacy records, input bytes, seed/work identity, stale stamps, new imports, both A/B receipts, runtime hooks and seed overrides, re-summarization refusal, the largest four-identity record within its bound; behavioural mutations belong to the [#392 ledger](studies/392.md) |

## Per-request trace

One Fast window runs twice from one snapshot, with and without
`--trace-events`: signatures, cycles and counters must be identical;
`n2l_perf_trace.py <job>` reproduces `ic.demand_hit`/`ic.demand_miss` exactly
and `mc.latency.fetch` within reported edge requests. Reference (two user_init
windows of about 750,000 instructions): identical counters; exact replay
(61,459 and 67,506 samples, no edge requests); 2.13–2.18 M records (34 MB) per
window; about 35 s per window either way, 111 MB peak.

## Translation non-perturbation

One Fast run of head against base from the same snapshots: identical weighted
IPC and per-window cycles and retirements, zero tracker mismatch, all checks
passing; the summed wall ratio is the monitor's slowdown.

## Measurement compositions

Fixed 8+2: matched current4 base, isolated retention8 control (its isolated
source sets `AHEAD_LOOKUPS` to zero; `ahead.lookup` must stay zero) and
product 8+2, seed 221, same shell image and #221 snapshots, Fast and Standard,
reporting weighted and per-phase IPC/CPI, ahead counters and MC/SDRAM traffic.
Controller100/MC25: seed 221 Fast and Standard against the exact protected
single-domain base. Frozen-timing study bounds are never execution results.
