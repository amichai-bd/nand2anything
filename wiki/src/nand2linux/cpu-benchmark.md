# Linux CPU benchmark

[`cpu_benchmark.c`](../../../src/nand2linux/sw/demos/cpu_benchmark.c) is one
self-contained C11 Linux executable in the console Build catalog that probes
instruction throughput and memory pressure on the cached Sv32 platform. It
measures only selected named events: pressure alone never identifies misses,
victims, writebacks or stalls. Geometry is owned by the
[platform MAS](platform/MAS.md), event semantics by [PMON](pmon/HAS.md),
direction by the [decision log](perf/decisions.md); its ideal-memory reference
is in the [pipeline DV](cpu-pipeline-dv.md#cpu-benchmark-reference-n2l_cpu_profile).

## Invocation

```text
cpu-bench [NEW_REPORT] [smoke|1m|5m|15m] [BUDGET [task|cpu|csr [ID,ID,ID,ID]]]
cpu-bench /tmp/cpu-smoke.txt smoke
cpu-bench /tmp/cpu-minute.txt 1m 35
cpu-bench /tmp/task-cache.txt smoke 0 task 13,16,19,23
cpu-bench /tmp/cpu-core.txt 1m 30 cpu 5,6,9,11
cpu-bench /tmp/legacy-run.txt smoke 0 csr
```

| Argument | Rule |
| --- | --- |
| Report | Default `/tmp/cpu-bench.txt`; exclusive creation, mode 0600, rejects an existing file or final symlink; ≤ 60 ASCII letters/digits or `/._-`, not starting `-`; normal parent resolution. Never overwrites. |
| Profile | Default `1m`. `smoke` is one diagnostic suite with no time claim; a mode after `smoke` needs budget exactly `0`. |
| Budget | Timed profiles need integer remaining seconds 3..60/300/900; omitted accounting fails. The caller measures from copy start through verification, setup and launch to `main` and passes a conservative remainder (35 above is illustrative, not measured); the report labels total minus remaining as **caller-supplied setup allowance**. |
| Mode | `task` (default): perf pid=0,cpu=-1, scheduled task plus kernel/firmware/interrupt work, needs the coherent-group PMON stack. `cpu`: pid=-1,cpu=0, all CPU0 activity. `csr`: legacy free-running CSR control. Fixed for the campaign. |
| IDs | Optional, distinct decimal 1..35, at most four, not in `csr`; the report records each ID, name and unit. |

**One minute end to end** (host copy start to final summary, measured by the
firstmate) is a best-effort target, not a merge blocker: keep all 47 cases,
quanta, preparation, warmup and reporting, improve bounded host setup
separately and disclose any overrun; do not grow transport, RTL or runtime
scope to shave seconds. Every profile stays supported and verified with
controlled clocks; physical campaigns choose bounded runs.

**Timed profiles** first run the minimum suite (also calibration), then repeat
whole suites while elapsed plus twice the longest suite fits within the
remainder minus a 2 s reserve (a heuristic, not a latency guarantee).
Initialization, warmup, failed counter retries, signals and reporting consume
the budget; no sleeps or profile-dependent scales; each kernel is bounded.

| Exit | Meaning |
| --- | --- |
| 0 | Report and summary completed |
| 1 | Setup, clock, report write/close, inconsistent checksum, interrupted suite, output failure (partial reports may remain) |
| 2 | Usage error |
| 3 | Guest budget overrun, including a minimum suite that overran (all 47 cases still attempted) |

`MEASUREMENTS_RECORDED` in the file is not success; the exit code is. Sample
exhaustion at `UINT32_MAX` is failure. If setup leaves too little time, report
it and measure the diagnostic suite separately. No stdio formatting, floating
point, assets or external sources are used.

## Work

Every sample fills a 48 KiB page-aligned arena with word `i+1`, runs one full
case warmup, then the measured call (no rewrite after warmup); pointer probes
build their permutation first. Controlled RV32 assembly keeps ALU, load,
branch and M patterns explicit (early-clobber loop operands); volatile memory
keeps order; checksums go to a volatile sink and are compared across samples;
arithmetic wraps modulo 2^32. Native builds are functional only.

| Group (in order) | Measured work per sample |
| --- | --- |
| ALU independent, dependent | 1024 iterations of 16 adds: four destinations vs one chain, same loop control |
| Load-use | Gaps 0, 1, 3 independent adds; 1024 loads and uses plus three adds each |
| Branch/jump | Taken, not-taken, direct, indirect; 1024 operations with non-fallthrough targets (conditional: condition, add, convergence jump; jumps: jump and add) |
| RV32M | Multiply, unsigned divide, unsigned remainder; 1024 operations on 1234567 and 17 |
| Alternating branch | 1024 alternating conditional branches over two matched paths (parity instruction extra; screen groups it with taken) |
| Empty | One no-work call (work 0), context only, never subtracted |
| Warm reads | 1024 accesses over four 16-byte lines |
| Capacity | 1024 accesses at 16-byte stride over 1024, 2048, 4096, 8192 bytes (≥ two laps) |
| Congruent lines | 1..8 lines at 1024-byte stride, 1024 accesses each |
| Read/store pressure | 1024 reads over 512 lines/8192 bytes, without or with incrementing stores (initialization dirties lines; no writeback claim) |
| Replacement history | ABCDAEA and ABCDDEA, lines 1024 bytes apart, 1024 accesses (timing sensitivity only, no LRU or victim inference) |
| TLB | 1..12 pages, 1024 accesses, word `page*1024+page*4`; mapped pages pre-touched |
| Sequential/chase | Permutation `next=(index+17)%1024`; 1024 reads sequential or dependent, equal checksum |
| Code footprint | 32 calls adding 1024: compact loop vs 1024 expanded adds plus return (4100 bytes) |

With 16-byte lines, four ways and 256 sets (16 KiB, set stride 4096) per
cache ([geometry](platform/MAS.md#cache-geometry)), the 1024-byte spacing
spans four sets and all capacity sizes fit one cache; four-way pressure need
not give a monotonic curve. The eight-entry D-TLB competes with stack and
kernel traffic, so a knee is not a miss count; virtual set spreading says
nothing about physical colours; the code probe also changes loop control,
fetch, prefetch and pages. Final target disassembly must establish symbol
size, ISA, branch targets, no kernel helper calls and register-only ALU loops.

## Measurement and accounting

**Perf modes** open a pinned exclusive disabled cycles leader with instructions
and raw siblings (no excludes or sampling). Each sample resets and enables the
group, runs, disables and reads by kernel ID. `time_enabled`/`time_running` are
interval differences of perf accounting time, not gate duration (task time
excludes off-CPU intervals). The embedded PMON helper reads
`/sys/bus/event_source/devices/cpu/n2l_coherent`, rejecting stock kernels and
sticky SBI faults, outside counting but inside the accounting interval.
Open, allocation, permission, protocol, short read, ioctl, health and close
failures fail visibly with no CSR fallback. Zero or partial-running samples
keep raw values with IPC unavailable (never scaled); full IPC needs nonzero
running == enabled. Group start/stop overhead stays counted. A task result is
never called application-only IPC. Events can overlap and include speculative
or earlier work; ID 28 `DCACHE_FILL_BLOCKED` follows the PMON predicate.

**`csr` mode** reads cycle/instret with high/low/high and 64-bit deltas
(hardware-wide; start cycle then instret, end instret then cycle). No CSR reads
run in perf modes, and `csr` must not run beside a perf campaign. A SIGILL
handler (installed once, mask checkpoint before preparation) arms only for
snapshot reads: a denied snapshot disables counters and reruns the whole case
(no sample, budget consumed); illegal kernel instructions terminate; the handler
is restored at the end.

**Envelopes** nest `getrusage(RUSAGE_SELF)` outside process CPU clocks outside
wall clocks outside the counter envelope, all after preparation; no console or
report writes inside. Clock resolutions are recorded; unsupported optional
accounting is `N/A`; unexpected errors or regressing clocks fail. Switch and
fault deltas show events, not cost; CPU time is never subtracted.

## Report and screen

Report version 2 is ASCII, ≤ 128 KiB. Each of 47 cases keeps its last **five**
samples (chronological, one-based sequence, retained/total/dropped counts,
unfiltered). CSV after the `raw` marker:

```text
group,variant,sequence,wall_ns,cycles,instret,ipc,cpu_ns,nvcsw,nivcsw,minflt,majflt,
checksum,counter_status,enabled_ns,running_ns,event0,event1,event2,event3
```

`counter_status` is `complete`, `partial` or `unavailable`; missing fields and
unused events are `N/A`; IPC is truncated to three decimals. Whole-population
totals (time, cycles, instructions, CPU, switches, faults, samples) are separate
and unavailable if any constituent is; min/max wall stay distinct from the
upper-middle median of the last **31** walls (`median_retained`). Aggregate IPC
is sum(instret)/sum(cycles); no confidence interval is claimed.

The screen is one frame of 27 rows (28 with a final failure), ≤ 79 columns,
aggregate IPC and recent median ns, sweeps as ranges, `>` saturation; it keeps
terminal modes and cursor and leaves room for the prompt on an 80x30 VT.

## Build and verification

```sh
python3 -B -m src.nand2linux.tools.n2l_workbench build \
  src/nand2linux/sw/demos/cpu_benchmark.c \
  --sdk /path/to/adapter-manifest.json --output workdir/cpu-benchmark-build
cc -std=c11 -Os -Wall -Wextra -Werror \
  src/nand2linux/sw/demos/cpu_benchmark.c -o workdir/cpu-bench-native
timeout 45s python3 -B -m unittest src.nand2linux.tools.tests.test_cpu_benchmark
```

The focused test covers independent checksum oracles for every variant,
profile accounting and sampling growth with controlled clocks, denied
initial/final snapshots including a stateful case, fatal kernel SIGILL, output
and close failures, safe report creation, invalid arguments, catalog entry,
screen bounds, retention and populations, worst-width size, accounting errors,
and mocked perf mode, error, ID order and partial running. It proves neither
physical counter access nor runtime; target evidence also needs SDK build, ELF
validation and disassembly, and physical timing and exact-head review belong to
the firstmate.

The size aim is ≤ 12 KiB; record actual transferable ELF bytes (BSS is not
payload) and keep full coverage if missed. An optional separately named
stripped artifact may use the existing compatible-ELF admission path, leaving
the normal Build snapshot, artifact and result untouched
([Build restriction](../../tools/n2l-console/SPEC.md)); its provenance holds
tool/argv, source hash, original and result hashes and sizes, a fresh
`validate_elf`, and entry, program-header, allocated-section and LOAD-byte
comparisons (only understood section-directory metadata may differ;
`.riscv.attributes` and unstripped disassembly kept).
