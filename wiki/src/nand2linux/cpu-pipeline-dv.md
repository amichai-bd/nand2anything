# CPU pipeline and benchmark reference verification

<!-- wiki-budget: one plan for the CPU benchmark reference and every pipeline/cache comparison target; each list is a test contract -->

## Strategy

The [platform MAS](platform/MAS.md) owns pipeline and cache timing and the
[common RAM contract](../common/memory/SHARED_CONTRACTS.md) owns memory
latency and collisions. These targets separate the ideal-memory core, the real
cache composition and the full platform; none establishes physical timing, RAM
packing, power or Linux performance. Independent oracles (architectural
decoder, addressed byte memory, identity ledgers) never use RTL control or
observed counts as expectations. Traces, reports and literal images stay under
the selected `workdir/`, including on failure. No new warning disposition is
introduced by the observation fixtures.

## Test map

| Target | Proves |
| --- | --- |
| [`n2l_cpu_profile`](#cpu-benchmark-reference-n2l_cpu_profile) | Benchmark kernels retire exactly; CSR ROI deltas |
| `pipeline_compare.py` | Equal-work baseline/A/B comparison |
| [`n2l_pipeline_dcache`, `n2l_pipeline_icache`](#cache-observation-and-boundaries) | Back-to-back admission, cancel/replay, addressed data |
| [`n2l_pipeline_tq`, `n2l_dcache_tq_admission`](#overlap-partial-stores-and-composed-cpu-boundaries) | Byte merges, fill hold, admission cone |
| `n2l_pipeline_composed`, `n2l_pipeline_trap` | Composed admission, device wait/retry, trap ordering |
| [`n2l_pipeline_fetch_policy`](#directed-eight-line-policy-checks) | Retained lines, LRU, demand priority |
| [`n2l_pipeline_fetch_redirect`](#fetch-redirect-cone-and-deferred-lru-touch) | Redirect cone, deferred touch, liveness |
| [`n2l_pipeline_warm_permission`](#retained-line-and-execute-permission-boundary) | Retained line vs execute permission |
| [`n2l_pipeline_sfence_forms`](#sfencevma-forms) | Five `sfence.vma` forms |
| [`n2l_pipeline_dirty_fence`](#dirty-line-and-outstanding-fence-boundary) | fence.i clean then refill with an outstanding owner |

## CPU benchmark reference (`n2l_cpu_profile`)

The real `n2l_cpu` runs in the ideal-memory
[fixture](../../../src/nand2linux/dv/performance/n2l_cpu_perf_fixture.sv):
combinational instruction RAM, one-cycle data service with a ready-qualified
WB105 alignment register, 25 MHz; no Linux, caches, translation, SDRAM, perf
driver or physical timing, so its IPC never substitutes for board results.
The [compiler helper](../../../src/nand2linux/dv/performance/profile_program.py)
includes the authoritative [`cpu_benchmark.c`](cpu-benchmark.md) with main
renamed, garbage-collects Linux/report code and calls the same noinline
`measured_work` envelope with raw CSR snapshots; no kernel assembly is copied.
Source, binary, tool arguments, compile time, disassembly and symbol ranges are
saved.

| Item | Contract |
| --- | --- |
| Kernels | Independent/dependent ALU; load-use gaps 0/1/3; taken, not-taken, alternating branches; direct/indirect jumps; multiply, divide, remainder; empty; each with 1 and 7 iterations (the Linux quanta stay 1024). |
| Loop counts | Inner dynamic instructions per iteration 18/18/7/7/7/5/5/4/4/4/4/4/6 in that order; empty has no loop and returns ten. |
| Architectural oracle | `machine_model.Machine` decodes the RV32IM program (128 KiB RAM map) and predicts every retired PC, instruction, register write and memory transaction; the scoreboard rejects unexpected traps, poisoned or skipped paths, wrong results, addresses or store values. Accepted data requests are queued and matched through the epilogue to the terminal loop. |
| CSR ROI | Independent order accounting predicts `instret` at the observed public CSR Execute acceptance edge (no constant-lag subtraction); stored snapshot differences must match, covering wrapper and snapshot overhead. Cycle low-read deltas match elapsed edges (absolute reset offset excluded); high halves are zero. Kernel-only retirements are reported separately; the empty run is never subtracted. |
| Diagnostics | Read-only load-use, redirect and M-unit wait counts across the low-read interval: overlapping, not a cycle partition. |
| Artifacts | `cpu-profile.json`, `cpu-profile-retirement.jsonl` (cycle, order, PC, instruction, writes, transactions) and a separate epilogue JSONL. |
| Bounds | Seed 101, 100000 core cycles, 90 s subprocess timeout (cocotb timeout includes image load). Fixture changes must also run `n2l_muldiv_fast` and `n2l_donut_cpu`. |

```sh
CPU_BENCH_TOOL_PREFIX=/path/to/riscv32-buildroot-linux-musl- \
  python3 tools/build/build.py --workdir workdir/cpu-profile/dv \
  test n2l_cpu_profile --verilator /path/to/verilator
python3 -m src.nand2linux.dv.performance.pipeline_compare \
  workdir/baseline/cocotb/n2l_cpu_profile/test \
  workdir/cpu-pipeline/cocotb/n2l_cpu_profile/test
```

A Linux physical count equals a reference count only for the same compiled
image, count and complete ROI. The
[comparison helper](../../../src/nand2linux/dv/performance/pipeline_compare.py)
rejects differing program identity, instruction/address traces or work counts
before reporting cycles, retirement and IPC; data influenced by cycle CSR reads
may differ, so each run's own oracle stays mandatory. The donut target keeps its
two renderer variants, pose and sample count, distinct from pipeline
checkpoints.

## Cache observation and boundaries

`n2l_pipeline_dcache` and `n2l_pipeline_icache` reuse the public
[cache driver](../../../src/nand2linux/dv/pmon/test_pmon_cache.py) with real
adapters, queues and arrays and a five-cycle addressed line memory (no CPU,
MMU or SDRAM). Expected words derive from addresses and explicit stores only.
Seed 101, 10000-cycle driver bound, 90 s adapter timeout.

[Directed vectors](../../../src/nand2linux/dv/performance/test_pipeline_cache.py):
cold/warm reads, five conflicting dirty lines and reloads, loops over 1/2/4/5
nonadjacent lines, page transitions (no unrequested next-page prefetch), and
[back-to-back admission](platform/MAS.md#back-to-back-admission):

- Independent warm hits issue on consecutive cycles; `hit_miss_hit` and
  `miss_hit_release` each cancel and replay one younger lookup; `b2b_hold_mix`
  interleaves hits with two load misses, requiring repeated Q105 holds,
  cancels and replays.
- Three holds cancel exactly their younger Q2 access: a store to the same line,
  a store to another warm line, and a cold load whose reissue opens a second
  hold.
- `store_quota_fill_competition` (slow memory): the fifth cold store miss holds
  on the store quota and cancels the warm load behind it; warm loads then
  compete with fills (witnesses `obs_store_quota_hold`, `obs_fill_waiting`).
- On each cancel edge the cancelled lookup reaches no sink (no tag write, TQ
  lookup or merge, tag response or early read-miss answer) and its Q3 edge shows
  no hit or miss; removing any one gate (tag write, TQ valid, Q3 clear) fails.
- Per-access scoreboard: each access retires once in order; each cancel names
  an access (exact sets where stated); a cancelled access has exactly two
  lookups, others one; stored words are read back; every word matches the
  oracle. `ready_Q103H` follows the same-cycle `mem_hold_Q105H` as `n2l_ctrl`
  does; admission identity is recorded apart from array lookup and RAM
  address/enable.

The pinned baseline's always-enabled RAM constants are never candidate
evidence; a sequential candidate must show the single 128-bit data RAM read
enable and `{set,way}` address (10 bits at 16 KiB, 8 at 4 KiB). Two selected
read edges, buffer installation and architectural commit are separate events.

## Overlap, partial stores and composed CPU boundaries

The D-cache driver models accepted Q102 requests through Q103, MA2 and WB on
the public hold/release contract: independent warm loads at one-cycle
interval, hit/miss/hit and miss/hit response identities under backpressure.

`n2l_pipeline_tq` drives cache/TQ directly: sixteen warm byte masks back to
back, each full-line write checked against the byte snapshot of its store;
sixteen cold complementary pairs keep both stores' bytes through a refill; an
accepted store coinciding with a returned fill; two identical requests make two
writes; drain waits through the final Q3 write and eviction. The merge is
checked in the store's Q2 cycle
([D-cache TQ](platform/MAS.md#data-cache-transaction-queue)); a dirty eviction
is checked against stores accepted at least two cycles earlier.

`n2l_dcache_tq_admission`: consecutive stores to one cold line share one entry
and fill and report the merge in Q2; a store and load merging into an entry with
a ready fill and empty Q1 fire the one-cycle fill hold; a fill landing in a
store's merge cycle keeps its bytes; hitting merged stores write once; more
cold lines than entries wait without loss; six same-set lines reach memory
through dirty evictions. A seeded random stream (stores, held loads, gaps,
fill latency 0–16, six same-set plus two other lines) is checked against byte
memory with drained probes every 200 operations and a final full read. Each
cycle (every other in the random part) the live Q1 request is randomized six
times with state held: merge-buffer next values, modified masks, enables,
allocation and merge-hit vectors, Q2 admission and `req_merged` must not move.
Mutants: no fill hold fails the fill-past-merge assertion; not counting the Q2
lookup fails admission; feeding entries the live request fails the cone check.

`n2l_pipeline_composed` (real CPU, caches, SDRAM model, simulated console)
checks instruction order, every memory request, one-per-cycle warm admission,
Fetch-to-Decode edges and a destructive UART read behind an older RAM miss: it
is admitted back to back (address unknown before Q103), waits (`device_wait`,
no strobe), and executes exactly once after the miss; the first read must wait
exactly once and return `0x5a`; `0xa6` enters after that pop and the second read
returns it; exactly two receiver pops. `n2l_pipeline_trap`: a younger ECALL with
an older cold load in MA2 retires the load first, without repeated effects.

## Fetch comparison measurements

The I-cache vector (three passes over 1, 2, 4, 5 nonadjacent lines, then two
page-edge demands) keeps memory latency, bytes, reset and warmup identical
between checkpoints; new D-cache overlap cases are not compared with baseline
serial cases. The fetch observer records readiness, acceptance identities,
probe/line events and passive installs; an external slot ledger counts misses
at fetch start and prefetch use on success (first use of a residency; replace
without use is an unused eviction; residents at cutoff reported apart;
invalidation and reset clear the epoch). Selected-hit and TQ fill responses end
prefetch transactions even if insertion loses arbitration. Fetch-wait edges
overlapping an earlier-admitted prefetch are reported apart; overlap is not
causal cost. Baseline traces without install fields are replayed by a passive
observer with original fields unchanged; a terminal visible only in the last
sample is a cutoff. No PMON IDs are added.

## Affected fixed-response consumers

PS/2 and VGA bus fixtures use the canonical Q105 response (requests still
accepted at Q103). The VGA scoreboard keeps both stages on hold; two held
setup edges explain the 219-cycle schedule (101 reads, 90 writes, seven holds
unchanged); host arbitration holds the Q104 latch and delivers at Q105. PS/2
compares two back-to-back destructive reads at Q105 without an extra request.
Atomic and MMU players include the alignment edge; the MMU epoch matrix (28
cases) needs 504 cycles within 512. PMON WALK_ACTIVE for root retry, leaf retry
and a successful walk is 3 + 6 + 7 = 16 cycles (as asserted by `test_pmon_mmu.py`).

## Directed eight-line policy checks

`n2l_pipeline_fetch_policy` (real I-cache/array fixture, seed 101, 10000
cycles, 90 s) keeps the strict read-edge, address, line and word oracle:

| Case | Requirement |
| --- | --- |
| `sequential` | Eight consecutive lines: seven one-cycle prefetched deliveries, seven used residencies, exactly nine line reads. |
| `capacity` | Eight lines reused across redirects, a ninth inserted: F90 is the LRU victim, the other seven deliver in one cycle; invalidation forces a reread. |
| `held-line` | The held oldest line (lookup qualified, read enable low) stays a one-cycle hit; the oldest other line is evicted. |
| `ram` | With the speculative RAM response delayed, demand gets the next RAM grant (misses go straight to RAM). |
| `invalidate` | After a speculative RAM admission, all owed responses drain, then a cold refetch. |
| `committed-17`, `committed-35` | Identical demand work; only the committed prefetch's latency differs. Both owners may wait independently ([refill ownership](platform/MAS.md#retained-instruction-lines-and-refill-ownership)); demand-ready edges, RAM admission and completion are equal while the speculative return shifts exactly 18 cycles, landing at commitment + delay. |

An identity ledger spans lookup, probe handshake, RAM request and terminal:
no duplicate or unowned responses, no speculative probe/RAM grant while a
demand owner is reserved, at most two owners and one original speculative
identity, the full miss sequence (lookup → probe-ready → probe → probe response
→ RAM admission → RAM response → terminal; hits shortcut), owners reserved
through their consuming edge, priority judged on the pre-edge demand class.

The fixed-eight rank is checked by the line-identity list oracle in
`pipeline_fetch_retention.py`, shared by policy, ahead and redirect fixtures,
including simultaneous fill/transfer and newer-consumption cases in both ahead
orders and nine-congruent-line set pressure
([platform DV](platform/DV.md#fixed82-retained-rank-and-consumer-verification)).

## Fetch redirect cone and deferred LRU touch

`n2l_pipeline_fetch_redirect` (seed 101, 600 s) models eight slots with exact
recency: refresh in place, else first invalid, else the oldest line other than
last edge's qualified fetch line; insertions enter cold; the line consumed on
the previous edge becomes most recent after this edge's insertion. Every write
uses the predicted slot and a resident lookup delivers that cycle.

- `redirect-storm`: 4000 cycles of branch, JALR, trap, interrupt (during a
  waiting fetch), hold, bubble and fence.i over 19 start lines in five pages;
  every word checked, every fetch delivered within 600 cycles. Each cycle after
  tag init the address is perturbed (each resident, owned, next and a random
  line, read enable on and off), the lookup dropped, read enable and invalidate
  toggled: `obs_cone` (buffer rank/valid/prefetched next state, write and touch
  controls, response/probe/RAM picks, fill line, reserved demand, both channel
  requests) never moves while `ready_Q101H` and admission do.
- `priority-0`..`priority-25`: consume `BASE`, idle 0–25 cycles, demand
  `BASE+64` with prefetch in flight (RAM delay 23, probe 5); speculation may be
  admitted only on the demand's admission edge (exercised by at least one gap)
  until the demand's RAM grant; demand latency exceeds the committed-speculation
  worst by at most one probe delay.
- `cold-line-1`..`cold-line-24`: eight resident lines, `BASE+0xf70` admitted
  unconsumed, demand `BASE+0xf60`, redirect to the cold line and consume four
  words, at least one hold length consuming on the victim edge: data exact, the
  next word refills, the cold line is never reread from RAM.

## Retained line and execute-permission boundary

`n2l_pipeline_warm_permission` (CPU, caches, MMU, SDRAM; G2 fixture; seed 101;
60000 cycles/120 s) executes a line through an Sv32 megapage in S-mode, traps to
M-mode, clears only X, runs `sfence.vma` and revisits (no fence.i). The
physical line stays in a valid slot with lookup/read qualifiers low; the
original instruction retires once; the revisit retires an instruction page
fault at that PC with cause 12, mepc and mtval read back; every word, PC
sequence, both PTE stores and the signature are checked. All 25
`n2l_linux_extensions` programs are unchanged.

## sfence.vma forms

`n2l_pipeline_sfence_forms` (seed 323, 40000 cycles/120 s;
`dv/performance/sfence_forms_program.py`) runs S-mode code on a global identity
megapage, caches a non-global 4 KiB page and a non-global megapage, remaps each
with an S-mode PTE store, fences and rereads:

1. `sfence.vma t0, x0` with `t0` loaded just before (load-use replay covers the operand);
2. `sfence.vma x0, t1`;
3. `sfence.vma s0, t1`;
4. `sfence.vma x0, x0`;
5. `sfence.vma t5, x0` with `t5` in the megapage on another 4 KiB page.

Every reload returns the new frame; the oracle checks eight signature stores in
order, five PTE stores, six retired fences and no trap. Retention of kept
entries is covered by the [TLB scoreboard](platform/DV.md#selective-tlb-invalidation).

## Dirty line and outstanding fence boundary

`n2l_pipeline_dirty_fence` (60000 cycles/120 s): a CPU store replaces one
instruction in a dirty D-cache line (expected 128-bit line from the byte
image). fence.i cleans the line exactly once and only then the I-cache refill
reads RAM and installs the expected line; exactly two stores retire with their
addresses, masks and data. The cold fence executes with a speculative I-owner
outstanding: the ledger keeps it through the consuming edge, its terminal and
128-bit array write precede drain, insertion is disabled only during
invalidation, the sweep starts only after all owed terminals, each fill terminal
coincides with its expected write, and owner drain and cache drain are observed
separately, monitoring through the terminal loop.
