# nand2mario DE10-Lite board architecture

The additional 25 MHz [DE2-115 profile](DE2-115.md) preserves this DE10-Lite
contract and owns its electrical adapter and verification.

## Purpose

[`n2m_de10_lite`](../../../../src/nand2mario/fpga/n2m_de10_lite.sv) is the
single maintained nand2mario board top. It binds the verified
[`n2m_system`](../system/HAS.md#composition-n2m_system) to the Terasic
DE10-Lite, device **10M50DAF484C7G** (MAX 10), in one 25 MHz domain. It is the
board tier of the [system acceptance tiers](../system/HAS.md#acceptance-tiers):
it adds the clock, reset, host joypad, board controls, VGA pins and status
display, and nothing that changes system behavior. Physical programming and
observed board behavior are separate, owner-authorized steps.

## Configuration

The board top has one configuration: `n2m_system` with the **SDRAM
cartridge backing** (`CART_SDRAM` 1) on the board's 64 MiB SDRAM and the
[UART cartridge loader](../uart/HAS.md) on Arduino D0/D1. The host loads a
cartridge image over the UART while the loader holds the console core, and
releases it ([storage HAS](../storage/HAS.md), [system HAS](../system/HAS.md#reset-domains)).

The on-chip backing remains an `n2m_system` simulation and build option, but
it is **not a board configuration**. On the board nothing writes it: the
direct preload port is a simulation path and the loader writes the SDRAM
backing. An on-chip ROM with no write port and no initialization content
holds no cartridge, and Quartus does not synthesize such an array
sensibly. A 64 KiB never-written backing alone grew analysis and synthesis
past 3.8 GiB within a minute and was stopped. The top therefore never
instantiates it.

## Clock and reset

The 50 MHz oscillator `MAX10_CLK1_50` feeds one MAX 10 PLL at divide by two.
The resulting 25 MHz clock drives every block: CPU, PPU, display, scanout,
SDRAM controller, loader, joypad decoder, debouncer and status logic.
`DRAM_CLK` is the controller's inverted system clock, the
[storage clock relation](../storage/HAS.md#device-and-board-assumptions):
the device samples commands and write data 20 ns after the launching edge,
and the CAS-latency-two read word is captured at the next controller edge.
This is the same pin phase and capture point that nand2doom qualified on
the same DE10-Lite SDRAM part. The pin, L14, is not a dedicated PLL output,
so the inverted clock leaves through fabric. `n2m_de10_lite_clock` has two
backends with the same module name, selected only by the source list: the
Intel `altpll` for Quartus and a portable divide-by-two with a lock delay for
Verilator ([MAS](MAS.md#clock-backends)).

KEY0 (active low) or a PLL that has not locked asserts reset asynchronously;
the common [`n2a_reset_sync`](../../common/clock_reset/HAS.md) releases it on
a 25 MHz edge. That board reset is `n2m_system`'s system reset and also
resets the JTAG keyboard endpoint, the scan-code decoder and the debouncer.
Inside the system the console **core** stays in reset until the SDRAM is
initialized, 5036 clocks (about 200 us) after release, and while the
loader holds it ([system HAS](../system/HAS.md#reset-domains)). A KEY0 press
restarts the SDRAM power-up sequence. Nothing refreshes the SDRAM during its
power-up wait, so a cartridge must be reloaded after a KEY0 press or after
programming.

## Joypad input

The joypad byte `buttons_i` of `n2m_system` is the OR of two sources, both
active-high in the [joypad order](../joypad/HAS.md#button-input).

**Host JTAG keyboard (primary).** The common
[Virtual JTAG keyboard endpoint](../../common/jtag/HAS.md) receives raw Set-2
bytes from a host over the board's USB-Blaster. The board top always accepts
the offered byte. `n2m_scancode_buttons` folds `E0` (extended) and `F0`
(release) into the next code and sets (make) or clears (break) the named
button:

| Button | Key | Set-2 make |
| --- | --- | --- |
| Right | Right arrow | `E0 74` |
| Left | Left arrow | `E0 6B` |
| Up | Up arrow | `E0 75` |
| Down | Down arrow | `E0 72` |
| A | X | `22` |
| B | Z | `1A` |
| Select | Space | `29` |
| Start | Enter | `5A` |

Every other code is consumed and ignored; an unmapped make never presses a
button and an unmapped break never releases one. Reset releases every
button. The host side is the [n2m board tool](../../../tools/n2m-board/SPEC.md)
on the shared [JTAG keyboard transport](../../../tools/jtag/SPEC.md).

**Board fallback.** `SW[7:0]` are held button levels in the same joypad
order (SW0 Right ... SW7 Start), and KEY1 pressed is Start. These pins are
asynchronous: `n2m_board_inputs` passes each through the common two-flop
synchronizer, samples them every 1 ms and changes an output only after two
agreeing samples, so contact bounce shorter than one sample period never
reaches the joypad. A fallback press therefore appears 1 to 2 ms after the
contact settles.

## VGA

The display tier's 4:4:4 RGB and active-low syncs drive the board's
resistor DAC pins directly: 640x480 at 25 MHz on the common raster
timing, the 160x144 frame scaled 3x and centered
([display HAS](../display/HAS.md)).

## Status display

| LEDR | Meaning |
| --- | --- |
| 0 | PLL locked |
| 1 | Console core in reset: board reset, SDRAM not yet initialized, or the loader holds the core |
| 2 | CPU halted |
| 3 | CPU stopped (STOP) |
| 4 | CPU locked (illegal opcode) |
| 5 | CPU fault |
| 6 | Display valid (a complete frame is shown) |
| 7 | Heartbeat: bit 24 of the clock counter since reset release, toggling every 0.67 s |
| 8 | Any joypad button pressed (JTAG or fallback) |
| 9 | Serial byte transmitted in the last 168 ms |

`HEX3`..`HEX0` show the `pc_after` of the last retired instruction (or
interrupt entry) in hexadecimal, most significant digit on HEX3, and
`HEX5`..`HEX4` the last byte the serial port transmitted. Both reset with
the console core, so they read `0000` and `00` after a load until the
first retirement or transmission. The digits
are active low with the decimal point off.

## Pins and electrical interfaces

[`n2m_quartus.json`](../../../../src/nand2mario/cfg/n2m_quartus.json) owns
every pin. Locations follow the Terasic DE10-Lite User Manual pin tables;
the clock, KEY0 and VGA pins equal the cross-checked
[nand2doom DE10-Lite manifest](../../nand2doom/fpga/HAS.md#de10-lite-electrical-interfaces),
which a unit test compares.

| Signal | Pins | Standard and drive |
| --- | --- | --- |
| `MAX10_CLK1_50` | P11 | 3.3-V LVTTL |
| `KEY[1:0]` | A7, B8 | 3.3 V Schmitt trigger |
| `SW[7:0]` | C10, C11, D12, C12, A12, B12, A13, A14 | 3.3-V LVTTL |
| `LEDR[9:0]` | A8, A9, A10, B10, D13, C13, E14, D14, A11, B11 | 3.3-V LVTTL, 4 mA |
| `HEX0`..`HEX5[7:0]` | manual table 3-8 | 3.3-V LVTTL, 4 mA |
| `VGA_R/G/B[3:0]`, `VGA_HS`, `VGA_VS` | manual table 3-10 | 3.3-V LVTTL, 8 mA |
| `UART_RXD` (Arduino D0), `UART_TXD` (Arduino D1) | AB5, AB6 | 3.3-V LVTTL; RX weak pull-up, TX 4 mA |
| `DRAM_*` (address, bank, commands, `LDQM`/`UDQM`, `DQ[15:0]`, `CLK`) | manual table 3-12 | 3.3-V LVTTL, 8 mA |

All other pins are tri-stated inputs. The board's KEYs are debounced by
Schmitt triggers; its switches are not, which the debouncer covers. The
loader UART runs 8-N-1 at 115200 baud ([UART HAS](../uart/HAS.md#link)) and is
a **3.3 V logic** interface. The host's USB-to-serial adapter must be 3.3 V
TTL, with its TXD on D0, its RXD on D1 and a shared ground; a 5 V or RS-232
adapter damages the pins. The board has no USB-to-UART bridge. The RX pull-up
makes an unplugged adapter read as an idle line. `DRAM_CKE` is held high and
`DRAM_CS_N` low by the controller; the single SDRAM chip is always
selected.

## Acceptance

The SDRAM pin timing budget (the IS42S16320D CAS-two profile with a 1 ns
board allowance) and the report gate are in the [MAS](MAS.md#timing-and-report-gate);
they are datasheet and board assumptions, not measured board delays.

Evidence stages are distinct: Verilator behavior of the board top
([DV](DV.md)), Quartus compile with fit and 25 MHz timing closure at all
corners ([MAS](MAS.md#timing-and-report-gate)), then, separately authorized,
programming and observed behavior. Quartus success does not replace the
Verilator behavior, and neither establishes physical operation.

- [Microarchitecture](MAS.md)
- [Verification](DV.md)
