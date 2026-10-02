# Linux CPU benchmark

[`cpu_benchmark.c`](../../../src/nand2linux/sw/demos/cpu_benchmark.c) is one
self-contained C11 Linux executable, available in the console Build catalog.
It investigates CPU instruction throughput and memory pressure on the canonical
cached Sv32 platform. Perf campaigns measure only their selected named events;
pressure behavior alone does not identify misses, victims, writebacks or stalls. Geometry is owned by the [platform
MAS](platform/MAS.md); the performance direction is owned by the
[roadmap](performance-roadmap.md). No RTL or platform clock changes are involved.

## Invocation and copy-inclusive budgets

```text
cpu-bench [new-report-path] [smoke|1m|5m|15m] [remaining-seconds [task|cpu|csr [IDs]]]
cpu-bench /tmp/cpu-smoke.txt smoke
cpu-bench /tmp/cpu-minute.txt 1m 35
less /tmp/cpu-minute.txt
```

The default path is `/tmp/cpu-bench.txt`; the default profile is `1m`.
Timed profiles require explicit integer remaining seconds, from 3 through their
60/300/900-second total. Omitted accounting fails rather than assuming free
copy/setup time. The example 35 is illustrative, **not a measured allowance**.
The caller measures from initiating copy of the already built executable,
accounts for verification, setup and launch up to entry to `main`, and supplies
a conservative remaining allowance. The report labels total minus remaining
as **caller-supplied setup allowance**, never as a guest measurement. Compilation
is outside this interval. The firstmate independently measures actual host
Copy-start through final summary completion. **One minute is a best-effort
end-to-end target, not a hard merge blocker**: get as close as practical without
compromising the benchmark. Preserve all 47 cases, work quanta, preparation,
warmup and reporting. Complete the bounded host setup improvements separately,
measure their actual result, and disclose any time over target; do not expand
transport, RTL or runtime scope merely to shave the remaining seconds.

All profiles remain supported and verified with controlled native clocks.
Physical campaigns use explicitly selected bounded runs; neither five nor
fifteen minutes is a default requirement for the measurement investigation.
Software correctness, reporting and independent review remain required. The
one-minute target does not change explicit guest-budget failure semantics or
turn an overrun into a successful timed invocation. If copy/setup leaves too
little time for the minimum suite, report that and measure the diagnostic suite
separately rather than inventing a positive remaining allowance. Payload timing
alone never establishes end-to-end performance.

`smoke` is an explicit diagnostic: one complete short suite with no claimed
copy-inclusive time budget. All profiles use the same 47 cases, order and work
quantum. A timed profile first completes the minimum suite (also calibration),
then repeats complete suites while elapsed time plus twice the longest observed
suite fits within remaining seconds minus a two-second finalization reserve.
Initialization, warmup, failed counter retries, signal setup and report work
consume the guest allowance. There are no sleep-based runtime fillers or
profile-dependent kernel scales. Longer available budgets collect more samples.
The reserve and admission rule are conservative heuristics, not scheduler or
filesystem latency guarantees. Each kernel is bounded; no slow early case gets
an unbounded calibration loop. A minimum suite that overruns still attempts all
47 bounded cases and returns 3. An interrupted/failed suite returns 1; it never
claims full coverage. Sample-count exhaustion at UINT32_MAX is failure, not a
successful early cap shared by all profiles.

The file records guest time through measurements; the screen records guest time
before summary output. Neither is full end-to-end time. The file says
`MEASUREMENTS_RECORDED`, not final success: successful report/summary completion
requires exit 0, and copy-inclusive acceptance still requires host timing.
A final guest budget overrun returns 3 with an explicit error even if measurements
were recorded. Output failure returns 1. The terminal's final status is therefore
the process exit code, not an earlier report marker.

Reports use exclusive creation, mode 0600, and reject an existing file or final
symlink. Choose a fresh path for each run; the executable never overwrites an
old report. Paths contain at most 60 ASCII letters/digits or `/._-`, and cannot
start with `-`, so the displayed `less` command is usable without shell quoting.
Parent paths use normal Linux resolution. Usage errors return 2; setup, clock,
report/write/close or inconsistent checksum failures return 1. Partial reports
may remain after failure and do not imply saved success. No stdio formatting,
floating-point library, assets or external source files are needed.

## Stable sequence and work

Every sample initializes the 48 KiB page-aligned arena with word `i+1`, then
runs one full case-specific warmup **before** the measured call. There is no
arena rewrite after warmup. Stateful stores therefore begin measurement with
the deterministic changes made by warmup. Pointer probes initialize their own
permutation before warmup. Every case/sample repeats this preparation.

| Ordered group | Variants and measured work per sample |
| --- | --- |
| ALU independent, dependent | 1024 iterations, 16 adds each; four destinations versus one dependency chain, matched loop control. |
| Load-use | Gaps 0, 1, 3 independent adds between load and use; 1024 loads, uses and three independent adds each. |
| Branch/jump | Taken, not-taken, direct, indirect; 1024 operations with non-fallthrough targets. Conditional pair executes condition, add and convergence jump; direct/indirect execute jump and add. |
| RV32M | Multiply, unsigned divide, unsigned remainder; 1024 operations on 1234567 and 17 with wrapping accumulation. |
| Alternating branch | 1024 conditional branches, alternating parity, matched two paths; parity instruction is additional overhead. Screen groups its IPC with taken branches. |
| Empty boundary | One no-work call for overhead context; work=0. No exact overhead subtraction. |
| Warm reads | 1024 accesses cyclically across four 16-byte lines. |
| Capacity | 1024 accesses at 16-byte stride across 1024, 2048, 4096, 8192 bytes; even the largest completes two laps. |
| Congruent lines | 1..8 distinct lines, 1024-byte stride; 1024 accesses each, partial final lap where needed. |
| Read/store pressure | 1024 reads across 512 lines/8192 bytes, without or with incrementing stores. Initialization dirties lines; neither is a clean-cache claim. Competing capacity creates eviction pressure but does not prove writebacks. |
| Replacement history | ABCDAEA and ABCDDEA, with lines spaced 1024 bytes; 1024 accesses/sample, repeating seven-reference sequence. Warmup and each probe alter history. Timing sensitivity only, no LRU or exact-victim inference. |
| TLB | 1..12 pages, 1024 accesses each; word index `page*1024+page*4` spreads offsets by 16 bytes. Actual mapped pages are pre-touched. |
| Sequential/chase | Same 1024-word permutation `next=(index+17)%1024`; 1024 reads sequentially or with next address dependent on loaded value. Both visit every word and have equal checksum. |
| Code footprint | 32 calls, each adding 1024; compact loop versus 1024 expanded 4-byte adds plus return (4100 bytes). |

Controlled RV32 assembly keeps ALU/load/branch/M patterns explicit and marks
modified loop operands early-clobber. Volatile memory preserves access order;
checksums feed a volatile sink and are reported and compared across samples.
C unsigned arithmetic wraps modulo 2^32. Native kernels are **functional only**,
with unavailable hardware counters: compiler/native timings cannot qualify RV32
instruction sequences or explain hardware IPC.

Each cache has 16-byte lines and four ways ([cache geometry](platform/MAS.md#cache-geometry)):
256 sets (16 KiB, set stride 4096 bytes) on the DE2-115 and 64 sets (4 KiB, set
stride 1024 bytes) on the DE10-Lite. The 1024-byte congruent-line and
replacement-history spacing is therefore set-congruent only on the DE10-Lite;
on the DE2-115 those lines spread over four sets, and the capacity sizes all
fit in one cache. Four-way pressure does not promise a monotonic
miss curve. The eight-entry fully associative D-TLB competes with stack, kernel
and other traffic; a knee is not an exact miss count. Virtual set spreading is
not a claim about physical page colors. The large code probe also changes loop
control, fetching, prefetch and page behavior. Equal adds do not isolate an
I-cache penalty. Final target disassembly must establish its actual symbol size,
ISA, branch targets, absence of kernel helper calls and register-only ALU loops.

## Measurement modes and accounting

The optional arguments retain the existing path/profile/budget positions:

```text
cpu-bench NEW_REPORT PROFILE [BUDGET [task|cpu|csr [ID,ID,ID,ID]]]
cpu-bench /tmp/task-run.txt smoke
cpu-bench /tmp/task-cache.txt smoke 0 task 13,16,19,23
cpu-bench /tmp/cpu-core.txt 1m 30 cpu 5,6,9,11
cpu-bench /tmp/legacy-run.txt smoke 0 csr
```

Default `task` requires the qualified coherent-group PMON Linux/firmware stack.
`smoke` takes no budget unless specifying a mode, in which case the placeholder
must be exactly `0`. Raw IDs are optional, distinct decimal values 1..35, at
most four, and forbidden in `csr` mode. Mode and selection remain fixed for the
whole campaign. The report records each selected ID, name and unit. The PMON
[hardware specification](pmon/HAS.md) owns event semantics; events can overlap and include
speculative or previously initiated work completing in a later interval. They
are not an additive cycle partition or a precise transaction-ownership ledger.
ID28 is `DCACHE_FILL_BLOCKED`, counting qualified fill-admission-blocked RAM
lookup cycles, including qualified PTE and atomic warm-fill cases. It does not
mean pure warm-match waiting; the PMON specification owns the exact predicate.

`task` uses perf pid=0,cpu=-1: scheduled task plus kernel/firmware/interrupt work.
`cpu` uses pid=-1,cpu=0: all CPU0 activity. Separate campaigns own the bank.
The pinned exclusive disabled cycles leader and instructions/raw siblings use
no exclude filters or sampling. Each sample resets and enables the group,
runs the work, disables it, and reads values by kernel-provided ID. Perf
`time_enabled` and `time_running` are interval differences because reset does
not reset cumulative times. They are perf accounting time, not exact hardware
gate duration; task context time excludes off-CPU intervals, so ordinary
descheduling alone does not imply a lower running/enabled ratio.

The single-file source embeds the PMON helper verbatim for Build ingestion.
The `/sys/bus/event_source/devices/cpu/n2l_coherent` capability/health read rejects
stock kernels and sticky SBI failures. Health checks and stopped reads occur
outside hardware counting but inside the enclosing wall/accounting interval.
Open/allocation/permission, protocol, short/EOF read, ioctl, health and close
failures fail the run visibly. There is no automatic CSR fallback. Well-formed
zero/partial-running samples retain raw values/times, with IPC unavailable;
counts are never scaled. Full IPC requires nonzero running==enabled. Group
start/stop overhead remains counted; the empty control characterizes it without
subtractive correction. A task measurement is never called application-only IPC.

Explicit `csr` is the legacy control for a guest whose counters free-run.
Cycle/instret reads use RV32 high/low/high snapshots and unsigned 64-bit deltas.
Counters are hardware-wide, including kernel, interrupts and unrelated hart
activity. Start order is cycle then instret; end order is instret then cycle.
This skew and call overhead remain in the measurements. No CSR reads execute
in perf modes. Enabling Linux PMU may inhibit/reassign the fixed counters or
deny user access; `csr` must not run concurrently with a perf campaign.

The SIGILL handler is installed once and the saved mask checkpoint precedes
preparation. Only CSR snapshot reads arm recovery. A denied initial or final
snapshot disables counters and resets/warmups/reruns the whole case; the failed
attempt contributes no sample or checksum, but consumes guest budget. Illegal
kernel instructions terminate. The original handler is restored on completion.

Each measurement nests `getrusage(RUSAGE_SELF)` outside process CPU-clock reads,
which enclose wall-clock reads, which enclose the chosen counter envelope.
Preparation/warmup precedes all these boundaries. Process CPU and rusage include
additional clock/API overhead outside wall time. No console/report writes occur
in a measured interval. Wall and process CPU clock resolutions are recorded;
unsupported optional accounting is `N/A`, unexpected errors or regressing clocks
fail. Zero/coarse CPU deltas are retained. Switch/fault deltas demonstrate
observed events, not their cycle cost. Zero switches never proves no interrupts,
and coarse CPU time is never subtracted to invent corrected IPC.

## Report populations and display

Report version 2 is ASCII, bounded to 128 KiB by the writer. Each of 47 cases
retains the last **five** whole sample records, in chronological order with
one-based sequence numbers and explicit retained/total/dropped counts. It does
not filter noisy or partial samples. CSV columns after the `raw` marker are:

```text
group,variant,sequence,wall_ns,cycles,instret,ipc,cpu_ns,nvcsw,nivcsw,minflt,majflt,
checksum,counter_status,enabled_ns,running_ns,event0,event1,event2,event3
```

`counter_status` is `complete`, `partial`, or `unavailable`. Individual optional
fields and unused event positions are `N/A`. Per-sample IPC is truncated to
three decimals for complete counters with nonzero cycles. Raw integer values
remain available for independent arithmetic. The four event positions refer
to the fixed report-header selection, not per-case changes.

All-sample time/cycle/instruction totals, CPU time, switches/faults and sample
count are separate from retained raw data. Any missing/incomplete constituent
makes its corresponding whole-population counter aggregate unavailable.
All-sample minimum/maximum wall time remain distinct from the upper-middle
median over the most recent **31** wall times, with `median_retained` recorded.
Five raw samples cannot reconstruct that median or dropped-sample totals.
Aggregate IPC is sum(instret)/sum(cycles), not mean(sample IPC); cycles/work
uses the same whole-case population. No confidence interval is claimed.

The screen remains one frame: 27 printable rows (at most 28 with final failure),
at most 79 columns, aggregate selected-scope IPC and recent median nanoseconds.
Sweeps show ranges across variant statistics. Large values saturate with `>`;
full values stay in the report. Clear/home leaves terminal modes and cursor
visibility unchanged and leaves room for the shell prompt on an 80x30 VT.

The [short reference DV contract](cpu-profile-dv.md) defines exact CSR ROI
retirement checks using the same authoritative kernel source. Its ideal memory
results do not measure Linux, physical caches, MMU, TLB or SDRAM behavior.

## Build and verification

The normative SDK Build plan and static ELF validator remain unchanged:

```sh
python3 -B -m src.nand2linux.tools.n2l_workbench build \
  src/nand2linux/sw/demos/cpu_benchmark.c \
  --sdk /path/to/adapter-manifest.json --output workdir/cpu-benchmark-build
cc -std=c11 -Os -Wall -Wextra -Werror \
  src/nand2linux/sw/demos/cpu_benchmark.c -o workdir/cpu-bench-native
timeout 45s python3 -B -m unittest src.nand2linux.tools.tests.test_cpu_benchmark
```

The focused test owns independent checksum oracles for all variants, profile
accounting and increasing sampling with controlled clocks, denied initial/end
counter behavior including a stateful case, fatal kernel SIGILL, output and
close failure, safe report creation, invalid arguments, catalog entry and screen
bounds, raw retention/populations, worst-width size, accounting errors, and
mocked perf mode/error/ID-order/partial-running integration. These tests do not prove physical counter access, runtime or cache misses.
Target evidence additionally needs SDK build/ELF validation and disassembly
inspection. Physical copy/run timing and independent exact-head review belong
to the firstmate; native success never closes those gates.

The executable size aim is at most 12 KiB, preferably smaller, but actual
transferable ELF bytes under the normative flags must be recorded. BSS consumes
runtime memory but is not transfer payload. Preserve full sequence coverage if
the aim is missed and report the actual end-to-end blocker.

An optional **additional**, separately named standard-toolchain stripped
delivery artifact can use the existing compatible-ELF admission path. This
reconciles the normal
[Build restriction](../../tools/n2l-console/SPEC.md) on post-build replacement:
the normal Build snapshot, artifact and result remain untouched; the optional
artifact is admitted separately by the existing compatible-ELF path. Its local
provenance must contain exact tool/argv, source hash, original/result hashes and
sizes, a fresh canonical `validate_elf` result, and entry/program-header/
allocated-section/LOAD-byte comparisons. Only understood ELF section-directory
header metadata may differ inside a LOAD. Preserve `.riscv.attributes` and the
unstripped disassembly. Stripping metadata does not remove linked code or prove
instruction equivalence; no global flag, runtime, packer or transport change is
part of this exception.
