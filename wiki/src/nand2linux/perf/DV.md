# nand2linux performance-regression verification

The [HAS](HAS.md) is the oracle for telemetry meaning, tiers, snapshots and
artifacts. This plan owns how the monitors, the snapshot machinery and the
analysis are verified. Generated output stays below the worktree `workdir/`;
simulation is Verilator only at 25 MHz with assertions, seed 221 unless noted.
No result here is a board or Quartus result.

## Monitor DV

`n2l_perf_monitor` ([test](../../../../src/nand2linux/dv/performance/test_perf_monitor.py),
[fixture](../../../../src/nand2linux/dv/performance/n2l_perf_unit_fixture.sv))
drives every primitive and the CPI classifier through ports; expectations come
from independent Python counting of the same seeded stimulus:

| Check | Obligation |
| --- | --- |
| Primitives | Counters, linear and log2 histograms (bins, sums, maxima), run counters and run-length histograms, handshake valid/accept/idle/blocked, occupancy with one sample per enabled cycle and full runs, counter banks and recent-line hit/sequence outputs are exact per phase, including a stretch that changes phase every cycle and a disabled window |
| CPI classes | A reference slot model with the n2l_ctrl enables drives directed fetch stalls (L1, memory, I-TLB), branch/trap/refetch redirects, load-use, mul/div, data-walk, admission and CSR stalls, D-miss, store-quota and halt holds; each costs its hand-derived cycles, classes sum to cycles, no other class appears, zero tracker mismatches |
| Sub-tags | Front-end memory, FE_L1, I-TLB, data-walk, admission and D-miss bubbles keep the (4-bit) causality sub-tag captured at creation |
| Self-check | A one-cycle slot-valid disagreement increments the mismatch count |

## Directed SoC exactness

`n2l_perf_directed` ([test](../../../../src/nand2linux/dv/performance/test_perf_directed.py))
runs the two [G2 programs](../../../../src/nand2linux/dv/platform/g2_programs.py)
on `n2l_perf_fixture` with telemetry on, each in its own phase bank. An
independent Python oracle decodes the public SDRAM pins every cycle (command,
bank, row at ACTIVATE, column at column commands) into line addresses and
splits reads into the programs' data lines and code. With no replacement-policy
assumption, the monitor must report: every SDRAM command count; MC grants equal
to closed-row column commands and activates; D-cache read + write + atomic warm
misses, less the read and write misses merged into a fill in flight
(`dc.read_miss_merged`, `dc.write_miss_merged`), equal to data-line reads and
to fill grants; I-cache far reads equal to
code reads and fetch grants; dirty writebacks equal to SDRAM writes and posted
line writes; five write misses (four never-touched lines of one set and the
signature line); no TLB access for bare accesses. The Sv32 program must show one
logical D-TLB miss and two accesses, a walk attempt per PTE retry plus one, PTE
retries equal to PTE read misses, dropped walks equal to retries, one 4 KiB
leaf and no megapage, one walk-latency sample per attempt, two serializing
refetches and nonzero atomic cycles. Per-phase consistency holds in both banks.

## SoC-level checks

Run by `n2l_perf.py` on the full composition:

| Check | Obligation |
| --- | --- |
| Consistency (every run) | Per phase: CPI classes equal cycles and every occupancy histogram has one sample per cycle; each translation and front-end sub-split (`xlate.<class>.*`, `xlate.priv.<class>.*`, `fe.<admit\|l1>.*`) equals its class exactly; zero tracker mismatches. Per job: each side's accepted walks equal its fills, faults and drops up to one walk in flight per counting edge. From reset: 18 monitor totals equal the SoC's own DV counters and the SDRAM model's pin-level command counters (fetch-buffer qualified fetches, demand lookups, refills, prefetch fills and hits, fetch waits, fence.i, evictions, D refills, MC grants per class, posted line writes, merges, refreshes, reads, writes); retirements plus trap records equal the retirement count; MC grants, SDRAM ACTIVATEs and column commands are equal except for the single MC operation that a dump cutoff may catch granted but not yet activated (grants = ACT + 1 = columns + 1) or activated but not yet column-commanded (grants = ACT = columns + 1) |
| Telemetry on/off (`equivalence`) | `TELEMETRY = 0` and `1` builds of the same boot produce identical retirement (content and cycle-timed) and SDRAM-command signatures: telemetry changes neither architectural results nor request order. With both optional streams enabled, signatures, counters and histograms are identical and the streams hold records. The on/off simulator wall ratio is the recorded telemetry overhead |
| Snapshot continuity (every restore) | The first clean restored boundary equals the snapshot in every field except the dead machine fields and the bounded free-running counters; minstret is exactly continuous and the next PC is the snapshot PC |
| Restore gate (`gate`) | A restored snapshot reaches the shell prompt, completes every remaining command and the unchanged shell oracle (`verify_reply` per command, `verify_transcript` over the captured console prefix plus restored output) passes; continuity as above. Gated snapshots: one kernel-phase and one user-init snapshot of the current Long run |
| Phase boundaries | Phase banks add exactly to run totals by construction; `P` entries are monotonic; the same consistency checks hold per phase |
| Convergence (`convergence`) | Per gating phase (at least 2% of windowed instructions) and for the weighted run: the tier's dominant stall group equals Long's or ties it within 10%; its top-three stall groups are in Long's top three or tie Long's third within 10%; and the A/B (16 KiB vs 4 KiB caches) IPC direction matches per phase and overall. Standard must pass every check. Fast must pass the dominant-stall and A/B checks; its top-three failures in initramfs and user_init are the documented burst-sampling limitation (HAS) and remain visible as failed checks |
| Tier runtime and memory | Fast and Standard host wall time, parallelism and per-job peak resident memory on the reference host, recorded in `run.json`; exceeding the HAS contract is a defect of the tier definition or telemetry cost |

## Analysis unit tests

[test_n2l_perf.py](../../../../src/nand2linux/tools/tests/test_n2l_perf.py)
covers parsing (duplicate instances add, malformed and inconsistent records
fail), bin ranges and percentiles, distribution distance, CPI groups and
dominance, instruction-weighted totals, occupancy derivation, merging and
consistency including 32-bit counter wrap, compare direction and different-work
rejection, convergence pass/fail, event and retire decoding with miss-lifetime
reconstruction, the restore stub layout and minstret offset, record format,
restored-state comparison classes, snapshot identity rejection, window
selection, Long capture specification, output-path restriction and CLI help.
Translation causes (#316): the `translation_causes` block and cycles per fill,
the exact-sum checks passing and failing on a one-cycle shortfall, the walk
partition with its edge allowance (from reset and windowed), runs without the
monitor skipping those checks, and a version 1 summary still comparing.
[test_n2l_tlb_sweep.py](../../../../src/nand2linux/tools/tests/test_n2l_tlb_sweep.py)
covers the TLB sweep model: trace record decoding, the RTL round-robin victim
order (lowest invalid first), LRU, a megapage region as one entry, the full
(RTL) and spec (selective) flush rules, and estimates relative to the RTL
configuration with warmup excluded.
[test_n2l_perf_trace.py](../../../../src/nand2linux/tools/tests/test_n2l_perf_trace.py)
covers the trace reader on synthetic records: per-type field decoding and torn
tails, read/write/forward lifetimes with capture-derived first and last data,
row reuse distance with and without an intervening refresh, fence.i and
redirect summaries, and the replay against counters (exact I-cache counts, the
latency histogram within the window-edge allowance, and a mismatch rejected).
[test_perf_models.py](../../../../src/nand2linux/tools/tests/test_perf_models.py)
keeps the committed study models of the [decision log](decisions.md) runnable:
trace decoding, transfer classification, today's 2-bubble cost, scheme
ranking, BTB clear policy and determinism of the branch model on synthetic
loops, and a baseline plus candidate replay of the I-fetch model (skipped
when numpy is absent).

## Per-request trace

One single-phase Fast window is run twice from the same snapshot, with
`--trace-events` and without. Retirement and SDRAM signatures, cycles and every
counter must be identical. `n2l_perf_trace.py <job>` on the traced job must
reproduce `ic.demand_hit`/`ic.demand_miss` exactly and `mc.latency.fetch`
within the reported edge requests. The run records the trace size per million
instructions and the traced/untraced wall ratio. Reference result, two user_init
windows of about 750 000 instructions:
- signatures and counters are identical traced and untraced;
- the replay matches I-cache demand hits/misses and the full fetch latency
  histogram exactly (61 459 and 67 506 samples, no edge requests);
- about 2.13 to 2.18 million records (34 MB) per window;
- about 35 s per window either way, with 111 MB peak simulator memory.

## Translation non-perturbation

The translation monitor and its sub-tags are checked by one Fast run of the
head against the base commit from the same snapshots: weighted IPC and every
window's cycles and retirements are identical, `cpi.tracker_mismatch` is zero,
every consistency check (including the exact-sum and walk-partition checks)
passes, and the summed per-window simulator wall time of head over base is
recorded as the monitor's slowdown.

## Reproduction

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

For the A/B check run the same tiers with `--profile 4k` (Long from reset,
windows from the 16 KiB snapshots), `compare --allow-profile-change` each pair
and pass the three `compare` outputs as `--ab-long/--ab-standard/--ab-fast`.
Record exact commands, seeds, source SHA, host wall times and results.

The `n2l_perf_linux*` registry targets need a run specification
(`N2L_PERF_SPEC`) and the pinned images, like the shell gates; they are run
through `n2l_perf.py`, not as standalone regression entries.

## Controller100 / MC25 profile

The directed independent pin observer runs on the fast device acceptance
edge and scoreboards all four lanes and the implemented #239 geometry.
It compares fast-domain command counts with the passive memory monitor;
MC/CPI checks retain CPU cycles. A unit case distinguishes400 controller
cycles from100 CPU cycles and checks utilization/refresh/busy denominators,
while MC busy and bytes per CPU cycle retain100 as denominator.
Seed221 Fast and Standard compare this profile with the exact protected
single-domain base; historical study IPC does not substitute for those runs.

The SV pin model schedules delayed DQ release while it owns the bus, avoiding
redundant transport tasks on idle device edges. The independent timed Python
oracle covers the publication/capture window; composed boot readback and
warm reset cover release and subsequent ownership. This simulation scheduling
choice changes host runtime, not controller clock or workload cycle counts.

The SV model's 12 ns publication delay is a digital functional stress case;
it does not establish the measured pad-to-D or earliest next-beat envelope.
Physical capture qualification uses the separate Python pin campaign and
[all-corner register/clock budget](../platform/DV.md#100-mhz-controller-and-crossing).
The full stock-shell result remains functional evidence at its launched
source identity when these oracle/documentation corrections leave its actual
compiled closure and Python stimulus unchanged.


## Fetch-buffer study validation

The optional [#354 probe and model](studies/354.md#method-calibration-and-limits)
validate exact native counter/signature equality, charged FE origin counts and
a zero-mismatch four-line replay before scoring candidates. The deterministic
`src/nand2linux/tools/tests/test_perf_models.py` cases cover retained capacity,
registered lead time, invalid-fetch/miss/page/fence guards, paired delivery,
independent offer lifetimes, overlapping gains, bounded target and direct-only
oracle preview
residency, invalid traces and phase weighting. They validate model assumptions,
not candidate RTL or physical performance.

## Fixed8+2 measurement composition

The product has eight retained slots and two extra hit-only ahead slots. Run
matched current4 base, isolated retention8 control and product8+2 sources with
seed221, the same stock shell image and #221 snapshots, Fast and Standard.
The control changes only its isolated source's fixed `AHEAD_LOOKUPS` policy to
zero; no product port, runtime partition or board setting exists. Source
identity records the implemented retained capacity and active ahead policy,
and the control's `ahead.lookup` counter must remain zero. Preserve exact
source/workload/input identities and per-run architectural, timed retirement
and SDRAM signatures. Report weighted and per-phase IPC/CPI, ahead issue/hit/
drop/use/transfer and actual MC/SDRAM traffic, including regressions and cost.
The frozen-timing study bound is not an execution measurement or acceptance.


### Source-bound retained occupancy reader

`test_perf_retained_occupancy.py` provides native counter/statistics rows independent
of the RTL collector: five occupied lines with source capacity8 must be partial,
4–7 partial and8+ full, zero empty, and warmup excluded from the measured total.
A historical capacity4 keeps its boundary/full interpretation; schema1 summaries
remain readable. Missing, zero, negative, boolean, string or noninteger source
capacity with the retained probe is rejected. A maximum observed bin never
selects capacity; input without the probe may only report unknown capacity.
Reparsing retained native evidence writes a separately pinned derived summary,
leaving original run/build identity and raw artifact hashes untouched.

## MC100 cache boundary verification

The source contract is [memory-clock crossing rules](../platform/memory-clock-domain.md#crossing-rules).
`n2l_mc_read_queue_2_registered` and `n2l_mc_read_queue_5_registered` reuse the
independent queue oracle for registered next-state candidates, promotion,
non-front removal, simultaneous enqueue/take, bounded demand bypass and reset.
`n2l_mc_cross_forward_capacity` and `n2l_mc_cross_fill_capacity` drive the public
CPU ports of the real MC/crossing composition. A held WRITE under backend
refresh-like backpressure, two full buffered lines and two queued same-channel
reads must deliver both exact IDs/payloads in order at distinct CPU edges,
retain both writes, and then drain. The checker compares CPU valid/published
ready to the actual qualified MC accept on every phase; inactive phases must
have no take, promotion or posted-write pulse. The ungated forwarding mutant
must fail the exact overrun assertion, never an unrelated error or timeout.

`n2l_mc_related_clock_contract` independently measures CPU/memory edge times,
reset release and the final-fast-phase indication in the FAST_MEMORY boot
fixture. Both clocks use one HDL schedule. Python observes exported CPU clocks
in a defined settled phase, drives before sampling and never adds a clock
driver in the fast profile. `n2l_mc_related_clock_negative` requires the oracle
to reject a wrong-phase clock mutant. Legacy profiles retain their external
CPU clock and original periods. Composed boot DMA, warm rearm/reset and stall
fault tests remain mandatory, as do pin-envelope and full stock-shell oracles.

MC transaction telemetry is exact on fast edges; cycle/occupancy banks and
latency timestamps remain in CPU units. End-to-end latency observes held CPU
responses. `n2l_perf_directed` independently compares pin commands, physical
MC grants and executed cache/translation programs. Final scoped regression,
seed221 Fast/Standard A/B and stock shell use a frozen measured source after
consolidated source review. Fit and board proof retain actual source/SOF
identity and the unrelaxed next-beat hold budget; simulation is separate.

The performance fixture also exports passive `cross_*` observations of the
CPU-side offers/TQ outcomes and the actual MC queue enqueue, auxiliary capture,
write post and promotion inputs. No observation feeds functional logic.
`dv/platform/mc_edge.py` samples these 1 ps before each memory edge. Its clock
oracle uses the independently measured CPU period, checks identical old-edge
take/outcome and accepted owner/payload, and checks full-period offer stability.
Public request-record bit positions describe the package interface; they are
not flattened register offsets or SDC identities. Independent negative vectors
reject missing/extra takes, wrong phase, changed owner/data and shortened hold.
The virtual-source test exercises real instruction fetch and serial host RAM
read traffic with these observations, in addition to host MMIO and halt/reset
checks. This focused test does not substitute for fill/promotion/posted-write,
held-offer and reset/ownership boundary coverage.

### MC50 telemetry dump edge

The MC event bank retains `dump && mem_last`. Controller100 counters, busy
bursts and ACT/read-first histograms additionally require the existing
controller-to-MC phase qualifier, selecting one controller edge in the20ns
MC qualifier window. MC50 read/write-service and queue-wait histograms use
that existing MC dump qualifier; CPU end-to-end histograms keep their original
CPU dump. Event sampling, CPU-cycle durations/timestamps and counter values
are unchanged. The dump regression compares a `ctrl_mc_last=1` old-pin-gate
mutant with the corrected monitor: two versus one canonical pin row per CPU
window, with identical MC/CPU rows and values, actual learned2:1 phases,
nonzero clock offset and off-edge cold reset. Duplicate lines are substantive
because the parser adds repeated counter/histogram names.

This isolated monitor unit consumes the full platform/SDRAM packages through
unchanged `n2l_unit_lint.v`: unused constants belong to other package consumers.
Its only additional diagnostic identities are `u_cpu_phase.rst` and
`u_ctrl_phase.rst` in `n2l_perf_mem_dump_fixture`, scoped to `n2l_memory_phase.sv`.
Cold reset asynchronously clears their canonical registers and disables the
concurrent ERROR phase checks; inclusion, sampling and severity stay unchanged.
The initial exact warning inventory is retained with the run receipt.

The one additional unused constant is `CPI_CLASSES` in `n2l_perf_pkg.sv`,
consumed by CPU CPI monitors rather than this memory observer. Its control
matches that exact file and parameter. The unit target is `n2l_perf_mem_dump`;
existing target profiles/configuration remain unchanged. The negative gate is
an actual `ctrl_mc_last=1` monitor instance, not a rewritten counter oracle.
