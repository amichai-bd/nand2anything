# nand2mario RTL instance diagram

Open [`nand2mario-rtl-diagram.html`](nand2mario-rtl-diagram.html) in a
browser (offline; no network asset). It draws every module instance that the
Verilator front end elaborates below each documented top, with box area
following definition LOC, click/keyboard details, search and an explicit
inventory of unreached project modules. The
[shared specification](../../../tools/rtl-diagram/SPEC.md) owns the mechanics,
metrics and viewer behavior; this page owns only the nand2mario entry.

## Profiles

Profiles are declared under `projects.nand2mario` in
[`cfg/rtl_diagram.json`](../../../../cfg/rtl_diagram.json) and take their
source lists from the project [registry](../../../../src/nand2mario/cfg/targets.json).

| Profile | Kind | Top | Source owner | View |
| --- | --- | --- | --- | --- |
| `cpu` | simulation | `n2m_cpu` | target `n2m_cpu` | Complete LR35902 CPU composition: control, execute, ALU, bus, retire and stop policy, plus the interface and CPU packages. |
| `memory` | simulation | `n2m_dual_port_ram` | target `n2m_dual_port_ram_single` | The project dual-port RAM elaborated alone (the fixture in that target is not the top). |
| `memory-map` | simulation | `n2m_memory` | target `n2m_memory` | The Game Boy memory map responder: decode, the four stores on the dual-port RAM, IE, the peripheral port and the cartridge port. |
| `cartridge` | simulation | `n2m_cartridge` | target `n2m_cartridge` | The cartridge mapper elaborated alone: header capture, MBC1 registers and the translation between the memory cartridge port and the backing port. |
| `storage` | simulation | `n2m_sdram_backing` | target `n2m_sdram_backing` | The SDRAM cartridge backing elaborated alone (the fixture and device model in that target are not the top): the two-port adapter around the adapted MIT SDRAM controller and its package. |
| `uart` | simulation | `n2m_uart_loader` | target `n2m_uart_loader` | The UART cartridge loader elaborated alone (the fixture in that target is not the top): frame parser, commit and response sequencer over the common UART PHYs with the payload buffer on the project dual-port RAM. |
| `system` | simulation | `n2m_system` | target `n2m_system` | The full-system composition: timebase, CPU, DMA, memory map, cartridge mapper and on-chip backing (the SDRAM backing is the other generate branch), UART loader, timer, interrupt flags, PPU, joypad and serial port behind the I/O fan-out, and the display tier on the common VGA timing and RAM. |
| `timebase` | simulation | `n2m_timebase` | target `n2m_timebase` | The dot and machine-cycle enable timebase elaborated alone. |
| `video` | simulation | `n2m_ppu` | target `n2m_ppu` | The PPU elaborated alone (the fixture in that target is not the top): registers, timing, window, objects, tile renderer and mixer with the video package. |
| `dma` | simulation | `n2m_dma` | target `n2m_dma` | The OAM DMA block elaborated alone (the fixture, memory map and cartridge in that target are not the top): register, transfer engine and CPU bus gate with the DMA package. |
| `display` | simulation | `n2m_display` | target `n2m_display` | The display tier elaborated alone: frame bridge, three-bank frame store on the common simple-dual-port RAM and the VGA scanout on the common raster timing. |
| `timer` | simulation | `n2m_timer` | target `n2m_timer` | The DIV/TIMA/TMA/TAC timer elaborated alone. |
| `interrupts` | simulation | `n2m_interrupts` | target `n2m_interrupts` | The IF register elaborated alone. |
| `joypad` | simulation | `n2m_joypad` | target `n2m_joypad` | The P1 joypad register elaborated alone. |
| `serial` | simulation | `n2m_serial` | target `n2m_serial` | The SB/SC serial port elaborated alone. |

The [core](../core/HAS.md), [memory](../memory/HAS.md),
[timer](../timer/HAS.md), [interrupts](../interrupts/HAS.md),
[video](../video/HAS.md), [display](../display/HAS.md), [DMA](../dma/HAS.md),
[joypad](../joypad/HAS.md), [serial](../serial/HAS.md),
[cartridge](../cartridge/HAS.md), [storage](../storage/HAS.md),
[uart](../uart/HAS.md) and [system](../system/HAS.md) specifications own behavior; the diagram shows
only elaborated composition. The `system` profile reaches every project RTL
module; the focused profiles show each block alone.

## Files and regeneration

- [`nand2mario-rtl-diagram.html`](nand2mario-rtl-diagram.html): the viewer.
- [`nand2mario-rtl-diagram.json`](nand2mario-rtl-diagram.json): the model
  and provenance (repository head, Verilator version and command, per-source
  SHA-256, LOC metric and area constants).
- [`summaries.json`](summaries.json): reviewed summaries for modules whose
  source has no header comment; common modules use the
  [common summaries](../../common/rtl-diagram/summaries.json).

```sh
python3 tools/rtl_diagram/rtl_diagram.py build nand2mario
python3 tools/rtl_diagram/rtl_diagram.py publish nand2mario
python3 tools/rtl_diagram/rtl_diagram.py check nand2mario
```

`check` returns status `3` when any recorded source hash or the profile set
no longer matches the repository; regenerate and republish in the issue that
changed the RTL.
