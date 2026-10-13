# Hack computer architecture

`hack_computer` ([`hack_computer.sv`](../../../../src/nand2tetris/rtl/system/hack_computer.sv))
is the complete Hack computer: [`hack_cpu`](../core/HAS.md), a 32Kx16 ROM,
16Kx16 RAM, an 8Kx16 screen RAM scanned out as 640x480 VGA, a PS/2 keyboard
decoder, a UART transmitter register, a frame counter and a UART debug bridge.
One 25 MHz clock; synchronous active-high `rst_i` clears every register except
memory contents, holds the CPU at PC 0 and suppresses every write. Its logic is
`hack_computer_core`, which takes every memory through ports; `hack_computer`
adds the FPGA and simulation memories and the [ASIC chip](../chip/HAS.md) its own.
The DE2-115 board top is specified [below](#de2-115-board-port).

## Memory map

The [software tools spec](../../../tools/n2t-sw/SPEC.md#system-contract) owns
the memory map (RAM, SCREEN, KBD, UART_TX, FRAME, reserved), key codes, FRAME
rate and ROM image. The CPU and debug port share its 15-bit data space; the ROM
is a separate 32Kx16 [`n2a_rom`](../../common/memory/HAS.md#synchronous-rom-with-initial-contents)
named by `ROM_INIT_FILE` and optionally selected by `ROM_INIT_PLUSARG_FORMAT`.

## Instruction timing

One instruction every two clocks. Phase 0 presents PC to the ROM and A to the
data space (registered reads); phase 1 executes with the fetched word and M
operand, landing writes and updating A, D and PC at its edge. Every data read
returns the word selected at one edge on the next cycle, for CPU and debug
alike. The word returned for a write edge is the old one on the FPGA build
and the new one on the chip; no consumer reads it (asserted). A frame is
420000 clocks (210000 unstalled instructions).

## Screen and VGA

The 512x256 SCREEN is letterboxed in 640x480 with its top-left at VGA
(64, 112); the surround is black.

| Port | Width | Contract |
| --- | ---: | --- |
| `vga_r_o`, `vga_g_o`, `vga_b_o` | 8 each | `0xFF` white, `0x00` otherwise and when blanked. |
| `vga_hs_o`, `vga_vs_o` | 1 | Active-low common 640x480 [VGA timing](../../common/vga/HAS.md) (96 clocks, 2 lines). |
| `vga_blank_o` | 1 | High outside the visible region. |

All six outputs are mutually aligned.

## Keyboard

`ps2_clk_i`/`ps2_data_i` carry a Set-2 keyboard into the common
[`n2a_ps2_rx`](../../common/ps2/HAS.md). `scan_inject_*` offers one more Set-2
byte per cycle (`scan_inject_valid_i`, `scan_inject_byte_i`, taken when
`scan_inject_ready_o` is high) into the same decoder; on the DE2-115 the common
[JTAG keyboard endpoint](../../common/jtag/HAS.md) drives it. A physical frame
completing that cycle wins and refuses the offer; the endpoint resubmits.
Simulation tops may tie it off.

KBD holds the code of the last key made; releasing it returns 0 even if another
key is held; releasing another key changes nothing. Shift (`0x12`, `0x59`)
selects US shifted symbols and uppercase and is never reported; Enter and
keypad Enter give 128; unmapped keys hold 0; parity or stop errors are ignored.

## UART transmitter

UART_TX drives `uart_tx_o` through the common [`n2a_uart_tx`](../../common/uart/HAS.md)
at 115200 baud (217 clocks per bit, 8-N-1). A write stores the low byte in one
holding register; busy reads 1 until its stop bit completes. A write while busy
replaces the pending byte.

## UART debug bridge

`uart_rx_i` takes host commands at the same rate and framing (common
`n2a_uart_rx`); responses leave on `uart_tx_o`. 16-bit fields are big-endian.

| Command | Host bytes | Response |
| --- | --- | --- |
| peek | `'R'` `addr_hi` `addr_lo` | `data_hi` `data_lo` |
| poke | `'W'` `addr_hi` `addr_lo` `data_hi` `data_lo` | `'K'` after the write lands |
| block read | `'B'` `addr_hi` `addr_lo` `count_hi` `count_lo` | `count` words upward, two bytes each |

- Address bit 15 is ignored; blocks wrap `0x7FFF` to `0x0000`; count 0 sends
  nothing. The whole screen is one 16384-byte block, about 1.4 s.
- Non-command bytes, framing errors and bytes during execution are ignored; the
  host waits for each response.
- A gap over 32 bit periods (`IDLE_LIMIT_BITS`, about 0.28 ms) abandons a
  command without response or access; the host resynchronizes by pausing longer.
- Each word is one data-space access (I/O words included) with the CPU held
  between instructions for one cycle. A poke of UART_TX queues it after `'K'`.
- Responses beat pending prints (busy stays high, never dropped); a print on
  the line finishes first; a block's `2 * count` bytes are consecutive.
- Reset drops a partial command or block without writing.

## Debug hook

The bridge uses this hook, also exposed for simulation:

| Port | Dir | Width | Contract |
| --- | --- | ---: | --- |
| `dbg_stall_i` | in | 1 | High: no new instruction starts; one in phase 1 completes. |
| `dbg_stalled_o` | out | 1 | High exactly while the CPU is held (by this port or the bridge); only then the data port is the debug side's. |
| `dbg_address_i` | in | 15 | Read every edge while stalled. |
| `dbg_read_data_o` | out | 16 | Word at the previous edge's address (CPU decode). |
| `dbg_write_i`, `dbg_write_data_i` | in | 1, 16 | Write at the edge when stalled. |
| `dbg_tx_valid_i`, `dbg_tx_byte_i` | in | 1, 8 | Byte to transmit, taken when `dbg_tx_ready_o` is high. |
| `dbg_tx_ready_o` | out | 1 | Transmitter can accept from this port. |

Debug bytes beat prints; the bridge beats the external port (use it with
`uart_rx_i` high). VGA and FRAME run while stalled; `pc_o` exposes PC.
`dbg_stall_i` and `uart_rx_i` must be known; debug writes when not stalled or
in reset are ignored; a stall held through reset keeps PC 0.

## Architecture

[`src/nand2tetris/rtl/system/`](../../../../src/nand2tetris/rtl/system/) holds
thin wrappers around the CPU and common `n2a_rom`, `n2a_sync_ram`,
`n2a_tdp_ram`, `n2a_vga_timing`, `n2a_ps2_rx`, `n2a_uart_tx`, `n2a_uart_rx`;
state types live in `hack_system_pkg`, listed first in every source list.

| Module | Design |
| --- | --- |
| `hack_computer_core` | `phase_q` drives `step_i`; next phase `phase_q ? 0 : !stall_request` with stall request = bridge `stall_o` OR `dbg_stall_i`, and `dbg_stalled_o = !phase_q && stall_request`. PC and A hold across both phases, so a stall only lengthens phase 0. The data port is muxed by `dbg_stalled_o` (bridge while its `stall_o`, else `dbg_*`), write gated by `!rst_i`. Decode: bit 14 clear RAM, `14:13 = 10` SCREEN, `11` I/O word `12:0` (0 KBD, 1 UART_TX, 2 FRAME). Memory ports: `rom_*` (PC, word one edge later), `ram_*` 16384x16, `screen_*` 8192x16 data side, `scan_*` 8192x16 VGA side, one shared write word; the I/O word and source select (`SOURCE_RAM`, `SOURCE_SCREEN`, `SOURCE_IO`) are registered for uniform one-cycle reads. `write_edge_word_reaches_cpu` and `_bridge` assert that the word read on a data write edge is never consumed: the CPU never steps in the next cycle (a write edge is followed by phase 0) and the bridge captures only its own read edge. |
| `hack_computer` | Core plus `n2a_rom` `u_rom` (32768x16, `ROM_INIT_FILE`), `n2a_sync_ram` `u_ram` and `n2a_tdp_ram` `u_screen` (A data, B scan); the instance names the QSF and fitter checks use are unchanged. |
| `hack_chip_computer`, `hack_chip` | The [ASIC chip](../chip/HAS.md) composition and its pad ring. |
| `hack_vga` | `in_box` is x 64..575, y 112..367; word `{box_y, box_x[8:4]}`, bit `box_x[3:0]`. Two register stages align pixel, sync and blank two clocks after the counters; one read per pixel, no FIFO. `frame_o` counts `frame_end_o`. |
| `hack_ps2_keys` | Takes a clean frame or, with no frame event that cycle, the injected byte (`inject_ready_o = !rx_valid`). State: `break_pending`, `extended_pending`, two shift flags, held `{held_extended, held_scan}`; `F0`/`E0` set flags that the next byte consumes; makes store the raw identity, matching breaks clear it, so a release matches its press across shift changes. A table maps identity to code; `\` and `"` are spelled `8'h5C`, `8'h22` (Quartus rejects those escapes). |
| `hack_uart_mmio` | `pending_q`/`byte_q` hold one CPU byte. TX valid is `dbg_tx_valid_i \|\| pending_q`, bridge byte first; the CPU byte is accepted only with the bridge idle and TX ready, clearing `pending_q`; a write in the acceptance cycle leaves the new byte pending. `busy_o = pending_q \|\| uart busy`. |
| `hack_uart_bridge` | State: `is_write`, `is_block`, 15-bit address, 16-bit `word` and `count`, plus an `idle` counter. `IDLE` (left only on `'R'`, `'W'`, `'B'`) → `ADDR_HI` → `ADDR_LO` → `DATA_HI` → `DATA_LO`; while collecting, `idle` reaching `IDLE_LIMIT_BITS * CLKS_PER_BIT - 1` returns to `IDLE`; count 0 returns from `DATA_LO`. `ACCESS` holds `stall_o` until `stalled_i`; reads then `CAPTURE` the word; `SEND_HI`/`SEND_LO` offer `'K'` or the word until `tx_ready_i` (a poke's `'K'` beats a just-poked UART_TX byte). A block with `count > 1` steps the address and returns to `ACCESS`. `write_o` is gated by `rst_i`. |

Common PS/2 and UART blocks use `rst_i` asynchronously (its release is already
synchronous): `SYNCASYNCNET` is waived in `hack_computer_core.sv`, and unused common
outputs have scoped `PINCONNECTEMPTY` waivers. Asserted: no CPU write while
`dbg_stalled_o`; zero RGB while blank; bridge writes only while stalled and
outside reset, offered byte stable until accepted.

## DE2-115 board port

Board top [`hack_de2_115`](../../../../src/nand2tetris/fpga/hack_de2_115.sv) on a
Cyclone IV E `EP4CE115F29C7`, project
[`hack_de2_115.qsf`](../../../../src/nand2tetris/fpga/hack_de2_115.qsf) and
[`hack_de2_115.sdc`](../../../../src/nand2tetris/fpga/hack_de2_115.sdc). Synthesized
and timed; Tetris shown on the board ([board run](#board-run)).

| Area | Mapping |
| --- | --- |
| Clock | `CLOCK_50` into [`hack_de2_115_pll`](../../../../src/nand2tetris/fpga/hack_de2_115_pll.sv): c0 25 MHz system (one domain), c1 25 MHz at 180 degrees on `VGA_CLK` for the ADV7123. |
| Reset | `KEY[0]` or PLL unlocked asserts `n2a_reset_sync`; release synchronous. |
| VGA | 8-bit R/G/B, HS, VS direct; `VGA_BLANK_N` inverted blank; `VGA_SYNC_N` low. |
| PS/2 | On-board connector into `hack_computer`. |
| JTAG keyboard | `n2a_jtag_virtual` (instance 0) and `n2a_jtag_keyboard` on the system clock into `scan_inject`; host [`tools/jtag`](../../../tools/jtag/SPEC.md) `type_text`. |
| UART | JP5 `GPIO[0]` = `UART_RX`, `GPIO[1]` = `UART_TX`, 3.3 V, 115200; same pins as the nand2linux console. |
| Memories | Intel backends (64 KB ROM from staged `hack_rom.mif`, 32 KB RAM, 16 KB screen in M9K); the qsf sets `INTEL_DEVICE_FAMILY` to `Cyclone IV E` per instance with `set_parameter`. |
| Timing | 25 MHz system plus `jtag_tck` (10 MHz). RGB and `VGA_BLANK_N` timed against `VGA_CLK` with the nand2linux ADV7123 budget; mailbox buses timed (max 80 ns / 100 ns, min 0), only named first synchronizer stages false-pathed; JTAG collections required (`hack_jtag_required`, skipped only under `quartus_map`). |
| LEDs, 7-segment | Driven off (`LEDR`, `LEDG` low, `HEX0`-`HEX7` high), false-pathed. |

Other unused pins stay tri-stated (`RESERVE_ALL_UNUSED_PINS`). Every pin and
electrical line is copied verbatim from the reviewed nand2linux
[DE2-115 project](../../nand2linux/fpga/DE2-115.md) (Terasic manual plus two
System Builder QSFs); none is entered from memory.

### Lint

`python3 -m unittest src/nand2tetris/tools/tests/test_de2_115_board.py` checks
pin lines verbatim against nand2linux, LEDs driven off, Cyclone IV E on every
Intel memory, sources present, and `verilator --lint-only -Wall` clean with
portable memory twins, a port-only `altpll`
[stub](../../../../src/nand2tetris/dv/fpga/altpll_lint_stub.sv) and the common
`sld_virtual_jtag` [stub](../../../../src/common/dv/jtag/sld_virtual_jtag_lint_stub.sv).
[`hack_de2_115_lint.vlt`](../../../../src/nand2tetris/dv/fpga/hack_de2_115_lint.vlt)
waives exactly the two stub file names, the system reset consumed
asynchronously by common PS/2 and UART but synchronously by `hack_computer`,
and the JTAG endpoint's two local reset synchronizers.

### Build flow

[`n2t_quartus.py`](../../../../src/nand2tetris/tools/n2t_quartus.py) offers
`stage`, `compile`, `update_mif` and `program` functions and this CLI, run from
the repository root with every run directory under `workdir/`:

```sh
python3 src/nand2tetris/tools/n2t_quartus.py build   -o workdir/n2t/quartus/<run> [sources...]
python3 src/nand2tetris/tools/n2t_quartus.py update  -o workdir/n2t/quartus/<run> [sources...]
python3 src/nand2tetris/tools/n2t_quartus.py program -o workdir/n2t/quartus/<run> [--cable NAME]
python3 src/nand2tetris/tools/n2t_quartus.py <action> --dry-run -o <run>   # print the vendor commands
```

| Action | Behavior | Timeout |
| --- | --- | --- |
| `build` | Builds the program (default `sw/tetris` + `sw/os`, `n2t_build.py` sources, or one `rom.hex`) into `<run>/program/`, stages QSF, QPF, SDC and every source with its `` `include `` closure at repository paths, writes `hack_rom.mif`, runs `quartus_sh --flow compile hack_de2_115`; `stage.json` and `compile.json` record hashes and the review below. | 3600 s |
| `update` | New MIF, then `quartus_cdb --update_mif` and `quartus_asm`; `update.json` records MIF and SOF hashes. | 900 s |
| `program` | `quartus_pgm -c <cable> -m jtag -o "p;<sof>@1"` (default first `jtagconfig` cable); needs exit 0 and the success line. SRAM only. | 120 s |

Each action holds its locks for its whole transaction: `/tmp/n2l-quartus.lock`
on every host, plus `/tmp/n2l-heavy.lock` for `build` and `update` on the board
host only ([host BKM](../../../bkm/bkm_host.md)); WSL (`host_check.py` `is_wsl`)
takes no heavy lock. `--dry-run` prints locks as `flock` prefixes. Each vendor
tool runs in its own process group, killed and reaped on timeout before locks
release; output appends to `compile.log`, `update.log` or `program.log`.

`compile.json` holds Fitter Summary resources, worst slack per check over both
corners, Fmax per clock, each memory's `INTEL_DEVICE_FAMILY` with
`family_override_applied`, `timing_met`, and distinct (including nested)
warning codes.

### Synthesis results

Tetris (`build` defaults), Quartus Prime 25.1std.0 Build 1129 Lite,
EP4CE115F29C7. All 118 pins at QSF locations; the post-fit netlist shows each
of the 83 LED and segment pins driven by a constant buffer with constant output
enable, not tri-stated.

| Item | Result |
| --- | --- |
| Logic | 1,546 of 114,480 logic elements (800 registers), 118 pins, 1 PLL. |
| Memory | 917,504 bits in 112 of 432 M9Ks: ROM 32768 x 16 (`hack_rom.mif`), RAM 16384 x 16, screen 8192 x 16 true dual port, each one `altsyncram`. |
| Family override | `INTEL_DEVICE_FAMILY = Cyclone IV E` for `n2a_rom:u_rom`, `n2a_sync_ram:u_ram`, `n2a_tdp_ram:u_screen`. |
| Timing | Met at every corner. Worst setup 14.97 ns (RGB/BLANK vs `vga_dac_clk`; system clock 19.15 ns, `jtag_tck` 26.79 ns), hold 0.12 ns, recovery 15.58 ns, removal 0.56 ns, minimum pulse width 9.4 ns. System Fmax 47.97 MHz at slow 85 C vs 25 MHz. No unconstrained clocks or ports. |
| Compile time | 122 s on the WSL host under load; first compile 836 s. |
| Fast MIF update | 26.3 s with a 2300-word demo (SOF `2b803ac6…` vs `0803ff39…`). |

No critical warning; eight warning codes (13410 nested under 13024):

| Code | Disposition |
| --- | --- |
| 10036 | `unused_pll_clocks` holds unused PLL c2-c4, never read. |
| 12241 | Only `u_vjtag`'s 21 unused optional outputs (`tms`, 16 `jtag_state_*`, `virtual_state_e1dr`, `_pdr`, `_e2dr`, `_cir`); any other port fails ([nand2linux](../../nand2linux/fpga/DE2-115.md#design-subjects)). |
| 13024, 13410 | 84 constant outputs by design: `VGA_SYNC_N`, `LEDR`, `LEDG` at GND, `HEX0`-`HEX7` at VCC. |
| 15064 | PLL c1 reaches `VGA_CLK` by general routing; DAC paths are timed (18.54 ns worst hold slack vs a 20 ns half-pixel window); jitter unmeasured. |
| 15714 | 113 outputs use board default drive. |
| 169177 | AN 447 advisory for the four LVTTL inputs. |
| 292013 | LogicLock licence note; unused. |

### Board run

SOF `0803ff39…` (byte-identical after `update` back to Tetris) programmed over
`USB-Blaster [1-1]` onto `020F70DD` (EP4CE115) in 8.7 s. Webcam stills 20 s and
56 s later show the Tetris well with pieces falling and stacking (no keyboard).
Over JP5, `hack_uart.py peek FRAME` returned `0x0301`, `0x030c`, `0x0aa9` and
`peek 0` read SP `0x0117`. PS/2 input was not tested. The LEDs-off image has synthesis and post-fit
evidence only; its webcam check is
[issue 230](https://github.com/amichai-bd/nand2anything/issues/230).
