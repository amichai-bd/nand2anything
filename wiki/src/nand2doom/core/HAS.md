# nand2doom RV32IM core architecture

## Purpose

The nand2doom CPU is the first implementation of the repository's
[shared-candidate RV32IM execution and observation
contract](../../riscv/ownership.md). It is a small, single-hart processor for
freestanding C software and favors explicit blocking interfaces, precise
architectural state, and fast verification over speculative or high-frequency
features. The system clock is 25 MHz.

This page owns the nand2doom composition around that neutral contract. The
processor runs only in machine mode. Machine trap state makes synchronous
exceptions deterministic for Doom software; it is not a Linux privilege
stack.

## Architectural requirements

- RV32IM execution, integer-register reset, precise synchronous-exception
  events, request/response accounting, and the architectural observation
  record conform to the [cross-project owner](../../riscv/ownership.md).
- nand2doom ties the shared boot-PC input to `0x0000_0000`, uses physical byte
  addresses, and compiles freestanding software for the `ilp32` ABI.
- The exception adapter owns minimum machine state `misa`, `mstatus`,
  `mtvec`, `mepc`, `mcause`, `mtval`, `mscratch`, readable cycle and
  retired-instruction counters, and the machine-mode
  [performance monitor](#performance-monitor). The six CSR read/modify/write encodings and
  `mret` operate on that bounded state so startup and a trap handler can use it.
  Asynchronous architectural interrupts are not required by the first Doom
  milestone; keyboard input is polled and elapsed time is readable. Broader
  privileged behavior requires a later specification.
- `FENCE` completes as an ordering point in this single-hart, in-order system.
  Instruction-cache invalidation after host image loading is platform-owned,
  so self-modifying software and `FENCE.I` are not required by the first Doom
  milestone.

The nand2doom composition explicitly excludes supervisor and user privilege,
virtual memory, an MMU, TLBs, page tables, address translation, atomics,
floating point, compressed instructions, multiple harts, and speculative
architectural side effects. Instruction fetch may follow a prediction from
the fetch branch target buffer (two-bit direction counters, trained only by
committed transfers), the return-address stack or static rules; prediction
state is a hint and never changes architectural state.
Those exclusions cannot be relaxed by a nand2linux consumer.

## External interfaces

The exact instruction/data handshake and base architectural observation record
are owned by the [shared boundary](../../riscv/ownership.md). nand2doom adds a
machine-trap adapter and debug control around them. Debug exposes halt request,
resume, reset-PC request, and halt acknowledgement; it does not alter or add
fields to the shared observation record. Machine CSR observations, when a test
needs them, are a separate nand2doom sideband keyed by the shared `order`.

All data payloads remain stable under backpressure. Reset is synchronous and
active high at the core boundary; the platform synchronizes its release.

### Pipelined memory handshake

nand2doom extends the shared one-outstanding instruction and data ports so a
pipelined core can issue one access per cycle on cache hits. The
[memory architecture](../memory/HAS.md#cache-and-line-contracts) owns the
responder side; the core obligations are:

- At most one request is outstanding per port. The core may present its next
  request in the cycle in which the current response is valid; the edge that
  samples that response may accept the next request.
- The core samples every response on the rising edge after the response
  becomes valid. A cache hit arrives in the cycle after the accept edge, so a
  hit is sampled exactly one edge after acceptance.
- An instruction request may be withdrawn, or replaced by a different
  address, before acceptance, for example on a branch redirect or a halt
  request. Once accepted it must be consumed or discarded on response.
- A data request may not be withdrawn: once presented, it and its payload
  stay stable until accepted. The core therefore never presents a data
  request it might cancel, and no uncached device access is speculative.

`n2d_rv32im_core` uses the full contract: an instruction and a data
transaction may be outstanding together, and each port issues back to back on
hits. The bounded `n2d_rv32i_core_step` uses a subset and never overlaps a
new request with a response.

The register file is the promoted common
[`n2a_rv32_regfile`](../../../../src/common/rtl/n2a_rv32_regfile.sv),
instantiated directly by both Doom cores (`n2d_rv32i_core_step` and
`n2d_rv32im_core`); nand2doom keeps no wrapper module around it. The
[common register-file HAS](../../common/riscv/HAS.md) owns the two read
ports, one write port, `x0`, reset, and same-cycle contract. The [core
MAS](MAS.md) owns the direct-instantiation choice and the [DV plan](DV.md) owns consumer
compatibility evidence.

The second implemented block is the purely combinational
`n2d_rv32i_decode_alu` at
[`src/nand2doom/rtl/core/n2d_rv32i_decode_alu.sv`](../../../../src/nand2doom/rtl/core/n2d_rv32i_decode_alu.sv).
This first computational slice accepts every RV32I `OP` and `OP-IMM`
arithmetic, logical, comparison, and shift encoding. It publishes raw register
indices, legal operand-use controls, x0-suppressed destination-write intent,
the sign-extended I-immediate, and the 32-bit result. All other opcodes and
reserved function encodings are illegal at this slice boundary with no
side-effect control and deterministic zero immediate/result outputs.

The first composed engine, `n2d_rv32i_core_step`, instantiates that slice and
the register file, owns the PC, and adds all six RV32I conditional branches
plus naturally aligned `LW` and `SW`. It uses the shared one-outstanding
instruction and data request/response contracts and publishes the complete
base architectural observation record. Illegal instructions, fetch/data
access errors, instruction-address misalignment, and word-data misalignment
produce one precise trap observation and halt this bounded engine. It remains
the small RV32I teaching and smoke target.

The product execution engine is `n2d_rv32im_core`. It implements the complete
RV32I base integer instruction set and all eight standard RV32M operations.
This includes upper-immediate operations, both jumps, all six branches, every
integer ALU operation, signed and unsigned byte/halfword/word loads, byte/
halfword/word stores, `FENCE`, and the machine-mode system behavior below.
`FENCE.I` is outside RV32I and remains platform-owned as specified above.

It is a six-stage, in-order, single-issue pipeline (stages Q100H..Q105H,
owned by the [core MAS](MAS.md)) that sustains one instruction per clock on
cache hits. It directly consumes the common RV32 register file and uses the
[pipelined memory handshake](#pipelined-memory-handshake) on its instruction
and data ports. Loads and stores publish the effective byte address plus
aligned-word data and byte-lane masks. `halt_request_i`, `reset_pc_request_i`,
`resume_i`, and `halt_ack_o` expose a precise instruction-boundary debug stop
and restart ([reset and debug behavior](#reset-and-debug-behavior)); reset
cancels either transaction epoch.

Instruction requests are speculative along the predicted path and may be
discarded. Fetch predicts at the fetch PC from a 1024-entry branch target
buffer trained by committed branches, JALs and JALRs: a two-bit counter
decides a branch's direction, the target is the one it last committed taken
with, and a return entry takes its target from the return-address stack.
A fetch prediction is checked as the word enters execute: it stands when the
word is a transfer and its target is the JAL or branch target, the stacked
target of a return, or any target of another JALR. Otherwise, and for every
word fetch did not predict taken, fetch falls back to static prediction: a
JAL and a conditional branch with a negative offset (backward) to its
target, a function return (`JALR x0, 0(ra)`) to the address its matching
call (`JAL` or `JALR` with `rd` = `ra`) linked, from an eight-entry
return-address stack, and every other instruction sequentially. A predicted
target is always four-byte aligned. Static prediction never follows a misaligned
target: a JAL or backward branch whose target is misaligned is fetched
sequentially and traps as specified below. A stacked or buffered target is
aligned but may be stale: when the resolved target of a predicted return,
branch or JALR is misaligned (a buffer alias, or a register whose bit 1 is
set), fetch may follow the aligned stale target until that instruction
traps in Q102H. The trap has priority, and nothing from the predicted path
retires or makes a data request. Both buffers are hints:
a prediction whose target or direction differs from the resolved one (an
empty or overflowed stack, a buffer alias, a changed register target) is
redirected like any other mispredict, and neither buffer changes
architectural state. The core parameters `RAS_DEPTH` and `BTB_ENTRIES` size
them, and 0 removes either. The buffer clears itself in the first
`BTB_ENTRIES` clocks after reset and predicts nothing until then. Data requests are never speculative: a data request,
including any uncached device access, is presented only when no older
instruction can still trap, and a younger instruction behind a taken branch,
jump, or trap never produces one, whether or not it was fetched. A transfer
correctly predicted at fetch costs no clock, and one correctly predicted
statically, or whose fetch prediction was rejected, costs one; a
mispredicted transfer (an unpredicted taken transfer such as a forward
branch or JALR missing in the buffer, a predicted branch not taken, a
predicted target that differs, and MRET) costs two;
load-use and multiply-use cost one; a divide holds execute for two to 35
clocks depending on its operands ([core MAS](MAS.md#multiply-and-divide)).
A multiply is pipelined and issues every clock.
Retirement order, the observation record, `order`, and `minstret` are
independent of this timing: one observation per retirement or trap, in
program order, and no observation for discarded work.

Synchronous exceptions are precise: the faulting operation changes neither an
integer register nor memory, emits one trap observation, saves `mepc`,
`mcause`, and `mtval`, updates the machine interrupt-enable stack, and redirects
to direct-mode `mtvec`. Instruction/data access faults, instruction/load/store
misalignment, illegal instructions, `ECALL`, and `EBREAK` use architectural
causes 0 through 7 and 11 as applicable. `MRET` restores the machine
interrupt-enable stack and resumes at aligned `mepc`.

The bounded CSR set is `mstatus`, read-only `misa`, `mtvec`, `mscratch`,
`mepc`, `mcause`, `mtval`, `mcycle[h]`, `minstret[h]`, and the performance
monitor's `mcountinhibit`, `mhpmevent3..6`, and `mhpmcounter3..6[h]`. All six CSR
read/modify/write encodings are supported. Unsupported CSRs and writes to
`misa` are illegal. Because M is the only supported privilege, `mstatus.MPP`
is WARL with the sole legal value M: software cannot persist another encoding,
trap entry records M, and MRET leaves MPP=M while applying the MIE/MPIE stack.
The core is permanently in machine mode; it contains no
interrupt input, privilege transition, MMU, TLB, atomics, compressed,
floating-point, or speculative architectural effect.

CSRRS/CSRRC write intent depends on the encoded source register index, even
when a nonzero register contains zero. Immediate forms use their five-bit
encoded operand. CSRRW/CSRRWI always write. Reads return the old value;
counter writes replace only the selected half and take precedence over that
counter's automatic increment on the same edge. This engine carries no
Linux privilege policy.

`n2d_rv32i_program_smoke` is the first flat-memory composition. It adapts two
64-word instances of the common synchronous RAM to the instruction and data
response contracts. A host-only preload port writes owned program words while
the core is held in reset, and a stopped-core debug port reads the final data
signature. The wrapper rejects addresses outside its 256-byte memories. It is
a verification composition, not the nand2doom platform address map or a
replacement for the later cache and SDRAM system.

The [core MAS](MAS.md) owns the selected implementation and the [DV
plan](DV.md) maps this bounded subset to its independent model.

## Performance monitor

The core provides four programmable 64-bit event counters with the
[nand2linux PMON](../../nand2linux/pmon/HAS.md) CSR layout and event ID
scheme, reduced to machine mode. PMON only observes behavior; it never changes
backpressure, timing, or results. The implementation is
[`n2d_pmon`](../../../../src/nand2doom/rtl/core/n2d_pmon.sv).

| Registers | Addresses | Contract |
| --- | --- | --- |
| `mhpmcounter3..6` | B03..B06 / B83..B86 | Writable low/high halves, 64 bits each |
| `mhpmevent3..6` | 323..326 | Event ID from the table below; any other written value reads 0 |
| `mcountinhibit` | 320 | Writable mask `0x7d`: CY, IR, HPM3..6 |

There are no user/supervisor aliases, `mcounteren`, `mhpmevent` high halves,
counters 7..31, sampling interrupts, or privilege filters; those CSR addresses
are illegal like every other unsupported CSR. Counters, selectors and inhibit
bits reset to zero. CY and IR stop `mcycle` and `minstret`; HPM3..6 stop the
programmable counters. Each enabled counter adds one modulo 2^64 per clock in
which its selected event is asserted.

Counting follows nand2linux: an event is selected and inhibited by the
controls current in the cycle it occurs. CSR writes commit when the writer
retires. A counter-half write replaces that half, preserves the other half of
the up-to-date value, and drops that counter's event from the writer's cycle.
Inhibit and selector writes take effect from the next cycle, so a stopping
writer is counted and a resuming writer is not. A CSR instruction retires
architecturally when it commits in execute, so its own INSTRET and `minstret`
count use the controls of that edge. For timing, each counter registers its
selected event and adds it one clock later. CSR access is serialized behind
every older instruction, so a counter read observes every earlier retirement
and every earlier event of older instructions. Software takes a coherent group snapshot by
setting the group's inhibit bits, reading the stopped pairs, and restoring the
mask. [`n2d_pmon.h`](../../../../src/nand2doom/sw/n2d_pmon.h) is the
bare-metal accessor.

The core also publishes `pmon_events_o`, a registered 128-bit vector with one
bit per event ID showing the legal events of the previous clock, so a
simulation harness can count every event without firmware changes. The
platform supplies its event sources through `pmon_platform_events_i`, indexed
the same way; IDs owned by the core are generated inside it.

Event IDs 1..35 keep the nand2linux meaning; nand2doom-specific IDs start at 64.
Unsupported IDs (0 NONE, 7, 11, 20..28, 31, 35, 70..75 and every ID above 97)
read back as 0 when written. Events overlap: wait events are not an exclusive
cycle partition, and a CPI stack is derived by a priority classifier over
`pmon_events_o`, not by summing counters.

| ID | Name | Unit | Source | Definition |
| -- | -- | -- | -- | -- |
| 1 | CYCLES | clocks | core | Every clock |
| 2 | INSTRET | instructions | core | Every nontrap retirement, including counter writers |
| 3 | IFETCH_WAIT | clocks | core | Running, execute can take an instruction, and none is taken: none has arrived from fetch, or a redirect or trap discarded the fetched ones. Includes the refill clocks: one per Q101H redirect (83), two per mispredict (79) |
| 4 | DATA_HOLD | clocks | core | Accepted data request without its response (memory stage held) |
| 5 | LOAD_USE_HOLD | clocks | core | Execute stalled on a load result one stage ahead, outside a data hold |
| 6 | MULDIV_HOLD | clocks | core | Divider busy clocks (setup and iterations) |
| 8 | DATA_ADMISSION_HOLD | clocks | core | Data request held without `ready` |
| 9 | BRANCH_REDIRECT | occurrences | core | Retired taken branch, JAL or JALR, whether or not fetch predicted it |
| 10 | TRAP_ENTRY | occurrences | core | Trap observation (any cause) |
| 12 | ICACHE_DEMAND_ACCESS | occurrences | platform | I-cache lookup (hit or miss event) |
| 13 | ICACHE_DEMAND_MISS | occurrences | platform | I-cache miss event |
| 14 | ICACHE_REFILL | lines | platform | Error-free I-cache line response |
| 15 | DCACHE_READ_ACCESS | occurrences | platform | D-cache lookup for a load |
| 16 | DCACHE_READ_MISS | occurrences | platform | D-cache miss for a load |
| 17 | DCACHE_WRITE_MISS | occurrences | platform | D-cache miss for a store |
| 18 | DCACHE_REFILL | lines | platform | Error-free D-cache line read response, including prefetch responses |
| 19 | DCACHE_WRITEBACK | lines | platform | Accepted D-cache dirty-line write |
| 29 | MEM_FETCH_READ | lines | platform | Accepted I-cache line read |
| 30 | MEM_DATA_READ | lines | platform | Accepted D-cache line read, including prefetches |
| 32 | MEM_WRITE | lines | platform | Accepted line write from the D-cache or debug master |
| 33 | MEM_BACKPRESSURE | clocks | platform | Downstream memory request valid without `ready`, as in nand2linux; never arbitration contention |
| 34 | MEM_READ_SERVICE | clocks | platform | An accepted I or D line read awaits its response |
| 64 | DCACHE_WRITE_ACCESS | occurrences | platform | D-cache lookup for a store |
| 65 | UNCACHED_FB_STORE | occurrences | platform | Accepted framebuffer store |
| 66 | UNCACHED_MMIO_ACCESS | occurrences | platform | Any other accepted non-SDRAM data request |
| 67 | UNCACHED_WAIT | clocks | platform | Accepted non-SDRAM data request without its response |
| 68 | SYSTEM_SERIALIZE_HOLD | clocks | core | Serialized SYSTEM instruction or exception waiting for older instructions to drain, outside a data hold |
| 69 | MUL_USE_HOLD | clocks | core | Execute stalled on a multiply result one stage ahead |
| 76 | DEBUG_HALTED | clocks | core | Core halt acknowledged |
| 77 | MEM_MASTER_WAIT | clocks | platform | Any line master valid without `ready`: contention, waiting behind an outstanding transaction, or backpressure |
| 78 | BRANCH_PREDICT_TAKEN | occurrences | core | A slot enters execute predicted taken: from fetch (92) or by a Q101H static or return redirect |
| 79 | BRANCH_MISPREDICT | occurrences | core | A retired branch, JAL or JALR that leaves the fetched path: an unpredicted taken transfer, a predicted-taken branch that falls through, or a predicted transfer whose target was wrong; each costs two refill clocks |
| 80 | DCACHE_PREFETCH_ISSUE | occurrences | platform | D-cache next-line prefetch started ([memory MAS](../memory/MAS.md#next-line-prefetch)) |
| 81 | DCACHE_PREFETCH_USEFUL | occurrences | platform | D-cache miss refilled from the prefetch buffer |
| 82 | DCACHE_PREFETCH_DROP | lines | platform | Prefetched line dropped unused: discarded or failed response, replaced, dropped by a writeback of its line, or cleared by maintenance |
| 83 | IFETCH_PREDICT_BUBBLE | clocks | core | IFETCH_WAIT in the clock after a Q101H redirect that is not followed by a mispredict: a static or return prediction, or a rejected fetch prediction (93) |
| 84 | IFETCH_MISPREDICT_REFILL | clocks | core | IFETCH_WAIT in the clock a mispredict (79) redirects fetch and the clock after (two per mispredict; a wrong prediction's bubble is its first) |
| 85 | IFETCH_REDIRECT_REFILL | clocks | core | IFETCH_WAIT in the clock of any other late redirect (trap, MRET, resume) and the clock after |
| 86 | IFETCH_SUPPLY_WAIT | clocks | core | Any other IFETCH_WAIT while a fetch response is owed or a fetch request is not accepted: an I-cache miss or fill, including a stale wrong-path response |
| 87 | MEM_OWNER_FETCH | clocks | platform | The line transaction is an I-cache read, from its acceptance clock through its response clock |
| 88 | MEM_OWNER_DATA_READ | clocks | platform | Same span, a D-cache demand line read |
| 89 | MEM_OWNER_DATA_PREFETCH | clocks | platform | Same span, a D-cache next-line prefetch read |
| 90 | MEM_OWNER_DATA_WRITE | clocks | platform | Same span, a D-cache line write (writeback or maintenance) |
| 91 | MEM_OWNER_DEBUG | clocks | platform | Same span, a debug-master read or write |
| 92 | FETCH_PREDICT_TAKEN | occurrences | core | A slot enters execute with its fetch-BTB prediction accepted, so fetch already continued at the target (no refill clock) |
| 93 | FETCH_PREDICT_STALE | occurrences | core | A slot predicted taken at fetch enters execute with that prediction rejected (not a transfer, or a target Q101H can check that differs), so fetch is redirected (one refill clock) |
| 94 | DCACHE_WRITE_BUFFER_PENDING | clocks | platform | Displaced dirty line occupies the one-line buffer |
| 95 | DCACHE_WRITE_BUFFER_WAIT | clocks | platform | D-miss waits for buffer space or same-line drain |
| 96 | DCACHE_PREFETCH_DEFERRED | clocks | platform | Queued unoffered candidate exists but is not selected this clock (demand, maintenance or victim drain takes priority) |
| 97 | DCACHE_PREFETCH_CANCEL | candidates | platform | Queued unoffered intent canceled by same-line demand, replacement or maintenance |

IDs 70..72 (instruction prefetch) and 73..75 (SDRAM row hit, row miss,
refresh) are reserved for their owning blocks and are unsupported until those
blocks supply a source.

IDs 83..86 attribute IFETCH_WAIT to one cause per clock: they are mutually
exclusive, each implies IFETCH_WAIT, and an IFETCH_WAIT clock with none of
them is the unattributed remainder (no fetch owed or presented). A flush
records its cause for one clock, so the refill clocks follow the flush, not
the instruction latency. IDs 87..91 are exclusive: exactly one is set from a
line transaction's acceptance clock through its response clock, and none
coincides with MEM_BACKPRESSURE. Both groups only observe; an assertion
checks each group's exclusivity. Platform events are derived by
[`n2d_pmon_platform_events`](../../../../src/nand2doom/rtl/other/n2d_pmon_platform_events.sv)
inside `n2d_system` from the existing cache, line-memory and uncached
handshakes; compositions without the platform supply none. The downstream
memory request lies outside `n2d_system`, so MEM_BACKPRESSURE is reconstructed
from the one-outstanding [line-memory contract](../memory/HAS.md#memory-controller-and-sdram):
no line transaction is outstanding, some master is valid, and no master is
accepted. A controller that admits more than one outstanding transaction must
supply this event directly.

## Reset and debug behavior

Reset clears valid state and writable machine CSR state, forces the M-only
`mstatus.MPP` value, supplies boot PC `0x0000_0000`, and emits no request or
observation. Integer-register reset behavior comes from the shared contract.
Core and memory wrappers must use its transaction-epoch reset rule without a
nand2doom-specific response convention. The platform holds the processor
stopped until SDRAM initialization and an explicit host resume.

A halt request stops fetch and discards fetched instructions that have not
entered execute, without a side effect. Instructions already executing
complete, including an iterating divide, any memory operation, and any
redirect or trap they cause, so the core reaches a precise instruction
boundary. Core halt acknowledgement means every started operation has drained
and no instruction or data response is owed; the platform combines it with
the cache-maintenance completion defined by the [memory
architecture](../memory/HAS.md). Resume restarts from the preserved PC, which
is the `next_pc` of the last observation. While halted, `reset_pc_request_i`
selects `0x0000_0000` without changing registers or CSRs; a simultaneous
resume therefore fetches from the reset PC. A halt request withdrawn before
acknowledgement does not halt: the core continues from the architectural next
PC without acknowledging.

## Consumers and verification

The [platform](../platform/HAS.md) is the first system consumer. The register
file is the first block promoted to common after nand2doom and nand2linux
proved identical behavior. Complete-core or other block promotion requires separate
gates in the [shared boundary](../../riscv/ownership.md). Linux-only privilege
and translation never enter this composition.

Python models own instruction decode, arithmetic, architectural state, memory
effects, and the expected retirement stream. Focused Verilator tests cover the
register file, decoder/ALU, multiply/divide unit, control hazards, traps, and
held request/response behavior before the bounded program and compiled-C gates
defined by the platform. Randomized cases use an explicit printed seed.
