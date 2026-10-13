# Hack ASIC chip

[`hack_chip`](../../../../src/nand2tetris/rtl/chip/hack_chip.sv) is the n2t
full-chip proof of concept for IHP SG13G2 (estimates only, no tapeout): the
`sg13g2_io` pad ring, `n2a_reset_sync` and
[`hack_chip_computer`](../../../../src/nand2tetris/rtl/chip/hack_chip_computer.sv),
which composes the same [`hack_computer_core`](../system/HAS.md#architecture) as
the FPGA build.

It is the **shared n2t ASIC baseline**. The chip-top RTL, its
[pin interface](#pins), clock and reset, and the memory contracts below are
reusable unchanged by alternative physical implementations. The ORFS configs,
floorplan, power grid and the numbers they produce are one
[reference physical implementation](#reference-physical-implementation) (the
"reference baseline, claude-cloud"), not the only or an optimal choice.

| Memory | Contract and IHP realization | Why |
| --- | --- | --- |
| Program (ROM32K) | External, over 31 pads: PC out, word in, registered on chip, so it arrives one edge after its address exactly like `n2a_rom` | Cheapest: no ROM macros (32K words are eight 1P macros, about 2 mm², or four for Tetris's 12,972 words), no loader logic or boot protocol, the whole 32K space (Tetris runs), and the Hack ROM32K is a plug-in program memory. The die is set by the SRAM macros, so the pads cost no area. |
| RAM 16Kx16 | [`n2a_sync_ram_wt`](../../common/memory/HAS.md#write-through-single-port-ram), four `RM_IHPSG13_1P_4096x16` | The 1P macro is write-through only; the core never reads a write edge's word (asserted), so behavior equals the read-first FPGA RAM. |
| Screen, CPU side 8Kx16 | `n2a_sync_ram_wt`, two 1P macros | Same argument. |
| Screen, VGA side 8Kx16 | `n2a_sdp_ram`, eight `RM_IHPSG13_2P_1024x16`, read on the falling edge ([exact read-first](../../common/memory/HAS.md#ihp-sg13g2-sram-backends)) | One 1P macro cannot serve a data port and a scan port per cycle; both copies take every screen write (the nand2doom `cpu_ram`/`scan_ram` pattern). |

The simulation-only `dbg_*` port and the JTAG inject are tied off; the UART
bridge is the chip's debug and memory access path.

## Pins

One clock domain. `clk_pad` carries the 25 MHz product clock (40 ns; AGENTS.md
default) into an input pad; every register uses its rising edge, and the IHP
scan replica also its falling edge (inside `n2a_sdp_ram`). `rst_pad` is an
active-high asynchronous reset, released synchronously by `n2a_reset_sync`
(two stages); in reset the CPU holds PC 0 and no memory is written. All pads
are 3.3 V IO with a 1.2 V core: inputs `sg13g2_IOPadIn`, outputs
`sg13g2_IOPadOut4mA`.

| Port | Dir | Width | Function |
| --- | --- | ---: | --- |
| `clk_pad` | in | 1 | 25 MHz clock |
| `rst_pad` | in | 1 | Asynchronous reset, active high |
| `ps2_clk_pad`, `ps2_data_pad` | in | 1 each | PS/2 Set-2 keyboard (receive only) |
| `uart_rx_pad`, `uart_tx_pad` | in, out | 1 each | 115200 8-N-1: program prints and the [debug bridge](../system/HAS.md#uart-debug-bridge) |
| `vga_hs_pad`, `vga_vs_pad` | out | 1 each | Active-low 640x480 syncs |
| `vga_video_pad` | out | 1 | Monochrome pixel, white when high, low whenever blanked |
| `prog_addr_pad` | out | 15 | Program address (PC) to an external asynchronous memory |
| `prog_data_pad` | in | 16 | Instruction word from it, registered on chip |

`prog_data` must be valid one setup time before the rising edge after
`prog_addr` changes. At 25 MHz the reference SDC gives the pads 20% in and 20%
out, leaving 24 ns for the board and the memory. 48 pads: these 40 signals
plus two each of core VDD/VSS and IO IOVDD/IOVSS. Pad instance names start
with `sg13g2_IOPad_` (the ORFS IHP `pad.tcl` bonds every such instance).

## Reference physical implementation

Reference baseline, claude-cloud:
[`hack_chip.mk`](../../../../src/nand2tetris/asic/openroad/hack_chip.mk) and
[`ihp-sg13g2/hack_chip/`](../../../../src/nand2tetris/asic/openroad/ihp-sg13g2/hack_chip/config.mk)
through [`asic.py`](../../../tools/asic/SPEC.md), ORFS 26Q2, typ corner.

| Choice | Reference value |
| --- | --- |
| Die, core | 3920 x 2400 um; core 360..3560 x 360..2040 um |
| Pad ring | 12 pads per side: north `prog_data[0..11]`; east `prog_data[12..15]`, VDD, VSS, IOVDD, IOVSS, `clk`, `rst`, `ps2_clk`, `ps2_data`; south `prog_addr[0..11]`; west `prog_addr[12..14]`, `uart_rx`, `uart_tx`, `vga_hs`, `vga_vs`, `vga_video`, VDD, VSS, IOVDD, IOVSS |
| Macros | [`macros.tcl`](../../../../src/nand2tetris/asic/openroad/ihp-sg13g2/hack_chip/macros.tcl): two rows of three 1P and four 2P macros, 40 um apart, pins facing a central logic channel (bottom row mirrored) |
| Power | [`pdn.tcl`](../../../../src/nand2tetris/asic/openroad/ihp-sg13g2/hack_chip/pdn.tcl): TopMetal1/2 core ring tied to the supply pads, TopMetal1/2 stripes, Metal1 rails, Metal5 straps over each macro's Metal4 supply pins; `VDDARRAY!` on VDD |
| Fill, routing | `USE_FILL = 1`; routing up to TopMetal2; placement density 0.60 |
| SRAM views | IHP-Open-PDK `5e6d592e`, sha256-pinned in `cfg/asic.json` |
