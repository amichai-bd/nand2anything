# Hardware performance monitoring

The canonical cached CPU provides four programmable 64-bit counters in addition
to fixed cycle and retired-instruction counters. Machine software configures the
bank; supervisor/user reads use standard permission-gated aliases. PMON only
observes existing behavior and never controls backpressure or instruction results.
The software consumer owns task scheduling and whole-CPU measurement through the
[PMON software contract](SOFTWARE.md) and [Linux build contract](../../../tools/n2l-linux/SPEC.md).

## Counter interface

| Registers | Addresses | Contract |
| --- | --- | --- |
| mhpmcounter3..6 | B03..B06 / B83..B86 | Writable low/high halves, 64 bits each |
| hpmcounter3..6 | C03..C06 / C83..C86 | Read-only aliases |
| mhpmevent3..6 | 323..326 | Exact selector below; unsupported writes become zero |
| mcountinhibit | 320 | Writable mask 0x7d: CY, IR, HPM3..6 |
| mcounteren/scounteren | 306/106 | Read-permission mask 0x7f, including independent time bit |

Counter slots 7..31 and their low/high aliases and selectors exist as read-zero,
write-ignore registers. Their inhibit/enable bits are zero. Machine probing can
write 1/read back to distinguish available counters, then write all ones to both
halves of a stopped counter to discover its 64-bit width. Read-only alias writes
trap. S-mode requires mcounteren permission; U-mode additionally requires
scounteren. These permission controls never stop counting. Machine CSR addresses
remain machine-only. Unsupported selector bits are not masked into another event.
No mhpmeventh registers, Sscofpmf, Smcntrpmf, sampling interrupt, privilege filter,
supervisor counter delegation, custom snapshot, PC trigger, or extra clock exists.

All counters, selectors and inhibit bits reset synchronously to zero. Each enabled
counter increments modulo 2^64 once per rising edge where its selected event is
asserted. Consecutive occurrence pulses need no intervening low edge. Duration
units are CPU clock cycles: the current physical profile uses 12.5 MHz; focused
DV uses 25 MHz. Convert to time using the actual image clock, not the DV clock.
The existing fixed cycle counter runs during stalls/debug hold when enabled.
Fixed minstret counts nontrap retirements except its own low/high-half writer.
Programmable INSTRET counts every nontrap retirement, including those writers.

## Ordering and group reads

Counter-file and selector accesses serialize behind older Q103/Q104/Q105 instructions.
Reads observe the current value in Q102H. Counter, selector and inhibit writes
commit at the writer's Q105 retirement. A counter-half write suppresses that
counter's increment for that edge and preserves its other half. Inhibit and
selector writes use the old controls on their commit edge, new controls on the
next edge. Other counters continue independently. A stop writer counts in fixed
minstret if the old IR inhibit was clear; a resume writer does not if it was set.

Software sets the desired group bits in one mcountinhibit operation, reads every
stopped low/high pair, then restores the previous mask. This is a coherent stopped
group snapshot; reads consume no counting time while stopped. Software clears or
reconfigures members while stopped. There is no pending PMON event pipeline to
drain. Functional memory requests may remain outstanding at either boundary.

## Event catalog

Names and IDs are the raw-event ABI shared with firmware discovery. Each source
below contributes at most one occurrence per cycle. Independent sources receive
separate selectors; overlapping wait events are not an additive cycle partition.

| ID | Name | Unit | Actual proposed observation / acceptance |
| -- | -- | -- | -- |
| 0 | NONE | none | always zero |
| 1 | CYCLES | cycles | always one; programmable count |
| 2 | INSTRET | instructions | retire_valid && !retire.trap; programmable count |
| 3 | IFETCH_WAIT | cycles | icache fetch_rd_en_Q100H && !ready_Q101H |
| 4 | DATA_HOLD | cycles | dcache mem_hold_Q105H |
| 5 | LOAD_USE_HOLD | cycles | ctrl valid Q102 && load_use_hazard_Q102H, excludes debug/global hold |
| 6 | MULDIV_HOLD | cycles | ctrl muldiv_stall_Q102H, excludes debug/global hold |
| 7 | ATOMIC_HOLD | cycles | ctrl atomic_stall_Q102H, excludes debug/global hold |
| 8 | DATA_ADMISSION_HOLD | cycles | ctrl dmem_stall_Q102H, excludes debug/global hold |
| 9 | BRANCH_REDIRECT | occurrences | ctrl branch_taken_Q102H, accepted redirect including jumps |
| 10 | TRAP_ENTRY | occurrences | ctrl trap_Q102H (synchronous or interrupt, once accepted) |
| 11 | INTERRUPT_ENTRY | occurrences | ctrl irq_take_Q102H |
| 12 | ICACHE_DEMAND_ACCESS | occurrences | icache demand_issue: accepted fetch-buffer miss lookup, NOT L1 miss |
| 13 | ICACHE_DEMAND_MISS | occurrences | !demand_hit_now && !bypass && answered_Q3H && iss_tag_Q3H == CACHE_REQ_DEMAND && pipe_miss_Q3H |
| 14 | ICACHE_REFILL | lines | icache fill_lands, includes prefetch and D-probe forwarding |
| 15 | DCACHE_READ_ACCESS | occurrences | dcache acc_read && ready_Q103H && !mem_hold_Q105H (core/PTE) |
| 16 | DCACHE_READ_MISS | occurrences | core_rd_miss_Q3H || pte_rd_miss_Q3H; exclusive tags |
| 17 | DCACHE_WRITE_MISS | occurrences | answered_Q3H && iss_write_Q3H && pipe_miss_Q3H |
| 18 | DCACHE_REFILL | lines | fm2cache_rd_rsp.valid |
| 19 | DCACHE_WRITEBACK | lines | evict_request, accepted posted dirty line |
| 20 | ITLB_ACCESS | occurrences | qualified non-retry TLB hit or first logical miss; no Bare accesses |
| 21 | ITLB_MISS | occurrences | mmu_start && !data_walk_start && !fetch_miss_pending |
| 22 | DTLB_ACCESS | occurrences | qualified non-retry TLB hit or first logical miss; no Bare accesses |
| 23 | DTLB_MISS | occurrences | mmu_start && data_walk_start && !data_miss_pending |
| 24 | WALK_ATTEMPT | occurrences | mmu_start_Q102H (includes explicitly named PTE retry attempts) |
| 25 | WALK_ACTIVE | cycles | MMU PTE1_READ/PTE1_WAIT/PTE1_CHECK/PTE1_EVAL/PTE0_WAIT/PTE0_CHECK/PTE0_EVAL, excludes IDLE |
| 26 | PTE_RETRY | occurrences | active walker && mmu_pte_retry_Q102H; no idle level count |
| 27 | ICACHE_QUEUE_BLOCKED | cycles | enabled && INV_IDLE && fetch_lookup && !buf_hit_any && !demand_pending && init_done && tq_free_count < 2 |
| 28 | DCACHE_FILL_BLOCKED | cycles | enabled && RAM lookup_valid_Q102H && init_done && !ready_Q102H && (fill_outstanding_Q1H || fm_buf_valid_Q1H || fill_request || miss_now_Q3H) |
| 29 | MEM_FETCH_READ | lines | memory controller accept && pick_fetch |
| 30 | MEM_DATA_READ | lines | memory controller accept && pick_data |
| 31 | MEM_FILL_READ | lines | memory controller accept && pick_fill |
| 32 | MEM_WRITE | lines | memory controller accept && pick_write |
| 33 | MEM_BACKPRESSURE | cycles | sdram_req_valid && !sdram_req_ready |
| 34 | MEM_READ_SERVICE | cycles | inflight_Q1H && !inflight_write_Q1H |
| 35 | MEM_WRITE_PENDING | cycles | writes_pending |


The I-cache demand access is an accepted lookup after a fetch-buffer miss; it is
not necessarily an L1 cache miss. Read misses include core and PTE reads through
the single D-cache pipe; the tags are mutually exclusive. Atomic warmup may
cause a refill without a core read miss. Prefetch and probe-forwarded instruction
fills count as instruction refills. The I-cache queue event measures fewer than two free transaction entries while
demand exists, excluding tag initialization. D-cache fill-blocked counts qualified
RAM lookup cycles refused by the named early-miss, fill-request, outstanding or
buffered-fill admission conditions. It includes qualified PTE and atomic-warm
lookups during fill waits; pure warm_match-only refusal is excluded. Each cycle
counts once even if causes overlap. Neither event claims an exclusive stall
cause; do not sum it with CPU admission hold as a cycle partition.

A logical TLB miss remains pending across PTE-cache retries. Only its first
accepted walk counts as a miss/access; later attempts count WALK_ATTEMPT and
PTE_RETRY separately. Consuming the access or flushing its context clears pending
state; fetch redirect also clears the fetch pending state. A matching TLB entry
that denies permission is an access, not a miss. WALK_ACTIVE counts PTE-read/check
states, including their final/cancel edge, and excludes held DONE state.

Backend occurrences belong to the enabled measurement window containing their
sample edge. A miss can precede stop while its refill follows resume or a task
switch. Counts include speculative/cancelled work, kernel/firmware and interrupts;
they do not encode originating process identity. Task+kernel means the scheduled
interval managed by Linux, not application-only IPC or transaction ownership.
Whole-CPU mode is separate. Do not equate per-task misses with refill totals.

ICACHE_QUEUE_BLOCKED retains its fewer-than-two-free-TQ-entry meaning. The
fetch adapter with eight retained lines and two ahead slots reserves at most two lifetime owners for a four-entry
I-TQ, so legal admission always leaves at least two TQ entries free and event27
is zero. Refusal because both owner records are reserved is a distinct condition,
observed by DV from owner occupancy and public request/admission edges. It does
not redefine event27 or add a PMON selector.

The catalog observes accepted SDRAM owner traffic, downstream backpressure,
read service and pending writes. It does not observe per-owner arbitration
wait, occupancy integrals, refresh-only interference or useful burst length;
the simulation-only [performance-analysis regression](../perf/HAS.md) observes
them in Verilator, and hardware counters for them remain candidates in the
[performance roadmap](../performance-roadmap.md).

## Implementation and verification

[Microarchitecture](MAS.md) owns signal distribution and [DV](DV.md) owns tests.
The implementation is in [the package](../../../../src/nand2linux/rtl/core/n2l_pkg.sv)
and [CSR owner](../../../../src/nand2linux/rtl/core/n2l_csr.sv).
Standard foundation: RISC-V Privileged Architecture, Hardware Performance Monitor,
Counter-Enable and Counter-Inhibit registers; the
[ratified architecture](https://docs.riscv.org/reference/isa/v20240411/_attachments/riscv-privileged.pdf)
and [SBI PMU](https://docs.riscv.org/reference/sbi/v3.0/ext-pmu.html).
