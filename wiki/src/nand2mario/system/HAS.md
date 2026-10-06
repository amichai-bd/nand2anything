# nand2mario system high-level architecture

## Purpose

The target nand2mario system composes the verified core with memory, timer/interrupt,
DMA, Game Boy PPU, cartridge loading, input, UART host control, storage, audio,
frame snapshot, and VGA output. The default and FPGA target clock is 25 MHz.
The destination is original Game Boy games on our LR35902-compatible FPGA,
including game switching and SDRAM control. It is not RISC-V and requires no
CPU caches or operating system. Project test-program tools are useful local
engineering tools, not a mandate for a new complete compiler/OS stack.

## Required behavior

- Project address maps, interrupt assignment, packet commands, pixel policy,
  cartridge policy, and board pins remain nand2mario-owned.
- Common reset/CDC/assertions, UART byte PHY, VGA raster timing, and narrow
  synchronous RAM are reused only at their documented boundaries.
- SDRAM adaptation preserves its MIT notice. The PPU and every other
  subsystem are independently rewritten from behavior evidence as listed in
  the [source lineage](../source-lineage.md); no reference PPU code is copied.
- Simulation uses only Verilator with deterministic Python drivers, models,
  and scoreboards. Intel IP and commercial ROM/assets are not committed.
- The integrated test uses an owned generated image, reaches an exact memory
  signature, and exposes bounded CPU, input, frame, UART, and audio activity.

## Composition: `n2m_system`

[`n2m_system`](../../../../src/nand2mario/rtl/system/n2m_system.sv) is the
single growing full-system simulation top. There are no per-subsystem proof
wrappers; later subsystems attach inside this module. Today it composes:

- `n2m_timebase`, producing the exact 4,194,304 Hz dot enable and the
  1,048,576 Hz machine-cycle enable from the 25 MHz clock
  ([core HAS](../core/HAS.md#initial-timebase-interface));
- `n2m_cpu`, the complete LR35902 core ([core HAS](../core/HAS.md#complete-cpu-interface));
- `n2m_memory`, the Game Boy memory map ([memory HAS](../memory/HAS.md#system-memory-map)),
  whose IE register drives the CPU's `interrupt_enable_i`;
- `n2m_cartridge` and `n2m_cartridge_backing`, the header-selected
  ROM-only/MBC1 mapper and its on-chip backing store
  ([cartridge HAS](../cartridge/HAS.md)) on the memory's cartridge port,
  serving the ROM and cartridge RAM windows with banked images of up to
  2 MiB and 32 KiB;
- `n2m_timer`, the DIV/TIMA/TMA/TAC registers ([timer HAS](../timer/HAS.md)),
  counting the same machine-cycle enable and reset by the CPU's
  `divider_reset_o` on STOP entry;
- `n2m_interrupts`, the IF register ([interrupts HAS](../interrupts/HAS.md)),
  driving the CPU's `interrupt_flags_i` and cleared by its `interrupt_ack_o`;
- `n2m_dma`, the OAM DMA ([DMA HAS](../dma/HAS.md)), placed between the CPU
  and the memory map as the second bus master: it forwards the CPU's
  requests, restricts them to HRAM during a transfer, copies the source page
  into OAM through the memory's DMA write port and answers `$FF46` through
  the fan-out;
- `n2m_ppu`, the PPU ([video HAS](../video/HAS.md)), consuming the dot
  enable, answering its LCD registers through the fan-out, reading VRAM and
  OAM through the memory map and blocking CPU VRAM/OAM access by mode, and
  requesting the VBlank and STAT interrupt flags;
- `n2m_joypad`, the P1 register ([joypad HAS](../joypad/HAS.md)), sampling
  the system's button input and supplying the CPU's `joyp_selected_active_i`
  and `wake_i`;
- `n2m_serial`, the SB/SC registers ([serial HAS](../serial/HAS.md)),
  counting the same machine-cycle enable and exposing each transmitted byte;
- `n2m_display`, the display tier ([display HAS](../display/HAS.md)):
  the frame bridge stores complete PPU frames in the three-bank frame
  store and the scanout drives the 3x scaled, centered 640x480 VGA output
  through the common raster timing, all in the system clock domain.

Ports and tie-offs:

| Port | Contract |
| --- | --- |
| `clk_i`, `reset_i` | 25 MHz system clock and active-high synchronous reset applied to every block. |
| `rom_load_write_i`, `rom_load_address_i[20:0]`, `rom_load_data_i[7:0]` | The cartridge [load port](../cartridge/HAS.md#interfaces), accepted during reset: one image byte per edge into the ROM backing, with the header bytes captured by the mapper as they pass. |
| `buttons_i[7:0]` | Active-high buttons in the [joypad order](../joypad/HAS.md#button-input) (Right, Left, Up, Down, A, B, Select, Start); debounced by the later board wrapper. |
| `serial_tx_valid_o`, `serial_tx_data_o[7:0]` | The serial port's [transmit observation](../serial/HAS.md#interfaces): one cycle per completed byte; the later host UART forwards it. |
| `retirement_o` | The CPU's 143-bit architectural observation record; observation only. |
| `halted_o`, `stopped_o`, `locked_o`, `fault_o` | CPU execution status. |
| `pixel_valid_o`, `pixel_shade_o[1:0]`, `pixel_x_o[7:0]`, `pixel_y_o[7:0]`, `line_start_o`, `frame_start_o` | The PPU [pixel stream and markers](../video/HAS.md#interface), one pulse per pixel; the display tier consumes the same stream inside. |
| `vga_red_o[3:0]`, `vga_green_o[3:0]`, `vga_blue_o[3:0]`, `vga_hsync_o`, `vga_vsync_o`, `pixel_start_o` | The display tier's [VGA output](../display/HAS.md#interface): 4:4:4 RGB, active-low syncs and the output-frame start pulse; the later board top maps them to pins. |
| `frame_swapped_o`, `frame_dropped_o`, `frame_repeated_o`, `display_valid_o` | The display tier's [bank-policy observation](../display/HAS.md#interface). |

Inside: the joypad's selected-active level and wake pulse drive the CPU's
STOP policy and release, so a selected button press ends STOP. No boot ROM
exists: the CPU starts at `$0100` and the loaded image's header entry stub
reaches the program; the LCD is off after reset until the program enables
it.

Reset enters the CPU at `$0100` with the memory map's stores and the
cartridge backing unchanged and the MBC1 registers at their reset values;
the ROM holds whatever the load port wrote. Without a loaded image the CPU
executes undefined store contents and the mapper has no header, so the
system is defined only after a load that includes the header.

Parameters `CART_ROM_BYTES` (default 2 MiB) and `CART_RAM_BYTES` (default
32 KiB) size the simulation backing; a target may choose smaller stores
when its image allows. The FPGA composition sets its own backing in its
wrapper.

## I/O fan-out

The memory map forwards every `$FF00-$FF7F` access to its
[peripheral port](../memory/HAS.md#peripheral-port). `n2m_system` fans that
port out to the register-mapped blocks: each block receives the forwarded
request, raises `io_selected_o` for the addresses it claims and answers in
the same cycle; the fan-out returns the response of the selected block, and
for an unclaimed address the default of open-bus `$FF`, no fault, write
ignored. Claims are disjoint (an assertion checks it) and the register map
inside the window is:

| Addresses | Block |
| --- | --- |
| `$FF00` | [joypad](../joypad/HAS.md#register) |
| `$FF01-$FF02` | [serial](../serial/HAS.md#registers) |
| `$FF04-$FF07` | [timer](../timer/HAS.md#registers) |
| `$FF0F` | [interrupt flags](../interrupts/HAS.md#flags) |
| `$FF40-$FF45`, `$FF47-$FF4B` | [PPU LCD registers](../video/HAS.md#registers) |
| `$FF46` | [DMA register](../dma/HAS.md#register) |
| other | unclaimed: reads `$FF`, writes ignored |

The interrupt-flag block's `source_set_i` bit order is VBlank, STAT, timer,
serial, joypad: the PPU's one-cycle VBlank and STAT pulses drive bits 0 and
1, the timer bit 2, the serial port bit 3 and the joypad bit 4. A later
block joins by adding its selected/response pair to the fan-out and its
set-request pulse to that vector.

## Acceptance tiers

Subsystem acceptance precedes the CPU/program smoke, the composed system
smoke, and the structural/Quartus board work. The CPU/program smoke is
implemented by the [`n2m_system` smoke](DV.md): a locally assembled program
runs out of RTL memory with the real timebase, exercises the timer,
interrupt-flag, joypad and serial registers, sleeps in HALT until the timer,
joypad and serial interrupts and returns through their handlers, reads
buttons the bench presses, transmits an exact byte string on the serial
observation port, every retirement matches the Python CPU oracle over the
Python memory map with the timer, interrupt-flag, joypad and serial models,
and WRAM/HRAM end in an exact signature. The
[background frame test](DV.md#n2m_system-background-frame) adds the first
frame observable: an owned program draws a background, takes one VBlank
interrupt and one captured frame matches the Python renderer. The
[objects frame test](DV.md#n2m_system-objects-frame) completes the DMG
picture: an owned program draws background, window and sprites whose OAM
arrives by DMA from the VBlank handler, and the captured frame matches the
renderer. The [MBC1 test](DV.md#n2m_system-mbc1) runs an owned 1 MiB / 32 KiB-RAM
MBC1 image: code executes from switched banks, both banking modes and the
RAM enable are exercised, and WRAM and the cartridge RAM end in an exact
signature. The [VGA frame test](DV.md#n2m_system-vga-frame) is the
frame-bridge/VGA tier: the background program's frame reaches the VGA pins
scaled and centered. The composed system smoke with UART and audio
observables, and the board work, are later tiers.
Quartus evidence does not replace Verilator behavior, and physical behavior
is not claimed without separate authorization.

Reference file lineage is in the [source lineage](../source-lineage.md).
