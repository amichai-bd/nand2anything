# Common RV32 register-file microarchitecture

## Selected implementation

`n2a_rv32_regfile` contains 31 explicit 32-bit storage words for `x1` through
`x31`; `x0` has no storage. One `always_comb` process implements both read
muxes. One `N2A_MEM_WRITE_RST` register-file form owns all stored words, with
synchronous reset priority (sweeping `x1..x31` to zero) followed by one
indexed write enabled by `write_enable_i && write_index_i != 0`.

The sweep is the canonical register-file form, not an inferred RAM; the block
has no clocked process of its own. It reuses common assertions for known
indices and write controls, a known enabled-write payload, and both `x0`
outputs. These assertions document four-state intent; the supported Verilator
flow is two-state, so Python reference checks establish behavior.

There is no bypass, forwarding, latch, secondary clock, generated clock,
clock gate, privilege state, or project package dependency. Project wrappers
may rename ports but must not add state or change reset and same-cycle timing.

## Change boundary

Changing a width, reset value, write priority, read timing, or same-cycle
semantics is a shared interface change requiring both consumer specifications
and all three regressions to change together. Decode, ALU, CSR, trap, and
pipeline policy require separate ownership and promotion evidence.
