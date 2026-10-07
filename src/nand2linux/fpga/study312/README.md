# #312 study: 100 MHz memory-domain Quartus feasibility project (not a product build)

Standalone synthesis/fit/STA project for the
[memory clock domain](../../../../wiki/src/nand2linux/platform/memory-clock-domain.md)
target on the DE2-115 device (EP4CE115F29C7). It is study evidence only:
no board image, never programmed, not part of any product or regression
target.

- `n2l_study312_top.sv`:
  - one `altpll`: 25 MHz `clk_cpu`, 100 MHz `clk_mem`, and 100 MHz at
    -3000 ps for `DRAM_CLK`;
  - `clk_cpu` registers standing in for the cache TQ side (virtual pins);
  - the 4:1 crossing with aligned-edge view registers;
  - the MC and the SDRAM controller in `clk_mem`;
  - command and address outputs through I/O-element registers.
- `n2l_study312_*.sv`: copies of the product modules carrying the study's
  timing fixes:
  - read-queue take registered and candidate selected from next state;
  - MC arbitration scan and forward check registered;
  - DQ out, output enable and input in I/O registers;
  - `mem_last` registered.
- `n2l_study312.sdc`: the target SDC (I/O budget of `n2l_de2_115.sdc`
  against the shifted clock, the read-capture and slow-to-fast multicycles,
  the fast-to-slow multicycle from the view registers).
- Pins: the DRAM pins of `n2l_de2_115.qsf`, plus `DRAM_DQ[31:16]` from the
  Terasic DE2-115 pin table.

Run (Quartus 25.1 Std, from this directory):

```text
quartus_map n2l_study312 && quartus_fit n2l_study312 && quartus_sta n2l_study312 --do_report_timing && quartus_sta -t sta_focus.tcl
```
