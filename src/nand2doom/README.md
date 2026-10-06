# nand2doom (`n2d`)

RISC-V platform RTL, Python DV, firmware, Doom-facing software, and integration
specific to nand2doom belong here. Reuse common blocks and share neutral
RISC-V components with nand2linux when their contracts truly match. The
default system clock is 25 MHz.

Implemented slices:

- [`rtl/core/n2d_rv32i_decode_alu.sv`](rtl/core/n2d_rv32i_decode_alu.sv):
  combinational RV32I `OP` and `OP-IMM` decode and ALU slice.
- [`rtl/other/n2d_framebuffer_vga.sv`](rtl/other/n2d_framebuffer_vga.sv): one
  320x200x8 embedded framebuffer, atomic dual-bank RGB444 palette, and centered
  2x VGA scanout through the common timing block.
- [`rtl/other/n2d_system.sv`](rtl/other/n2d_system.sv): synthesizable RV32IM,
  caches, precise UART debug, PS/2 MMIO with the JTAG keyboard endpoint,
  uncached framebuffer/palette, VGA, system registers, and external
  line-memory boundary.
- [`dv/platform/n2d_c_runtime_system.sv`](dv/platform/n2d_c_runtime_system.sv):
  serial-load wrapper around the product top and fast SDRAM model.
- [`dv/platform/n2d_integrated_system.sv`](dv/platform/n2d_integrated_system.sv):
  simulation-only reset-preload wrapper for the deterministic fast smoke.

Build the owned freestanding validation image with:

```text
python3 src/nand2doom/tools/n2d_image.py --output workdir/software/n2d_validation
```

Run fast manifest-preloaded end-to-end coverage with `n2d_integrated_system`.
Run the separate real-wire image-load contract with `n2d_c_runtime_system`.

Plan a hardware-free host load with
`python src/nand2doom/tools/n2d_uart.py --dry-run load workdir/software/n2d_validation/manifest.json --verify`.
The [host UART specification](../../wiki/tools/n2d-uart/SPEC.md) documents live
debug, native Windows transport, pre-open validation, and explicit resume.
