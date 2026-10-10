# nand2linux platform contracts

This page owns the module contracts of the one canonical `n2l_`
implementation described in [HAS](HAS.md). N2L1 is the boot protocol of this
implementation.

## CPU, caches and memory

### Boot-only SDRAM ownership

The optional `BOOT_DMA_ENABLE` composition places `n2l_boot_sdram_mux`
between `n2l_mem_ctrl` and the existing SDRAM controller. The production
default remains pending full integration qualification. The DMA qualification
QSF explicitly sets `BOOT_DMA_ENABLE=1`; a fit with the parameter at zero is
a UART-loader (N2L1) fit and cannot qualify this path.
In enabled mode a cold reset grants DMA ownership and holds
the CPU, caches, bus devices and `n2l_mem_ctrl` in functional reset while the
SDRAM sequencer initializes and refreshes. The DMA port has the controller's
one 16-byte line request and one read response; it does not own SDRAM pins or
refresh. Requests must be 16-byte aligned, and an accepted write must have a
nonzero byte mask. The mux passes `ready` and read response only to the owner.

`verified_release` is supplied by the boot DMA engine only after its
stored-SDRAM verification and UART handoff; the mux does not compute it.
A release concurrent with an
outstanding or offered DMA request, an invalid request, or an unexpected DMA
response latches a boot fault and keeps the CPU reset until cold reset. A clean
release stops DMA admission, waits for SDRAM initialization and idle, then
grants CPU ownership once. A request offered after this transfer is refused
and recorded as a protocol fault without taking SDRAM away from the running
CPU. In DMA-enabled mode the warm-reset supervisor first halts producers,
drains CPU/cache traffic and commits the controller's safe reset boundary.
Only its subsequent functional reset resets the mux to DMA ownership, clears
the boot record and image epoch, and keeps the CPU held until a second verified
release. The supervisor's release wait requires SDRAM readiness while caches
remain held; a verified release is admitted only when the supervisor is idle
and has no sticky fault. Cache tag sweeps occur after the next CPU release. Failed
quiescence or reinitialization cannot silently change ownership. The non-DMA
profile retains its CPU-restart behavior.
In the MC50 composition supervisor READY is not an instantaneous public
DMA-drained publication. After warm reset falls, the CPU-registered
`warm_control_q` clears at the next CPU edge; the aligned MC boot view consumes
old owner/reset status at that same edge and publishes the rearmed DMA status
at the following common edge. CPU samples that OLD publication at its next
edge. For a drained/no-offered-DMA warm recurrence, all public rearm predicates
must therefore hold no later than the next CPU PRE-edge after the first CPU
PRE-edge observing supervisor READY (earlier visibility is permitted). This is
existing register/enable visibility, not a new architectural request period.
CPU boot hold remains asserted, verified release remains separately registered
and qualified, and pending/mailbox ownership survives until actual mux
acceptance. No CPU release or invented completion is permitted during the gap.
There is no runtime DMA or cache
coherence protocol. The optional `R` path reads one stored
16-byte line at a time after previous writes drain, then emits a bounded
CRC-protected response. It has no separate SDRAM owner or runtime access.
The final release checks that earlier reply queues are empty before `G` and
that the shared PHY is drained at admission and again after transmitting `g`.
The queue-empty condition remains true during `g`; the PHY-drained signal
naturally falls while that reply is on the wire and cannot itself be the
release module's continuous epoch-stability condition.

The RV32IMA/Sv32 CPU has six stages: Q100 Fetch, Q101 Decode, Q102 Execute,
Q103 MA1/tag, Q104 MA2/data and Q105 Writeback/retirement. MMU/TLB,
reservations, exceptions and fences retain their architectural contracts.
Each cache has 16-byte lines; the D-cache replaces by the MRU bit flip and the
I-cache by tree-PLRU (see [cache geometry](#cache-geometry)). The board top selects each
side's set and way counts through the `n2l_soc` parameters
`ICACHE_SET_ADRS_WIDTH`/`ICACHE_WAY_WIDTH` and
`DCACHE_SET_ADRS_WIDTH`/`DCACHE_WAY_WIDTH` (both four-way in the product; see
[cache geometry](#cache-geometry)). Preserve miss queues,
byte-mask merging, dirty writeback, instruction refill probing of data-cache
lines, fetch buffering and fence.i invalidation/drain. The data-cache miss hold
and page-table retry interfaces belong to this pipeline; the older destination
blocking-word adapter is not a substitute.

The D-TQ fill-existence predicate reduces the ready-entry membership directly;
the rotating winner selector independently chooses the entry to install. This
keeps admission independent of priority encoding without changing fill order.

### Retained instruction lines and refill ownership

The fetch adapter retains eight 16-byte physical lines across branches. A qualified
buffer hit supplies Q100 for capture in Decode at the next edge. A cache hit
still uses exactly the tag/data read edges; its Q3 full line can directly supply
the current fetch and enter the buffer on its consuming edge. Buffer lookup does
not bypass translation, execute permission or redirect qualification.

Eight unique 3-bit ranks give exact LRU among valid entries. Only accepted
instruction consumption promotes an entry; a held PC is not repeated use.
Refresh a matching line in place without changing its rank, else use the first
invalid slot, else replace the oldest slot other than last edge's qualified
fetch line. That protects the line during downstream hold. Every unconsumed insertion
enters cold, including a demand whose fetch has redirected. Close the victim's
rank gap, insert, then apply the touch of the line consumed on the previous
edge last. Invalidate wins over insertion/touch and clears the pending touch.
The unused-prefetch marker clears with that touch; a duplicate refresh preserves it.

Victim eligibility is compared from registered ranks in parallel, preserving
first-slot priority for equal ranks and excluding the previous qualified lookup.
Cold population uses a balanced fixed-eight sum. Insertion, the older owed
transfer touch, and the newer previous-edge consumption each read an immutable
rank snapshot; every slot updates in parallel within that snapshot. These are
combinational intermediate values, with the existing rank registers and edge
unchanged. A stage cannot read a selected rank from an array that its own
iterations are modifying. No additional lookup, delivery or ownership stage is
introduced.

The buffer's next state uses only registered state and cache/fill responses:
the current fetch address, lookup and read enable (late, after a redirect or
trap) do not reach ranks, victim choice or insertion. A redirected fetch that
consumes a cold line on the very edge another insertion evicts it is served
correctly that edge; its next word costs a cache refill.

Only consumption requests the immediately following physical line as an original memory-prefetch. Completion
alone cannot create a speculative chain. A wanted line waits until admission,
a newer consumed line replaces it, and fence.i clears it. Prefetch stays within
the same 4 KiB page and RAM window; resident and already-owned lines are excluded.
A new unresolved qualified demand has admission priority. Original
memory-prefetch admission waits while that demand is not ready. Once a demand
already owns its lookup/RAM reservation, a hit-only ahead lookup may overlap
its backend wait on the other owner; it cannot start speculative MC traffic.

Two independent ahead slots hold physical tags, full 128-bit lines, a wanted
lookup flag and a consumed-transfer flag. A registered window originates at an
admitted demand or a line consumed on the previous edge, and offers its next
two lines only within the same physical 4 KiB page and RAM window. Repeated
words of one origin line do not retry dropped offers; lookup completion cannot
create another window. Demand admission wins, then the original memory-prefetch,
then an additional ahead lookup. Additional admission requires a currently
qualified fetch in the registered origin/window, no new demand need, free
owner/TQ credit and no active speculative lookup. This adds no translation
request, BTB target lookup, delivery width or cache read stage.

Ahead hits can supply the qualified instruction directly. Consumption transfers
the complete line into retention on the following edge; a normal selected hit
or fill insertion wins the single retention port. Every conflicting consumed offer
keeps its data/transfer flag and owed touch until its own insertion. Window
replacement waits until all consumed slots have inserted; successful insertion
of the other slot cannot discard it. Older consumption transfers/touches first.
The consumed transfer applies its owed touch when it first enters retention,
then any newer previous-edge retained consumption is touched last. A conflict
defers that owed insertion/touch together; unconsumed responses still insert cold. A matching completed line is preserved when the
window slides; unrelated unconsumed offers are discarded when its origin
changes. Fence/reset clear both offers, transfer and pending window metadata.
Inactive/faulted translation cannot admit extra lookups or consume data.

An additional lookup retains its original `ahead` identity in the lifetime
owner. At exactly its valid Q3 RD-lookup MISS, a qualified matching demand
promotes first, including promotion on that answer edge. A promoted owner
continues ordinary miss service. Otherwise the I-only boolean
`i_lookup_cancel_Q3H` names the current answering extra lookup: it returns that
owner and the matching I-TQ entry once, and suppresses its far-fill request.
It cannot name a HIT, FILL/install, merged `mb_hit_cancel` answer, original
memory-prefetch or unrelated queued entry. Cancellation is restricted to LOOKUP;
once a promoted request is presented/held at MC, it remains irrevocable.
An original wanted memory-prefetch matching an extra lookup stays pending; if
the extra misses and is dropped, it can retry under the original policy.
The D adapter and direct D-cache/TQ composition tie cancellation inactive.

Two fixed owner records reserve capacity at lookup admission, before hit/miss
classification. Each retains line, original speculative identity, effective
demand class and returned full-line data. LOOKUP transfers the same credit on
miss to WAIT_RAM; it never allocates another credit. A hit returns credit only
on consumption of its selected response. A miss advances through WAIT_RAM, RAM,
RESPONSE and INSTALL; it goes straight to RAM, with no D-cache probe (I/D
coherence is the `fence.i` D-cache clean below); INSTALL holds credit until the final TQ
fill response and corresponding array-write edge are consumed. TQ entry release
alone does not release ownership. The speculative credit is separate: at most
one originally speculative owner holds it, even after promotion to demand, and
it returns when that owner's line is delivered (entry to INSTALL), not at the
end of INSTALL. A second speculative owner may therefore exist only while the
first installs, so a sequential miss stream's next-line prefetch is not starved
by the previous line's installation.

A qualified current fetch matching either record promotes its effective demand
class at that edge; RAM and response arbitration read only the
registered class, so the promotion takes part from the next edge. Deduplication
still includes the initial tag/data lookup interval, before any miss has become
a far-fill request.
Original cache response identity never changes. The RAM owner index retains
accepted identities; physical record reordering is unnecessary.
An unreserved third demand cannot prevent older owed owners from progressing.

New speculative RAM work is deferred while any registered demand remains
unresolved. On the single edge that admits a new demand lookup, an already
waiting speculative owner may still take a free RAM channel; the demand then
waits for at most that one speculative transaction. A cache hit has
priority over retained fill delivery to the single buffer insertion port; the
fill response remains owned until it can be delivered once.

`line_req.valid` offers a RAM-channel request; acceptance requires
`line_req_ready`. A presented request retains its address and owner ID while
stalled. Both lifetime owners may wait in MC independently, and the returned
ID selects the corresponding owner record. Once accepted, the line remains
irrevocable until its response.
The controller retains a stable held SDRAM transaction; class service follows
the rotating policy in the pending-store concurrency contract below. A demand arriving after speculative RAM capture may wait
for that transaction; this committed delay is distinct from new admission
priority. No controller timing, cache capacity or clock changes follow from the
fetch-buffer policy.

Fence.i immediately suppresses delivery/insertion and stops new lookups/wanted
prefetches. All owed probes, RAM reads, retained returns and TQ installations
continue during drain. The same pulse starts the D-cache clean (below). Only
after both owners and all cache response effects have completed, and the
D-cache clean has posted its last write-back (`dclean_busy` low), are the
I-cache valid flops cleared, in one cycle (no tag sweep). No post-fence fetch
can therefore reach memory before the clean's write-backs are in the MC write
buffer, whose read merging serves every read channel, fetch included.

**D-cache clean (`fence.i`).** The clean makes every earlier store visible to
instruction fetch the ISA-standard way. It is the only I/D coherence mechanism:
the I-cache refills from RAM without probing the D-cache, so software that
writes code must execute `fence.i` before running it (RISC-V Zifencei).

1. DRAIN: the core is held (`ready_Q102H` low, `busy_Q102H` high), and a new
   host read waits for the whole clean. Everything older finishes: admitted
   accesses, store misses waiting in a merge buffer (their fills install),
   and host reads already issued. DRAIN also waits for the I-cache to have no
   fetch owner or RAM offer in flight (`fetch_quiet`), and it ends only in a
   cycle in which nothing issues into the cache.
2. SWEEP: one `CACHE_CLEAN_LU` lookup per cycle per set, 256 in the product
   geometry. A clean never hits or misses. It writes back its set's first
   dirty (valid and modified) way through the fill-victim `DIRTY_EVICT` path,
   and only that way's modified bit clears; valid, tag and replacement state
   are kept. When another dirty way remains (`clean_more` in Q2), the same set
   is looked up again in the next issue slot, and the pipe's Q3-to-Q2 set
   forwarding shows it the cleared bit. Dirty ways of one set therefore clean
   back to back, and a fence costs one lookup per set plus one per further
   dirty way of a set.
3. Credit: each clean in flight reserves one write-buffer entry until the MC
   counts its write-back. A clean issues when the dirty cleans in Q2 and Q3,
   plus itself, fit the free entries (`wr_free`, exported by `n2l_mem_ctrl`).
   No other cache writer is active during the sweep, so every owed write-back
   finds its entry. A full write buffer stalls the sweep, which never drops or
   overflows. A set whose repeat could not issue is revisited first.
4. The sweep ends when every set has been issued and no clean is in Q2 or Q3,
   so the last write-back has been posted. With caches disabled there is
   nothing to clean, and DRAIN returns to idle.

The D-cache counts fences, busy cycles and lines written back by the clean.
Old responses cannot repopulate
the buffer. Warm-reset drained likewise includes final installation and pending
bypass service. CPU/SoC and passive cache fixtures are consumers of this
ownership contract.

### Integer multiply and divide

`n2l_cpu` connects the Q102H execution slot through `n2l_exe` to
`n2l_muldiv`. Admission captures the operation, operand magnitudes and signs.
MUL, MULH, MULHSU and MULHU capture one full-width unsigned 32×32 inferred
product in a 64-bit register. Existing sign correction selects the signed or
unsigned high half; MUL selects the low half. The inferred multiplication is
compatible with the Cyclone IV E embedded multipliers; actual resource mapping
and timing are synthesis acceptance evidence, not a simulation claim.

Multiplication spends one RUN cycle after admission and then presents DONE:
two Q102H wait cycles including admission. DIV, DIVU, REM and REMU retain
32 restoring-division iterations and 33 wait cycles including admission.
Divide-by-zero, signed overflow and remainder sign follow RV32M. No divider
algorithm, CPU clock or pipeline forwarding/control contract changes.

DONE holds busy, valid and the captured result until `ready_Q102H` consumes
it; changing live operands cannot affect the result. Synchronous reset cancels
both RUN and held DONE without producing a later stale result. Control admits
no operation during replay or pipeline hold, and architectural retirement
is owned by the Q105H boundary. Consumers are the canonical
CPU in `n2l_soc` and the direct arithmetic/CPU verification fixture described
in [DV](DV.md#bounded-cpu-arithmetic-verification).

### Canonical atomic completion and reservation boundary

The atomic unit guarantees no duplicate effect, a precise result and reset
ownership. Cache-miss latency is resolved before atomic admission;
the local atomic unit has no blocking-adapter `backend_wait` input. An admitted
LR/AMO issues one word READ, consumes its two-edge response after a WAIT state, in MODIFY,
and issues at most one word WRITE. SC omits READ. Physical address, virtual
retirement address, operation and operand are captured at admission; later
changes to live inputs do not change the admitted operation.

DONE holds the completed result and effect until stage advance is permitted;
holding DONE never reissues a memory operation. LR/AMO returns the old word;
SC success returns zero and failure returns nonzero without a store. A failed
SC consumes the reservation just as a successful SC does. The reservation is
one physical word: LR replaces it, SC/AMO and an issued same-hart store or
trap/mret redirect invalidate it. When an older store's clear coincides with
the younger LR completion, LR creation wins. Synchronous reset cancels local
ownership and reservation; it cannot roll back a memory write already accepted.
An external coherent maintenance writer is not introduced by this local
contract. Host/cache maintenance policy and integrated invalidation witnesses
are separate obligations; local clear-input testing is not their
substitute.

Canonical atomic sequences warm their cache line before the fixed-latency
READ/MODIFY sequence starts; a cold lookup cannot start that sequence until
data readiness is established. The held Q102H owner and its captured request
remain distinct from the ordinary Q103H store owner. Two identical stores
from different advancing instructions are two accepted effects, not duplicate
requests to suppress by comparing payload bits.

The preserved canonical reservation policy clears on any issued same-hart
ordinary store or trap/mret redirect. It is not qualified by store address;
software must accept a nonzero SC failure after such a store even to another
line. This is not coherent external-agent maintenance: host RAM writes while
caches are live are prohibited by the existing SoC contract. The local atomic
gate covers explicit clear/reset input semantics; composed verification must
separately prove real invalidation wiring and CPU/cache ownership. No
different-line-survival or external-coherence claim is inferred from this
canonical policy. The [canonical atomic DV contract](DV.md#atomic-instruction-encodings)
owns the instruction-level evidence and its composed-evidence boundaries;
those results do not broaden this single-hart reservation policy.

New-fetch readiness and redirect acceptance are separate. While a debug halt
is requested but an older memory operation is still draining through Q105H, an
advancing Q102H redirect (taken branch or jump, trap, mret/sret, refetch)
updates the fetch PC and kills the younger word even though no new fetch is
admitted. Branch, trap and refetch redirects are suppressed during a pipeline
hold (acknowledged halt or data-cache miss hold), so a frozen slot redirects
exactly once, when it advances after the hold. Fetch holds its PC whenever
neither an accepted redirect, a debug PC reset nor an ordinary fetch advance
occurs, and an assertion requires every redirect to belong to a valid
advancing slot. The control and fetch stages implement this contract; a
taken branch consumed during the
drain without its redirect would retire and lose its target across the halt.
A [branch prediction](#branch-prediction) redirect follows the same rule: a
fetch-stage prediction is part of an ordinary fetch advance, and a decode-stage
prediction redirects only on the edge its slot enters Q102H.

Each cache has one tag RAM with one row per set, and **one (sets x ways)x128
data RAM**. The D-cache row holds one tag/valid/modified/MRU record per way. The
I-cache row holds the tags and the set's tree-PLRU bits; its valid bits are one
flop per way and set, and it has no modified state. The data RAM is
addressed by `{set, way}`. In the product I geometry (64 KiB, 8 ways) it is
4096x128 with `{set[8:0], way[2:0]}`; in the 16 KiB four-way D geometry it is
1024x128 with `{set[7:0], way[1:0]}`; in the 4 KiB profile it is 256x128 with
`{set[5:0], way[1:0]}`.
Each is an `n2l_cache_array` backed by the common
[`n2a_sdp_ram_enabled`](../../common/memory/SHARED_CONTRACTS.md#enabled-simple-dual-port-same-clock-ram).
An ordinary lookup first enables the tag read; comparison then selects the
sole line address. Only a hit enables the data read. Store/probe hits select
the matching line; a dirty refill reads its victim before overwriting it;
clean fills and demand misses perform no data read. Writes have an independent
port. Same-edge read/write returns OLD_DATA; the cache forwards the preceding
Q3 write from its Q4 record into the selected Q3 line to preserve adjacent
store byte merges and load/probe visibility.

### Branch prediction

The fetch stage (`n2l_if`) predicts control transfers. Every prediction is a
hint: it only chooses the next fetch address, never instruction bytes, and is
checked against the prediction carried with its slot before any younger word
can retire. A stale or aliased prediction therefore costs a redirect, never
correctness. The return-address stack and the branch target buffer are
adapted from nand2doom #264 (`src/nand2doom/rtl/core/n2d_if.sv`), with a
different stage and policy; n2l owns its copy. `BTB_ENTRIES` and `RAS_DEPTH`
are `n2l_if` parameters (defaults 64 and 8); 0 removes either. The sizes and
constants live in `n2l_if`, the only user; as `n2l_pkg` constants they would be
unused in every closure that compiles the package without the fetch stage.

Without a prediction a taken branch, jal or jalr resolves in Q102H and costs
two bubbles (the killed Q101H word and the cycle the target is fetched).

| Stage | Predicts | Cost when right |
| --- | --- | --- |
| Fetch (Q100H) | A direct-mapped BTB indexed by the virtual `pc_Q100H` word bits above the byte offset and tagged by the next 14 bits. A valid entry whose two-bit counter is at least 2 makes the next PC its stored target, or the RAS top for an entry that is a return (no prediction while the RAS is empty). | 0 bubbles |
| Decode (Q101H) | A slot the BTB did not predict taken: a `jal` with a word-aligned target (`pc + imm`), or the canonical return `jalr x0, 0(ra)` while the RAS is not empty (its top). There is no static rule for conditional branches. | 1 bubble |

A decode-stage prediction redirects fetch only on the edge its slot enters
Q102H (control takes it and no older redirect applies). It drops the word
fetched that cycle and leaves Q101H a bubble, but it does not flush the slot
itself.

Checks, in order, all against the prediction carried with the slot:

1. **Not a transfer (decode).** A word the BTB predicted taken that is no
   branch, `jal` or `jalr` (a stale entry, for example code rewritten before
   a `fence.i`) refetches its successor (`pc + 4`) as it enters Q102H, the
   same way as a decode prediction, and carries no prediction into Q102H.
   Fetch and decode classify by opcode. A reserved encoding of a branch or
   `jalr` opcode (branch funct3 2 or 3, `jalr` funct3 other than 0) therefore
   keeps its prediction into Q102H. There it decodes illegal and takes exactly
   one illegal-instruction trap (mepc = the word, mtval = the encoding). The
   trap redirect squashes the predicted path and trains nothing. An assertion
   requires every predicted-taken Q102H slot to be a branch, a jump, or such an
   illegal word.
   The check runs in decode, not Q102H, because a non-transfer in Q102H can be
   any instruction: a load or store waiting for D-cache admission, a
   multiply/divide or a held atomic. A Q102H redirect for it would have to
   wait for those stalls, putting `dmem_stall_Q102H` (the D-cache admission
   path) on the `next_pc` select. A branch or jump never waits for them, so
   the Q102H checks keep today's branch-redirect gating.
2. **Direction (Q102H).** A branch predicted taken that resolves not taken
   redirects to its successor (`n2l_exe` steers `pc + 4` onto the branch
   target).
3. **Target (Q102H).** A taken transfer redirects to its resolved target
   unless it was predicted taken with exactly that target.

Q102H applies both under the existing branch-redirect gating (valid slot, no
replay stall, no pipeline hold, no trap redirect). A misaligned resolved
target still replays as a fault and never redirects.

Training happens from Q104H, after the replay point, on the edge the slot
retires into Q105H. A slot killed by an older replay, replayed itself, or
trapping in Q102H trains nothing, so a re-executed call never pushes twice.

- **Taken transfer:** allocates or refreshes its BTB entry. A new entry starts
  weakly taken (2), a refresh increments the counter; target and return kind
  are rewritten.
- **Not-taken branch:** decrements its own entry; an alias is not evicted.
- **Non-transfer matching an entry:** invalidates it.
- **RAS:** a call (`jal` or `jalr` with `rd = ra`) pushes `pc + 4`, and the
  canonical return pops. The stack is circular (a push when full overwrites
  the oldest entry). A trap taken in Q102H empties it.

The BTB is never cleared by `sfence.vma` or a satp access. Tags and targets
are virtual and unqualified by address space; the check above makes reuse
across processes safe, and the Linux user processes share their text
addresses. `fence.i` does not clear it either: rewritten code is covered by
the decode check and by Q102H.

**Timing (25 MHz).**

- **Fetch lookup:** reads the registered `pc_Q100H`, a 64:1 entry select and
  a 14-bit compare in parallel with the I-TLB and retained-buffer compare,
  and selects one more `next_pc` input after the existing fetch-advance
  priority.
- **Decode prediction:** reads the Q101H registers (instruction, PC, one
  adder) and the RAS top.
- **Q102H target check:** a 30-bit equality on the resolved target, parallel
  to the branch condition.
- **Training:** from registers only.

### Cache geometry

The I-cache and the D-cache each have their own geometry: a set-index width
and a way-index width (log2 sets, log2 ways). `n2l_soc` takes
`ICACHE_SET_ADRS_WIDTH`, `ICACHE_WAY_WIDTH`, `DCACHE_SET_ADRS_WIDTH` and
`DCACHE_WAY_WIDTH`. It passes them to `n2l_icache`/`n2l_dcache` and down to
`n2l_cache_top`, `n2l_cache_pipe_wrap` and `n2l_cache_pipe` as `SET_ADRS_WIDTH`
and `WAY_WIDTH`. The defaults live in the
[package](../../../../src/nand2linux/rtl/ls/n2l_cache_pkg.sv):

| Geometry | Sets x ways | Size | Split: tag / set / offset | Tag RAM | Data RAM |
| --- | --- | --- | --- | --- | --- |
| DE2-115 product I-cache (D2) | 512 x 8 | 64 KiB | `[31:13]` / `[12:4]` / `[3:0]` | 512x159 (tags + 7 PLRU bits; valid bits in 4096 flops) | 4096x128 |
| DE2-115 product D-cache | 256 x 4 | 16 KiB | `[31:12]` / `[11:4]` / `[3:0]` | 256x92 | 1024x128 |
| Small eviction-pressure profile of either side (DV only, no product consumer) | 64 x 4 | 4 KiB | `[31:10]` / `[9:4]` / `[3:0]` | 64x100 | 256x128 |

The way is chosen by tag match or replacement, never by an address bit. Each
side has an elaboration rule in the cache pipe:

- **D-cache, virtually indexable.** One way (sets x 16 bytes) must not exceed one
  4 KiB Sv32 page; the pipe rejects a larger D set count at elaboration. In the
  16 KiB geometry a way is exactly one page, so the tag is the physical page
  number and the set index lies inside the page offset. A virtual and its
  physical address therefore select the same set, and a virtually-indexed,
  physically-tagged lookup needs no alias handling
  ([data-side VIPT](#data-side-vipt-and-late-faults)). D growth beyond 16 KiB
  adds ways; the address split does not change.
- **I-cache, physically indexed and tagged.** Fetch looks up the translated
  physical address (the retained fetch buffer holds physical lines too), so an
  I way may span more than one page. A larger I set count is accepted, and
  its set index may use translated address bits.
- **Both sides** need at least two sets and two ways.

Line size, write-back/write-allocate and every hit/miss/fill/evict edge are
identical in every geometry.

Replacement differs per side. A fill takes the first invalid way, else:

- **D-cache: the MRU bit flip.** An access sets its way's MRU bit; when every
  bit would be set, only the accessed way stays set. The victim is the first
  way whose bit is clear.
- **I-cache: tree-PLRU** with ways - 1 bits per set, stored in the set's
  record. The bits are in heap order: node n has children 2n+1 and 2n+2, and
  the leaves after the last node are the ways. A clear bit sends the victim
  search to the left subtree and a set bit to the right. A hit or fill points
  every node on its path away from the accessed way.

Invalidation differs per side:

- **D-cache.** The reset tag sweep clears one set per cycle (256 cycles in the
  product geometry). It has write-port priority and suppresses admission until
  complete. The warm-reset release bound covers this sweep.
- **D-cache on `fence.i`.** Nothing is invalidated. The clean (above) writes
  back modified lines and keeps them valid.
- **I-cache.** Reset and `fence.i` clear the valid flops in one cycle; its tag
  RAM is never swept. The stale tags and PLRU bits are harmless, because a way
  is valid only after a fill writes its tag. Data storage is not reset. Backend selection remains in the
source registry/QSF; Intel read enable reaches primitive `rden_b`. A 128-bit
logical port is not a claim of one physical M9K or any power/area improvement.
The changed geometry requires a future fit before hardware qualification.

### Pipeline and selected-array edges

E denotes the rising edge accepting a ready Q103 request, distinct from any
Q102 admission wait. Signals in a row are the values after the indicated edge.

| Edge | Cache | CPU owner and result |
| --- | --- | --- |
| E-1 | Request enters Q103 | Execute result/control enters MA1 |
| E | Tag RAM reads accepted set; Q2 compares tags and selects line | Control/payload enters Q104 MA2; load cannot forward |
| E+1 | Selected data RAM reads once; Q3 response is immediately available | Control/payload enters Q105; load result forwards without another output register |
| E+2 | A back-to-back next owner reads selected data (its tag read was E+1) | Q105 RF write/retire/instret sampled once if not held |

Thus a ready hit uses exactly two read edges E/E+1. Admission wait and miss
service are separate. A valid buffer hit at Q100 is captured with virtual PC,
instruction and ranked fault bits into Q101 on one edge. Decode holds that
complete record during stall; redirect discards both Decode and incoming fetch.
The fetch walker starts only when buffered Decode and older data owners cannot
issue conflicting accesses.

Forwarding prioritizes Q103 nonload, Q104 nonload, then Q105 final result.
A dependent Execute instruction replays while its producer load is in Q103
or Q104. Q105 held loads do not permit Execute advance. Counter-file CSR
accesses wait for Q103/Q104/Q105 to drain; counter writes and instret use
actual retirement. Other CSR/trap effects retain the irrevocable Execute
acceptance contract; their trace follows advancing registers through Q105.
Holds suppress Execute side effects, redirects and retirement. Branch
resolution kills younger instructions before any memory request is admitted;
a load/store fault is decided in Q103 and kills them by a replay
([data-side VIPT](#data-side-vipt-and-late-faults)).

#### Back-to-back admission

Ordinary RAM admission reserves the promised Q103 owner and its Q104/Q105
payload. An ordinary load/store has no physical address at admission, so
its admission assumes RAM and is identical for every address; an admitted
access that is not issued in Q103 (MMIO, or replayed) releases its promise
and only an issued access becomes the Q104 owner. Ordinary accesses are
admitted back to back (one per cycle, II1), loads and stores alike, while the
previous one is still in Q103 with its hit or miss unknown. At most one
unresolved access is ever older than the admitted one. A Q104 owner blocks
admission unless its tag result is a valid, unmerged, nonprobe CORE hit of
that owner, or it is an unmerged store miss that cannot trip the store quota
(at most two pending store lines and no fill waiting for its lookup slot). A
Q103 owner blocks only while a ready TQ fill waits for its lookup slot:
back-to-back core lookups would otherwise starve the fill into its forced
slot and refuse an admitted access. Nothing is admitted while a replay is
pending. All terms are registered.

A core hold starts in Q3 (a load miss, or a store that trips the quota). By
the rule above the only younger ordinary lookup then in flight is in the
cache's Q2. Every core lookup in Q2 whose owner does not advance on that edge
is cancelled at its sinks: no tag-array write, no TQ admission or merge, no
selected-data read, and an invalid Q3. Its request, kept in a one-entry replay
slot from its issue, is re-issued with first priority once it reaches Q105.
Q105 holds until the re-issued lookup answers in Q3 like any core access.
A core lookup is issued only on an advancing edge, so every core answer meets
its own Q105.

The sole selected-data output is replaced by the next lookup's read one edge
after a hit answers. When Q105 advances on the answer edge, the owner consumes
its word first. When Q105 is held on that edge, the answered word, whether a
hit or a merge-buffer load, is captured in a retained-word register that Q105
reads until it advances. No later data read, fill or merge can change it.
Q103 to Q105 freeze only on this cache's hold or an acknowledged debug halt.
Multiply/divide, frontend, replay and serialization stalls act at Q102.
The CPU acknowledges a debug halt only with no memory instruction in Q102 to
Q105, so a halt never meets a core lookup in flight. Assertions in
`n2l_dcache` check the issue and answer alignment, the capture, the cancel
target and the halt case.

At Q105, an unresolved load holds the pipeline, whereas an ordinary store miss
retires if its pending-line quota allows it; a fully covered merge-buffer load
can also complete there. Ready hits issue every cycle: A's selected-data read
is B's tag read and C's admission. A younger lookup to a line with a fill in
flight merges into that fill's entry and requests no new fill. Admission and
refill waits and this scheduling interval are separate from the two-edge array
latency.

Queue-space and held-owner constraints apply to ordinary admission without a
global pending-fill barrier. PTE/atomic lookup and bypass paths use full
ordinary-owner occupancy; back-to-back admission never admits those special
owners. Busy, halt/reset drain and probe/host/warm-up exclusion include all
Q103/Q104/Q105 owners and a pending replay. A request promised in Q102 still issues from advancing
Q103 without rechecking Q102 ready. TQ byte masks, pending write merges and
full-line read-modify-write remain independent of this CPU admission policy.

MMIO still accepts its one-shot Q103 access. Behind an unresolved older RAM
access (the D-cache's `older_unresolved_Q104H`: a Q104 RAM owner that is
neither a proved hit nor a quota-safe store), a device access cannot be
cancelled like a lookup if the older access then holds. So `n2l_bus` raises no
device request or response for it (`device_wait_Q103H` gates only the device
decodes, never RAM), and the CPU replays it with a no-fault retry hint. It
issues once, after the older access resolves. The bus captures its one-edge
Q104 response and shaping context into Q105; cache RAM data enters Q105
directly. Both response-context stages hold with the pipeline. Atomics and
each MMU PTE read insert an explicit response WAIT before consuming data;
the walker also registers each returned PTE before decoding it.
An interrupted/dropped walk ignores its obsolete response. Halt/reset drain
includes both memory stages, WB105 and all cache/TQ/posted-write owners.

Preserve the memory controller's independent captured line channels, posted
write buffer, forwarding/ordering and SDRAM initialization arbitration. The
controller registers each 16-byte read line and its owner when SDRAM responds
or when a matching complete queued write-buffer line is selected. It presents
the cache's `late` response on the following cycle. Complete-buffer forwarding
retains the pending write and emits no physical read. The snapshot uses the
registered bytes before its capture edge; a posted update accepted on that
same edge remains in the write buffer for subsequent reads/writes and cannot
change the already selected response. A previously presented SDRAM read stays
owned until physical completion. Forwarding waits behind any in-flight device
operation, but can proceed alongside a held, unaccepted write.
Its drain indication stays low until that registered response is delivered.
This bounds the combinational path from SDRAM and write-buffer forwarding into
the CPU/cache response path; it adds one read-response cycle. The production
controller uses the 100 MHz profile: refresh interval 640, deadline 781,
power-up 20000 cycles (200 us), and CL+1 input capture. The
[device-clock and capture contract](#sdram-device-clock-and-read-capture)
owns this profile and the separately named legacy 25 MHz direct-pin profile.

### SDRAM device clock and read capture

The production DE2-115 selects the 100 MHz `FAST_IO` controller profile.
The 25 MHz direct-pin profile remains explicit verification coverage, with
its delivered CL-1 capture and half-period device edge. It is not the
production board PHY. The common halfword model backdoor/image identity,
x32 geometry and all software-visible rates remain unchanged.

The PLL generates CPU c0 at 25 MHz, controller c1 at 100 MHz/0, device
c2 at 100 MHz/-3000 ps, pixel c3 at 25 MHz/0 and DAC c4 at 25 MHz/20000 ps.
`n2l_pll_facts.py` derives these source facts. CPU and memory clocks form
one synchronous group; the pixel/DAC group remains separate.
MC and boot ownership use the related 50 MHz primary reference, as specified
by the [memory-domain clock contract](memory-clock-domain.md).

Commands, address, bank, masks, DQ output and output-enable are decoded from
**next state** and captured in output I/O registers, so registration adds no
command cycle. DQ has a separate input I/O register. The 32-bit captured
word then transfers into the line register at the following memory edge.

FAST pins share the autonomous `take=0` sequencer calculation with operation
capture. Same-edge IDLE/COMPLETE capture overrides emit ACTIVATE and its new
row/bank; write PRECHARGE capture preserves the visible NOP bank update.
WRITE beats use the already accepted controller payload. The original state
capture, command timestamps, refresh/REINIT priorities and generic nonFAST
decode remain equivalent; the pin factoring itself adds no FF. The MC50 request
snapshot that feeds it is owned by the MC-to-controller boundary below.
For physical READ launch C0, the device accepts at C0+7 ns; CL2 beat0 launches
at C0+17 ns. The selected input capture is C0+30 ns (CL+1), with subsequent
beats at +40/+50/+60 ns and line transfers at +40/+50/+60/+70 ns.
`response_valid` rises after the last line transfer. Capture timing requires
both maximum access/setup and earliest next-beat/hold, including board skew,
internal I/O propagation, register requirements and clock skew/uncertainty.
It cannot be established from tAC alone.

The ISSI -7 table specifies tAC2 max5.4 ns and tOH2 min2.7 ns. The SDC keeps
conservative external max7.0 ns (6.0+1.0) and min1.7 ns (2.7-1.0).
Its input setup multicycle selects the intended 13 ns launch-to-capture
relationship, only to DQ input registers. **No input hold multicycle** is
permitted: the next beat is launched 3 ns before capture. Actual fit must
prove the input-path minimum delay and all setup/hold corners. The independent
[digital window oracle](DV.md#100-mhz-controller-and-crossing) uses outward
pad-to-D bounds [1.4,4.0] ns qualified against all 384 rising/falling input
transitions of fitted source `09de996`. Actual pad-to-D extrema are
[1.453,3.594] ns; FF-inclusive TimeQuest data delays are [1.565,3.834] ns.
These quantities must not be conflated. The former assumed [2,5] ns interval
excluded the measured fast-corner minimum and is no longer the acceptance
budget. Keeping max 5 ns would also fail the conservative setup calculation
once terminal FF and clock terms are included.

The terminal setup arc is bounded above by 0.250 ns; the positive terminal
hold arc is bounded below by 0.110 ns. Signed clock-network/uncertainty
corrections are bounded below by -1.010 ns for setup and +0.190 ns for hold.
The corrections include actual launch/latch clock skew, uncertainty and
pessimism removal; they are separate from external [1.7,7.0] ns and pad
propagation. The hold arc is a timing-check term, not additional pad delay:
its positive TimeQuest contribution reduces the required D-input hold.
The conservative margins are13-7-4-0.250-1.010=0.740 ns setup and
1.7+1.4+0.110-3+0.190=0.400 ns hold. Actual fitted unrelaxed DQ hold minimum
is +0.457 ns. Future fits must requalify these clock/register bounds; they
are not generic FPGA guarantees. RTL, PLL, QSF and SDC remain identical to
the actual fitted `09de996` source.

A whole-period/in-phase device shift registers a newly launched command one
period later. It is an invalid production phase. The board forwards c2 to
`DRAM_CLK`; the controller's legacy `~clk` output is unused there. Simulation
fixtures generate related clocks themselves and never load vendor PLL models.

### MC50 target boundary and safety control

The controlling [#362 target](memory-clock-domain.md#mc50-feasibility) has
CPU/cache/TQ25, MC/owner50 and controller/IO100. Archived MC100 development
source/evidence is a comparison, not MC50 deployment. The smallest candidate
[`n2l_mc_sdram_crossing`](../../../../src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv)
adds an aligned physical take and301 register bits:130 pulse/payload accumulator,
165 aligned response/status view, one read-owner check and five phase bits.
It holds one MC50 request register: the controller takes the handed-off snapshot
at its next ready edge (one 10 ns controller cycle after the MC decision) and a
sequence bit makes each take unique. The existing one MC arbitration stage costs
20ns. Aligned engine IDLE publication is `ctrl_idle` with no pending handed-off
request; cache/owner drain includes boundary request/read/pulse/held
engine occupancy, so a just accepted write cannot complete on stale idle.
Backend drain and operational IDLE are distinct. Only the backend-empty term
of `drained` admits `held.idle || ctrl_parked_empty`. The controller's
`parked_empty` output is exactly `!rst && state_Q1H.phase == SDRAM_SAFE_HOLD`;
its actual source is the existing controller100 phase FF bits, not a port FF
or a new state register. Reset must be released, request valid, read ownership,
pending response and held response must all be absent. Parked-empty never
overrides these occupancy terms and does not change operational idle, ready,
write completion, DMA completion or memory_safe. The transient registered
safe offer may withdraw while still parked without clearing application-empty
drain; CPU consumes the old aligned drain view when that legal offer commits.
WAIT, REFRESH and every REINIT phase are excluded, even if a separate parked
flag remains set. New phase/decode/drain selector paths remain controller100-origin
strict10ns, including mixed100/50 cones, with no request/view multicycle, false
path or asynchronous exception. Capture/reset/enable identities are separately
inventoried; no new FF, transport or arbitration stage is added. Controller response/reinit publication adds20ns plus at most
10ns alignment wait; upstream return reservations persist until CPU delivery.

Safety control is a separate path: the actual registered100MHz
`u_n2l_sdram_ctrl.memory_safe` source drives the boot mailbox's MC50
`xdom_hold_view.safe` bit (bit161 of `t_sdram_cross_view`), whose enable is the
CPU-aligned MC phase. This is a next receiving-edge control, with actual
native setup>=10ns and minimum hold required. It is not delayed through the
MC50 data return view, and receives no data/request multicycle, false path or
asynchronous cut. Reset/quiesce/pending/epoch/commit paths retain their own
next-edge contracts. `SAFE_OFFER_MARGIN=10` is inherited, still unqualified
for this target until independent exact warm recurrence/cold-abort tests and
STA close. Do not infer safe ageing from nominal ratios alone.

The boot mailbox supports `CLOCK_RATIO=2`; default4 preserves the predecessor
controller-side composition and canonical assertion inclusion, reset and severity.
The primary CLOCK_50 board/global clock and shared-reset extension are a
candidate requiring actual PLL-derived phase, latency, uncertainty, global
routing and allcorner setup/hold/recovery/removal proof; neither ideal HDL
clocking nor the prior PLL-output reset exception supplies that proof.

### 100 MHz controller-side crossing

`n2l_mc_crossing` sits between CPU/cache/TQ producers and the fast MC.
Request payload, valid and selector launch cones come from CPU registers,
constants or explicitly inventoried aligned fast hold-view bits. TQ acceptance
and MC enqueue consume the same pre-edge request and published credit at the
aligned edge; there is no extra request-transport period. Credits account for
the current aligned take before publishing the next slow view. Queue frees
between aligned edges may make the view pessimistic but cannot overcommit it.
Auxiliary serial producers retain their one-owed obligation. Return capacity
is reserved before physical read presentation or forwarded queue removal and
released only after CPU delivery. Writes continue while read capacity is busy.

`n2l_sdram_crossing` remains the boot-DMA CPU-to-fast-owner mailbox and
warm-reset/status boundary. The boot owner and MC connect directly to the
controller in the memory domain. The mailbox handles one registered boot line
operation at a time; its reset and phase state do not depend on CPU boot hold.
Aligned ownership/status is published before CPU reset release. Verified
release and illegal post-release attempts have registered CPU sources and
qualified consumption, preserving the owner's fault and isolation behavior.

- CPU acceptance captures valid, sequence bit, write, 26-bit address,
  128-bit data and 16-bit mask in `request_q`. They remain stable until
  completion. A sequence bit prevents a held valid from being taken twice.
- The fast take uses only registered `mem_last` and occurs at an aligned
  edge when the controller is ready. Refresh can delay it without losing the
  mailbox request. Boot request multicycles name only actual `request_q` launch/destination pairs. Cache requests use their separately inventoried producer pairs.
- A read completes on the engine response; a write on its ready/idle
  completion boundary. Fast events and read data accumulate until an aligned
  edge loads `xdom_hold_view`. The CPU consumes that view at the next CPU
  edge. A second completion/response/reinit pulse before delivery is an error.
- Credits describe the free one-entry mailbox conservatively. Slow pending
  suppresses stale free credit until the completion view arrives; a new
  request may replace the completed request at that CPU edge. `idle` includes
  this mailbox state, so boot-DMA cannot release before its operation drains.
- Only exact aligned hold/credit response pairs have fast-to-slow multicycle exceptions; packed ownership/reset control fields are not broadly included.
  Every other memory-to-CPU path retains actual single-cycle timing.

The phase toggle/copy and two-bit counter predict `mem_last` one fast cycle
before the aligned edge. Reset counter/last are zero: after synchronized CPU
release the first three fast edges install phases1/2/3, and the first CPU
edge after release consumes phase3. No clock is sampled as data; no async
FIFO or two-flop data synchronizer is used between these related clocks.
Cold assertion is asynchronous in the fast engine, pins, mailbox and phase
state. The board's CPU reset synchronizer releases at a CPU edge, and the
related fast release/recovery paths retain their actual 10 ns checks.
Fast DV compositions instantiate this real release boundary.

Warm quiesce/pending are explicit next-phase decoded CPU registers, without
an added supervisor cycle. Their paths remain 10 ns. Reset commit is
consumed only at `mem_last`. Effective fast pending intent is
`commit_pending || reset_commit`: the registered commit level keeps optional
refresh deferred while its pulse awaits aligned consumption. Without this
term, dropping pending at age>=640 can start optional REFRESH in the three
intervening fast cycles. Mandatory refresh is never waived. With
`R=781-(7+2)=772`, the registered safe offer requires `age+2+2*4<R`.
The crossing checks the permission sampled from the old hold view and pending
at the slow decision edge; fast `$past(memory_safe)` is not that history.
The engine separately checks parked state, age and no REFRESH on consumption.
Legacy same-clock handshake checks remain intact. REINIT completion is held
until CPU delivery, and warm reset never lowers CKE or resets the PLL/engine.

Nominal no-refresh read timing, with MC acceptance at time0:

| Event | Time / edge semantics |
| --- | --- |
| Registered mailbox request accepted | CPU edge0 |
| Controller take / ACT physical launch | CPU/MEM edge40 ns |
| READ physical launch / device acceptance | 60 ns / 67 ns |
| DQ input captures | 90,100,110,120 ns |
| Line transfers / response level | 100,110,120,130 ns / after130 ns |
| Fast crossing samples response | MEM edge140 ns |
| Aligned hold-view load | CPU/MEM edge160 ns |
| MC consumes old view, registers late response | CPU edge200 ns, late valid after it |
| Cache TQ samples late response | CPU edge240 ns |

Thus this registered composition has six CPU cycles from MC acceptance to TQ
sampling in the nominal case. It does not inherit the provisional response9
or four-CPU-cycle table. Refresh/backpressure adds bounded delay. Successor
#362 must derive its own timing after moving the MC boundary.

The PS/2 window's bus adapter, Q102H legality gate and SoC wiring are in the
[input MAS](../input/MAS.md); `n2l_soc.SOC_CLK_HZ` (25 000 000 on the
DE2-115) is the receiver's timeout domain.

RAM spans `0x80000000..0x83ffffff`; the boot ROM overlays the first 4 KiB for
reads. `n2l_boot_rom` composes the common `n2a_rom` contract
(256 rows x `CACHE_LINE_W`) for its storage and keeps its data > fill > fetch
arbitration and two-edge response around it. The image is named by the
`BOOT_ROM_HEX_NAME` parameter, forwarded unchanged from
`n2l_de2_115` through `n2l_soc` (default
`n2l_boot_rom.hex`). The canonical SoC fixes `PLUSARG_INIT=0`; only the
standalone ROM contract fixture exercises the optional `+BOOT_ROM_HEX=<file>`
initialization branch. The board build assigns the
staged `.mif` to that top parameter (see the
[Quartus contract](../../../tools/n2l-quartus/SPEC.md#explicit-rom-staging)).
There is no second array or initialization path. Loader BSS/stack use the reference `n2l_data` window
`0x80100000..0x8010ffff`. OpenSBI starts at `0x80200000`, Linux at `0x80400000`,
and DTB at `0x83ff0000`; their 2 MiB, 32 MiB and 64 KiB windows are the
[memory-map](../../../../src/nand2linux/cfg/memory_map.yaml) `firmware`,
`kernel` and `dtb` regions, mirrored in `n2l_pkg`. The old destination local ROM/workspace addresses do
not apply. CLINT, PLIC and UART retain the reference address map. DTS timebase
is 12,500,000; ns16550 clock-frequency is 200,000,000. Both are board-neutral:
the SoC clock over 12.5 MHz (`CLK_SCALE`: 2 on the DE2-115, 1 in the
12.5 MHz simulation profile) is the 16550 prescale
(`UART16550_DIVISOR_PRESCALE`) and the CLINT's `mtime` divide
(`CLINT_MTIME_DIVIDE`), so every divisor and the timebase keep their rates
([DE2-115 board](../fpga/DE2-115.md)).

### SDRAM command sequencer

`n2l_sdram_ctrl` executes one 16-byte line operation at a time on the x32 bus of the two
IS42S16320D parts with a closed row: every operation activates its row and ends
with PRECHARGE ALL, so every bank is closed whenever the engine is IDLE,
refreshes, parks or reinitializes. `n2l_sdram_pkg` owns the profile (CL2,
BL4, tRCD/tRP/tWR/tMRD2, tRC7, power-up20000, refresh640/781 and early
margin128 at100 MHz; the legacy25 MHz profile remains explicit DV) and the geometry (bank `[25:24]`, row `[23:12]` with row pin A12 held zero, column `[11:2]`).
Each beat carries four little-endian bytes. `DRAM_DQ[31:0]` and
`DRAM_DQM[3:0]` are the physical data/mask interface; one DQM bit masks one
byte during writes. A beat b uses line bits `[32b +: 32]` and byte-mask bits
`[4b +: 4]`. Before initialization all lanes are masked; reads unmask all
four lanes. Mode is CL2/sequential/BL4 (`13'h022`). The 64 MiB byte map is
unchanged: bank `[25:24]`, 4096 mapped rows `[23:12]`, 1024 word columns
`[11:2]` and byte lane `[1:0]`. Row A12 is always zero, so the second
64 MiB of the two parts is not exposed. The DV model keeps its halfword
backdoor and snapshot storage layout behind each two-halfword physical beat.
Fast output registers use next-state decode; ACT and column pins never expose
a combinational request input. The registered slow mailbox supplies payloads
only at qualified aligned takes.

| Phase | Command and action | Next |
|---|---|---|
| IDLE | none; capture point | refresh due: REFRESH; `mem_quiesce`: SAFE_HOLD; request: ACTIVATE; age at least `REFRESH_INTERVAL - SDRAM_REFRESH_EARLY_MARGIN`: REFRESH |
| ACTIVATE | ACT of the row | WAIT, then READ or WRITE exactly tRCD after ACT |
| READ | READ at count 0; PRECHARGE ALL at count BL; beats captured at counts `READ_CAPTURE .. READ_CAPTURE + BL - 1` | COMPLETE |
| COMPLETE | `response_valid` with the line; capture point | request: ACTIVATE; else IDLE |
| WRITE | WRITE with beat 0, beats 1..3 with their four DQM masks | RECOVERY |
| RECOVERY | none | PRECHARGE exactly tWR after the last beat |
| PRECHARGE | PRECHARGE ALL; the write is in the device; capture point | WAIT, then ACTIVATE (request captured) or IDLE, tRP after the precharge |

The read precharge at READ + BL is the earliest one that does not truncate a
CL2 burst (JEDEC: data continues CL - 1 cycles after a PRECHARGE issued
during a read burst), so it overlaps the last beats and the response does not
wait for tRP. A capture in COMPLETE meets tRP because the next ACTIVATE
follows at READ + `READ_CAPTURE` + BL + 1, at least READ + BL + tRP whenever
`READ_CAPTURE + 1 >= tRP`; the controller asserts this together with
tRCD, tRP and tWR of at least 2 and `READ_CAPTURE` of at least 1.

`request_ready` is asserted only at the three capture points and only while
the refresh age is below `REFRESH_INTERVAL`. At every capture point the
previous operation is complete: a read has presented its response and a
write's last beat is in the device. A consumer that tracks completion
therefore completes a read on `response_valid` and a write when the
controller is ready again or `idle`. `idle` keeps its meaning (the IDLE
phase) for the boot-DMA owner, which admits a request only with nothing
pending and so always starts from IDLE.

For the legacy25 MHz direct-pin verification profile, with cycle0 the capture
and `READ_CAPTURE`=CL-1 (
see the read-capture section above), a read gives ACT 1, READ 3, PRECHARGE 7,
beats 4..7, response 8 (the memory controller's late register makes the line
visible at 9), next capture 8 and its ACT 9, so 8 cycles per line. A write
gives ACT 1, WRITE 3, beats 3..6, PRECHARGE 8, next ACT 10, so 9 cycles.
Mixed reads and writes cost no turnaround because each operation closes its
row and owns the data bus alone.

For either profile, refresh is mandatory once the age reaches `REFRESH_INTERVAL`: no capture
point is offered, and IDLE issues REFRESH (then tRC) before anything else. A
capture is accepted at age `REFRESH_INTERVAL - 1` at the latest, and the
longest operation returns to IDLE 10 cycles later, so the REFRESH command is
issued by age `REFRESH_INTERVAL + 11` (171 for legacy25,651 for fast100), inside the respective195/781-cycle deadline that
the controller asserts. An IDLE engine with no request also refreshes from
age `REFRESH_INTERVAL - EARLY_MARGIN` (128 for legacy25,512 for fast100), so a periodic
refresh rarely has to be forced in front of a request.

### Data-cache transaction queue

The data-side transaction queue (`n2l_dcache_tq`, eight `n2l_dcache_tq_entry`
entries) admits each core lookup in the cache pipe's Q2, from the pipe's
registered lookup, never from the live Q1 request. In that cycle the lookup
either joins the entry that already serves its line (a read or write merge:
one outstanding fill per line, write bytes into the entry's merge buffer, a
read's context replaces the entry's) or allocates the first free entry. The
chosen entry and the merge flag return to the pipe's Q2 and travel to the Q3
response and far-memory request; a merged lookup requests no additional fill.
Its array response does not release the entry. Every term of the merge and allocation cone starts at a
flop, so the request's Q1 address/data path (TLB, PMA, bus decode) ends at the
pipe's Q2 registers and the tag-RAM address. The I-side queue admits in Q1
and leaves the Q2 admission port tied off.

For an ordinary core load joining an entry, Q2 compares the nonempty requested
byte mask with the entry's modified-byte mask. If all requested bytes are
present, it snapshots the older buffered data and request identity into Q3,
using that lookup's response slot. The entry retains its pending fill and
store bytes, but clears the read indication so installation cannot respond a
second time. A younger store cannot change the registered response snapshot.
Only the requested word bytes are valid in this early response; its line field
is a buffer snapshot, not a complete cache line. A load missing any requested
byte retains its read context until the fill. Probes and other requester tags
do not use this ordinary-load forwarding path.

The bus supplies `ram_read_byte_en_Q103H`, a four-bit mask positioned within the
32-bit word, to the D-cache's `read_byte_en_Q103H` input. It is qualified by the
validated load request; PTE accesses retain full-word coverage. The bus owns
byte selection and sign extension at Q105. The D-cache recognizes a matching
merged Q3 response as load completion even when the array lookup misses, and
does not create a fill wait for that completed load. If Q105 cannot advance,
the adapter retains the forwarded word until `ready_Q103H` consumes that owner;
subsequent buffer changes and fill installation cannot replace it. Reset clears
both early-response and retained-response valid bits along with transaction
state.

Admission in Q2 keeps one request per cycle against registered entry state
that already includes the previous request, so back-to-back requests to one
line merge as before. A fill lookup takes the pipe only when no core request
is in Q1; it also waits one cycle when the Q2 lookup merges into that fill's
own entry, because the merge lands at the edge after the fill lookup would
read the merge buffer and read context (a rare race, no data bypass). A
fill landing in the merge cycle fills only the unmodified bytes. The
queue's ready, free count (`tq_free_count`) and idle count the Q2 lookup as
allocating, so a request accepted in Q1 always finds an entry in its Q2; the
D-cache's admission thresholds (two free entries for the core, three for
warm-up and host probes) keep their meaning. `req_merged` is a Q2
signal. Assertions check that a Q2 lookup always finds an entry, that a fill
never issues past a merge into its own entry, and that the early Q2 answer
names the entry the lookup joined or allocates.

A selected D fill enters an installation state and keeps its entry through the
Q3 array write and dirty-victim handoff. Only that matching fill completion
releases the entry. I-cache storage remains four entries; shared lookup IDs
are three bits so they can name all eight D-side entries. I-side array indices
remain two bits; assertions require returned I-side IDs to be less than four.

The D adapter queues up to five physical line addresses behind its active
memory-channel owner. It can pass a request straight through an empty queue,
including zero-latency memory service. Simultaneous dequeue/enqueue preserves
FIFO order, and the active line address stays captured until the response.
The TQ stores returned data. Ordinary CPU accesses can proceed while these
fills are pending, subject to [back-to-back admission](#back-to-back-admission)
and the four-store retirement quota. PTE, atomic and coherent-probe service retain their drain requirements.
A fill is selected only with downstream writeback credit and no earlier fill
installation in flight. After three competing core lookups while a fill is
eligible, the TQ withdraws ready to provide an installation slot. A same-entry
Q2 merge can delay that selection by one more cycle without losing its bytes.

### Data-side VIPT and late faults

An ordinary load or store is translated in Q103, not Q102. The D-TLB
answers the registered virtual address `alu_out_Q103H` (`n2l_mmu`
`vaddr_Q103H` on the D-TLB's one lookup port, which an atomic's `LOOKUP`
cycle borrows while Q103 is a bubble behind it); the
physical address is `{PPN, VA[11:0]}`, so the data-cache set (`[11:4]`,
see [cache geometry](#cache-geometry)) is the same for both addresses and
the cache admitted the access in Q102 without it. In Q103 `n2l_ma` decides
the slot's **late verdict** from registered inputs and the D-TLB answer:

| Verdict | Condition (Q103) | Effect |
| --- | --- | --- |
| issue | Bare/M, or D-TLB hit with permission, and no platform fault | The request (`dmem_paddr_Q103H`) is issued to the cache/bus as before |
| miss | translated and no D-TLB match | replay; the re-execution walks first |
| page fault | D-TLB match that `sv32_leaf_permitted` denies (R/W/U/A/D, SUM/MXR, privilege) | replay; the re-execution traps (13/15, `tval` = VA) |
| access fault | the platform check of the physical address fails | replay; the re-execution traps (5/7, `tval` = VA) |
| carried | the slot carries a data-dependent exception from Q102 | replay; the re-execution traps with that cause and value |

Data-dependent exceptions never trap in Q102: a misaligned load/store
address (4/6) and a misaligned taken jump/branch target (0) are carried to
Q103 in `exc_Q103H` with their value. The platform check of a Q103 access
uses the bus's check port, which is muxed to `dmem_paddr_Q103H` while a
load/store is in Q103 (the held-slot check address otherwise). The walker
checks its PTE addresses on a port of its own
([page-table walker](#page-table-walker)).

**Replay.** A replayed slot issues nothing: no cache or bus request, no
MMIO side effect, no reservation change (`ma_replay_issues_nothing`), and it
leaves Q103 as a bubble. At the edge `n2l_ctrl` registers `replay_Q104H` and
a record (`hint`): the slot's PC, whether it was a miss, its write flag,
cause and value. In the next cycle `replay_Q104H` (a flop) kills the Q102
and Q103 slots and any multiply/divide in progress, and refetches the
recorded PC. The record serves the first valid Q102 slot after the refetch,
which is the replayed instruction (`hint_slot_Q102H`, asserted to carry the
recorded PC):

- **Fault:** the slot traps in Q102 with the recorded cause and `mtval`
  through the ordinary exception ranking; nothing re-reads the translation.
  A fault therefore costs the replay and refetch (+5 cycles over a Q102 trap).
- **Miss:** while the instruction is refetched the walker starts a data walk
  from the record (`replay_walk_req`/`replay_walk_vaddr`). Every Q102 slot
  waits while the walk is in flight (`walk_hold_Q102H`); a successful walk
  fills the D-TLB and clears the record, and the re-execution then hits in
  Q103. A walk that ends in a page or access fault turns the record into a
  fault of the walk's cause, and the slot traps as above. A miss costs about
  two cycles more than the former Q102 walk.

**Guard.** A Q103 load/store or carried exception is unverified until it
leaves Q103, because the next cycle may kill everything younger. While one
is there the Q102 slot replay-stalls if it would take an irrevocable effect
at its edge: any CSR access, `mret`/`sret`/`wfi`, `fence.i`, `sfence.vma`,
`ecall`/`ebreak`, and a word that traps as illegal or fetch-faulted (all
decode flops). No interrupt is taken while it is there either. Ordinary
instructions proceed: a younger branch redirect, multiply/divide, register
write or cache admission is undone by the replay. The guard costs one cycle
for such an instruction directly behind a load/store
(`n2l_ctrl_no_irrevocable_behind_unverified`).

**Atomics.** An lr/sc/AMO keeps its held-slot translation in Q102, because
its sequence needs the physical address before its first access. The
operand address is captured into a register; in the next cycle (`LOOKUP`)
the answer comes from that register only: the identity under Bare/M, else
the D-TLB entry (a miss walks). The answer and the platform check of that
registered address are registered (`RESULT`) before the atomic proceeds; a
fault traps in Q102. The bus platform check port is shared with the Q103
load/store verdict, which owns it whenever a load/store is in Q103. The
capture cycle never answers, so the atomic's check runs in `LOOKUP` or
after its walk, when the access that was in Q103 at capture has moved on
and Q103 holds the bubble behind the held atomic
(`cpu_xs_answer_owns_check_port`). The check address never depends on the
forwarded operands in that cycle. An atomic costs two cycles under Bare/M
and one under Sv32 (D-TLB hit).

The interrupt and replay rules interact only through the guard: an
interrupt is never taken while the oldest in-flight access may still
replay, and the replayed instruction re-executes as the oldest instruction.
Device-raised interrupts may therefore land one instruction later than the
cycle in which their line rose (see below); both are legal.

Measured costs (`n2l_vipt_ipc`, cycles per section against the base
revision): cache-hit loads/stores, multiply behind a load, MMIO stores and
translated D-TLB hits are unchanged; a CSR read directly behind a load or
store +1; each atomic +2 under Bare/M (+1 under Sv32); each D-TLB miss about +4 (+2 of it from the registered PTE decode, one per PTE read); each misaligned (or
page/access-faulting) load +5. An MMIO access is admitted like a RAM access.
Behind an unresolved RAM access it retries, and behind a RAM miss it issues
after the refill instead of overlapping it.

### Page-table walker

`n2l_mmu` walks Sv32 for the fetch, a held lr/sc/AMO or a replayed load/store
miss, one walk at a time, with its PTE loads on the Q103 request slot:

| State | Cycle | Action |
| --- | --- | --- |
| `PTE1_READ` | Q102 | check the root PTE address, issue its load (or end: access fault) |
| `PTE1_WAIT` | Q104 of the load | response alignment |
| `PTE1_CHECK` | Q105 of the load | register the returned word (a PTE the data cache missed drops the walk) |
| `PTE1_EVAL` | | decode the register: a leaf or a fault ends the walk; a pointer checks the level-0 PTE address and issues its load |
| `PTE0_WAIT`, `PTE0_CHECK`, `PTE0_EVAL` | | the same for level 0; `PTE0_EVAL` always ends the walk |

No returned PTE word reaches the next PTE request, the TLB fill or the walk
outcome combinationally: the next level's address, its data-cache lookup
and its Q103 request come from the PTE register. The walker checks each PTE
address on its own platform port (`n2l_bus` `pte_addr_Q102H` /
`pte_access_fault_Q102H`, the load/store check of a word read with the PTE
shape: outside the mapped windows, or in the PS/2 window, is an access
fault), from registered state only, so its request never depends on the
load/store check port and its address mux (the Q103 translation, the held
lr/sc/AMO). A data cache that cannot admit the PTE lookup (`dmem_ready`)
or a TLB invalidation ([below](#tlb-invalidation)) drops the walk as before. Each PTE load costs one cycle more
than a combinational decode: two per 4 KiB walk, one per megapage.

### TLB invalidation

The I-TLB and D-TLB (`n2l_tlb`) invalidate selectively, following
Volume II "Supervisor Memory-Management Fence Instruction" for Sv32 with
**ASIDLEN = 0**: `satp.ASID` is read-only zero, as on the pinned Spike, so
Linux runs without its ASID allocator. On every context switch it writes
`satp` and then executes `sfence.vma x0, rs2` with `rs2` holding 0, which
keeps global kernel entries.

**Capacity.** Each TLB holds 16 entries (`n2l_pkg::TLB_ENTRIES`), fully
associative. A fill replaces an overlapping entry in place, else the
lowest invalid entry, else the round-robin victim.

**Entry tag.** Each entry holds its virtual page number, a megapage bit and
the leaf PTE bits, including G. No ASID is stored. The entry's G is the
leaf's G. A global pointer above a non-global leaf leaves the entry
non-global, which can only drop more entries than required.

**Request.** `n2l_ctrl` raises the request (`t_mmu_ctrl.inval_Q102H`) with
its form when the `sfence.vma` or `satp` write is in Q102 with final
operands. The form comes from the register indices, never the values:
`inval_by_addr_Q102H` is set for `rs1` ≠ `x0`, and `inval_nonglobal_Q102H`
for `rs2` ≠ `x0` or a `satp` write. Because ASIDLEN is 0, the hart ignores
every bit of the `rs2` value, so an ASID always matches and a non-`x0`
`rs2` only restricts the drop to non-global entries. `sfence.vma` reads
`rs1` like any other consumer: the load-use replay covers its address
operand.

| Operation | Entries dropped |
| --- | --- |
| reset | all |
| `sfence.vma x0, x0` | all, global included |
| `sfence.vma rs1, x0` | those whose mapping covers `rs1`, global included |
| `sfence.vma x0, rs2` | all with G = 0 |
| `sfence.vma rs1, rs2` | those with G = 0 whose mapping covers `rs1` |
| `satp` write | all with G = 0 (as `sfence.vma x0, rs2`) |
| `satp` read | none |

An entry's mapping covers an address under the lookup predicate:
`VPN[1]` equal, and `VPN[0]` equal unless the entry is a megapage. So a
megapage containing `rs1` is dropped, and a 4 KiB entry is dropped only
for its own page. The `satp` write rule is stricter than the
architecture, which lets stale translations persist until the next fence.
It costs nothing, because Linux fences right after the write. It also
matches Spike, which drops its translations on a `satp` write, so the
lockstep tracker never sees a translation that is stale on n2l only. A
fence that traps (TVM, U-mode) still invalidates, which software cannot
observe.

**Timing.** The forwarded `rs1` is already on the critical Q102 path, so
it feeds only flops. `n2l_mmu` registers the request at the Q102 edge T
of the fence (`tlb_inval_Q103H`, an `n2l_pkg::t_tlb_inval`). Only its
valid bit resets; the form and the page number of `rs1` are plain flops,
the page number taken from `n2l_exe`'s CSR write data, which is the
forwarded `rs1` for `sfence.vma`. Both TLBs apply the request at edge
T+1. Their kill vector compares registered values with the entries.

**Ordering.** In cycle T+1 the fence or `satp` write is in Q103, Q102
holds the bubble its refetch left, and the refetched successor is in Q100,
looking up the I-TLB against arrays the request has not changed yet. So
the cycle the request is applied is masked:

- **Lookups.** In cycle T+1 both TLBs answer a miss. The successor holds
  its PC for one cycle and hits the post-request array at T+2. No D-TLB
  lookup happens in T+1: there is no held-slot lookup and no Q103 access
  issue. The cost is one fetch bubble per fence or `satp` write.
- **Walks.** The request (every form, and a `satp` write) drops the walk
  in flight at edge T, decided from decode bits only. No walk starts in
  cycle T or T+1, and no fill lands in either cycle
  (`mmu_fill_in_inval_cycle`). A walk that read a PTE before the fence
  therefore never installs it, and the held request walks again against
  the new tables. A fill offered in a request's cycle loses to it.
- **Fetch.** The fetch side's recorded fault is cleared at edge T.
- **Pipeline.** Both instructions refetch their successor, so no younger
  word translated before the request survives. No second request can
  follow in T+1 (`mmu_inval_back_to_back`), and no older load or store is
  unverified in Q103 at edge T (the guard of
  [data-side VIPT](#data-side-vipt-and-late-faults)).

The request adds no pipeline stage. Its compares run from flops to the
entries' valid flops.

### Interrupt acceptance

Interrupts are asynchronous, so `n2l_ctrl.irq_take_Q102H` is decided from
registered state only:

```text
irq_take_Q102H = pending && valid_Q102 && !replay && !muldiv_wait
              && !data_walk_in_flight && !walk_hold && !pipe_hold
              && !q103_unverified && !wfi && !atomic
```

`pending` is `n2l_csr`'s summary of `mip & mie`, mideleg routing and
MIE/SIE by mode, built from CSR flops and a register that samples the
platform lines (`irq_lines`) every edge. `replay` is the load-use,
counter-file, guard and line-settle replay; `muldiv_wait` and
`data_walk_in_flight` are the multiply/divide and walker state flops;
`walk_hold` is the re-execution of a replayed miss waiting for its walk
(replay record and walker flops);
`q103_unverified` is the decode of a load/store or carried exception in Q103
([data-side VIPT](#data-side-vipt-and-late-faults)). The decision never
reads the Q102 slot's operands, forwarded load data, address, translation,
access fault, data-cache readiness, or a decode of an in-flight bus address.

Reading any of those would place `irq_take_Q102H` at the end of the SoC's
longest path (load data → forwarding → address → translation → bus fault →
PLIC next-state line → `mip` → `irq_take` → I-cache redirect). In particular
the live CLINT/PLIC lines are not read: they are write-through so that the
instruction after a CLINT/PLIC store or claim sees its effect, and their
next-state merge depends on the Q103 bus request.

The semantic obligations are met from flops:

- **Device effects stay exact for the program.** `n2l_csr` samples the
  lines, so a device access reaches `mip` one edge after it reached the live
  lines. A CLINT or PLIC access in Q103 is unverified, so the Q102 slot is
  neither interrupted nor allowed to read `mip`/`sip` (guard); it proceeds
  when the access is in Q104 and `mip` holds its effect. A UART, PS/2 or
  mailbox access reaches `mip` one edge later still (the device registers
  its own line at the Q103 edge and the PLIC passes it in the next cycle), so
  the Q102 slot replays while such an access is in Q104 (settle; the window
  is a decode of the issued Q103 physical address, registered into Q104). A
  CSR read of `mip` right after a CLINT store sees it, and a claim or
  complete is never followed by a stale-line interrupt. An interrupt raised
  by a store lands on the first instruction accepted after the access is
  verified: the successor, or one instruction later when the successor
  passed Q102 while the store was in Q103. Both are legal for an
  asynchronous interrupt. Device accesses issued by an AMO or by a walker
  PTE read are not guarded (no software uses them on these windows); they
  can only delay or make spurious an interrupt by one cycle.
- **No side effect is lost.** An interrupted slot has not executed: its CSR
  write, register write and memory access are suppressed, and the redirect
  withdraws its data-cache admission and walk request in the same cycle. A
  slot waiting for the data cache has started nothing and is interrupted at
  once. A data walk in flight owns the Q103 request slot and is never
  dropped by a redirect; no interrupt is taken until it ends, nor on the
  re-execution of a replayed miss before its walk from the record has ended
  (the record is never consumed while that walk can still start). lr/sc/AMO and
  `wfi` keep their rules (the successor is interrupted; `xepc = wfi + 4`).
- **Exception versus interrupt priority needs no fault.** The interrupt is
  taken before the instruction executes, so it outranks every synchronous
  exception of that instruction, which re-executes after `xret` and raises
  it then. An interrupt is never taken while an older access may still
  replay, so a late fault is never overtaken by a younger interrupt.
- **CSR effects keep their timing.** Writes to `mstatus`, `mie`, `mideleg`,
  `sie`, `sstatus` and `mip`/`sip` land in CSR flops at the Q102 edge, so
  the next instruction is the first one they affect. `wfi` waits on the
  registered `mip & mie`.

Interrupt entry from an external line is one edge later than with the live
lines, and at most one more cycle while a load/store is in Q103. An
interrupt does not wait for a data-cache refill. The exact interrupted PCs
of device-raised and CSR-enabled interrupts are pinned by the
[interrupt acceptance DV](DV.md#interrupt-acceptance).

The redirect into the I-cache still depends on synchronous Q102 traps
(including the recorded fault of a replayed access and the atomic's
registered fault) through `csr_resp_Q102H.redirect`, and `pipe_hold` still
includes the D-cache's Q105 miss hold; neither depends on the Q102 address
or its translation.

## UART pin transmitter

`n2l_uart_phy` serializes 8N1 at `max(bit_clks, 1)` clocks per bit.
It captures the divisor when loading each frame; a live divisor change does
not shorten a frame in flight. A queued next frame starts at the end of the
complete stop bit, so sustained throughput is one byte per ten bit periods.
`tx_ready` reports FIFO space before the accepting edge; a producer using
ready/valid must present a byte only when it is high. `tx_drained` is high
only when both the TX FIFO and wire shifter are empty. The boot-DMA handoff
and engine use these outputs to withhold link ownership, credits and the
release guard until the last stop bit has left the pin. The existing paced console producer is unchanged.
The board consumer is the paced `n2l_uart_mux`, which merges console and
hostbridge bytes; its contract is in [hostbridge HAS](../hostbridge/HAS.md).

The board's explicit `EXACT_2M_DIVISOR6` policy maps a programmed divisor
of 6 (bit_clks = divisor x prescale = `EXACT_2M_QUARTERS` / 4) to
`EXACT_2M_QUARTERS` quarter-clocks per bit. On the 25 MHz DE2-115 (50
quarters, prescale 2) it is **12.5 clocks**, 12, 13, 12, 13; in the 12.5 MHz
simulation profile (25 quarters) it is **6.25 SoC clocks per bit**, a
repeating 6, 6, 6, 7 sequence. Both give exact-average 2 Mbaud; divisor 25
remains 500 kbaud with integer 25 (50) clock bits. Transmit bit k ends at
floor((k + 1) Q / 4) clocks and receive sample k sits at floor((2k + 1) Q / 8),
the middle of bit k. A divider change must wait until TX and RX frames and
the byte queues drain. The PHY keeps fractional phase across contiguous
frames, giving 8N1 frames of alternating floor/ceil 2.5 Q clocks (62/63 at
12.5 MHz, 125 at 25 MHz). The 16550 byte scheduler and host mux use the
same character periods (a 4-character, 10 Q-clock RX timeout) when the
divisor is 6 and the 16550 is in 8N1 mode. The RX sampler uses a Q / 8 clock
start half-bit (3 or 6) and the bounded bit sequence; it restarts its phase
at each detected start.
The 16550 external interrupt line is registered from the accepted next
state. After each clock edge it matches the committed IIR/receive-FIFO state;
an incoming byte or register access cannot change the PLIC input before its
acceptance edge. This register separates the UART MMIO response path from
the PLIC-to-fetch path without changing the IIR priority or FIFO behavior.
Only the UART-loader N2L1 path changes rate at run time, through its ROM `B`
divisor command below. The boot-DMA path has no rate handoff.
N2L1 UART loader only: the CPU ROM loader resets at 500 kbaud. Its ROM `B`
command ACKs at the reset rate, drains the UART and writes the requested
divisor (`B6` for exact 2 Mbaud). The DMA production image does not use
this route: its hardware handoff below runs at exact 2 Mbaud from reset and
never changes rate.

The byte input has no ready signal. At the default depth, the FIFO holds
16 queued bytes in addition to the active frame. Input is accepted only when
the FIFO is not full before the edge; a full-FIFO input is dropped even if
that edge also loads the next frame. Producers must not exceed the sustained
wire rate or overflow this bounded burst capacity. If the FIFO is empty at
stop completion, a byte arriving on that edge is queued and starts one clock
later. Synchronous reset cancels active and queued bytes and returns TX high.

## Reservation and host boundary

The atomic unit stores a valid bit and physical address bits31:2. An accepted
LR at MODIFY replaces the word and sets valid; this set wins over an older
store's concurrent clear. Otherwise reservation clear or any atomic MODIFY
clears valid, and reset has highest priority. MA supplies clear for ordinary
hart store issue or trap/mret redirect; functional reset includes cold and
warm reset. Debug halt and host reads are not clear sources.

The bus excludes host RAM WRITE from its supported mapping, so the existing
registered host error path answers ERROR one cycle after admission. RAM
write enable, byte write lanes and write data are tied to zero. Host RAM READ
retains the cache-adapter completion/data path. Quiesce and every other host
MMIO decode are unchanged. The SoC asserts that host RAM write enable is never
raised, regardless of cache occupancy. No cache invalidation, external write
channel or reservation snoop is introduced. Consumers are the canonical SoC,
its board composition (host tied off), and public host-equipped DV fixtures.

VGA uses one shared held bus-read latch. Host admission is blocked for a
current core VGA request, including a stalled request, and for a previous
core VGA response held by `!ready_Q103H`. Other host windows retain their
existing admission behavior. On an admitted VGA request the bus returns the
selected address's raw word next cycle. An unadmitted request produces neither
DONE nor ERROR; quiesce still accepts and returns ERROR without forwarding.
The UART bridge holds its request until ready, with a bounded admission wait.
This protects both host data and a stalled core response without additional RAM.

## Canonical composition

The product has one SDRAM composition, not selectable flat-RAM or packet-UART
backends. `BOARD`, `MEM_BACKEND_SDRAM`, `UART_CLKS_PER_BIT` and
`RAM_UNWRITTEN_WORD` are not SoC parameters.
`CACHES_ENABLE` remains a static parameter for the existing bypass contract;
there are no runtime cache/backend plusargs. The console remains the 16550
and board UART PHY. All external host, debug, image-fixture, retirement, clock,
reset and display interfaces are present; the unused `uart_tx` stays idle high.
The host port does not supply an SDRAM preload write path.

The composition is the board elaboration: host request
selection and packed SDRAM channel muxes select their complete live operands,
including unknown payload bits; ROM initialization selects the fixed image.
Debug halt/reset and SDRAM reset retain logical `|| 1'b0`, since replacing
these expressions with wires would change a four-state Z input from X to Z.
The backend assertion checks complete direct request aliases using case
equality, without rejecting identically unknown payloads.

## N2L1 boundary

The boot-only DMA protocol has two distinct bytewise error checks in
`n2l_boot_dma_pkg`. Frame CRC32 is IEEE reflected CRC-32 (polynomial
`0xEDB88320`), initialized to `0xffffffff` and complemented after the final
byte. Stored-image CRC128-N2P uses `x^128+x^7+x^2+x+1`, initial value zero,
non-reflected input/output and no final xor. Its 16 result bytes travel least
significant byte first. The package fixes a 4 KiB retry-unit maximum and a
16-byte SDRAM line; it does not itself frame UART traffic, scan SDRAM or authorize
CPU release. The independent Python polynomial-division test owns these
byte-update semantics. Both checks detect accidental errors and have collision
risk; neither authenticates an image.

`n2l_boot_dma_manifest_check` is the combinational Linux manifest admission
primitive. It accepts only nonempty firmware, kernel and DTB lengths within
their canonical fixed windows, with exact canonical bases and pinned firmware
entry/DTB pointer. Thus declared ranges cannot overlap, leave RAM or wrap.
It does not hold a manifest, issue a write, scan SDRAM or release the CPU;
those behaviors require the later composed engine.

`n2l_boot_dma_write_check` is the combinational prewrite guard for the
first-version 16-byte `W` header defined in the
[platform HAS](HAS.md#manifest-write-and-recovery-frames). It checks the admitted role extent,
nonzero matching generation, expected role/sequence/offset, zero reserved
bits, 4 KiB chunk alignment, full-size intermediate chunks, exact short tail,
and 64 MiB RAM end without 32-bit wrap. It returns the SDRAM address only
for a valid header. The receiver must also verify the CRC of the complete
header and payload before issuing any store; this module alone grants no
write authority.

`n2l_boot_dma_rx` receives `W` bytes into two separate 4096-byte
`n2a_sdp_ram` slots. A slot is consumed at the command byte and remains
occupied until the downstream writer explicitly completes it; its two free
bits are the credit count. The frame becomes visible only after the whole
header and payload pass the header guard and IEEE CRC32. The writer reads
buffered bytes through the RAM's one-edge read port. A bounded-length bad
header or CRC frees its slot and holds one rejection until acknowledged;
a second rejection while that reply is pending faults instead of dropping a
reply. A malformed length, excess credit, receive error or one-second
interbyte gap faults the epoch and suppresses frame visibility/credits.
The caller must hold the expected role, sequence, generation and offset
stable while a header is checked. This receiver has no SDRAM request leg,
transmit serializer, manifest latch or verified-release authority yet.

`n2l_boot_dma_writer` reads only a CRC-validated occupied slot. It assembles
the bytes into 16-byte little-endian SDRAM lines, drives the boot mux's 26-bit
byte address relative to `N2L_RAM_BASE_ADDR`, and masks absent bytes in the
last short line. Each request is held until ready; after admission it must
observe controller busy and then idle before starting the next line. The
commit record is held until its consumer accepts it, and only then is the
receive slot released. A missing ready/idle transition, unexpected read
response, receiver fault or SDRAM loss faults closed. `partial_unknown` marks
a current frame whose store was admitted before the fault; the caller must
invalidate the whole manifest epoch and require reset/restart. This writer
does not scan stored SDRAM or authorize CPU release.

The `n2l_boot_dma_board_fixture` composes the receiver and writer with the
existing board-profile `n2l_sdram_ctrl` through `n2l_boot_sdram_mux`, its
public 16-byte request port and SDRAM pins. Its read-only diagnostic leg is
test-only and is admitted after both receive slots are free and the scan is
idle. Presenting a writer request invalidates a prior verified digest before
the mux ready path is evaluated. CPU release is not exercised by this fixture.

`n2l_boot_dma_epoch` latches one pinned three-role manifest and allocates a
nonzero generation. It owns separate 17-bit admission and commit cursors so
the second 4 KiB receive slot can fill before the first SDRAM commit. A
CRC-accepted frame advances admission only when role, generation, sequence,
address and exact chunk length match. A drained commit advances storage only
when those fields match the storage cursor. At most two accepted chunks may
remain uncommitted. A link fault, wrong commit or premature manifest attempt
faults the epoch; even a rejected replacement manifest revokes the old image.
The receiver also checks the admission cursor's seventeenth bit before it
admits a framed write, so wire sequence zero cannot wrap onto sequence 65536
and reach the SDRAM writer. This check precedes the payload slot becoming
visible to the writer; the 17-bit commit cursor remains wire-visible through
`Q` as a 32-bit next-sequence value.
`all_committed` requires all three declared extents stored and all slots
drained. It is a prerequisite for the stored-SDRAM scan, not permission to
release the CPU. The composed fixture selects this block in its
autonomous-epoch test, and the board generate contains the same product
engine.

`n2l_boot_dma_dispatch` routes one UART byte stream by opcode: `M` enters
the fixed-length manifest decoder, `W` enters the two-slot receiver, and
`Q`, `V`, `R`, `G`, `C` enter bounded control parsers. Each
parser reports its final byte to return the dispatcher to opcode state;
unknown commands and UART/parser faults stop admission until reset. The
86-byte `M` decoder checks version and CRC32 before passing fields to the
epoch tracker. Its first opcode byte revokes the prior epoch immediately, so
a bad-CRC replacement cannot leave an old verified image authorized. On the
board and in the pin-level fixtures it receives bytes from the boot UART PHY
through `n2l_boot_uart_handoff`.

The `Q` query is accepted between complete frames. It waits for all
accepted writes, receive slots and older replies to drain, then snapshots the
epoch tracker's committed sequence, role and offset. A healthy response is a
cumulative proof about which ordered chunks reached idle SDRAM; the RX
admission cursor alone cannot answer a lost ACK. The host codec validates
this response against its own manifest lengths. The engine serializes `m`,
`a`, `q`, `v`, `r` and `g` over one shared ready/valid byte stream to the boot
UART PHY.

`n2l_boot_dma_status` is the bounded `Q` parser and `q` serializer. It checks
the complete nine-byte command, waits for explicit writer, earlier-reply,
SDRAM and UART-RX drain inputs plus both logical credits, and snapshots the
committed cursor once. TX ready/valid stalls leave the current byte stable;
timeouts, UART errors, a generation change or stray RX bytes fault the block.
The engine connects the epoch's **committed** cursor and dispatcher to `Q`;
`q` waits for older `m`/`a` replies and the boot PHY's `tx_drained`. Its
UART-RX-idle input is the absence of a presented received byte
(`!rx_valid`), not the PHY shifter's idle state. This is safe because a byte
that arrives later is still presented to the parser and faults it.

`n2l_boot_dma_replies` is the `m` and `a` serializer with two ordered write-result slots. It reserves one logical
credit at each `W` opcode, captures that frame's accept or prewrite reject
result, waits for an accepted frame's SDRAM commit, and transmits results in
wire order. A reply's credit returns only after the UART TX drain indication;
a later ready NAK cannot pass an earlier pending ACK. The manifest reply
grants two credits only after its own drain. TX stalls, unmatched commit or
reject signals, duplicate in-flight sequences and excess `W` starts fault
the block. The engine connects it to the manifest, write, epoch and `Q`
paths, with reply priority over `q`; its TX ready and drain inputs come from
the boot UART PHY through the handoff.

`n2l_boot_dma_verify` is the standalone `V` parser and `v` serializer.
After a valid generation and frame CRC, it waits for both credits, prior
replies, writes, SDRAM and UART RX to drain before pulsing the scan start.
It snapshots the scan's three actual digests, match result, the writer and
scanner SDRAM wait counters, and its own scan elapsed cycles. It sends the
70-byte CRC32-protected response and acknowledges the scan only after the
last reply byte drains from TX. The wait, scan, TX-byte and TX-drain phases
have finite timeouts. A failed scan or link fault suppresses the response.
As for `Q`, its UART-RX-drained input is `!rx_valid` rather than PHY shifter
idle; a later byte still faults the parser, so no scan result survives it.
The engine connects it to the dispatcher, SDRAM scan and the shared TX byte
stream to the boot UART PHY.

`n2l_boot_dma_release` accepts the CRC32-protected `G` request only for the
unchanged verified generation. It sends one `g` reply through ready/valid TX,
waits for its drain indication, then accepts one CRC32-protected `C` token.
The gate counts at least 80 quiet cycles at 12.5 MHz (160 at 25 MHz, the
engine's `CLK_SCALE`) after `C` and checks the
receive shifter, TX drain, writer/reply queues and SDRAM owner drain before
pulsing `verified_release`. A normal SDRAM refresh may make the controller
temporarily non-idle during the exchange; that delays handoff instead of
faulting the epoch. Bad CRC, stale generation, missing token, unexpected RX
or a changed verified epoch faults until cold reset. The latched boot record
provides generation, manifest-pinned entry and DTB after release. The board
simulation composes the gate with the actual SDRAM controller and boot-only
mux. `n2l_boot_dma_engine` is the shared product composition;
`n2l_boot_dma_board` fixes the simulation-only selectors for the board. The
`BOOT_DMA_ENABLE` board generate connects it to the SoC's DMA leg and the
ROM record. The RTL parameter default is UART-loader mode (`0`); the production
board QSF sets `BOOT_DMA_ENABLE 1`.

DMA mode has a separate boot UART PHY (`EXACT_2M_DIVISOR6`).
`n2l_boot_uart_handoff` drives it at exact-average 2000000 baud (bit_clks 6
at 12.5 MHz, 12 at 25 MHz) in every state, from reset: `I`/`B` identification and acknowledgment and
all image frames share that one rate. After `b` drains and four characters
of quiet (10 x `EXACT_2M_QUARTERS` clocks: 250 at 12.5 MHz, 500 at 25 MHz)
it grants the link to the DMA engine (`high_rate`, the `FAST` state); it holds
the engine in reset until then. A byte at any other rate arrives as a wrong
byte or framing error and leaves the handoff in sticky `FAILED` until cold
reset. The `BOOT_DMA_ENABLE=0` tie-off keeps 500 kbaud (25 x `CLK_SCALE`
clocks per bit). After CPU
release it resets the boot PHY and keeps the
engine's boot record alive for the running CPU epoch; the SoC's runtime PHY is
held reset before that release. The board UART output selects exactly one PHY
by `boot_cpu_run`, which returns low only on cold reset or a supervisor-safe
warm re-arm. The ROM overlays its first four lines with the
assembled checked jump stub and its final line with the hardware record only
in DMA mode. An invalid status or zero generation parks the CPU in ROM.

`n2l_boot_dma_scan` starts only when the current manifest epoch has committed
every declared chunk, receive/write work is drained, and the controller is
idle and initialized. Its `image_complete` input must come from the epoch
tracker; old SDRAM bytes cannot substitute for current-generation commits.
It latches all three role lengths,
expected CRC128 values and one nonzero generation, then reads backing SDRAM
through the same 16-byte controller port. It feeds exactly the declared bytes
to the CRC, ignoring masked tail padding, and exposes all three actual
digests. Verification becomes true only if all three digests match in that
single scan and `image_complete` remains true. A missing response, manifest
change during scanning, unexpected
response or concurrent write faults the scan. A new receive slot, admitted
store, manifest change, reset or protocol fault suppresses and clears prior
verification. The scan result stays valid until acknowledged; mismatch is a
completed unverified result, not an authenticated certificate. The scanner
does not itself release the CPU or serialize results onto UART.

`src/nand2linux/tools/n2l_boot.py` renders the ROM linker and 128-bit rows
from the exact pinned map, with no compiler/device action in its plan command.
ROM text is at 80000000/4096; BSS starts 80100000 and the 4 KiB stack ends 80110000.
Link assertions require reset entry, no initialized data and BSS below stack.
Packing rejects empty, unaligned or oversized binaries and pads only to 4096.
The DTS input is `sw/platform/nand2linux.dts`, including both consoles.

Preserve the reference firmware and startup together. P returns ACK plus
`N2L1`. B receives a little-endian 16-bit divisor, acknowledges at the current rate,
drains transmit, then changes divisor. W receives address/length/data/CRC;
nonzero aligned lengths are at most 65536. R returns ACK, requested bytes and
CRC, with nonzero length at most 65536. Z zeroes an aligned range. G acknowledges,
drains transmit and hands off with the reference fence/fence.i sequence and
hart/DTB arguments. Writes go through the data cache.

There are no N2A1 V certificates, equivalent certificate/range enforcement,
or bounded firmware receive/transmit waits. Ordinary CRC/length/command errors
may return to command dispatch. Observed RX overflow is different: every
loader-owned LSR read (including TX and drain polling) accumulates OE in a
boot-epoch software latch and immediately parks on observing it. No subsequent
RBR read, response byte, divisor change or command dispatch is permitted; queued
P does not clear this state and queued G must not execute after observation.
There is no in-stream recovery. This is not a security boundary against arbitrary peers. N2A1 Session
and its 256-byte pacing, certificates, load budgets and negative-test results
must not be presented as N2L1 evidence.

The UART's new full-FIFO RX event is set-dominant over simultaneous core or host
LSR-read acknowledgement. The read returns pre-edge status; the new OE remains
for the next read. Reset retains priority over both. No FIFO capacity/admission,
byte-lane, interrupt priority or baud contract changes. This preserves ordinary
clear-on-read compatibility: Linux8250 saves clear-on-read LSR flags and reports
OE; it must not lose a new event merely because it acknowledged an older one.

Overflow may truncate any response. No NAK2 delivery, payload integrity, atomic
rollback, or firmware receive-time bound is promised after loss. Stores or a
jump already admitted before observation cannot be undone; an event after the
last LSR observation is not an atomic jump interlock. A missing byte without an
observed OE may still leave the firmware waiting indefinitely. The host must
treat missing/truncated/invalid replies as UNKNOWN, not infer an overflow code.
This is a deliberate loader safety change, requiring fresh ROM qualification;
prior ROM hashes and non-overflow smoke results do not qualify it.

Before any physical use, a separately verified host must validate artifact
hashes and all address/length/overlap bounds before access. Every operation and
the entire session have finite deadlines and an external watchdog. It must
check CRC and independently read back every written or zero-filled byte before
an explicit G. After any uncertain transfer, error or deadline it must not G,
retry, guess a baud rate or reset automatically; close and report target state
unknown. These host requirements do not imply firmware-enforced guarantees.

## Display and software baseline

Reference VGA is at `0x30000000`, size `0x4000`: control/color/status/geometry
at offsets 0/4/8/12, text at `+0x1000`, font at `+0x2000`; the final page is
reserved. Text has 80x30 visible byte cells; font is 256x16 bytes, bit 0 leftmost.
The 25 MHz raster is 800x525 total, 640x480 visible. Preserve its CPU/pixel RAM
and control crossing behavior for the first baseline; native inference and
crossing analysis are fresh gates, not inherited capture guarantees.
The fixed IRGB byte selects foreground in bits7:4 and background in bits3:0;
control enable resets to1 and color to0x70. Pixel text/font reads and raster
sync/status describe the same output coordinate after the two-read pipeline.
Runtime enable0 blanks RGB while sync continues; structural SCANOUT_ENABLE0
ties RGB black and both syncs high without removing the MMIO memories.
Software holds the multi-bit enable/color pair stable; two pixel-domain samples
feed a frame-start commit. There is no queued mailbox, epoch or
arbitrary-boundary atomic update interface. G5 verifies held settings
well outside the sampling aperture and fresh reset alignment; it cannot prove
metastability behavior or a coherent software snapshot.
The display has no programmable palette table, frame counter, frame-event or
age register. Software uses the fixed IRGB foreground/background indices and
the control/status/geometry registers above; no counter, age or
queued-event guarantee is exposed.
The raster counters and the text/font byte addresses are unsigned; where they
meet the package's 32-bit constants they are zero-extended explicitly to 32
bits and the constants are never narrowed.

The text and font RAMs (`n2l_vga_ram`, one instance each) are four
byte lanes of 1024 words, each lane built from two common memory contracts
(`g_lane[*]`): a bus-side
[`n2a_sync_ram_held`](../../common/memory/SHARED_CONTRACTS.md#enabled-read-hold-composition)
(`u_bus`: write `wr_en && lane_wr_en[lane]`, read enabled by `rd_en`, held
word while `rd_en` is low, OLD byte on a same-address read/write edge) and a
scan-out replica
[`n2a_sdp_ram_dc`](../../common/memory/SHARED_CONTRACTS.md#independent-clock-read-replica-collision-undefined)
(`u_pix`: the same lane write on `clk`, one byte read per `pix_clk` at the
word index, lane selected by the registered low two address bits). `rst`
qualifies the module's assertions only; storage, enabled reads and the held
word behave identically with `rst` high, and no storage is reset or
initialized. A same-word cross-clock collision yields unspecified pixel data
for that read only. The simulation registry lists the portable backends; the
QSF lists the Intel backends and the shared wrapper. The fitted
mapping (`Single Port` / `Port A RDW Old data` for the bus lanes,
`Simple Dual Port` / `Dual Clock` / `Mixed Width RDW Don't care` for the
replicas) is read from the DE2-115 Quartus fit and timing reports
([DE2-115 fit](../fpga/DE2-115.md#fit-and-timing)). A recorded fit does not
imply a fit of a later source head.

Preserve the reference Buildroot external recipe and GPL VT driver, RV32IMA
ilp32 musl/static userspace, embedded initramfs, VT/font/PTY/script support,
UART shell mirrored to tty1, and bootargs with tty0 then ttyS0 last. Buildroot
pin is `d030e36bbc9669230c015be971b14b6e062cfdde`; OpenSBI pin is
`057eb10b6d523540012e6947d5c9f63e95244e94`. Lost reference binaries are not build
inputs. The baseline dump interface is not an immutable coherent snapshot.

## Text-memory measurement

The text-only measurement uses the actual 2400 visible byte cells at
`0x30001000..0x3000195f`, arranged row-major as 30 rows of 80 cells. If collected
as 600 aligned 32-bit words, expand each word little-endian into four cells.
Retain all numeric byte values, including spaces and non-printable/non-ASCII
values; an ASCII presentation must escape or annotate unsupported values rather
than invent glyphs. Preserve exact address/count/order and the complete raw
UART transcript with extraction offsets and bounded command/result disposition.

Bind the measurement to the loaded destination source, SOF, Image, firmware,
DTB and uninterrupted operator-reported boot epoch. A timeout, status failure,
missing/duplicate/out-of-order data or truncated record cannot be accepted as
a complete grid. Shell/photo evidence is separate and does not supply missing
memory values. This sequential observation does not claim atomicity across
concurrent VT updates, font/palette identity or a single complete stable raster.
Font readout and an immutable full-capture kernel are not required for this
accepted text-only scope. No reset, retry or new physical action is implicit.

## Performance counters

The [PMON contract](../pmon/HAS.md), [implementation](../pmon/MAS.md) and
[verification plan](../pmon/DV.md) own standard programmable counter behavior.

The SoC exposes vendor-neutral JTAG scan ports (`jtag_tck`, `jtag_ir`,
`jtag_capture`, `jtag_shift`, `jtag_update`, `jtag_update_ir`, `jtag_tdi`,
`jtag_tdo`). `u_jtag_keyboard` drives `u_n2l_ps2` injection on the functional
reset epoch; UART hostbridge has no keyboard ports. Board binding is the
manual instance0 `n2a_jtag_virtual` (common); unrelated simulation fixtures tie scan
inputs idle and leave TDO open. [Input MAS](../input/MAS.md#jtag-endpoint)
owns handshake, pipeline and reset behavior.

## Pending-store concurrency contract (issue 175)

This section specifies the target of [issue 175](https://github.com/amichai-bd/nand2anything/issues/175).
It is not a claim that all five milestones are implemented. The
[transaction-queue description](#data-cache-transaction-queue) describes the
current RTL; the capacity and controller changes below remain targets until
their corresponding implementation milestones land. Validation status and
exact tested commits belong to the issue execution ledger.

### Capacity and ownership

The D side uses eight transaction entries without changing the I side's four.
Four distinct ordinary store-miss lines may be pending simultaneously. A fifth
line may belong to the single unresolved CPU load. One entry is reserved for
serialized maintenance/probe service and two credits cover admitted lookup
pipeline stages. The admission counter includes requests not yet allocated in
Q2; a hit or same-line merge returns its speculative allocation credit. A new
store cannot consume the demand or maintenance reservation. Queue occupancy
alone is not sufficient to admit an access. Same-line stores may merge while
the four store-line quota is occupied, provided a lookup credit exists.

The quota limits retired pending store lines. Q102 admission precedes the
translated address and hit/merge verdict, so a lookup at quota may consume a
pipeline reservation. If it is a fifth distinct store miss, Q105 holds that
store and prevents younger admission until an older line completes installation.
The transient fifth owner is unretired; hits and same-line stores instead
complete normally. Thus a full quota does not force every store to drain before
its address can be classified. A demand load uses its separate reserved owner
when the four older store lines remain pending.

The CPU interface still permits only one unresolved ordinary load. A pending
store does not globally block loads: resident hits and completely covered
merge-buffer reads complete normally. A partially covered merge-buffer read
waits for that line's unique fill; an unrelated load miss reserves its own
entry. Admission remains based on registered ownership, not a combinational
ready/valid loop through live Q102 translation or request qualifiers.

Each pending line retains its entry until fill installation has consumed all
associated data and a dirty victim has been safely accepted downstream. The
load-response obligation is separate: an early load response clears only that
obligation. Its data is captured before younger stores can modify the same
entry. An entry is not reusable merely because its fill entered the lookup
pipeline. A late response cannot address a reused owner.

### Requested bytes and early response

The validated Q103 RAM request carries a positioned four-bit read-byte mask
on a D-cache-specific sideband. Peripheral `t_mem_word_req` consumers keep
their existing contract. The bus owns address alignment and signed/unsigned
load extraction; the cache returns positioned word bytes. PTE and atomic
reads request a complete word; line probes require a complete coherent line.
Faulting or replayed requests have no allocation, forwarding or memory effect.

For a nonempty legal load mask, early forwarding is allowed exactly when
`(modified_bytes & required_bytes) == required_bytes`, with both masks aligned
within the 16-byte line. All required data comes from older accepted stores.
Unrequested bytes have no load-result meaning. Partial coverage never produces
an architectural response; it joins the outstanding line's fill.

The early result uses the ordinary response pipeline, not a new asynchronous
CPU data path. Captured response identity/data survives CPU holds and is
consumed once. Fill installation must not answer that load again. Successive
loads to the same pending line each own a distinct response even though they
share the line. Signed extension is tested at the bus/CPU boundary as well as
byte coverage at the TQ boundary.

At an entry update edge, returned memory bytes populate only previously
unmodified bytes; an accepted older store merge then overwrites its selected
bytes. A load snapshots the bytes appropriate to its program order, and
subsequent stores cannot change that snapshot. A Q2 merge into an entry being
selected for installation delays installation or uses an explicitly verified
forwarding path; it must not install the pre-merge snapshot. Returned fills
receive a reserved issue opportunity after at most three competing core
lookups. Ready entries are selected in round-robin order, advancing the cursor
only when a fill actually issues. An eligible entry waits at most seven other
fill selections, so reuse of lower-numbered entries cannot starve it. With
continuous writeback credit, the eight-entry scan and three-cycle installation
reservation bound each ready entry's installation within 64 cycles, including
a possible same-entry merge delay.

### Memory queues and line completion

A D-fill owner carries physical line address, stable transaction identity and
whether a CPU load is waiting. The MC D-fill queue has five pending slots,
enough for four store lines plus one demand line; the active SDRAM operation
has its own owner record. Producers use explicit acceptance/backpressure and
retain requests until accepted. The pending-read queue stores line address,
producer owner ID and demand status. A line-matching promotion updates demand
status without allocating another read or replacing its ID. Requests retain
FIFO order within each priority group; selection prefers demand until two
consecutive demand grants, then selects the oldest waiting store. The MC must
snapshot its selected ID/address before presenting a stalled device request;
removal names that retained ID even if a newer promotion changes the current
candidate. Simultaneous removal and insertion can accept into a full queue.
The small queue compacts remaining records on removal rather than moving or
renaming any producer owner. A matching demand joins/promotes the existing
owner rather than creating a second line read. Priority selection may choose
an older waiting demand ahead of unrelated store fills; same-line operations
retain their required order. Queued entries are small records, not five copies
of line data. The TQ owns returned-line storage.

The D-cache registers its demand-promotion hint (a read core request's
line) for one CPU cycle before it reaches either fill queue: the D-cache's own
pending-fill demand bits, the outgoing fill demand and the MC promotion input.
The core request settles late in the CPU cycle, and the MC50 queue selects its
candidate from next-state entries at every MC edge, so the unregistered hint
formed a CPU-to-MC50 path with only half a CPU cycle. Promotion is a priority
hint only. It never allocates, removes, duplicates or renames a fill owner;
each queue compares the registered line with its current entries. A hint whose
line has since been taken matches nothing, and one that matches an equal line
only marks it demand. Demand priority applies one CPU cycle later.

The D adapter holds up to five unaccepted offers, including their TQ IDs and
promotion state. Accepted offers move independently to the MC: an eight-bit
owner map and per-owner line address identify late responses without serializing
new offers behind an active read. A returned ID selects its saved address;
assertions compare the returned address and reject unowned responses or ID
reuse. The TQ still retains that entry through installation. An ordinary load
promotes its matching queued line, including before MC acceptance. With a
same-cycle backend, acceptance delivers directly without creating a late owner.

The SoC admits a D-fill request targeting the boot ROM only when all earlier
SDRAM fills have returned. While that ROM fill is pending, it holds subsequent
D fills. The ROM response retains its accepted ID/address. This admission rule
prevents simultaneous ROM and MC returns to the single D response port while
allowing several SDRAM fills to remain outstanding together. The I-fetch overlay applies the same between-groups rule to its two owners;
I and D have separate pending counts and response ports. Auxiliary reads retain
their existing single-owner response lifetime.

The I-fetch queue has two request slots with independent response ownership;
both retained I-side demand/prefetch owners can be accepted independently.
Returned IDs select their original owner records; an unaccepted offer remains
stable across redirects or demand promotion. Bypass likewise retains its old
fetch address across a stalled offer and does not serve a redirected PC with
that old response. Existing lifetime and speculative-credit limits remain
authoritative. The
auxiliary host/bypass channel retains one slot. The writeback buffer retains
four byte-masked line entries. A dirty replacement must reserve a downstream
write slot before discarding its victim; a posted pulse without capacity is
forbidden. Do not allow all read-response/install storage to wait on a writer
that itself needs a free read entry.

All read returns carry stable owner identity. A return is held until accepted,
or a credit proves the destination can always capture it. The adapter must
not use the baseline single `fill_line` register to identify several requests.
The SDRAM engine executes one transaction at a time
([command sequencer](#sdram-command-sequencer)). Logical queues do not imply
physical bank concurrency.

### Writeback forwarding and bounded arbitration

A full matching queued writeback may answer a line read without a device READ.
Capture that line and the read owner atomically. Keep the write entry pending;
forwarding is not write completion. For partial buffered coverage, read SDRAM
and overlay the buffered bytes in defined same-line order. A write accepted
by the SDRAM engine is no longer searchable in the queued buffer: a matching
read waits for its completion in this implementation. This avoids an extra
in-flight forwarding data record.

The cache crossing publishes its existing response record on CPU25 at the
same prequalified common edge, and its credit/status/PMON bank is CPU25 as well. This replaces response register ownership without adding a stage or
changing CPU response latency. The [clock owner](memory-clock-domain.md#cpu-response-bank-ownership)
defines registered functional reset, pending/live selection and mandatory
CPU-to-MC old-valid hold and MC-to-CPU capture timing. Default constraints and
controller100 mixed-source control budgets remain unchanged.

At the related-clock cache-to-MC boundary, every read producer obeys the
[per-channel return-capacity contract](memory-clock-domain.md#crossing-rules).
Reserve before presenting a physical read or removing a forwarded queue owner;
device reads and forwards share the reservation. Retain it through late staging,
accumulation and the undelivered aligned hold until CPU sampling. Old-value
semantics forbid reuse on that delivery edge; the next fast edge may reuse it.
An occupied read return slot leaves writes and other eligible channels able to
progress. The MC has exactly one added fast arbitration stage; return reservation
is flow control rather than another arbitration stage. The registered forwarding
match is revalidated against the live full entry and candidate address.
The decision not to present a read uses only registered state: in the FAST
MC the read is withheld when the forwarding read is eligible (same candidate
terms as a forward) and a registered match bit is set. The live revalidation
then gates only the forward capture, not the device request, so the
controller's take and next-pin decode start from MC50 flops. A forward
always implies such a registered match, so a read is never both forwarded and
presented. If revalidation fails (the entry was popped or merged, or the
candidate changed), that cycle neither forwards nor presents; the match is
re-registered from the current candidate, so the read proceeds one MC cycle
later. A held read is never withheld or withdrawn.

A simultaneous write-buffer merge and read snapshot must follow their accepted
ordering. A pop cannot erase the only copy before either forwarding captures
it or the read is ordered after physical completion. New writes to the same
line cannot make an older returned read mutate. Only one complete response is
selected into the response register per cycle; an SDRAM completion has a
reserved capture opportunity when it coincides with a forwarding candidate.

Use rotating service across D reads, I reads, auxiliary reads and writes.
The cursor advances only when a physical operation is accepted or a buffered
read snapshot is captured. Write-buffer urgency permits a selected write to
retain the cursor for one additional consecutive write, then an eligible
read gets a turn. Urgency does not restart rotation ahead of waiting reads. Within D reads, waiting demand may bypass unrelated queued
stores, but after two demand grants an eligible older store fill receives a
grant. A presented operation retains kind, address and ID until accepted;
arbitration never replaces it while SDRAM is not ready. Before WRITE acceptance,
legal same-line posted merges may update selected WB-head bytes and grow its
mask. The controller captures the exact pre-edge payload at the handshake;
in-flight and response snapshots then remain immutable. A same-edge post/pop
excludes the popped entry from merge search and queues the new update separately,
so neither update is lost. Held READ identity remains stable. A grant may coincide with the
completion of the operation in flight (a read's response cycle or a write's
precharge cycle, the controller's capture points); a buffered-line forward
still requires no operation in flight, so at most one completion enters the
response register per cycle. An eligible class is serviced
within eight completed arbitration opportunities (excluding an operation
already in flight). The oldest eligible D store receives service within three D grants. With
`k` older queued stores, a store is selected within `3*(k+1)` D grants; the
five-slot queue therefore bounds any continuously eligible store to 15 D
grants, assuming the MC follows the queue's selected candidates. A controller
choice already held before eligibility can precede that count. The three-grant
bound is per oldest store, not a claim that all five entries can complete in
three grants. Tests express bounds in completed opportunities; cycle deadlines also include
bounded backend stalls, refresh, and the current operation's worst-case cost.

### Maintenance and verification boundary

Atomic warm-up, architectural fences, translation changes, coherent I/host
probes, halt and warm reset include all admitted, queued, active, returned and
installing owners. A load hold cannot stop older fills/writebacks progressing.
A younger precise fault does not discard an older accepted store. No pending
queue or captured early response may be omitted from drain completion.

Acceptance is simulation-only: cache/TQ units, controlled MC backend,
SDRAM-pin-model composition, then CPU and bounded Linux simulation. No
synthesis, FPGA fit, board timing or physical-performance evidence is implied.
The [DV plan](DV.md#pending-store-concurrency-verification-issue-175) owns the
requirement-to-test mapping and failure bounds; the issue owns execution history.

### Reset assertion and simulation diagnostic contract

The fast controller's state and IO/OE, and the crossing's phase/mailbox/hold
registers, assert reset asynchronously. The CPU-qualified cold reset releases
at a CPU edge; its fast-domain recovery path remains single-cycle. Warm
reset uses quiesce, sampled permission, qualified commit and REINIT rather
than restarting the SDRAM's cold power-up sequence. Pending intent includes
the registered commit until aligned consumption, preventing optional refresh
in the intervening fast cycles.

The dedicated #361 Verilator control admits the exact SYNCASYNCNET identities
below, after inspecting both reported uses. Concurrent assertion
`disable iff` observes the reset used by async state; assertion guards,
sampling and severity are unchanged. External fixture resets additionally
have synchronous protocol/model observations. This disposition does not
replace the off-edge assertion and release/phase behavior checks in the
[DV plan](DV.md#100-mhz-controller-and-io-verification).

| Declaration/identity | Asynchronous use | Synchronous observation |
| --- | --- | --- |
| board fixture `rst` | fast controller state and IO | controller concurrent assertion disable |
| fast fixture `qualified_rst` | crossing and controller state | crossing concurrent assertion disable |
| perf fixture `rst` | CPU cold-release synchronizer | fixture observation registers |
| halt fixture `u_fixture.soc_rst` in perf top | crossing state | SoC concurrent assertion disable |
| boot pin fixture `rst` | cold-release synchronizer | boot protocol state |
| boot pin fixture `g_fast_memory.unused_rst` | controller state and IO | crossing concurrent assertion disable |
| boot SoC fixture `rst` | cold-release synchronizer | device protocol observation |
| boot SoC fixture `soc_rst` | crossing state | SoC concurrent assertion disable |

The direct halt-fixture fast shell/extensions/warm compositions additionally
admit `n2l_halt_fixture.soc_rst` (crossing async state versus SoC assertion
disable) and `n2l_halt_fixture.rst` (release synchronizer async assertion
versus the fixture's synchronous drain witness). Their uncontrolled
inventories contain exactly those two new subjects and no other new warning.

### Related-clock word-write reservation assertion

The advertised word credit is `cpu_mc_view.wr_ready` sampled at the CPU Q102
admission edge. The reserved word posts at the next common Q103 edge even
when current published credit has dropped. An assertion-only CPU history
register captures that exact advertised credit with old-value semantics;
the fast MC's canonical concurrent ERROR property samples the history from
its preceding fast edge, which still carries the preceding CPU admission
period. It does not sample fresh raw fast `wr_ready` or an arbitrary older
credit. Cold reset clears history, functional reset masks published credit,
and the MC's existing reset disables the check. Ratio1 keeps the original
`wr_en |-> $past(wr_ready)` condition exactly. Live buffer overflow, crossing
capacity, byte-mask and ordering checks remain separate.

Logical cache/TQ-to-MC queue acceptance is distinct from physical SDRAM
acceptance. After reset release, valid aligned phase and the existing
ownership/quiesce/epoch admission controls, preinitialization logical reads
and serial auxiliary requests retain their owners/payloads under queue capacity
and wait for the engine. No no-ready auxiliary or posted pulse is discarded
by an engine-ready gate. Only physical SDRAM take requires legal engine
readiness. Credits describe queue capacity, not a new initialization policy.
MC stall/init cycle counters and the pending-read watchdog remain in CPU-cycle
units via the aligned CPU tick; transaction events remain exact fast counts.
The inherited8192CPU-cycle watchdog is not shortened to8192fast cycles.

The Python `dv/platform/cpu_source.py` adapter measures two actual CPU rising
edges (40 ns period), launches the complete halt/host field bundle at the defined
1 ps settled phase after a CPU edge, and holds it until a later permitted launch.
The 1 ps delay is simulator scheduling. A value-change observer independently
checks the measured phase and full-period hold, including clear/deassert paths;
ordinary warm commands do not use its cold-abort exception. Existing physical
CPU registers and aligned held views remain the source classes for board SDC.
Raw fixture ports stay explicitly virtual in AST reports rather than being
reported as CPU flops. The shared loader seeds resume under cold reset at a CPU
edge and preserves the reset-deasserting falling edge and zero mcycle origin.
