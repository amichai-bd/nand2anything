# nand2linux simulation performance-analysis regression

This page owns the simulation performance-analysis contract: what the
telemetry observes, how runs are tiered and identified, the artifact schemas,
and how a performance issue runs the regression and cites its evidence. The
[DV plan](DV.md) owns how the monitors themselves are verified. The
[performance roadmap](../performance-roadmap.md) owns which optimizations are
pursued; this regression only measures. Board IPC and physical PMON intervals
are separate evidence ([PMON](../pmon/HAS.md)); a simulation result here is
never a board result.

The regression is observability only. It changes no RTL behavior, geometry,
queue depth, arbitration, prefetch, TLB/MMU or SDRAM policy. Every probe is a
read-only hierarchical observation in a simulation-only composition, and the
architectural snapshot machinery touches only the SDRAM model backdoor and the
device-tree-reserved boot window.

## Composition

`n2l_perf_fixture` ([source](../../../../src/nand2linux/dv/performance/n2l_perf_fixture.sv))
wraps the unchanged `n2l_halt_fixture` closure: `n2l_soc` with caches over the
pin-level SDRAM model, boot ROM overlay disabled, image preloaded. CPU/MC,
caches and peripherals run at 25 MHz; SDRAM controller/IO run at 100 MHz and
the device clock runs at 100 MHz nominally -3 ns relative to the controller.
The [platform HAS](../platform/HAS.md) and
[DE2-115 clock table](../fpga/DE2-115.md#board-facts) own the clock contract.
It adds passive monitors, a phase register, signatures, the snapshot capture
and restore loader, and the optional streams. `TELEMETRY = 0` builds the same
closure without any monitor (registry target `n2l_perf_linux_off`); the
smallest (4 KiB) cache geometry is the explicit 64-set 4-way override of both
sides (`ICACHE_/DCACHE_SET_ADRS_WIDTH = 6`, `ICACHE_/DCACHE_WAY_WIDTH = 2`,
target `n2l_perf_linux_4k`), used as a configuration A/B. Every geometry
override states both the set and the way width, so a package default change
never silently alters a profile.

Monitors accumulate exact 64-bit counters and histogram bins per phase bank in
memory and write `perf_counters.txt` once, on a dump request: no per-cycle text
or JSON is produced in the default path. Duplicate names written by per-entry
instances add. Line forms (order-independent):

| Line | Meaning |
| --- | --- |
| `C name phase count` | event or cycle counter |
| `K name lin\|log2 bins` | histogram kind: linear bins hold `min(v, bins-1)`; log2 bin `k` holds `[2^(k-1), 2^k-1]`, bin 0 holds 0 |
| `H name phase bin count` | nonzero histogram bin |
| `S name phase samples sum max` | histogram sample count, exact sum and maximum |
| `P phase cycle instret` | entry cycle and retired count of a phase |
| `G name count hash` | architectural signature |
| `R name value` | SoC/SDRAM-model DV counter used as an independent oracle |
| `T stream written dropped` | optional stream record counts |

## Telemetry groups

The [monitor sources](../../../../src/nand2linux/dv/performance/) name every
counter. Groups and their key observations:

| Group | Observations |
| --- | --- |
| CPU/pipeline | All 35 [PMON](../pmon/HAS.md) event sources concurrently (`pmon.*`, catalog semantics), privilege splits of cycles and retirement, replays, refetches, trap-cause histogram (exceptions 0..15, interrupts 16..31) |
| Exclusive CPI | One class per cycle (next section) and its causality sub-tag |
| Retained fetch buffer | Qualified fetches, buffer hits/misses, hit-slot histogram, valid-line occupancy, insertions, evictions, evicted-before-use, words used per evicted line, redirect-target hit/miss, fetch-wait runs |
| I-cache | Demand lookups/hits/misses, refills, D-cache probe issue/hit (always 0 since the probe was removed, #242; kept for history), far reads (sequential and recently re-requested shares), fence.i, demand blocked by owner credits or cache/TQ admission, per-set miss histogram, demand and prefetch owner lifetimes, owner and I-TQ occupancy |
| Branch prediction | `bpred.*`: fetch-stage BTB predictions followed, decode-stage predictions, decode stale-entry refetches, resolved transfers and taken transfers, correctly predicted taken transfers, target and direction mispredicts, unpredicted taken transfers ([platform MAS](../platform/MAS.md#branch-prediction)) |
| Instruction prefetch | All speculative lookups (original memory-prefetch plus extra hit-only offers): issued, cache hit, refill required, completed, inserted, consumed, promoted to demand while outstanding, evicted or invalidated unused, unused at cutoff, demand cycles behind committed speculation |
| D-cache | Read/write lookups, hits and misses (core and PTE), misses merged into a fill in flight, refills, dirty writebacks, same-line merges, store-to-load forwards, warm and probe lookups, per-set misses, fill sequential/re-request shares, blocking read-hold and store-quota run lengths, fence.i cleans with their busy cycles and write-backs |
| D-TQ / fill machinery | Entry occupancy 0..8, free-after-lookup, pending store lines, entries waiting for fill, fill owners, fill offer queue, entry and store-miss lifetimes, fill latency (MC acceptance to response) |
| Admission | D-cache Q102 refusal cycles split by the first refusing term (pipeline credit, meaning the [back-to-back admission](../platform/MAS.md#back-to-back-admission) term, then TQ not ready, TQ free, miss hold, store hold, fill drain, atomic warm) |
| Backpressure boundaries | Per boundary: valid, accepted, idle-ready, blocked cycles and blocked-run histogram for CPU fetch→I-cache, CPU→D-cache, I-cache probe→D-cache (retired by #242, kept at 0), I-cache→MC fetch, D-cache→MC fill, aux data→MC, MC→SDRAM |
| Memory controller | Enqueue per class, grants per class (urgent writes separately), full-line write-buffer forwards, posted line/word writes, merges, per-class waiting cycles, in-flight read/write, idle-with-work, refresh vs busy SDRAM refusal, queue occupancies (fetch 2, fill 5, data 1, write buffer 4, outstanding reads), per-class queue wait and end-to-end latency, read and write service |
| SDRAM | Pin command counts (NOP, READ, WRITE, ACTIVATE, PRECHARGE, REFRESH, MODE), activate bank and row histograms, row relation of each activate to the bank's previous row (same, conflict, first: the open-row opportunity of the current closed-row controller), same row with no REFRESH since the bank's previous activate, read/write turnarounds, sequencer idle/timing/data/refresh cycles, DQ data beats (a WRITE's BL beats from its command, a READ's BL beats from READ + read capture; BL is the recorded SDRAM_BURST_BEATS) and the cycles without a beat while the memory controller holds legal work, request-to-first-data latency |
| TLB/MMU | PMON TLB/walk events, fetch vs data walks, PTE1/PTE0/evaluation cycles, megapage vs 4 KiB leaves, faults, dropped walks, walk latency by side, PTE read misses, translation CPI share; the translation causes below (walker-state split of every XLATE cycle, misses by cause and privilege, walk outcomes, flushes by form and the entries they drop) |
| Stall causality | Chain stage of every CPU-visible memory stall cycle (below) and blocking overlap |
| Locality | Sequential and recently re-requested line shares (32-line history), per-set miss histograms, words used per fetched line |

Useful-versus-transferred D-side bytes and reuse distance are not observed:
they need per-line address state the default path does not keep. The optional
event stream carries line addresses for offline reuse analysis instead.

The fixed two-slot extra-ahead mechanism additionally reports `ahead.lookup`,
`ahead.hit`, `ahead.drop_miss`, `ahead.consumed`, `ahead.to_retained` and
`ahead.lines` occupancy. These separate hit-only issue/drop cost from unchanged
MC traffic, and direct ahead deliveries from retained residency. Retained slot
histograms/occupancy cover all eight product entries. The offline reader binds retained
occupancy capacity to `identity.cache.retained_fetch_lines`: 4 for a recorded
historical source and 8 for the current product/control. Observed retained
occupancy without a positive integer source capacity is refused; a histogram
maximum cannot supply that identity. Counter-only input without the retained
probe leaves its capacity unknown. Historical four-entry
runs keep their recorded geometry; candidate execution is measured independently.

## Exclusive CPI stack

`n2l_perf_cpi` assigns every enabled cycle exactly one class (`CPI_*` in
[n2l_perf_pkg](../../../../src/nand2linux/dv/performance/n2l_perf_pkg.sv)). It
tracks bubble provenance: each Q101..Q105 slot carries a tag, valid for an
instruction or the cause that created the bubble, and tags advance with exactly
the enables and kills of the n2l_ctrl/n2l_if slot registers. A frozen pipe is
`CPI_DCACHE_MISS`, `CPI_STORE_QUOTA` or `CPI_HALTED`; a Q105 instruction is
`CPI_RETIRE` or `CPI_TRAP_RETIRE`; otherwise the cycle takes the Q105 bubble's
tag. Bubble causes, in priority: fetch (I-TLB walk, then the fetch owner state:
L1 lookup, D-cache probe, memory, not yet admitted, fence.i, uncached), redirects
(replay refetch, trap/xret, taken branch, serializing refetch), Q102 stalls
(load-use, counter CSR, interrupt settle, guard, mul/div, data walk, held
translation, atomic, D-cache admission, wfi) and Q103 replays (D-TLB miss or
other). Classes sum to cycles by construction; the tracker checks every cycle
that each tag is valid exactly when the mirrored RTL valid bit is set
(`cpi.tracker_mismatch` must be zero). Offline groups are retire, trap,
frontend, translation, dcache_miss, mem_admission, load_use, muldiv, atomic,
redirect, serialize, idle, halted and other. PMON wait events overlap and are
never summed; the exclusive stack is the only additive cycle partition.

A bubble also carries a 4-bit causality sub-tag captured when it is created:
the chain stage of a front-end memory wait, the I-side admission condition of
an `FE_ADMIT` bubble, the cache-pipe stage of an `FE_L1` bubble, the walker
state of a translation bubble ([Translation causes](#translation-causes)) and
the D-cache admission reason of an admission stall; a frozen D-miss uses the
current stage. `FE_ADMIT` sub-tags (`fe.admit.*`): `issue` (the demand lookup
is issued that cycle), `full_spec`/`full_demand` (both I-side owners busy, with
or without a speculative owner), `cache_not_ready`, `tq`, `no_need`,
`invalidate`, `other`. `FE_L1` sub-tags (`fe.l1.*`): the owner's lookup in Q2
(`q2_demand`, `q2_prefetch`), the Q3 cycle that detects its miss
(`q3_miss_demand`, `q3_miss_prefetch`), another Q3 cycle (`q3_other`) or not in
the cache pipe (`lookup_other`). Every 4-bit code has a counter name, so each
split sums exactly to its class per phase. The chain stage of the
critical line is: offered but not accepted by the MC, queued in the MC behind a
write, behind another read, behind refresh/held decision, waiting arbitration,
in SDRAM service, or returning/installing. `chain.*` shares therefore attribute
CPU-visible stall cycles to their downstream limiter, e.g. CPU load stalled →
fill in SDRAM service, or CPU fetch stalled → MC queue behind a write.

## Translation causes

`n2l_perf_xlate` ([source](../../../../src/nand2linux/dv/performance/n2l_perf_xlate.sv))
explains the translation group (#316). It observes `n2l_mmu`, both `n2l_tlb`
instances and `n2l_ctrl` read-only.

**Charged walker split (`xlate.<class>.<sub>`, exact).** The sub-tag of an
`XLATE_ITLB`, `XLATE_DWALK` or `XLATE_HELD` bubble is the state of the walk it
waits on when the bubble is created: `pte1_read`, `pte1_wait`, `pte1_check`,
`pte1_eval`, `pte0_wait`, `pte0_check`, `pte0_eval` (`t_mmu_state`), `accept`
(the walk is accepted that cycle), or why it has not started. For the fetch
side (`itlb`) that is the wait before `PTE1_READ`: `busy_data_walk` (the walker
serves the data side), `drain` (an older slot or data access is still in the
pipe: n2l_ctrl grants a fetch walk only when no data access can reach the bus),
`dcache_busy`, or `not_granted` (another grant term). For `dwalk` it is
`busy_fetch_walk` or `not_started`; for `held` (lr/sc/amo) `busy_fetch_walk` or
the held-slot state `xs_capture`, `xs_lookup`, `xs_walk_wait`, `xs_result`.
`XLATE_REPLAY` bubbles are tagged by where the D-TLB-miss replay made them:
`slot` (the replayed Q103 slot), `refetch` (the redirect bubble at Q101) or
`killed` (a younger Q102/Q103 slot). `xlate.priv.<class>.<u|s|m>` splits the
same cycles by the privilege current when they are charged. Both splits sum
exactly to `cpi.CPI_XLATE_<class>` per phase.

**Misses by cause (`xlate.miss.<i|d>.<cause>.<priv>`).** A shadow history per
TLB records how each translation last left it: evicted by a round-robin fill
(`capacity`), dropped by an overlapping megapage fill (`overlap`), or flushed
by `sfence.vma`, a satp write or a satp read (`sfence`, `satp_write`,
`satp_read`; n2l flushes both TLBs on every satp access). Each walk that fills
is classified by its page's history (a megapage by its 4 MiB region); a page
never present since reset or restore is `cold`. The privilege is the one the
walk was accepted in (the effective data privilege for a data walk).

**Walk outcomes.** `xlate.fault.<i|d>.<priv>` counts walks that end in a page
or access fault; `xlate.drop.<i|d>.<flush|redirect|pte_retry>` walks dropped
in flight. Every accepted walk (`mmu.walk.fetch`/`mmu.walk.data`) fills,
faults or is dropped.

**Flushes.** `xlate.flush.<form>` counts flushes by form (`sfence_all` x0/x0,
`sfence_addr` rs1 only, `sfence_asid` rs2 only, `sfence_addr_asid`,
`satp_write`, `satp_read`), `xlate.flush.<form>.lost_i/lost_d` the valid I/D
entries they drop, and `xlate.flush.lost` the histogram of entries dropped per
flush.

The summary's per-phase `translation_causes` block holds these tables, each
side's miss-cause shares, and the charged cycles per fill (I: `XLATE_ITLB`; D:
`XLATE_DWALK + XLATE_REPLAY + XLATE_HELD`), the first-order cost of one avoided
walk. `frontend_causes` holds the `fe.admit.*` and `fe.l1.*` splits.

## Phases

[`cfg/perf.json`](../../../../src/nand2linux/cfg/perf.json) owns the phase
table. A phase is entered at the first retirement of a pinned kernel symbol
(PCs checked against the pinned `vmlinux`) or at a UART marker; only a later
phase is entered. Phases: 0 firmware (reset stub, OpenSBI), 1 linux_early
(`_start`), 2 mm_init (`paging_init`), 3 kernel_setup (`sched_init`),
4 kernel_init (`rest_init`), 5 initramfs (`do_populate_rootfs`), 6 user_init
(`free_initmem`), 7 shell (first prompt; the seven shell oracle commands) and
15 warmup. The triggering cycle counts in the old phase. Every counter and
histogram has a bank per phase, so per-phase results add exactly to the run.

## Snapshots and tiers

Fast and Standard cannot reach later boot phases from reset within their budget,
and truncating at an arbitrary boot point is not representative. They restore
**architectural snapshots** captured by a Long run instead:

- **Capture.** At the first clean boundary after a request, `n2l_perf_snapshot.svh`
  writes the PC of the next instruction, privilege, GPRs, all CSR state, PMON
  selectors/counts, CLINT, PLIC and UART registers, and memory: SDRAM model
  storage plus, in age order, the in-flight SDRAM write, MC write-buffer entries
  and dirty D-cache lines. A clean boundary has Q103..Q105 empty, no hold or
  replay kill, no atomic sequence, an idle D-cache pipeline and TQ with no fill
  in flight, an idle UART, no PLIC source pending or claimed, and a
  non-machine privilege; no younger side effect has then landed.
- **Restore.** Under reset the loader applies the snapshot records and a stub
  generated by [perf_snapshot.py](../../../../src/nand2linux/dv/performance/perf_snapshot.py)
  into the 4 KiB boot window at the 0x8000_0000 reset vector, which the device
  tree reserves (`no-map`) so Linux never uses it. The machine-mode stub restores
  devices, CSRs (minstret exactly continuous), loads x1..x31 and executes `mret`
  into the snapshot privilege and PC. Because that privilege is never machine,
  `mepc` and `mstatus.MPP/MPIE/MPRV` are architecturally dead and mret's values
  replace them. Caches, TLBs, fetch buffer and queues start cold.
- **Continuity.** The first clean restored boundary is dumped and compared:
  every restored field must equal the snapshot except the dead fields and the
  free-running mcycle, mtime, LFSR and PMON counts (bounded by the stub's few
  thousand cold cycles). The restore gate also runs the rest of the workload to
  completion and passes the unchanged shell oracle over the console prefix plus
  the restored output.
- **Identity.** A snapshot carries the image, workload and phase-table identity
  and its memory hash; a window tier rejects a mismatched set. Snapshots are
  architectural, so an RTL or configuration A/B reuses the same set. A Long run
  regenerates them under `workdir/`; they are never committed.

| Tier | Work | Contract on the reference host |
| --- | --- | --- |
| Long (calibration) | Reset boot, all phases, seven commands, oracle; captures periodic (every 3 M cycles from phase 1), phase-entry and after-prompt (0..5) snapshots | Rare calibration, about 30-60 minutes; host wall time recorded |
| Standard | 18 windows split over phases 1..7 by Long instruction share (`windows_total` 16, at least one per phase), each 0.4 M warmup + 1.6 M measured retired instructions | At most 10 minutes at 4 jobs (about 20 at the 2-job host budget) |
| Fast | 11 windows (one each in linux_early, mm_init, kernel_setup; two each in kernel_init, initramfs, user_init, shell), each 0.25 M warmup + 0.5 M measured retired instructions | About 2 minutes at 4 jobs (about 4-5 at the 2-job host budget) |

The reference host is the project's 16-CPU, 7.6 GiB WSL2 build host. A window
tier compiles its target once through the builder, then runs every window on
that one compiled simulator (`n2l_perf_job.py`): no window compiles, so window
batches never overlap a compile. Parallelism defaults to, and never exceeds,
the host simulator budget (`HOST_SIM_LIMIT`, two on the shared WSL host; `--jobs`
lowers it), and is further limited to what `MemAvailable` holds at a
256 MiB per-window allowance above a 1.5 GiB reserve; the tool refuses to
start below one window. A window's simulator peaks near 112 MiB resident.
`run.json` records each job's peak resident memory (whole process tree,
simulator, and per process name), host wall time and the parallelism used.
A wall-clock bound terminates, then kills, every process group of the job's
tree; nothing is retried. Long runs one simulator and is never run alongside
another tier; `calibrate` runs Long 16 KiB, then Long 4 KiB, then each tier.
Host load changes wall time but never cycle counts: compare tiers by the
recorded per-instruction simulator cost when the host was shared.

The pin-level SDRAM model keeps a dense 64 MiB halfword array plus a 4 MiB
written bitmap (unchanged read, poison and backdoor semantics); a loaded Linux
image no longer costs a per-halfword tree node, which had made each simulator
about 0.6 GiB.
Windows are instruction-defined: the fixture switches from the warmup bank to
the snapshot phase and stops counting at exact retirement counts. A window
tier's whole-run estimate weights each phase's CPI by the Long run's phase
instruction share. Firmware runs in machine mode, so it has no snapshot; it is
measured only by Long and excluded from window estimates.

**Known limitation: phase-internal bursts.** A few short windows can miss
bursts that dominate a stall group within a long phase. Fast's two
initramfs and two user_init windows under-sample Long's D-cache miss bursts,
so Fast's top-three stall ranking differs from Long's there, while its
dominant stall group matches; Standard's larger, weight-allocated sample
matches both. The convergence report states this check as failed; it is
not tuned away.

**Cold-cache warmup bias.** Each window retires its warmup instructions in
phase 15 before measuring, but residual cold-start misses still bias window
miss rates, fetch waits and memory stall shares upward relative to the
continuous Long run. Conclusions are therefore compared, not raw magnitudes.

## Run identity and artifacts

`src/nand2linux/tools/n2l_perf.py` ([source](../../../../src/nand2linux/tools/n2l_perf.py))
writes each run directory below the worktree `workdir/`:

| Artifact | Content |
| --- | --- |
| `run.json` (`n2l-perf-run/1`) | Identity: git SHA and dirty state, simulator and Python versions, seed, profile, board composition, 25 MHz clock, cache geometry, line width, I/D TQ depths, retained lines and owners, MC queue depths and policy, SDRAM timing, firmware/kernel/DTB/memory hashes, rootfs and `vmlinux` identity, workload commands and hash, phase-table hash, tier and window selection; host CPU count; per-job return code, host wall time and raw run facts (phase stamps, captures, total cycles and retirements, UART hash, simulator wall time) |
| `summary.json` (`n2l-perf-summary/2`) | Per phase, total and weighted total: cycles, retirements, IPC/CPI, CPI classes and groups (cycles, shares, CPI contribution), dominant and ranked stall groups, every group's rates, misses per kilo-instruction (`mpki`), occupancies (capacity, mean, max, empty/partial/full shares), backpressure shares and chain shares, translation and front-end causes; histograms with bins, mean, max and p50/p95/p99; phase entries and spans; consistency checks; signatures; `run` (tier, host wall time, host facts, job count, pass) |
| `jobs/*/…/perf_counters.txt` | Raw telemetry |
| `events.bin`, `retire.bin` | Optional streams, below |
| `snapshots/` | Long only: `snap_<n>.{state,mem,console,stub,json}` and `index.json` with phase weights |

The summary schema is versioned; consumers fail on an unknown version. New
metrics are added under new keys; an existing key keeps its meaning. Version 2
adds `translation_causes` and `frontend_causes`; `compare`, `convergence` and
the history record still read version 1 summaries, whose missing metrics
compare as absent.

**Consistency.** Every summary carries conservation checks: CPI classes equal
cycles per phase, every occupancy histogram has one sample per cycle, zero
tracker mismatches and, for runs counted from reset, monitor totals equal the
SoC's own DV counters and the SDRAM model's command counters (fetch qualified,
demand lookups, refills, prefetch fills and hits, probe hits, fetch waits,
fence.i, evictions, D refills, MC grants and posted writes, refreshes, reads,
writes), retirements plus trap records equal the retirement count, and MC grants,
SDRAM ACTIVATEs and column commands agree except for the one operation the
controller serves at a time, which a dump cutoff may catch granted but not yet
activated or activated but not yet column-commanded (reported as
`in_flight_at_dump`). SDRAM data beats must equal the recorded `identity.sdram_timing.SDRAM_BURST_BEATS` per column command, up
to one operation at a reset-run cutoff or one operation per window edge.
The edge allowance scales with the recorded burst length; BL4 does not
inherit the larger BL8 allowance. Offline trace lifetime analysis reads the
same run identity; a standalone trace without it requires `--burst-beats`. A run with the translation monitor
also checks, per phase, that each `xlate.<class>.*`, `xlate.priv.<class>.*`
and `fe.<admit|l1>.*` split sums exactly to its class, and per job that each
side's accepted walks equal its fills, faults and drops up to one walk in
flight at each counting edge. `summarize` recomputes every check and the run's pass from
the raw counters. A failed check fails the run.

## Qualified evidence reuse

New complete Fast/Standard runs carry `n2l-perf-measurement/2`;
the development-only `/1` receipt omitted executed external package dependencies
and is rejected, never upgraded post hoc; partial
`--phase` diagnostics cannot become performance records. Fast11 and Standard18
selection/warmup/work sizes are unchanged. This receipt enables version 3
[history records](../../../perf-history/README.md#the-rule-nand2linux-prs), not
new or shorter performance tiers. The original #392 WSL 120/600/900-second
budgets are not achieved by the bounded implementation; its
[study](studies/392.md) records the scope and measured outcome.

`n2l_perf_identity.py` owns the explicit audited runtime dependency list. It
covers the selected registry (including defaults/parameters), every declared
HDL source and recursively resolved literal include, performance orchestration,
child runner, driver, snapshot encoder (including the Doom instruction encoder),
report/trace/history helpers, image contract, shared builder/adapter/history,
package initializers, software sources and tool/package pins. Missing or
nonliteral includes fail closed. A new runtime dependency must join that list
in the same change; changing the list owner itself invalidates older reuse.
The supported Donut full-proof and runtime-capture entrypoints, their selected
PMON DV modules and the raw-counter probe source are explicit consumers of
this closure. The [counter DV contract](../pmon/DV.md#source-qualified-runtime-capture-integration)
owns their acceptance and hash-pinned external inputs. Generated external
scripts are not admitted by renaming, a preflight-only subprocess or stamp
retrofit; an added diagnostic needs an explicit audited source dependency and
fresh build qualification.
A small import-completeness guard follows local Python imports (including the
selected child test module, relative subpackages and initializer imports). Unresolved
relative imports, unqualified external imports and dynamic import/exec/eval forms
refuse qualification. External imports are limited to Python standard-library
roots and the explicitly byte-qualified third-party distributions. Nonempty
target `runtime_inputs` are unsupported and refuse qualification. The validator derives
this closure from authoritative Git/source files at both revisions, never from
a receipt's dependency list.

Executable reuse is same-host only and explicitly non-hermetic: the unchanged
host system runtime is trusted. Hostname, OS/kernel, architecture and libc version
join the tool identity. Any known host runtime update invalidates reuse and
requires a fresh build/measurement, even if those coarse facts did not change.
All inherited `LD_*`, `DYLD_*` and `GLIBC_TUNABLES` loader overrides are rejected;
this supported Verilator setup works with `LD_LIBRARY_PATH` unset. The helper
makes no whole-OS or cross-host reproducibility claim. Forwarded source-equivalent
records retain the original measurement's host/tools, never claim execution on
the validator's host, and cannot justify reuse after a known measurement-runtime
change.

Actual run admission separately fingerprints the Python/compiler/make/Verilator
executables, Verilator runtime includes, installed cocotb/validation dependency
files, the actual find_libpython-selected runtime library and relevant
compiler/runtime environment; the compiled executable; all pinned image inputs;
and each selected snapshot's index, JSON metadata, memory, stub and console
bytes. `measurement-inputs.json` retains the exact input map below the run
output. Source, tools, executable and input bytes are checked again after the
run. Inherited cocotb/GPI/PYGPI hooks, random-seed overrides, explicit
LIBPYTHON_LOC, simulation prefix/suffix commands, GUI/WAVES and LD_PRELOAD are
unsupported and rejected before admission. Imported cocotb/runner, find_libpython
and every loaded non-stdlib module must belong to an installed distribution
inventory. Standard-library admission excludes nested site-packages/dist-packages.
The installed `Requires-Dist` dependency graph is closed transitively with
environment-marker/version checks, including packaging itself; already-loaded
optional handlers also join. Installed source, metadata, bytecode and native-library
files are hashed. Missing distributions/files or undeclared loaded paths refuse
qualification. Detailed source/tool file hashes remain in the local
`measurement-identity.json`; committed records retain only aggregate hashes.
A change fails qualification and the run; it cannot produce a passing
receipt. All this work counts in `host_wall_seconds`, starting before input
resolution. Cold compilation remains included; explicit `--build-dir` reuse is
reported separately.

Build stamps use `n2l-perf-build/2` and bind the actual executable, tool/options
and audited source closure. Legacy stamps are not trusted by the new tool;
rebuild once. Compilation checks dependencies before and after. Historical
branches and records keep their old validation behavior. Forwarding a version 3
record to an unchanged-source head preserves its historical tool/input facts;
it does not authorize running a stale executable on today's environment.

The compact committed receipt contains source/tool/binary/input/window/work hashes and
the original measured SHA, while the run directory holds detailed inputs. It is
provenance checked by the tool and independent review, not a cryptographic
attestation that substitutes for author execution evidence. Unknown/missing
qualification, changed work/seed, or mixed qualified/legacy comparisons are
rejected. Re-summarizing a qualified run is refused rather than attaching its
old receipt to new calculations or mutable telemetry. The same-work guard
compares all auxiliary snapshot input bytes and tools for
qualified pairs; it never relabels older measurements.

## Optional streams

Off by default and written only while counting, capped by `--trace-limit`
records per stream (dropped records are counted):

- `events.bin`: 16-byte records (cycle, type/phase/id, address, aux) for
  retained-buffer misses, I-cache hit/miss/refill, prefetch issue/use/unused
  eviction and prefetch-to-demand promotion, fetch redirects, TLB misses, walk
  start/end, D-cache misses, TQ allocate/free, MC enqueue/grant/response, SDRAM
  commands, CPU resume after a blocking miss, fence.i spans, phase changes and
  the TLB page-reference stream with fills and flushes (schema below). The per-request trace reader
  [`n2l_perf_trace.py`](../../../../src/nand2linux/tools/n2l_perf_trace.py)
  rebuilds request lifetimes, row reuse, fence and redirect summaries and
  replays a window's I-cache hit rate and MC fetch latency histogram against
  the same job's counters; `n2l_perf_report.miss_lifetimes` reconstructs D-miss
  lifetimes (miss, MC enqueue, grant, response, CPU resume).
- `retire.bin`: 20-byte records (cycle, PC, instruction, privilege/trap/memory
  flags/phase, memory address), symbolized offline with `decode_retire`.

Enabling either stream changes no counter, histogram or signature (checked by
`n2l_perf.py equivalence`).

### Optional fetch-buffer study probe

The [#354 study](studies/354.md#method-calibration-and-limits) owns an optional
read-only VPI collector and frozen-timing opportunity model. Its separate
visibility control file exposes only the observations it needs; the default
performance target and stimulus remain unchanged. A probe result is accepted
only when native counters and all signatures equal the unmodified run, charged
FE origin counts match every permanent sub-tag, and the four-line buffer replay
has zero mismatch. The study owns its record format and reproduction steps.

### Trace record schema

Each `events.bin` record is four little-endian 32-bit words: the low 32 bits of
the cycle counter, `{type[31:24], phase[23:20], 4'b0, id[15:0]}`, address and
aux. Type codes follow `n2l_perf_pkg::t_event` and are append-only; the reader
owns the name table.

| Type | id | address | aux |
| --- | --- | --- | --- |
| `ibuf_miss` (1) | I-cache owner | fetch line | 0 |
| `ic_hit`, `ic_miss` (2, 3) | 0 | line | 0 |
| `ic_refill` (4) | 1 if the fill was a prefetch | line | 0 |
| `pf_issue`, `pf_use` (5, 6) | 0 | line | 0 |
| `pf_evict_unused` (7) | retained slot | line | 0 |
| `tlb_miss` (8) | 0 fetch, 1 data | fetch virtual address or 0 | 0 |
| `walk_start` (9) / `walk_end` (10) | 1 fetch walk / 0 | 0 | 0 / last walker state |
| `dc_miss` (11) | requester tag | line | 1 for a store |
| `tq_alloc` (12) / `tq_free` (13) | TQ entry | line / 0 | read/write indications / 0 |
| `mc_enq` (14) | `{owner[15:8]` (1 fetch, 2 data, 3 fill)`, 5'b0, request id[2:0]}` | line | fetch: `[31]` demand, `[30]` speculative origin, `[1:0]` queue count; fill: queue count |
| `mc_grant` (15) | `{6'b0, write, fill, data, fetch, 3'b0, request id}` | line | write-buffer count |
| `mc_done` (16) | `{6'b0, owner[9:8], 5'b0, request id}` | line | 0 |
| `sdram_cmd` (17) | `{5'b0, {RAS_N, CAS_N, WE_N}[10:8], 6'b0, bank[1:0]}` | pin address (row for ACT) | 0 |
| `cpu_resume` (18) | 0 | held line | blocked cycles |
| `phase` (19) | new phase | 0 | previous phase |
| `fetch_redirect` (20) | `{11'b0, predict, refetch, trap, branch target, debug reset}` (predict: a decode-stage branch prediction or stale-BTB refetch) | target PC | 0 |
| `ic_promote` (21) | I-cache owner | line | 0 |
| `fence_i` (22) | 0 at the fence's refetch redirect, 1 when the refetched instruction retires | D-cache eviction count | I-cache invalidation count |
| `tlb_ref` (23) | `{10'b0, priv[5:4], 1'b0, megapage hit, hit, side}` (side 0 I, 1 D) | virtual page (VPN << 12) | 0 |
| `tlb_fill` (24) | `{13'b0, G, megapage, side}` | virtual page | PPN |
| `tlb_flush` (25) | form (0 `sfence_all`, 1 `sfence_addr`, 2 `sfence_asid`, 3 `sfence_addr_asid`, 4 `satp_write`, 5 `satp_read`) | rs1 value | rs2 value |

A `tlb_ref` is a counted TLB lookup (n2l_mmu's lookup events: a hit, or a
walk's acceptance as that side's miss, with a data walk's own captured page)
whose page differs from the side's previous recorded page, or the first after a
flush. Repeating the most recent page cannot change an LRU or round-robin TLB,
so the stream replays those policies exactly
([`n2l_tlb_sweep.py`](../../../../src/nand2linux/tools/perf_models/n2l_tlb_sweep.py)).

The fetch demand/prefetch bits are derived passively from the I-cache owner
that issued the request. The bit's field stays when the memory controller's
fetch queue carries its own demand tag (#268). Request lifetimes follow from
the one-operation-at-a-time controller. The SDRAM commands between a grant and
the next grant belong to it. The monitor writes a grant before a pin command of
the same cycle, so a command in the grant's own cycle belongs to the operation
being closed, never to the new one: a write's PRECHARGE when the next operation
is captured in that PRECHARGE cycle. When the closed operation predates the
stream, the command is listed as an unattributed edge command. A read's first data is its column command plus the read
capture (`SDRAM_READ_CAPTURE`) and its last data BL-1 controller cycles later (three for x32). CPU event timestamps quantize the fast beat times. A request
granted or answered without a traced enqueue is marked `pre_window` with an
unknown enqueue. A response whose enqueue was traced but which had no grant is a
write-buffer forward. A window replay reproduces
the I-cache demand hit and miss counts exactly. It reproduces the fetch latency
histogram except for requests that cross the window edges, which the reader
reports.

Trace volume is bounded by `--trace-limit` records per stream (dropped records
are counted; a capped stream covers only the start of the window, and the
reader reports it as truncated instead of comparing it). A Linux user_init
window produces about 2.9 million records (46 MB) per million instructions.
`--trace-limit` must allow that volume for the window, e.g. 4 000 000 for a
750 000-instruction Fast window; the default of 1 000 000 covers about a third
of a million instructions. The traced and untraced wall times and peak
simulator memory are equal within host noise (DV plan
[per-request trace](DV.md#per-request-trace)).

## Comparison and convergence

`compare A B` refuses runs of different work: image, workload, tier, window
selection or phase table differ (`--allow-profile-change` admits a
configuration A/B of the same work). It reports per phase IPC/CPI, key rates and
CPI-group deltas and the IPC direction. Linux is timer driven, so equal work is
defined by the image and windows, not an identical retirement count; the
retirement difference is reported.

`convergence --long --standard --fast [--ab-long --ab-standard --ab-fast]`
reports, per phase, each key metric's absolute and relative difference from
Long, the dominant stall group and top-three ranking, histogram total-variation
distance and p50/p95, and the weighted run. The tiers are representative when
they reach Long's engineering conclusions: the same dominant stall group per
phase and for the weighted run, and the same A/B IPC direction per phase and
overall. Magnitudes may differ (see the warmup bias). Long cannot separate stall
groups whose CPI is within 10% of its top group, so a tier naming any of them is
a tie, not a different conclusion. Phases under 2% of the windowed
instructions (the cold-start dominated linux_early and kernel_setup) are
reported but do not gate.

## Relation to directed performance checks

The focused microbenchmark checks remain separate and unchanged: the pipeline
cache, fetch-metric and composed-program comparisons
(`dv/performance/pipeline_compare.py`, `pipeline_fetch_metrics.py`), the store-miss
event decoders (`store_miss_compare.py`, `store_miss_events.py`), the VIPT IPC
gate (`dv/platform/test_vipt_ipc.py`) and the donut CPU benchmark
(`dv/performance/test_donut_cpu.py`). They isolate one mechanism on a
synthetic program with exact expectations; this regression measures whole-system
Linux behavior. Both use the PMON event semantics; the regression adds
simulation-only observations the 12-bit passive event bus and PMON selectors
do not carry.

## Using the regression as evidence

A performance issue cites this regression as follows:

1. Run Long once for the image (`run --tier long --out workdir/perf/long`); it
   produces snapshots and the calibration reference. Reuse its snapshots for
   every candidate of the same image, workload and phase table.
2. Run Standard (or Fast for iteration) on the base and the candidate with the
   same snapshots, then `compare` them. Cite both `summary.json` identities,
   the per-phase IPC direction, the CPI-group deltas that explain it, and the
   relevant occupancy, backpressure and chain shares.
3. When the decision is material, confirm with Long on both sides and attach
   the `convergence` report; recalibrate when the image, workload, simulator or
   configuration changes materially.
4. Report simulation, Quartus and board evidence in separate columns.
5. Commit the PR's Fast-tier record to the
   [performance history](../../../perf-history/README.md) (`n2l_perf.py record`,
   then `validate-records`), and its fit and board numbers with `record-hw`;
   `n2l_perf.py history` prints the trend.
6. Record a study's cause tables, options and the owner's decision in its
   [study page and the decision log](decisions.md), and commit its small
   model under [`perf_models/`](../../../../src/nand2linux/tools/perf_models/)
   ([agent-flow](../../../../.agents/skills/agent-flow/SKILL.md) owns the rule).

## Controller100 telemetry units

For #361 the performance SoC selects the 100 MHz controller/IO profile and
25 MHz MC. SDRAM pin commands, controller phases, bus beats, busy cycles,
row relations and turnaround are observed on `clk_mem`; CPU/MC admissions,
queues, late responses, CPI, PMON and latency histograms remain in CPU
cycles. Bus utilization, controller busy and refresh share divide by the
sum of SDRAM phase cycles. `line_bytes_per_cycle` retains its CPU-cycle unit.
The run identity records controller100, CL+1 capture3, tRC7, interval640,
deadline781 and BL4; it separately retains CPU25 and software12.5 units.
The independent directed pin oracle observes every fast device command and
uses the actual #239 bank25:24/row23:12/column11:2 mapping.

Optional event records retain CPU timestamps. Sub-cycle SDRAM events can
share a CPU timestamp; they do not establish physical IO capture timing.
The independent timed pin campaigns and full fit own that timing contract.
