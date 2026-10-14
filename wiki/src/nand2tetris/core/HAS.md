# Hack core architecture

The standard Hack ALU and CPU in plain SystemVerilog (no NAND decomposition),
plus a bounded smoke composition. The [system HAS](../system/HAS.md) owns the
complete computer; the [software tools](../../../tools/n2t-sw/SPEC.md) own the
shared memory map and toolchain.

## ALU contract

[`hack_alu`](../../../../src/nand2tetris/rtl/core/hack_alu.sv) is combinational
(no clock, reset or state) over two 16-bit operands with six controls: in order
it may zero and complement X, zero and complement Y, choose AND or
modulo-`2^16` addition, and complement the result. `zr_o` is one exactly for a
zero result; `ng_o` is result bit 15. All 64 control words are valid.

## CPU contract

[`hack_cpu`](../../../../src/nand2tetris/rtl/core/hack_cpu.sv) retires one
instruction per rising edge with `rst_i` low and `step_i` high.
`instruction_i[15]=0` is an A-instruction, `1` a C-instruction (the two fixed
C prefix bits add no illegal class).

| Port | Dir | Width | Contract |
| --- | --- | --- | --- |
| `clk_i` | in | 1 | 25 MHz clock. |
| `rst_i` | in | 1 | Synchronous reset: clears A, D, PC; suppresses writes while high. |
| `step_i` | in | 1 | Retire enable; low holds A, D, PC and suppresses the M write. Must be known. |
| `instruction_i` | in | 16 | Instruction at `instruction_address_o`. |
| `memory_read_data_i` | in | 16 | Already-valid M operand when selected. |
| `instruction_address_o` | out | 15 | Current PC. |
| `memory_address_o` | out | 15 | A bits 14:0. |
| `memory_write_data_o` | out | 16 | Current ALU result. |
| `memory_write_enable_o` | out | 1 | High before the edge exactly for a C-instruction selecting M; low in reset or with `step_i` low. |
| `a_o`, `d_o` | out | 16 each | Architectural A and D. |

- A-instruction: A loads the zero-extended 15-bit literal; PC increments
  modulo `2^15`; D unchanged.
- C-instruction: X is D, Y is A or `memory_read_data_i` (bit 12); controls are
  bits 11:6; destinations A, D, M (bits 5:3) are independent; jump bits 2:0
  test the same result's `zr`/`ng`. A taken jump loads PC from the **pre-edge**
  A; M writes use the pre-edge A even when A is also a destination.
- `memory_read_data_i` is ready data, not a handshake; the provider holds
  `step_i` low until the operand is valid (the system uses two clocks).
- `step_i` must be known; while stepping the instruction, and a selected M
  operand, must be known. Assertions localize violations.

A, D and PC are `N2A_DFF_RST_EN` registers enabled by `step_i`, next values
from one `always_comb`; write enable is gated combinationally by reset and
`step_i`; flags, write data, destinations and jump use one ALU result.

## Bounded smoke composition

`hack_computer_smoke` ([DV top](../../../../src/nand2tetris/dv/core/hack_computer_smoke.sv))
ties `step_i` high and uses a common 256x16
[`n2a_sync_ram`](../../common/memory/HAS.md) (`ADDR_WIDTH=8`, low eight A
bits). The test supplies ROM words from the exposed PC. Because the RAM read is
registered and the CPU expects a same-cycle M operand, assertions reject every
M-source C-instruction and any access with nonzero A bits 14:8; this is a
declared boundary, not Hack memory compatibility. The program uses A literals,
`D=A`, `D=D+A`, a taken `D;JGT` and `M=D`, and must write 5 to RAM[0], which the
read-first RAM publishes on the next edge; the fail path loops without it.

## ASIC estimates

`hack_cpu` alone (no on-chip memory), from the same RTL on each target. The
whole computer, logic-only and as the IHP full chip with SRAM and pads, is in
the [chip estimates](../chip/HAS.md#estimates).
[`asic.py`](../../../tools/asic/SPEC.md) runs ORFS 26Q2 with
[`hack_cpu.mk`](../../../../src/nand2tetris/asic/openroad/hack_cpu.mk) plus one
`config.mk`/`constraint.sdc` pair per platform. The product clock is 25 MHz;
faster clocks are **study clocks** from `sweep` (CTS-stage estimate), each
confirmed by a full `finish` run. IO paths carry 20% input and 20% output
budgets. Numbers are estimates at the stated corner. They are not sign-off
and not silicon.

| Item | FPGA (Quartus) | IHP SG13G2 | sky130hd | ASAP7 (predictive) |
| --- | --- | --- | --- | --- |
| Corner | Slow 1200 mV 85 C | typ 1.20 V 25 C | tt 1.80 V 25 C | TT 0.7 V (TC) |
| Size at 25 MHz | 172 LEs, 47 registers (EP4CE115F29C7) | 1,106 cells, 12,284 um² | 787 cells, 5,573 um² | 815 cells, 80.6 um² |
| Core / die area | — | 28,181 / 41,957 um² | 10,509 / 11,431 um² | 179 / 242 um² |
| Setup / hold slack at 25 MHz | 29.10 / 0.40 ns | 21.21 / 0.30 ns | 20.13 / 0.48 ns | 23.44 / 0.06 ns |
| Power at 25 MHz | — | 0.15 mW | 0.17 mW | 0.005 mW |
| Reg-to-reg fmax, 25 MHz-synthesized netlist | 91.8 MHz | 244 MHz | 211 MHz | 1,389 MHz |
| Fastest met clock, IO budgets included | — | 286 MHz (3.5 ns; fails 3.0) | 167 MHz (6 ns; fails 5) | 1,250 MHz (0.8 ns; fails 0.6) |
| Finish at that clock | — | met: setup 0.10 ns, 1,316 cells, 1.88 mW | met: setup 0.19 ns, 814 cells, 1.17 mW | met: setup 0.019 ns, 852 cells, 0.27 mW |
| DRC | — | route 0. KLayout 12, all global density and fill-coverage rules (`M1–M5.j/k`, `M2–M5Fil.h/k`, `TM1/TM2.c/d`, `AFil.g/g1`); these are chip-level fill obligations on a bare 205 um block, with no spacing or width rule | route 0, KLayout 0 | route 0. KLayout 52 deck findings (M4 tip/run-length, via-width, LIG and M1 spacing); not gated, since ASAP7 is timing and area only |
| GDS | Not applicable | Yes | Yes | Yes |

**FPGA column.** A study fit of `hack_cpu` alone: Quartus 25.1std.0 on
EP4CE115F29C7, 40 ns clock on `clk_i`, the other ports virtual pins,
`derive_clock_uncertainty`. The [system build](../system/HAS.md#synthesis-results)
is the board-level evidence: 1,546 LEs for the whole computer, 47.97 MHz
system Fmax.

The reg-to-reg row is measured on the netlist synthesized for 25 MHz, where
ABC targets 40 ns. Synthesizing for a study clock rebuilds the netlist for
speed: for example, IHP at 3.5 ns has 329 MHz reg-to-reg, which is why its
fastest met clock (286 MHz) exceeds the 244 MHz in the row. At that 25 MHz
netlist, IHP typ is about 1.2x sky130hd tt and ASAP7 about 5.7x IHP typ,
register to register. IHP cells take about 2x sky130hd area per function.
