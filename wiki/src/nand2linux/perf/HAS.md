# Simulation performance-analysis regression

`n2l_perf.py` measures whole-system Linux behaviour in Verilator with passive
telemetry: what is observed, how runs are tiered and identified, artifact
schemas and how a performance issue cites evidence. It is observability only:
no RTL behaviour, geometry, queue, arbitration, prefetch, TLB/MMU or SDRAM
policy changes; probes are read-only hierarchical observations in a
simulation-only composition, and snapshots touch only the SDRAM model backdoor
and the reserved boot window. [Decisions](decisions.md) own which directions are
pursued; [PMON](../pmon/HAS.md) board intervals are separate evidence; a
simulation result is never a board result.

<!-- wiki-budget: telemetry, snapshot, receipt and trace schemas are each normative and consumed by tools and history records -->

## Requirements

| ID | Requirement |
| --- | --- |
| PERF-R1 | Telemetry never changes architectural results or request order. |
| PERF-R2 | The exclusive CPI stack assigns every cycle exactly one class; sub-tags sum to their class. |
| PERF-R3 | Snapshots restore architecturally continuous state and pass the shell oracle. |
| PERF-R4 | Every summary carries conservation checks; a failed check fails the run. |
| PERF-R5 | Window tiers reach Long's engineering conclusions. |
| PERF-R6 | A qualified measurement binds source closure, tools, executable and inputs. |

## Composition

`n2l_perf_fixture` ([source](../../../../src/nand2linux/dv/performance/n2l_perf_fixture.sv))
wraps the unchanged `n2l_halt_fixture` closure (`n2l_soc` with caches over the
pin-level SDRAM model, boot ROM overlay off, image preloaded) at the platform
clocks (25 MHz CPU/MC/caches/peripherals, 100 MHz SDRAM controller/IO, device
clock nominally -3 ns; [platform HAS](../platform/HAS.md),
[DE2-115](../fpga/DE2-115.md#board-facts)). It adds passive monitors, a phase
register, signatures, snapshot capture/restore and optional streams.

| Target | Configuration |
| --- | --- |
| `n2l_perf_linux` | Telemetry on |
| `n2l_perf_linux_off` | `TELEMETRY = 0`, same closure |
| `n2l_perf_linux_4k` | 4 KiB A/B: `ICACHE_/DCACHE_SET_ADRS_WIDTH = 6`, `ICACHE_/DCACHE_WAY_WIDTH = 2` (every override states set and way width) |

The SDRAM model keeps a dense 64 MiB halfword array plus a 4 MiB written bitmap.
With the 100 MHz controller (#361), pin commands, controller phases, beats,
busy cycles, row relations and turnaround are counted on `clk_mem`; CPU/MC
admissions, queues, CPI, PMON and latency stay in CPU cycles. Bus utilization,
controller busy and refresh share divide by the sum of SDRAM phase cycles;
`line_bytes_per_cycle` stays per CPU cycle. Identity records controller100,
CL+1 capture 3, tRC 7, interval 640, deadline 781, BL4, CPU25 and software
12.5 units; the mapping is bank 25:24, row 23:12, column 11:2. Event records keep
CPU timestamps, so sub-cycle SDRAM events may share one.

## Telemetry

Monitors accumulate exact 64-bit counters and histograms per phase bank and
write `perf_counters.txt` once on a dump request; duplicate names from
per-entry instances add.

| Line | Meaning |
| --- | --- |
| `C name phase count` | counter |
| `K name lin\|log2 bins` | histogram kind: linear bins hold `min(v, bins-1)`; log2 bin `k` holds `[2^(k-1), 2^k-1]`, bin 0 holds 0 |
| `H name phase bin count` | nonzero bin |
| `S name phase samples sum max` | samples, exact sum, maximum |
| `P phase cycle instret` | phase entry |
| `G name count hash` | architectural signature |
| `R name value` | SoC/SDRAM-model DV counter (independent oracle) |
| `T stream written dropped` | stream record counts |

The [monitor sources](../../../../src/nand2linux/dv/performance/) name every
counter:

| Group | Observations |
| --- | --- |
| CPU/pipeline | All 35 PMON sources concurrently (`pmon.*`), privilege splits of cycles and retirement, replays, refetches, trap-cause histogram (exceptions 0..15, interrupts 16..31) |
| Exclusive CPI | One class per cycle and its sub-tag |
| Retained fetch buffer | Qualified fetches, hits/misses, hit-slot histogram, occupancy (all eight entries), insertions, evictions, evicted-before-use, words used per line, redirect-target hit/miss, fetch-wait runs; `ahead.lookup/hit/drop_miss/consumed/to_retained/lines` for the two ahead slots |
| I-cache | Demand lookups/hits/misses, refills, D-probe issue/hit (always 0, probe removed), far reads (sequential and re-requested shares), fence.i, demand blocked by owner credits or cache/TQ, per-set misses, owner lifetimes, owner and I-TQ occupancy |
| Branch prediction | `bpred.*`: BTB predictions followed, decode predictions, stale refetches, resolved and taken transfers, correct taken, target and direction mispredicts, unpredicted taken ([platform MAS](../platform/MAS.md#branch-prediction)) |
| Instruction prefetch | Speculative lookups issued, hit, refill, completed, inserted, consumed, promoted, evicted/invalidated unused, unused at cutoff, demand cycles behind speculation |
| D-cache | Read/write lookups, hits, misses (core, PTE), merged misses, refills, writebacks, same-line merges, store-to-load forwards, warm/probe lookups, per-set misses, fill locality, read-hold and store-quota runs, fence.i cleans |
| D-TQ / fill | Occupancy 0..8, free-after-lookup, pending store lines, waiting entries, fill owners, offer queue, lifetimes, fill latency |
| Admission | Q102 refusal cycles by first refusing term (pipeline credit = [back-to-back admission](../platform/MAS.md#back-to-back-admission), TQ not ready, TQ free, miss hold, store hold, fill drain, atomic warm) |
| Backpressure | Valid/accepted/idle-ready/blocked cycles and blocked-run histogram for fetch→I-cache, CPU→D-cache, I-probe→D-cache (0), I-cache→MC, D-cache→MC fill, aux data→MC, MC→SDRAM |
| Memory controller | Enqueue and grants per class (urgent writes apart), write-buffer forwards, posted line/word writes, merges, waits, in-flight, idle-with-work, refresh vs busy refusal, queue occupancies (fetch 2, fill 5, data 1, write buffer 4, outstanding reads), per-class wait and latency, service |
| SDRAM | Pin command counts, activate bank/row histograms, row relation (same, conflict, first; same row without REFRESH), turnarounds, sequencer idle/timing/data/refresh, DQ beats (BL per column command, READ from command + capture) and beat-free cycles with legal MC work, request-to-first-data latency |
| TLB/MMU | PMON TLB/walk events, fetch vs data walks, PTE1/PTE0/eval cycles, megapage vs 4 KiB, faults, drops, latency, PTE misses, translation causes |
| Stall causality | Chain stage of each CPU-visible memory stall, blocking overlap |
| Locality | Sequential and re-requested shares (32-line history), per-set misses, words used per line |

Useful-versus-transferred D-side bytes and reuse distance are not observed (the
event stream carries line addresses for offline analysis). The offline reader
binds retained occupancy to `identity.cache.retained_fetch_lines` (4 for
historical records, 8 now) and refuses observed occupancy without a positive
integer capacity; a histogram maximum never supplies it.

## Exclusive CPI stack

`n2l_perf_cpi` (`CPI_*` in [n2l_perf_pkg](../../../../src/nand2linux/dv/performance/n2l_perf_pkg.sv))
tags each Q101..Q105 slot with its instruction or the bubble's cause, advancing
tags with the exact `n2l_ctrl`/`n2l_if` enables and kills. A frozen pipe is
`CPI_DCACHE_MISS`, `CPI_STORE_QUOTA` or `CPI_HALTED`; a Q105 instruction
`CPI_RETIRE` or `CPI_TRAP_RETIRE`; otherwise the Q105 bubble's tag. Bubble
causes in priority: fetch (I-TLB walk, then L1 lookup, D-probe, memory, not
admitted, fence.i, uncached), redirects (replay refetch, trap/xret, taken
branch, serializing refetch), Q102 stalls (load-use, counter CSR, interrupt
settle, guard, mul/div, data walk, held translation, atomic, D-cache admission,
wfi), Q103 replays (D-TLB miss, other). Classes sum to cycles by construction;
`cpi.tracker_mismatch` (tag validity vs mirrored RTL valid) must be zero.
Offline groups: retire, trap, frontend, translation, dcache_miss,
mem_admission, load_use, muldiv, atomic, redirect, serialize, idle, halted,
other. This is the only additive cycle partition; PMON waits overlap.

A 4-bit sub-tag captured at bubble creation records: the chain stage of a
front-end memory wait; `FE_ADMIT` (`fe.admit.*`: `issue`, `full_spec`,
`full_demand`, `cache_not_ready`, `tq`, `no_need`, `invalidate`, `other`);
`FE_L1` (`fe.l1.*`: `q2_demand`, `q2_prefetch`, `q3_miss_demand`,
`q3_miss_prefetch`, `q3_other`, `lookup_other`); the walker state of a
translation bubble; the admission reason; a frozen D-miss uses the current
stage. Every code has a counter, so each split sums to its class per phase.
Chain stages: offered not accepted by the MC, queued behind a write, behind a
read, behind refresh/held decision, awaiting arbitration, in SDRAM service,
returning/installing (`chain.*`).

## Translation causes

`n2l_perf_xlate` ([source](../../../../src/nand2linux/dv/performance/n2l_perf_xlate.sv))
observes `n2l_mmu`, both `n2l_tlb` and `n2l_ctrl` read-only.

| Counter | Meaning |
| --- | --- |
| `xlate.<class>.<sub>` | Sub-tag of an `XLATE_ITLB`/`XLATE_DWALK`/`XLATE_HELD` bubble: walk state (`pte1_read`, `pte1_wait`, `pte1_check`, `pte1_eval`, `pte0_wait`, `pte0_check`, `pte0_eval`), `accept`, or why not started — `itlb`: `busy_data_walk`, `drain` (fetch walks wait until no data access can reach the bus), `dcache_busy`, `not_granted`; `dwalk`: `busy_fetch_walk`, `not_started`; `held`: `busy_fetch_walk`, `xs_capture`, `xs_lookup`, `xs_walk_wait`, `xs_result`. `XLATE_REPLAY`: `slot`, `refetch`, `killed`. |
| `xlate.priv.<class>.<u\|s\|m>` | Same cycles by privilege. Both splits sum to `cpi.CPI_XLATE_<class>`. |
| `xlate.miss.<i\|d>.<cause>.<priv>` | Per-TLB shadow history: `capacity` (round-robin eviction), `overlap` (megapage fill), `sfence`, `satp_write`, `satp_read`, or `cold`; privilege at walk acceptance. |
| `xlate.fault.<i\|d>.<priv>`, `xlate.drop.<i\|d>.<flush\|redirect\|pte_retry>` | Walk outcomes; each accepted walk fills, faults or drops. |
| `xlate.flush.<form>[.lost_i\|.lost_d]`, `xlate.flush.lost` | Flushes by form (`sfence_all`, `sfence_addr`, `sfence_asid`, `sfence_addr_asid`, `satp_write`, `satp_read`), entries dropped, histogram. |

The summary's `translation_causes` holds these tables, miss-cause shares and
charged cycles per fill (I: `XLATE_ITLB`; D: `XLATE_DWALK + XLATE_REPLAY + XLATE_HELD`);
`frontend_causes` holds the `fe.*` splits.

## Phases

[`cfg/perf.json`](../../../../src/nand2linux/cfg/perf.json) owns the table. A
phase is entered at the first retirement of a pinned kernel symbol (checked
against the pinned `vmlinux`) or a UART marker, only forward; the triggering
cycle counts in the old phase: 0 firmware, 1 linux_early (`_start`), 2 mm_init
(`paging_init`), 3 kernel_setup (`sched_init`), 4 kernel_init (`rest_init`),
5 initramfs (`do_populate_rootfs`), 6 user_init (`free_initmem`), 7 shell (first
prompt; seven oracle commands), 15 warmup. Banks add exactly to the run.

## Snapshots and tiers

| Step | Contract |
| --- | --- |
| Capture | At the first clean boundary after a request, `n2l_perf_snapshot.svh` writes next PC, privilege, GPRs, all CSRs, PMON, CLINT, PLIC, UART and memory (SDRAM storage plus, in age order, the in-flight SDRAM write, MC write buffer and dirty D-cache lines). Clean: Q103..Q105 empty, no hold or replay kill, no atomic sequence, idle D-cache pipe and TQ with no fill, idle UART, no PLIC source pending or claimed, non-machine privilege. |
| Restore | Under reset the loader applies records and a [perf_snapshot.py](../../../../src/nand2linux/dv/performance/perf_snapshot.py) stub in the DT-reserved (`no-map`) 4 KiB window at the `0x8000_0000` vector; the stub restores devices and CSRs (minstret continuous), x1..x31 and `mret`s to the snapshot privilege and PC (so `mepc`, `mstatus.MPP/MPIE/MPRV` are dead). Caches, TLBs, buffers start cold. |
| Continuity | The first restored clean boundary equals the snapshot except dead fields and free-running mcycle, mtime, LFSR and PMON; the gate runs the workload on and passes the shell oracle over console prefix plus restored output. |
| Identity | Image, workload, phase table and memory hash; mismatched sets are rejected. Snapshots are architectural, reused by RTL/configuration A/B, regenerated under `workdir/`, never committed. |

| Tier | Work | Reference-host contract |
| --- | --- | --- |
| Long | Reset boot, all phases, seven commands, oracle; snapshots every 3 M cycles from phase 1, at phase entries and after the prompt (0..5) | About 30–60 minutes |
| Standard | 18 windows over phases 1..7 by Long instruction share (`windows_total` 16, ≥ 1 per phase), each 0.4 M warmup + 1.6 M measured instructions | ≤ 10 minutes at 4 jobs (about 20 at 2) |
| Fast | 11 windows (one each linux_early, mm_init, kernel_setup; two each kernel_init, initramfs, user_init, shell), each 0.25 M + 0.5 M | About 2 minutes at 4 jobs (4–5 at 2) |

The reference host is the 16-CPU, 7.6 GiB WSL2 build host. A window tier
compiles once and runs every window on that simulator (`n2l_perf_job.py`).
Parallelism ≤ `HOST_SIM_LIMIT` (2 on the shared host; `--jobs` lowers it) and
≤ what `MemAvailable` holds at 256 MiB per window above a 1.5 GiB reserve
(refusing below one); a window peaks near 112 MiB. A wall bound kills each
job's process groups; nothing retries. Long runs alone; `calibrate` runs Long
16 KiB, Long 4 KiB, then each tier. Windows switch from warmup to the snapshot
phase at exact retirement counts; estimates weight phase CPI by Long's
instruction shares; firmware (machine mode) is Long-only.

Known limits: Fast's two initramfs and user_init windows under-sample Long's
D-miss bursts, so its top-three ranking differs there (reported as a failed
check, not tuned away); cold-cache warmup bias inflates window miss rates, so
conclusions, not magnitudes, are compared.

## Run identity and artifacts

`src/nand2linux/tools/n2l_perf.py` writes under the worktree `workdir/`:

| Artifact | Content |
| --- | --- |
| `run.json` (`n2l-perf-run/1`) | Git SHA and dirty state, simulator/Python versions, seed, profile, composition, clock, cache geometry, line width, TQ depths, retained lines/owners, MC queues/policy, SDRAM timing, firmware/kernel/DTB/memory hashes, rootfs/`vmlinux` identity, workload and phase-table hashes, tier/windows, host CPUs; per job return code, wall time, peak memory (tree, simulator, per process) and raw facts |
| `summary.json` (`n2l-perf-summary/2`) | Per phase, total and weighted: cycles, retirements, IPC/CPI, CPI classes/groups, ranked stall groups, rates, `mpki`, occupancies (capacity, mean, max, empty/partial/full), backpressure and chain shares, translation/front-end causes, histograms (p50/p95/p99), phase spans, checks, signatures, `run` |
| `jobs/*/…/perf_counters.txt` | Raw telemetry |
| `events.bin`, `retire.bin` | Optional streams |
| `snapshots/` | Long only: `snap_<n>.{state,mem,console,stub,json}`, `index.json` |

Consumers fail on an unknown summary version; new metrics get new keys.
Version 1 summaries still compare, missing metrics as absent.

**Consistency.** Per phase: CPI classes equal cycles; each occupancy histogram
has one sample per cycle; tracker mismatches zero; each `xlate.*`,
`xlate.priv.*` and `fe.*` split equals its class. Per job: accepted walks equal
fills + faults + drops, up to one walk in flight per counting edge. From reset:
monitor totals equal the SoC DV and SDRAM-model counters; retirements plus trap
records equal the retirement count; MC grants, ACTIVATEs and column commands
agree except one operation caught at the dump (`in_flight_at_dump`); data beats
equal `identity.sdram_timing.SDRAM_BURST_BEATS` per column command up to one
operation per cutoff or window edge (scaled by BL; a standalone trace needs
`--burst-beats`). `summarize` recomputes everything from raw counters; a failed
check fails the run.

## Qualified evidence reuse

Complete Fast/Standard runs carry receipt `n2l-perf-measurement/2` (the
development-only `/1` is rejected, never upgraded; partial `--phase`
diagnostics never become records). It enables version 3
[history records](../../../perf-history/README.md#the-rule-nand2linux-prs)
without changing tiers; the original #392 120/600/900-second goals are not met
([study](studies/392.md)).

| Element | Rule |
| --- | --- |
| Source closure | `n2l_perf_identity.py` lists the audited runtime dependencies: registry (defaults, parameters), every HDL source and literal include (nonliteral or missing fail), orchestration, child runner, driver, snapshot encoder (with the Doom encoder), report/trace/history helpers, image contract, shared builder/adapter/history, package initializers, software sources, tool pins. A new dependency joins the list in the same change; changing the owner invalidates older reuse. The validator derives the closure from Git at both revisions, never from a receipt. |
| Imports | Local Python imports (child test module, relative subpackages, initializers) are followed; unresolved relative, unqualified external and dynamic import/exec/eval refuse. External imports are stdlib roots or byte-qualified distributions; nonempty `runtime_inputs` refuse. |
| Counter consumers | Donut full-proof and runtime-capture entrypoints, their PMON DV modules and the raw-counter probe are explicit consumers ([counter DV](../pmon/DV.md#source-qualified-runtime-capture-integration)); generated scripts are never admitted by renaming, preflight subprocess or stamp retrofit. |
| Host | Same-host, non-hermetic: hostname, OS/kernel, architecture and libc join the identity; any known runtime update invalidates reuse; `LD_*`, `DYLD_*`, `GLIBC_TUNABLES` are rejected (`LD_LIBRARY_PATH` unset). Forwarded records keep the original host and tools. |
| Run admission | Fingerprints Python/compiler/make/Verilator, Verilator includes, cocotb and validation dependencies, the find_libpython runtime and environment, the executable, image inputs and each snapshot's index, JSON, memory, stub and console (`measurement-inputs.json`), rechecked after the run. Cocotb/GPI hooks, seed overrides, `LIBPYTHON_LOC`, sim prefix/suffix, GUI/WAVES and `LD_PRELOAD` are refused. Loaded non-stdlib modules must belong to installed distributions whose `Requires-Dist` graph is closed transitively with marker/version checks; their files are hashed. `measurement-identity.json` stays local; records keep aggregate hashes. All of this counts in `host_wall_seconds`; cold compilation is included and `--build-dir` reuse reported apart. |
| Build stamps | `n2l-perf-build/2` binds executable, tools/options and closure; legacy stamps are untrusted; dependencies are checked before and after compilation. |
| Comparisons | Unknown/missing qualification, changed work or seed, and mixed qualified/legacy comparisons are rejected; re-summarizing a qualified run is refused; same-work comparison checks all snapshot input bytes and tools. The receipt is reviewed provenance, not a cryptographic attestation. |

## Optional streams

Off by default, written only while counting, capped by `--trace-limit` per
stream (drops counted; a capped stream is reported truncated). Enabling them
changes no counter, histogram or signature (`n2l_perf.py equivalence`).

- `events.bin`: 16-byte records, read by
  [`n2l_perf_trace.py`](../../../../src/nand2linux/tools/n2l_perf_trace.py)
  (lifetimes, row reuse, fence/redirect summaries, replay of the window's
  I-cache hits and fetch latency against counters) and
  `n2l_perf_report.miss_lifetimes` (miss, enqueue, grant, response, resume).
- `retire.bin`: 20-byte records (cycle, PC, instruction,
  privilege/trap/memory/phase flags, address), decoded by `decode_retire`.

A user_init window produces about 2.9 M records (46 MB) per million
instructions; a 750,000-instruction Fast window needs `--trace-limit 4000000`
(default 1,000,000). The optional [#354 probe](studies/354.md#method-calibration-and-limits)
is accepted only when native counters and signatures match, FE origins match
every sub-tag and the four-line replay has zero mismatch.

### Trace record schema

Four little-endian words: cycle low 32 bits,
`{type[31:24], phase[23:20], 4'b0, id[15:0]}`, address, aux. Types follow
`n2l_perf_pkg::t_event` and are append-only.

| Type | id | address | aux |
| --- | --- | --- | --- |
| `ibuf_miss` (1) | I-cache owner | fetch line | 0 |
| `ic_hit`, `ic_miss` (2, 3) | 0 | line | 0 |
| `ic_refill` (4) | 1 if prefetch | line | 0 |
| `pf_issue`, `pf_use` (5, 6) | 0 | line | 0 |
| `pf_evict_unused` (7) | retained slot | line | 0 |
| `tlb_miss` (8) | 0 fetch, 1 data | fetch VA or 0 | 0 |
| `walk_start` (9) / `walk_end` (10) | 1 fetch / 0 | 0 | 0 / last walker state |
| `dc_miss` (11) | requester tag | line | 1 for a store |
| `tq_alloc` (12) / `tq_free` (13) | TQ entry | line / 0 | read/write indications / 0 |
| `mc_enq` (14) | `{owner[15:8]` (1 fetch, 2 data, 3 fill)`, 5'b0, id[2:0]}` | line | fetch: `[31]` demand, `[30]` speculative, `[1:0]` queue count; fill: queue count |
| `mc_grant` (15) | `{6'b0, write, fill, data, fetch, 3'b0, id}` | line | write-buffer count |
| `mc_done` (16) | `{6'b0, owner[9:8], 5'b0, id}` | line | 0 |
| `sdram_cmd` (17) | `{5'b0, {RAS_N, CAS_N, WE_N}[10:8], 6'b0, bank[1:0]}` | pin address (row for ACT) | 0 |
| `cpu_resume` (18) | 0 | held line | blocked cycles |
| `phase` (19) | new phase | 0 | previous phase |
| `fetch_redirect` (20) | `{11'b0, predict, refetch, trap, branch target, debug reset}` | target PC | 0 |
| `ic_promote` (21) | I-cache owner | line | 0 |
| `fence_i` (22) | 0 at refetch redirect, 1 at refetched retirement | D evictions | I invalidations |
| `tlb_ref` (23) | `{10'b0, priv[5:4], 1'b0, megapage hit, hit, side}` | VPN << 12 | 0 |
| `tlb_fill` (24) | `{13'b0, G, megapage, side}` | virtual page | PPN |
| `tlb_flush` (25) | form 0..5 (`sfence_all`, `sfence_addr`, `sfence_asid`, `sfence_addr_asid`, `satp_write`, `satp_read`) | rs1 | rs2 |

A `tlb_ref` is a counted lookup whose page differs from the side's previous
recorded page (or the first after a flush), so LRU and round-robin replay exactly
([`n2l_tlb_sweep.py`](../../../../src/nand2linux/tools/perf_models/n2l_tlb_sweep.py)).
Fetch demand/speculative bits derive from the issuing owner. SDRAM commands
between grants belong to the earlier grant (a same-cycle command belongs to the
operation being closed; one before the stream is an unattributed edge command).
A read's first data is its column command plus `SDRAM_READ_CAPTURE`, its last
BL-1 controller cycles later. Requests without a traced enqueue are
`pre_window`; a traced enqueue answered without grant is a write-buffer
forward. A window replay reproduces I-cache demand hits and misses exactly and
the latency histogram except window-edge requests.

## Comparison and convergence

`compare A B` refuses different work (image, workload, tier, windows or phase
table; `--allow-profile-change` admits a configuration A/B) and reports per
phase IPC/CPI, key rates, CPI-group deltas, IPC direction and the retirement
difference (Linux is timer-driven). `convergence --long --standard --fast
[--ab-long --ab-standard --ab-fast]` reports per phase each metric's difference
from Long, dominant and top-three stall groups, histogram total-variation and
p50/p95, and the weighted run. Tiers are representative when they match Long's
dominant stall group per phase and weighted, and the A/B IPC direction per phase
and overall. Groups within 10 % of Long's top CPI are ties; phases under 2 % of
windowed instructions (linux_early, kernel_setup) do not gate.

Directed microbenchmarks stay separate (`dv/performance/pipeline_compare.py`,
`pipeline_fetch_metrics.py`, `store_miss_compare.py`, `store_miss_events.py`,
`dv/platform/test_vipt_ipc.py`, `dv/performance/test_donut_cpu.py`): exact
single-mechanism checks with the same PMON semantics.

## Using the regression as evidence

1. Run Long once per image (`run --tier long --out workdir/perf/long`) and
   reuse its snapshots for every candidate of that image, workload and phase
   table.
2. Run Standard (Fast to iterate) on base and candidate from the same
   snapshots and `compare`; cite both `summary.json` identities, per-phase IPC
   direction, explaining CPI-group deltas and relevant occupancy, backpressure
   and chain shares.
3. For material decisions confirm with Long both sides and attach
   `convergence`; recalibrate when image, workload, simulator or configuration
   changes materially.
4. Report simulation, Quartus and board evidence in separate columns.
5. Commit the PR's Fast record to [performance history](../../../perf-history/README.md)
   (`n2l_perf.py record`, then `validate-records`; fit and board with
   `record-hw`; `history` prints the trend).
6. Record study tables, options and decisions in a study page and the
   [decision log](decisions.md), with models under
   [`perf_models/`](../../../../src/nand2linux/tools/perf_models/)
   ([agent-flow](../../../../.agents/skills/agent-flow/SKILL.md) owns the rule).
