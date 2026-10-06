# nand2mario interrupts microarchitecture

[`n2m_interrupts`](../../../../src/nand2mario/rtl/interrupts/n2m_interrupts.sv)
holds one five-bit `N2A_DFF_RST` register `flags_q`. Its next value is
computed in one `always_comb` in the HAS priority order:

```text
flags_d = flags_q | source_set_i
if (write_if) flags_d = io_request_i.write_data[4:0]
flags_d = flags_d & ~interrupt_ack_i
```

`write_if = io_request_i.valid && io_selected_o && io_request_i.write` and
`io_selected_o = io_request_i.address == 16'hFF0F`. The response is
combinational: `valid = io_request_i.valid && io_selected_o`, `fault = 0`,
`read_data = {3'b111, flags_q}`. `interrupt_flags_o = flags_q`.

Simulation-only fatal assertions require known controls, known access
fields and write data, and a one-hot-or-zero acknowledge.

## Source ownership

- [RTL](../../../../src/nand2mario/rtl/interrupts/n2m_interrupts.sv)
- [Python model](../../../../src/nand2mario/dv/interrupts/interrupts_model.py)
  and [focused test](../../../../src/nand2mario/dv/interrupts/test_interrupts.py)
- Registry target `n2m_interrupts` in
  [`targets.json`](../../../../src/nand2mario/cfg/targets.json)
