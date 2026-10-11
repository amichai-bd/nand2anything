# nand2doom memory microarchitecture

## Fixed organization

`n2d_icache` and `n2d_dcache` are separate, blocking, physically addressed
caches. Each owns 512 sets. The I-cache has two ways (1,024 lines, 16 KiB).
The D-cache has `WAYS` ways, two or four, which the board top selects
([geometry](HAS.md#cache-and-line-contracts)): 1,024 lines (16 KiB) or 2,048
lines (32 KiB). A way entry contains a 13-bit tag and a 128-bit line; valid is
kept per way and deterministic replacement state per set (one bit in a
two-way cache, three tree pseudo-LRU bits in a four-way D-cache). The D-cache
adds one dirty bit per way. Byte address bits `[3:0]` select within a line,
bits `[12:4]` select a set, and bits `[25:13]` are the SDRAM tag; the way
count changes neither the index nor the tag.

Data arrays are not reset. Synchronous active-high reset clears I-cache valid
and replacement state and every protocol and response register; the D-cache
clears its per-set metadata words with a hardware sweep after reset (below).
Storage uses the
[common memory contracts](../../common/memory/SHARED_CONTRACTS.md): each
I-cache way is one single-port `n2a_sync_ram` instance `g_way[w].u_way_ram`
holding the packed `{tag[12:0], line[127:0]}` word (its read and write
addresses are the same set). Each D-cache way has a simple-dual-port
`n2a_sdp_ram` data array `g_way[w].u_data_ram` (512x128), and one
simple-dual-port `u_set_ram` holds the set's metadata word
`{tag[WAYS-1:0][12:0], valid[WAYS-1:0], dirty[WAYS-1:0], plru[WAYS-2:0]}`
(512x31 two-way, 512x63 four-way), because the maintenance walk and the next
request read a set other than the one being written. Write enables,
addresses, one-edge read latency and old-data collision behavior follow the
`n2a_sdp_ram` contract. Actual M9K mapping and timing are
[FPGA acceptance](../fpga/HAS.md), not simulation claims.

## One-edge lookup pipeline

Both caches drive their RAM read address directly from the CPU request
address bits `[12:4]` whenever they can accept, so the accept edge performs
the tag and data reads of all ways in parallel. The cycle after acceptance is
the LOOKUP state: it compares every way's tag against the captured request, selects
the hit way and word, and drives the hit response combinationally from the
RAM outputs. A hit keeps request ready high in LOOKUP, so the next request is
accepted on the edge that samples the response and LOOKUP repeats; hits
therefore sustain one access per cycle. The path from RAM output through tag
compare to request ready and the core's response capture is the longest cache
path; it is acceptable at 25 MHz and is the first candidate for a faster
clock.

A miss leaves LOOKUP with ready low, services its line traffic, and returns
the word through registered response fields in the cycle after the line
response, with the cache back in IDLE and ready high. A request outside the
26-bit space, or an unaligned I-cache request, is recognized at acceptance and
also completes through the registered fields one edge later, without a lookup
or event. Hit responses and registered responses never coincide. Hit and miss
event pulses are registered one edge after their LOOKUP cycle.

## Instruction-cache controller

The I-cache sequences idle, lookup, line request, line response, and
invalidation states. A hit returns the selected 32-bit little-endian word. A
miss chooses the first invalid way, otherwise the set's replacement way, and
requests one aligned line. A successful response installs the line and returns
the requested word in the same completion. A failed refill does not modify
cache state. Selecting a way makes the other way the next victim. The
single-port way RAM is addressed by the captured set only in the line-response
state, when the refill write occurs; ready is low there, so no read is lost.

Ready never depends on request valid, so an instruction request withdrawn
before acceptance leaves no state behind.

The invalidation walk clears both ways of one set per cycle. It does not touch
data RAM and completes after set 511.

## Data-cache controller

The D-cache hit path returns one word, or merges enabled bytes into the line
it has already read and marks the line dirty. The merged full line is written
on the edge that ends the LOOKUP cycle, so a store hit has no read-modify-write
bubble. A request accepted on that same edge reads the old RAM word. A
one-entry forward record, holding the written line, its set and its way for
exactly one cycle, substitutes that line for the same set and way in the
following lookup. This covers store then load, store then store, and a miss
whose victim is the just-written line. The forward line shares the
victim-line register, which a miss loads on the edge that ends the forwarded
lookup.

The set's metadata word is read with the data on the accept edge and every
change rewrites the whole word (read-modify-write): a hit updates the tree
and, for a store, the way's dirty bit; an install writes the tag, valid, dirty (a merged
store) and tree; a maintenance clear drops one way's valid and dirty bits.
At most one of them writes per clock. Because the RAM reads old data on a
same-edge collision, a one-cycle metadata forward record (the written set and
word) substitutes the written word whenever the set read on that edge is the
one written. It covers back-to-back hits and stores in one set, a miss
accepted right after a hit, and consecutive maintenance clears of one set.
LOOKUP captures a miss's word in the miss-word register; the install rewrites it, so the miss path never re-reads the
RAM. After reset the sweep writes zero to set 0 through set 511, one per
clock; request and maintenance ready stay low for those 512 clocks, so no
access or walk sees an uncleared word. The sweep, rather than reset, clears
valid bits, so a second reset also forgets resident (even dirty) lines.

A miss victimizes the lowest-numbered invalid way, otherwise the set's tree
pseudo-LRU way. The tree has `WAYS - 1` node bits, heap-ordered from the root
(node `n` at bit `n-1`, children `2n` and `2n+1`); each bit names the subtree
that holds the next victim, so the victim is found by following the bits from
the root. A hit or an installing refill makes its way most recently used by
pointing every node on that way's path at the other subtree. With two ways
the tree is one bit and behaves exactly as the I-cache's replacement bit.
Replacement state is not reset by maintenance: invalid-first refills rewrite
every node of a set before its tree is consulted again. A simulation assertion
checks that no tag is present in two ways of a set. LOOKUP captures the selected
victim line, tag and dirty ownership. REFILL_REQUEST waits if that dirty victim
needs an occupied slot or if its requested line matches the buffered victim;
otherwise it refills first. Only a successful install transfers a dirty
victim to the one-line write buffer. Clean and invalid victims need no slot.
A successful refill installs the line; a pending store is merged before
installation and marks it dirty. A refill or required drain error completes
the CPU operation with error and never installs the new tag. A presented data
request is never withdrawn; a simulation assertion checks that an unaccepted
request and its payload stay stable.

Maintenance first drains the write buffer, then reads the first set and
visits every way of each set in ascending way and set order. The next set is prefetched as the last way retires, keeping
the clean scan at one entry per cycle. Clean entries
are invalidated immediately. Dirty entries issue one full-line write and are
invalidated only after its successful response. An error terminates the walk,
pulses both done and error, and preserves the failing entry. A retry therefore
resumes a new complete scan without data loss. The walk reads each set's
metadata word and rewrites it per cleared way, keeping its cycle count.

### Dirty-victim write buffer

The one-slot buffer stores a valid bit, aligned line address and 128 data bits.
It owns displaced dirty bytes until a successful full-mask write response.
Refill errors leave the victim valid and dirty in the array and enqueue nothing.
A slot is reserved implicitly by the blocking dirty miss: no second CPU lookup
can displace another line while its refill is owed. Installation asserts that
no occupied slot is overwritten.

The drain has separate presented/accepted state beside the CPU state machine.
The victim drain has `line_request_background_o` high; the system combines
it with the prefetch arbitration hint so other masters' demand wins. A clean
demand refill wins over an unpresented drain; a full-slot dirty miss or
same-line read instead forces drain. Once selected, the write cannot be
withdrawn or changed. It serializes with presented/owed prefetches and demand
line traffic, while hit responses and stores continue independently. A buffer
hit refill may proceed during a drain only when it neither needs the slot nor
reads that slot's line. A failed background drain keeps the slot, stops idle
retries, and retries when a blocked demand or maintenance requires progress.
If that retry fails, the blocked demand or maintenance completes with error.

Maintenance accepts after the CPU transaction drains, enters a drain state,
and starts the ordinary RAM-read/scan only after the slot is empty. A failed
drain emits maintenance done/error without clearing the buffer or array state;
a later maintenance request retries. An already presented prefetch is retained
but its response is discarded, as before. Reset forgets both array metadata
and buffered data; reset remains a destructive software boundary, not a flush.

### Next-line prefetch

`n2d_dcache` `PREFETCH_LINES` (0, 1 or 2; module default 0) enables a
next-line prefetch into a buffer of that many lines. `n2d_system`
`DCACHE_PREFETCH_LINES` selects it; both board tops pass 2, the two-line
buffer of the issue #74 study (PR #142). The buffer lives in flops beside the
arrays and uses no M9K.

- **Trigger.** Every install, from memory or from the buffer, starts a
  prefetch of the next sequential 16-byte line (the 26-bit line address
  plus one) unless maintenance is requested, a prefetch is already owed, or
  that line is already buffered or being prefetched. The prefetch does not
  check the arrays, so it may read a line the cache holds.
- **Queued intent and demand priority.** Installation queues a next-line
  candidate internally. It is selected for the line port only after demand
  completes, on an idle or completing-hit edge without a new CPU request,
  maintenance request or buffered dirty victim. A registered CPU response
  may finish on the selection edge. A queued candidate does not
  block demand or victim drain; a same-line demand cancels it, and a newer
  install may replace it. Maintenance cancels an unoffered candidate. Once
  presented or accepted, its payload stays held and service completes;
  an already started prefetch may still delay a later demand miss.
- **One line transaction.** The cache still owns one line transaction. A
  prefetch is presented with `line_request_prefetch_o` high and holds its
  payload until accepted, like every line request. While a prefetch is
  presented or owed its response, a victim drain or refill waits, so a
  miss waits at most one prefetch line service.
- **Buffer hit.** A miss in the arrays proceeds as before (victim choice and
  any buffer-space or same-line drain). In the refill-request cycle, a buffered copy of the
  miss line installs exactly as a refill would, with a pending store merged
  and marked dirty, without a line request; the entry is freed and the
  registered response follows one edge later (three edges after acceptance
  with a clean victim). A miss on the line being prefetched waits in that
  cycle for the response, which fills the buffer, and then installs it.
  Hit/miss events are unchanged: a buffer hit is an array miss.
- **Fill and replacement.** A successful prefetch response fills the lowest
  free slot (including one freed in the same cycle), otherwise the
  round-robin slot, replacing its line. An error response is dropped.
- **Coherence.** Memory changes only by this cache's writebacks while the
  core runs; the debug master writes only after the halt flush. A buffered
  line may be stale only if it was read while the cache held it dirty, so a
  dirty-victim enqueue drops any buffered copy immediately; a prefetch
  response matching that enqueued or still buffered dirty victim is discarded.
  A new prefetch of a buffered dirty line is suppressed until drain.
  Store hits update only the arrays: a line in the arrays is never looked up
  in the prefetch buffer, and leaves them only by enqueue into the victim
  buffer (dirty) or unchanged (clean).
- **Maintenance.** Maintenance start clears the buffer and marks a presented
  or in-flight prefetch discarded: its response is dropped. No prefetch
  starts while maintenance is requested. A presented prefetch is still held
  until accepted, so the first maintenance writeback may wait one line
  service ([Halt bound](#maintained-halt-bound)).
- **Events.** `prefetch_issue_event_o` pulses when a queued candidate is selected and
  offered as a held line request, never merely when intent is queued,
  `prefetch_useful_event_o` for each refill served from the buffer and
  `prefetch_drop_event_o` once per line dropped unused (a discarded or
  failed response, a replaced slot, a writeback match or a maintenance
  clear). Several lines dropped in one clock are reported on consecutive
  clocks from a small backlog counter. They feed PMON events 80..82
  ([core HAS](../core/HAS.md#performance-monitor)). Queued cancellations
  have their own event 97 and never inflate issue/drop/accuracy counts;
  event 96 counts clocks a queued candidate is deferred before its offer.

## Maintained Halt bound

The fixed 25 MHz platform budgets **65,536 clocks (2.62144 ms)** for core
drain plus cache maintenance. This is separate from short debug-memory
transaction watchdogs. The bound assumes an initialized, progressing SDRAM
controller, no injected response errors, and a completing local MMIO request.
A peripheral blocked indefinitely or repeated memory errors must instead
produce a bounded Halt failure; a deadline never discards dirty data.

The conservative healthy-path calculation is:

| Contribution | Maximum budget, clocks | Reason |
| --- | ---: | --- |
| CPU drain | 256 | The pipelined core drains its execute stage and one owed data operation and receives one owed fetch: worst case five 24-clock line services (an instruction refill, plus a dirty victim and refill for the owed data operation and again for the execute-stage access) and 16 clocks of pipeline stages, 136 clocks. An executing divide (34 clocks) excludes the second data access. A D-cache prefetch presented or in flight when maintenance starts adds one more line service, 160 clocks. |
| Victim buffer drain | 24 | One full-line dirty write before the walk; response error preserves the slot. |
| D-cache walk | 2,048 x 24 = 49,152 (two-way: 1,024 x 24 = 24,576) | One slot for each way/set, including scan, request, writeback response, and refresh. |
| I-cache walk | 514 | 512 invalidation steps plus acceptance/completion; conservatively added although concurrent with the D-cache walk. |
| Coordination | 16 | Request-edge detection, synchronous RAM startup and completion propagation. A Halt in the 512 clocks after reset first waits for the D-cache metadata sweep; that only arises with a clean cache, whose walk is 2,048 clocks, far below this bound. |
| **Total** | **49,962 (two-way: 25,386)** | Strictly below 65,536; no serial transmission time is charged to this internal wait. |

The slot uses the slowest line service in the
[SDRAM latency table](#sdram-controller): a row-miss read takes 11 clocks
from acceptance to registered response and a row-miss write 10. Allow four
clocks for a refresh before acceptance and five for request/response/cache
sequencing; 24 clocks covers either line service and the dirty-entry walk.
Refresh runs immediately when due, rather than withholding a request until
age 195. After core acknowledgement there are no CPU requests competing for the
arbiter, and debug requests remain closed until maintenance succeeds.
Before acknowledgement the pipelined core may have one instruction and one
data transaction outstanding together. A halt request stops new fetches and
discards instructions that have not entered execute, so at most the owed
fetch, the owed data operation and one execute-stage access remain; the
arbiter serializes their line services. The 256-clock drain budget covers
those services, not arbitrary external backpressure.

Even without these overheads, 1,024 dirty writes require at least 8,192
controller clocks of write bursts (2,048 dirty writes, 16,384). A 4,096-clock Halt allowance cannot cover
this case.
Ping reports core acknowledgement only, not completion of this walk. An
executor timeout leaves Halt requested and maintenance active; late internal
completion emits no unsolicited success response. Host recovery is explicit
and cannot reconstruct unknown firmware clock history.

## RV32IM composition boundary

`n2d_cached_rv32im` wires the product RV32IM core's instruction and data word
ports to these caches. It deliberately exposes independent line ports; the
starvation-free shared memory-controller arbitration belongs to the memory
controller issue. It also exposes both maintenance handshakes and hit/miss
events so the later debug controller and performance counters do not depend on
RTL hierarchy. Framebuffer and peripheral bypass policy remains outside this
cache-only composition.

Source:

- `src/nand2doom/rtl/ls/n2d_icache.sv`
- `src/nand2doom/rtl/ls/n2d_dcache.sv`
- `src/nand2doom/rtl/ls/n2d_cached_rv32im.sv`

## Arbitration and debug adaptation

`n2d_memory_arbiter` presents three packed instances of the stable line
contract in fixed owner order: instruction, data, then debug/loader. A
round-robin pointer names the first candidate after the last completed owner.
The chosen request handshakes directly with the downstream controller; its
owner index is captured and all new requests are backpressured until the one
response is routed. A request the
D-cache marks as a prefetch or background victim drain (`master_request_prefetch_i`) is a candidate only
when no master presents a demand request, so that traffic has the lowest
priority, below instruction, data and debug demand; the round-robin pointer
still advances past it on completion. A chosen request that the controller
stalls stays chosen until accepted, even a prefetch, so a higher-priority master that raises its request later
cannot change a stalled downstream payload; this matters because the
pipelined core can have instruction and data misses requesting together. The bounded-progress proof assumes the SDRAM controller
eventually completes every accepted legal request.

`n2d_debug_memory_adapter` converts aligned UART-debug words to line traffic.
Reads fetch one line and select a word. Writes are stored in an eight-entry
register staging queue between begin and commit. Commit first reads each target
line into a parallel original-image queue, then issues the partial-line write.
After a later publication error or abort, the adapter writes saved full lines
back in reverse order. A rollback error retries the same line because reporting
completion with a partial image is forbidden. The adapter pulses done/error
only after rollback. The UART remains in commit/abort-wait and retains its
exclusive grant through that pulse.

## SDRAM controller

`n2d_sdram_controller` is a one-transaction, open-row controller clocked at
25 MHz. Every 128-bit line is one burst of eight x16 beats. Its byte-address
mapping is:

| SDRAM field | Byte-address bits |
| --- | --- |
| row | `[25:13]` |
| bank | `[12:11]` XOR `[14:13]` |
| x16 column | `[10:1]`; a line starts at column `[2:0]=0` |
| byte lane | `[0]`, represented by DQM |

The map is a bijection on the 64 MiB space and is invisible to software.
Placing the bank below the row spreads neighbouring 2 KiB regions over all
four banks, so independent instruction and data streams can keep their rows
open. XOR with the two lowest row bits sends a cache victim and its refill,
which share a set but differ in tag, to different banks in three of four
cases; with the bank in plain `[12:11]` that pair always shares a bank and
row-misses.

Initialization holds NOP for 5,000 cycles, then issues precharge-all, two
auto-refresh commands, and mode-register set (`0x023`: burst length eight,
sequential burst, CAS latency two). Two idle clocks separate initialization
commands.

The initialization-done output is registered and remains high through all
normal transactions until reset. The board uses it to release the platform;
therefore it must not be a combinational decode of changing controller state.

Each bank records whether a row is open and which one. On acceptance the
controller compares the request's bank and row with that table:

- **Row hit:** the READ or WRITE command is issued on the next clock.
- **Closed bank:** ACTIVE, then the column command on the next clock (tRCD).
- **Row miss:** PRECHARGE of that bank only (A10 low), ACTIVE on the next
  clock (tRP), then the column command on the next. Other banks stay open.

READ enters at controller edge C0 and is registered by the inverted device
clock at C0+20 ns. The ISSI [IS42S16320D datasheet, page 28](https://www.alldatasheet.com/html-pdf/2160567/ISSI/IS42S16320D-7TL/3521/28/IS42S16320D-7TL.html)
CAS-latency section defines output launch at n+CL-1. For CAS latency
two the first output is valid **by** device
edge n+2: it launches after n+1 plus tAC, at C0+60 ns+tAC. With max tAC 6 ns,
the controller captures beat zero at C0+80 ns and beat k at C0+(80+40k) ns.
There is no extra read-wait state. Eight consecutive controller edges fill
`read_data`; the response pulses on the edge that captures the last beat.
Sampling one controller edge later drops beat zero and observes released DQ
for the final beat. The cycle-level models decode the command on the next
controller edge and therefore return beat k before edge N+1+k. A WRITE command carries beat zero and
the following seven clocks carry beats one to seven; every beat drives DQ and
its own DQM pair from the corresponding two byte enables, and the response
pulses on the edge after the last beat. Auto-precharge is never used.

Latency from line acceptance to registered response, in 25 MHz clocks:

| Line | Closed bank | Row hit | Row miss |
| --- | ---: | ---: | ---: |
| Read | 10 | 9 | 11 |
| Write | 9 | 8 | 10 |

A refresh that is due when a request arrives adds up to four clocks before
acceptance. Behind the arbiter each response reaches its owner one clock
later.

Command spacing uses the IS42S16320D datasheet minimums (ISSI Rev. B
05/12/2015, AC electrical characteristics; the boards fit the -7 grade)
rounded up to whole 40 ns clocks:

| Parameter | -7 minimum | Clocks | Controller |
| --- | ---: | ---: | --- |
| tRCD (ACTIVE to READ/WRITE) | 15 ns | 1 | exactly 1 |
| tRP (PRECHARGE to ACTIVE or REFRESH) | 15 ns | 1 | exactly 1 |
| tRAS (ACTIVE to PRECHARGE) | 37 ns | 1 | at least 10 (a burst follows every ACTIVE) |
| tRC (ACTIVE to ACTIVE, one bank) | 60 ns | 2 | at least 2 (tRAS + tRP) |
| tRFC (REFRESH to ACTIVE or REFRESH) | 60 ns | 2 | at least 2 (IDLE follows REFRESH) |
| tWR (tDPL, last write beat to PRECHARGE) | 14 ns | 1 | at least 2 (IDLE follows the burst) |
| tMRD (mode register to command) | 14 ns | 1 | 2 (initialization) |

The command pins are launched on the controller clock and sampled by the
inverted device clock half a period later, so every spacing is a whole number
of 40 ns periods at the device. After a read burst, IDLE gives at least one
idle clock before the controller drives DQ again.

The refresh-age counter reserves 32 clocks for the bounded in-flight line
path. It blocks new requests and schedules refresh once age reaches 163
clocks, precharges all banks if any row is open, waits one clock, issues
auto-refresh and resets age. The worst path, a row-miss read accepted at age
162, reaches the REFRESH command 14 clocks later; a parameter check requires
the reserve to cover it, and a simulation assertion enforces the hard
195-clock maximum even under continuous traffic. Refresh therefore also
bounds how long a row stays open.

Every controller in this block keeps its registers in one packed struct
(`regs_q`) of the type-only `n2d_ls_types_pkg`, computes the next value in a
blocking `always_comb` block and registers it through one common
`N2A_DFF_RST_VAL`. Fields whose widths follow a block parameter are
registers of their own beside `regs_q`, with the same zero reset: the
D-cache victim, forward and maintenance ways, its miss and forward metadata
words and its prefetch buffer (`WAYS`, `PREFETCH_LINES`), and the debug
adapter's staged-word counts and indices (`MAX_WORDS`); I-cache per-set valid and
replacement bits use `N2A_DFF_RST_EN`, while D-cache per-set state is the
swept metadata RAM word; the debug adapter's staged words and
saved lines use the reset-clearing indexed array write. Pulse outputs are
struct fields defaulted low each clock, so they pulse for exactly one cycle
and are low under reset.

`n2d_memory_controller` connects the explicit I-cache, D-cache, and debug line
ports to the arbiter and controller. Each board top (`n2d_de10_lite`,
`n2d_de2_115`) binds the
controller's command signals, DQ output-enable and inverted 25 MHz clock
directly to the DRAM pins with continuous assignments; `DRAM_DQ` is the only
resolved (`tri`) net. `n2d_sdram_fast_model` replaces the controller in fast
Verilator system tests; it models architectural line data, byte masks, and
deterministic latency, not pin timing.
Its optional reset-time preload writes up to 256 byte-enabled bytes per
accepted clock into the same byte locations used by normal 128-bit lines. Only
the simulation platform wrapper connects that port; all ordinary fast-model
consumers tie it inactive.

Additional sources:

- `src/nand2doom/rtl/ls/n2d_memory_arbiter.sv`
- `src/nand2doom/rtl/ls/n2d_debug_memory_adapter.sv`
- `src/nand2doom/rtl/ls/n2d_memory_controller.sv`
- `src/nand2doom/rtl/ls/n2d_sdram_controller.sv`
- `src/nand2doom/dv/memory/n2d_sdram_fast_model.sv`

Verification is owned by [DV.md](DV.md).
