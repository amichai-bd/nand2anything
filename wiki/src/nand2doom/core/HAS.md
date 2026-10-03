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
  `mtvec`, `mepc`, `mcause`, `mtval`, `mscratch`, and readable cycle and
  retired-instruction counters. The six CSR read/modify/write encodings and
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
floating point, compressed instructions, multiple harts, branch prediction,
and speculative architectural side effects. Those exclusions cannot be
relaxed by a nand2linux consumer.

## External interfaces

The exact instruction/data handshake and base architectural observation record
are owned by the [shared boundary](../../riscv/ownership.md). nand2doom adds a
machine-trap adapter and debug control around them. Debug exposes halt request,
resume, reset-PC request, and halt acknowledgement; it does not alter or add
fields to the shared observation record. Machine CSR observations, when a test
needs them, are a separate nand2doom sideband keyed by the shared `order`.

All payloads remain stable under backpressure. Reset is synchronous and active
high at the core boundary; the platform synchronizes its release.

The register file is the promoted common
[`n2a_rv32_regfile`](../../../../src/common/rtl/n2a_rv32_regfile.sv),
instantiated directly by every Doom core (`n2d_rv32i_core_step`,
`n2d_rv32im_core`, and `n2d_rv32im_pipe`); nand2doom keeps no wrapper module
around it. The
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

The core directly consumes the common RV32 register file and retains the
shared one-outstanding instruction and data request/response ports. Loads and
stores publish the effective byte address plus aligned-word data and byte-lane
masks, making the boundary suitable for the later I/D caches without changing
architectural execution. `halt_request_i`, `reset_pc_request_i`, `resume_i`,
and `halt_ack_o` expose a precise instruction-boundary debug stop and restart.
An in-flight data operation drains before acknowledgement; reset cancels either
transaction epoch.

Synchronous exceptions are precise: the faulting operation changes neither an
integer register nor memory, emits one trap observation, saves `mepc`,
`mcause`, and `mtval`, updates the machine interrupt-enable stack, and redirects
to direct-mode `mtvec`. Instruction/data access faults, instruction/load/store
misalignment, illegal instructions, `ECALL`, and `EBREAK` use architectural
causes 0 through 7 and 11 as applicable. `MRET` restores the machine
interrupt-enable stack and resumes at aligned `mepc`.

The bounded CSR set is `mstatus`, read-only `misa`, `mtvec`, `mscratch`,
`mepc`, `mcause`, `mtval`, `mcycle[h]`, and `minstret[h]`. All six CSR
read/modify/write encodings are supported. Unsupported CSRs and writes to
`misa` are illegal. Because M is the only supported privilege, `mstatus.MPP`
is WARL with the sole legal value M: software cannot persist another encoding,
trap entry records M, and MRET leaves MPP=M while applying the MIE/MPIE stack.
The core is permanently in machine mode; it contains no
interrupt input, privilege transition, MMU, TLB, atomics, compressed,
floating-point, or speculative execution.

CSRRS/CSRRC write intent depends on the encoded source register index, even
when a nonzero register contains zero. Immediate forms use their five-bit
encoded operand. CSRRW/CSRRWI always write. Reads return the old value;
counter writes replace only the selected half and take precedence over that
counter's automatic increment on the same edge. This engine carries no
Linux privilege policy.

The six-stage pipelined implementation `n2d_rv32im_pipe` implements the same
RV32IM machine-mode contract behind an identical port list and identical
observation, trap, CSR, and debug semantics, so it can replace
`n2d_rv32im_core` by a file swap. The platform still instantiates
`n2d_rv32im_core`; the pipeline is verified standalone against the same
independent model. Its externally visible differences are limited to timing:

- It keeps one instruction request and one data request outstanding at a
  time, but uses the pipelined request extension of the [memory
  architecture](../memory/HAS.md) and the [shared boundary](../../riscv/ownership.md):
  the next request on a port may be accepted on the edge that samples the
  previous response, and an instruction and a data transaction may be
  outstanding together. An unaccepted instruction request may be withdrawn,
  or its address changed, by a redirect, trap, halt, or resume. A data
  request, once presented, is held until accepted.
- Instruction requests are speculative along the predicted (sequential)
  path and may be discarded; data requests are never speculative. A data
  request, including any uncached device access, is issued only when every
  older instruction can no longer trap.
- A halt request stops new fetches and discards fetched instructions that
  have not entered execute. Instructions already in execute or later
  complete, including an iterating divide and any memory operation. Halt is
  acknowledged only when nothing is in flight and no fetch response is owed.
  The resume PC is the `next_pc` of the last observation, so a redirect or
  trap during the drain is honored exactly.

Retirement order, the observation record, `order`, `minstret`, and trap
precision are unchanged: one observation per retirement or trap, in program
order, with no observation for discarded work.

`n2d_rv32i_program_smoke` is the first flat-memory composition. It adapts two
64-word instances of the common synchronous RAM to the instruction and data
response contracts. A host-only preload port writes owned program words while
the core is held in reset, and a stopped-core debug port reads the final data
signature. The wrapper rejects addresses outside its 256-byte memories. It is
a verification composition, not the nand2doom platform address map or a
replacement for the later cache and SDRAM system.

The [core MAS](MAS.md) owns the selected implementation and the [DV
plan](DV.md) maps this bounded subset to its independent model.

## Reset and debug behavior

Reset clears valid state and writable machine CSR state, forces the M-only
`mstatus.MPP` value, supplies boot PC `0x0000_0000`, and emits no request or
observation. Integer-register reset behavior comes from the shared contract.
Core and memory wrappers must use its transaction-epoch reset rule without a
nand2doom-specific response convention. The platform holds the processor
stopped until SDRAM initialization and an explicit host resume.

A halt request stops fetch, completes or cancels younger work without a side
effect, drains the current memory operation, and reaches a precise instruction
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
