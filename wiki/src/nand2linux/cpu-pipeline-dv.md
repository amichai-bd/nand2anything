# CPU pipeline comparison verification

The [platform architecture](platform/MAS.md) owns pipeline/cache timing and
the [common RAM contract](../common/memory/SHARED_CONTRACTS.md) owns memory
latency and collision behavior. Comparison tests distinguish the ideal-memory
core, actual cache composition, and full platform; none establishes physical
timing, RAM packing, power savings or Linux performance.

## Equal-work core reference

The [CPU profile reference](cpu-profile-dv.md) checks every retired instruction
using an independent architectural decoder. Its JSONL evidence records each
retirement cycle, order, PC, instruction, register write and memory transaction.
The baseline/A/B experiment preserves emitted binaries, memory contents,
response latency, reset, clock convention, compiler and complete measurement
boundaries. The existing Donut target preserves its two authoritative renderer
variants, fixed pose and sample count; those software variants are distinct
from the pipeline checkpoints.

The [comparison helper](../../../src/nand2linux/dv/performance/pipeline_compare.py)
rejects differing program identity, instruction/address traces and work counts
before reporting cycles, retirement and IPC. Register/store data influenced by
cycle CSR reads can differ between implementations; each run's architectural
and temporal CSR oracle remains mandatory. Trace comparison alone does not
verify numerical data or establish an external side-effect count.

```sh
python3 -m src.nand2linux.dv.performance.pipeline_compare \
  workdir/baseline/cocotb/n2l_cpu_profile/test \
  workdir/cpu-pipeline/cocotb/n2l_cpu_profile/test
```

## Cache observation and boundaries

Targets `n2l_pipeline_dcache` and `n2l_pipeline_icache` reuse the public
[cache driver](../../../src/nand2linux/dv/pmon/test_pmon_cache.py). They compose
real adapters, queues and RAM arrays with test-owned addressed line memory
responding after five cycles. They do not contain a CPU, MMU or SDRAM model.
Expected words derive from addresses and explicit stores, independently of
cache tags, selected ways, internal response data and PMON events.

The [directed vectors](../../../src/nand2linux/dv/performance/test_pipeline_cache.py)
cover distinct-address cold/warm reads, five conflicting dirty lines and reloads,
loops touching one/two/four/five nonadjacent lines, and explicit page transitions.
The page-boundary case rejects unrequested next-page prefetch.
[Back-to-back admission](platform/MAS.md#back-to-back-admission) is checked
directly. Independent warm hits issue on consecutive cycles. `hit_miss_hit`
and `miss_hit_release` each cancel and replay one younger lookup.
`b2b_hold_mix` interleaves back-to-back hits with two load misses, so Q105
holds repeatedly while hits continue, and it requires cancels and replays.
Three hold contexts go through the adapter, each with its exact cancelled
access:
- an older load miss with a younger store to the same line;
- an older load miss with a younger store to a different, warm line;
- an older load miss with a younger cold load, whose re-issue misses again and
  opens a second hold context.

In each case the younger access is in Q2 when the hold starts, so it is
cancelled whatever its line. `store_quota_fill_competition` uses slow line
memory. Its fifth distinct cold store miss holds Q105 on the store quota and
cancels the warm load admitted behind it. Back-to-back warm loads then compete
with the returning fills for the lookup slot. Both the quota hold and fill-slot
refusals must occur (fixture witnesses `obs_store_quota_hold` and
`obs_fill_waiting`).

On every cancel edge, the cancelled Q2 lookup must reach no sink: no tag-array
write, no TQ lookup or merge, no tag response and no early read-miss answer.
Its following Q3 edge must show no hit or miss. These sinks are driven only by
the Q2 slot the cancelled lookup owns, so unrelated older work cannot assert
them on that edge. Removing any single cancel gate (tag write, TQ valid or the
Q3 clear) makes `n2l_pipeline_dcache` fail.

A per-access scoreboard covers every stream:
- each access retires exactly once, in order;
- each cancel names an access of the stream, and the cancelled set is exact
  where the case states it;
- a cancelled access has exactly two core read/write lookups (one re-issue);
  every other access has exactly one.

The stored words are read back afterwards.
Every retired word is checked against the addressed oracle. The harness drives
`ready_Q103H` from the settled `mem_hold_Q105H` of the same cycle, as
`n2l_ctrl` does, and samples cancels before the edge.
Each edge records admitted request identity separately from actual array lookup
and RAM address/enable. Queue admission wait is not array read latency.

The pinned baseline reads one tag bank and four data banks continuously;
its fixture enable constants express the original always-enabled RAM interface.
They must not be reused as candidate evidence. The sequential candidate must
observe the actual single 128-bit data RAM read-enable and `{set,way}`
address (10 bits in the 16 KiB product geometry, 8 in the 4 KiB one). Its tag/read response boundaries must follow the owning architecture.
Two selected read edges, buffer installation, and architectural commit are
separate events and must not be conflated.

Both targets use seed 101, a 10000-cycle driver bound and a 90-second adapter
timeout. JSON reports and complete pre/post-edge JSONL traces stay under the
selected workdir, including the trace prefix on an assertion failure.
No new warning disposition is introduced by the observation fixtures.

## Overlap, partial stores and composed CPU boundaries

The D-cache comparison driver models accepted Q102 requests through Q103, MA2
and WB, advancing only on the public hold/release contract. Independent warm
loads require a one-cycle initiation interval; hit/miss/hit and miss/hit runs
check response identities while requests remain offered under backpressure.
This admission interval is distinct from the two physical array read edges.

`n2l_pipeline_tq` drives the cache/TQ directly, bypassing the CPU's admission
restriction. All sixteen warm byte masks execute consecutively; each physical
full-line write is checked against the byte oracle snapshot for its accepted
store. Sixteen cold complementary-mask pairs preserve both stores' selected
bytes through a pending refill, and the public full-line response checks them.
An accepted store must coincide with a returned fill, not merely be offered
then retried. Two identical requests must produce two warm writes. Drain waits
through the final Q3 write and eviction after the TQ releases its entry.
The complementary store's merge is checked in its Q2 cycle, where the TQ
admits it ([data-cache transaction queue](platform/MAS.md#data-cache-transaction-queue)).
A dirty eviction is checked against the stores accepted at least two cycles
earlier: a store accepted in the eviction's preceding cycle is in Q2, misses
on the evicted line and waits in a merge buffer for its own refill.

`n2l_dcache_tq_admission` drives the same cache/TQ fixture with
the Q2 admission obligations: consecutive stores to one cold line join one
entry with one fill and report the merge in each later store's Q2; a store and
a load that merge into the entry whose fill is ready with Q1 empty fire the
one-cycle fill hold and keep their bytes and response; a fill landing in a
store's merge cycle keeps the store's bytes; stores merging into an entry whose
lookup hits each write the array once; more cold lines than entries make
admission wait without loss; merged stores to six lines of one set reach far
memory through dirty evictions, checked by drained probes. A seeded random
stream of stores, held loads, gaps and random fill latency (0-16) over six
same-set and two other lines is checked against the byte memory, with a
drained probe every 200 operations and a final read of every word. On every
other cycle (every cycle in the directed part) the live Q1 request is
randomized six times between settles while the registered state and fill
input are held; every entry's merge-buffer next value, modified mask and
enable, the allocation and merge-hit vectors, the Q2 admission and
`req_merged` must not change. Removing the fill hold fails the fill-past-merge
assertion (and, without it, the race read-back); not counting the Q2 lookup
in the credit fails the admission assertion; feeding the entries the live
request fails the cone check.

`n2l_pipeline_composed` uses the real CPU, caches, SDRAM model and simulated
console. It checks the full instruction order and every accepted memory request,
warm independent load/store admission at one access per cycle,
Fetch-to-Decode edge correspondence, and a destructive UART read directly
behind an older RAM miss. Admission of an ordinary access is
address-independent (its physical address is known only in Q103), so the UART
read is admitted back to back. It then waits (`device_wait`, no device request)
and is retried by the CPU. It must not issue while the miss holds the pipeline,
and it issues only after it. Every waited access must be a UART access that
raises no device strobe while waiting and later executes. The first UART read
must actually wait exactly once and then execute and pop exactly once: a
positive retry witness, so an empty wait list fails. The first UART read must return `0x5a`; a
second distinct byte `0xa6` must actually enter the receiver after that
read's pop and remain resident until the second read returns it. Exactly two actual nonempty receiver pops are required. This is simulation,
not a physical UART action. `n2l_pipeline_trap` checks a younger Execute ECALL
while the older cold load is in MA2, requiring the older result to retire before
the trap and its handler, without repeated memory effects.


## Fetch comparison measurements

The unchanged instruction-cache vector is three passes over 1, 2, 4 and 5
nonadjacent lines, followed by the two explicit page-edge demands. Memory
latency, addressed bytes, reset and continuous warmup are identical between
checkpoints. New D-cache overlap cases are separate from the original baseline
serial cases; their cycle counts must not be compared as identical work.

The fetch observer records public fetch readiness, cache acceptance identities,
probe/line request and response events, and passive buffer-install events. An
external slot ledger counts buffer misses at each requested fetch's start and
prefetch use on successful fetches. Duplicate landing/fill refreshes preserve a
residency's use history. Same-edge install and public consumption marks the
arriving residency used. Public selected-hit and TQ fill responses terminate
prefetch transactions even when insertion loses arbitration; installation is
not transaction completion. Invalidation and reset clear the ledger epoch. A prefetched residency is used on its first successful
fetch; replacement without use is an unused eviction. Unused residents at the
measurement cutoff are reported separately, since later work could use them.
Fetch-wait counts asserted fetch edges without readiness. Wait edges overlapping
a prefetch admitted before that fetch began are reported separately from new
prefetch admissions while fetch waits; overlap alone does not prove causal
stall cost. Full edge traces retain queue/probe/line boundaries for the focused
Phase B demand-priority proof. No new PMON IDs are introduced.

The original baseline traces lack buffer-install and public fetch event fields.
A passive-observer replay supplies those fields with unchanged baseline product,
workload and memory timing; original fields must remain identical. The same
ledger measures baseline, Phase A and Phase B. A terminal visible only in the
last after-edge sample is reported as a measurement cutoff, not stuck hardware.
The nonadjacent comparison loop does not demonstrate useful sequential prefetch.


## Affected fixed-response consumers

PS/2 and VGA bus fixtures use the canonical Q105 response. Their request side
still accepts at Q103; peripheral Q104 data aligns at the next advancing edge.
The VGA scoreboard queues independent byte-memory responses and retains both
stages on hold. Its two explicit held-response setup edges account for the
219-cycle schedule; the 101 reads, 90 writes and seven hold edges are unchanged.
PS/2 keeps distinct back-to-back destructive reads, compares both returned bytes
at Q105, and does not present an extra peripheral request to create the delay.
The separate VGA host arbitration test holds the peripheral Q104 latch before
alignment and checks that release delivers its correct word at Q105.

Atomic and MMU local response players include the fixed alignment edge. The
atomic response model supplies data only after that edge and requires no early
request/completion. MMU epoch vectors retain every cancellation and fresh-leaf
expectation, with no request or architectural result on intervening wait edges.
The same 28-case matrix requires 504 cycles within its existing 512-cycle bound.
PMON walker-active is a cycle count: the root-retry, leaf-retry and successful
walk schedule requires 3 + 5 + 5 active cycles, including response waits.


## Directed eight-line policy checks

`n2l_pipeline_fetch_policy` uses the same real I-cache/array fixture and addressed
bytes as the comparison target, with separate directed workloads and artifacts.
It retains the strict selected-read edge, address, full-line and word oracle.
No CPU, translation permission or dirty D-cache coherence is inferred here.
The deterministic seed is 101, cycle ceiling 10000 and adapter timeout 90 seconds.

- `sequential` fetches eight consecutive lines, draining between demands. It
  requires seven one-cycle prefetched deliveries, seven used prefetch residencies
  and exactly nine unique line reads, rejecting a completion-driven fetch chain.
- `capacity` reuses eight retained lines across redirects, then inserts a ninth.
  Explicit access order makes F90 the expected LRU victim; the other seven old
  lines must still deliver in one cycle. Invalidation must force a new line read.
- `held-line` holds the oldest resident line with lookup qualified and read
  enable low while an already admitted ninth line inserts. The held line must
  remain a one-cycle hit; the oldest eligible other line must be evicted.
- `ram` admits the speculative line to RAM but delays its response while demand
  enters. Demand must receive the first subsequent RAM grant. (A lookup miss
  goes straight to RAM: there is no D-cache probe boundary.)
- `invalidate` asserts invalidation after a real speculative RAM admission,
  waits for all owed terminal responses and drain, then requires a cold refetch.
- `committed-17` and `committed-35` reset and perform identical demand work. Only
  the already committed next-line prefetch's backend latency differs. Demand
  enters on the edge after that commitment. Both owners may wait in the memory
  channel independently ([refill ownership](platform/MAS.md#retained-instruction-lines-and-refill-ownership)),
  so in both runs the demand's probe finishes, then its RAM admission follows,
  while the older speculative read is still outstanding. That read's return
  must land exactly at commitment + delay. Equal demand-ready edges, equal
  demand RAM admission and fetch completion, and an exact 18-cycle shift of
  only the speculative return show that a committed prefetch's backend latency
  is not charged to the demand at the I-cache boundary. Any wait for the shared
  SDRAM transaction belongs to the memory controller, which this fixture does
  not model.

An external identity ledger spans accepted cache lookup, probe handshake, RAM
request and terminal response. It rejects duplicate owners, unowned responses
and speculative probe/RAM grants while any demand owner is reserved. Owners
are limited to two lifetime records and one original speculative identity.
Each miss requires lookup → probe-ready → accepted probe → probe response →
RAM admission → RAM response → terminal completion; selected hits take the
lookup-to-terminal shortcut. Owners remain reserved through their terminal consuming edge.
Priority checks use only the demand class registered before the edge; a
same-edge promotion or demand admission is recorded for the following edges.
Full edge traces and separate
admission/return records are saved even if an assertion fails. These directed
workloads are not included in equal-work baseline/A/B cycle comparisons.


## Fetch redirect cone and deferred LRU touch

`n2l_pipeline_fetch_redirect` uses the same fixture, policy ledger and seed 101
(timeout 600 seconds). Its specified buffer model keeps eight slots and an exact
recency order: refresh in place, else the first invalid slot, else the oldest
line other than last edge's qualified fetch line; insertions enter cold and the
line consumed on the previous edge becomes most recent after this edge's
insertion. Every buffer write must use the predicted slot, and a qualified
lookup of a modeled resident line must be delivered in that cycle.

- `redirect-storm` runs 4000 cycles of branch, JALR, trap, interrupt (taken
  while a fetch waits), hold, bubble and fence.i stimulus over 19 start lines in
  five pages, with real misses, probes, RAM fills and tag sweeps. Every
  delivered word is checked against addressed memory and every waiting fetch
  must be delivered within 600 cycles. Between edges, on every cycle after tag
  initialization, the test perturbs the fetch address (to each resident, owned,
  next and one random line, with and without read enable), drops the lookup,
  toggles read enable and toggles invalidate, then restores the inputs. The
  fixture's `obs_cone` (next buffer rank/valid/prefetched state, buffer write
  and touch controls, response/probe/RAM picks, fill line, reserved demand and
  both channel requests) must never move, while `ready_Q101H` and cache
  admission must move for some perturbations, showing the knobs were live.
- `priority-0` to `priority-25` consume `BASE`, wait 0 to 25 idle cycles, then
  demand `BASE+64` while the next-line prefetch is in flight (RAM delay 23,
  probe delay 5). Speculation may be admitted to a channel on the demand's
  admission edge, never later until the demand's RAM grant. At least one gap
  must exercise that edge. Its demand latency may exceed the worst latency
  behind committed speculation by at most one probe delay.
- `cold-line-1` to `cold-line-24` make eight lines resident, admit `BASE+0xf70`
  without consuming it, start a demand for `BASE+0xf60`, then redirect to the
  cold line and consume its four words. At least one hold length must consume
  the cold line on the edge its slot is the victim of the other line's
  insertion. Data must stay exact, the next word must cost a cache refill, and
  the cold line must never be read from RAM again.


## Retained line and execute-permission boundary

`n2l_pipeline_warm_permission` composes the actual CPU, caches, MMU and SDRAM
model using the canonical G2 fixture. Its literal program executes a line
through an Sv32 megapage mapping in S-mode, traps to a short M-mode handler,
clears only X in the PTE, executes `sfence.vma`, and revisits the original
virtual address. V/R and the aligned physical mapping remain valid. No fence.i
or instruction-cache invalidation is issued.

The oracle requires the exact previously executed physical line to remain in a
valid buffer slot during the denied translation, independently binding virtual
PC and known physical line. Cache lookup/read qualifiers must be low. The
original instruction retires successfully exactly once; the denied revisit
retires an instruction-page-fault record at the exact PC, then architectural
CSR reads must return cause 12, that PC in mepc and that address in mtval.
Every nonfault instruction word and the full retirement PC sequence are checked,
as are both PTE stores and the final signature. Raw cache readiness/data is
not evidence of architectural acceptance.

This separate case preserves all 25 existing `n2l_linux_extensions` programs
and their bounds. It uses seed 101 and the composed 60000-cycle/120-second
limits. Complete samples, retirement records and the literal image are retained
even on failure. It establishes simulation behavior, not physical MMU timing.


## sfence.vma forms

`n2l_pipeline_sfence_forms` uses the same composed CPU/cache/SDRAM target,
with seed 323 and a 40000-cycle/120-second bound. Its literal program
(`dv/performance/sfence_forms_program.py`) runs S-mode code through a
global identity megapage. It reads a non-global 4 KiB data page and a
non-global data megapage, so their translations are cached, then remaps
each with an S-mode PTE store, executes one fence form, and reads again:

1. `sfence.vma t0, x0` with `t0` loaded by the instruction right before
   it, so the load-use replay must cover the fence's address operand;
2. `sfence.vma x0, t1`;
3. `sfence.vma s0, t1`;
4. `sfence.vma x0, x0`;
5. `sfence.vma t5, x0` with `t5` inside the megapage but on another
   4 KiB page than the one read.

Every reload must return the new frame's word. The oracle checks:

- the eight signature stores, in order;
- the five PTE stores;
- the six retired fences (the M-mode setup fence and the five above);
- the absence of any trap.

A fence that left the cached translation, or invalidated another page,
fails on the reload. Retention of the entries a fence keeps is not
architecturally visible; the TLB unit scoreboard
([platform DV](platform/DV.md#selective-tlb-invalidation)) covers it.

## Dirty line and outstanding fence boundary

`n2l_pipeline_dirty_fence` uses the same composed CPU/cache/SDRAM target and
60000-cycle/120-second bounds. Its public CPU store replaces one instruction
in a dirty D-cache line; the independent byte image defines the entire expected
128-bit line, including untouched instruction words. There is no I-to-D probe:
the fence.i D-cache clean writes the dirty target line back exactly once, and
only after that write-back does the I-cache's refill of that line read RAM.
The line it installs, before the replacement instruction executes, is the
expected 128-bit line.
Retirement and accepted memory effects each require exactly the program's two
stores with their expected addresses, masks and data.

The cold fence instruction must execute while an accepted speculative I-cache
owner remains outstanding. An external lookup/terminal identity ledger retains
that owner through the consuming edge. Its owed terminal response and actual
128-bit array write must complete before drain; fetch-buffer insertion must
stay disabled only while invalidation is active. Sweep may start only after
all owed identities terminate. Each owed fill terminal must coincide with its
own physical write, matching the independently expected full line and set;
selected-hit terminals need no fill write. Legal post-sweep work is separate
from the later idle/drained observation. Both owner drain and public cache drain are
observed separately, with neither permitted to hide a pending final array
write. The test continues the side-effect monitor through the terminal loop
until cache drain, avoiding a premature program-end cutoff.

This adds the outstanding-response and dirty-line (fence.i clean then RAM
refill) boundary to the existing canonical self-modifying fence programs; it
does not replace their broader trap campaign. The clean write-back and refill
cycles, array effects, accepted CPU stores, retirement records and original
image are retained on failure.

The fixed-eight retained rank implementation is checked independently by the
line-identity list oracle in `pipeline_fetch_retention.py`, shared by the policy,
ahead and redirect fixtures. Full eight-slot simultaneous normal-fill/owed-transfer
and newer retained-consumption cases run in both ahead consumption orders.
Small/large cache set pressure uses nine congruent lines, verifies initial
one-edge retained reuse, and retains all public PLRU/refill/fence assertions.
See the [owning platform DV plan](platform/DV.md#fixed82-retained-rank-and-consumer-verification).
