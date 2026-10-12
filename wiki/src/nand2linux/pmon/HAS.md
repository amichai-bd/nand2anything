# Hardware performance monitoring architecture

The cached `n2l_cpu` adds four programmable 64-bit counters to the fixed cycle
and retired-instruction counters, following the RISC-V privileged
[Hardware Performance Monitor](https://docs.riscv.org/reference/isa/v20240411/_attachments/riscv-privileged.pdf)
and [SBI PMU](https://docs.riscv.org/reference/sbi/v3.0/ext-pmu.html). Machine
software configures the bank; Linux owns all six counters through SBI with a
coherent-group patch. PMON only observes: it never backpressures or changes
results. Clock: the CPU clock (25 MHz on the DE2-115 and in focused DV);
convert durations with the image's actual clock.

## Requirements

| ID | Requirement |
| --- | --- |
| PM-R1 | CSR interface, aliases, permissions and absent slots as below. |
| PM-R2 | Each enabled counter adds one per edge its selected event is asserted, modulo 2^64; reset clears counters, selectors and inhibit. |
| PM-R3 | Writes commit at Q105 retirement with the edge ordering below; a stopped group reads coherently. |
| PM-R4 | Each event has exactly the observation in the catalog. |
| PM-R5 | Linux counts coherent groups through patched OpenSBI and driver, exposing health in sysfs. |
| PM-R6 | Unsupported perf options and events are rejected, never approximated. |

## Interface

| Registers | Addresses | Contract |
| --- | --- | --- |
| mhpmcounter3..6 | B03..B06 / B83..B86 | Writable low/high halves, 64 bits |
| hpmcounter3..6 | C03..C06 / C83..C86 | Read-only aliases; writes trap |
| mhpmevent3..6 | 323..326 | Exact selector; unsupported writes become zero |
| mcountinhibit | 320 | Writable mask `0x7d`: CY, IR, HPM3..6 |
| mcounteren / scounteren | 306 / 106 | Read-permission mask `0x7f` including time |

Slots 7..31 (counters, aliases, selectors) read zero and ignore writes; their
inhibit/enable bits are zero. Machine probing can write-1/read-back to find
slots and write all ones to a stopped counter's halves to find its width.
S-mode needs mcounteren; U-mode also scounteren; permission never stops
counting. Unsupported selector bits are never masked into another event. No
mhpmeventh, Sscofpmf, Smcntrpmf, overflow/sampling interrupt, privilege filter,
counter delegation, snapshot, PC trigger or extra clock exists.

Fixed cycle runs during stalls and debug hold when enabled. Fixed minstret
counts nontrap retirements except its own half writer; programmable INSTRET
counts every nontrap retirement including those writers.

### Ordering and group reads

Counter-file and selector accesses serialize behind older Q103/Q104/Q105
instructions; reads observe the current value in Q102H; writes commit at the
writer's Q105 retirement. A half write suppresses that counter's increment on
that edge and preserves the other half. Inhibit and selector writes use old
controls on their commit edge and new ones after; other counters continue. A
stop writer counts in minstret if IR was clear; a resume writer does not if it
was set. Software sets the group's inhibit bits in one write, reads every
stopped low/high pair, clears or reconfigures while stopped and restores the
mask: a coherent snapshot with no PMON pipeline to drain (functional memory
requests may stay outstanding).

## Event catalog

IDs are the raw-event ABI shared with firmware. Each source adds at most one per
cycle; overlapping wait events are not an additive cycle partition.

| ID | Name | Unit | Observation |
| -- | -- | -- | -- |
| 0 | NONE | none | always zero |
| 1 | CYCLES | cycles | always one |
| 2 | INSTRET | instructions | `retire_valid && !retire.trap` |
| 3 | IFETCH_WAIT | cycles | icache `fetch_rd_en_Q100H && !ready_Q101H` |
| 4 | DATA_HOLD | cycles | dcache `mem_hold_Q105H` |
| 5 | LOAD_USE_HOLD | cycles | ctrl valid Q102 `&& load_use_hazard_Q102H`, excluding debug/global hold |
| 6 | MULDIV_HOLD | cycles | ctrl `muldiv_stall_Q102H`, excluding debug/global hold |
| 7 | ATOMIC_HOLD | cycles | ctrl `atomic_stall_Q102H`, excluding debug/global hold |
| 8 | DATA_ADMISSION_HOLD | cycles | ctrl `dmem_stall_Q102H`, excluding debug/global hold |
| 9 | BRANCH_REDIRECT | occurrences | ctrl `branch_taken_Q102H`, accepted redirects including jumps |
| 10 | TRAP_ENTRY | occurrences | ctrl `trap_Q102H` (synchronous or interrupt, once accepted) |
| 11 | INTERRUPT_ENTRY | occurrences | ctrl `irq_take_Q102H` |
| 12 | ICACHE_DEMAND_ACCESS | occurrences | icache `demand_issue`: accepted lookup after a fetch-buffer miss, not an L1 miss |
| 13 | ICACHE_DEMAND_MISS | occurrences | `!demand_hit_now && !bypass && answered_Q3H && iss_tag_Q3H == CACHE_REQ_DEMAND && pipe_miss_Q3H` |
| 14 | ICACHE_REFILL | lines | icache `fill_lands`, including prefetch and D-probe forwarding |
| 15 | DCACHE_READ_ACCESS | occurrences | `acc_read && ready_Q103H && !mem_hold_Q105H` (core/PTE) |
| 16 | DCACHE_READ_MISS | occurrences | `core_rd_miss_Q3H \|\| pte_rd_miss_Q3H` (exclusive tags) |
| 17 | DCACHE_WRITE_MISS | occurrences | `answered_Q3H && iss_write_Q3H && pipe_miss_Q3H` |
| 18 | DCACHE_REFILL | lines | `fm2cache_rd_rsp.valid` (atomic warmup may refill without a read miss) |
| 19 | DCACHE_WRITEBACK | lines | `evict_request`, accepted posted dirty line |
| 20 | ITLB_ACCESS | occurrences | qualified non-retry hit or first logical miss; no Bare accesses |
| 21 | ITLB_MISS | occurrences | `mmu_start && !data_walk_start && !fetch_miss_pending` |
| 22 | DTLB_ACCESS | occurrences | qualified non-retry hit or first logical miss; no Bare accesses |
| 23 | DTLB_MISS | occurrences | `mmu_start && data_walk_start && !data_miss_pending` |
| 24 | WALK_ATTEMPT | occurrences | `mmu_start_Q102H`, including PTE retry attempts |
| 25 | WALK_ACTIVE | cycles | MMU PTE1_READ/PTE1_WAIT/PTE1_CHECK/PTE1_EVAL/PTE0_WAIT/PTE0_CHECK/PTE0_EVAL, including final/cancel edge; not IDLE or held DONE |
| 26 | PTE_RETRY | occurrences | active walker `&& mmu_pte_retry_Q102H` |
| 27 | ICACHE_QUEUE_BLOCKED | cycles | `enabled && INV_IDLE && fetch_lookup && !buf_hit_any && !demand_pending && init_done && tq_free_count < 2` |
| 28 | DCACHE_FILL_BLOCKED | cycles | `enabled && RAM lookup_valid_Q102H && init_done && !ready_Q102H && (fill_outstanding_Q1H \|\| fm_buf_valid_Q1H \|\| fill_request \|\| miss_now_Q3H)` |
| 29 | MEM_FETCH_READ | lines | memory controller `accept && pick_fetch` |
| 30 | MEM_DATA_READ | lines | `accept && pick_data` |
| 31 | MEM_FILL_READ | lines | `accept && pick_fill` |
| 32 | MEM_WRITE | lines | `accept && pick_write` |
| 33 | MEM_BACKPRESSURE | cycles | `sdram_req_valid && !sdram_req_ready` |
| 34 | MEM_READ_SERVICE | cycles | `inflight_Q1H && !inflight_write_Q1H` |
| 35 | MEM_WRITE_PENDING | cycles | `writes_pending` |

Notes:

- **Event 28** counts each qualified RAM lookup cycle refused by those
  conditions once, including PTE and atomic-warm lookups; pure
  `warm_match`-only refusal is excluded. Neither 27 nor 28 is an exclusive stall
  cause; do not sum with event 8.
- **Event 27** keeps its fewer-than-two-free meaning. The fetch adapter (eight
  retained lines, two ahead slots) reserves at most two lifetime owners of the
  four-entry I-TQ, so legal traffic leaves two entries free and event 27 is
  zero (asserted). Owner-credit refusal is a different condition observed by
  DV, not a selector.
- **TLB events.** A logical miss stays pending across PTE-cache retries: only
  its first walk counts as access/miss; retries count 24 and 26. Consuming the
  access or a context flush clears pending; fetch redirect clears the fetch
  bit. A matching entry that denies permission is an access, not a miss.
- **Attribution.** Backend events belong to the window containing their edge:
  a miss can precede stop and its refill follow resume or a task switch.
  Counts include speculative/cancelled, kernel, firmware and interrupt work and
  carry no process identity.
- **Not observed:** per-owner arbitration wait, occupancy integrals,
  refresh-only interference and useful burst length (the simulation
  [performance regression](../perf/HAS.md) observes them).

## Implementation

`n2l_pkg::t_pmon_events` has one boolean per event, `t_pmon_event` fixes IDs,
`t_pmon_cfg` stores a legalized selector and `pmon_selected` is a finite case.
`n2l_csr` holds four 64-bit counters and four 6-bit selectors beside the fixed
counters, each packed bank clocked by one macro with synchronous reset.
Control, MMU, I-cache, D-cache and memory controller each publish a
combinational event struct with unrelated fields zero; `n2l_soc` ORs the three
platform producers' disjoint fields into the CPU, which adds control/MMU,
cycle and retirement fields. No register sits between producer acceptance and
bank sampling. The counter-file hazard drain covers HPM counters, aliases and
selectors; retire-record writes replace only the addressed half; selector and
inhibit next state cannot feed current-edge selection. Two passive MMU pending
bits implement the TLB rule and affect nothing but PMON. A standalone CPU
fixture supplies a zero platform struct (no cache/SDRAM claim). Sources:
[`n2l_pkg.sv`](../../../../src/nand2linux/rtl/core/n2l_pkg.sv),
[`n2l_csr.sv`](../../../../src/nand2linux/rtl/core/n2l_csr.sv).

## Linux software

| Rule | Contract |
| --- | --- |
| Scope | `perf_event_open(pid=0,cpu=-1)`: the calling task while scheduled, including kernel, firmware and interrupt work, excluding descendants and other threads. CPU mode `pid=-1,cpu=0`. Separate campaigns. Kernel permissions apply unchanged. |
| Delegation | OpenSBI sets `mcounteren=0x7f`; Linux `pmu_sbi_starting_cpu` writes `scounteren=0x2` and stops counters (`mcountinhibit=0x7d`). Only time is readable in U-mode, so direct CSR reads are not measurements on this guest; the coherent driver also disables perf mmap direct-user access. |
| Rejections | Any `exclude_user/kernel/hv/idle/host/guest` → EINVAL; nonzero sample period → EOPNOTSUPP; raw 0, unknown or high-bit IDs rejected; unsupported generic/cache events never remapped. |
| Mapping | Generic cycles/instructions → fixed counters 0/2; raw IDs 1..35 on counters 3..6 only. |
| No fallback | Benchmark and Donut use perf; explicit `csr` mode is a legacy control only. |

**Coherent groups.** Upstream starts and stops members individually; the
project patches preserve the group boundary:

- OpenSBI validates a hardware-only mask, initializes the selected RV32 halves
  while stopped, resumes with one `mcountinhibit` write, and STOP inhibits the
  whole mask in one write before cleanup, preserving other bits.
- The Linux driver batches through nested `pmu_disable`/`pmu_enable`: an outer
  disable stops the desired mask; new or resumed events clear a stopped counter
  via CFG_MATCH SKIP_MATCH|CLEAR_VALUE with baseline zero; removal updates the
  mask; the outer enable resumes once; a failed allocation unwinds first.
- Totals survive descheduling through add/del and stop/update; RV32 deltas use
  a 64-bit mask; live reads use high/low/high retry.

Final-DT fixup of the patched firmware alone publishes boolean
`nand2linux,coherent-counting` in the PMU node (absent in the source DTS); the
driver batches only on the nand2linux machine with the marker and no PMU IRQ.
`/sys/bus/event_source/devices/cpu/n2l_coherent` (mode 0444) reads `1\n` on
that path, else `0\n`. Any SBI prepare/start/stop/reset failure latches a
global fault, stops the mask, blocks resume, logs, and makes the attribute read
fail EIO until reboot; callers must check it, since PMU callbacks return void. A
fault invalidates the sample and fails the campaign. Nothing is claimed from a
stock kernel/firmware. `time_enabled`/`time_running` are cumulative perf
context times across RESET (report deltas); a task's clock stops off CPU.

**API.** [`perf.h`](../../../../src/nand2linux/sw/pmon/perf.h), embedded
byte-identically in the benchmark and Donut, opens a pinned exclusive cycles
leader, instructions sibling and zero to four distinct raw IDs (excludes,
inheritance and sampling zero); RESET and ENABLE precede work, DISABLE and a
group read with IDs and times follow. IDs, length, population and time order
are checked; EOF, short reads, unexpected IDs, health and syscall failures are
errors and close every descriptor preserving errno. IPC needs
running == enabled > 0; counts are never scaled. Selection is fixed per
campaign; no I/O in the region. Donut uses CPU0 scope, HUD `CPU0 perf; U+S+M`,
showing IPC `N/A` on permission or incomplete samples
([Donut contract](../../../tools/n2l-console/BUILD.md#donut-performance-measurements)).

**Provenance.** OpenSBI v1.3.1 commit `057eb10b6d523540012e6947d5c9f63e95244e94`
(BSD-2-Clause); Linux 6.12.109, archive SHA256
`5484e552a334e15019f4aeba89e5b58f04651cf2f4e24e04de9f152f1c38e3fa` (GPL-2.0).
Patches: [`firmware/patches`](../../../../src/nand2linux/sw/firmware/patches),
[Buildroot patches](../../../../src/nand2linux/sw/linux/buildroot/patches). The
software tool verifies pristine sources, stages a patched firmware copy and
records patch hashes and effective digest, rejecting unpatched caches. The
recipe selects PERF_EVENTS, RISCV_PMU, RISCV_PMU_SBI and disables the legacy
fallback. The [Linux build contract](../../../tools/n2l-linux/SPEC.md) owns the
image.
