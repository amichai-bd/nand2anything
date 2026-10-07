# nand2doom memory design-verification plan

Cache hit tests assert exactly one rising edge from acceptance to the edge
that samples the response, for instruction reads and data reads/partial
stores, including back-to-back hits accepted on each response edge. Dirty eviction, retry, and
the existing maintenance bound remain checked. The [board DV](../fpga/DV.md)
also checks SDRAM capture with the inverted external clock and real UART
requests, including a newly presented request while refresh backpressures it.
The [full-cache Halt tests](../io/DV.md#full-cache-maintained-halt) additionally
compose the real controller with every line of the product four-way D-cache
(2,048) dirty and public serial Halt,
including clean/partial walks, outstanding CPU work, and retained failures.

## Independent oracle

`cache_model.py` models two or four ways as ordinary Python entries over an
independent byte array. It derives set, tag, word selection, invalid-first then
tree pseudo-LRU replacement,
dirty writeback, refill, byte merging, and maintenance from the architecture
contract. It does not inspect RTL arrays or generated Verilator state. The
line responders add deterministic request backpressure and delayed responses,
or seeded random readiness and two- to six-edge latency, check held payloads,
and record every externally visible line transaction.

`cache_driver.py` provides a single-access helper and `run_stream`, a
pipelined requester that obeys the one-outstanding contract: it presents the
next request in the cycle the current response is valid, optionally inserts
seeded random gaps, rejects a response with nothing outstanding, and records
each completion's accept-to-response edge count. Tests replay completions
through the oracle in acceptance order and require one edge for every oracle
hit.

## Focused instruction-cache target

`n2d_icache` reads every word position in a line, proves same-line hits, then
uses three tags in one set to prove deterministic conflict replacement. The
transaction trace is compared with the Python oracle. A complete invalidation
must force a new refill. Directed checks cover delayed ready/response, held
line payload, refill errors, unaligned requests, and addresses outside the
26-bit physical space; local errors respond one edge after acceptance.
Streams prove twelve back-to-back hits and hits accepted on the response edge
of interleaved refills. A request presented while maintenance holds ready low
and then withdrawn must produce no response. A final 400-access stream over
four tags and four sets runs with seeded random gaps and random line
readiness/latency and must match the oracle's data and line transactions. The
target uses seed 30.

## Focused data-cache target

`n2d_dcache` (`WAYS` 4, the DE2-115 geometry) and `n2d_dcache_2way`
(`WAYS` 2, the DE10-Lite geometry) run the same test, which reads the
geometry from the top-level parameter. Both keep the module default
`PREFETCH_LINES` 0, so their line traffic is the plain cache's. It covers cold loads, same-line hits,
partial-byte store merging, write allocation, conflicts beyond the way count,
dirty eviction, clean refill, and a complete flush/invalidate walk. Its per-line transaction order and payloads, complete traffic inventory and final byte
array are compared against the independent model. Directed checks also cover
backpressure, delayed response, refill errors, byte-addressed lane selection,
physical range errors, and a failed maintenance writeback followed by a
successful lossless retry. A store-then-load stream interleaves both ways of
one set so every load or store is accepted on the edge that writes the
preceding store hit, exercising the write-forward record for loads, merged
store pairs, and the other way. A second stream proves back-to-back hits and
hits accepted on the response edge of a clean refill and of a dirty
writeback plus refill. A final 500-access stream with 40 percent random
partial and full stores runs under seeded random gaps and line
readiness/latency, then maintenance after that traffic must leave the
external byte array identical to the oracle's. Its six tags over four sets
overflow either way count. Both targets use seed 30.

`n2d_dcache_write_buffer` and `n2d_dcache_write_buffer_2way` add directed
read-first eviction under blocked write acceptance, full-slot backpressure,
victim reread, refill error retaining the old dirty array entry, background
drain failure, same-line retry failure, maintenance error/retry and maintenance
while a write is presented but stalled. Checks use CPU responses, line traffic,
architectural memory and the public pending/wait observation ports. The
existing byte-array oracle remains synchronous: traffic comparison allows
cross-line reorder but preserves each line's complete operation/payload order;
cache data, hit latency, replacement and final memory remain independent.

A replacement-order trace on one set is checked against hand-derived line
transactions as well as the oracle, so a shared oracle/RTL error cannot pass.
In the four-way trace every way is filled, a hit on way zero then makes the
next miss evict way two (true LRU would evict way one), stores dirty two ways,
and later misses refill first then drain those dirty victims in tree order; the final four lines then all hit in one edge. The two-way trace
proves the single victim bit the same way. Every way of that set is then made
dirty: the following maintenance walk must write them back in ascending way
order and invalidate the set, so each line refills again.

The metadata-word cases follow. After every reset the test counts exactly 512
clocks with request and maintenance ready low (the sweep). A 300-access
gap-free stream pinned to one set with `WAYS + 2` tags first fills every
way, stores to each, hits, and misses, so the first eviction is dirty; every
request after the first is accepted on the edge that writes the previous
word, so a lost metadata forward appears as a wrong victim, a missing or
extra writeback, or wrong data against the oracle (disabling the forward
fails the target). A clean maintenance walk must take exactly
`WAYS x 512 + 3` clocks from acceptance to done, and a walk with every line
dirty must stay within 24 clocks per entry, the [Halt bound](MAS.md#maintained-halt-bound)
slot, and publish every byte. Finally a dirty line is left resident and the
cache reset: maintenance requested from the reset edge is accepted only after
the sweep and walks a clean cache without line traffic, and a load held valid
from the next reset is accepted only after its sweep and refills from memory,
proving that reset forgot the dirty line.

### Data-cache prefetch target

`n2d_dcache_prefetch` (`WAYS` 4, `PREFETCH_LINES` 2, seed 30) runs
`dcache_prefetch_contract`. The responder records which line requests the
cache marked as prefetches. Every CPU result is compared with the same
oracle, which has no prefetch: prefetch must not change any architectural
result or the array hit/miss and replacement sequence. The cache's demand
line traffic must equal the oracle's with only the refills served from the
buffer removed, and only lines previously prefetched may be removed; no
prefetch is ever a write. Directed checks cover:

- a demand miss followed by exactly one prefetch of the next line;
- a prefetch hit that installs without a line request and responds three
  edges after acceptance, then prefetches the following line;
- a miss on the line still being prefetched, which waits for that response
  and is served from the buffer rather than by a second read;
- a store to a buffered line, which installs it with the store merged and
  dirty; later loads and a flush see the stored bytes;
- a stale buffered copy: a dirty line is prefetched again by the miss on the
  line before it, then evicted; its writeback must drop the buffered copy so
  the next miss reads the written-back line from memory;
- maintenance while a prefetch is in flight (its response is discarded) and
  after a prefetch completed (the buffer is cleared): each drops exactly one
  line, and the next access to that line issues a demand read.

Three phases of 400 mostly sequential accesses over three streams with 35
percent random stores then run under random gaps and line readiness and
latency, each followed by maintenance that must leave the byte array equal to
the oracle's. The issue event count must equal the prefetch requests, the
useful count the refills served from the buffer, and after the final
maintenance every issued line is either useful or dropped.

## Composed memory-traffic smoke

`n2d_cached_rv32im` runs an RV32IM loop that calculates factorial five with
`MUL`, adds seven, stores 127 at byte address `0x80`, and loads it twice. The
test observes architectural retirement only through public ports, requires
both instruction hits/misses and data hits/misses, and proves that two loads
reuse one write-allocated D-cache line. After EBREAK, D-cache maintenance must
write the signature into external byte-array memory and I-cache maintenance
must finish within its bounded scan. Separate instruction and data line
responders with seeded random readiness and latency preserve the future
arbiter boundary. Monitors on the internal cache CPU ports require that the
number of one-edge completions equals each cache's hit-event count, proving
that the core sees one-edge hits through the composition. The
target uses seed 30 and a 4,096-cycle bound.

Run:

```text
python3 tools/build/build.py test n2d_icache --verilator /path/to/verilator
python3 tools/build/build.py test n2d_dcache --verilator /path/to/verilator
python3 tools/build/build.py test n2d_dcache_prefetch --verilator /path/to/verilator
python3 tools/build/build.py test n2d_cached_rv32im --verilator /path/to/verilator
```

These targets use cocotb 2.1.0, Verilator only, a 25 MHz clock, and a
30-second wall timeout (60 seconds for `n2d_dcache_prefetch`). Generated logs and artifacts remain below `workdir/`.

## Shared controller and fast-model targets

`n2d_memory_fast` keeps all three masters continuously active across distinct
lines, seeds and reads back six lines per master, exercises a partial-line
write, checks response ownership/data, and requires equal bounded progress.
It then presents the D-cache master's read marked as a prefetch together with
demand reads from the other masters: whatever the round-robin pointer, every
demand is granted first, and a prefetch alone is granted.
The seed is 31 and the bound is 4,096 clocks.

`n2d_debug_memory` proves two staged writes become visible only after commit
completion, proves a later abort preserves both original words, and checks
byte-mask placement. The integrated `n2d_uart_debug_memory` serial target
injects the second-publication failure and proves full reverse rollback,
no premature response, retained grant, explicit error, and recovery.

`n2d_sdram_controller` uses the independent Python x16 pin model
`sdram_pin_model.py`, written from the MAS address map and command rules
rather than the RTL. The model requires exact precharge/refresh/refresh/MRS
initialization order and the burst-eight, sequential, CAS-two mode value. It
cycle-checks tRCD, tRP, tRC, tRAS, tRRD, tWR, tRFC and tMRD against the
IS42S16320D-7 minimums rounded up to 25 MHz clocks (`MIN_EDGES`: tRC and tRFC
two, the others one; [memory MAS](MAS.md#sdram-controller)),
per-bank row-open legality, single-bank versus all-bank precharge, refresh
with every bank closed, uninterrupted eight-beat bursts, DQ drive only on
write beats and one idle clock after read data. Read beats are returned on
the second edge after READ and each following edge. The `n2d_halt_sdram`
fixtures and the DE10-Lite and DE2-115 board tests reuse the same model.

The test first proves the model is a usable oracle: its minimum table is
exactly the datasheet-derived one, a legal minimum-spaced sequence passes,
and a tRP, tRCD and tRFC spacing one clock short, a command inside a read
burst and a write without the idle turnaround clock each fail. It then checks
directed bursts: a full write and its read-back, the
beat order at the mapped bank/row/column, per-beat DQM for middle and edge
beats, a same-bank row miss that leaves another bank open, and a closed-bank
read. Each directed line must take exactly the MAS latency for its case
(read 10/9/11 and write 9/8/10 clocks for closed bank, row hit and row miss)
and the matching ACTIVE/row-hit count. It rejects a misaligned request and a
read with byte enables. It then drives 160 back-to-back random full and
masked lines over three random 64 KiB regions against a byte-level shadow
memory, requiring row hits, row misses and at least eight refreshes with every
refresh gap at most 195 clocks. It uses seed 31 and a 12,000-clock bound. The
fast model is intentionally absent from this target.

Run:

```text
python3 tools/build/build.py test n2d_memory_fast --verilator /path/to/verilator
python3 tools/build/build.py test n2d_debug_memory --verilator /path/to/verilator
python3 tools/build/build.py test n2d_sdram_controller --verilator /path/to/verilator
python3 tools/build/build.py test n2d_uart_debug_memory --verilator /path/to/verilator
```

### Independent board-clock capture window

`n2d_sdram_board_timing` (seed 166, 12,000-clock registry bound, 500 us
simulation timeout) composes only the product controller and resolved public
SDRAM pins. The device registers READ on the inverted clock and drives beat
zero 46 ns later (device n+1 plus 6 ns tAC), then seven beats 40 ns apart.
DQ is explicit poison outside read windows. Memory is seeded with distinct
halfwords independently of controller writes, proving first/last beat and full
ordering. Masked writes are compared directly with device storage before
readback, covering all bytes, first/last bytes, alternating bytes and zero
enables. Addresses exercise row hits, banks and row misses; refresh spacing
is checked. The inherited extra read-wait state is a negative control: it
drops the first halfword and captures final poison, whereas the corrected
controller returns the complete line. Both full board targets retain their
UART/streaming integration checks with the same physical launch window.

## Demand before queued prefetch

A same-line demand presented before a candidate is offered cancels that intent
and issues the single line read as demand. Streaming stimulus presents new
demand on the preceding response edge; separate single accesses include an
idle gap that legitimately permits selection. Directed unrelated demand
checks exact demand-then-prefetch traffic during a delayed refill; a blocked
prefetch request retains valid and address when later demand arrives.
No physical prefetch launches while
demand is outstanding; unoffered maintenance cancels intent, while a presented
request retains its payload until accepted and its response is discarded when
maintenance requires it. Coherence, byte-array data, per-line traffic and
lossless halt/drain checks remain in the prefetch/cache tests. Dense random
traffic is followed by an explicit idle-opportunity sequential phase to retain
over 100 useful prefetched-line checks. Issue/useful/drop counters reconcile
with physical line traffic; canceled intent and deferred clocks are separate.

Mutations that ignore new demand at selection, select during an outstanding
refill, and withdraw a held prefetch fail the exact traffic-priority check,
the delayed-demand suppression check, and the held-request assertion,
respectively. Both supported cache geometries run the directed contract.
