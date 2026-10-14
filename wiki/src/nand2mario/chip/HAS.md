# nand2mario ASIC chip

`n2m_chip` is a full-chip ASIC proof of concept of the Game Boy system: the
same `n2m_system` RTL as the FPGA build, run through the
[ASIC flow](../../../tools/asic/SPEC.md) to GDS on IHP SG13G2 with an
`sg13g2_io` pad ring and SRAM macros, plus core-only estimates on sky130hd
and ASAP7. It is an estimate, not a tapeout: no sealring, LVS, gate-level
signoff, PLL or analog.

**Shared baseline.** The chip top (`n2m_chip`, `n2m_chip_core`), its pin
list, clock and reset, the excluded FPGA-only parts and the memory mapping
are project-neutral RTL contracts that other physical implementations reuse
unchanged. The ORFS configs, die, pad order, power grid and macro placement
under [Flow](#flow-reference-baseline-claude-cloud) are one implementation, the **reference baseline
(claude-cloud)**, not the only physical choice. [Estimates](#estimates)
name the exact source revision of every number.

## Composition

| Module | Role |
| --- | --- |
| [`n2m_chip`](../../../../src/nand2mario/rtl/system/n2m_chip.sv) | Pad wrapper only: one pad per signal pin and the supply pads around `n2m_chip_core`. |
| [`n2m_chip_core`](../../../../src/nand2mario/rtl/system/n2m_chip_core.sv) | Pad-less core, the core-only flow top: `n2a_reset_sync` on the pin reset, an `n2a_cdc_bit_sync` per button, then [`n2m_system`](../system/HAS.md) with `CART_EXTERNAL=1`, `DISPLAY=0`. |

The chip keeps the LR35902 CPU, timebase, PPU, DMA, timer, interrupt flags,
joypad, serial port, the APU register block (silent, as on the FPGA), the
memory map, the MBC1 mapper and the UART loader.

| Excluded | Why |
| --- | --- |
| Display tier: frame bridge, three-bank frame RAM, VGA scanout, snapshot | FPGA presentation: it rescales the PPU stream to 640x480 VGA. The chip emits the PPU pixel stream; scanout and storage belong to the display device. `DISPLAY=0` leaves it unused, so synthesis removes it; the loader then answers SNAP_PIN with no-frame and SNAP_READ with not-pinned. |
| On-chip cartridge backing (up to 2 MiB ROM, 32 KiB RAM) and the SDRAM backing | The cartridge is external, as on a real Game Boy: ROM and RAM sit behind the [cartridge bus](../system/HAS.md#cartridge-backing). The SDRAM controller is a DE10-Lite board adaptation. |
| Direct preload port, CPU and serial observation ports, `core_reset_o` | Simulation and board-debug observation; the UART loader is the chip's load and debug path. |
| Menu/library (`CART_LIBRARY`) | Optional FPGA profile. |

## Pins and pads

Every signal pin is synchronous to `clk` except `reset`, `buttons` and
`uart_rx`, which the core synchronizes.

| Pin | Dir | Pads | Contract |
| --- | --- | ---: | --- |
| `clk` | in | 1 | 25 MHz; the clock tree starts at the pad's `p2c`. |
| `reset` | in | 1 | Active high, asynchronous assert, synchronized release (system reset). |
| `uart_rx`, `uart_tx` | in, out | 2 | [Loader](../uart/HAS.md#link) 8-N-1, 115200 baud: load, read back, hold and release. |
| `buttons[7:0]` | in | 8 | Active-high [joypad order](../joypad/HAS.md#button-input). |
| `pixel_valid`, `pixel_shade[1:0]`, `line_start`, `frame_start` | out | 5 | [PPU stream](../video/HAS.md#interface): one pulse per pixel in raster order; the markers rebuild x and y. |
| `cart_valid`, `cart_write`, `cart_ram`, `cart_address[20:0]`, `cart_write_data[7:0]` | out | 32 | Cartridge bus request (backing record). |
| `cart_ready`, `cart_response_valid`, `cart_read_data[7:0]` | in | 10 | Cartridge bus acceptance and response. |
| `vdd`/`vss` (core), `iovdd`/`iovss` (IO) | supply | 8 | Two of each. |

Pads: 59 signal pads (`sg13g2_IOPadIn`, `sg13g2_IOPadOut4mA`; none
bidirectional) and 8 supply pads, 67 in all. That sits inside a typical
48-72 pad budget, near its top; the cartridge bus takes 42 signal pads.
Narrowing it (multiplexed address/data, 16-bit cartridge address with the
MBC off-chip) would save up to 13 pads but changes the bus contract, so the
proof of concept keeps the backing records unchanged.

**Cartridge bus.** The chip presents a request and holds it until an edge
samples `cart_ready` high; exactly one `cart_response_valid` follows on a
later edge, with `cart_read_data` for a read. One request is outstanding;
the mapper wins over the loader on a shared edge
([system](../system/HAS.md#cartridge-backing)). A device that is always
ready and answers on the next edge gives the on-chip backing's timing.

## Memories

| Store | Size | ASIC mapping |
| --- | --- | --- |
| VRAM | 8 KiB | One `RM_IHPSG13_1P_4096x16` macro, two bytes per row (port A CPU, port B PPU, time-shared) |
| WRAM | 8 KiB | One `RM_IHPSG13_1P_4096x16` macro, two bytes per row |
| OAM | 160 B (256 deep) | Flops (DMA and PPU ports concurrent) |
| HRAM | 127 B (128 deep) | Flops |
| Loader buffer, wave RAM | 256 B, 16 B | Flops |

The [memory ASIC backend](../memory/HAS.md#asic-backend) owns the mapping
and its proof, on the common write-through contract `n2a_sync_ram_wt`,
whose [IHP backend](../../common/memory/HAS.md#ihp-sg13g2-sram-backends)
gained the byte geometry for it. Macro views are the sha256-pinned
IHP-Open-PDK files `asic.py install` fetches.

## Flow: reference baseline (claude-cloud)

| Design | Platforms | Top | Inputs |
| --- | --- | --- | --- |
| `nand2mario/n2m_chip` | `ihp-sg13g2` | `n2m_chip` | [`n2m_chip.mk`](../../../../src/nand2mario/asic/openroad/n2m_chip.mk); [IHP config](../../../../src/nand2mario/asic/openroad/ihp-sg13g2/n2m_chip/config.mk): pad order per side, 2400 um die, core box, power grid with a ring on the supply pads, macro views, automatic macro placement, hold-repair margin for the macro data hold |
| `nand2mario/n2m_chip_core` | `ihp-sg13g2`, `sky130hd`, `asap7` | `n2m_chip_core` | [`n2m_chip_core.mk`](../../../../src/nand2mario/asic/openroad/n2m_chip_core.mk); VRAM/WRAM mocked to one row (`SYNTH_MOCK_LARGE_MEMORIES`), so core-only rows are logic only |

```sh
python3 -B tools/asic/asic.py run --design nand2mario/n2m_chip --platform ihp-sg13g2
python3 -B tools/asic/asic.py run --design nand2mario/n2m_chip_core --platform sky130hd
```

## Estimates

Reference baseline, claude-cloud: the same RTL on every target, product
clock 25 MHz, typ/tt/TT corners, OpenROAD default switching activity, ORFS
26Q2 through [`asic.py`](../../../tools/asic/SPEC.md). Estimates, not
sign-off and not silicon. The IHP column is the full chip (pads, SRAM
macros, fill); the core columns are `n2m_chip_core` with VRAM and WRAM
mocked to one row, because the pinned ORFS platforms have no SRAM macro for
sky130hd or ASAP7, so they are logic only. The FPGA columns are fresh
Quartus 25.1std fits of the board builds on this branch's RTL (report gate
passed), which also carry the display tier, frame RAM and SDRAM controller.

| Item | FPGA DE10-Lite (MAX 10) | FPGA DE2-115 (Cyclone IV E) | IHP SG13G2 full chip | IHP SG13G2 core (post-CTS) | sky130hd core | ASAP7 core (predictive) |
| --- | --- | --- | --- | --- | --- | --- |
| Scope | Board system incl. display tier and SDRAM controller | same | `n2m_chip`: pads, logic, 2 SRAM macros | `n2m_chip_core`, VRAM/WRAM mocked | same | same |
| Die / core | — | — | 2400 x 2400 um = 5.76 mm² / 2.684 mm² | 2.569 mm² | 0.846 mm² | 15,133 um² |
| Logic | 10,031 LEs, 4,652 registers | 9,951 LEs, 4,642 registers | 890,489 um², 51,085 cells | 771,091 um², 45,586 cells | 380,409 um², 41,220 cells | 5,914 um², 46,929 cells |
| SRAM | 51 M9K, 398,336 bits (includes the three-bank frame RAM the chip excludes) | 51 M9K, 398,336 bits | 0.515 mm²: two 1P 4096x16 (VRAM, WRAM), 131,072 bits | mocked (not modelled) | mocked | mocked |
| Pad ring | — | — | 1.397 mm² (67 pads, spacers) | — | — | — |
| Setup / hold slack at 25 MHz | 0.511 / 0.395 ns (slow 85 C) | 1.794 / 0.377 ns (slow 85 C) | 19.08 / 0.23 ns | 23.25 / 0.17 ns | 12.57 / 0.34 ns | 30.41 / 0.041 ns |
| Fmax | 25.32 MHz (slow 85 C, restricted) | 26.17 MHz | 70.8 MHz reg-to-reg | 74.8 MHz | 36.5 MHz | 263 MHz |
| Power at 25 MHz (default data activity, clock nets at clock activity) | — | — | 16.1 mW ([`power.tcl`](../../../../src/nand2mario/asic/openroad/ihp-sg13g2/n2m_chip/power.tcl)) | 13.6 mW | 14.8 mW | 0.44 mW |
| DRC | — | — | route 0; KLayout 67 (below) | — (CTS stage) | route 0; KLayout 0 | route 0; KLayout not run (deck OOM at 13.9 GB on this 15 GB host; ASAP7 DRC is reported, not gated) |
| GDS | — | — | Yes | No | Yes | Yes |

The chip is core-limited: the pad ring takes 24% of the die, the two macros
9% and the logic 15% (including the hold-repair buffers for the macro
inputs, `HOLD_SLACK_MARGIN` 0.6 ns); the rest is the baseline floorplan's margins and
halos.

**Power.** Every column uses OpenSTA's default data activity (0.1 per
clock period at the inputs, propagated) with the clock nets at the clock's
own activity. The chip's clock is defined on the clock pad's `p2c` pin,
the clock tree root, but OpenSTA seeds activity only at ports, so the
flow's own `report_power` (`6_finish.rpt`, 1.62 mW) gives the `clk_pad`
input data activity, and that propagates through the pad into the whole
clock tree: sequential and clock power come out about 20x low.
[`power.tcl`](../../../../src/nand2mario/asic/openroad/ihp-sg13g2/n2m_chip/power.tcl)
reloads `6_final.odb` with `6_final.spef` and seeds `clk_pad` as the clock
(two transitions per period); the table reports that: sequential
9.30, clock 4.09, pad 1.42, SRAM macros 1.09, combinational 0.20 mW.
`write_sdc` drops `set_power_activity`, so the SDC cannot carry it. The core
columns define the clock at a port, so their reports are seeded correctly.
The n2t `hack_chip` defines its clock the same way; #606 corrected its power.

**KLayout DRC on the full chip.** Route DRC is clean. The deck findings are
two classes, none a routing defect:

| Rules | Count | Cause |
| --- | ---: | --- |
| `M2Fil.h/k`, `M3Fil.h/k`, `M4Fil.h/k`, `M5Fil.h/k`, `AFil.g/g1`, `GFil.g`, `M1.j/k` .. `M5.j/k` | 63 | Metal, active and poly density outside the deck window over the pad-ring bands and whole die. ORFS fills the core only; chip-level filling is a tapeout step. |
| `M1.b` | 4 | Metal1 0.145 um apart (rule 0.18) where an `sg13g2_decap_4` filler abuts an `sg13g2_and2_1`: a library cell-pair abutment, not routing. |

LVS does not run: the ORFS 26Q2 IHP platform leaves `KLAYOUT_LVS_FILE`
unset.

### Layouts

Post-route layout, not fabricated; rendered by `asic.py render` from each
run's `6_final.gds` (commits and hashes in
[asic-provenance.json](../../../showcase/nand2mario/asic-provenance.json)).

![IHP SG13G2 n2m full chip: pad ring, VRAM and WRAM macros, logic](../../../showcase/nand2mario/asic-n2m_chip-ihp-sg13g2.png)

![IHP SG13G2 n2m full chip: top-left corner of the lowest SRAM macro](../../../showcase/nand2mario/asic-n2m_chip-ihp-sg13g2-corner.png)

| sky130hd core | ASAP7 core |
| --- | --- |
| ![sky130hd n2m_chip_core](../../../showcase/nand2mario/asic-n2m_chip_core-sky130hd.png) | ![ASAP7 n2m_chip_core](../../../showcase/nand2mario/asic-n2m_chip_core-asap7.png) |

### Reproduce and pin

```sh
python3 -B tools/asic/asic.py run    --design nand2mario/n2m_chip --platform ihp-sg13g2
python3 -B tools/asic/asic.py render --design nand2mario/n2m_chip --platform ihp-sg13g2
# corrected chip power on the finished run (clk_pad seeded as the clock)
N2A_IHP_SRAM=$N2A_ASIC_HOME/ihp-sram N2A_CLOCK_PERIOD=40 make -C $N2A_ASIC_HOME/orfs/flow \
  DESIGN_CONFIG=$PWD/src/nand2mario/asic/openroad/ihp-sg13g2/n2m_chip/config.mk \
  WORK_HOME=$PWD/workdir/asic/nand2mario/n2m_chip/ihp-sg13g2/p40ns \
  OPENROAD_EXE=$N2A_ASIC_HOME/toolchain/bin/openroad \
  RUN_SCRIPT=$PWD/src/nand2mario/asic/openroad/ihp-sg13g2/n2m_chip/power.tcl run
python3 -B tools/asic/asic.py run    --design nand2mario/n2m_chip_core --platform <sky130hd|asap7>
python3 -B tools/asic/asic.py run    --design nand2mario/n2m_chip_core --platform ihp-sg13g2 --stage cts
```

Source revisions: the IHP full chip is a clean run of `cf9dd62` (103 min
on four cores; power by `power.tcl` on that run's `6_final.odb` and
`6_final.spef`). The sky130hd core is a clean run of `83660db` (92 min),
the ASAP7 core of
`bc21f58` (180 min, one thread; its KLayout deck ran out of the host's
memory, so only route DRC is reported); the IHP core post-CTS
column is a clean run of `b01f23d` (the same core RTL; its VRAM/WRAM store
file differs, which the mock replaces). FPGA fits: `8c80220`; no FPGA
source changed after it. The core-only runs predate one RTL change, the
posted-write reset retirement in `n2m_dual_port_ram_asic.sv` at `ae66e4a`
(a few gates of the VRAM/WRAM store control, which the core runs keep
around the mocked store), and the chip-only SDC and hold-margin changes.
The chip RTL is unchanged from `cf9dd62` through the publishing commit; GDS
SHA-256 values are in the provenance file.

## SystemVerilog frontend

Yosys 0.62 with yosys-slang `64b44616` elaborates the complete `n2m_system`
source set (on-chip, SDRAM and library configurations) and `n2m_chip`
without an error or a warning. The RTL uses no union, no reference to a
`const` variable, no net alias, and `iff` only inside the assertion macros
that `SYNTHESIS` removes (slang also accepts them unguarded). No RTL change
was needed for slang.

## Files

| Path | Role |
| --- | --- |
| [`rtl/system/n2m_chip.sv`](../../../../src/nand2mario/rtl/system/n2m_chip.sv), [`n2m_chip_core.sv`](../../../../src/nand2mario/rtl/system/n2m_chip_core.sv) | Chip top and core |
| [`asic/openroad/`](../../../../src/nand2mario/asic/openroad/) | Design facts and platform configs |
| [`dv/system/n2m_chip_fixture.sv`](../../../../src/nand2mario/dv/system/n2m_chip_fixture.sv), [`test_chip.py`](../../../../src/nand2mario/dv/system/test_chip.py) | Lockstep test ([DV](DV.md)) |
