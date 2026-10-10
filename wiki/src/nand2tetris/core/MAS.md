# Hack core microarchitecture

## ALU

`hack_alu` is one combinational module with explicit intermediates for
zero/complement operand processing, AND or modulo-add selection, optional
result complement, and flags. It has no project-common dependency.

## CPU state and decode

`hack_cpu` contains three architectural registers: 16-bit A, 16-bit D, and a
15-bit PC, each an `N2A_DFF_RST_EN` register enabled by `step_i`. One blocking `always_comb` block
computes the next A, D, and PC: an A-instruction loads A and advances PC; a
C-instruction applies the independent destination enables and one PC decision
that jumps to the pre-update A value. A-instructions leave D
unchanged. C-instructions use independent destination enables and always make
one PC decision.

The existing `hack_alu` is instantiated directly. Instruction bits `[11:6]`
drive its controls, bit 12 selects A versus the ready M operand, bits `[5:3]`
select A/D/M destinations, and bits `[2:0]` select the jump predicate. The
predicate is combinational from the ALU zero and negative flags. Because all
nonblocking state changes occur together, the combinational memory address and
jump target naturally use the pre-edge A value.

Memory-write enable is combinationally gated with reset and `step_i`, so an
asserted reset cannot expose a write before its clearing edge and a held
cycle writes nothing. Simulation assertions require a known `step_i`, and
while stepping a known instruction and, only when selected, a known M
operand.

## Smoke composition and common RAM

`hack_computer_smoke` instantiates `hack_cpu` with `step_i` tied high and
`n2a_sync_ram` with `DATA_WIDTH=16`, `DEPTH=256`, and `ADDR_WIDTH=8`. The RAM port receives the
low eight A bits and the CPU's pre-edge ALU result/write enable. Its registered
read output is exposed for the final signature observation and also wired to
the CPU input.

That wire does not turn the registered output into a same-cycle operand. Two
assertions keep the bounded composition honest:

- any M-source C-instruction fails because this composition has no latency
  adapter;
- any selected read or write with nonzero A bits `[14:8]` fails because this
  physical smoke RAM has only 256 words.

The program writes with an A-source/D-source ALU expression, so it does not
violate the first boundary. On the edge after the write, the read-first common
RAM publishes the newly stored RAM[0] value, which is the durable smoke
signature checked through the public port.

## Invariants

- Reset leaves A, D, and PC zero and cannot write memory.
- Each non-reset edge with `step_i` high retires exactly the presented
  instruction; an edge with `step_i` low changes nothing.
- A- and D-destination updates never affect the pre-edge M address or jump
  target.
- PC wraps at 15 bits.
- ALU flags and the write data describe the same result used for destinations
  and jump evaluation.
- The smoke top never silently interprets stale synchronous-RAM data as M.

## Reuse and ownership

The CPU reuses the project Hack ALU and common assertion macros. The smoke top
reuses the common RAM without changing its registered-read/read-first contract.
Project-specific decode and architectural state belong to the product
[`hack_cpu.sv`](../../../../src/nand2tetris/rtl/core/hack_cpu.sv), which uses
[`hack_alu.sv`](../../../../src/nand2tetris/rtl/core/hack_alu.sv).
The narrow smoke-memory policy belongs to the DV composition
[`hack_computer_smoke.sv`](../../../../src/nand2tetris/dv/core/hack_computer_smoke.sv).
None of this project-specific policy is promoted to common.

## First sky130hd floorplan

`hack_cpu` has no on-chip memory. Its first ASIC floorplan is an
OpenROAD-flow-scripts design config, not a result database. These inputs use
`asic/<flow>/<platform>/<design>/` under the repository's
[canonical layout contract](../../../../AGENTS.md#canonical-layout-and-reuse).
RTL stays in `rtl/core/`, verification in `dv/core/`, and generated physical
design output in `workdir/`:


- [`config.mk`](../../../../src/nand2tetris/asic/openroad/sky130hd/hack_cpu/config.mk)
- [`constraint.sdc`](../../../../src/nand2tetris/asic/openroad/sky130hd/hack_cpu/constraint.sdc)

Platform `sky130hd`, top `hack_cpu`, Verilog inputs `hack_alu.sv` and
`hack_cpu.sv` only. `clk_i` is constrained at 40 ns because the
[CPU contract](HAS.md) names that port as the 25 MHz integration clock. The
DE2-115 oscillator is 50 MHz; the board PLL, not this SDC, produces the
25 MHz domain. The 256x16 smoke RAM is not in this netlist. The config does
not vendor OpenROAD or the PDK, and it does not select `n2a_sync_ram_asic.sv`.
A GDS run is not part of this configuration.
