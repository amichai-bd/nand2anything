# Common RV32 register-file architecture

## Purpose and ownership

The common RV32 register file is the project-neutral architectural state block
shared by nand2doom and nand2linux. This page owns its observable interface and
behavior. The [MAS](MAS.md) owns the selected implementation and the
[DV plan](DV.md) owns verification. CPU decode, forwarding, privilege, traps,
address maps, and software policy remain with each project.

The implementation is independently written in this repository and proven by
two consumers. It does not derive from reference product RTL.

## Interface and timing

[`n2a_rv32_regfile`](../../../../src/common/rtl/n2a_rv32_regfile.sv) has one
25 MHz clock, synchronous active-high reset, two independent combinational read
ports, and one synchronous write port.

| Port | Direction | Width | Contract |
| --- | --- | ---: | --- |
| `clk_i` | input | 1 | Functional 25 MHz clock. |
| `rst_i` | input | 1 | Synchronous active-high reset. |
| `read_a_index_i`, `read_b_index_i` | input | 5 each | Independent architectural source indices. |
| `read_a_data_o`, `read_b_data_o` | output | 32 each | Current source values, combinationally selected. |
| `write_enable_i` | input | 1 | Enables one update on the rising edge. |
| `write_index_i` | input | 5 | Architectural destination index. |
| `write_data_i` | input | 32 | Destination value. |

Reset clears `x1` through `x31` and wins over an enabled write on the same
edge. `x0` always reads as zero and ignores writes. For an enabled nonzero
destination, reads before the rising edge return the old value and reads after
the edge return the new value; there is no write-through bypass.

All five-bit indices are valid. Inputs must be known binary values. An unknown
read index, write enable, or enabled-write payload violates the interface.

## Consumers and compatibility

- nand2doom instantiates `n2a_rv32_regfile` directly in both cores. The
  `n2d_rv32_regfile` verification target exercises the common module with
  the shared register-file oracle.
- nand2linux instantiates the common module in its DV consumer wrapper
  (`n2l_shared_regfile_consumer`) below its state-update/observation ports.
  The Linux product pipeline uses its own forwarding `n2l_regfile`; Linux
  privilege and platform policy do not enter this block.

Both consumers must compile and pass their focused Python/Verilator checks
whenever this contract changes.
