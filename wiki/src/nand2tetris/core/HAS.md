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

## ASIC floorplan

sky130hd OpenROAD-flow-scripts inputs
([`config.mk`](../../../../src/nand2tetris/asic/openroad/sky130hd/hack_cpu/config.mk),
[`constraint.sdc`](../../../../src/nand2tetris/asic/openroad/sky130hd/hack_cpu/constraint.sdc),
[layout](../../../../AGENTS.md#canonical-layout-and-reuse)): top `hack_cpu`
(no on-chip memory) from `hack_alu.sv` and `hack_cpu.sv`, `clk_i` at 40 ns. No
smoke RAM, vendored PDK, `n2a_sync_ram_asic.sv` or GDS run.

