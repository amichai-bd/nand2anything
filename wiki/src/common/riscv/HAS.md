# Common RV32 register file

[`n2a_rv32_regfile`](../../../../src/common/rtl/n2a_rv32_regfile.sv) is the
project-neutral RV32 integer register state shared by nand2doom and nand2linux,
independently written here. Decode, forwarding, privilege, traps and address
maps stay with each project; the [RISC-V ownership boundary](../../riscv/ownership.md)
owns promotion of further blocks.

## Interface

One 25 MHz clock, synchronous active-high reset, two combinational read ports,
one synchronous write port.

| Port | Dir | Width | Contract |
| --- | --- | ---: | --- |
| `clk_i` | in | 1 | 25 MHz clock. |
| `rst_i` | in | 1 | Synchronous active-high reset. |
| `read_a_index_i`, `read_b_index_i` | in | 5 each | Independent source indices. |
| `read_a_data_o`, `read_b_data_o` | out | 32 each | Current values, combinational. |
| `write_enable_i` | in | 1 | One update on the rising edge. |
| `write_index_i` | in | 5 | Destination index. |
| `write_data_i` | in | 32 | Destination value. |

- Reset clears `x1`-`x31` and wins over a same-edge write.
- `x0` reads zero and ignores writes.
- Reads before an enabled edge return the old value, after it the new value;
  no write-through bypass.
- All indices are valid; inputs must be known. An unknown read index, write
  enable or enabled-write payload violates the interface.

## Architecture

31 words for `x1`-`x31`; one `always_comb` read mux pair; one
`N2A_MEM_WRITE_RST` form (reset sweep, then a write enabled by
`write_enable_i && write_index_i != 0`), not an inferred RAM. Assertions cover
known indices, controls, payload and `x0` outputs. No bypass, latch, clock gate
or project package.

## Consumers and change boundary

| Consumer | Use | Target |
| --- | --- | --- |
| nand2doom | Instantiated directly in both cores | `n2d_rv32_regfile` |
| nand2linux | DV wrapper `n2l_shared_regfile_consumer`; the product pipeline uses its own forwarding `n2l_regfile` | `n2l_shared_regfile_consumer` |

Wrappers may rename ports but not add state or change reset or same-cycle
timing. A change to width, reset value, write priority, read timing or
same-cycle semantics updates both consumer specs and passes all three
regressions in [DV](DV.md).
