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

## Estimates

Reference baseline, claude-cloud: the same RTL on every target, product clock
25 MHz, typ/tt/TT corners, default switching activity (full-chip power
also with its clock pad seeded, below), ORFS 26Q2 through
[`asic.py`](../../../tools/asic/SPEC.md). Estimates, not sign-off and not
silicon. The IHP column is the full chip (pads, SRAM macros, fill); the
`hack_computer_core` columns are the logic alone (no memories, no pads, memory
ports as block pins) on every platform, because the pinned ORFS platforms
have no 16-bit SRAM macro for sky130hd or ASAP7.

| Item | FPGA, DE2-115 (Quartus 25.1std, EP4CE115F29C7) | IHP SG13G2 full chip | IHP SG13G2 logic | sky130hd logic | ASAP7 logic (predictive) |
| --- | --- | --- | --- | --- | --- |
| Scope | Whole computer: 1,546 LEs, 800 registers, 112 M9Ks (917,504 bits); logic alone: 893 LEs, 287 registers | `hack_chip` | `hack_computer_core` | `hack_computer_core` | `hack_computer_core` |
| Die | — | 3920 x 2400 um = 9.41 mm² | 0.125 mm² | 0.052 mm² | 973 um² |
| Logic (std cells) | — | 65,360 um², 5,647 cells | 43,491 um², 3,319 cells | 24,207 um², 3,372 cells | 362 um², 3,255 cells |
| SRAM | 917,504 bits in M9K | 2.79 mm²: six 1P 4096x16 (1.55 mm², RAM and screen copy) and eight 2P 1024x16 (1.24 mm², scan replica), 393,216 bits | — | — | — |
| Pad ring | — | 1.94 mm² (48 pads, corners, fillers) | — | — | — |
| Setup / hold slack at 25 MHz | System 14.97 / 0.12 ns; logic 25.55 / 0.40 ns (slow 85 C) | 14.05 / 0.10 ns | 20.83 / 0.19 ns | 19.72 / 0.35 ns | 23.42 / 0.04 ns |
| Reg-to-reg fmax, 25 MHz netlist | System 47.97 MHz; logic 69.19 MHz | 94.9 MHz | 201 MHz | 162 MHz | 1,093 MHz |
| Power at 25 MHz | — | 5.41 mW, clock pad seeded (below); 1.38 mW at default activity | 0.75 mW | 0.89 mW | 0.028 mW |
| DRC | — | route 0; KLayout 21 (below) | route 0; KLayout 12 global density/fill on a bare block | route 0, KLayout 0 | route 0; KLayout 199 deck findings, not gated (timing and area only) |
| GDS | — | Yes | Yes | Yes | Yes |
| Gate-level check | — | Synthesis and final routed netlists pass `hack_chip_smoke` under `asic.py gatesim` | — | — | — |

On the full chip the SRAM macros take 30% of the die, the pad ring 21% and the
logic under 1%; the rest is the reference floorplan's channel, halos and
ring margins. The full chip's fmax is lower
than the logic's because the 2P read port works on half a period (falling
edge) and the macros' clock-to-output (up to 7.3 ns slow) sits on those paths.
**Full-chip power.** The chip clock is defined on the clock pad's core-side
pin, and OpenSTA seeds switching activity only at ports, so the flow's own
report (`power_w`) gives the clock tree the default data activity, 0.1
transitions per period. [`power.tcl`](../../../../src/nand2tetris/asic/openroad/ihp-sg13g2/hack_chip/power.tcl)
re-reports the routed design (`6_final.odb` with its SPEF) with the `clk_pad`
input set to the clock's two transitions per period; every other input keeps
the default activity. The logic columns have their clock on a port and need no
correction.

| Group | Default activity | Clock pad seeded |
| --- | ---: | ---: |
| Sequential | 0.033 mW | 0.48 mW |
| Clock tree | 0.17 mW | 0.47 mW |
| SRAM macros | 0.75 mW | 3.23 mW |
| Pads | 0.30 mW | 0.93 mW |
| Combinational | 0.13 mW | 0.30 mW |
| Total | 1.38 mW | 5.41 mW |

The FPGA logic fit is a study fit (all non-clock ports virtual pins, 40 ns
clock); the system numbers are the [board build](../system/HAS.md#synthesis-results),
refitted unchanged on this RTL.

**KLayout DRC on the full chip.** Route DRC is clean. The deck reports three
classes, all explained and none a routing defect:

| Rule | Count | Cause |
| --- | ---: | --- |
| `M2Fil.h/k` | 18 | Metal2 coverage outside 25..75% in the 800 x 800 um windows at y below 800 or above 1600 um. Each window spans the unfilled pad ring and the lower or upper SRAM macro row with its halos (core y 360..2040); the middle band, holding the logic channel and its core fill, passes. Chip-level fill over the pad ring and macro areas is a tapeout step. |
| `M2.j/k` | 1 | Global Metal2 density below 35%, the same cause. |
| `M1.b` | 2 | Metal1 0.145 um apart (rule 0.18) where an `sg13g2_decap_4` filler abuts an `sg13g2_and2_1` (two places, x 1343..1346 um). A library cell-pair abutment, not routing; a tapeout run would drop that filler next to that cell. |

LVS does not run: the ORFS 26Q2 IHP platform leaves `KLAYOUT_LVS_FILE` unset,
so `make lvs` reports "LVS not supported on this platform".

### Layouts

Post-route layout, not fabricated; rendered by `asic.py render` from each
run's `6_final.gds` (commits and hashes in
[asic-provenance.json](../../../showcase/tetris/asic-provenance.json)).

![IHP SG13G2 full chip: pad ring, two rows of SRAM macros, logic channel](../../../showcase/tetris/asic-hack_chip-ihp-sg13g2.png)

![IHP SG13G2 full chip: top-left corner of the lowest SRAM macro](../../../showcase/tetris/asic-hack_chip-ihp-sg13g2-corner.png)

| sky130hd logic | IHP SG13G2 logic | ASAP7 logic |
| --- | --- | --- |
| ![sky130hd hack_computer_core](../../../showcase/tetris/asic-hack_computer_core-sky130hd.png) | ![IHP hack_computer_core](../../../showcase/tetris/asic-hack_computer_core-ihp-sg13g2.png) | ![ASAP7 hack_computer_core](../../../showcase/tetris/asic-hack_computer_core-asap7.png) |

### Reproduce and pin

```sh
python3 -B tools/asic/asic.py run      --design nand2tetris/hack_chip --platform ihp-sg13g2
python3 -B tools/asic/asic.py gatesim  --design nand2tetris/hack_chip --platform ihp-sg13g2 --target hack_chip_smoke --netlist final
python3 -B tools/asic/asic.py render   --design nand2tetris/hack_chip --platform ihp-sg13g2
# Clock-seeded power on the same work directory (H=$N2A_ASIC_HOME, W=its workdir/asic/.../p40ns):
make -C $H/orfs/flow DESIGN_CONFIG=$PWD/src/nand2tetris/asic/openroad/ihp-sg13g2/hack_chip/config.mk \
  WORK_HOME=$W N2A_IHP_SRAM=$H/ihp-sram OPENROAD_EXE=$H/toolchain/bin/openroad \
  RUN_SCRIPT=$PWD/src/nand2tetris/asic/openroad/ihp-sg13g2/hack_chip/power.tcl RUN_LOG_NAME_STEM=power run
python3 -B tools/asic/asic.py run      --design nand2tetris/hack_computer_core --platform <sky130hd|ihp-sg13g2|asap7>
```

The full-chip numbers come from a clean run of commit `4999466` (66 min on
four shared cores), the logic columns from clean runs of `5f25ac3`; the RTL
and ORFS inputs these read are unchanged through the commit that publishes
this page. The clock-seeded power is from a clean rerun at `4ae84a3`, which
reproduced every full-chip number above and byte-identical layout renders. Each run's `summary.json` records its commit.
