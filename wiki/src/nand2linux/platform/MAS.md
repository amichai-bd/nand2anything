# nand2linux platform contracts

Module contracts of the single `n2l_` implementation described in the
[HAS](HAS.md); N2L1 is its UART-loader boot protocol. Verification is in the
[DV plan](DV.md).

<!-- wiki-budget: one owner for the CPU, cache, memory-controller, SDRAM, boot-DMA and UART module contracts whose interactions (drain, ordering, reset) must be read together; HDL comments cite this page by path -->

## CPU, caches and memory

### Boot-only SDRAM ownership

`BOOT_DMA_ENABLE` places `n2l_boot_sdram_mux` between `n2l_mem_ctrl` and the
SDRAM controller. The RTL default is UART-loader mode (`0`); the production QSF
sets 1, and a fit at 0 is an N2L1 fit that cannot qualify this path.

- **Cold reset** grants DMA ownership and holds CPU, caches, bus devices and
  `n2l_mem_ctrl` in functional reset while the sequencer initializes and
  refreshes. The DMA port has one 16-byte line request and one read response;
  it owns no pins or refresh. Requests are 16-byte aligned; an accepted write
  has a nonzero mask. `ready` and read responses go only to the owner.
- **Release.** `verified_release` comes from the boot-DMA engine after stored-
  SDRAM verification and UART handoff; the mux does not compute it. A release
  concurrent with an outstanding/offered DMA request, an invalid request or an
  unexpected DMA response latches a boot fault and holds the CPU until cold
  reset. A clean release stops DMA admission, waits for initialization and idle,
  then grants CPU ownership once. A later DMA offer is refused and recorded as a
  fault without taking SDRAM from the CPU.
- **Warm re-arm.** In DMA mode the supervisor first halts producers, drains
  CPU/cache traffic and commits the safe reset boundary; only the following
  functional reset returns the mux to DMA, clears the boot record and image
  epoch and holds the CPU for a second verified release. The release wait needs
  SDRAM readiness while caches stay held; a verified release is admitted only
  with the supervisor idle and fault-free; cache tag sweeps follow the next CPU
  release. Failed quiescence or reinitialization never changes ownership. The
  non-DMA profile keeps its CPU restart.
- There is no runtime DMA or coherence protocol. `R` reads one stored line at a
  time after earlier writes drain. The final release checks reply queues empty
  before `G` and the shared PHY drained at admission and again after `g`; the
  PHY-drained signal falls while `g` is on the wire, so it is not the release
  module's continuous stability condition.

The RV32IMA/Sv32 CPU has six stages: Q100 Fetch, Q101 Decode, Q102 Execute,
Q103 MA1/tag, Q104 MA2/data, Q105 Writeback/retirement; MMU/TLB, reservations,
exceptions and fences keep their architectural contracts. Each cache has
16-byte lines (D-cache MRU bit flip, I-cache tree-PLRU); the board selects
geometry through `n2l_soc` `ICACHE_SET_ADRS_WIDTH`/`ICACHE_WAY_WIDTH` and
`DCACHE_SET_ADRS_WIDTH`/`DCACHE_WAY_WIDTH`. Miss queues, byte-mask merging,
dirty writeback, fetch buffering and fence.i drain/clean are preserved; the
data-cache miss hold and page-table retry interfaces belong to this pipeline.

### Retained instruction lines and refill ownership

**Retention.** The fetch adapter retains eight 16-byte physical lines across
branches. A qualified buffer hit supplies Q100 for Decode at the next edge; a
cache hit still uses the tag/data read edges and its Q3 line can supply the
fetch directly and enter the buffer on its consuming edge. Buffer lookup never
bypasses translation, execute permission or redirect qualification.

| Rule | Contract |
| --- | --- |
| Ranks | Eight unique 3-bit ranks give exact LRU among valid entries; only accepted consumption promotes (a held PC is not reuse). |
| Insertion | Refresh a matching line in place (rank unchanged), else the first invalid slot, else the oldest slot other than last edge's qualified fetch line. Every unconsumed insertion enters cold. Close the victim's rank gap, insert, then apply the previous edge's consumption touch last. Invalidate beats insertion/touch and clears the pending touch; the unused-prefetch marker clears with the touch and survives a duplicate refresh. |
| Timing | Victim eligibility compares registered ranks in parallel (first slot wins ties). Insertion, the older owed transfer touch and the newer consumption touch each read an immutable rank snapshot; no extra stage. Next state uses only registered state and cache/fill responses, never the late fetch address, lookup or read enable. A redirected fetch consuming a cold line evicted on that edge is served that edge; its next word refills. |

**Prefetch and ahead slots.** Only consumption requests the next physical line
as an original memory-prefetch (completion cannot chain); it waits for
admission, is replaced by a newer consumed line, cleared by fence.i, stays in
the same 4 KiB page and RAM window and skips resident/owned lines. A new
unresolved qualified demand has admission priority; once a demand owns its
lookup/RAM reservation, a hit-only ahead lookup may overlap its backend wait
but cannot start speculative MC traffic. Two ahead slots hold physical tags,
128-bit lines, a wanted-lookup flag and a consumed-transfer flag. A registered
window originates at an admitted demand or a line consumed on the previous
edge and offers its next two lines in the same page/RAM window; repeated words
do not retry dropped offers. Priority: demand, original memory-prefetch, then
an ahead lookup (which needs a qualified fetch in the window, no new demand,
free owner/TQ credit and no active speculative lookup). No translation, BTB,
delivery width or read stage is added.

Ahead hits can supply the instruction directly; consumption transfers the line
into retention on the following edge. A normal selected hit or fill insertion
wins the single retention port; a conflicting consumed offer keeps its data,
transfer flag and owed touch until its own insertion, older consumption first,
with the newer previous-edge touch applied last. Window replacement waits until
all consumed slots insert; a matching completed line survives a window slide;
unrelated unconsumed offers are discarded when the origin changes. Fence/reset
clear offers and window metadata; inactive/faulted translation admits nothing.

**Cancellation.** An extra lookup keeps its `ahead` identity. At its valid Q3
miss a qualified matching demand promotes first (including on that edge) and
continues ordinary miss service; otherwise `i_lookup_cancel_Q3H` returns that
owner and its I-TQ entry once and suppresses the far fill. It never names a
HIT, FILL/install, merged `mb_hit_cancel` answer, original prefetch or another
entry, and acts only in LOOKUP; a presented/held MC request is irrevocable. An
original wanted prefetch matching a dropped extra may retry. The D adapter ties
cancellation inactive.

**Owners.** Two owner records reserve capacity at lookup admission, before
hit/miss, and keep line, speculative identity, effective demand class and
returned data. LOOKUP transfers its credit on miss to WAIT_RAM; a hit returns it
when its response is consumed. A miss runs WAIT_RAM, RAM (no D-cache probe),
RESPONSE, INSTALL, holding credit until the final TQ fill response and array
write are consumed; TQ entry release alone does not release ownership. At most
one originally speculative owner holds the separate speculative credit, which
returns at line delivery (INSTALL entry), so a second speculative owner can
exist only while the first installs. A qualified fetch matching either record
promotes its class at that edge; RAM/response arbitration reads only the
registered class (next edge). Deduplication includes the initial lookup
interval. An unreserved third demand cannot block older owed owners. New
speculative RAM work waits while a registered demand is unresolved, except that
on the demand's admission edge a waiting speculative owner may take a free
channel (the demand then waits for at most that transaction). A cache hit beats
retained fill delivery to the insertion port.

`line_req.valid` offers a RAM-channel request accepted by `line_req_ready`; a
stalled request keeps its address and owner ID, both owners may wait in MC, the
returned ID selects the owner record, and an accepted line is irrevocable.

**Fence.i.** The pulse immediately suppresses delivery/insertion and new
lookups/prefetches; owed probes, RAM reads, returns and installs continue, and
the same pulse starts the D-cache clean. Only after both owners and all response
effects complete and `dclean_busy` is low are the I-cache valid flops cleared in
one cycle (no tag sweep), so no post-fence fetch reaches memory before the
clean's write-backs are in the MC write buffer, whose read merging serves fetch.

**D-cache clean (`fence.i`).** The only I/D coherence mechanism: the I-cache
refills without probing the D-cache, so software writing code executes
`fence.i` first (Zifencei).

1. **DRAIN:** the core is held (`ready_Q102H` low, `busy_Q102H` high) and new
   host reads wait. Admitted accesses, store misses in merge buffers (their
   fills install) and issued host reads finish; the I-cache has no fetch owner
   or RAM offer (`fetch_quiet`); DRAIN ends in a cycle with nothing issuing.
2. **SWEEP:** one `CACHE_CLEAN_LU` lookup per set per cycle (256 in product).
   A clean writes back the set's first dirty way through the fill-victim
   `DIRTY_EVICT` path and clears only its modified bit (valid, tag and
   replacement kept). If another dirty way remains (`clean_more` in Q2), the
   set is looked up again next slot with Q3-to-Q2 forwarding: one lookup per set
   plus one per further dirty way.
3. **Credit:** a clean issues only when the dirty cleans in Q2/Q3 plus itself
   fit `wr_free` (from `n2l_mem_ctrl`); no other writer is active, so every
   write-back finds its entry. A full buffer stalls (never drops); an unissued
   repeat is revisited first.
4. The sweep ends when every set issued and no clean is in Q2/Q3. With caches
   disabled DRAIN returns to idle.

The D-cache counts fences, busy cycles and lines written back. Old responses
cannot repopulate the buffer; warm-reset drain includes final installation and
pending bypass service.

### Integer multiply and divide

`n2l_cpu` connects Q102H through `n2l_exe` to `n2l_muldiv`, which captures
operation, operand magnitudes and signs at admission.

| Operation | Contract |
| --- | --- |
| MUL, MULH, MULHSU, MULHU | One unsigned 32x32 inferred product in a 64-bit register; sign correction selects the high half, MUL the low half. One RUN cycle then DONE: two Q102H wait cycles including admission. Cyclone IV E multiplier mapping and timing are synthesis evidence. |
| DIV, DIVU, REM, REMU | Unsigned restoring division on magnitudes. One registered SETUP finds leading ones and sets `{remainder, quotient} = \|dividend\| << (32 - iterations)`, `iterations = msb(\|dividend\|) - msb(\|divisor\|) + 1`; one quotient bit per RUN cycle. Latency `2 + iterations` (3-34) wait cycles; zero or shorter dividends finish after SETUP (2); divide by zero on admission (1). SETUP separates negation from leading-one detection; DE2-115 timing qualifies it at 25 MHz. |
| Reuse | The last completed division's raw operands, signedness, quotient and remainder are retained; DIV/REM or DIVU/REMU with the same raw pair and signedness return either result on admission (1 wait cycle, 2 edges through consumption). Changed operands or signedness always miss. Multiplication keeps the entry; a new nonmatching divide invalidates it until completion; reset or `kill_Q102H` invalidates it even with DONE held. No new architectural state. |

Divide-by-zero, INT_MIN/-1 overflow and remainder sign follow RV32M. DONE holds
busy, valid and the result until `ready_Q102H` consumes it. Synchronous reset
cancels SETUP, RUN and DONE with no stale result; a late replay's kill beats
admission, iteration and consumption. A debug hold cannot consume or retire the
result; an interrupt is accepted only once the held divide has a result and
suppresses its write before re-execution. Consumers: the CPU in `n2l_soc` and
the [arithmetic fixture](DV.md#bounded-cpu-arithmetic-verification).

### Canonical atomic completion and reservation boundary

The atomic unit guarantees no duplicate effect, a precise result and reset
ownership. Cache-miss latency is resolved before admission (no `backend_wait`
input): canonical atomics warm their line first. An admitted LR/AMO issues one
word READ, consumes its two-edge response after a WAIT state in MODIFY and
issues at most one word WRITE; SC omits READ. Physical address, virtual
retirement address, operation and operand are captured at admission. DONE holds
the result until stage advance and never reissues. LR/AMO return the old word;
SC returns zero on success, nonzero without a store on failure, and consumes the
reservation either way. The reservation is one physical word: LR replaces it;
SC/AMO, an issued same-hart ordinary store (to any address) or a trap/mret
redirect invalidates it; an accepted coherent held-loader SDRAM write also
invalidates it. LR creation wins over a coincident older store's clear; held
loader writes cannot coincide with an executing LR.
Synchronous reset cancels ownership and reservation but cannot roll back an
accepted write. The held Q102H atomic owner stays distinct from the Q103H store
owner; two identical stores from different instructions are two effects. No
external coherent writer, different-line survival or external-coherence claim
follows; the [atomic DV](DV.md#atomic-instruction-encodings) owns evidence.

**Redirect during halt drain.** New-fetch readiness and redirect acceptance are
separate: while a debug halt waits for an older memory operation to drain
through Q105H, an advancing Q102H redirect (taken branch/jump, trap, xret,
refetch) still updates the fetch PC and kills the younger word. Branch, trap and
refetch redirects are suppressed during a pipeline hold, so a frozen slot
redirects once, when it advances. Fetch holds its PC otherwise, and an assertion
requires every redirect to belong to a valid advancing slot. A
[branch prediction](#branch-prediction) redirect obeys the same rule.

**Arrays.** Each cache has one tag RAM row per set and **one (sets x ways) x
128 data RAM** addressed `{set, way}`: 4096x128 `{set[8:0], way[2:0]}` for the
I product, 1024x128 `{set[7:0], way[1:0]}` for the D product, 256x128
`{set[5:0], way[1:0]}` for the 4 KiB profile. A D row holds tag/valid/modified/
MRU per way; an I row holds tags and tree-PLRU bits, with valid bits as one flop
per way and set and no modified state. Each is an `n2l_cache_array` over the
common [`n2a_sdp_ram_enabled`](../../common/memory/HAS.md#enabled-simple-dual-port-same-clock-ram).
A lookup enables the tag read; comparison selects the line; only a hit enables
the data read. Store/probe hits select the matching line; a dirty refill reads
its victim first; clean fills and demand misses read no data. Writes use an
independent port; a same-edge read/write returns OLD_DATA, and the cache
forwards the preceding Q3 write from its Q4 record into the selected Q3 line.

### Branch prediction

The fetch stage (`n2l_if`) predicts transfers. A prediction only chooses the
next fetch address and is checked against the prediction carried with its slot
before any younger word retires; a stale or aliased prediction costs a redirect,
never correctness. RAS and BTB are adapted from nand2doom #264
(`src/nand2doom/rtl/core/n2d_if.sv`) at a different stage and policy; n2l owns its
copy. `BTB_ENTRIES` and `RAS_DEPTH` are `n2l_if` parameters (64, 8; 0 removes
either), kept local because `n2l_pkg` closures without the fetch stage would see
them unused. Unpredicted, a taken branch/jal/jalr resolves in Q102H and costs two
bubbles.

| Stage | Predicts | Cost when right |
| --- | --- | --- |
| Fetch (Q100H) | Direct-mapped BTB indexed by `pc_Q100H` word bits above the byte offset, tagged by the next 14 bits. A valid entry with counter >= 2 sets the next PC to its target, or the RAS top for a return entry (none while the RAS is empty). | 0 bubbles |
| Decode (Q101H) | A slot the BTB did not predict taken: `jal` with a word-aligned target, or canonical `jalr x0, 0(ra)` with a nonempty RAS. No static rule for conditional branches. | 1 bubble |

A decode prediction redirects only on the edge its slot enters Q102H; it drops
the word fetched that cycle and leaves Q101H a bubble. Checks, against the
carried prediction:

1. **Not a transfer (decode).** A BTB-predicted word that is no branch/jal/jalr
   refetches `pc + 4` as it enters Q102H and carries no prediction. Fetch and
   decode classify by opcode, so a reserved branch/jalr encoding (branch funct3
   2 or 3, jalr funct3 not 0) keeps its prediction, decodes illegal in Q102H and
   takes exactly one illegal-instruction trap (mepc = word, mtval = encoding);
   the trap squashes the path and trains nothing. An assertion requires every
   predicted-taken Q102H slot to be a branch, jump or such an illegal word. The
   check is in decode so `dmem_stall_Q102H` stays off the `next_pc` select.
2. **Direction (Q102H).** A predicted-taken branch resolving not taken
   redirects to `pc + 4` (`n2l_exe` steers it onto the target).
3. **Target (Q102H).** A taken transfer redirects unless predicted taken with
   exactly that target.

Q102H redirects use the existing gating (valid slot, no replay stall, no hold,
no trap redirect); a misaligned target replays as a fault and never redirects.
Training happens from Q104H as the slot retires into Q105H; a killed, replayed
or Q102H-trapping slot trains nothing.

- **Taken transfer:** allocates or refreshes its entry (new = weakly taken 2,
  refresh increments; target and return kind rewritten).
- **Not-taken branch:** decrements its own entry; aliases are not evicted.
- **Non-transfer matching an entry:** invalidates it.
- **RAS:** a call (`jal`/`jalr` with `rd = ra`) pushes `pc + 4`; the canonical
  return pops; circular (a full push overwrites the oldest); a Q102H trap empties it.

The BTB is never cleared by `sfence.vma`, satp or `fence.i`: tags and targets are
virtual and the checks make reuse safe. Timing at 25 MHz: the fetch lookup reads
registered `pc_Q100H` (64:1 select, 14-bit compare in parallel with the I-TLB and
buffer compare) and adds one `next_pc` input after fetch-advance priority; decode
reads Q101H registers, one adder and the RAS top; the Q102H check is a 30-bit
equality parallel to the branch condition; training uses registers only.

### Cache geometry

Each side has its own set-index and way-index widths. `n2l_soc` takes
`ICACHE_SET_ADRS_WIDTH`, `ICACHE_WAY_WIDTH`, `DCACHE_SET_ADRS_WIDTH` and
`DCACHE_WAY_WIDTH` and passes them through `n2l_icache`/`n2l_dcache` to
`n2l_cache_top`, `n2l_cache_pipe_wrap` and `n2l_cache_pipe` as `SET_ADRS_WIDTH`
and `WAY_WIDTH`. Defaults are in the [package](../../../../src/nand2linux/rtl/ls/n2l_cache_pkg.sv).

| Geometry | Sets x ways | Size | Tag / set / offset | Tag RAM | Data RAM |
| --- | --- | --- | --- | --- | --- |
| DE2-115 I-cache (D2) | 512 x 8 | 64 KiB | `[31:13]` / `[12:4]` / `[3:0]` | 512x159 (tags + 7 PLRU bits; valid in 4096 flops) | 4096x128 |
| DE2-115 D-cache | 256 x 4 | 16 KiB | `[31:12]` / `[11:4]` / `[3:0]` | 256x92 | 1024x128 |
| Eviction-pressure profile (DV only) | 64 x 4 | 4 KiB | `[31:10]` / `[9:4]` / `[3:0]` | 64x100 | 256x128 |

The way comes from tag match or replacement, never an address bit. Elaboration
rules: a D way (sets x 16 bytes) must not exceed one 4 KiB page, so virtual and
physical addresses select the same set and VIPT needs no alias handling
([data-side VIPT](#data-side-vipt-and-late-faults)); D growth beyond 16 KiB adds
ways. The I-cache is physically indexed and tagged (the fetch buffer holds
physical lines too), so an I way may span pages. Both sides need at least two
sets and two ways. Line size, write-back/write-allocate and every
hit/miss/fill/evict edge are identical in every geometry.

| Rule | D-cache | I-cache |
| --- | --- | --- |
| Replacement (after first invalid way) | MRU bit flip: an access sets its bit; when all would be set only the accessed way stays; victim = first clear bit | Tree-PLRU, ways-1 bits in heap order (node n has children 2n+1, 2n+2; leaves are ways); clear bit goes left; a hit or fill points every node on its path away; the victim walk is elaborated by depth from constant tree slices |
| Reset | Tag sweep, one set per cycle (256 in product), write-port priority, admission suppressed until complete; the warm-reset release bound covers it | Valid flops clear in one cycle; tag RAM never swept (stale tags/PLRU bits are harmless) |
| `fence.i` | Nothing invalidated: the clean writes back and keeps lines valid | Valid flops clear in one cycle |

Data storage is not reset. Backend selection stays in the source registry/QSF;
Intel read enable reaches primitive `rden_b`. A 128-bit logical port claims no
single physical M9K or power/area result.

### Pipeline and selected-array edges

E is the rising edge accepting a ready Q103 request; values are after the edge.

| Edge | Cache | CPU owner and result |
| --- | --- | --- |
| E-1 | Request enters Q103 | Execute result/control enters MA1 |
| E | Tag RAM reads the set; Q2 compares tags, selects the line | Control/payload enters Q104; a load cannot forward |
| E+1 | Selected data RAM reads once; Q3 response available | Control/payload enters Q105; load result forwards without another register |
| E+2 | A back-to-back next owner reads its data (tag read was E+1) | Q105 RF write/retire/instret sampled once if not held |

A ready hit uses exactly two read edges; admission wait and miss service are
separate. A buffer hit at Q100 is captured with PC, instruction and ranked
faults into Q101 on one edge; Decode holds the record during stall and a
redirect discards Decode and the incoming fetch. The fetch walker starts only
when buffered Decode and older data owners cannot conflict. Forwarding priority:
Q103 nonload, Q104 nonload, Q105 final result. A dependent Execute instruction
replays while its producer load is in Q103 or Q104; a held Q105 load blocks
Execute. Counter-file CSR accesses wait for Q103-Q105 to drain; counter writes
and instret use actual retirement. Holds suppress Execute side effects,
redirects and retirement. Branch resolution kills younger instructions before
any memory request is admitted; a load/store fault is decided in Q103 and kills
them by replay ([data-side VIPT](#data-side-vipt-and-late-faults)).

#### Back-to-back admission

Ordinary admission reserves the promised Q103 owner and its Q104/Q105 payload;
an ordinary access has no physical address at admission, so admission assumes
RAM; an admitted access not issued in Q103 (MMIO, or replayed) releases its
promise. Loads and stores are admitted one per cycle (II1) while the previous
one is still in Q103; at most one unresolved access is older than the admitted
one. A Q104 owner blocks admission unless its tag result is a valid, unmerged,
nonprobe CORE hit, or an unmerged store miss that cannot trip the store quota
(at most two pending store lines and no fill waiting for its slot). A Q103 owner
blocks only while a ready TQ fill waits for its lookup slot. Nothing is admitted
while a replay is pending. All terms are registered.

A core hold starts in Q3 (a load miss, or a store tripping the quota). The only
younger ordinary lookup then in flight is in Q2; every Q2 core lookup whose owner
does not advance is cancelled at its sinks (no tag write, TQ admission or merge,
data read; invalid Q3). Its request, kept in a one-entry replay slot from issue,
reissues with first priority once it reaches Q105, which holds until the reissue
answers. Core lookups issue only on advancing edges, so every answer meets its
own Q105. The selected-data output is replaced one edge after a hit; if Q105 is
held on the answer edge, the word (hit or merge-buffer load) is captured in a
retained-word register read until Q105 advances. Q103-Q105 freeze only on this
cache's hold or an acknowledged debug halt; other stalls act at Q102. The CPU
acknowledges a halt only with no memory instruction in Q102-Q105. `n2l_dcache`
assertions check issue/answer alignment, capture, cancel target and the halt case.

At Q105 an unresolved load holds, an ordinary store miss retires if its quota
allows, and a fully covered merge-buffer load completes. Ready hits issue every
cycle (A's data read is B's tag read and C's admission). A younger lookup to a
line with a fill in flight merges into that entry without a new fill. There is
no global pending-fill barrier. PTE/atomic lookup and bypass paths use full
ordinary-owner occupancy and are never admitted back to back. Busy, halt/reset
drain and probe/host/warm-up exclusion include all Q103-Q105 owners and a
pending replay. A request promised in Q102 issues from advancing Q103 without
rechecking Q102 ready.

MMIO keeps its one-shot Q103 access. Behind an unresolved older RAM access
(`older_unresolved_Q104H`: a Q104 RAM owner neither a proved hit nor a
quota-safe store), `n2l_bus` raises no device request or response
(`device_wait_Q103H` gates only device decodes) and the CPU replays it with a
no-fault retry hint; it issues once after the older access resolves. The bus
captures its one-edge Q104 response into Q105; cache RAM data enters Q105
directly; both hold with the pipeline. Atomics and each PTE read insert a
response WAIT; the walker registers each PTE before decoding; an interrupted
walk ignores its obsolete response. Halt/reset drain includes both memory
stages, WB105 and all cache/TQ/posted-write owners.

The MC keeps independent captured line channels, the posted write buffer,
forwarding/ordering and initialization arbitration. It registers each read
line and owner when SDRAM responds or a matching complete queued write line is
selected, and presents the cache `late` response the next cycle (one added
cycle; bounds the SDRAM/forwarding path into the CPU). Complete-buffer
forwarding keeps the pending write and emits no read; the snapshot uses bytes
registered before its capture edge, and a post accepted on that edge cannot
change it. A presented SDRAM read stays owned until completion. Forwarding
waits behind an in-flight device operation but may pass a held unaccepted
write. Drain stays low until the registered response is delivered. The
production profile is 100 MHz: refresh interval 640, deadline 781, power-up
20000 cycles (200 us), CL+1 capture.

### SDRAM device clock and read capture

The DE2-115 selects the 100 MHz `FAST_IO` profile. The 25 MHz direct-pin profile
(CL-1 capture, half-period device edge) remains explicit verification coverage
only. The halfword model backdoor/image identity, x32 geometry and all
software-visible rates are unchanged.

PLL: c0 CPU/MC 25 MHz, c1 controller 100 MHz/0, c2 device 100 MHz/-3000 ps,
c3 pixel 25 MHz/0, c4 DAC 25 MHz/20000 ps (`n2l_pll_facts.py` derives these).
CPU and memory clocks are one synchronous group; pixel/DAC are separate. The
board forwards c2 to `DRAM_CLK` (the controller's legacy `~clk` is unused). A
whole-period/in-phase device shift registers a command one period late and is
invalid. Simulation fixtures generate related clocks and never load vendor PLL
models.

Commands, address, bank, masks, DQ output and OE are decoded from **next
state** into output IO registers (no added cycle); DQ has a separate input IO
register, and the captured word moves to the line register on the next memory
edge. For READ launch C0 the device accepts at C0+7 ns; CL2 beat 0 launches at
C0+17 ns; capture is at C0+30 ns (CL+1), then +40/+50/+60 ns, with line
transfers at +40/+50/+60/+70 ns; `response_valid` follows the last transfer.

| Budget | Value |
| --- | --- |
| ISSI -7 datasheet | tAC2 max 5.4 ns, tOH2 min 2.7 ns |
| SDC external input | max 7.0 ns (6.0 + 1.0), min 1.7 ns (2.7 - 1.0); output max 2.5, min -1.8 ns |
| Input multicycle | Setup only, selecting the 13 ns launch-to-capture relationship on DQ input registers. **No input hold multicycle**: the next beat launches 3 ns before capture. |
| Pad-to-D bound | [1.4, 4.0] ns, qualified against all 384 rising/falling input transitions of fitted `09de996` (actual [1.453, 3.594] ns; FF-inclusive TimeQuest [1.565, 3.834] ns). The former [2, 5] ns assumption missed the fast-corner minimum; max 5 ns would fail setup. |
| Terminal and clock terms | Setup terminal arc <= 0.250 ns, hold terminal arc >= 0.110 ns; signed clock/uncertainty correction >= -1.010 ns (setup), >= +0.190 ns (hold). Separate from external and pad terms; the hold arc reduces required D hold. |
| Margins | Setup 13-7-4-0.250-1.010 = 0.740 ns; hold 1.7+1.4+0.110-3+0.190 = 0.400 ns; actual unrelaxed DQ hold minimum +0.457 ns |

Future fits must requalify these bounds; RTL, PLL, QSF and SDC equal fitted
`09de996`. The [window oracle](DV.md#100-mhz-controller-and-io-verification)
checks them.

### 100 MHz controller-side crossing

**Interface need.** [AGENTS.md](../../../../AGENTS.md#non-negotiable-technical-choices)
allows a non-25 MHz clock only for an interface need. The IS42S16320D's
latencies are fixed in nanoseconds and a line is a fixed number of beats; in the
x16 25 MHz study base, MC queueing and SDRAM service dominated memory-bound CPI
(0.542 of 2.445, 69-73% of fetch/D-miss stall cycles in SDRAM service;
[study 312](../perf/studies/312.md)). Only the device interface and its
sequencer run faster; the CPU and caches stay at 25 MHz.

| Domain | Clock | Contents |
| --- | --- | --- |
| `clk_cpu` | 25 MHz | CPU, MMU/TLB, caches/TQs, `n2l_bus`, CLINT, PLIC, UART, PS/2, VGA registers, boot ROM, warm-reset supervisor, boot-DMA engine, `n2l_mem_ctrl` (queues, write buffer, arbitration, late registers), boot owner mux |
| `clk_mem` | 100 MHz, 4x `clk_cpu`, rising edges aligned | `n2l_sdram_ctrl`, SDRAM PHY IO registers, fast side of `n2l_sdram_crossing` |
| `sdram_clk` (`DRAM_CLK`) | 100 MHz, nominal -3 ns | The two IS42S16320D parts |
| Pixel, DAC | 25 MHz | Asynchronous to both |

Moving the MC into the fast domain ([#362](https://github.com/amichai-bd/nand2anything/issues/362))
was closed unplanned ([study 362](../perf/studies/362.md)); the MC stays in
`clk_cpu`. `n2l_sdram_crossing` sits after the boot owner mux and before the
command engine and handles one registered line operation at a time:

- CPU acceptance captures valid, a sequence bit, write, 26-bit address, 128-bit
  data and 16-bit mask in `request_q`, stable until completion; the sequence bit
  stops a held valid being taken twice.
- The fast take uses only registered `mem_last` at an aligned edge when the
  controller is ready; refresh may delay it without losing the request.
- A read completes on the engine response, a write at its ready/idle boundary.
  Fast events and read data accumulate until an aligned edge loads
  `xdom_hold_view`, consumed at the next CPU edge. A second completion,
  response or reinit pulse before delivery is an error.
- Credits describe the one-entry mailbox conservatively; slow pending suppresses
  stale free credit until the completion view arrives, and a new request may
  replace the completed one at that CPU edge. `idle` includes the mailbox, so
  boot DMA cannot release before its operation drains.

**Crossing rules.** Synchronous 4:1: no synchronizers, async FIFOs, clock gating
or fabric clocks; no clock used as data.

1. `mem_last` (high in the last fast cycle of each slow period) is a register
   predicted one fast cycle ahead from a `clk_cpu` toggle, its `clk_mem` copy and
   a two-bit counter, with fan-out duplication. Reset counter/last are zero:
   after synchronized release the first three fast edges install phases 1/2/3
   and the first CPU edge consumes phase 3.
2. Slow-to-fast request valids act only with `mem_last`; payloads come from
   registered `clk_cpu` sources (multicycle exception for `request_q` only).
3. Fast-to-slow responses and credit/level views load only at the aligned edge
   (multicycle exception for `xdom_hold_view` only). Every other memory-to-CPU
   path keeps single-cycle 10 ns timing, so a violation fails timing.
4. Next-edge controls (phase toggle/counter, reset release, registered warm
   `quiesce` and `commit_pending`) keep 10 ns checks with no multicycle.

**Reset and warm handshake.** Cold assertion is asynchronous in the fast
engine, pins, mailbox and phase state; the board CPU reset synchronizer releases
at a CPU edge and the related fast release/recovery paths keep 10 ns checks
(fast DV compositions instantiate this boundary). SDRAM power-up,
initialization, refresh and warm REINIT run in `clk_mem`. Warm quiesce/pending
are next-phase decoded CPU registers (no added supervisor cycle). Reset commit
is consumed only at `mem_last`. Effective fast pending intent is
`commit_pending || reset_commit`, so optional refresh stays deferred while the
commit pulse awaits consumption (otherwise dropping pending at age >= 640 could
start REFRESH in the three intervening fast cycles); mandatory refresh is never
waived. With `R = 781-(7+2) = 772`, the registered offer requires
`age+2+2*4<R`. The crossing checks permission sampled from the old hold view and
pending at the slow decision edge; the engine separately checks parked state,
age and no REFRESH on consumption. REINIT completion is held until CPU delivery;
warm reset never lowers CKE or resets the PLL/engine. Warm bounds are derived in
CPU cycles ([reset MAS](../reset/MAS.md#bounds)).

Nominal no-refresh read, MC acceptance at time 0:

| Event | Time |
| --- | --- |
| Registered mailbox request accepted | CPU edge 0 |
| Controller take / ACT launch | 40 ns |
| READ launch / device acceptance | 60 / 67 ns |
| DQ input captures | 90, 100, 110, 120 ns |
| Line transfers / response level | 100, 110, 120, 130 ns / after 130 ns |
| Fast crossing samples response | 140 ns |
| Aligned hold-view load | 160 ns |
| MC consumes view, registers late response | CPU edge 200 ns |
| Cache TQ samples late response | CPU edge 240 ns |

Six CPU cycles from MC acceptance to TQ sampling; refresh and backpressure add
bounded delay.

**Timing closure.**

| Path class | Budget |
| --- | --- |
| `clk_mem` register to register, sequencer next-state into IO registers, IO input to line register | 10 ns |
| `request_q` into `clk_mem` | 40 ns multicycle (`mem_last`-qualified) |
| Phase toggle/counter, reset release, `quiesce`, `commit_pending` | 10 ns (recovery for reset release) |
| `xdom_hold_view` to `clk_cpu` | 40 ns multicycle |
| `DRAM_*` outputs | Device edge 7 ns after launch; -max 2.5 / -min -1.8 ns |
| `DRAM_DQ` to input register | 13 ns setup; -max 7.0 / -min 1.7 ns |

```text
create_clock -name clk_50 -period 20.000 [get_ports {CLOCK_50}]
derive_pll_clocks
derive_clock_uncertainty
create_generated_clock -name sdram_clk -source [get_pins {*pll1|clk[2]}] [get_ports {DRAM_CLK}]
set_output_delay -clock sdram_clk -max 2.5  [DRAM outputs]
set_output_delay -clock sdram_clk -min -1.8 [DRAM outputs]
set_input_delay  -clock sdram_clk -max 7.0  [get_ports {DRAM_DQ[*]}]
set_input_delay  -clock sdram_clk -min 1.7  [get_ports {DRAM_DQ[*]}]
set captures [get_registers {*u_n2l_sdram_ctrl*g_fast_io*dq_input_q*}]
set_multicycle_path -setup -end 2 -from [get_clocks sdram_clk] -to $captures
set qualified [get_registers {*u_crossing*request_q*}]
set_multicycle_path -setup -end 4 -from $qualified -to [get_clocks clk_mem]
set_multicycle_path -hold  -end 3 -from $qualified -to [get_clocks clk_mem]
set_multicycle_path -setup -start 4 -from [get_registers {*xdom_hold_view*}] -to [get_clocks clk_cpu]
set_multicycle_path -hold  -start 3 -from [get_registers {*xdom_hold_view*}] -to [get_clocks clk_cpu]
```

`clk_cpu`, `clk_mem` and `sdram_clk` form one synchronous group; pixel and DAC
stay asynchronous. Release criteria at all three corners: zero negative setup
and hold slack for the three clocks, zero negative clock-transfer slack, no new
unconstrained paths. The x32 bus and DQM lanes follow the
[command sequencer](#sdram-command-sequencer); the closed-row policy makes the
address mapping timing-neutral. The IO scheme is project-neutral and is the
candidate for a `src/common/` SDRAM PHY once n2d
([#77](https://github.com/amichai-bd/nand2anything/issues/77)) consumes it.

**Standalone study compile.** `n2l_study312_top` (branch
`312-study-sdram-mc-clock`, `src/nand2linux/fpga/study312/`) placed the MC and
controller in `clk_mem` with every DRAM pin at its board location and ran
synthesis, fit and STA only (Quartus 25.1 Std, seed 1, `AGGRESSIVE PERFORMANCE`;
c2 achieved -3000 ps, 250 ps steps). As-is the MC closed at 67.8 MHz; five
local MC pipelining changes, IO registers and aligned views reached the final
v9 result (5,686 LEs, 3,426 registers, 0 M9K, about 2 minutes; identical with
and without physical-synthesis assignments). v8 had wrongly relaxed DQ hold and
all slow-to-fast controls; only v9 is the feasibility result.

| Step (worst setup slack, ns, Slow 85 C) | `clk_mem` (Fmax) | SDRAM IO | `clk_cpu` | LEs |
| --- | --- | --- | --- | --- |
| v1: as-is MC/controller, command/address IO registers, unregistered fast-to-slow | -4.751 (67.8 MHz) | -2.677 | -1.534 | 4,811 |
| v2: + registered queue removal; DQ out/OE/in IO registers; aligned views | -1.680 (85.6 MHz) | note | +37.4 | 5,433 |
| v3: + registered arbitration | -0.722 (93.3 MHz) | note | +37.0 | 5,706 |
| v4: + registered candidate | -0.696 (93.5 MHz) | note | +37.3 | 5,485 |
| v5: + registered forwarding | -0.033 (99.7 MHz) | note | +38.0 | 5,589 |
| v6: + registered `mem_last` | +0.319 (103.3 MHz) | note | +37.7 | 5,594 |
| v8: all DE2-115 pins placed, before SDC corrections | +0.405 (104.2 MHz) | +1.562 | +37.8 | 5,595 |
| **v9: corrected DQ hold, scoped request multicycles** | **+0.097 (100.98 MHz)** | **+1.575** | **+36.963** | **5,686** |

Note: until v8 `DRAM_DQ[31:16]` had no location; one fitter-placed upper DQ pin
per fit missed by about 0.33 ns while every board-assigned pin passed at
+1.56 ns or better. Registered arbitration cost -0.1% Fast IPC
(`D100_io_p1`); a second MC stage would cost 1.7 points (`D100_io_p2`).

| v9 worst slack (ns) | Slow 85 C setup / hold | Slow 0 C | Fast 0 C |
| --- | --- | --- | --- |
| `clk_mem` (setup includes DQ input) | +0.097 / +0.383 | +0.866 / +0.336 | +2.894 / +0.173 |
| SDRAM outputs | +1.575 / +3.065 | +1.941 / +2.796 | +2.853 / +2.159 |
| DQ read capture | +1.202 / +2.052 | +1.719 / +1.633 | +2.894 / +0.445 |
| `clk_cpu` to `clk_mem` | +1.240 / +0.613 | +1.971 / +0.579 | +5.490 / +0.242 |
| `clk_mem` views to `clk_cpu` | +36.963 / +0.446 | +37.187 / +0.411 | +38.334 / +0.165 |

The PS/2 window's bus adapter, Q102H legality gate and wiring are in the
[input HAS](../input/HAS.md#architecture); `n2l_soc.SOC_CLK_HZ` (25 000 000) is its timeout
domain.

**Memory map.** RAM spans `0x80000000..0x83ffffff`; the boot ROM overlays the
first 4 KiB for reads. `n2l_boot_rom` composes common `n2a_rom` (256 rows x
`CACHE_LINE_W`) and keeps data > fill > fetch arbitration and a two-edge
response. The image is `BOOT_ROM_HEX_NAME`, forwarded from `n2l_de2_115` through
`n2l_soc` (default `n2l_boot_rom.hex`); the SoC fixes `PLUSARG_INIT=0` (only the
standalone ROM fixture exercises `+BOOT_ROM_HEX=<file>`), and the board build
assigns the staged `.mif` ([Quartus contract](../../../tools/n2l-quartus/SPEC.md#explicit-rom-staging)).
Loader BSS/stack use `n2l_data` `0x80100000..0x8010ffff`. OpenSBI `0x80200000`,
Linux `0x80400000` and DTB `0x83ff0000` occupy the 2 MiB, 32 MiB and 64 KiB
[memory-map](../../../../src/nand2linux/cfg/memory_map.yaml) `firmware`,
`kernel` and `dtb` regions, mirrored in `n2l_pkg`. CLINT, PLIC and UART keep the
reference map. DTS timebase is 12,500,000 and ns16550 clock-frequency
200,000,000; `CLK_SCALE` (2 on the DE2-115, 1 in 12.5 MHz simulation) is both the
16550 prescale (`UART16550_DIVISOR_PRESCALE`) and the CLINT `mtime` divide
(`CLINT_MTIME_DIVIDE`) ([DE2-115 board](../fpga/DE2-115.md)).

### SDRAM command sequencer

`n2l_sdram_ctrl` executes one 16-byte line operation at a time on the x32 bus of
the two IS42S16320D parts with a closed row: every operation activates and ends
with PRECHARGE ALL, so all banks are closed whenever the engine is idle,
refreshing, parked or reinitializing. `n2l_sdram_pkg` owns the profile (CL2, BL4,
tRCD/tRP/tWR/tMRD 2, tRC 7, power-up 20000, refresh 640/781, early margin 128 at
100 MHz; the legacy 25 MHz profile is DV-only) and geometry: bank `[25:24]`, row
`[23:12]` (A12 held zero, so the second 64 MiB is unexposed), column `[11:2]`,
byte lane `[1:0]`. Beat b carries line bits `[32b +: 32]` and DQM bits
`[4b +: 4]` (one bit masks one byte on writes); all lanes are masked before
initialization and unmasked on reads. Mode is CL2/sequential/BL4 (`13'h022`).
The DV model keeps halfword storage behind each beat. Fast output registers use
next-state decode; the slow mailbox supplies payloads only at aligned takes.

| Phase | Command and action | Next |
| --- | --- | --- |
| IDLE | none; capture point | refresh due: REFRESH; `mem_quiesce`: SAFE_HOLD; request: ACTIVATE; age >= `REFRESH_INTERVAL - SDRAM_REFRESH_EARLY_MARGIN`: REFRESH |
| ACTIVATE | ACT of the row | WAIT, then READ or WRITE exactly tRCD after ACT |
| READ | READ at count 0; PRECHARGE ALL at count BL; beats captured at `READ_CAPTURE .. READ_CAPTURE + BL - 1` | COMPLETE |
| COMPLETE | `response_valid` with the line; capture point | request: ACTIVATE; else IDLE |
| WRITE | WRITE with beat 0, beats 1..3 with their DQM | RECOVERY |
| RECOVERY | none | PRECHARGE exactly tWR after the last beat |
| PRECHARGE | PRECHARGE ALL; capture point | WAIT, then ACTIVATE or IDLE tRP later |

The read precharge at READ + BL is the earliest that does not truncate a CL2
burst, so the response does not wait for tRP; the next ACTIVATE meets tRP
whenever `READ_CAPTURE + 1 >= tRP`. The controller asserts that, plus tRCD, tRP,
tWR >= 2 and `READ_CAPTURE >= 1`. `request_ready` is high only at the three
capture points and only while refresh age is below `REFRESH_INTERVAL`; at each,
the previous operation is complete, so a consumer completes a read on
`response_valid` and a write when ready or `idle` returns. `idle` (the IDLE
phase) is what the boot-DMA owner waits for.

Legacy 25 MHz direct-pin profile (cycle 0 = capture, `READ_CAPTURE` = CL-1): a
read gives ACT 1, READ 3, PRECHARGE 7, beats 4..7, response 8 (MC late register
at 9), next ACT 9: 8 cycles per line; a write gives ACT 1, WRITE 3, beats 3..6,
PRECHARGE 8, next ACT 10: 9 cycles. Mixed traffic needs no turnaround.

Refresh is mandatory at age `REFRESH_INTERVAL`: no capture point, and IDLE issues
REFRESH (then tRC) first. A capture is accepted at age `REFRESH_INTERVAL - 1` at
the latest and the longest operation returns 10 cycles later, so REFRESH issues
by `REFRESH_INTERVAL + 11` (171 legacy, 651 fast), inside the asserted 195/781
deadline. An idle engine also refreshes from `REFRESH_INTERVAL - EARLY_MARGIN`
(128 legacy, 512 fast).

### Data-cache transaction queue

`n2l_dcache_tq` (eight `n2l_dcache_tq_entry`) admits each core lookup in Q2 from
the pipe's registered lookup, never the live Q1 request: it joins the entry
already serving its line (read or write merge; one fill per line; write bytes
into the merge buffer; a read's context replaces the entry's) or allocates the
first free entry. Entry and merge flag travel to the Q3 response and far
request; a merged lookup requests no fill and its array response does not
release the entry. Every merge/allocation term starts at a flop, ending the Q1
address/data path at the Q2 registers and tag-RAM address. The I-side queue
admits in Q1 and ties off the Q2 port.

**Early forwarding.** For an ordinary load joining an entry, Q2 compares the
nonempty requested mask with the entry's modified-byte mask; if all bytes are
present it snapshots the buffered data and identity into Q3, keeps the pending
fill and store bytes, and clears the read indication so installation cannot
answer twice. A younger store cannot change the snapshot. Only the requested
word bytes are valid. A partially covered load keeps its read context until the
fill. Probes and other requesters do not forward. The bus supplies
`ram_read_byte_en_Q103H` (four bits positioned in the word, qualified by the
validated load; PTE accesses use a full word) to `read_byte_en_Q103H` and owns
byte selection/sign extension at Q105. The D-cache treats a matching merged Q3
response as load completion even on an array miss; if Q105 cannot advance, the
adapter retains the word until `ready_Q103H`. Reset clears early and retained
response valids.

**Admission.** One request per cycle against registered state that includes the
previous request, so back-to-back same-line requests merge. A fill lookup takes
the pipe only with no core request in Q1, and waits one cycle when the Q2 lookup
merges into that fill's entry (a fill landing in the merge cycle fills only
unmodified bytes). Ready, `tq_free_count` and idle count the Q2 lookup as
allocating, so a Q1-accepted request always finds an entry; thresholds remain
two free entries for the core and three for warm-up/host probes. Assertions:
a Q2 lookup always finds an entry, a fill never issues past a merge into its own
entry, and the early answer names the entry joined/allocated.

A selected D fill keeps its entry through the Q3 array write and dirty-victim
handoff; only that completion releases it. I-cache storage stays four entries;
shared lookup IDs are three bits (I indices two bits; returned I IDs < 4
asserted). The D adapter queues up to five line addresses behind its active
channel owner (pass-through when empty, FIFO order on simultaneous enqueue/
dequeue). A fill is selected only with writeback credit and no earlier install
in flight; after three competing core lookups with a fill eligible the TQ
withdraws ready; a same-entry Q2 merge may delay selection one more cycle.

### Data-side VIPT and late faults

An ordinary load or store translates in Q103: the D-TLB answers registered
`alu_out_Q103H` (`n2l_mmu` `vaddr_Q103H` on the single lookup port, which an
atomic's `LOOKUP` cycle borrows while Q103 is a bubble). The physical address is
`{PPN, VA[11:0]}`, so the D set (`[11:4]`) matches and the cache admitted the
access in Q102 without it. `n2l_ma` decides the late verdict in Q103 from
registered inputs:

| Verdict | Condition | Effect |
| --- | --- | --- |
| issue | Bare/M, or D-TLB hit with permission, no platform fault | `dmem_paddr_Q103H` issued |
| miss | translated, no D-TLB match | replay; re-execution walks first |
| page fault | match denied by `sv32_leaf_permitted` (R/W/U/A/D, SUM/MXR, privilege) | replay; trap 13/15, `tval` = VA |
| access fault | platform check of the physical address fails | replay; trap 5/7, `tval` = VA |
| carried | slot carries a Q102 data-dependent exception | replay; trap with that cause/value |

Misaligned load/store (4/6) and misaligned taken jump/branch targets (0) are
carried to Q103 in `exc_Q103H`. The bus check port is muxed to
`dmem_paddr_Q103H` while a load/store is in Q103; the walker has its own port.

**Replay.** A replayed slot issues nothing (no request, MMIO effect or
reservation change; `ma_replay_issues_nothing`) and leaves Q103 as a bubble.
`n2l_ctrl` registers `replay_Q104H` and a record (`hint`: PC, miss flag, write
flag, cause, value); next cycle `replay_Q104H` kills Q102, Q103 and any
multiply/divide and refetches the PC. The record serves the first valid Q102 slot
after refetch (`hint_slot_Q102H`, asserted to match the PC). A fault traps in
Q102 with the recorded cause and `mtval` (+5 cycles over a Q102 trap). A miss
starts a data walk from the record (`replay_walk_req`/`replay_walk_vaddr`)
during refetch; Q102 slots wait while it runs (`walk_hold_Q102H`); success fills
the D-TLB and clears the record (about two cycles more than a Q102 walk); a
faulting walk turns the record into that fault.

**Guard.** A Q103 load/store or carried exception is unverified until it
leaves Q103. Meanwhile the Q102 slot replay-stalls if it would take an
irrevocable effect: any CSR access, `mret`/`sret`/`wfi`, `fence.i`,
`sfence.vma`, `ecall`/`ebreak`, or an illegal/fetch-faulted word (all decode
flops); no interrupt is taken. Ordinary instructions proceed and are undone by
any replay. Cost: one cycle for such an instruction right behind a load/store
(`n2l_ctrl_no_irrevocable_behind_unverified`).

**Atomics.** lr/sc/AMO translate in Q102 from a registered operand address: in
`LOOKUP` the identity (Bare/M) or the D-TLB entry answers (a miss walks); answer
and platform check are registered (`RESULT`) before the sequence; a fault traps
in Q102. The capture cycle never answers, so the check runs when Q103 holds the
bubble behind the atomic (`cpu_xs_answer_owns_check_port`) and never depends on
forwarded operands. Cost: two cycles under Bare/M, one under Sv32 hit.

Measured costs (`n2l_vipt_ipc`): hits, multiply behind a load, MMIO stores and
translated hits unchanged; CSR read behind a load/store +1; atomic +2 (Bare/M)
or +1 (Sv32); D-TLB miss about +4 (+2 from registered PTE decode); misaligned or
faulting load +5. MMIO behind an unresolved RAM access retries and behind a miss
issues after the refill.

### Page-table walker

`n2l_mmu` walks Sv32 for fetch, a held lr/sc/AMO or a replayed miss, one walk at
a time, with PTE loads on the Q103 request slot:

| State | Cycle | Action |
| --- | --- | --- |
| `PTE1_READ` | Q102 | check root PTE address, issue load (or access fault) |
| `PTE1_WAIT` | Q104 | response alignment |
| `PTE1_CHECK` | Q105 | register the word (a PTE the cache missed drops the walk) |
| `PTE1_EVAL` | | decode: leaf or fault ends; pointer checks and issues the level-0 load |
| `PTE0_WAIT`, `PTE0_CHECK`, `PTE0_EVAL` | | same for level 0; `PTE0_EVAL` always ends |

No returned PTE reaches the next request, TLB fill or outcome combinationally.
PTE addresses are checked on `n2l_bus` `pte_addr_Q102H`/`pte_access_fault_Q102H`
(outside mapped windows or in the PS/2 window faults) from registered state only.
A cache that cannot admit the lookup (`dmem_ready`) or a
[TLB invalidation](#tlb-invalidation) drops the walk. Each PTE load costs one
cycle more than a combinational decode: two per 4 KiB walk, one per megapage.

### TLB invalidation

I-TLB and D-TLB (`n2l_tlb`) invalidate selectively per the privileged spec
"Supervisor Memory-Management Fence Instruction" for Sv32 with **ASIDLEN = 0**:
`satp.ASID` reads zero (as on the pinned Spike), and Linux writes `satp` then
`sfence.vma x0, rs2` (rs2 = 0), keeping global kernel entries. Each TLB has 16
fully associative entries (`n2l_pkg::TLB_ENTRIES`); a fill replaces an
overlapping entry, else the lowest invalid, else the round-robin victim. Entries
hold VPN, megapage bit and leaf PTE bits including G (a global pointer above a
non-global leaf leaves the entry non-global). `n2l_ctrl` raises
`t_mmu_ctrl.inval_Q102H` with the `sfence.vma` or `satp` write in Q102; the form
comes from register indices only: `inval_by_addr_Q102H` for `rs1` != `x0`,
`inval_nonglobal_Q102H` for `rs2` != `x0` or a `satp` write. The `rs2` value is
ignored; `rs1` uses normal forwarding and load-use replay.

| Operation | Entries dropped |
| --- | --- |
| reset | all |
| `sfence.vma x0, x0` | all, global included |
| `sfence.vma rs1, x0` | those covering `rs1`, global included |
| `sfence.vma x0, rs2` | all with G = 0 |
| `sfence.vma rs1, rs2` | G = 0 entries covering `rs1` |
| `satp` write | all with G = 0 |
| `satp` read | none |

An entry covers an address when `VPN[1]` matches and, unless a megapage,
`VPN[0]` matches. The `satp`-write rule is stricter than the architecture and
matches Spike, so lockstep never sees an n2l-only stale translation. A trapping
fence (TVM, U-mode) still invalidates, unobservably.

**Timing and ordering.** `n2l_mmu` registers the request at Q102 edge T
(`tlb_inval_Q103H`, `n2l_pkg::t_tlb_inval`; only valid resets; the page number
is `n2l_exe`'s CSR write data) and both TLBs apply it at T+1 from registered
compares. In cycle T+1 both TLBs answer miss: the refetched successor holds its
PC one cycle and hits at T+2 (one fetch bubble per fence or `satp` write). Every
form drops the walk in flight at T (decode bits only); no walk starts and no
fill lands in T or T+1 (`mmu_fill_in_inval_cycle`), so a pre-fence PTE never
installs. The fetch side's recorded fault clears at T. No second request follows
in T+1 (`mmu_inval_back_to_back`), and no older load/store is unverified in Q103
at T. No pipeline stage is added.

### Interrupt acceptance

```text
irq_take_Q102H = pending && valid_Q102 && !replay && !muldiv_wait
              && !data_walk_in_flight && !walk_hold && !pipe_hold
              && !q103_unverified && !wfi && !atomic
```

`pending` is `n2l_csr`'s `mip & mie`, mideleg routing and MIE/SIE summary from
CSR flops and a register sampling `irq_lines` every edge. `replay` covers
load-use, counter-file, guard and line-settle replay; `walk_hold` is a replayed
miss waiting for its walk; `q103_unverified` decodes a Q103 load/store or
carried exception. The decision never reads Q102 operands, forwarded data,
address, translation, faults, cache readiness or a decode of an in-flight bus
address, nor the live write-through CLINT/PLIC lines; otherwise it would end the
SoC's longest path (load data, forwarding, address, translation, bus fault, PLIC
next state, `mip`, `irq_take`, I-cache redirect).

- **Device effects stay exact.** A device access reaches `mip` one edge after
  the live lines. A CLINT/PLIC access in Q103 is unverified, so Q102 is neither
  interrupted nor allowed to read `mip`/`sip`; it proceeds once the access is
  in Q104. A UART, PS/2 or mailbox access reaches `mip` one edge later still, so
  Q102 replays while it is in Q104 (settle; a decode of the issued Q103 address
  registered into Q104). A store-raised interrupt lands on the first eligible
  Q102 instruction after older accesses verify and replay/hold conditions
  clear; back-to-back RAM accesses each extend the guard, so the first or second
  successor is not a universal bound. AMO or walker device accesses are not
  guarded (no software uses them) and can only delay an interrupt by a cycle.
- **No side effect is lost.** An interrupted slot has executed nothing; the
  redirect withdraws its cache admission and walk request. A data walk owns the
  Q103 slot and is never dropped by a redirect; no interrupt is taken until it
  ends or while a replayed miss waits for its walk. lr/sc/AMO and `wfi` keep
  their rules (the successor is interrupted; `xepc = wfi + 4`).
- **Priority.** The interrupt precedes every synchronous exception of the
  instruction, which re-executes after `xret`; a late fault is never overtaken.
- **CSR timing.** `mstatus`, `mie`, `mideleg`, `sie`, `sstatus`, `mip`/`sip`
  writes land at the Q102 edge; `wfi` waits on registered `mip & mie`.

Entry from an external line is one edge later than with live lines. This is a
first-eligible-cycle contract, not a constant latency: a slot waiting only for
cache admission is interrupted at once, an older refill still drains, and no
delay is added once all exclusions clear. The
[interrupt DV](DV.md#interrupt-acceptance) pins exact interrupted PCs. The
I-cache redirect still depends on Q102 traps (recorded replay fault, atomic
registered fault) through `csr_resp_Q102H.redirect`, and `pipe_hold` includes
the Q105 miss hold; neither depends on the Q102 address.

## UART pin transmitter

`n2l_uart_phy` serializes 8N1 at `max(bit_clks, 1)` clocks per bit, capturing
the divisor per frame. A queued frame starts at the end of the stop bit (one
byte per ten bit periods). `tx_ready` reports FIFO space before the accepting
edge; `tx_drained` is high only with FIFO and shifter empty (boot DMA withholds
link ownership, credits and release until then). The board consumer is the
paced `n2l_uart_mux` ([hostbridge HAS](../hostbridge/HAS.md)). The byte input
has no ready: the default FIFO holds 16 bytes plus the active frame; input is
accepted only if not full before the edge (dropped otherwise, even when that
edge loads the next frame); a byte arriving at stop completion with an empty FIFO
starts one clock later. Synchronous reset cancels active and queued bytes and
returns TX high.

`EXACT_2M_DIVISOR6` maps divisor 6 (bit_clks = divisor x prescale =
`EXACT_2M_QUARTERS` / 4) to `EXACT_2M_QUARTERS` quarter-clocks per bit: 50 on
the 25 MHz DE2-115 (12, 13, 12, 13; 12.5 clocks), 25 at 12.5 MHz (6, 6, 6, 7;
6.25). Divisor 25 stays integer 25 (50) clocks. TX bit k ends at
floor((k + 1) Q / 4); RX sample k sits at floor((2k + 1) Q / 8); the RX start
half-bit is Q / 8 (3 or 6) and the phase restarts at each start. The PHY keeps
fractional phase across frames (alternating floor/ceil 2.5 Q clocks: 62/63 at
12.5 MHz, 125 at 25 MHz). The 16550 scheduler and mux use the same character
periods (4-character, 10 Q-clock RX timeout) at divisor 6 in 8N1. A divider
change waits until TX/RX frames and queues drain. The 16550 IRQ line is
registered from the accepted next state, matching committed IIR/FIFO state after
each edge. Only the N2L1 loader changes rate at run time: it resets at 500 kbaud
and its ROM `B` command ACKs, drains and writes the divisor (`B6` = exact
2 Mbaud). The DMA image never changes rate.

## Reservation and host boundary

The atomic unit stores a valid bit and physical address bits 31:2. An accepted
LR at MODIFY replaces the word and sets valid (winning over an older store's
concurrent clear); otherwise a clear or any atomic MODIFY clears valid; reset
has highest priority. MA supplies clear for ordinary hart store issue,
trap/mret redirect or the CPU's external-reservation-clear input. The SoC
asserts that input only on an accepted held-loader SDRAM write; other CPU
consumers tie it low. Functional reset includes cold, warm and the separate
bench epoch. Debug halt and host
reads do not clear.

The bus excludes host RAM WRITE from its mapping: the registered error path
answers ERROR one cycle after admission; RAM write enable, lanes and data are
tied to zero; host RAM READ keeps the cache-adapter path; quiesce and other host
MMIO decodes are unchanged. The SoC asserts host RAM write enable is never
raised. This public host path has no write or reservation-snoop channel. The
common endpoint uses the separate [held-loader contract](HAS.md#uart), with
cache cleanup/invalidation and reservation clearing before hart resumption.

VGA uses one shared held bus-read latch. Host admission is blocked for a current
core VGA request (including stalled) and for a held core VGA response
(`!ready_Q103H`); an admitted VGA request returns the raw word next cycle; an
unadmitted request produces neither DONE nor ERROR; quiesce still accepts and
returns ERROR. The UART bridge holds its request until ready with a bounded wait.

## Canonical composition

The product has one SDRAM composition; `BOARD`, `MEM_BACKEND_SDRAM`,
`UART_CLKS_PER_BIT` and `RAM_UNWRITTEN_WORD` are not SoC parameters.
`CACHES_ENABLE` remains a static bypass parameter; there are no runtime
cache/backend plusargs. The console is the 16550 and board UART PHY; all host,
debug, image-fixture, retirement, clock, reset and display interfaces exist; the
unused `uart_tx` idles high; the host port has no SDRAM preload path. Host
request selection and packed SDRAM channel muxes select complete live operands,
including unknown payload bits; debug halt/reset and SDRAM reset keep
`|| 1'b0` (a wire would turn a four-state Z into Z instead of X). The backend
assertion checks direct request aliases with case equality.

## N2L1 boundary

The boot-DMA RTL lives in `n2l_boot_dma_*`; the [HAS](HAS.md#manifest-write-and-recovery-frames)
owns the wire protocol.

| Module | Contract |
| --- | --- |
| `n2l_boot_dma_pkg` | Frame CRC32: reflected IEEE (`0xEDB88320`), init `0xffffffff`, final complement. CRC128-N2P: `x^128+x^7+x^2+x+1`, init zero, non-reflected, no final xor, 16 result bytes LSB first. 4 KiB retry unit, 16-byte line. Accidental-error detection only. |
| `n2l_boot_dma_manifest_check` | Combinational: nonempty lengths within canonical windows, exact bases, pinned entry/DTB pointer. Holds nothing. |
| `n2l_boot_dma_write_check` | Combinational `W` header guard: role extent, nonzero matching generation, expected role/sequence/offset, zero reserved, 4 KiB alignment, full intermediate chunks, exact tail, 64 MiB end without wrap; SDRAM address only for a valid header. Grants no write authority alone. |
| `n2l_boot_dma_rx` | Two 4096-byte `n2a_sdp_ram` slots; a slot is consumed at the command byte and held until the writer completes it; free bits are the credits. A frame is visible only after header guard and CRC32. A bounded bad header/CRC frees its slot and holds one rejection until acknowledged (a second faults). Malformed length, excess credit, receive error or a one-second interbyte gap faults and suppresses visibility/credits. Checks the admission cursor's 17th bit so wire sequence 0 cannot alias 65536. |
| `n2l_boot_dma_writer` | Reads only a validated slot, assembles little-endian lines, drives the 26-bit address relative to `N2L_RAM_BASE_ADDR`, masks the short tail; each request held until ready, then busy then idle before the next. Commit record held until accepted, then the slot frees. Missing ready/idle, unexpected response, receiver fault or SDRAM loss faults; `partial_unknown` marks an admitted store before a fault (the epoch must be invalidated). |
| `n2l_boot_dma_epoch` | Latches one pinned manifest, allocates a nonzero generation, keeps separate 17-bit admission and commit cursors (two uncommitted chunks max). Link fault, wrong commit or premature manifest faults; even a rejected replacement revokes the old image. `all_committed` (all extents stored, slots drained) gates the scan, not release. |
| `n2l_boot_dma_dispatch` | Routes by opcode: `M` to the 86-byte decoder (version/CRC32 before fields; the opcode byte revokes the epoch), `W` to the receiver, `Q`/`V`/`R`/`G`/`C` to bounded parsers; unknown commands and faults stop admission until reset. Serializes `m`, `a`, `q`, `v`, `r`, `g` on one TX stream. |
| `n2l_boot_dma_status` | `Q` parser / `q` serializer: waits for writer, earlier replies, SDRAM, UART RX (`!rx_valid`) and both credits, snapshots the committed cursor once; TX stalls keep the byte stable; timeouts, UART errors, generation change or stray RX fault. |
| `n2l_boot_dma_replies` | `m`/`a` serializer with two ordered slots: reserves a credit at each `W` opcode, captures accept/reject, waits for commit, transmits in wire order, returns credit after TX drain; `m` grants two credits after its drain; reply priority over `q`. Stalls, unmatched commit/reject, duplicate in-flight sequences and excess `W` fault. |
| `n2l_boot_dma_verify` | `V` parser / 70-byte `v` serializer: waits for drains, pulses scan start, snapshots digests, match and wait/scan counters, acknowledges the scan after the last byte drains; finite timeouts; a failed scan or link fault suppresses the reply. |
| `n2l_boot_dma_scan` | Starts only with every chunk committed, drains complete and the controller idle and initialized (`image_complete` from the epoch). Latches lengths, expected CRCs and generation, reads backing SDRAM, feeds exactly the declared bytes; verified only if all three match in one scan with `image_complete` held. Missing/unexpected response, manifest change or concurrent write faults; a new slot, store, manifest change, reset or fault clears verification. |
| `n2l_boot_dma_release` | Accepts `G` for the unchanged verified generation, sends one `g`, waits for drain, accepts one `C`, counts at least 80 quiet cycles at 12.5 MHz (160 at 25 MHz) and checks receive shifter, TX drain, writer/reply queues and SDRAM owner before pulsing `verified_release`. Refresh may delay but not fault the handoff. Bad CRC, stale generation, missing token, unexpected RX or a changed epoch faults until cold reset. |
| `n2l_boot_dma_engine`, `n2l_boot_dma_board` | Shared product composition; the board wrapper fixes simulation selectors. `n2l_boot_dma_board_fixture` adds a test-only read leg; a writer request invalidates a prior digest before mux ready is evaluated. |
| `n2l_boot_uart_handoff` | Separate boot PHY (`EXACT_2M_DIVISOR6`) at exact 2 Mbaud in every state (bit_clks 6 at 12.5 MHz, 12 at 25 MHz). After `b` drains and four characters of quiet (10 x `EXACT_2M_QUARTERS` clocks) it grants the link (`high_rate`, state `FAST`), holding the engine in reset until then; a wrong-rate byte leaves sticky `FAILED`. The `BOOT_DMA_ENABLE=0` tie-off keeps 500 kbaud. After release it resets the boot PHY and keeps the boot record; the runtime PHY is held reset before release; the board UART output selects one PHY by `boot_cpu_run` (low only on cold reset or supervisor-safe warm re-arm). |

`src/nand2linux/tools/n2l_boot.py` renders the ROM linker and 128-bit rows from
the pinned map with no compiler/device action in its plan: ROM text at
`80000000`/4096, BSS from `80100000`, 4 KiB stack ending `80110000`. Link
assertions require reset entry, no initialized data and BSS below stack; packing
rejects empty, unaligned or oversized binaries and pads to 4096. The DTS input is
`sw/platform/nand2linux.dts` (both consoles).

**N2L1 commands.** P returns ACK plus `N2L1`. B receives a little-endian 16-bit
divisor, ACKs at the current rate, drains TX, then changes divisor. W receives
address/length/data/CRC (nonzero aligned length <= 65536). R returns ACK, bytes
and CRC (length <= 65536). Z zeroes an aligned range. G ACKs, drains and hands
off with fence/fence.i and hart/DTB arguments. Writes go through the D-cache.
There are no N2A1 V certificates, range enforcement or bounded firmware waits;
ordinary CRC/length/command errors return to dispatch.

**Observed RX overflow.** Every loader-owned LSR read (including TX and drain
polls) accumulates OE in a boot-epoch software latch and parks immediately: no
later RBR read, response byte, divisor change or dispatch; queued P does not
clear it and queued G never executes. The UART's new full-FIFO RX event is
set-dominant over a simultaneous core/host LSR-read acknowledgement (the read
returns pre-edge status; reset has priority), preserving Linux 8250
clear-on-read semantics. Overflow may truncate any response; no NAK2, integrity,
rollback or receive-time bound is promised, and stores or a jump admitted before
observation cannot be undone. A missing byte without observed OE may leave the
firmware waiting. The host treats missing/truncated/invalid replies as UNKNOWN.
This is a loader safety change requiring fresh ROM qualification; it is not a
security boundary, and N2A1 session evidence is not N2L1 evidence.

**Host obligations.** Before physical use a verified host validates artifact
hashes and address/length/overlap bounds, applies finite per-operation and
session deadlines with an external watchdog, checks CRC and reads back every
written or zeroed byte before an explicit G, and after any uncertainty never Gs,
retries, guesses a baud rate or resets automatically. These are host
requirements, not firmware guarantees.

## Display and software baseline

Reference VGA at `0x30000000`, size `0x4000`: control/color/status/geometry at
offsets 0/4/8/12, text at `+0x1000`, font at `+0x2000`, final page reserved.
Text is 80x30 visible byte cells; font 256x16 bytes, bit 0 leftmost. Raster
800x525 total, 640x480 visible at 25 MHz. The fixed IRGB byte selects foreground
`[7:4]` and background `[3:0]`; enable resets to 1 and color to `0x70`. Pixel
text/font reads and sync/status describe one output coordinate after the
two-read pipeline. Runtime enable 0 blanks RGB with sync running; structural
`SCANOUT_ENABLE=0` ties RGB black and syncs high and keeps the MMIO memories.
Software holds enable/color stable; two pixel-domain samples feed a frame-start
commit (no mailbox, epoch or atomic update). There is no palette table, frame
counter, frame event or age register. Raster counters and byte addresses are
unsigned and zero-extended to 32 bits against package constants.

Text and font RAMs (`n2l_vga_ram`, one each) are four byte lanes of 1024 words;
each lane (`g_lane[*]`) is a bus-side
[`n2a_sync_ram_held`](../../common/memory/HAS.md#enabled-read-hold-composition)
(`u_bus`: write `wr_en && lane_wr_en[lane]`, read on `rd_en`, held word while
low, OLD byte on same-address read/write) plus a scan-out replica
[`n2a_sdp_ram_dc`](../../common/memory/HAS.md#independent-clock-read-replica-collision-undefined)
(`u_pix`: same write on `clk`, one byte per `pix_clk`, lane from the registered
low address bits). `rst` only qualifies assertions; no storage is reset or
initialized. A same-word cross-clock collision yields unspecified pixel data for
that read. The fitted mapping (`Single Port`/`Port A RDW Old data` bus lanes;
`Simple Dual Port`/`Dual Clock`/`Mixed Width RDW Don't care` replicas) comes
from the [DE2-115 fit](../fpga/DE2-115.md#fit-and-timing) of a recorded source.

Software baseline: the reference Buildroot external recipe and GPL VT driver,
RV32IMA ilp32 musl/static userspace, embedded initramfs, VT/font/PTY/script
support, UART shell mirrored to tty1, bootargs tty0 then ttyS0 last. Buildroot
pin `d030e36bbc9669230c015be971b14b6e062cfdde`; OpenSBI pin
`057eb10b6d523540012e6947d5c9f63e95244e94`. Lost reference binaries are not
inputs; the dump interface is not an immutable snapshot.

## Text-memory measurement

The text-only measurement reads the 2400 visible cells at
`0x30001000..0x3000195f`, row-major 30 x 80 (600 aligned words expand
little-endian into four cells). It retains every numeric byte (an ASCII view
escapes or annotates unsupported values), exact address/count/order and the raw
UART transcript with extraction offsets and bounded command dispositions. It
binds to the loaded source, SOF, Image, firmware, DTB and uninterrupted boot
epoch. Timeouts, status failures or missing/duplicate/out-of-order/truncated data
reject the grid; shell/photo evidence never fills gaps. It claims no atomicity
across VT updates, font identity or stable raster, and implies no reset, retry or
physical action.

## Performance counters

The [PMON contract](../pmon/HAS.md), [implementation](../pmon/HAS.md#implementation) and
[verification plan](../pmon/DV.md) own counters. The SoC exposes vendor-neutral
JTAG scan ports (`jtag_tck`, `jtag_ir`, `jtag_capture`, `jtag_shift`,
`jtag_update`, `jtag_update_ir`, `jtag_tdi`, `jtag_tdo`); `u_jtag_keyboard`
drives `u_n2l_ps2` injection on the functional reset epoch. The board binds the
common manual instance-0 `n2a_jtag_virtual`; other fixtures tie scan inputs idle.
The [input HAS](../input/HAS.md#jtag-keyboard-wire-contract) owns the endpoint.

## Pending-store concurrency contract (issue 175)

Delivered by [#175](https://github.com/amichai-bd/nand2anything/issues/175); the
[DV plan](DV.md#pending-store-concurrency-verification-issue-175) maps tests.

### Capacity and ownership

The D side has eight TQ entries (I side four). Four distinct ordinary store-miss
lines may be pending; a fifth may belong to the single unresolved CPU load; one
entry is reserved for serialized maintenance/probe service and two credits
cover admitted pipeline stages. The admission counter includes requests not yet
allocated in Q2; a hit or same-line merge returns its speculative credit. A new
store cannot consume the demand or maintenance reservation; same-line stores may
merge at quota if a lookup credit exists. Q102 admission precedes the address and
verdict, so a fifth distinct store miss holds at Q105 (unretired) until an older
line installs. One unresolved ordinary load is allowed; pending stores do not
block loads: hits and fully covered merge-buffer reads complete, a partially
covered read waits for the line's fill, an unrelated miss uses its own entry.
Each pending line keeps its entry until installation consumed its data and a
dirty victim was accepted downstream; an early response clears only the load
obligation, and a late response cannot address a reused owner.

### Requested bytes and early response

The validated Q103 RAM request carries a positioned four-bit read mask on a
D-cache sideband (peripheral `t_mem_word_req` unchanged); PTE and atomic reads
request a full word; probes require a full line; faulting or replayed requests
have no effect. For a nonempty legal mask, early forwarding happens exactly when
`(modified_bytes & required_bytes) == required_bytes` (both line-aligned); all
bytes come from older accepted stores; partial coverage joins the fill. The early
result uses the ordinary response pipeline, survives CPU holds and is consumed
once; installation does not answer again; successive loads to one line each own
a response. At an update edge, returned bytes fill only unmodified bytes and an
accepted older store merge then overwrites its bytes. A Q2 merge into an entry
being selected for installation delays installation. Returned fills get an issue
opportunity after at most three competing lookups; ready entries are selected
round-robin (cursor advances only on issue), so an entry waits at most seven
other selections and installs within 64 cycles with continuous writeback credit.

### Memory queues and line completion

| Queue | Contract |
| --- | --- |
| MC D-fill | Five pending slots (four store lines plus one demand) plus the active operation's owner record. One `n2l_mc_types_pkg::t_mc_read_queue_entry` per slot (line address, owner ID, demand status); only depth is a parameter. Line-matching promotion updates demand without a new read or ID. FIFO within each priority group; demand preferred until two consecutive demand grants, then the oldest waiting store. The MC snapshots the selected ID/address before presenting a stalled request; removal names that retained ID. Simultaneous removal and insertion can accept into a full queue; removal compacts records without renaming owners. |
| D adapter | Up to five unaccepted offers with TQ IDs and promotion state; an eight-bit owner map with per-owner line address identifies late responses (assertions check returned address and reject unowned or reused IDs). A load promotes its matching queued line, including before MC acceptance. |
| Boot ROM fills | A D fill targeting the ROM is admitted only after earlier SDRAM fills return and holds later D fills while pending (same rule for the I overlay's two owners), so ROM and MC never return to one port together. |
| I fetch | Two request slots with independent response ownership; unaccepted offers stay stable across redirect or promotion; bypass keeps its old address and never serves a redirected PC with that response. |
| Auxiliary, writeback | Auxiliary host/bypass channel keeps one slot; the writeback buffer keeps four byte-masked lines. A dirty replacement reserves a write slot before discarding its victim. |

All read returns carry stable owner identity and are held until accepted. The
engine executes one transaction at a time ([command sequencer](#sdram-command-sequencer));
logical queues imply no bank concurrency.

### Writeback forwarding and bounded arbitration

A full matching queued writeback answers a line read without a device READ,
capturing line and owner atomically and keeping the write pending. Partial
coverage reads SDRAM and overlays buffered bytes. A write accepted by the engine
is no longer searchable: a matching read waits for its completion. Same-cycle
merge and snapshot follow their accepted order; a pop cannot erase the only copy
before capture; one response enters the response register per cycle, with an
SDRAM completion reserved over a coinciding forward.

Service rotates across D reads, I reads, auxiliary reads and writes; the cursor
advances only on an accepted operation or captured snapshot. Write urgency lets
a write keep the cursor for one more consecutive write, then a read gets a turn.
A presented request is immutable until accepted. A grant may coincide with the
completion of the operation in flight (a read's response cycle or a write's
precharge cycle); a buffered forward still requires no operation in flight. An
eligible class is serviced within eight completed opportunities (excluding one
already in flight); the oldest eligible D store within three D grants; with `k`
older queued stores within `3*(k+1)` D grants (15 for the five-slot queue). Cycle
deadlines also include backend stalls, refresh and the current operation's cost.

### Maintenance and verification boundary

Atomic warm-up, fences, translation changes, coherent I/host probes, halt and
warm reset include all admitted, queued, active, returned and installing owners;
a load hold cannot stop older fills/writebacks; a younger precise fault never
discards an older accepted store; no queue or captured early response is omitted
from drain. Acceptance is simulation-only (units, controlled MC backend,
SDRAM-pin composition, CPU and bounded Linux).

### Reset assertion and simulation diagnostic contract

The fast controller state and IO/OE and the crossing phase/mailbox/hold
registers assert reset asynchronously; the CPU-qualified cold reset releases at
a CPU edge with a single-cycle fast recovery path. Warm reset uses quiesce,
sampled permission, qualified commit and REINIT, not cold power-up. Concurrent
assertions use the reset of the async state in `disable iff`; guards, sampling
and severity are unchanged. The dedicated #361 Verilator control admits exactly
these SYNCASYNCNET identities:

| Declaration | Asynchronous use | Synchronous observation |
| --- | --- | --- |
| board fixture `rst` | fast controller state and IO | controller assertion disable |
| fast fixture `qualified_rst` | crossing and controller state | crossing assertion disable |
| perf fixture `rst` | CPU cold-release synchronizer | fixture observation registers |
| halt fixture `u_fixture.soc_rst` in perf top | crossing state | SoC assertion disable |
| boot pin fixture `rst` | cold-release synchronizer | boot protocol state |
| boot pin fixture `g_fast_memory.unused_rst` | controller state and IO | crossing assertion disable |
| boot SoC fixture `rst` | cold-release synchronizer | device protocol observation |
| boot SoC fixture `soc_rst` | crossing state | SoC assertion disable |

The direct halt-fixture fast shell/extensions/warm compositions also admit
`n2l_halt_fixture.soc_rst` (crossing async state versus SoC assertion disable)
and `n2l_halt_fixture.rst` (release synchronizer versus the synchronous drain
witness), and nothing else new. This does not replace the
[off-edge reset checks](DV.md#100-mhz-controller-and-io-verification).
