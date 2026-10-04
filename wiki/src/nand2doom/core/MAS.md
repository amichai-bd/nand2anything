# nand2doom RV32 core-slice microarchitecture

## Register file

Both Doom cores instantiate the common `n2a_rv32_regfile` directly as
`u_register_file`; there is no nand2doom wrapper, so no state, bypass, reset
adaptation, clock logic, or project policy sits between the cores and the
common storage. The [common HAS](../../common/riscv/HAS.md) owns observable
behavior and the [common MAS](../../common/riscv/MAS.md) owns storage and
assertions.

The register-file interface uses explicit five-bit register indices and 32-bit data:

| Port | Direction | Width | Meaning |
| --- | --- | ---: | --- |
| `clk_i` | input | 1 | 25 MHz functional clock. |
| `rst_i` | input | 1 | Synchronous active-high reset. |
| `read_a_index_i`, `read_b_index_i` | input | 5 each | Independent combinational source indices. |
| `read_a_data_o`, `read_b_data_o` | output | 32 each | Current architectural source values. |
| `write_enable_i` | input | 1 | Enables one destination update on the rising edge. |
| `write_index_i` | input | 5 | Synchronous destination index. |
| `write_data_i` | input | 32 | Synchronous destination value. |

Reset priority, `x0`, and old-before-edge/new-after-edge semantics remain
unchanged through this transparent wrapper.

## Invalid and unknown inputs

The wrapper adds no input handling. The common contract defines valid indices
and unknown-input behavior.

## Verification obligations

The [DV plan](DV.md) runs the common public-port oracle against this wrapper,
proving that promotion did not change the nand2doom boundary. Decode,
execution, forwarding, retirement, memories, and instruction behavior remain
outside this block.

## Combinational decode/ALU implementation

`n2d_rv32i_decode_alu` implements the bounded computational subset in the
[core HAS](HAS.md). It has no clock, reset, stored state, package dependency,
or register-file instance. One total `always_comb` process extracts the
instruction fields, validates the opcode/function combination, performs the
selected operation, and drives every output on every path.

| Port | Direction | Width | Meaning |
| --- | --- | ---: | --- |
| `instruction_i` | input | 32 | Candidate RV32 instruction bits. |
| `rs1_data_i`, `rs2_data_i` | input | 32 each | Current register-file operand values. |
| `rs1_index_o`, `rs2_index_o`, `rd_index_o` | output | 5 each | Raw instruction fields, including for illegal encodings. |
| `rs1_read_o`, `rs2_read_o` | output | 1 each | Legal instruction operand-use controls. |
| `rd_write_o` | output | 1 | Legal destination write intent, suppressed when `rd_index_o` is zero. |
| `immediate_o` | output | 32 | Sign-extended I-immediate for legal `OP-IMM`; zero otherwise. |
| `alu_result_o` | output | 32 | Selected 32-bit result; zero for illegal input. |
| `illegal_o` | output | 1 | One for every encoding outside the implemented subset. |

### Operation table

| Opcode | Legal functions |
| --- | --- |
| `OP` (`0110011`) | ADD, SUB, SLL, SLT, SLTU, XOR, SRL, SRA, OR, AND with their standard `funct3`/`funct7` pairs. |
| `OP-IMM` (`0010011`) | ADDI, SLTI, SLTIU, XORI, ORI, ANDI; SLLI/SRLI require `funct7=0000000`, and SRAI requires `funct7=0100000`. |

Addition and subtraction discard carry outside bit 31. Logical and arithmetic
right shifts use only the five-bit architectural shift amount. Signed compare
and arithmetic shift explicitly cast the 32-bit operand; unsigned compare and
logical shifts retain bit-vector interpretation. The I-immediate is sign
extended before arithmetic, comparison, or logical use.

The decoder rejects every other opcode, every reserved `OP` function pair,
RV32M `funct7=0000001`, and reserved shift-immediate high bits. On rejection,
both read-use controls and destination-write intent are zero, as are the
published immediate and result. Raw index fields remain mechanical instruction
fields so diagnostics can identify the rejected encoding.

The common assertion vocabulary is clock-sampled and therefore does not fit
this clockless slice. Exhaustive function-space and unsupported-opcode checks
in the [DV plan](DV.md) provide the useful failure localization without adding
a non-architectural clock solely for assertions.

## Composed RV32I step engine

`n2d_rv32i_core_step` is a non-pipelined controller around the existing
register file and decode/ALU. Its synchronous active-high reset clears the
register file, sets the PC and observation order to zero, cancels pending
transactions, and emits no observation. `enable_i` gates new instruction and
data requests; it does not create a clock domain.

The controller advances through request, response, execute, and optional data
response states. It permits one instruction or data transaction at a time,
holds request payloads stable until acceptance, and never accepts a response
in the request-acceptance cycle. Arithmetic and branch instructions retire
from execute. `LW` and `SW` retire only after the data response. Register and
memory effects occur at that same retirement boundary, and the full
observation record contains zero in every field without an architectural
effect.

The local control extension implements `BEQ`, `BNE`, `BLT`, `BGE`, `BLTU`,
and `BGEU`, with the standard sign-extended B immediate. It implements only
word load/store encodings (`funct3=010`) with the standard I/S immediate and
four active byte lanes. A taken branch target must be four-byte aligned, and
every word-data address must be four-byte aligned. Faults produce exactly one
trap observation with the cause/value from the shared contract and enter a
halted state. There is no trap adapter or redirect policy in this bounded
slice.

## Flat-memory smoke composition

`n2d_rv32i_program_smoke` contains separate 64-by-32 instruction and data
instances of `n2a_sync_ram`. Each accepted core request addresses a word in
the selected RAM; registered RAM data and a one-cycle response-valid pulse are
presented in the following cycle. The adapter reports an access error for a
non-word-aligned address or any byte address at or above 256.

While reset is asserted and `run_i` is low, the program write port initializes
the instruction RAM. The optional data write port initializes data RAM. When
`run_i` is low, the debug data address selects one data word and its registered
read result appears after the next rising edge. Host ports and the core are not
arbitrated: verification keeps host writes and `run_i` mutually exclusive.

## RV32IM product core

`n2d_rv32im_core` is an in-order, non-pipelined controller with six states:
instruction request, instruction response, execute, divide, data response,
and debug halted. It keeps at most one transaction outstanding. Request payloads are
pure functions of registered architectural state and remain stable while
backpressured. Responses are consumed only in their matching response state.
The core reuses `n2d_rv32i_decode_alu` for every base OP/OP-IMM result and
adds only the M-extension operation path plus the remaining control classes.

Most instructions execute and retire in the execute state. Loads and stores
latch their function, destination, effective byte address, aligned bus write
data, lane mask, and next PC, then retire only on a successful data response.
The register-file write enable is asserted only on the same edge as ordinary
retirement. A trap response never enables that write and never reports a
memory effect. `order` counts both ordinary and trap observations;
`minstret` counts only ordinary retirement; `mcycle` advances on every
non-reset clock. The `mcountinhibit` CY and IR bits stop them, sampled before
the writer's own edge. A CSR write to either half overrides that counter's increment
on the writing edge and preserves the other half. CSR write qualification
tests the encoded five-bit source, not the register value, so a zero-valued
ordinary register still requests CSRRS/CSRRC writes.

RV32M multiplication uses direct 32-by-32 arithmetic at the 25 MHz target.
`MULH`, `MULHSU`, and `MULHU` form the explicitly signed/unsigned 64-bit product
before selecting the high word. DIV/DIVU/REM/REMU share a restoring divider:
execute captures unsigned operand magnitudes, 32 divide cycles compute one
quotient bit per cycle, and execute then retires the sign-corrected result.
No destination write, observation, or bus request occurs during those divide
cycles. Halt waits for that retirement; reset cancels the operation. This adds
33 clocks relative to ordinary execute retirement without changing interfaces.
Divide-by-zero returns all ones for quotient and the dividend
for remainder. Signed `0x80000000 / -1` returns `0x80000000` with zero
remainder. Shift amounts use only five bits.

The little-endian load path selects a byte or halfword from the returned
aligned bus word and sign- or zero-extends it. The store path shifts the source
into the addressed byte lanes. Halfword and word natural alignment is checked
before issuing a request; taken branch and jump targets must be four-byte
aligned because compressed instructions are absent.

Machine traps are handled inside the same sequential retirement controller.
Direct-mode `mtvec` is masked to four-byte alignment; `mepc` is likewise
aligned on CSR writes. Trap entry saves the faulting PC/cause/value, copies
`mstatus.MIE` to `MPIE`, clears `MIE`, emits one observation, and redirects.
`mstatus.MPP` is reset, read, written, trapped, and returned as M because no
lower privilege is implemented; writes requesting another value are coerced
by this WARL field. `MRET` restores `MIE`, sets `MPIE`, preserves MPP=M, and
retires normally. Debug halt requests stop new fetches and are acknowledged
only in the halted state after any data response retires. While halted,
`reset_pc_request_i` writes zero to the preserved PC without disturbing any
other architectural state; resume fetches from that selected PC.

## Performance monitor implementation

`n2d_pmon` is instantiated inside `n2d_rv32im_core` and owns the four
programmable counters, their selectors and `mcountinhibit` in one packed
register. The core keeps `mcycle` and `minstret` and takes only the CY and IR
inhibit bits back from it. The core's CSR decode forwards any address it does
not own to the PMON, which returns a hit flag and read data combinationally
from the instruction's CSR field. A legal CSR write commits to the PMON on the
execute-state retirement edge, the same edge as every other CSR write.

Events travel as one 128-bit vector indexed by event ID. The core drives its
own IDs from state-machine conditions (fetch/data waits, divide state,
retirement record next-state, taken control transfer, halted state) and ORs in
`pmon_platform_events_i`. Each counter registers one pending bit, the
selected and non-inhibited event of the current clock, and adds it on the next
edge. The flop between the event sources and the 64-bit adders keeps the
cache and memory handshake paths off the counter carry chain. A counter-half
write clears that counter's pending bit and writes over the half of the value
that already includes the previous pending increment, which reproduces
nand2linux counter values one edge later. A separate register holds all legal
events for `pmon_events_o`; synthesis removes it when nothing observes it.

`n2d_pmon_platform_events`, instantiated in `n2d_system`, derives the platform
IDs combinationally from the I-cache and D-cache hit/miss pulses, the
line-request and line-response handshakes, the uncached address decode, and
the uncached owner register. Four flops track what those pulses lack: whether
the D-cache request in flight is a store, whether an I or D line read is
outstanding, and whether any line transaction is outstanding. The last one
mirrors the arbiter's busy state from its public accept and response edges,
which turns master-side signals into the downstream valid-and-not-ready
condition of MEM_BACKPRESSURE. MEM_MASTER_WAIT keeps the master-side wait.
The caches and arbiter are not modified. `n2d_cached_rv32im` ties the platform input to zero.
