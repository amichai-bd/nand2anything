# RISC-V execution ownership boundary

## Purpose and status

This page owns the cross-project architectural boundary between nand2doom and
nand2linux. It defines a **shared-candidate** RV32IM execution contract and its
architectural observation interface. Shared-candidate means both projects may
consume the contract; it does not mean the RTL is already in `src/common/`.

An implementation remains project-owned while it has only one real consumer.
A block moves to common only through the promotion gates below; the RV32
register file is the first completed promotion. The
[nand2doom core](../nand2doom/core/HAS.md) owns its machine-mode composition;
the [nand2linux platform](../nand2linux/platform/HAS.md) owns privilege,
translation, devices, and boot. Those project pages link this contract rather
than restating it.

## Independent Linux execution

Under #60, nand2linux adapts the owner-authorized Linux source Linux pipeline and
no longer consumes the Doom execution datapath. This is a project-owned
replacement, not common promotion. The request/response and base observation
interfaces below remain the Doom shared-candidate contract and the isolated
nand2linux flat-bus fixture contract; they do not mandate the Linux pipeline's
internal stage timing. The Linux platform HAS/MAS owns its explicit pipeline,
privilege, memory and retirement ports. Both projects still consume the common
register file, with Linux forwarding outside common storage.

## Shared-candidate RV32IM contract

The end-state candidate is a single-hart, little-endian, 32-bit integer
execution engine implementing RV32I and all eight RV32M operations. Delivery is
staged: #11 establishes the register-file semantics, #25 adds the first
decode/ALU slice, #26 proves a bounded RV32I program, and #29 completes RV32IM.

The neutral architectural rules are:

- XLEN is 32. There are 32 integer registers; `x0` always reads zero and
  ignores writes. For deterministic reset and DV, `x1` through `x31` reset to
  zero.
- RV32I arithmetic, logical, shift, compare, branch, jump, load, and store
  behavior follows the ISA. Naturally aligned accesses are required by the
  initial contract; a misaligned operation reports a synchronous exception and
  has no partial register or memory effect.
- `MUL`, `MULH`, `MULHSU`, `MULHU`, `DIV`, `DIVU`, `REM`, and `REMU` follow
  architectural signedness, divide-by-zero, and signed-overflow rules. A
  multi-cycle unit may stall but produces no partial result or duplicate
  observation event.
- Effects are in program order. The candidate permits at most one outstanding
  instruction request and one outstanding data request. It has no speculative
  architectural side effects.
- Illegal instructions, instruction/data access errors, misalignment,
  `ecall`, and `ebreak` produce a precise synchronous-exception request before
  any effect from the faulting instruction. Project policy decides the final
  architectural cause, trap state, target privilege, and redirect PC.
- The project holds a 32-bit boot PC stable while reset is asserted; the
  candidate samples it on the first rising edge with reset low. The candidate
  owns no reset vector, physical address map, cacheability rule, firmware
  convention, or ABI.

Atomics, compressed, floating-point, vector, privilege modes and CSRs, external
interrupt controllers, an MMU, page-table walking, TLBs, caches, debug
transport, and devices are outside this shared-candidate contract. A project
may wrap or extend it without changing the base behavior.

### First register-file slice

#11 implements two five-bit combinational read indices and data outputs plus
one synchronous write port (`write_enable`, five-bit destination, 32-bit data).
Index zero always reads zero and a write to it has no effect. Indices 1-31 read
the current registered value. A write becomes visible after its active rising
edge; reads before that edge return the old value and there is no pre-edge
write-through bypass. Synchronous active-high reset has priority over write and
sets registers 1-31 to zero. The five-bit interface admits no out-of-range
index; unknown-value checking may be an assertion aid but is not the behavioral
oracle in Verilator's two-state flow.

## Request and response boundary

All interfaces use the 25 MHz functional clock and synchronous active-high
reset. A request payload remains stable from `valid` assertion through the
edge where `ready` accepts it. A request is accepted only on a rising edge with
reset low and both request `valid` and `ready` high. Each port has at most one
outstanding request and accepts no next request until the current transaction
completes or reset cancels it.

Instruction and data responses have no `ready` because the candidate is always
able to sample a response for its pending request. Their exact accounting is:

- a responder must not assert response `valid` in the cycle in which the
  request is accepted; the earliest permitted response pulse is the following
  clock cycle;
- response `valid` is exactly one clock cycle wide, and its data/error payload
  is valid for that pulse; it is never held or repeated awaiting acceptance;
- every accepted request receives exactly one response pulse unless reset
  cancels it, and a response pulse is illegal when that port has no pending
  request; and
- the candidate samples the pulse on its rising edge and clears the pending
  state on that same edge.

Reset starts a new transaction epoch. On a rising edge with reset high, both
candidate and responder cancel every accepted request that has not yet produced
its response pulse. Request and response `valid` are low while reset is high,
and no response from the old epoch may appear after reset is released. A cache,
translator, arbiter, or physical-memory adapter may need to drain an internal
operation after reset, but it discards that completion instead of publishing a
stale response. Reset therefore wins over completion and removes any ambiguity
between an old response and the first request of the new epoch. Reset emits no
architectural observation.

| Port | Candidate output | Candidate input | Required behavior |
| --- | --- | --- | --- |
| Instruction | request `valid`, 32-bit byte address | request `ready`; then one-cycle response `valid`, 32-bit instruction, access-error flag | Address is four-byte aligned. The response follows the latency, pulse, pending, and reset-epoch rules above. |
| Data | request `valid`, read/write, 32-bit byte address, 32-bit write data, four byte enables | request `ready`; then one-cycle response `valid`, 32-bit read data, access-error flag | Loads and stores both receive completion under the same latency, pulse, pending, and reset-epoch rules. |
| Exception | `valid`, faulting PC/instruction, four-bit reason and 32-bit proposed trap value | `ready`, 32-bit architectural cause/trap value, and 32-bit redirect PC | Payload is held until accepted. The project applies its trap policy; the candidate then reports one trap observation with the returned cause, trap value, and redirect. |

The exception reason encoding is candidate-local: 0 instruction-address
misaligned, 1 instruction access fault, 2 illegal instruction, 3 breakpoint,
4 load-address misaligned, 5 load access fault, 6 store-address misaligned,
7 store access fault, and 8 environment call. The project maps reason 8 to the
architectural environment-call cause for its current privilege. For a fetch
fault the observation `insn` is zero; otherwise it is the faulting instruction.
The proposed trap value is the faulting address for address/access faults, the
instruction bits for an illegal instruction, and zero for breakpoint or
environment call. Project policy may replace it when accepting the request.

A project may place caches, translation, arbitration, or error synthesis after
these ports. Such wrappers preserve accepted-request accounting and must not
change instruction or data effects observed at retirement.

## Architectural retirement interface

Python DV consumes one project-neutral retirement/exception observation
record. `valid` pulses once for each completed architectural step: either one
retired instruction (`trap=0`) or one precise synchronous exception
(`trap=1`). `order` increments
for every valid observation and is a DV sequence number, not the architectural
`minstret` CSR. Squashed or stalled work emits no record.

| Field | Width | Contract |
| --- | ---: | --- |
| `valid` | 1 | This cycle contains one complete observation. |
| `order` | 64 | Monotonic zero-based observation sequence with no gaps or duplicates. |
| `pc` / `insn` / `next_pc` | 32 each | Instruction address and bits, then the next PC selected after normal execution or project trap policy. |
| `rd_addr` / `rd_wen` / `rd_wdata` | 5 / 1 / 32 | Committed integer-register write. `rd_wen` is zero for `x0` and for traps. |
| `mem_valid` / `mem_write` | 1 / 1 | A completed architectural load or store and its direction. Both are zero for a trap. |
| `mem_addr` | 32 | Byte address of the completed memory effect. |
| `mem_rdata` / `mem_wdata` | 32 each | Aligned bus word containing the load result or store payload. |
| `mem_rmask` / `mem_wmask` | 4 each | Active byte lanes for the load or store; unused masks are zero. |
| `trap` / `cause` / `tval` | 1 / 32 / 32 | Precise synchronous-exception indication and architectural cause/value; zero on ordinary retirement. |

Fields without an effect are zero so independent scoreboards do not inherit
pipeline-private state. A consumer of this candidate may publish a separate observation sideband
for privilege, CSR, interrupt, atomics, and translation, keyed by the same
`order`. That sideband must not alter the base record. nand2doom may similarly
observe machine CSRs outside this record.

## Project ownership

| Concern | nand2doom | nand2linux |
| --- | --- | --- |
| Base execution and observation | Consumes the common register file; first implementation of later candidate slices; #29 completes RV32IM. | Consumes the common register file; owns one independently adapted Linux pipeline under #60; later promotions remain per block. |
| Boot PC and address map | Boot PC `0x0000_0000`; Doom physical map and cacheability. | nand2linux reset vector and declarative platform map. |
| Privilege and traps | Machine mode and the bounded machine CSR/trap policy in the core HAS. | M/S/U privilege, delegation, full Linux CSR/trap/return policy. |
| ISA extensions | RV32IM only for the Doom milestone. | RV32A, Zicsr, and Zifencei in the project-owned Linux pipeline; no common promotion. |
| Translation | Physical addresses only; no MMU, page tables, or TLB. | Sv32 page-table walking and permission/fault policy; optional TLBs behind identical behavior. |
| Memory system | Project I/D caches, memory controller, SDRAM, framebuffer, and debug coherence. | Flat simulation RAM first; later Linux-owned cache/SDRAM evaluation. |
| Interrupts and devices | Polled PS/2 and Doom platform devices; asynchronous CPU interrupts are not required initially. | CLINT, PLIC, 16550, Linux devices, firmware, and boot policy. |
| Debug | Doom precise halt/resume and host peek/poke policy. | Simulation console and later project-specific debug policy. |

No nand2linux requirement may enter the nand2doom candidate merely to avoid a
wrapper. No nand2doom address, cache, framebuffer, or debug rule may enter the
nand2linux platform.

## Promotion gates

Promotion is per block, never for an aspirational whole core. An implementation
moves into `src/common/rtl/` only when all of these are true:

1. A first project has warning-clean focused Python/Verilator behavior tests.
2. A second real project consumes that exact behavior without copying the RTL,
   and its own bounded test passes.
3. Both owning project specifications agree on widths, reset, cycle timing,
   errors, and observation semantics; project policy remains in thin wrappers.
4. A dedicated promotion issue creates or updates
   `wiki/src/common/riscv/HAS.md` and `MAS.md`, moves one implementation with
   compatible provenance, runs the common test and both consumer regressions,
   and removes the project-local duplicate.

#17 is the second-consumer proof for the #11 register-file slice. #21 promotes
that proven implementation and contract to
[`src/common/rtl/`](../../../src/common/rtl/). ALU,
decode, control, load/store, M-unit, trap adapters, and complete-core RTL each
need their own second-consumer evidence and promotion issue.

## Implementable dependency order

1. #11 implemented the nand2doom-owned register file against the reset, `x0`,
   port, and same-cycle semantics above.
2. #17 instantiated it as a nand2linux consumer without copying it; #21 then
   promoted only the proven register file. #25 independently implements the
   nand2doom RV32I decode/ALU slice.
3. #26 follows #11/#25 and composes the request/response and observation
   contracts above for one generated RV32I program.
4. #27 follows #17/#21/#26 and consumes the promoted register file plus the
   staged execution boundary in a flat-RAM nand2linux shell; privilege, MMU,
   devices, and Linux boot remain out of scope.
5. #29 follows #26/#28 and completes nand2doom RV32IM while retaining the same
   base ports and observation record. Later nand2linux issues add
   project-owned policy and request separate promotion only for behavior
   proven identical.

#28 remains the nand2doom platform authority; it does not make Linux a Doom
requirement. The historical [nand2linux migration manifest](../nand2linux/history/migration.md)
owns the later Linux sequence and provenance decisions.
