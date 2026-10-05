# nand2mario video high-level architecture

## Purpose

The video subsystem is the DMG picture processing unit (PPU). This page owns
the background layer: LCD mode and line timing at the 4,194,304 Hz dot rate,
the LCDC/STAT/SCY/SCX/LY/LYC/BGP registers, the VBlank and STAT interrupt
sources, the CPU access-blocking levels the memory map consumes, and the
160x144 two-bit pixel stream with line and frame markers. Window, objects,
OAM search and OAM DMA are later issues; the VGA frame bridge and board top
are later system tiers.

The PPU is an **independent rewrite** from public Game Boy hardware
documentation (Pan Docs behavior descriptions). The pinned reference PPU is
behavior evidence only; the [source lineage](../source-lineage.md) records
that no reference code is copied and that its GPL license code is not
exercised.

## Required behavior

- All state is in the 25 MHz system domain. The PPU advances one dot per
  `dot_enable_i` pulse from the [timebase](../core/HAS.md#initial-timebase-interface);
  it never generates or gates a clock.
- A line is 456 dots and a frame 154 lines (70,224 dots). Lines 0-143 are
  visible: mode 2 for dots 0-79, mode 3 from dot 80 for 172 dots plus the
  fine-scroll penalty `SCX[2:0]`, then mode 0 to dot 455. Lines 144-153 are
  mode 1 (VBlank).
- Each visible line emits exactly 160 pixels in x order; a frame emits 144
  lines in y order. Pixel `(x, y)` shows background position
  `((SCX + x) mod 256, (SCY + y) mod 256)` through the tile map and tile data
  selected by LCDC, mapped by BGP. LCDC.0 clear disables the background:
  every pixel is white (shade 0) regardless of BGP, the DMG behavior Pan Docs
  gives for LCDC.0 in non-CGB mode.
- With LCDC.7 clear the PPU holds LY 0, dot 0 and mode 0, emits no pixel, raises
  no VBlank or mode interrupt, blocks no CPU access and leaves the LY=LYC flag
  retained. Setting LCDC.7 starts at line 0, dot 0 with the normal mode
  schedule.
- VBlank is a one-system-cycle pulse starting at the edge where LY becomes 144.
  STAT is the rising edge of one shared line: the OR of the enabled sources
  mode 0, mode 1, mode 2 (also asserted during the VBlank-entry cycle) and
  LY=LYC. Both are one-cycle set requests for IF bits 0 and 1 of the
  [interrupt-flag register](../interrupts/HAS.md#flags).
- CPU VRAM access is blocked during mode 3 and CPU OAM access during modes 2
  and 3: the [memory map](../memory/HAS.md#ppu-access-and-blocking) returns `$FF`
  for a blocked read and drops a blocked write.
- The PPU reads VRAM only while the CPU is blocked from it, through one read
  port into the memory map's VRAM store; it owns no VRAM copy.

## Interface

[`n2m_ppu`](../../../../src/nand2mario/rtl/video/n2m_ppu.sv):

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i`, `reset_i` | input | 25 MHz clock, active-high synchronous reset. Reset clears every register (LCD off) and the raster state. |
| `dot_enable_i` | input | One-cycle dot enable; pulses are at least five system cycles apart (the timebase gives five or six). |
| `io_request_i`, `io_response_o`, `io_selected_o` | peripheral port | The memory [peripheral port contract](../memory/HAS.md#peripheral-port). `io_selected_o` is the combinational decode of `io_request_i.address` into the register set below, independent of `valid`; the response is combinational from the presented request with `valid = io_request_i.valid && io_selected_o` and never faults; a write lands on the edge that samples the response. |
| `vram_read_o`, `vram_address_o[12:0]`, `vram_valid_i`, `vram_data_i[7:0]` | VRAM read port | Read sampled on a rising edge, data and valid presented during the next cycle (store port B). |
| `vram_blocked_o`, `oam_blocked_o` | output | CPU access blocking levels: mode 3, and modes 2-3, while the LCD is on. |
| `vblank_irq_o`, `stat_irq_o` | output | One-cycle interrupt-source pulses. |
| `pixel_valid_o`, `pixel_shade_o[1:0]`, `pixel_x_o[7:0]`, `pixel_y_o[7:0]` | output | One-cycle pulse per pixel with its shade (0 lightest, 3 darkest) and coordinates. |
| `line_start_o`, `frame_start_o` | output | `pixel_valid_o && pixel_x_o == 0`, and that with `pixel_y_o == 0`. |
| `dot_o[8:0]`, `ly_o[7:0]`, `mode_o[1:0]` | output | Raster observation: current dot, line and STAT mode. |

## Registers

The PPU claims these addresses of `$FF00-$FF7F`; the system's peripheral
fan-out routes them here and every other address keeps the default responder
(`$FF`, writes ignored), including OBP0/OBP1, WY/WX and DMA until their issues.

| Address | Register | Read | Write |
| --- | --- | --- | --- |
| `$FF40` | LCDC | stored byte | all bits stored; bit 7 LCD enable, bit 4 tile data (`1`: `$8000` unsigned ids, `0`: `$8800` signed ids), bit 3 background map (`0`: `$9800`, `1`: `$9C00`), bit 0 background enable; bits 6:5 and 2:1 are stored but unused until window/objects |
| `$FF41` | STAT | bit 7 reads 1; bits 6:3 the stored enables (LYC, mode 2, mode 1, mode 0); bit 2 LY=LYC; bits 1:0 the mode | bits 6:3 stored, others ignored |
| `$FF42` | SCY | stored | stored |
| `$FF43` | SCX | stored | stored |
| `$FF44` | LY | current line 0-153 (0 with the LCD off) | ignored |
| `$FF45` | LYC | stored | stored |
| `$FF47` | BGP | stored | stored; bits 1:0 shade of color 0 ... bits 7:6 shade of color 3 |

Reset value of every register is `$00` (a project choice: no boot ROM runs,
so the program establishes its own values and the LCD starts off).

## Sampling and simplifications

The DMG dot-level behaviors this page models or deliberately excludes:

- Mode 3 length is fixed at `172 + SCX[2:0]` dots. `SCX[2:0]` is sampled once
  per visible line at the end of dot 80. Window and object stretching do not
  exist yet.
- SCY, `SCX[7:3]` and the LCDC map/data selects are sampled at each tile
  fetch (the end of dot `91 + 8k` for tile `k`); BGP and LCDC.0 at each pixel
  emission. A change inside a line therefore takes effect from the next tile
  or pixel; a change while the LCD is off or during VBlank affects the whole
  next frame.
- The LY=LYC flag follows the counters while the LCD is on and is retained
  while it is off; LYC and STAT writes while off store their values without
  changing the retained flag. The STAT line is sampled every system cycle, so
  a STAT write that enables an active source raises an interrupt.
- Not modeled: the DMG STAT-write glitch, the LY 153 early wrap, the
  first-line mode 0 and blank first frame after LCD enable, OAM corruption and
  any OAM read behavior. They belong to later issues if gameplay needs them.

## Consumers

[`n2m_system`](../system/HAS.md#composition-n2m_system) consumes the
dot enable, attaches the registers through its [I/O fan-out](../system/HAS.md#io-fan-out),
connects the VRAM port and blocking levels to the memory map, feeds the
VBlank and STAT pulses to the interrupt-flag register and exports the pixel
stream. The independent Python
[model](../../../../src/nand2mario/dv/video/ppu_model.py) is the verification
oracle described in [DV.md](DV.md); the decomposition is in [MAS.md](MAS.md).
