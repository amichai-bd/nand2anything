# nand2doom RV32 core-slice design-verification plan

The RV32IM regression also sweeps halt across each of DIV, DIVU, REM, and
REMU with backpressured fetch, and resets during an iterating divide. Every
retirement is model-checked, no retirement appears while halted, and none
appears after reset cancellation. Arithmetic boundary vectors retain
divide-by-zero and signed-overflow cases.

## Register-file oracle and boundary

The common cocotb test drives only the wrapper ports in the [MAS](MAS.md). Its independent
Python model is a 32-element integer list masked to 32 bits. Model reads force
index zero to zero; model writes update only an enabled nonzero index. The
test never reads RTL arrays or generated Verilator internals. The same oracle
also runs directly against the common module, so this target specifically
proves transparent nand2doom consumer compatibility.

## Directed coverage

After two synchronous reset edges, the test crosses all 32 indices on read A
with all 32 indices on read B. It then attempts five writes to `x0`, including
zero, one, the sign boundary, all ones, and a mixed-bit value. Every register
from `x1` through `x31` receives a distinct deterministic value, followed by a
second complete 32-by-32 read-port cross.

For same-cycle behavior, both ports select an enabled destination before its
rising write edge and must observe the old value; immediately after that edge
both must observe the new value. A reset edge with an enabled write proves
reset priority; an immediate third complete 32-by-32 read-port cross proves
clearing of `x1` through `x31` while `x0` remains zero.

## Deterministic sequence and bounds

The final 128 operations use a local Python generator seeded from `DV_SEED`.
Each operation selects write enable, all write/read indices, and a 32-bit
payload. Reads are compared before the edge, the oracle applies the write, and
reads are compared again after the edge. Failure messages retain the operation
and seed where relevant; the selected seed is printed on success.

The declarative `n2d_rv32_regfile` target runs the common register-file
oracle directly on `n2a_rv32_regfile` (the module the Doom cores instantiate)
through the standard cocotb/Verilator path with assertions and `--Wall`, a
25 MHz clock, a 192-edge logical bound, and a 30-second wall timeout. The cocotb test also has a 25-microsecond
simulation timeout. Waves are opt-in.

Run:

```text
python3 tools/build/build.py plan n2d_rv32_regfile --action test
python3 tools/build/build.py test n2d_rv32_regfile --verilator /path/to/verilator
```

The supported flow is two-state. Common known-value assertions preserve the
four-state interface intent but are not treated as X/Z verification evidence.

## Decode/ALU oracle and boundary

The `n2d_rv32i_decode_alu` cocotb test drives only public ports. Its Python
model independently extracts instruction fields, maps legal encodings to
named operations, sign-extends immediates, applies explicit 32-bit masking and
signed conversion, and returns the expected controls/result. The model does
not inspect RTL hierarchy or generated Verilator state.

The directed space contains 4,174 transactions:

- all ten `OP` functions across 64 ordered boundary-operand pairs;
- all six non-shift `OP-IMM` functions across eight first operands and seven
  immediate boundaries from -2048 through 2047;
- all 32 shift amounts for three register and three immediate shifts across
  eight source patterns;
- 256 seeded legal instructions with randomized fields and operands;
- all 126 unsupported seven-bit opcodes;
- all 1,024 `OP` `funct3`/`funct7` pairs, including the RV32M space; and
- all 256 shift-immediate `funct3`/high-bit pairs.

Every transaction checks raw indices, both operand-use controls,
x0-suppressed destination-write intent, immediate, result, and illegal status.
Mismatch diagnostics include transaction, seed, label, instruction, operands,
expected tuple, and observed tuple.

The declarative `n2d_rv32i_decode_alu` target records the 25 MHz integration
fact, seed 25, a 4,608-transaction bound, a 30-second process timeout, and a
20-microsecond simulation timeout. The block is combinational, so the test
allows one nanosecond to settle per vector and introduces no artificial clock.
Waves remain opt-in.

Run:

```text
python3 tools/build/build.py plan n2d_rv32i_decode_alu --action test
python3 tools/build/build.py test n2d_rv32i_decode_alu --verilator /path/to/verilator
```

## Core-step and program-smoke oracle

`rv32i_smoke_model.py` owns instruction encoders, architectural registers,
PC, flat word memory, and retirement-record generation independently of the
RTL controller. Its generated eleven-word program exercises ADDI, ADD, SUB,
SW, LW, a taken BEQ that skips a poison instruction, and a not-taken BNE. Ten
instructions retire and the final store writes decimal 36 to word address one.

The `n2d_rv32i_core_step` test supplies independent one-cycle-later
instruction and data responders. It compares every field of all ten expected
retirements, then returns an all-zero illegal instruction at PC 44 and requires
one cause-2 trap observation followed by the halted state. It also checks the
independent memory model contains only word zero equal to 12 and word one equal
to 36. The target has a 96-cycle logical bound, seed 26, and 30-second wall
timeout.

The `n2d_rv32i_program_smoke` test writes the Python-generated program through
the wrapper preload port, releases reset, and compares the same complete
retirement sequence. After the signature store retires it stops the core,
reads data RAM through the public debug port, and requires `0x0000_0024`.
Unexpected traps, extra retirements, retirement mismatches, signature
mismatches, and the 80-cycle bound each fail with the cycle and observed
context. Both tests run only through cocotb 2.1.0 and Verilator with waves off
by default.

Run:

```text
python3 tools/build/build.py plan n2d_rv32i_core_step --action test
python3 tools/build/build.py test n2d_rv32i_core_step --verilator /path/to/verilator
python3 tools/build/build.py plan n2d_rv32i_program_smoke --action test
python3 tools/build/build.py test n2d_rv32i_program_smoke --verilator /path/to/verilator
```

## Complete RV32IM architectural regression

The `n2d_rv32im_core` target drives only the cache/debug-facing public ports.
Its independent Python encoder and arithmetic model generate instruction bits
and RV32M expected values. The cocotb responder supports independently stalled
requests and one-, three-, or five-cycle responses over a separate
byte-addressed little-endian memory; it does not inspect RTL hierarchy. It is
the model-checked runner described under [pipeline cases](#pipeline-cases):
every directed program below is also compared observation by observation with
the independent instruction-set model.

Directed execution covers every RV32I operation class: LUI/AUIPC, JAL/JALR,
all six taken branches plus a not-taken branch, every OP and OP-IMM operation,
all signed/unsigned byte/halfword/word loads, all three stores, FENCE, all six
CSR encodings, ECALL, EBREAK, and MRET. Boundary cases cover shift amounts zero
and 31, signed compare limits, x0 suppression, byte lanes, load sign extension,
misaligned jump/load/store traps, illegal encodings, and instruction/load/store
access faults.

CSR checks compare old and resulting values for all six operations, zero-source
read-without-write behavior, read-only and unsupported CSR traps, cycle and
retirement-counter progress, and the complete ECALL trap-handler/MRET sequence.
It also distinguishes encoded x0 from a zero-valued x1 on read-only MISA and
checks write precedence for both MINSTRET halves with CSRRW/CSRRS/CSRRC.
The handler proves `mepc`, `mcause`, `mtval`, MIE/MPIE, and M-only MPP WARL
behavior while observation order remains gap-free and trap effects remain zero.
Every observed step also passes common field-shape checks: unused register and
memory fields are zero, masks match direction, non-traps carry no cause/value,
and the observed instruction matches the independent program image.

All eight M operations run over twelve operand pairs. The fixed set includes
zero divisors, signed-overflow division, both signed extrema, all ones, and a
mixed-bit product. Four additional pairs come from deterministic seed 29.
The independent model uses explicit 32-bit masking and truncation-toward-zero
signed division/remainder.

The fast Python-generated signature program models:

```c
uint32_t product = 1;
for (uint32_t n = 5; n != 0; --n) product *= n;
signature = product + 7;
```

It must execute five MUL retirements, store and reload decimal 127, and reach
an EBREAK observation.

The acceptance gate also compiles the owned
`programs/rv32im_signature.c` plus `rv32im_signature_start.S` with
`riscv64-unknown-elf-gcc -march=rv32im -mabi=ilp32 -O1 -ffreestanding
-fno-builtin -fno-pic -mno-relax -nostdlib -nostartfiles`, links it at address
zero with the owned linker script, converts the ELF to a little-endian binary,
loads those words, and requires the compiled program to write decimal 127 at
byte address `0x80` before EBREAK. GCC and objcopy paths can be selected with
`N2D_RISCV_GCC` and `N2D_RISCV_OBJCOPY`; missing tools fail explicitly.
Compiler outputs remain below the target `workdir`.

PMON checks drive programs through the same public ports and
`pmon_platform_events_i`, and compare CSR reads with expected values derived
from the [HAS](HAS.md#performance-monitor) rules. They cover:

- selector legalization for supported, unsupported, reserved and out-of-range
  IDs on all four selectors, and the `mcountinhibit` write mask `0x7d`;
- INSTRET counting that starts the cycle after the selector writer, low/high
  reads, a low-half write that drops its own event, a carry from the written
  low half into the high half, and a high-half write that preserves the
  up-to-date low half;
- HPM inhibit, where a stopping writer counts and a resuming writer does not,
  and CY/IR inhibit of `mcycle` and `minstret`;
- CYCLES advancing exactly with `mcycle`;
- DATA_HOLD (exactly 3), MULDIV_HOLD (exactly 30 for `0x80001000 / 9`:
  setup plus 29 iterations) and BRANCH_REDIRECT (exactly 2) under three-cycle fetch and four-cycle data latency, with
  IFETCH_WAIT bounded between one and three clocks per straight-line
  instruction;
- LOAD_USE_HOLD and MUL_USE_HOLD of exactly one each for distance-one
  consumers and none at distance two, BRANCH_REDIRECT of one taken branch,
  and nonzero SYSTEM_SERIALIZE_HOLD behind serialized counter reads;
- a platform event counted from exactly ten input pulses, an unsupported ID
  that never reaches a counter, and a per-cycle check that `pmon_events_o`
  shows the previous clock's legal events;
- exact prediction counts. Each program runs behind four selector writes
  three times with identical timing, counting BRANCH_PREDICT_TAKEN (78),
  BRANCH_MISPREDICT (79), BRANCH_REDIRECT (9) and IFETCH_WAIT (3); the
  IFETCH_WAIT causes 83..86; and FETCH_PREDICT_TAKEN (92) and
  FETCH_PREDICT_STALE (93). The checks:
  - Each program states the latencies it runs (one-cycle, and three-cycle
    unless noted); 78, 79 and 9 match at each.
  - 83, 84, 85, 92 and 93 are exact per latency.
  - The causes sum to IFETCH_WAIT.
  - Supply waits (86) are zero under one-cycle responses and nonzero under
    three-cycle ones.

  The programs, with (78, 79, 9) and (83, 84, 85, 92, 93):
  - **Prediction:** a three-iteration two-instruction loop, a forward taken
    branch, a JAL and a never-taken backward branch: (5, 3, 4). At latency 1,
    (3, 6, 0, 1, 0): the loop's second fetch of its branch coincides with the
    first iteration's training edge (read-first table). At latency 3,
    (2, 6, 0, 2, 0).
  - **Fetch BTB:** back-to-back JALs and a loop branch over three iterations,
    trained on the first and predicted at fetch with no refill clock on the
    others: (9, 1, 8) and (3, 2, 0, 6, 0).
  - **Counter BTB:** a forward branch taken on the first two of five loop
    iterations: unpredicted on the first, predicted taken at fetch on the
    next three (the third and fourth mispredict, each decrementing the
    counter), not predicted on the fifth: (8, 4, 6) and (1, 8, 0, 7, 0).
  - **Stale BTB** (one-cycle only; at most 256 entries, run by the
    `n2d_rv32im_core_btb256` target, because its JAL hops reach only 1 MiB):
    a branch B trained by three `JAL x9`
    calls (its return `JALR` changes target every call and mispredicts),
    then words one, two and three alias spans (256, 512 and 768 KiB at 256
    entries) above B that alias it: a non-transfer, a
    never-taken branch with another target and a JAL with another target,
    each predicted at fetch and rejected in Q101H; a hop JAL also aliases an
    earlier trained hop with another target. A fourth call to B is still
    predicted at fetch, because a rejected entry trains as a miss:
    (15, 5, 17) and (11, 10, 0, 6, 4).
  - **Trap refill:** an ECALL whose handler returns with MRET to a JAL:
    (1, 0, 1) and (1, 0, 4, 0, 0), two redirect refill clocks per late
    redirect.
  - **Return:** a four-iteration loop calling a leaf that only returns. Each
    return is fetched as its call pushes the stack, so it is predicted from
    the stack in Q101H: (13, 1, 12) and (7, 2, 0, 6, 0).
  - **BTB:** a four-iteration loop around an always-taken forward branch and
    an indirect call to a returning leaf, unpredicted (mispredicts) on the
    first iteration and predicted at fetch afterwards: (15, 3, 16) and
    (6, 6, 0, 9, 0).

  Six mutants of `n2d_if` were each killed by these checks: never accepting
  a fetch prediction, accepting a non-transfer (killed by the
  `pipe_prediction_is_control_transfer` assertion), skipping the
  direct-target check, looking up the current instead of the next PC, no
  not-taken counter decrement, and a rejected entry keeping its hit.

  Assertions in `n2d_ctrl` check every clock that the IFETCH_WAIT causes are
  exclusive and lie inside IFETCH_WAIT. Every core DV run holds `enable_i`
  low for the BTB reset sweep (`BTB_ENTRIES` clocks, read from the core
  parameter), as the product does, so all architecture cases also run with
  the fetch BTB active.

- fetch-BTB capacity boundaries at the core's `BTB_ENTRIES` N, with events
  (92, 93, 78, 79). A site is an always-taken forward branch, a skipped
  poison word and a stack-predicted return, called by `JALR ra`; a program
  trains one site twice, runs a second site, then the first again.
  - **Index and tag:** against a second site 16 bytes away (separate
    entries), one at the top index bit (2N bytes) or an alias span plus that
    (1024N + 2N) behaves identically; one at the lowest tag bit (4N), the
    highest tag bit (512N) or an alias span plus the lowest (1024N + 4N)
    evicts the first site's entries (-2, 0, -1, +1); one a full alias span
    above (1024N) shares index and tag (0, +2, -1, +1: the second return is
    predicted at fetch, two fetch predictions are rejected). With N = 0
    every placement behaves alike and nothing is predicted at fetch.
  - **Reset sweep:** sites at index N - 1 and index 0 are trained, then the
    same program after a reset and the N-clock sweep gives exactly the
    cold counts. A loop at indices N - 3 .. N - 1 is predicted at fetch after
    the sweep, and run again from reset with no settle clocks (finishing
    before the sweep reaches its trained entries) is never predicted at
    fetch.

  The `btb_capacity_contract` testcase runs these with the scaled alias
  recovery, static and return prediction, the halt sweep and four random
  streams, on targets `n2d_rv32im_core_btb0`, `_btb512` and `_btb2048`; the
  default target (1024 entries) and `n2d_rv32im_core_btb256` run them
  inside the full architecture contract. Five mutants of `n2d_if`, each
  killed at 512 entries: a sweep that ends after 256 entries, an index one
  bit narrower, a tag shifted up one bit, a tag ignoring its top bit, and a
  lookup that hits during the sweep.

- the `n2d_pmon.h` configure sequence, compiled from
  `programs/pmon_configure.c` with the production header: ICACHE_DEMAND_ACCESS
  is driven on every fetch inside the configure function before its inhibit
  restore, and the counter must read exactly zero with the event selected
  and the mask restored; a counter the caller stopped stays stopped.

The `n2d_pmon_platform_events` target composes the event derivation with the
real `n2d_memory_arbiter` (`dv/platform/n2d_pmon_events_fixture.sv`). Every
cycle compares MEM_BACKPRESSURE with the arbiter's downstream request
valid-and-not-ready and MEM_MASTER_WAIT with any master valid-and-not-ready.
Directed phases contrast two-master contention with a ready backend and a
master waiting behind an outstanding transaction (77 only) with real
downstream refusal (33). Then 3,000 randomized cycles of three-master traffic,
random readiness, latency and response errors check events 14, 18, 19, 29,
30, 32 and 34 against an independent transaction model, and also MEM_OWNER_*
(87..91): exactly the owner of the accepted or outstanding transaction
(fetch, demand read, prefetch read with the prefetch marker driven on
randomized D reads, data write, debug) from acceptance through response,
never with MEM_BACKPRESSURE, each over 50 clocks. The seed defaults to
71. The cache hit/miss and uncached events are not yet covered by a focused
test; the performance baseline cross-checks them against the platform's cache
outputs and traffic.

```text
python3 tools/build/build.py test n2d_pmon_platform_events
```

Protocol checks hold both request types under backpressure, apply three-cycle
instruction and five-cycle data response latency, and halt on the first
accepted data request, requiring acknowledgement only at a drained boundary
and model-equivalent retirement after resume. The target records 25 MHz, seed
29, a 4,096-cycle logical budget, and a 180-second process timeout covering
the Verilator build, the M corner vectors and the compiled Doom fixed-point
kernel. The cocotb test has a 20-millisecond simulated-time bound.

Run:

```text
python3 tools/build/build.py plan n2d_rv32im_core --action test
python3 tools/build/build.py test n2d_rv32im_core --verilator /path/to/verilator
```

## Pipeline cases

The `n2d_rv32im_core` regression uses one public-port runner
(`dv/core/core_runner.py`) and one independent instruction-set model
(`Rv32imModel` in `dv/core/rv32im_model.py`).

The runner's responders are in order and pipelined: each port has at most one
outstanding request, a response arrives one or more cycles after acceptance,
and the next request may be accepted on the edge that samples the previous
response. Request ready and response latency are fixed patterns or seeded
random choices. The runner fails if a request is presented while a response is
still owed, if a held data request changes or is withdrawn, or if a fetch is
misaligned. Instruction requests may be withdrawn before acceptance.

Every observation is compared field by field with the model in lockstep. The
model owns registers, PC, the bounded CSR set, `minstret`, trap entry and MRET,
a Harvard instruction image (fetches past the image return EBREAK), a data
memory of at least 4 KiB, and access-error address sets. `mcycle` is not
architecturally predictable, so for an instruction that reads it the model
adopts the observed value. A halt, stall, or flush therefore passes only if
the architectural stream is unchanged. The compiled Doom-clock and capture
targets run their programs through the same runner.

Halt checks are boundary-based rather than cycle-exact: when `halt_ack_o`
rises no instruction or data response may be owed and no request may be
accepted, no observation may appear while halted, and after resume the first
fetch must be the model's next PC (zero after Reset-PC).

Directed cases (`dv/core/pipeline_cases.py`):

- every producer class (ALU, LUI, word and byte load, MUL, MULH, DIV, CSR
  read, JAL link) feeding every consumer class (ALU rs1 and rs2, store data,
  store address, branch compare, multiply operand, CSR operand) at
  instruction distances 1 to 4, covering load-use and MUL-use;
- a divide surrounded by held and slow loads and stores, with an immediate
  consumer of its result;
- taken BEQ, BNE, JAL, and JALR over three younger stores under random port
  timing, requiring that none reaches memory, and a not-taken branch whose
  store must;
- static prediction: a backward loop storing each count then exiting by
  mispredict recovery, also over 64 seeds of slow, stalling fetch where the
  predicted redirect and the mispredict flush twice while one stale response
  is owed (that response must be dropped); a never-taken backward branch whose speculatively
  fetched target stores must not reach memory while the fall-through store
  must; a backward JAL with its link consumed at once, forward taken branches
  and a predicted loop around a forward branch; misaligned backward branch
  and JAL targets trapping with cause 0 and no misaligned fetch request; a
  predicted target at a fetch-fault address trapping with cause 1 only when
  the branch is taken; and a 32-iteration two-instruction loop under
  one-cycle responses bounded near three clocks per iteration;
- return-address-stack prediction over one call/return program: a return
  with an empty stack, three-deep nesting with `ra` spilled to the stack,
  recursion twelve deep (overflowing the eight entries), a callee that
  replaces its return address so the stacked target is wrong and the
  speculatively fetched stores behind its call must not retire, a predicted
  return discarded by an older load's data trap and re-executed by the
  handler with a cleared stack, a predicted return to a misaligned `ra`
  trapping with cause 0, and back-to-back calls to a bare return; under the
  one-cycle responder, 16 seeds of random port timing, and a debug halt
  at every second clock offset, all model-checked with exact memory markers;
- branch-target-buffer aliasing: code one and two strides above a trained
  forward branch and a trained indirect jump (a stride is the larger of
  1 MiB and the core's alias span, 1 KiB per entry) shares their index and
  partial tag, so the fetch BTB predicts a never-taken branch taken, a taken
  branch to another target, an indirect jump to another register target and
  a non-transfer word taken; the direct aliases and the non-transfer are
  rejected in Q101H and the indirect one recovers in Q102H, each with no
  poison store retired and an exact marker sum, under the one-cycle responder and five random port timings. Removing
  the Q102H target check makes this case (and the return case) fail;
- serialized CSR access behind an in-flight load, multiply and store, exact
  `minstret` reads, a `minstret` write overriding its own count, an `mcycle`
  read, and ECALL through a trap handler;
- a load or store access error followed by each of ECALL, a store, a CSR
  write, an illegal word, a misaligned load, and a branch, requiring the
  access trap first and no younger effect;
- pin-level reset, halt, resume and Reset-PC without core-specific timing,
  including a halt requested while a fetch is owed;
- halt and reset during DIV/DIVU/REM/REMU over operands that need about 30
  divider iterations even with the early out;
- RV32M corner vectors: every ordered pair of twelve corner operands (zero,
  one, minus one, two, minus two, `INT_MIN`, `INT_MAX`, `INT_MIN + 1`,
  `0xFFFF`, `0x10000`, a mixed pattern, minus seven) plus 48 seeded random
  pairs, a third with 4- to 16-bit divisors, run through all eight M
  operations in one stream per 24 pairs. DIV is followed by REM and DIVU by
  REMU over the same operands; each pair's MUL feeds a MUL and that MULH an
  ADD at distance one, so MUL-to-MUL and MUL-use are crossed with every
  corner. This covers divide by zero and `INT_MIN / -1` overflow;
- quotient/remainder pairs that may share one division (adjacent, after an
  independent instruction, after a multiply, after an operand rewritten with
  its own value) and that must not (signedness change, changed operand,
  intervening divide over other operands), plus divide by zero and signed
  overflow pairs, under random port timing;
- an older load that faults while the younger DIVU is in flight, with the
  data latency swept so the kill lands in each divide phase; the handler
  resumes after the load and the re-executed DIVU and its REMU must match
  the model;
- a halt swept across every cycle offset of a program with a load, store,
  multiply, divide, forward taken branch, predicted backward loop,
  never-taken backward branch, misaligned-load trap, and JAL, then double
  halts at random offsets under random port timing;
- Reset-PC while halted at several offsets, after which execution restarts at
  zero with registers and CSRs preserved; and
- seeded random 160-instruction streams over ALU, upper-immediate, load,
  store, multiply, divide, forward branch and jump, bounded backward loops
  (an `x10` count decremented modulo 4, so a forward jump into the loop
  still exits), never-taken backward branches, CSR, misaligned, ECALL, and
  illegal instructions with injected fetch and data access errors (never on
  a loop-count update) and a trap handler that resumes past each trap
  (12 programs).

Finally the regression logs IPC (observations per cycle from reset) under an
always-ready, one-cycle responder for the compiled C signature, the generated
signature, a 200-instruction random stream, two Doom-shaped inner loops (a
64-pixel column draw with texture byte load, colormap byte load, byte store
and fixed-point step, and a 32-element multiply-accumulate dot product), and
the compiled Doom fixed-point kernel.

The Doom fixed-point kernel `programs/doom_math.c` (with
`doom_math_start.S`, stack at `0x2000`) is compiled with the Doom image's
`-Os` and linked with libgcc, so `FixedMul` is MUL plus MULH, `FixedDiv`
calls libgcc's `__divdi3` (DIVU/REMU pairs over 16-bit normalized divisor
halves, and the `__clz_tab` table), and `SlopeDiv` is one DIVU, the
sequences the Doom image executes. Its loop applies the per-seg and per-span
arithmetic of `R_ScaleFromGlobalAngle`, `R_PointToAngle` and `R_MapPlane` to
24 pseudo-random distances and angles. The image is also loaded as data
memory so the table loads read it. Every observation is model checked and
the stored signature must equal `0xA17419B9`, the value the same C source
produces on the host.

A directed multiply lifetime sweep places a load or store immediately after
MUL, then an ALU and second MUL that consume its result, followed by a
consumer of both results. Responses take 1, 2, 3, 8, 17 or 31 cycles, with
both successful and access-fault outcomes (24 programs). The independent
retirement model checks the older product, precise fault/handler restart and
all dependent values; an explicit stored-signature check confirms the final
result. This targets Q104 product lifetime while the multiplier registers keep
clocking under a memory hold, including younger-work cancellation on a fault.

### Fixed-point fixture provenance

The fixture adapts `FixedMul` and `FixedDiv` from `doomgeneric/m_fixed.c`
and `SlopeDiv` from `doomgeneric/tables.c` in the pinned DoomGeneric archive
owned by the [third-party manifest](../../../../src/nand2doom/sw/third_party/manifest.json).
Its source header preserves Id Software and Simon Howard's copyright notices
and declares GPL-2.0-or-later; the [existing license text](../../../../src/nand2doom/sw/third_party/DOOMGENERIC-LICENSE)
applies to this adapted fixture. The freestanding type substitutions, local
absolute-value helper, casts and `noinline` attributes keep the arithmetic
useful for RV32M verification. The deterministic loop and signature store
are the project-owned test driver. The independent RV32M retirement model
and the fixed signature check verify the adapted arithmetic after compilation.

The regression reports IPC, retired instructions and divide hold cycles for
each kernel. [Issue #70](https://github.com/amichai-bd/nand2anything/issues/70)
requires final-head focused and affected-consumer RV32M checks, plus matched
production Doom before/after PMON multiply/divide busy fractions, IPC and
frame-rate measurements on the timing-faithful SDRAM backend at 25 MHz.
Record actual firmware, source, configuration and tool identities; retain
separate matching-state semantic and pixel correctness gates. Kernel results
alone do not satisfy this integrated simulation acceptance.

The production comparison runs the
[native performance harness](../platform/DV.md#native-performance-harness)
once at the base commit and once at the review head, sequentially and with
the same command:

```sh
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant production --frames 2
```

Both runs must report the same production image, ELF and capture identity
from their `manifest.json`, so only the RTL differs. The comparison reads the
two complete gameplay PMON intervals: the `divide` class (MULDIV_HOLD) and
the `mul_use` class (MUL_USE_HOLD) as the multiply/divide busy fractions, the
gameplay IPC, cycles per frame and frames per second at 25 MHz. Gameplay
frames end at a framebuffer bank swap that waits for the VGA raster, so
cycles per frame move in whole 420,000-cycle rasters and a saving shows up
only when the render time crosses a raster boundary; the per-frame
`swap_wait_cycles_per_frame` records the slack. The run also reports the
pre-input scene framebuffer and VGA CRCs, which must match the pinned scene
pair; the gameplay frames after the scene run on real time and are not
pinned.

The static-prediction comparison
([issue #143](https://github.com/amichai-bd/nand2anything/issues/143)) and
the return-address stack and branch target buffer comparison
([issue #259](https://github.com/amichai-bd/nand2anything/issues/259)) use
the same base-then-head discipline. On the SDRAM backend it runs the
production command above and the state-qualified render-verification
workload; on the fast backend it runs render-verification only:

```sh
python3 src/nand2doom/tools/n2d_perf.py --backend <sdram|fast> --variant render-verification --frames 2
```

Render-verification renders identical tics at both commits, so its gameplay
IPC and scene cycles are a like-for-like comparison, and its oracle (states,
CRCs, pixel hashes) must pass at both. The comparison reads the gameplay
IFETCH_WAIT share, BRANCH_REDIRECT, BRANCH_PREDICT_TAKEN and BRANCH_MISPREDICT
summed over the gameplay PMON intervals, and cycles per frame with the same
raster quantization as above.

Actual Quartus embedded-multiplier mapping, resource use and 25 MHz timing
qualification for both supported boards are deferred to
[issue #126](https://github.com/amichai-bd/nand2anything/issues/126), alongside
physical validation. They are not merge gates for issue #70's simulation
delivery. Preserve DE10-Lite compatibility; simulation performance is not
physical FPS or evidence of DSP mapping, fit or timing closure.

## Multiply/divide unit

The `n2d_muldiv` target drives the unit's issue interface exactly as
`n2d_ctrl` does and checks results against `m_result` in `rv32im_model.py`.
An independent latency model of the documented early-out rules gives the
exact edge on which each divide result becomes valid, and a model of the
reuse rule says which divides must finish at issue.

- 400 operand pairs (the 144 ordered corner pairs above plus 256 seeded
  random pairs, a third with short divisors) through MUL, MULH, MULHSU and
  MULHU in one shuffled stream with up to one issue per cycle and random
  idle gaps; every product word must appear exactly two edges after its
  issue edge.
- The same pairs through DIV, REM, DIVU, REMU, REM, DIV, so each signedness
  is first computed and then reused, with exact latency, results held for
  zero to three cycles before consume, and operand ports scribbled after
  issue.
- Kill on every edge from issue to after completion for five operand
  classes (long, signed small, overflow, quotient zero, divide by zero) and
  both signednesses, then the paired REM/REMU and a repeat: only a divide
  that completed before the kill may be reused. Kill on the issue edge wins
  over the issue.
- Reset during iterations cancels the divide. A separate signed/unsigned
  case completes and consumes a divide and paired remainder, proves reuse
  latency before reset, then repeats identical operands after reset and
  requires fresh latency before the remainder may reuse again. Multiplies
  issue back to back while a divide iterates.

The target records 25 MHz, seed 70, a 60,000-cycle bound and a 120-second
process timeout.

```text
python3 tools/build/build.py plan n2d_muldiv --action test
python3 tools/build/build.py test n2d_muldiv
```

The PMON selector and platform-input checks include legal IDs 94..97 for
write-buffer occupancy/blocked-miss clocks and prefetch deferred clocks/canceled
intent, with ten known input pulses each
and unsupported ID 98 rejected. Cache-level behavior owns the
origins of these events ([memory DV](../memory/DV.md)).
