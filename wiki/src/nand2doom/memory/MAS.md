# nand2doom memory microarchitecture

## Fixed organization

`n2d_icache` and `n2d_dcache` are separate, blocking, physically addressed
caches. Each owns 512 sets and two ways. A way entry contains a 13-bit tag and
a 128-bit line; valid and one deterministic replacement bit are kept per set.
The D-cache adds one dirty bit per way. This fixed geometry is 1,024 lines, or
16 KiB of data, in each cache. Byte address bits `[3:0]` select within a line,
bits `[12:4]` select a set, and bits `[25:13]` are the SDRAM tag.

Data arrays are not reset. Synchronous active-high reset clears valid, dirty,
replacement, protocol, and response state. Storage uses the
[common memory contracts](../../common/memory/SHARED_CONTRACTS.md): each
I-cache way is one single-port `n2a_sync_ram` instance `g_way[w].u_way_ram`
holding the packed `{tag[12:0], line[127:0]}` word (its read and write
addresses are the same set); each D-cache way has simple-dual-port
`n2a_sdp_ram` instances `g_way[w].u_data_ram` (512x128) and
`g_way[w].u_tag_ram` (512x13) because the maintenance walk and the next
request read a set other than the one being written. Write enables,
addresses, one-edge read latency and old-data collision behavior follow the
`n2a_sdp_ram` contract. Actual M9K mapping and timing are
[FPGA acceptance](../fpga/HAS.md), not simulation claims.

## One-edge lookup pipeline

Both caches drive their RAM read address directly from the CPU request
address bits `[12:4]` whenever they can accept, so the accept edge performs
the tag and data reads of both ways in parallel. The cycle after acceptance is
the LOOKUP state: it compares both tags against the captured request, selects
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

### Next-line prefetch

With parameter `PREFETCH` set (as `n2d_system` and `n2d_cached_rv32im`
instantiate it; the module default 0 is the plain cache), every demand line that
misses the arrays requests the next sequential line (address bits `[25:4]`
plus one, wrapping) as a prefetch when that demand line is installed. One line
transaction is tracked at a time, demand or prefetch; it presents
`line_request_prefetch_o` with the request, and the request is held, payload
and marker, until accepted. A completed error-free prefetch fills a one-line
buffer (line address and 128 bits); a failed one is discarded. No prefetch is
started while maintenance is requested or when the buffer already holds that
line.

LOOKUP checks the buffer beside both ways. An array hit wins. Otherwise:

- A buffer hit enters FILL, which installs the buffered line into the chosen
  victim way on the single-port RAM (ready is low, so no read is lost),
  registers the word and returns to IDLE: the word is sampled three edges
  after acceptance, against one for an array hit. The buffer empties.
- A miss to the line of the prefetch in flight adopts that transaction, which
  becomes the demand refill and keeps its place in the arbiter. If the
  prefetch response arrives in that very LOOKUP cycle, the line goes through
  the buffer and FILL instead.
- Any other miss (a branch or redirect away from the prefetched line) requests
  its own line as soon as the port is free. A presented prefetch is not
  withdrawn, because the line contract holds requests until accepted, so such
  a miss waits for at most one prefetch service. The prefetched line still
  fills the buffer and is dropped when the next prefetch replaces it.

A buffer hit or adoption is a useful prefetch. A line is dropped when an
unused buffer line is replaced, when maintenance clears the buffer or
discards a response, when the prefetch fails, or when its response arrives in
the cycle of a buffer hit that still needs the old line. Every issued prefetch
therefore ends as exactly one useful or one dropped event, or is still in the
buffer or in flight. The miss event counts every array miss, including those
the buffer or an adoption serves; the useful event says how many of them the
prefetch covered.

Maintenance is accepted in IDLE without waiting for a prefetch: it clears the
buffer, and a prefetch still in flight is marked discarded and its response
dropped whenever it arrives (debug writes follow the walk, so its data could
be stale). Debug-halt maintenance is never delayed by the I-cache. A demand
miss to a discarded line waits for that transaction and fetches again.

Code that should block on an instruction refill (the
[Halt fetch-stall test](../io/DV.md#full-cache-maintained-halt)) must reach
that line by a jump, since the sequential next line is already prefetched.

## Data-cache controller

The D-cache hit path returns one word, or merges enabled bytes into the line
it has already read and marks the line dirty. The merged full line is written
on the edge that ends the LOOKUP cycle, so a store hit has no read-modify-write
bubble. A request accepted on that same edge reads the old RAM word. A
one-entry forward record, holding the written line, its set and its way for
exactly one cycle, substitutes that line for the same set and way in the
following lookup. This covers store then load, store then store, and a miss
whose victim is the just-written line. Tags, valid, dirty and replacement
state are unaffected by the collision: store hits never write the tag RAM and
the per-set state lives in flops written on the same edge. The forward line
shares the victim-line register, which a miss loads on the edge that ends the
forwarded lookup.

A miss uses the same invalid-first, otherwise replacement-bit selection as the
I-cache. A valid dirty victim is captured and written back with all sixteen
byte enables before refill. Clean and invalid victims proceed directly to
refill. A successful refill installs the line; a pending store is merged
before installation and marks it dirty. A writeback or refill error completes
the CPU operation with error and never installs the new tag. A presented data
request is never withdrawn; a simulation assertion checks that an unaccepted
request and its payload stay stable.

Maintenance begins with one RAM-read cycle, then visits way zero and way one
in ascending set order. The next set is prefetched as way one retires, keeping
the clean scan at one entry per cycle. Clean entries
are invalidated immediately. Dirty entries issue one full-line write and are
invalidated only after its successful response. An error terminates the walk,
pulses both done and error, and preserves the failing entry. A retry therefore
resumes a new complete scan without data loss.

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
| CPU drain | 256 | The pipelined core drains its execute stage and one owed data operation and receives one owed fetch: worst case six 24-clock line services (an instruction refill behind one I-cache prefetch, plus a dirty victim and refill for the owed data operation and again for the execute-stage access) and 16 clocks of pipeline stages, 160 clocks. An executing divide (34 clocks) excludes the second data access. |
| D-cache walk | 1024 x 24 + 24 = 24,600 | One slot for each way/set, including scan, request, writeback response, and refresh, plus at most one I-cache prefetch service: none starts while maintenance is requested, and a pending one loses every selection the walk competes for. |
| I-cache walk | 514 | 512 invalidation steps plus acceptance/completion; conservatively added although concurrent with the D-cache walk. |
| Coordination | 16 | Request-edge detection, synchronous RAM startup and completion propagation. |
| **Total** | **25,410** | Strictly below 65,536; no serial transmission time is charged to this internal wait. |

The slot uses the slowest line service in the
[SDRAM latency table](#sdram-controller): a row-miss read takes 13 clocks
from acceptance to registered response and a row-miss write 12. Allow four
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
controller clocks of write bursts. A 4,096-clock Halt allowance cannot cover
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
response is routed. A request marked `master_request_prefetch_i` (only the
I-cache's next-line prefetch) is a candidate only when no unmarked request is
valid, so demand D-cache misses and debug traffic always win a new selection;
the round-robin pointer orders the demand candidates. A chosen request that the controller stalls stays chosen
until accepted, so a higher-priority master that raises its request later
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
- **Closed bank:** ACTIVE, one idle clock (tRCD), then the column command.
- **Row miss:** PRECHARGE of that bank only (A10 low), one idle clock (tRP),
  ACTIVE, one idle clock, then the column command. Other banks stay open.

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
| Read | 11 | 9 | 13 |
| Write | 10 | 8 | 12 |

A refresh that is due when a request arrives adds up to four clocks before
acceptance. Behind the arbiter each response reaches its owner one clock
later.

All command spacings (tRCD, tRP, tRC, tRAS, tWR, tRFC and tMRD) are at least
two clocks, 80 ns, which satisfies the IS42S16320 values at 25 MHz. After a
write burst the controller returns to IDLE, so a following precharge is at
least two clocks after the last data beat (tWR). After a read burst, IDLE
gives at least one idle clock before the controller drives DQ again.

The refresh-age counter reserves 32 clocks for the bounded in-flight line
path. It blocks new requests and schedules refresh once age reaches 163
clocks, precharges all banks if any row is open, waits one clock, issues
auto-refresh and resets age. The worst path, a row-miss read accepted at age
162, reaches the REFRESH command 17 clocks later; a parameter check requires
the reserve to cover it, and a simulation assertion enforces the hard
195-clock maximum even under continuous traffic. Refresh therefore also
bounds how long a row stays open.

Every controller in this block keeps its registers in one packed struct
(`regs_q`), computes the next value in a blocking `always_comb` block and
registers it through one common `N2A_DFF_RST_VAL`; per-set valid, dirty and
replacement bits use `N2A_DFF_RST_EN`; the debug adapter's staged words and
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
