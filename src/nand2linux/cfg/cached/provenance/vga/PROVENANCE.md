# Adopted RTL Provenance

Source: the FROG VGA character display of this repository,
`src/rtl/rv_cpu/rv_vga_subsystem/` (`rv_vga_subsystem`, `rv_graphics_engine`,
`rv_vga_sync_gen`, `rv_vga_text_ram`, `rv_vga_font_ram`) and the MAX 10 lane
realization `src/fpga/rv_cpu/de10_lite/frog_quartus_vga_lane.sv`, at the
revision of roadmap issue #74 (`git log -1 --format=%H -- src/rtl/rv_cpu/rv_vga_subsystem`).
The donor tree is removed by roadmap M9-5 (#106); this directory is the
nand2linux owner of the display (`wiki/src/rtl/MAS/MAS_vga.md`).

| Adapted module | Donor | Change |
| --- | --- | --- |
| `n2l_vga` | `rv_vga_subsystem` + the `rv_mmio` VGA registers | One n2l_bus device window with sub-window decode, the control/color/status/geometry registers, core/host port arbitration, the pixel-domain reset synchronizer, `SCANOUT_ENABLE`. |
| `n2l_vga_ram` | `rv_vga_text_ram` / `rv_vga_font_ram` / `frog_quartus_vga_lane` | One module for both memories: four explicitly named 1024 x 8 lane memories in the M9K-inferable dual-clock shape (no `FROG_QUARTUS` branch, no MIF, no generate loop: Quartus Prime Lite 25.1 rejected memories inside a generate scope with hierarchical DV references, the #52 integration compile), `dv_read_byte` hook under `ifndef SYNTHESIS`. |
| `n2l_vga_sync_gen` | `rv_vga_sync_gen` | Unchanged timing; plain `hsync`/`vsync` outputs. |
| `n2l_vga_engine` | `rv_graphics_engine` | The enable bit crosses with the color; blanking after the palette; plain output lanes. |

The 80 x 30 character RAM, the writable 8 x 16 font RAM (bit 0 leftmost),
the 640 x 480 @ 25 MHz raster with active-low syncs, the IRGB palette
expansion (`rv_pkg::vga_color_from_index`), the two-read pixel pipeline, and
the frame-start commit of the CDC-sampled settings are the FROG architecture
preserved by owner decision (2026-09-15).
