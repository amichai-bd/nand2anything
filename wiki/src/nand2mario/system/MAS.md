# nand2mario system microarchitecture

## Composition

The CPU and DMA masters reach explicit project memory services. Internal
stores are local; cartridge and external storage are reached through bounded
arbiters. Timer, interrupt, joypad, serial, PPU, APU, and snapshot registers
are explicit address-map endpoints. The UART host protocol sits above the
common byte PHY and cannot silently bypass documented permissions or
arbitration.

The PPU produces Game Boy pixel/frame events. The project-owned
[display tier](../display/MAS.md) (frame bridge, three-bank frame store,
scanout) transfers complete frames to the VGA output; common VGA timing owns
only raster counters and sync events. The PPU and the raster share the
25 MHz clock, so frame ownership is a same-domain bank rotation and no
clock crossing exists; a future pixel clock would need an explicit
handshake or memory contract, never a scalar synchronizer.

The SDRAM controller, flash abstraction, and boot copier remain project-owned.
Vendor flash/PLL/memory IP is isolated in the synthesis wrapper and has an
owned Verilator model where simulation needs the behavior.

## Current `n2m_system` structure

`n2m_system` is pure structure plus the I/O fan-out:

- `u_timebase` → `machine_cycle_enable` → `u_cpu`, `u_timer` and
  `u_serial`; `u_timebase` → `dot_enable` → `u_ppu`.
- `u_cpu.request_o` → `u_dma.cpu_request_i`; `u_dma.cpu_response_o` →
  `u_cpu.response_i`; `u_dma.mem_request_o` → `u_memory.request_i`;
  `u_memory.response_o` → `u_dma.mem_response_i`. The DMA block forwards
  the CPU's request combinationally (or answers a restricted one itself one
  edge after acceptance), so the memory's one-edge registered response
  reaches the CPU with the same latency, two edges later at most when the
  DMA engine holds the memory for one of its own reads; the CPU's
  early-response buffer, not a stall, absorbs the latency, and the machine
  enable arrives 23 or 24 edges apart, so no instruction is stretched. The
  engine's reads take the same path as CPU reads, so a cartridge source
  reaches the cartridge port as the single outstanding request.
- `u_timebase` → `machine_cycle_enable` → `u_dma`; `u_dma.oam_write_o`/
  `oam_address_o`/`oam_data_o` → `u_memory.dma_oam_*`; `u_dma.active_o` is
  left to the system tests' observation.
- `u_memory.cart_request_o` → `u_cartridge.request_i`;
  `u_cartridge.ready_o`/`response_o` → `u_memory.cart_ready_i`/
  `cart_response_i`; `u_cartridge.backing_request_o` →
  `u_backing.request_i`; `u_backing.ready_o`/`response_o` →
  `u_cartridge.backing_ready_i`/`backing_response_i`. `u_backing` is the
  on-chip `n2m_cartridge_backing` in generate block `g_onchip` or the
  `n2m_sdram_backing` in `g_sdram`, selected by `CART_SDRAM`. The on-chip
  backing is always ready and answers one edge after acceptance, so
  cartridge accesses keep the one-edge latency; the SDRAM backing stalls
  only its own request through the same handshake (nine or ten clocks plus a
  possible refresh), still inside the machine cycle.
- Load port: `direct_request` is built from `rom_load_write_i`/
  `rom_load_address_i`/`rom_load_data_i` (a ROM write), valid only while
  `load_outstanding_q` (`N2A_DFF_RST`, set by an accepted load, cleared by
  its response) is low; `load_request = rom_load_write_i ? direct_request :
  loader_request` → `u_backing.load_request_i`; `u_backing.load_ready_o`
  gated by `!load_outstanding_q` → `rom_load_ready_o`, and gated by
  `!rom_load_write_i` → `u_loader.load_ready_i`;
  `u_backing.load_response_o` → `u_loader.load_response_i` only for the
  loader's own requests: `load_owner_direct_q` (`N2A_DFF_RST_EN`, system
  reset) records on each acceptance edge whether the accepted request was a
  direct preload write, and the loader's response valid is the backing's
  masked by it; direct writes are fire-and-forget. Because every response
  arrives on an edge after its acceptance and at most one load is
  outstanding (the on-chip backing answers on the next edge, the SDRAM
  backing is not ready before it answers), a request accepted on the edge of
  the previous response changes the owner only after that response was
  routed. The accepted
  ROM write (`load_accept && write && !ram`) with the request's address and
  data → `u_cartridge.load_*` (header capture).
- `u_loader` (`n2m_uart_loader`, `UART_CLKS_PER_BIT`): `uart_rx_i`/
  `uart_tx_o` pass through; `u_loader.hold_o` and `u_backing.initialized_o`
  form `core_reset = reset_i || hold || !initialized`, which drives every
  block's `reset_i` except the loader's and the backing's, and
  `core_reset_o`.
- With the on-chip backing the `dram_*` outputs are constants (device
  deselected, clock low, data bus released) and `dram_dq_i` is unused.
- `u_memory.interrupt_enable_o` → `u_cpu.interrupt_enable_i`;
  `u_interrupts.interrupt_flags_o` → `u_cpu.interrupt_flags_i`;
  `u_cpu.interrupt_ack_o` → `u_interrupts.interrupt_ack_i`;
  `u_cpu.divider_reset_o` → `u_timer.divider_reset_i`.
- `u_memory.io_request_o` → `u_timer.io_request_i`,
  `u_interrupts.io_request_i`, `u_ppu.io_request_i`, `u_joypad.io_request_i`,
  `u_serial.io_request_i` and `u_dma.io_request_i`. An `always_comb` selects `io_response`: the
  timer's response when `timer_selected`, else the interrupt block's when
  `interrupts_selected`, else the PPU's when `ppu_selected`, else the
  joypad's when `joypad_selected`, else the serial port's when
  `serial_selected`, else the DMA's when `dma_selected`, else the default (`valid` mirrors `io_request.valid`,
  `read_data = $FF`, `fault = 0`). Claims are disjoint, so the chain order
  carries no priority. Peripheral accesses therefore keep the memory map's
  one-edge latency.
- `u_ppu.vblank_irq_o` → `source_set_i[0]`, `u_ppu.stat_irq_o` →
  `source_set_i[1]`, `u_timer.interrupt_o` → `source_set_i[2]`,
  `u_serial.interrupt_o` → `source_set_i[3]`, `u_joypad.interrupt_o` →
  `source_set_i[4]`.
- `u_ppu.vram_read_o`/`vram_address_o` → `u_memory.ppu_vram_*` and
  `u_ppu.oam_read_o`/`oam_address_o` → `u_memory.ppu_oam_*`, whose data and
  valid return to the PPU; `u_ppu.vram_blocked_o`/`oam_blocked_o` →
  `u_memory.vram_blocked_i`/`oam_blocked_i`.
- `u_ppu` pixel stream and markers → outputs and `u_display`
  (`pixel_valid_i`, `pixel_shade_i`, `pixel_x_i`, `pixel_y_i`);
  `u_ppu.lcd_enable_o` → `u_display.lcd_enable_i`; `dot_o`, `ly_o` and
  `mode_o` are left unconnected (observed through the focused video target).
- `u_display` VGA pins, `pixel_start_o`, the swap/drop/repeat pulses and
  `display_valid_o` → outputs; `frame_complete_o` is left unconnected
  (observed through the focused display target).
- Snapshot: `u_loader.snapshot_pin_o`/`snapshot_release_o`/
  `snapshot_request_o` → `u_display.snapshot_pin_i`/`snapshot_release_i`/
  `snapshot_request_i`; `u_display.snapshot_pinned_o`/`display_valid_o`/
  `snapshot_ready_o`/`snapshot_response_o` → `u_loader.snapshot_pinned_i`/
  `snapshot_available_i`/`snapshot_ready_i`/`snapshot_response_i`. The
  loader (system reset) talks to the display (core reset) directly: both
  sides are in one clock domain, the display's levels are registered, and
  the loader's escape on a dropped pin covers a core reset under a request
  ([uart MAS](../uart/MAS.md#state-machine)).
- `buttons_i` → `u_joypad.buttons_i`; `u_joypad.selected_active_o` →
  `u_cpu.joyp_selected_active_i`; `u_joypad.wake_o` → `u_cpu.wake_i`.
- `u_serial.tx_valid_o`/`tx_data_o` → `serial_tx_valid_o`/`serial_tx_data_o`.
- The CPU observation/status ports pass straight through.

The composition owns no registers of its own; `CART_ROM_BYTES` and
`CART_RAM_BYTES` size the on-chip backing, `CART_SDRAM` selects the SDRAM
backing and `UART_CLKS_PER_BIT` the loader's bit period. Every block
consumes the same `clk_i`, including the VGA raster; the loader and the
backing take `reset_i`, every other block the derived `core_reset`, a
combinational OR of three levels. There is no second clock domain or clock
gate; `dram_clk_o` is the inverted system clock to the SDRAM pin, and is
constant with the on-chip backing. Verilator elaborates the composition with no combinational loop
(the memory's held-request design guarantees this; see the
[memory MAS](../memory/MAS.md#request-pipeline)); the fan-out depends only
on the held request and block registers, and the cartridge path from the
live request to the backing's store address is purely feed-forward with a
registered response. One assertion requires the five
block claims to be one-hot or zero, one that the direct preload port is
never written while the loader presents or awaits a load request, and one
(with an assertion-only outstanding flag) that no load response arrives
without an accepted load request.

## Integration rules

Each subsystem publishes its interface and focused regression before a
dependent subsystem consumes it; the packetized host/load interface is
published before the cartridge loader consumes it. One full-system simulation
target and one maintained DE10-Lite top exist rather than per-subsystem proof
wrappers.

Generated artifacts live below `workdir/`. No subsystem may make a test pass
by weakening another stage's contract or creating a parallel copy of a common
fact.

## Source ownership

- [System top](../../../../src/nand2mario/rtl/system/n2m_system.sv)
- [System smoke test](../../../../src/nand2mario/dv/system/test_system.py),
  [its peripheral oracle](../../../../src/nand2mario/dv/system/peripheral_model.py)
  and [its program](../../../../src/nand2mario/sw/system/system_smoke.asm)
- [Background frame test](../../../../src/nand2mario/dv/system/test_system_background.py)
  and [its program](../../../../src/nand2mario/sw/system/background.asm)
- [Objects frame test](../../../../src/nand2mario/dv/system/test_system_objects.py)
  and [its program](../../../../src/nand2mario/sw/system/objects.asm)
- [MBC1 test](../../../../src/nand2mario/dv/system/test_system_mbc1.py),
  [its program](../../../../src/nand2mario/sw/system/mbc1.asm) and the
  [image expander](../../../../src/nand2mario/tools/mbc1_image.py)
- [VGA frame test](../../../../src/nand2mario/dv/system/test_system_vga.py)
  (the same program)
- [Snapshot test](../../../../src/nand2mario/dv/system/test_system_snapshot.py)
  and [its program](../../../../src/nand2mario/sw/system/snapshot.asm)
- [Direct preload test](../../../../src/nand2mario/dv/system/test_system_preload.py)
  (the SDRAM boot program on the on-chip backing)
- [SDRAM boot test](../../../../src/nand2mario/dv/system/test_system_sdram.py),
  [its fixture](../../../../src/nand2mario/dv/system/n2m_system_sdram_fixture.sv)
  and [its program](../../../../src/nand2mario/sw/system/sdram_boot.asm)
  (expanded by the image expander)
- [Regression preparation](../../../../src/nand2mario/tools/system_regression.py)

## Game qualification consumer

The [licensed-game scenarios](../game-qualification.md) consume the existing
system ports without an alternate system wrapper. The on-chip 32 KiB cartridge
configuration holds each pinned ROM ONLY image. The test's native cocotb clock
runs the unchanged 25 MHz timebase, and complete pixel streams are retained
before host PNG encoding. No product state or pixel source is added for games.
