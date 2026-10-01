# nand2doom memory design-verification plan

Cache hit tests assert two rising edges from acceptance to response for
instruction reads and data reads/partial stores. Dirty eviction, retry, and
the existing maintenance bound remain checked. The [board DV](../fpga/DV.md)
also checks SDRAM capture with the inverted external clock and real UART
requests, including a newly presented request while refresh backpressures it.
The [full-cache Halt tests](../io/DV.md#full-cache-maintained-halt) additionally
compose the real controller with all 1,024 dirty lines and public serial Halt,
including clean/partial walks, outstanding CPU work, and retained failures.

## Independent oracle

`cache_model.py` models two ways as ordinary Python entries over an independent
byte array. It derives set, tag, word selection, invalid-first replacement,
dirty writeback, refill, byte merging, and maintenance from the architecture
contract. It does not inspect RTL arrays or generated Verilator state. The
line responders add deterministic request backpressure and delayed responses,
check held payloads, and record every externally visible line transaction.

## Focused instruction-cache target

`n2d_icache` reads every word position in a line, proves same-line hits, then
uses three tags in one set to prove deterministic conflict replacement. The
transaction trace is compared with the Python oracle. A complete invalidation
must force a new refill. Directed checks cover delayed ready/response, held
line payload, refill errors, unaligned requests, and addresses outside the
26-bit physical space. The target uses seed 30 and a 2,048-cycle bound.

## Focused data-cache target

`n2d_dcache` covers cold loads, same-line hits, partial-byte store merging,
write allocation, two-way conflicts, dirty eviction, clean refill, and a
complete flush/invalidate walk. Its line transaction sequence and final byte
array are compared against the independent model. Directed checks also cover
backpressure, delayed response, refill errors, byte-addressed lane selection,
physical range errors, and a failed maintenance writeback followed by a
successful lossless retry. The target uses seed 30 and a 4,096-cycle bound.

## Composed memory-traffic smoke

`n2d_cached_rv32im` runs an RV32IM loop that calculates factorial five with
`MUL`, adds seven, stores 127 at byte address `0x80`, and loads it twice. The
test observes architectural retirement only through public ports, requires
both instruction hits/misses and data hits/misses, and proves that two loads
reuse one write-allocated D-cache line. After EBREAK, D-cache maintenance must
write the signature into external byte-array memory and I-cache maintenance
must finish within its bounded scan. Separate delayed instruction and data
line responders preserve the future arbiter boundary. The target uses seed 30
and a 4,096-cycle bound.

Run:

```text
python3 tools/build/build.py test n2d_icache --verilator /path/to/verilator
python3 tools/build/build.py test n2d_dcache --verilator /path/to/verilator
python3 tools/build/build.py test n2d_cached_rv32im --verilator /path/to/verilator
```

All three targets use cocotb 2.1.0, Verilator only, a 25 MHz clock, and a
30-second wall timeout. Generated logs and artifacts remain below `workdir/`.

## Shared controller and fast-model targets

`n2d_memory_fast` keeps all three masters continuously active across distinct
lines, seeds and reads back six lines per master, exercises a partial-line
write, checks response ownership/data, and requires equal bounded progress.
The seed is 31 and the bound is 4,096 clocks.

`n2d_debug_memory` proves two staged writes become visible only after commit
completion, proves a later abort preserves both original words, and checks
byte-mask placement. The integrated `n2d_uart_debug_memory` serial target
injects the second-publication failure and proves full reverse rollback,
no premature response, retained grant, explicit error, and recovery.

`n2d_sdram_controller` uses an independent Python x16 command/data model. It
requires exact precharge/refresh/refresh/MRS initialization order, decodes the
burst/CAS mode fields, and cycle-checks CAS-two data, tRCD, tRP, tRFC, tWR,
tMRD, same-bank tRC, row-open legality, DQ enable, and DQM. It then checks
eight-beat full and masked lines across banks/rows, rejects a misaligned
request, and drives 36 back-to-back worst-case transfers while requiring every
refresh gap to remain at most 195 clocks. It uses seed 31 and a
12,000-clock bound. The fast model is intentionally absent from this target.

Run:

```text
python3 tools/build/build.py test n2d_memory_fast --verilator /path/to/verilator
python3 tools/build/build.py test n2d_debug_memory --verilator /path/to/verilator
python3 tools/build/build.py test n2d_sdram_controller --verilator /path/to/verilator
python3 tools/build/build.py test n2d_uart_debug_memory --verilator /path/to/verilator
```
