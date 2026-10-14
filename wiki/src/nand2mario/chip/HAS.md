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

ESTIMATES_TABLE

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
