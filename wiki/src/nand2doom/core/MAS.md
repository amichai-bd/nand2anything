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

`n2d_rv32im_core` is an in-order, single-issue, six-stage pipeline modeled on
the nand2linux Q100H..Q105H stage structure, reduced to machine-mode RV32IM:
no MMU, TLB, privilege modes, interrupts, atomics, or replay. The [core
HAS](HAS.md) owns its ports and architectural behavior; this section owns its
decomposition and timing.

| Stage | Module | Responsibility |
| --- | --- | --- |
| Q100H | `n2d_if` | Fetch PC and its fetch-BTB lookup; one instruction request when the queue has room; the next fetch PC is the predicted target or PC + 4. |
| Q101H | `n2d_if` | Two-entry instruction queue and response bypass; stale-response mark; check of the fetch prediction and static and return-address-stack prediction of the slot entering Q102H. |
| Q102H | `n2d_dec`, `n2d_exe`, `n2d_csr`, `n2d_muldiv` | Decode, register read and forwarding, ALU through `n2d_rv32i_decode_alu`, branch/jump/MRET resolution, effective address, data request, multiply issue, divide, serialized SYSTEM work. |
| Q103H | `n2d_ma`, `n2d_muldiv` | Data response, load lane select and extension, data-access trap; registered multiply operands feed the multiplier. |
| Q104H | `n2d_muldiv` | Registered result; registered multiply product and its word select. |
| Q105H | `n2d_wb` | Register-file write and the registered observation record. |

`n2d_ctrl` owns every valid, stall, flush, redirect, and halt decision;
the datapath modules own values. `n2d_core_pkg` holds the stage records:
the fetch slot, the Q102H decode, the Q103H record, and the Q104H/Q105H
retirement record whose fields are the observation fields, plus the
`n2d_ctrl`, `n2d_if` and stage-register state records built on them. The
CSR, multiply/divide, PMON and step-core state records are in the type-only
`n2d_core_types_pkg`, which the standalone `n2d_muldiv` and step-core
targets compile without `n2d_core_pkg`. The top level
registers all stage records with one canonical register macro and
instantiates the common `n2a_rv32_regfile` as `u_register_file`.

### Fetch and instruction queue

`n2d_if` issues a word request from the fetch PC and, on acceptance,
advances it to the [fetch BTB](#fetch-branch-target-buffer)'s predicted target
or by four. A response is the head of the Q101H slot directly when the queue
is empty, so a hit accepted on one edge is in Q102H on the next; otherwise it
enters the queue. Responses have no ready, so a new request is issued only when
no response is owed (or the owed one arrives on this edge) and at most one
queue entry will remain occupied after this edge without counting on a later
take. That rule keeps one instruction per cycle with one-edge hits and makes
overflow impossible. Every flush (Q101H predicted redirect, Q102H redirect,
Q103H trap, halt entry, resume) empties the queue and, while a response is
owed, marks that response stale; a stale response is dropped when it
arrives. The mark is sticky rather than a one-bit epoch because a predicted
redirect and the Q102H mispredict of the same branch, which was already
queued, can flush twice before one slow response arrives. A request is suppressed in the cycle of a flush,
so a redirect never spends the outstanding slot on the wrong path.

### Static prediction

A Q101H slot whose fetch prediction did not stand (none, or rejected; see
[fetch BTB](#fetch-branch-target-buffer)) is predicted statically. `n2d_if`
decodes the slot (queue head or bypassed response) for the prediction: opcode `JAL`, or opcode `BRANCH` with a negative immediate
(bit 31 set), without a fetch error, and with bit 1 of the immediate clear so
the target is word aligned. It marks such a slot `predicted_taken` and
publishes the target, `pc` plus the J or B immediate, computed by the package
functions `imm_j`/`imm_b` that `n2d_dec` also uses. On the edge the slot is
taken into Q102H, `n2d_ctrl` flushes the queue and loads the fetch PC with
that target, so the target arrives in Q102H one cycle after the predicted
instruction leaves it: one refill clock instead of two. The take itself
depends only on the late flush sources (resume, Q103H trap, Q102H redirect,
halt entry), never on the prediction, so the prediction adds no loop and is
exclusive with them. Nothing is predicted while fetch is stopped (halt
request or drain). The static prediction adds no state: the slot bit is its
only record. `n2d_if` raises `predict_redirect_Q101H` for such a slot and
`n2d_ctrl` redirects only on it, so a slot whose fetch prediction stands is
predicted taken without a redirect.

### Return-address stack

`n2d_if` also predicts function returns from a circular return-address
stack of `RAS_DEPTH` entries (an `n2d_rv32im_core` parameter, default 8 from
`RAS_DEPTH_DEFAULT` in `n2d_core_pkg`; 0 removes it): a 32-bit
entry array, a top index and an occupancy count (0..8). It is updated on
the edge a Q101H slot is taken into Q102H, from the same decode as the
static prediction:

- a JAL or JALR (opcode only) with `rd` = `ra` and no fetch error pushes
  `pc + 4`; when full, the push overwrites the oldest entry and the count
  stays 8;
- a return, exactly `JALR x0, 0(ra)` (`0x00008067`), with no fetch error and
  a nonzero count pops: the slot is marked `predicted_taken`, its
  `predicted_target` is the top entry, and `n2d_ctrl` redirects fetch there
  exactly as for a static prediction. A return with an empty stack is not
  predicted and changes nothing.

Only `ra` links: the toolchain uses no alternate link register, so `x5`
calls and returns are fetched without stack prediction. The stack is updated
speculatively, but only for the instruction entering Q102H, and every
younger instruction is discarded before it can be taken (a Q102H redirect or
trap blocks the take on its edge). The only taken instruction that can fail
to retire is the Q102H slot itself, discarded by a Q103H data trap or trapping
in Q102H, so `n2d_ctrl` clears the count on either trap (`ras_clear`). A
debug halt drains Q102H and keeps the stack. Correctness never depends on the
entries: Q102H checks every predicted return (see
[control transfer](#control-transfer)), so an overwritten, stale or cleared
entry costs one mispredict and nothing else.

### Fetch branch target buffer

The fetch BTB predicts at the fetch PC, so a correctly predicted transfer
costs no refill clock. It is a direct-mapped table of `BTB_ENTRIES` entries
(an `n2d_rv32im_core` parameter, default 1024 from `BTB_ENTRIES_DEFAULT`; a
power of two from 2 to 2048, and 0 removes it) in one `n2a_sdp_ram` (four
M9Ks on the FPGA, 256 entries each). It is indexed by `pc[INDEX+1:2]`
(`pc[11:2]` at 1024 entries). Each 36-bit `t_btb_entry` holds a valid bit, a
two-bit counter, a return flag, an 8-bit partial tag (the next eight PC bits,
`pc[19:12]` at 1024 entries) and a word target `target[25:2]`: all code is
in the 64 MiB SDRAM at address 0. The
[#364 capacity study](../performance-btb-capacity-364.md) selected 1024.

- **Lookup.** The RAM's registered read address is `if_d.pc`, the next fetch
  PC, so the entry for `if_q.pc` is ready in the clock that PC is requested.
  A hit (valid and tag equal) predicts taken when the counter is at least
  two, or for a return entry while the return-address stack holds an entry,
  whose top is then the target. On acceptance of a request predicted taken
  the fetch PC becomes the target. The request's prediction, the hit and the
  counter are recorded with the owed response and travel with the word
  through the queue (`fetch_taken`, `btb_hit`, `btb_counter`, and the target
  in `predicted_target`).
- **Check in Q101H.** A fetch prediction stands when the slot has no fetch
  error and is a JAL or branch whose `pc` + J/B immediate equals the target,
  a return whose target equals the stack top (or any target while the stack
  is empty), or another JALR. The slot is then `predicted_taken` and no
  redirect is requested. Otherwise (a stale entry for a non-transfer, or an
  alias with another direct target) the slot is predicted statically and a
  redirect is requested in any case, to the static target or to `pc + 4`;
  the rejected entry's `btb_hit` is cleared so it trains as a miss. A fetch
  error is never predicted or redirected; Q102H traps.
- **Training.** `n2d_ctrl` raises `btb_update` for every branch, JAL and
  JALR that commits in Q102H without an exception; `n2d_if` writes the entry
  indexed by the slot PC from the slot it is given. Taken: valid, the
  resolved target, the return flag (exactly `JALR x0, 0(ra)`), and the
  fetch-time counter plus one (saturating at three), or two for a new entry.
  Not taken after a hit: the counter minus one (saturating at zero) and the
  slot's `predicted_target`, which is the fetch target whenever the counter
  was taken. A not-taken miss writes nothing. The RAM is read-first, so a
  fetch whose lookup edge is the training edge still sees the old entry: the
  second iteration of a two-instruction loop under one-cycle fetch is
  predicted statically.
- **Reset sweep.** RAM contents are not reset. For the first `BTB_ENTRIES`
  clocks after reset the write port clears one entry per clock and no
  lookup hits; training is ignored until the sweep ends. The product holds
  the core stopped far longer (SDRAM initialization and host resume), and
  the core DV holds `enable_i` low for the sweep.
- **Return entries.** The stack is updated when a slot is taken into Q102H,
  so a return fetched in the clock its call is taken still sees the old top
  (or an empty stack) and is predicted from the stack in Q101H instead,
  at one refill clock.

Q102H checks every prediction, so an alias, a stale target or a JALR whose
register changed costs at most a mispredict and nothing else. Index plus
8-bit tag cover 1 KiB of code per entry (1 MiB at 1024 entries); addresses a
multiple of that apart alias.

### Forwarding and hazards

Q102H reads the register file and forwards the newest in-flight value: Q103H
results formed in Q102H (ALU, link, upper immediate, CSR read, divide), then
Q104H, then Q105H. The Q105H path is required because the common register
file has no write-through. A multiply's Q104H record carries no result; the
core substitutes the selected word of the `n2d_muldiv` product register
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

Branches, JAL, JALR, and MRET resolve in Q102H. The resolved direction is
compared with the slot's `predicted_taken` bit: fetch is redirected only when
they differ, or when a predicted-taken transfer resolves taken to a target
other than its `predicted_target` (bits 31..1 of the resolved target are
compared). Static JAL and branch targets always match; a stacked or buffered
target may not. A transfer predicted taken and taken to the predicted target
continues without a flush. An unpredicted taken transfer (a forward branch
or JALR the buffers missed) or MRET flushes the queue and loads the fetch PC
with the target on its commit edge; so does a predicted transfer with a
wrong target, and a predicted-taken branch that falls through flushes and
loads `pc + 4`;
with one-edge hits the corrected path reaches Q102H two cycles later (two
bubbles). The architectural `next_pc`, the misaligned-target check, and the
trap behavior use the resolved direction only. Younger instructions, whether
fetched from the predicted or the sequential path, never reach Q102H before
the flush, so they produce no data request or other effect.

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
| Divide whose operands and signedness equal the last completed divide | Two cycles (one bubble). | Reuses that divide's quotient and remainder. |
| Divide by zero | Two cycles. | Quotient all ones, remainder the dividend. |
| Divide with `msb(\|n\|) < msb(\|d\|)` or `n = 0` | Three cycles. | Quotient zero, remainder the dividend. |
| Other divide | `3 + s` cycles, `s = msb(\|n\|) - msb(\|d\|) + 1`, at most 35. | Restoring quotient and remainder, sign corrected. |

`n` and `d` are the dividend and divisor magnitudes; `msb` is the index of
the leading one. Divide-by-zero returns all ones for the quotient and the
dividend for the remainder; signed `0x80000000 / -1` returns `0x80000000`
with zero remainder.

**Multiply datapath and inference intent.** The issue edge registers both
operands as 33-bit signed values: rs1 is sign-extended for MULH and MULHSU,
rs2 only for MULH, and every other operand is zero-extended (the low word of
MUL is the same either way). The registered operands feed one plain signed
`*`, and the next edge registers the low 64 bits of the product with the
high-word select. The operand registers have only the issue clock enable;
the product register is free running; neither has a reset. This is the
intended inference form for Quartus embedded multipliers on MAX 10 and
Cyclone IV E. A 33-bit signed product can be decomposed into four 18x18
partial products; the actual block count and input/output register placement
must be checked in the fitted design rather than inferred from RTL syntax.

The multiply path is bounded by operand and product registers. After the
product register a 32-bit word select feeds Q104H forwarding.
[Issue #70](https://github.com/amichai-bd/nand2anything/issues/70) requires
simulation verification of RV32M results, registered latency, forwarding,
hold/busy, kill/reset and divide/remainder reuse in the unit and affected
consumers, plus matched production Doom PMON and timing-faithful simulated
frame-rate measurements. Interfaces remain at 25 MHz with DE10-Lite
compatibility.

Deferred FPGA implementation qualification in
[issue #126](https://github.com/amichai-bd/nand2anything/issues/126) requires
the fitted multiplier to use embedded multipliers and its path to be absent
from the top critical paths at the 40 ns period (25 MHz), on both MAX 10 and
Cyclone IV E. These synthesis and timing measurements are not a merge gate
for issue #70's simulation delivery. Simulation does not establish DSP
mapping, fit resources, timing closure or physical frame rate. The
[fitted images](../fpga/MAS.md#fitted-results) map the product to four 18x18
embedded multipliers on both boards, with its operand-to-product path well
outside the 400 worst system-clock paths.

**Divider.** The divide issue edge registers the raw operands and
signedness; a setup cycle forms the magnitudes and leading-one indices. When
the dividend has fewer significant bits than the divisor the result is ready
after setup. Otherwise setup loads `{remainder, quotient}` with the dividend
magnitude shifted left by `32 - s`: the dividend bits above the quotient
window already form a partial remainder below the divisor, so only `s`
one-bit restoring iterations remain. `busy` (and MULDIV_HOLD) covers setup
and the iterations; `result_valid` then holds the sign-corrected quotient or
remainder until the instruction leaves Q102H. A divide by zero finishes at
issue.

The unit keeps the last completed divide's raw operands, signedness,
quotient, and remainder magnitudes, marked reusable. A divide that issues
with identical operands and signedness finishes at issue from those
registers, so REM after DIV and REMU after DIVU over the same operands cost
one bubble instead of a second division. The result depends only on the
operand values, so the reuse is architecturally invisible. A divide that
starts computing clears the reusable mark until it completes; a kill keeps
the mark only for a divide that had already completed; reset clears it.

The divider choice follows the Doom image. Its renderer divides in
`FixedDiv` through libgcc's `__divdi3`, whose `__udiv_qrnnd_c` issues each
DIVU immediately followed by a REMU over the same operands, with a 16-bit
normalized divisor half (leading one at bit 15), and in `SlopeDiv` (one
DIVU). The early out reduces the iterations when the dividend and divisor have
nearby leading-one positions, and reuse removes the paired remainder's
second division. The [DV plan](DV.md#pipeline-cases) measures the compiled
fixed-point kernel and the full Doom performance harness to quantify the
benefit. The implementation uses one radix-2 subtractor per iteration;
radix-4 is outside this implementation.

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

### Architectural datapath details

The little-endian load path in Q103H selects a byte or halfword from the
returned aligned bus word and sign- or zero-extends it. The store path shifts
the source into the addressed byte lanes in Q102H. Halfword and word natural
alignment is checked before a request is presented; taken branch and jump
targets must be four-byte aligned because compressed instructions are absent.
Shift amounts use only five bits.

`n2d_csr` holds the machine trap state. Direct-mode `mtvec` and `mepc` are
masked to four-byte alignment on CSR writes. Trap entry saves the faulting
PC/cause/value, copies `mstatus.MIE` to `MPIE`, clears `MIE`, and redirects.
`mstatus.MPP` is reset, read, written, trapped, and returned as M because no
lower privilege is implemented. `MRET` restores `MIE`, sets `MPIE`, and keeps
MPP=M. `order` counts ordinary and trap observations as records enter Q105H.
`mcycle` advances every clock and `minstret` per ordinary retirement unless
the `mcountinhibit` CY or IR bit stops it. Ordinary instructions count as they
enter Q105H; a CSR instruction or MRET counts on its Q102H commit edge, where
a CSR write to either counter half overrides that edge's increment and keeps
the other half. CSR write qualification tests the encoded five-bit source,
not the register value.

### Timing intent

Every stage register is a flop. The longest intended paths at 25 MHz are the
Q102H operand path (forwarding multiplexer, ALU or branch compare, redirect
and data-request controls) and the response-dependent controls: the data
response and data ready reach the Q102H advance, which reaches the
instruction-queue take and the instruction request valid. The data request
address is formed from the forwarded operands in Q102H. The prediction adds
two short branches to the fetch side: the instruction response data feeds an
opcode compare and three instruction bits, ANDed with the take into the flush
(queue clear, stale mark, request-valid gate), and a 32-bit add from the slot PC
and immediate into the fetch-PC register only. Neither extends the Q102H
operand path, and the adder is off the request and take controls.

Expected impact for the deferred 25 MHz Quartus timing pass
([issue #76](https://github.com/amichai-bd/nand2anything/issues/76) baseline,
[issue #126](https://github.com/amichai-bd/nand2anything/issues/126) board
qualification):
the take already reached the flush and the request valid through the Q102H
redirect, so the predicted flush adds one AND level beside it on the
data-ready-to-request-valid path. The new path is the bypassed instruction
response: response data, a 7-bit opcode compare and the immediate sign and
alignment bits, into the flush, then the instruction request valid back to
the I-cache. That is a cache-response-to-cache-request combinational path of
a few LUT levels, which the timing report must show with slack at 40 ns; if
it does not, registering the prediction one stage later (decoding only the
queue head, not the bypass) removes it at the cost of the bypassed case. The
target adder ends at the fetch-PC register and does not reach the request
address.

The return-address stack (issue #259) and the fetch BTB (#334) widen that
path. The return match is a 32-bit equality of the bypassed response with
`0x00008067` plus the registered count-nonzero bit, about one LUT level more
than the 7-bit opcode compare it joins in front of the flush. The Q101H
check of a fetch prediction adds a 32-bit compare of the slot's carried
target with the direct-target adder (JAL or branch) or with the stack top
(return), ANDed with the opcode class, in front of the flush and the
redirect request; that is about a carry chain plus two compare levels beside
the existing static path. The fetch lookup starts at the BTB RAM output
(registered) and `if_q.pc`: an 8-bit tag compare and the counter or
return-flag select choose between the stored target, the stack top and
`pc + 4` for the next fetch PC. That next PC (`if_d.pc`), which also depends
on the late flush and redirect terms and on `request_accept`, is the RAM's
registered read address, so the fetch-request cone (loop B in the
[FPGA timing baseline](../fpga/MAS.md#timing-baseline-and-50-mhz-analysis))
now also ends at the M9K address register. In Q102H the target check
compares the resolved target with the 31-bit predicted target and ORs into
`redirect`; for a JALR that puts the forwarded `rs1` plus immediate adder in
front of a 31-bit compare and the redirect, flush and instruction request
valid. Training ends at the RAM write port (a 36-bit entry built from the
Q102H slot, the resolution and the fetch-time counter). Storage: 256 stack
entry flops plus 7 control bits; one 256x36 RAM and a 9-bit sweep counter
for the BTB; the outstanding record holds the fetch prediction (target,
hit, counter, taken) and the queue entries and Q102H slot carry it. The
25 MHz fits close with 4.4 ns (DE10-Lite) and 6.8 ns (DE2-115) of
system-clock setup slack, the worst paths being SDRAM `DRAM_DQ` captures
([BTB storage](../fpga/MAS.md#btb-storage)). If a path lacks slack,
`BTB_ENTRIES = 0` and `RAS_DEPTH = 0` remove the lookups without an RTL
change. The stale mark is one flop and replaces the epoch flop. The
divider's setup cycle (negate, leading-one encode, shift) starts from
registered operands and its iteration is one 33-bit subtract; neither touches
the pipeline control paths, and the multiplier is bounded by its operand and
product registers.

## Performance monitor implementation

`n2d_pmon` is instantiated inside `n2d_csr` and owns the four programmable
counters, their selectors and `mcountinhibit` in one packed register.
`n2d_csr` keeps `mcycle` and `minstret` and takes only the CY and IR inhibit
bits back from it. Its CSR decode forwards any address it does not own to the
PMON, which returns a hit flag and read data combinationally from the Q102H
instruction's CSR field. A legal CSR write commits to the PMON on the
serialized Q102H commit edge, the same edge as every other CSR write.

Events travel as one 128-bit vector indexed by event ID. `n2d_ctrl` drives the
core IDs from its stage terms: Q102H left empty for the next clock because no
instruction is taken (IFETCH_WAIT, including both redirect refill clocks), the
Q103H memory hold (DATA_HOLD), the load-use and multiply-use hazards outside
a hold, divider busy clocks, data admission, a committed taken branch or jump,
a committed or Q103H trap, a serialization wait outside a hold, the halted
state, a slot taken into Q102H predicted taken (BRANCH_PREDICT_TAKEN), one
whose fetch prediction stood or was rejected (FETCH_PREDICT_TAKEN,
FETCH_PREDICT_STALE), and a committed branch or jump that
left the fetched path, by direction or by a wrong stacked or buffered
target (BRANCH_MISPREDICT). A two-bit `refill_q` register (`t_fetch_refill`)
records the flush cause of each edge, a mispredict over another late redirect
over a predicted redirect, so the IFETCH_WAIT cause events 83..86 name the
refill clock that follows; the remaining IFETCH_WAIT clocks are supply waits
when `n2d_if` owes a response or its request is not accepted. The top level forms INSTRET from the same term that advances
`minstret` and ORs in `pmon_platform_events_i`. Each counter registers one pending bit, the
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
the uncached owner register. Flops track what those pulses lack: whether
the D-cache request in flight is a store, whether an I or D line read is
outstanding, whether any line transaction is outstanding, and its one-hot
owner (fetch, demand read, prefetch read, data write, debug) for MEM_OWNER_*
(87..91), which is the accepting master's owner in the acceptance clock and
the registered owner until the response clock. The last one
mirrors the arbiter's busy state from its public accept and response edges,
which turns master-side signals into the downstream valid-and-not-ready
condition of MEM_BACKPRESSURE. MEM_MASTER_WAIT keeps the master-side wait.
The caches and arbiter are not modified. `n2d_cached_rv32im` ties the platform input to zero.
