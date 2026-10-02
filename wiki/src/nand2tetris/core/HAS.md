# Hack core high-level architecture

This is the **Hack core** contract. The
[project architecture](../../../project/architecture.md) owns the complete
Tetris hardware/toolchain/Jack-OS/game destination, whose ISA is standard
Hack. The behavior and tests below cover the ALU, CPU and a bounded smoke
composition; the complete computer is owned by the
[system HAS](../system/HAS.md). The
[software tools](../../../tools/n2t-sw/SPEC.md) own the system memory map
shared by the toolchain, emulator and computer RTL.

## Purpose and scope

The nand2tetris core implements the Hack instruction architecture
directly in modern SystemVerilog. The repository name describes the learning lineage; it
does not require NAND decomposition. This slice contains the existing
combinational ALU, a CPU that retires one instruction per enabled clock, and
a deliberately bounded computer smoke composition. The complete computer
that composes this core is owned by the [system HAS](../system/HAS.md).

This page owns externally visible core behavior. The [MAS](MAS.md) owns the
selected implementation and integration limits, and the [DV plan](DV.md) owns
verification. Display, keyboard and FPGA integration remain outside this slice; the
assembler, VM translator, compiler and emulator are the
[software tools](../../../tools/n2t-sw/SPEC.md).

## ALU contract

`hack_alu` implements the standard six-control Hack operation over two 16-bit
operands. In order it may zero and complement X, zero and complement Y, choose
bitwise AND or modulo-`2^16` addition, and complement the result. `zr_o` is one
exactly for a zero result and `ng_o` is result bit 15. All 64 binary control
words are valid. The block is combinational and has no clock, reset, state, or
latency.

The complete port contract remains visible in
[`hack_alu.sv`](../../../../src/nand2tetris/rtl/core/hack_alu.sv).

## CPU contract

`hack_cpu` accepts one instruction on each rising edge when synchronous
active-high `rst_i` is low and `step_i` is high. While `step_i` is low the
CPU holds A, D and PC and asserts no memory write, whatever instruction is
presented; the integration may therefore spend extra clocks fetching the
instruction and its M operand before stepping. Tied high, the CPU retires
one instruction per clock exactly as before. It treats `instruction_i[15]=0` as an A-instruction
and `instruction_i[15]=1` as a C-instruction. Thus the two normally fixed C
prefix bits do not add an illegal-instruction class, matching the simple Hack
hardware decode.

| Port | Direction | Width | Contract |
| --- | --- | --- | --- |
| `clk_i` | input | 1 | 25 MHz integration clock. |
| `rst_i` | input | 1 | Synchronous reset; clears A, D, and PC on the edge and suppresses writes while high. |
| `step_i` | input | 1 | Retire enable; low holds all state and suppresses the M write. Must be known. |
| `instruction_i` | input | 16 | Current instruction for `instruction_address_o`. |
| `memory_read_data_i` | input | 16 | Already-valid current M operand when a C-instruction selects M. |
| `instruction_address_o` | output | 15 | Current PC / ROM word address. |
| `memory_address_o` | output | 15 | Current A register bits 14:0. |
| `memory_write_data_o` | output | 16 | Current C-instruction ALU result. |
| `memory_write_enable_o` | output | 1 | High before the edge exactly for a C-instruction selecting the M destination; low during reset. |
| `a_o`, `d_o` | output | 16 each | Architectural A and D state for integration and verification. |

An A-instruction loads A from its zero-extended 15-bit literal and increments
PC modulo `2^15`. A C-instruction selects D as X and A or
`memory_read_data_i` as Y, applies its six ALU controls, independently enables
A, D, and M destinations, and evaluates its three jump bits against the same
result. A taken jump loads PC from the pre-edge A value; otherwise PC
increments. M writes likewise use the pre-edge A address. These rules remain
true when a C-instruction simultaneously selects A and M.

`memory_read_data_i` is a ready-data interface, not a request/response
handshake. Its provider owns any latency adaptation, normally by holding
`step_i` low until the operand is valid, as the system does with a two-clock
instruction.

## Bounded computer-smoke contract

`hack_computer_smoke` composes the CPU with the common 256x16
[`n2a_sync_ram`](../../common/memory/HAS.md). It exposes the CPU's ROM
address and accepts an externally supplied ROM word so the owned Python test
can generate the program without an assembler or committed ROM artifact.

The common RAM has a registered one-cycle read, while the CPU M-source operand
is already-valid in its execution cycle. The smoke composition therefore
supports RAM destinations but intentionally rejects every C-instruction that
selects M as an ALU source. It also rejects an attempted memory access above
RAM address 255. This is an asserted integration boundary, not a claim of full
Hack memory compatibility. A future complete computer must provide the
specified ready operand, for example through a latency-owning adapter or a
different memory wrapper.

The owned smoke program uses only the supported subset: A literals, `D=A`,
`D=D+A`, a taken `D;JGT`, and `M=D`. It must reach a write of value 5 to
RAM[0]; the fail path loops without producing that signature.

## Invalid and unknown inputs

`step_i` must always be known. When `step_i` is high the instruction must be
a known binary value and, when that C-instruction selects M,
`memory_read_data_i` must also be known. Unknowns are outside the
architecture; assertions localize violations in simulation.

## Acceptance

- RTL is synthesizable, architecture-level SystemVerilog with explicit widths
  and no primitive-gate hierarchy.
- Verilator compiles both CPU and smoke compositions under the repository's
  warning-as-error policy.
- A public-port Python model checks CPU transitions and pre-edge write effects,
  including held cycles with `step_i` low.
- A separately generated bounded program takes the intended branch and leaves
  the observable RAM[0] signature 5.
