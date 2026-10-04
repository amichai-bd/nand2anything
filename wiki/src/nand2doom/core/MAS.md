# nand2doom RV32 core-slice microarchitecture

## Register file

Every Doom core instantiates the common `n2a_rv32_regfile` directly as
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
non-reset clock. A CSR write to either half overrides that counter's increment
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

## Six-stage pipelined core

`n2d_rv32im_pipe` is an in-order, single-issue pipeline modeled on the
nand2linux Q100H..Q105H stage structure, reduced to machine-mode RV32IM: no
MMU, TLB, privilege modes, interrupts, atomics, or replay. Its ports and
architectural behavior are those of `n2d_rv32im_core` in the [core
HAS](HAS.md); this section owns its decomposition and timing.

| Stage | Module | Responsibility |
| --- | --- | --- |
| Q100H | `n2d_if` | Fetch PC; one instruction request when the queue has room. |
| Q101H | `n2d_if` | Two-entry instruction queue and response bypass; fetch epoch. |
| Q102H | `n2d_dec`, `n2d_exe`, `n2d_csr`, `n2d_muldiv` | Decode, register read and forwarding, ALU through `n2d_rv32i_decode_alu`, branch/jump/MRET resolution, effective address, data request, multiply issue, divide, serialized SYSTEM work. |
| Q103H | `n2d_ma`, `n2d_muldiv` | Data response, load lane select and extension, data-access trap; registered multiply operands feed the multiplier. |
| Q104H | `n2d_muldiv` | Registered result; registered multiply product and its word select. |
| Q105H | `n2d_wb` | Register-file write and the registered observation record. |

`n2d_ctrl` owns every valid, stall, flush, redirect, and halt decision;
the datapath modules own values. `n2d_core_pkg` holds the stage records:
the fetch slot, the Q102H decode, the Q103H record, and the Q104H/Q105H
retirement record whose fields are the observation fields. The top level
registers all stage records with one canonical register macro and
instantiates the common `n2a_rv32_regfile` as `u_register_file`.

### Fetch and instruction queue

`n2d_if` issues a word request from the fetch PC and advances it by four on
acceptance. A response is the head of the Q101H slot directly when the queue
is empty, so a hit accepted on one edge is in Q102H on the next; otherwise it
enters the queue. Responses have no ready, so a new request is issued only when
no response is owed (or the owed one arrives on this edge) and at most one
queue entry will remain occupied after this edge without counting on a later
take. That rule keeps one instruction per cycle with one-edge hits and makes
overflow impossible. Every flush (Q102H redirect, Q103H trap, halt entry,
resume) empties the queue and flips a one-bit fetch epoch; a response whose
recorded epoch differs is dropped. One bit suffices because a second
redirect needs a current-epoch instruction, which cannot arrive before the
single owed stale response. A request is suppressed in the cycle of a flush,
so a redirect never spends the outstanding slot on the wrong path.

### Forwarding and hazards

Q102H reads the register file and forwards the newest in-flight value: Q103H
results formed in Q102H (ALU, link, upper immediate, CSR read, divide), then
Q104H, then Q105H. The Q105H path is required because the common register
file has no write-through. A multiply's Q104H record carries no result; the
pipeline substitutes the selected word of the `n2d_muldiv` product register
before Q104H forwarding and before the record moves to Q105H.

| Hazard | Condition | Cost |
| --- | --- | --- |
| Load-use / MUL-use | A Q102H source is the destination of a Q103H load or multiply. | One bubble; the value forwards from Q104H (the product register for a multiply). |
| Divide | Q102H holds DIV/DIVU/REM/REMU. | Two to 35 cycles in Q102H by operands (see [multiply and divide](#multiply-and-divide)), then advance with the result. |
| D admission | The data request is valid and not ready. | Q102H holds; Q103H receives a bubble. |
| Memory hold | Q103H owes a data response. | Q100H..Q103H hold; Q104H and Q105H drain. |
| Serialization | CSR access, ECALL, EBREAK, MRET, an illegal or fetch-faulted instruction, or a misaligned access or jump target. | Waits in Q102H until Q103H..Q105H are empty, then commits. |

Serialization keeps traps precise and makes CSR and counter reads exact
without counter-hazard logic; Doom code executes these classes rarely. A
committed Q102H trap or MRET updates the machine trap state on its commit
edge and redirects; a CSR write is applied on that edge. A `minstret` write
marks its record so its own retirement does not increment the counter,
reproducing the write-over-increment rule. `mcycle` advances every clock and
`minstret` advances as an ordinary retirement enters Q105H.

### Data requests

Q102H presents a data request only when its operands are available, its
access is aligned, and Q103H owes no response or receives an error-free
response on this edge. Acceptance therefore can coincide with the previous
completion, the request is never withdrawn once presented, and no data
request (including a destructive device read) is issued behind an older
instruction that may still trap. The request moves the instruction to Q103H;
`n2d_ma` completes it on the response, selects and extends the load lanes,
and registers the result into Q104H.

### Control transfer

Branches are predicted not taken and resolve in Q102H together with JAL,
JALR, and MRET. A taken transfer flushes the queue and loads the fetch PC on
its commit edge: with one-edge hits the target reaches Q102H two cycles later
(two bubbles). Younger instructions never reach Q102H before the flush, so
they produce no data request or other effect.

### Traps

Q102H exceptions are serialized as above. A data-access error in Q103H
completes the faulting instruction as a cause 5 or 7 trap record, updates the
machine trap state on the response edge, flushes Q102H and the queue, and
redirects to `mtvec`. Because younger data requests wait for an error-free
response, no younger effect precedes the trap. Both sources produce exactly
one observation, in program order.

### Multiply and divide

`n2d_muldiv` has one issue interface for both units. `n2d_ctrl` issues a
multiply on the Q102H-to-Q103H advance edge and a divide while Q102H holds
it; a Q103H data trap kills an in-flight divide.

| Operation | Q102H occupancy | Result |
| --- | --- | --- |
| MUL, MULH, MULHSU, MULHU | One cycle; one issue per cycle, back to back. | Product register on the Q103H-to-Q104H edge (two edges after issue); Q104H forwards it. A consumer at distance one takes one bubble; at distance two or more none. |
| Divide, operands and signedness equal to the last completed divide | Two cycles (one bubble). | Reuses that divide's quotient and remainder. |
| Divide by zero | Two cycles. | Quotient all ones, remainder the dividend. |
| Divide with `msb(\|n\|) < msb(\|d\|)` or `n = 0` | Three cycles. | Quotient zero, remainder the dividend. |
| Other divide | `3 + s` cycles, `s = msb(\|n\|) - msb(\|d\|) + 1`, at most 35. | Restoring quotient and remainder, sign corrected. |

`n` and `d` are the dividend and divisor magnitudes; `msb` is the index of
the leading one. Division-by-zero and signed-overflow
(`0x80000000 / -1` gives `0x80000000`, remainder zero) results are those of
`n2d_rv32im_core`.

**Multiply datapath and inference intent.** The issue edge registers both
operands as 33-bit signed values: rs1 is sign-extended for MULH and MULHSU,
rs2 only for MULH, and every other operand is zero-extended (the low word of
MUL is the same either way). The registered operands feed one plain signed
`*`, and the next edge registers the low 64 bits of the product with the
high-word select. The operand registers have only the issue clock enable;
the product register is free running; neither has a reset. This is the
standard form Quartus maps onto the embedded multipliers of MAX 10 and
Cyclone IV E:

- each 33-bit operand splits into an 18-bit unsigned low part and a 15-bit
  signed high part, so one product uses **four 18x18 embedded multipliers**
  (eight 9x9 elements): low by low unsigned, two mixed-sign cross products,
  and high by high signed. MAX 10 10M50 has 144 and Cyclone IV E EP4CE115
  has 266;
- the operand registers become the multipliers' input registers (Quartus
  duplicates an operand register that feeds two multipliers, or keeps it in
  logic elements; both are acceptable);
- the partial-product adder is built from logic elements; the 64-bit product
  register follows it, as logic-element registers or as the multipliers'
  output registers if Quartus retimes the adder.

Expected timing: the registered-to-registered path is one 18x18 multiply
(about 4 to 5 ns) plus a 64-bit partial-product adder (about 4 to 6 ns), so
roughly 10 to 12 ns against 40 ns at 25 MHz and 20 ns at 50 MHz; the
multiplier is not expected among the top critical paths. After the product
register only a 32-bit word select joins the existing Q104H forwarding
multiplexer, one logic level ahead of the Q102H operand path. The final
Quartus pass confirms the embedded-multiplier count, register absorption, and
that the multiply path is off the top critical paths.

**Divider.** The divide issue edge registers the raw operands and
signedness; a setup cycle forms the magnitudes and leading-one indices. When
the dividend has fewer significant bits than the divisor the result is ready
after setup. Otherwise setup loads `{remainder, quotient}` with the dividend
magnitude shifted left by `32 - s`: the dividend bits above the quotient
window already form a partial remainder below the divisor, so only `s`
one-bit restoring iterations remain. `busy` covers setup and the iterations;
`result_valid` then holds the sign-corrected quotient or remainder until the
instruction leaves Q102H. A divide-by-zero finishes at issue.

The unit keeps the last completed divide's raw operands, signedness,
quotient, and remainder magnitudes, marked reusable. A divide that issues
with identical operands and signedness finishes at issue from those
registers, so REM after DIV and REMU after DIVU over the same operands cost
one bubble instead of a second division. The result depends only on the
operand values, so the reuse is architecturally invisible. A divide that
starts computing clears the reusable mark until it completes; a kill keeps
the mark only for a divide that had already completed.

The divider choice follows the Doom image. Its renderer divides in
`FixedDiv` through libgcc's `__divdi3`, whose `__udiv_qrnnd_c` issues each
DIVU immediately followed by a REMU over the same operands, with a 16-bit
normalized divisor half (leading one at bit 15), and in `SlopeDiv` (one
DIVU). The early out bounds the libgcc divides to `s <= 17` and the reuse
removes every second division. On the Doom fixed-point kernel of the [DV
plan](DV.md) (120 divides) the divides occupy Q102H for 4,080 cycles with
the former fixed 32-iteration divider, 1,312 with the early out alone, and
914 with the early out and reuse; the kernel's total falls by exactly that
difference. A radix-4 step would reduce 914 to about 624 cycles, about 4%
of the kernel, for three 33-bit subtractors instead of one and a stored
`3d`, so it was not taken.

Divider resources: about 175 flip-flops (raw operands, quotient, remainder,
divisor magnitude, count, state), two 32-bit negators and two leading-one
encoders for setup, a 64-bit left shifter, one 33-bit subtractor for the
iteration, a 65-bit operand comparator for reuse, and one result negator.
No embedded multiplier or memory block.

### Debug drain

A halt request in the run state stops issue, discards the queue and any
unaccepted fetch, and enters a drain. Instructions already in Q102H..Q105H
complete, including a divide, a pending memory operation, and any redirect or
trap; the owed fetch response, if any, is received and dropped. When
Q102H..Q105H are empty and no fetch response is owed the core enters the
halted state and asserts `halt_ack_o`. An architectural PC register follows
the `next_pc` of every Q105H record and is the resume PC; Reset-PC while
halted sets it to zero. Resume (or a halt request withdrawn before the drain
finishes) flushes, loads the fetch PC from it, and returns to run. The
worst-case drain is a pending data miss with a dirty victim plus an
instruction refill and a divide, well inside the 256-clock drain allowance
of the [maintained Halt bound](../memory/MAS.md#maintained-halt-bound).

### PMON hook

`n2d_csr` keeps the bounded machine CSR set in one read multiplexer and one
commit-edge write. Machine performance counters attach there: they decode
beside `mcycle`/`minstret`, read through the same multiplexer, and count
events that `n2d_ctrl` derives from its hazard and flush terms (load-use,
divide hold, data hold and admission, branch redirect, serialization).

### Timing intent

Every stage register is a flop. The longest intended paths at 25 MHz are the
Q102H operand path (forwarding multiplexer, ALU or branch compare, redirect
and data-request controls) and the response-dependent controls: the data
response and data ready reach the Q102H advance, which reaches the
instruction-queue take and the instruction request valid. The data request
address is formed from the forwarded operands in Q102H. The divider's setup
cycle (negate, leading-one encode, shift) starts from registered operands and
its iteration is one 33-bit subtract; neither touches the pipeline control
paths, and the multiplier is bounded by its operand and product registers.
