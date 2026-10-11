# Linux performance monitoring

The [hardware contract](HAS.md) owns selectors and event semantics. Four 64-bit
programmable counters supplement cycle and retired-instruction counters. Linux
owns all six through the standard SBI PMU extension. There is no PMU overflow
interrupt, sampling, privilege filtering or user machine-CSR access.

## Scope and ownership

`perf_event_open(pid=0,cpu=-1)` measures the calling task while scheduled,
including kernel, firmware and interrupt work during its enabled intervals.
It does not include descendants or other threads automatically. CPU mode uses
`pid=-1,cpu=0`. Kernel permissions apply; software does not change system policy.
Task and CPU campaigns are separate. Counters describe occurrence/completion
within an interval, not ownership of outstanding transactions across a switch.

Linux's SBI driver inhibits fixed counters and clears user cycle/instret access
at startup. Direct CSR reads are not free-running CPU measurements on this
guest. The benchmark uses perf; its explicit legacy CSR control is for an older
image or separately qualified reference. There is no automatic fallback.
Donut uses the same coherent helper in CPU0 scope, with no raw-CSR fallback.
Its HUD states `CPU0 perf; U+S+M`: all scheduled user, supervisor and firmware
work while the render group is enabled. Permission/capability failures or
incomplete samples display IPC `N/A` while rendering continues. Linux policy is
unchanged; CPU-scoped perf may require root or the applicable capability. See the
[Donut measurement contract](../../../tools/n2l-console/SPEC.md#donut-performance-measurements).

The canonical simulated guest delegates counters in OpenSBI (`mcounteren=0x7f`),
then Linux's `pmu_sbi_starting_cpu` writes `scounteren=0x2` and stops the counters
through SBI (`mcountinhibit=0x7d`). Only time remains directly readable in U-mode.
Thus enabling user CSR reads alone would also give misleading stopped-counter
measurements. The coherent driver deliberately disables perf mmap/direct-user
access; setting `perf_user_access` is not a substitute for a perf counting group.
The [guest check](DV.md#donut-linux-counter-policy) observes this boundary without
widening it. This explains the qualified simulation image; it does not retrospectively
validate a different historical FPGA image.

`exclude_user`, `exclude_kernel`, `exclude_hv`, `exclude_idle`, `exclude_host`
and `exclude_guest` are rejected with EINVAL. Nonzero sampling period is rejected
with EOPNOTSUPP. Named microarchitecture events use exact raw IDs1..35; raw0,
unknown IDs and high-bit aliases are rejected. Generic cycles/instructions map
to fixed counters0/2. Unsupported generic/cache events are not approximately
mapped to a different event. Raw allocation uses only counters3..6.

## Coherent groups

The pinned upstream implementations start/stop members individually. The
project's licensed source patches preserve the hardware group boundary:

- OpenSBI validates a hardware-only mask, initializes selected RV32 halves while
  stopped, and resumes with one `mcountinhibit` write. STOP inhibits the complete
  selected mask with one write before mapping cleanup. Other bits are preserved.
- The nand2linux Linux driver batches through the perf core's nested
  `pmu_disable`/`pmu_enable` callbacks. An outer disable stops the desired-running
  mask. New or resumed counting events clear a stopped counter through standard
  CFG_MATCH SKIP_MATCH|CLEAR_VALUE and set their software baseline to zero.
  Per-event removal updates the desired mask; the outer enable resumes it once.
  Failed allocation unwinds the partial group before that resume.
- Software totals survive descheduling through perf's normal add/del and
  stop/update callbacks. RV32 deltas use a 64-bit mask, and live hardware reads
  use high/low/high retry. Stopped group reads need no carry retry but use the
  same correct callback.

OpenSBI publishes the boolean `nand2linux,coherent-counting` in the PMU DT node
only from the patched firmware's final DT fixup. It is absent in the source DTS.
The driver enables batching only on the nand2linux machine with this marker and
without a PMU IRQ. The read-only sysfs attribute
`/sys/bus/event_source/devices/cpu/n2l_coherent` returns `1\n` for that path,
`0\n` otherwise. An SBI preparation/start/stop/reset failure latches a global
fault, best-effort stops the desired mask, prevents future resume, logs a kernel
error, and makes reads of the attribute fail with EIO until reboot. It exists
for the PMU device lifetime, mode0444. Successful syscalls alone are insufficient
because the kernel PMU callbacks return void; callers must check this status.
The coherent path disables perf mmap direct-user counter access; it uses read()
and SBI control throughout. A fault invalidates the affected sample and terminates the campaign; earlier
rows remain evidence but the campaign is unsuccessful. No filtered or coherent
result is claimed from a stock kernel/firmware combination.

Perf timestamps bracket kernel bookkeeping; they are not a direct measurement
of the exact hardware gate interval. `time_enabled` and `time_running` use perf
context time. A task's context clock stops off CPU; ordinary descheduling does
not itself imply multiplexing. Running time can be shorter if the group could
not run during some scheduled time. Both fields are cumulative across RESET;
report interval deltas for repeated regions.

## API and consumers

[`perf.h`](../../../../src/nand2linux/sw/pmon/perf.h) is the small self-contained
API. The single-file benchmark and Donut embed the same bytes with provenance. Open
creates a pinned exclusive cycles leader, instructions sibling and zero to four
distinct raw IDs. All excludes, inheritance and sampling fields are zero.
Group RESET and ENABLE precede work; DISABLE and group read follow it. The read
includes IDs and enabled/running times. IDs, length, population and time ordering
are checked; EOF, short reads, unexpected IDs, health and syscall failures are
explicit errors. All descriptors are closed after failure, preserving errno.

A successful read can still be incomplete. Raw values and times are retained,
but IPC is unavailable unless running>0 and running==enabled. Counts are never
scaled into an implied simultaneous measurement. Selection is constant within a
campaign; additional events require explicitly separate passes. No console/file
writes occur in the hardware region; health reads occur outside it. Empty-region
controls measure boundary overhead; they do not justify fabricated user-only IPC.

## Provenance and build

OpenSBI remains v1.3.1 commit057eb10b6d523540012e6947d5c9f63e95244e94
(BSD-2-Clause). Linux remains6.12.109, archive SHA256
5484e552a334e15019f4aeba89e5b58f04651cf2f4e24e04de9f152f1c38e3fa
(GPL-2.0 with original per-file notices and UAPI exceptions). Retained public
archives/bundle and notices stay unchanged. Narrow patches live in
[`firmware/patches`](../../../../src/nand2linux/sw/firmware/patches) and the
[frozen Buildroot recipe](../../../../src/nand2linux/sw/linux/buildroot/patches).
The software tool verifies pristine source, stages a separate patched firmware
copy, and records patch hashes and the effective source digest. Old unpatched
firmware cache manifests are rejected. The recipe explicitly selects PERF_EVENTS,
RISCV_PMU and RISCV_PMU_SBI and disables the legacy fallback. Existing approved
clock/RAM/UART values and Files/VGA packages are preserved.

## Qualification

`python3 -m unittest src.nand2linux.tools.tests.test_pmon_patches` applies the
actual patches to retained upstream inputs, then compiles extracted functions
with independent mocked CSR/SBI boundaries. It checks stopped initial writes,
single group mask edges, invalid-group no mutation, partial allocation rollback,
preparation failure, unrelated counter preservation, delta>=2^32, 64-bit wrap,
live low-half carry and helper cleanup/exclusion fields. Evidence goes below
the active worktree's `workdir/pmon/`. This is native source testing, not
a guest execution result. Real patched firmware and kernel compilation and an
independent review precede a physical campaign.

[`qualify.c`](../../../../src/nand2linux/sw/pmon/qualify.c) is a bounded guest
program built with the pinned SDK (`-D_GNU_SOURCE -O2 -static` and existing
RV32IMA flags). `pmon-qualify [loops]` defaults to250000 child iterations and
has a 120-second alarm; accepted range 10000..1000000. Only the firstmate executes it.
It checks all six excludes, sampling, invalid/high-bit raw IDs, and a five-raw
pinned group's allocation failure. Fork/pipe trials block the parent while a
child executes a known two-instruction loop, separately for task and CPU mode,
with two repetitions. Fixed cycle/instret must exactly match raw mirrors1/2;
disabled group reads stay unchanged; resumed regions are nonempty. CPU counting
must include at least the child's known retired instruction count. Raw13/21
exercise accepted named cache/TLB event selection. Reported task-versus-child
and task-versus-CPU comparisons are observations, not universal timing bounds or
claims of interrupt-free execution. Inspect them separately for exclusion
behavior; a PASS for strict invariants alone does not prove physical task
attribution. The benchmark supplies the subsequent workload/raw-event campaign.
