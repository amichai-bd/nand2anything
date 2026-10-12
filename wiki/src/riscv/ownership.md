# RISC-V execution ownership boundary

Owns a **shared-candidate** RV32IM contract and observation record that
nand2doom and nand2linux may consume (not RTL in `src/common/`), and per-block
promotion gates. The [nand2doom core](../nand2doom/core/HAS.md) implements the
candidate; the [nand2linux platform](../nand2linux/platform/HAS.md) owns its
own pipeline (adapted from the owner-authored baseline), privilege,
translation, devices and boot, and is not bound to the port timing below.

## Shared-candidate RV32IM contract

Single hart, little-endian, RV32I plus all eight RV32M operations.

- 32 registers; `x0` reads zero and ignores writes; `x1`-`x31` reset to zero.
- RV32I follows the ISA; a misaligned access raises a synchronous exception
  with no partial effect.
- The eight M operations follow signedness, divide-by-zero and overflow rules;
  a multi-cycle unit may stall but gives no partial or duplicate result.
- Effects in program order; at most one outstanding instruction and one data
  request; no speculative side effects.
- Illegal instruction, access errors, misalignment, `ecall` and `ebreak`
  request a precise exception before any effect of the faulting instruction;
  project policy decides cause, trap state, privilege and redirect.
- The project holds a 32-bit boot PC stable during reset; the candidate samples
  it on the first rising edge with reset low. The candidate owns no reset
  vector, address map, cacheability, firmware convention or ABI.

Outside it: atomics, compressed, FP, vector, privilege and CSRs, interrupt
controllers, MMU, TLBs, caches, debug transport and devices; projects may wrap
or extend without changing base behavior.

## Request and response boundary

25 MHz clock, synchronous active-high reset.

- A request payload is stable from `valid` until accepted (rising edge, reset
  low, `valid` and `ready`). One outstanding request per port; it completes on
  the edge sampling its response, where the next may be accepted.
- Responses have no `ready`: earliest the cycle after acceptance, exactly one
  cycle long, exactly one per accepted request, illegal with nothing pending.
  Under the n2d extension (acceptance on the sampling edge) `valid` may stay
  high, each edge a distinct completion, and acceptance beats clearing pending.
- Reset starts a new epoch: unanswered requests are cancelled, `valid`s are low
  in reset, no old-epoch response appears afterwards (adapters discard drained
  completions), and no observation is emitted.

| Port | Candidate output | Candidate input | Behavior |
| --- | --- | --- | --- |
| Instruction | `valid`, 32-bit byte address (4-aligned) | `ready`; response `valid`, 32-bit instruction, access error | Rules above. |
| Data | `valid`, read/write, 32-bit address, 32-bit write data, 4 byte enables | `ready`; response `valid`, 32-bit read data, access error | Loads and stores both complete. |
| Exception | `valid`, faulting PC/instruction, 4-bit reason, 32-bit proposed trap value | `ready`, 32-bit cause/trap value, 32-bit redirect PC | Payload held until accepted; then one trap observation with the returned values. |

Reasons: 0 instruction-address misaligned, 1 instruction access fault, 2
illegal instruction, 3 breakpoint, 4 load-address misaligned, 5 load access
fault, 6 store-address misaligned, 7 store access fault, 8 environment call
(project maps it by privilege). `insn` is zero for a fetch fault. The proposed
value is the faulting address, the instruction (illegal) or zero (breakpoint,
ecall). Wrappers behind the ports preserve accounting and retired effects.

## Architectural retirement interface

One record per completed step: a retired instruction (`trap=0`) or a precise
exception (`trap=1`). Squashed or stalled work emits nothing. Fields without an
effect are zero.

| Field | Width | Contract |
| --- | ---: | --- |
| `valid` | 1 | One complete observation this cycle. |
| `order` | 64 | Zero-based, gap- and duplicate-free DV sequence (not `minstret`). |
| `pc` / `insn` / `next_pc` | 32 each | Address, bits, next PC after execution or trap policy. |
| `rd_addr` / `rd_wen` / `rd_wdata` | 5 / 1 / 32 | Committed write; `rd_wen` zero for `x0` and traps. |
| `mem_valid` / `mem_write` | 1 / 1 | Completed load or store and direction; zero for traps. |
| `mem_addr` | 32 | Byte address. |
| `mem_rdata` / `mem_wdata` | 32 each | Aligned bus word of the load result or store payload. |
| `mem_rmask` / `mem_wmask` | 4 each | Active lanes; unused masks zero. |
| `trap` / `cause` / `tval` | 1 / 32 / 32 | Exception flag and architectural cause/value; zero otherwise. |

Projects may add a sideband keyed by `order`; the base record never changes.

## Project ownership

| Concern | nand2doom | nand2linux |
| --- | --- | --- |
| Base execution | Common register file; RV32IM candidate. | Own pipeline, forwarding `n2l_regfile`; DV wrapper uses the common register file. |
| Boot, map | Boot PC `0x0000_0000`; Doom map. | Linux reset vector, declarative map. |
| Privilege, ISA | Machine mode, bounded CSRs; RV32IM only. | M/S/U, delegation; RV32A, Zicsr, Zifencei (not promoted). |
| Translation, memory | Physical only; Doom caches, SDRAM, framebuffer. | Sv32, optional TLBs; Linux caches and SDRAM. |
| Devices, debug | Polled PS/2, Doom devices; precise halt/resume, peek/poke. | CLINT, PLIC, 16550, firmware; console, host bridge. |
| Port timing extension | One-edge cache hits and acceptance on the response-sampling edge; instruction requests may be withdrawn before acceptance, data requests may not ([core HAS](../nand2doom/core/HAS.md#pipelined-memory-handshake)). | Linux platform HAS/MAS. |

Neither project's requirements enter the other's design to avoid a wrapper.

## Promotion gates

Promotion is per block, never a whole core. A block moves to `src/common/rtl/`
only when:

1. a first project has warning-clean focused Python/Verilator tests;
2. a second real project consumes the exact behavior without copying and its
   bounded test passes;
3. both project specs agree on widths, reset, timing, errors and observation,
   with policy in thin wrappers;
4. one change creates or updates `wiki/src/common/riscv/HAS.md`, moves one
   implementation with compatible provenance, runs the common test and both
   consumer regressions, and removes the project duplicate.

Only the [RV32 register file](../common/riscv/HAS.md) is promoted; ALU, decode, control, load/store,
M-unit, trap adapters and complete cores each need second-consumer evidence.
