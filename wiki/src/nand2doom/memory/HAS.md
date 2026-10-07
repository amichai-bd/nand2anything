# nand2doom memory architecture

## Purpose and ownership

The memory system joins the core's independent instruction and data ports to
external SDRAM while keeping framebuffer traffic outside the caches. It owns
the I-cache, D-cache, line-memory controller, SDRAM controller boundary, cache
maintenance, and the portable simulation memory behind that boundary.

The [platform address map](../platform/HAS.md#address-map) owns region values.
This page owns their cacheability and transaction behavior. The framebuffer
storage itself is owned by the [video architecture](../video/HAS.md).

The [bulk UART extension](../io/MAS.md#bulk-wire-extension) composes these
unchanged eight-word atomic debug transactions. A larger write is deliberately
not globally atomic: its checked completed-prefix count excludes a failing
subtransaction only after that transaction's rollback completes. The adapter
and arbiter never release accepted ownership to meet a host deadline.

## Cache and line contracts

The instruction and data caches are separate and set-associative. Both use
16-byte lines and 512 sets, with four 32-bit words per line. The I-cache is
16 KiB, two-way. The D-cache way count is the one geometry parameter, selected
by the board top (`n2d_system` `DCACHE_WAYS`); there is no broader parameter
surface:

| Board | D-cache | Replacement | D-cache M9Ks |
| --- | --- | --- | ---: |
| DE2-115 (product default) | 32 KiB, four-way | tree pseudo-LRU (three bits per set) | 36 |
| DE10-Lite | 16 KiB, two-way | one victim bit per set (the two-way tree) | 18 |

The four-way 32 KiB D-cache is the measured winner of the issue #74 trace
study (PR #142). The DE10-Lite keeps 16 KiB two-way: a 32 KiB two-way
D-cache needs 16 more M9Ks than its 12 remaining
([embedded-memory budget](../fpga/HAS.md#embedded-memory-budget)).

- The I-cache is read-only, blocking, and physically addressed. A miss obtains
  one complete 128-bit line. Host image writes invalidate it before resume.
- The D-cache is blocking, write-back, and write-allocate. It merges byte and
  halfword stores using byte enables, refills before writing back a dirty victim from a one-line buffer,
  and returns one completion for every accepted load or store. On both boards
  it prefetches the next sequential line after each install into a two-line
  buffer, at the lowest memory arbitration priority
  ([next-line prefetch](MAS.md#next-line-prefetch)); `n2d_system`
  `DCACHE_PREFETCH_LINES` 0 disables it.
- SDRAM is cached and executable. Framebuffer, palette, and peripheral windows
  are uncached and bypass the D-cache.
- Cache state resets invalid; the D-cache clears its metadata RAM with a
  512-clock sweep after reset and accepts no request or maintenance until it
  finishes. Data RAM contents need not reset. The debug halt
  sequence drains the core, writes back every dirty D-cache line, then
  invalidates both caches before returning a successful debug Halt response.
  The core's separate halt acknowledgement may assert earlier and is not a
  cache-maintenance completion indication. Resume starts
  with both caches invalid, so host peek/poke and image load are coherent
  without live cache snooping.

Core-side requests are 32-bit word transactions with byte addresses and byte
enables. Cache misses and writebacks use a project-local 128-bit line
ready/valid interface carrying operation, aligned 26-bit SDRAM byte address,
write data, sixteen byte-write enables, response data, and error. Cache
writeback uses all byte enables; halted-host word writes select only their four
lanes so image segments need no read-modify-write. A requester holds its
complete payload until acceptance; a response names its captured owner.

The cache CPU ports implement the pipelined extension of the
[shared request and response boundary](../../riscv/ownership.md#request-and-response-boundary).
The [core architecture](../core/HAS.md#pipelined-memory-handshake) owns the
matching requester obligations.

- A request is accepted only on a rising edge with reset low and both request
  valid and ready high; the cache captures the complete payload on that edge.
- At most one request is outstanding per port. The rising edge that samples a
  response completes that transaction, and the same edge may accept the next
  request. No other overlap is allowed.
- A hit responds exactly one edge after acceptance: its response pulse is
  valid in the cycle following the accept edge and is sampled by the next
  edge. A request completed locally with error also responds one edge after
  acceptance. A miss responds later, after its refill and any required buffer-space/hazard drain.
- Request ready is a function of cache state only, never of request valid. It
  is high when the cache is idle and during a hit's response cycle, and low
  while a miss is serviced and while maintenance is requested or active.
- An instruction request may be withdrawn, or replaced by a different address,
  before it is accepted, for example on a redirect. An unaccepted request has
  no effect. A data request may not be withdrawn: once presented, it and its
  payload stay stable until accepted, so no uncached device access is
  speculative.
- Response valid has no ready. Each edge on which response valid is sampled high
  completes exactly one accepted request: the oldest pending one, carrying that
  cycle's data and error. Under back-to-back hits, response valid therefore stays
  high across consecutive cycles with a new completion on every edge. It never
  holds one response for longer than one cycle or repeats it.

The cache holds every line request payload while line-valid is high and
line-ready is low. A line response is accepted only after the matching
request handshake; each cache has exactly one outstanding line transaction.
Demand refill errors complete the captured CPU request with error and do not
install a refill or displace its dirty victim. A background writeback failure
retains its dirty buffer entry; a demand requiring that entry to drain receives
an error if its retry fails. Maintenance reports a failed buffer drain and
retains the line for retry, rather than acknowledging a precise halt. Physical addresses outside the 26-bit SDRAM space complete
locally with error. Instruction requests must be word-aligned. Data requests
retain their byte address low bits so legal byte and halfword accesses select
the proper lanes of the returned aligned word.

Each cache exposes a maintenance valid/ready handshake and a completion pulse.
I-cache maintenance invalidates all sets. D-cache maintenance first drains the
victim buffer, then scans set zero
through 511 and, within each set, the ways in ascending order, writes back every valid dirty line,
then invalidates it. A writeback failure ends maintenance with an error and
leaves that dirty entry valid, so software may retry rather than silently lose
data. Maintenance is accepted only after the active CPU transaction drains;
the cache accepts no CPU request until maintenance completes. The system debug
controller must complete both cache operations before reporting precise halt.
The [maintained Halt bound](MAS.md#maintained-halt-bound) reserves a separate
65,536-cycle platform deadline for core drain and a full dirty-cache walk of
either D-cache geometry.
Short debug-memory transaction watchdogs remain 4,096 cycles. Expiry does not
discard dirty entries or cancel the requested halt; maintenance may finish
later, but no unsolicited success response or automatic Resume follows.

Hit and miss event pulses are observability signals for performance counters
and verification. They do not affect replacement or completion semantics.
One event is emitted per valid lookup: a hit on either way, otherwise a miss.

### Dirty-victim buffer ordering

One full 16-byte victim slot decouples a dirty eviction's writeback from its
refill. Ownership transfers from the array to that slot only on a successful
refill; errors leave the old array line intact. A second dirty eviction waits
for free space. A demand read of the buffered line waits until its writeback
completes before reading memory; a stale prefetch copy cannot satisfy it.
Clean misses to other lines have priority over an unpresented drain.
`line_request_background_o` identifies the victim drain; the system combines
it with the prefetch hint for lowest priority at the shared arbiter, below
instruction and debug demand. Once a
drain is presented, its payload holds until accepted and its response completes
before another D-cache line request, so the external one-transaction contract
is unchanged. The drain runs while cache hits proceed; maintenance drains it
before invalidating any array entry. It uses flops, not an additional M9K.

All CPU SDRAM data accesses use the D-cache. Uncached framebuffer/MMIO windows
cannot alias a buffered SDRAM line. Debug/loader SDRAM reads and writes remain
closed until maintained halt drains both buffered and resident dirty data.
Live instruction/data coherence remains unchanged: software must maintain
caches before publishing modified executable bytes to instruction fetch.

PMON 94 counts occupied-slot clocks and 95 counts miss clocks waiting for a
full slot or same-line drain. They overlap other events and are not added to
the exclusive cycle stack. Existing writeback traffic and `dmiss_writeback`
retain their definitions.

## Memory controller and SDRAM

The memory controller arbitrates I-cache, D-cache, and halted-host line
requests. It accepts only complete 16-byte operations and initially allows one
outstanding SDRAM transaction. Arbitration is retained-owner round robin: the
accepted owner remains selected through its response or error, and selection
starts after that owner for the next transaction. Under continuously asserted
requests, each of the three masters is therefore accepted at least once every
three completed transactions. Debug traffic enters only while the CPU is
halted, so it needs no live cache-coherence path.

The shared line contract is the cache line contract above: `valid` and the
entire request payload remain stable until `ready`; exactly one later response
pulse returns 128 data bits and an error bit to the captured owner. Reads use
zero byte enables. Writes apply each asserted lane independently. Addresses
must be 16-byte aligned and span `0x0000_0000..0x03ff_ffff`; violations return
an error without an SDRAM command. Reset discards an unaccepted request, and
software holds all masters quiescent while reset is asserted.

The debug word adapter stages up to eight accepted writes between transaction
begin and commit. Staging acknowledges no external write. Before publishing
each word, commit reads and retains that line's prior image. It publishes in
order; on a later error or abort it restores successful publications in reverse
order, retrying restoration until the eventually-completing line service
accepts it. Only then does the completion handshake report error. The line
contract defines an error response as having no write side effect. This gives
the UART bridge an all-or-original-image result, including failures after an
earlier word was published.

External memory is a 64 MiB, x16 SDRAM: the DE10-Lite chip, or the low chip
of the DE2-115 32-bit bus ([board contract](../fpga/HAS.md#de2-115-board-contract)).
The SDRAM controller runs
at the 25 MHz system rate, performs initialization and refresh, and converts one
128-bit line into eight 16-bit beats. It uses 13 row bits, two bank bits, and
ten x16 column bits. The vendor-independent fast model implements the same
accepted-request and completed-response contract without pin timing or vendor
libraries. Pin-level command/DQ behavior has a separate bounded Python test and
is never required to run ordinary core or C-program tests.

The fast model has an explicit integration-test fault input. A request accepted
while it is asserted completes with error and has no write side effect. Normal
targets tie it low; the compiled-C platform test uses it to prove failed cache
writeback isolation and retry without changing the production line protocol.
For large optional software images, the model also has a simulation-only
256-byte preload write. The platform wrapper exposes it only while product
reset is asserted and rejects use after release. It changes no ordinary-line
latency or arbitration and is absent from every product source closure. The
serial C target independently retains end-to-end proof of the real load path.

The first controller profile uses a 26-bit byte address. At 25 MHz it waits
5,000 clocks (200 us) at power-up, precharges all banks, emits two auto-refresh
commands, programs sequential burst-length-eight/CAS-two mode, and keeps every
refresh-command gap at or below 195 clocks (7.8 us), including continuous
worst-case traffic. Exact state timing and address
mapping are in the MAS. Board pin constraints and clock-generation proof remain
owned by the DE10-Lite Quartus delivery issue.

## DE10-Lite embedded-memory budget

The [FPGA specification](../fpga/HAS.md#embedded-memory-budget) compares the
DE10-Lite and DE2-115 M9K budgets. The DE10-Lite is the tighter board.


The board provides 1,638 Kbit of M9K memory and 64 MiB of external SDRAM. The
following logical-bit budget must be considered before Quartus packing and
parity/width overhead:

| Consumer | Logical storage | Bits |
| --- | ---: | ---: |
| Two half-width 160x200 framebuffer banks, rounded to 64 KiB | 65,536 x 8 | 524,288 |
| I-cache data | 16 KiB | 131,072 |
| D-cache data | 16 KiB | 131,072 |
| Approximate I/D tags, valid/dirty, and replacement state | two 512-set, two-way caches | under 48,000 |
| Two 256-entry RGB444 palette banks | 512 x 12 | 6,144 |
| **Planned subtotal** | | **under 841,000 bits** |

The subtotal is about 51 percent of the advertised embedded-memory bits before
packing overhead and leaves roughly 797 Kbit for register files, FIFOs, and
other inferred memories. A second full-width framebuffer bank would add another
524,288 bits and leave too little margin, so the DE10-Lite double-buffers at
[half horizontal resolution](../video/HAS.md#framebuffer-and-palette): two
160x200 banks occupy the storage of one 320x200 image.

The MAX 10 implementation physically replicates each framebuffer lane's
read port to retain software read-first semantics and independent scanout.
This adds 524,288 bits without creating another software-visible bank.
The configured framebuffer/cache subtotal is 128 framebuffer M9Ks, 16
I-cache M9Ks with tags packed alongside data, and 18 D-cache M9Ks (16 data
plus two tags): 162 of 182 blocks. The configured UART staging RAM adds four
M9Ks, stream payload RAM adds two and the two palette RAMs (512x8 and
512x4) add two, making 170 configured blocks and 12 nominal blocks remaining. These are configuration expectations, not an actual
fitter utilization claim; inferred memories and packing must be checked in the
canonical DE10-Lite report. Replication uses
1,048,576 physical framebuffer bits for two logical 160x200x8 banks plus
their reserved tails. Palette control state remains registers; the
palette entries are the two palette RAMs ([video MAS](../video/MAS.md)). The [FPGA specification](../fpga/MAS.md) owns the implementation
and actual fitter evidence; the logical budget above is not a packing claim.

This calculation selects an on-chip framebuffer instead of an SDRAM scanout
DMA and line buffers. It removes display traffic and framebuffer coherency from
the SDRAM controller while retaining external SDRAM for executable code, static
data, heap, stack, and authorized game data. Quartus reports, not this estimate,
must prove actual M9K use and timing before FPGA acceptance. If packing fails,
a later decision may move the framebuffer to SDRAM; it must then specify line
buffers, display priority, cache coherence, and underrun behavior.

Board capacity facts come from the
[Terasic DE10-Lite board specification](https://www.terasic.com.tw/cgi-bin/page/archive.pl?CategoryNo=218&Language=English&No=1021&PartNo=2).

## Verification obligations

- I-cache tests cover cold fill, all word offsets, same-line hits, conflicts,
  invalidation, delayed response, held requests, back-to-back one-edge hits,
  a hit accepted on a refill's response edge, and a withdrawn request.
- D-cache tests run both geometries and use an independent Python byte-array
  oracle for byte lanes, write allocation, dirty eviction, conflicting lines,
  hand-derived replacement order with every way full, flush/invalidate, delay,
  errors, back-to-back one-edge hits, store-then-load to the same line and
  set, and maintenance after random traffic under random backpressure.
- Controller tests issue simultaneous I/D demand, vary readiness and response
  delay, check response ownership and payload stability, and bound starvation.
- The fast SDRAM model checks architectural data only. The pin-level Python BFM
  separately checks initialization, command ordering, bank/row boundaries,
  eight-beat reads/writes, masks, refresh, and watchdog limits.
- The compiled-C and system tests require observed cache hits and misses so a
  bypassed or inert cache cannot pass only by producing the final signature.
