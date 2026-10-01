# nand2mario memory substrate microarchitecture

## Storage and ports

`n2m_dual_port_ram` uses one unpacked array of `DATA_WIDTH`-bit words and only
canonical register/memory-port forms; it owns no clocked process. Port A is
one `N2A_MEM_WRITE_LANES` write port clocked by `clk_a_i` (enabled by
`write_a_i && !reset_a_i`), one `N2A_DFF_RST` valid register, and one
`N2A_DFF_EN` data register enabled by `read_a_i && !reset_a_i` whose next
value is `write_a_i ? write_data_a_i : memory[address_a_i]`. The array read
stays inside the register process, so the shape remains a conventional
inferred byte-enable RAM with a same-port bypass; an assertion requires all
lanes enabled for that collision. There is no combinational array copy or
read-modify-write path.

Port B is one `N2A_DFF_RST` valid register and one `N2A_MEM_READ_EN` port
enabled by `read_b_i && !reset_b_i`, instantiated inside a generate branch on
`clk_a_i` (single-clock) or `clk_b_i` (dual-clock). Because the A write port
and the B read port both use nonblocking assignments, the single-clock
mixed-port collision observes the old array word. Dual-clock same-address
overlap is not assigned a data value; two assertions enforce the owner
precondition on both observation clocks.

## Valid and reset state

Each port registers its read enable into `read_valid_*_o` with synchronous
reset priority. Reset also gates the write and read enables, so a request
presented during reset neither writes the array nor updates the data
register. Read data has no reset and updates only for a read. The memory array
has neither reset nor initialization, avoiding a reset sweep that would inhibit
block-memory inference.

## Elaboration checks and assertions

Four `N2A_ASSERT_PARAM` checks (labels `g_invalid_data_width`,
`g_invalid_depth`, `g_invalid_addr_width`, `g_invalid_byte_lanes`) reject
unsupported width, depth, address-width, and lane configurations at time zero
with the same messages as before; the internal safe dimensions exist only so
the diagnostic is reached, never as a clamp. Common assertion macros require known controls and write data
outside reset. They reject partial same-port read/write and forbidden
dual-clock same-address overlap.
Assertions affect simulation only and do not change synthesis behavior.

## Provenance boundary

The [source lineage](../source-lineage.md#pinned-source-and-reproducibility) is
the sole owner of the pinned revision and exact hashes for the interface
package, Intel RAM wrapper, and simulation RAM evidence. It classifies all
three as unlicensed behavior evidence requiring an independent rewrite.

This RTL does not copy their generated-package body, vendor `altsyncram`
branch, preload parser, simulation randomization, macro layer, or
implementation structure. The narrowed contract above and its fresh
Python/Verilator tests are the authoritative nand2anything implementation.

## Source ownership

- [Product RTL](../../../../src/nand2mario/rtl/memory/n2m_dual_port_ram.sv)
- [Public-port Python DV](../../../../src/nand2mario/dv/memory/test_dual_port_ram.py)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
