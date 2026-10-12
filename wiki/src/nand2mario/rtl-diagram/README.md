# nand2mario RTL instance diagram

Open [`nand2mario-rtl-diagram.html`](nand2mario-rtl-diagram.html) offline:
every module instance Verilator elaborates below each documented top, box
area following definition LOC, details, search and the unreached-module
inventory. The [shared specification](../../../tools/rtl-diagram/SPEC.md)
owns mechanics and viewer behavior; block `HAS.md` pages own behavior.

## Profiles

Declared under `projects.nand2mario` in
[`cfg/rtl_diagram.json`](../../../../cfg/rtl_diagram.json) (which holds each
profile's summary), with source lists from the
[registry](../../../../src/nand2mario/cfg/targets.json). All are simulation
profiles; `system` reaches every project RTL module.

| Profile | Top | Registry target |
| --- | --- | --- |
| `cpu` | `n2m_cpu` | `n2m_cpu` |
| `memory` | `n2m_dual_port_ram` | `n2m_dual_port_ram_single` |
| `memory-map` | `n2m_memory` | `n2m_memory` |
| `cartridge` | `n2m_cartridge` | `n2m_cartridge` |
| `cartridge-library` | `n2m_library` | `n2m_library` |
| `storage` | `n2m_sdram_backing` | `n2m_sdram_backing` |
| `uart` | `n2m_uart_loader` | `n2m_uart_loader` |
| `system` | `n2m_system` | `n2m_system` |
| `timebase` | `n2m_timebase` | `n2m_timebase` |
| `video` | `n2m_ppu` | `n2m_ppu` |
| `dma` | `n2m_dma` | `n2m_dma` |
| `display` | `n2m_display` | `n2m_display` |
| `timer` | `n2m_timer` | `n2m_timer` |
| `interrupts` | `n2m_interrupts` | `n2m_interrupts` |
| `joypad` | `n2m_joypad` | `n2m_joypad` |
| `serial` | `n2m_serial` | `n2m_serial` |
| `audio` | `n2m_apu` | `n2m_apu` |

## Files and regeneration

- [`nand2mario-rtl-diagram.json`](nand2mario-rtl-diagram.json): model and provenance (repository head, Verilator version and command, per-source SHA-256, LOC metric, area constants).
- [`summaries.json`](summaries.json): reviewed summaries for modules without a header comment; common modules use the [common summaries](../../common/rtl-diagram/summaries.json).

```sh
python3 tools/rtl_diagram/rtl_diagram.py build nand2mario
python3 tools/rtl_diagram/rtl_diagram.py publish nand2mario
python3 tools/rtl_diagram/rtl_diagram.py check nand2mario
```

`check` returns status `3` when a recorded source hash or the profile set no
longer matches; regenerate and republish in the issue that changed the RTL.
