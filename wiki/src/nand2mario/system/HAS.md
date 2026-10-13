# nand2mario system architecture

`n2m_system` is the single full-system simulation top; the
[board top](../fpga/HAS.md) wraps it. Destination: original Game Boy games
on our 25 MHz FPGA with SDRAM, game switching, UART and VGA.

## Requirements

| ID | Requirement |
| --- | --- |
| SYS-R1 | Address maps, interrupt assignment, packet commands, pixel and cartridge policy and board pins are nand2mario-owned. |
| SYS-R2 | Common reset, CDC, assertions, UART PHY, VGA timing and narrow RAM are reused only at their documented boundaries. |
| SYS-R3 | The SDRAM adaptation keeps its MIT notice; everything else, including the PPU, is an independent rewrite ([source lineage](../source-lineage.md)). |
| SYS-R4 | Verilator only, deterministic Python drivers, models and scoreboards; no Intel IP or commercial ROM/assets committed. |
| SYS-R5 | One full-system top and one maintained board top; no per-subsystem proof wrappers. A subsystem publishes its interface and focused regression before a consumer uses it; no test passes by weakening another contract. |
| SYS-R6 | No boot ROM: the CPU starts at `$0100` with DMG post-boot registers ([core](../core/HAS.md)), PPU registers ([video](../video/HAS.md)), APU state ([audio](../audio/HAS.md)), and VRAM zeroed by the reset sweep. The system is defined only after a load including the header. |

## Composition: `n2m_system`

| Blocks | |
| --- | --- |
| [`n2m_timebase`, `n2m_cpu`](../core/HAS.md), [`n2m_dma`](../dma/HAS.md), [`n2m_memory`](../memory/HAS.md), [`n2m_cartridge`](../cartridge/HAS.md) and [backing](#cartridge-backing), [`n2m_uart_loader`](../uart/HAS.md), [`n2m_timer`](../timer/HAS.md), [`n2m_interrupts`](../interrupts/HAS.md), [`n2m_ppu`](../video/HAS.md), [`n2m_apu`](../audio/HAS.md), [`n2m_joypad`](../joypad/HAS.md), [`n2m_serial`](../serial/HAS.md), [`n2m_display`](../display/HAS.md) | Blocks; wiring under [Architecture](#architecture). |

| Port | Contract |
| --- | --- |
| `clk_i`, `reset_i` | 25 MHz; system reset (loader and backing); the rest uses the core reset ([below](#reset-domains)). |
| `rom_load_write_i`, `rom_load_address_i[20:0]`, `rom_load_data_i[7:0]`, `rom_load_ready_o` | Direct preload (simulation): a ROM write into the [load port](../cartridge/HAS.md#load-port), held until ready, header captured as it passes. Ready needs the backing ready and no load outstanding: on-chip takes one write per edge in system reset, then one every second edge; SDRAM is not ready in reset or power-up, then one per access. Never used while the loader has a request in progress (asserted). |
| `uart_rx_i`, `uart_tx_o` | Loader [8-N-1 line](../uart/HAS.md#link); DE10-Lite Arduino D0/D1, DE2-115 JP5 GPIO0/1 ([board](../fpga/HAS.md)). |
| `core_reset_o` | Core reset level. |
| `buttons_i[7:0]` | Active-high [joypad order](../joypad/HAS.md#button-input), from the [board top](../fpga/HAS.md#joypad-input). |
| `serial_tx_valid_o`, `serial_tx_data_o[7:0]` | [Serial observation](../serial/HAS.md#interface). |
| `retirement_o`, `halted_o`, `stopped_o`, `locked_o`, `fault_o` | CPU observation and status. |
| `pixel_valid_o`, `pixel_shade_o[1:0]`, `pixel_x_o[7:0]`, `pixel_y_o[7:0]`, `line_start_o`, `frame_start_o` | [PPU stream](../video/HAS.md#interface). |
| `vga_red_o`, `vga_green_o`, `vga_blue_o` `[3:0]`, `vga_hsync_o`, `vga_vsync_o`, `pixel_start_o` | [VGA output](../display/HAS.md#interface). |
| `frame_swapped_o`, `frame_dropped_o`, `frame_repeated_o`, `display_valid_o` | Bank-policy observation. |
| `dram_addr_o[12:0]`, `dram_ba_o[1:0]`, `dram_cas_n_o`, `dram_cke_o`, `dram_clk_o`, `dram_cs_n_o`, `dram_dqml_o`, `dram_dqmh_o`, `dram_ras_n_o`, `dram_we_n_o`, `dram_dq_o[15:0]`, `dram_dq_oe_o`, `dram_dq_i[15:0]` | [SDRAM pins](../storage/HAS.md#controller-interface), data bus split; idle (deselected, clock low, released) with the on-chip or external backing. |
| `cart_bus_request_o`, `cart_bus_ready_i`, `cart_bus_response_i` | [External cartridge bus](#cartridge-backing) (backing records); request all-zero, inputs ignored unless `CART_EXTERNAL`. |

| Parameter | Meaning |
| --- | --- |
| `CART_SDRAM` | 0: on-chip backing (default); 1: SDRAM backing. |
| `CART_EXTERNAL` | 1: off-chip backing on the `cart_bus_*` pins (the [ASIC chip](../chip/HAS.md)); excludes `CART_SDRAM` (parameter assertion). |
| `DISPLAY` | 1 (default): the display tier drives the VGA pins and serves snapshots. 0: VGA pins parked (syncs high), `display_valid_o` and the snapshot levels low, so synthesis removes the unused tier. |
| `CART_ROM_BYTES`, `CART_RAM_BYTES` | On-chip sizes, default 2 MiB and 32 KiB. |
| `UART_CLKS_PER_BIT` | Loader bit period: 217 (115200 at 25 MHz) on the board, 8 in simulation. |
| `CART_LIBRARY` | 1 composes the [menu/library](../sw/HAS.md) (see below). |

**VRAM clear.** While the core is in reset (system reset, loader hold,
backing initialization) a 13-bit sweep writes `$00` to one VRAM byte per
edge, so 8192 edges clear it, as the DMG boot ROM does (Libbet relies on it,
#453). Preload and UART loads hold far longer; a bare KEY0 press shorter than
0.33 ms may leave VRAM partly uncleared. The boot logo is not reproduced.
Reset keeps stores and backing, resets MBC1 registers.

## Reset domains

| Reset | Drives |
| --- | --- |
| System `reset_i` | UART loader, cartridge backing (controller; SDRAM contents untouched otherwise). |
| Core `core_reset = reset_i \|\| loader hold \|\| !backing initialized` | Every other block; exposed as `core_reset_o`. |

The console waits for the backing (about 200 us for SDRAM); HOLD returns it
to reset for loading, RELEASE boots from `$0100`; the loader does not hold
after `reset_i`. A core reset clears the snapshot pin and restarts frame
IDs; the loader's pin-loss escape covers a reset under a request.

## Cartridge backing

The on-chip `n2m_cartridge_backing` (generate `g_onchip`) answers one edge
after acceptance; the SDRAM `n2m_sdram_backing` (`g_sdram`,
[storage](../storage/HAS.md)) answers a read nine clocks after acceptance
plus up to five for refresh, inside the machine cycle, so the console runs
unstretched from either.

The external backing (`g_external`, the [ASIC chip](../chip/HAS.md)) puts
both backing ports on one off-chip bus with the backing records: the
request is held until an edge samples `cart_bus_ready_i`, exactly one
response follows on a later edge, and one request is outstanding. The
SDRAM backing's arbitration applies: the mapper's ready is the bus ready
while nothing is outstanding, the load port's ready also excludes an edge
on which the mapper presents. `ext_owner_load_q` routes each response to
the owner recorded at acceptance; `reset_i` clears the outstanding flag, so
a response then is dropped. `initialized` is constant. A device that is
always ready and answers on the next edge gives the on-chip timing.
Assertions: known ready and response valid, no unrequested response, no
mapper ROM write.

The load port is shared: `direct_request` (a ROM write) is valid only while
`load_outstanding_q` is low; `load_request = rom_load_write_i ?
direct_request : loader_request`; backing ready gated by
`!load_outstanding_q` gives `rom_load_ready_o`, and by `!rom_load_write_i`
the loader's ready. `load_owner_direct_q` records each acceptance's owner
and masks the response to the loader, so the loader receives only its own
responses and direct writes are fire-and-forget. With at most one load
outstanding and every response after its acceptance, the owner changes only
after the previous response was routed. Direct and loader use may alternate
freely between loader frames, core running or held. Each accepted ROM write
(`load_accept && write && !ram`) feeds the mapper's header capture.

## I/O fan-out

The memory map forwards `$FF00-$FF7F` on its
[peripheral port](../memory/HAS.md#peripheral-port). Every block receives
the request, raises `io_selected_o` for its addresses and answers in the
same cycle; an `always_comb` chain returns the selected block's response,
else the default (`valid` mirrors the request, `$FF`, no fault, write
ignored). Claims are disjoint (one-hot-or-zero assertion), so the chain has
no priority and peripheral accesses keep the one-edge latency.

| Addresses | Block |
| --- | --- |
| `$FF00` | [joypad](../joypad/HAS.md#register) |
| `$FF01-$FF02` | [serial](../serial/HAS.md#registers) |
| `$FF04-$FF07` | [timer](../timer/HAS.md#registers) |
| `$FF0F` | [interrupt flags](../interrupts/HAS.md#flags) |
| `$FF10-$FF3F` | [APU](../audio/HAS.md#registers) registers and wave RAM |
| `$FF40-$FF45`, `$FF47-$FF4B` | [PPU](../video/HAS.md#registers) |
| `$FF46` | [DMA](../dma/HAS.md#register) |
| other | `$FF`, writes ignored |

`source_set_i` order: PPU VBlank 0, STAT 1, timer 2, serial 3, joypad 4. A
new block joins by adding its selected/response pair and set-request pulse.

## Architecture

All blocks share `clk_i`, including the raster; there is no second domain or
gate; `dram_clk_o` is the inverted clock (constant on-chip). The composition
owns only the load-routing registers; core reset is a combinational OR.

- `machine_cycle_enable` → CPU, timer, serial, DMA; `dot_enable` → PPU.
- CPU → DMA → memory: forwarding is combinational, so the CPU sees the one-edge latency (two at most while the engine holds the memory), absorbed within the 23/24-edge machine cycle.
- DMA `oam_*` → memory; memory cartridge port → mapper → backing; IE, IF, `divider_reset_o`, PPU VRAM/OAM ports and blocking as named in each block.
- PPU stream and `lcd_enable_o` → display and outputs; `dot_o`, `ly_o`, `mode_o`, `frame_complete_o`, DMA `active_o` unconnected (focused targets observe them).
- Loader snapshot ports ↔ display; `buttons_i` → joypad.

Verilator finds no combinational loop: the memory's held request breaks the
read path ([memory](../memory/HAS.md#request-pipeline)), the fan-out depends
only on the held request and block registers, and the cartridge path is
feed-forward with a registered response. Assertions: one-hot-or-zero
claims; no direct preload write while the loader presents or awaits a load
(`system_load_response_requested` with an assertion-only flag checks that no
load response arrives unrequested).

## Acceptance tiers

| Tier | Evidence ([DV](DV.md)) |
| --- | --- |
| CPU/program | [Smoke](DV.md#n2m_system-smoke): every region class, timer, IF, joypad, serial, HALT wakes, exact signature against the Python CPU and peripheral oracles. |
| Picture | [Background](DV.md#n2m_system-background-frame) and [objects](DV.md#n2m_system-objects-frame) frames equal the renderer; OAM by DMA. |
| Cartridge | [MBC1](DV.md#n2m_system-mbc1): 1 MiB/32 KiB banking, exact WRAM and cartridge RAM. |
| VGA | [VGA frame](DV.md#n2m_system-vga-frame): scaled, centered on the pins. |
| Storage and loading | [SDRAM boot](DV.md#n2m_system-sdram-boot): UART load of an 8-bank MBC1 image, readback, unstretched execution, cartridge RAM over UART; [direct preload](DV.md#n2m_system-direct-preload) shares the load port. |
| Readout | [Snapshot](DV.md#n2m_system-frame-snapshot): three displayed frames over UART equal their PPU frames; one equals the VGA output. |
| Games | [Licensed games](../conformance/DV.md#licensed-game-qualification) (on-chip 32 KiB, no RTL special cases or emulator pixels) and [Mooneye](../conformance/DV.md). |
| Board | [Board top](../fpga/HAS.md), its [smoke](../fpga/DV.md) and Quartus gate; physical behavior needs separate authorization. |

## Optional original-game library

`CART_LIBRARY=1` composes the [native menu/library](../sw/HAS.md) on the
cartridge boundary: the backing holds a complete library and a separate 64
KiB active image serves the CPU. Library validity/reset joins the core reset
condition; library and backing stay in the system domain. `CART_LIBRARY=0`
keeps the ordinary mapper and direct load. The menu scenarios and the
[DE2-115 library profile](../fpga/HAS.md#de2-115-profile) enable it.

## Files

| Path | Role |
| --- | --- |
| [`rtl/system/n2m_system.sv`](../../../../src/nand2mario/rtl/system/n2m_system.sv) | Top; [ASIC chip](../chip/HAS.md) wrappers beside it |
| [`dv/system/`](../../../../src/nand2mario/dv/system/) | Tests, [`peripheral_model.py`](../../../../src/nand2mario/dv/system/peripheral_model.py), SDRAM fixture |
| [`sw/system/`](../../../../src/nand2mario/sw/system/) | Owned programs and layouts |
| [`tools/mbc1_image.py`](../../../../src/nand2mario/tools/mbc1_image.py), [`tools/system_regression.py`](../../../../src/nand2mario/tools/system_regression.py) | Image expander, regression preparation |
