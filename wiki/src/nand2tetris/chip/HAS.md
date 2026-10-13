# Hack ASIC chip

[`hack_chip`](../../../../src/nand2tetris/rtl/chip/hack_chip.sv) is the
proof-of-concept chip for IHP SG13G2 (estimates only, no tapeout): the
`sg13g2_io` pad ring, `n2a_reset_sync` and
[`hack_chip_computer`](../../../../src/nand2tetris/rtl/chip/hack_chip_computer.sv),
which composes the same [`hack_computer_core`](../system/HAS.md#architecture) as
the FPGA build with:

| Memory | Contract and IHP realization | Why |
| --- | --- | --- |
| Program (ROM32K) | External, over 31 pads: PC out, word in, registered on chip, so it arrives one edge after its address exactly like `n2a_rom` | Cheapest: no ROM macros (32K words are eight 1P macros, about 2 mm², or four for Tetris's 12,972 words), no loader logic or boot protocol, the whole 32K space (Tetris runs), and the Hack ROM32K is a plug-in program memory. The die is set by the SRAM macros, so the pads cost no area. |
| RAM 16Kx16 | [`n2a_sync_ram_wt`](../../common/memory/HAS.md#write-through-single-port-ram), four `RM_IHPSG13_1P_4096x16` | The 1P macro is write-through only; the core never reads a write edge's word (asserted), so behavior equals the read-first FPGA RAM. |
| Screen, CPU side 8Kx16 | `n2a_sync_ram_wt`, two 1P macros | Same argument. |
| Screen, VGA side 8Kx16 | `n2a_sdp_ram`, eight `RM_IHPSG13_2P_1024x16`, read on the falling edge ([exact read-first](../../common/memory/HAS.md#ihp-sg13g2-sram-backends)) | One 1P macro cannot serve a data port and a scan port per cycle; both copies take every screen write (the nand2doom `cpu_ram`/`scan_ram` pattern). |

The simulation-only `dbg_*` port and the JTAG inject are tied off; the UART
bridge is the chip's debug and memory access path.

## Pins

48 pads, 12 per side; 4 mA outputs, plain inputs, 3.3 V IO, 1.2 V core.
`rst_pad` is an active-high asynchronous reset with synchronous release. The
picture is one `vga_video_pad` (white when high; video is low when blanked),
with the active-low syncs.

| Side | Pads (in order) |
| --- | --- |
| North | `prog_data[0..11]` |
| East | `prog_data[12..15]`, VDD, VSS, IOVDD, IOVSS, `clk`, `rst`, `ps2_clk`, `ps2_data` |
| South | `prog_addr[0..11]` |
| West | `prog_addr[12..14]`, `uart_rx`, `uart_tx`, `vga_hs`, `vga_vs`, `vga_video`, VDD, VSS, IOVDD, IOVSS |

The external memory is asynchronous: `prog_data` must be valid one setup time
before the rising edge after `prog_addr` changes. At 25 MHz the SDC gives the
pads 20% in and 20% out, leaving 24 ns for the board and the memory.
