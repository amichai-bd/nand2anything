# nand2mario board architecture

[`n2m_de10_lite`](../../../../src/nand2mario/fpga/n2m_de10_lite.sv) binds
[`n2m_system`](../system/HAS.md#composition-n2m_system) to the DE10-Lite
(**10M50DAF484C7G**, MAX 10) at 25 MHz, adding clock, reset, joypad
inputs, VGA pins and status only; the [DE2-115 profile](#de2-115-profile)
keeps the same contract. Verilator behavior ([DV](DV.md)), Quartus timing
([report gate](#timing-and-report-gate)) and authorized physical runs are
separate evidence.

## Configuration

One configuration: `CART_SDRAM` 1 on the 64 MiB SDRAM with the
[UART loader](../uart/HAS.md) on Arduino D0/D1. The on-chip backing is never
instantiated: nothing on the board writes it, and a never-written 64 KiB
array grew Quartus past 3.8 GiB within a minute.

## Clock and reset

`MAX10_CLK1_50` feeds one divide-by-two PLL for every block. `DRAM_CLK` is
the controller's inverted clock ([storage clock relation](../storage/HAS.md#device-and-board-assumptions),
the phase nand2doom qualified on this part); pin L14 is not a PLL output, so
it leaves through fabric.

KEY0 (active low) or PLL unlock asserts the system reset asynchronously;
[`n2a_reset_sync`](../../common/clock_reset/HAS.md) releases it on a 25 MHz
edge (also resetting JTAG endpoint, decoder and debouncer). The core waits
for SDRAM init (5036 clocks) and the loader hold. KEY0 restarts SDRAM
power-up without refresh, so reload the cartridge after KEY0 or programming.

### Clock backends

`n2m_de10_lite_clock` has two files chosen only by source list (no
synthesis conditionals): `n2m_de10_lite_clock_intel.sv` instantiates
`altpll` `u_pll` (20,000 ps reference, multiply 1, divide 2, 50 % duty, zero
phase, no dynamic phase or scan); `n2m_de10_lite_clock_portable.sv` divides
by two and locks three reference edges after reset. Each board top owns its
PLL pair ([reuse rule](../../../../AGENTS.md#canonical-layout-and-reuse)).

## Joypad input

`buttons_i` is the OR of two active-high sources in
[joypad order](../joypad/HAS.md#button-input).

**Host JTAG keyboard (primary).** The common
[Virtual JTAG keyboard endpoint](../../common/jtag/HAS.md) receives raw
Set-2 bytes over the USB-Blaster; the top always accepts them.
[`n2m_scancode_buttons`](../../../../src/nand2mario/fpga/n2m_scancode_buttons.sv)
folds `E0` (extended) and `F0` (release) into the next code and sets (make)
or clears (break) the button:

| Button | Right | Left | Up | Down | A | B | Select | Start |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Key | Right arrow | Left arrow | Up arrow | Down arrow | X | Z | Space | Enter |
| Set-2 make | `E0 74` | `E0 6B` | `E0 75` | `E0 72` | `22` | `1A` | `29` | `5A` |

Other codes are ignored; reset releases all. A valid `E0`/`F0` sets its
prefix flag; any other byte completes, clears both and matches one case
table per `extended` value (asserted: known byte, prefixes clear after).
Host side: the [n2m board tool](../../../tools/n2m-board/SPEC.md) on the
[JTAG transport](../../../tools/jtag/SPEC.md).

**Board fallback.** `SW[7:0]` are held levels (SW0 Right ... SW7 Start) and
KEY1 is Start. [`n2m_board_inputs`](../../../../src/nand2mario/fpga/n2m_board_inputs.sv)
(`WIDTH` 9) passes each through `n2a_cdc_bit_sync`, samples every
`SAMPLE_CYCLES` (25,000 = 1 ms) and updates a level only when two
consecutive samples agree, so bounce under one period never reaches the
joypad and a press appears 1-2 ms after settling. Reset clears counter,
sample and levels.

## VGA and status

The display's 4:4:4 RGB and active-low syncs drive the resistor DAC pins
directly (640x480, [display](../display/HAS.md)).

| LEDR | Meaning |
| --- | --- |
| 0 | PLL locked |
| 1 | Core in reset (board reset, SDRAM not initialized, or loader hold) |
| 2, 3, 4, 5 | CPU halted, stopped, locked, fault |
| 6 | Display valid |
| 7 | Heartbeat: bit `HEARTBEAT_BIT` (24) of a counter from reset, toggling every 0.67 s |
| 8 | Any joypad button pressed |
| 9 | Serial byte in the last 168 ms (23-bit one-shot, 2^22 clocks) |

`HEX3..HEX0` show the last retirement's `pc_after` (MSD on HEX3), `HEX5..HEX4`
the last serial byte; both, and the serial one-shot, reset with
`core_reset_o` (`0000`, `00` after a load). Digits are active low, decimal
point off.

## Pins and electrical interfaces

[`n2m_quartus.json`](../../../../src/nand2mario/cfg/n2m_quartus.json) owns
every pin, from the DE10-Lite User Manual; clock, KEY0 and VGA equal the
[nand2doom manifest](../../nand2doom/fpga/HAS.md#de10-lite-electrical-interfaces)
(unit-tested).

| Signal | Pins | Standard and drive |
| --- | --- | --- |
| `MAX10_CLK1_50` | P11 | 3.3-V LVTTL |
| `KEY[1:0]` | A7, B8 | 3.3 V Schmitt trigger |
| `SW[7:0]` | C10, C11, D12, C12, A12, B12, A13, A14 | 3.3-V LVTTL |
| `LEDR[9:0]` | A8, A9, A10, B10, D13, C13, E14, D14, A11, B11 | 3.3-V LVTTL, 4 mA |
| `HEX0..HEX5[7:0]` | Manual table 3-8 | 3.3-V LVTTL, 4 mA |
| `VGA_R/G/B[3:0]`, `VGA_HS`, `VGA_VS` | Manual table 3-10 | 3.3-V LVTTL, 8 mA |
| `UART_RXD` (D0), `UART_TXD` (D1) | AB5, AB6 | 3.3-V LVTTL; RX weak pull-up, TX 4 mA |
| `DRAM_*` (address, bank, commands, `LDQM`/`UDQM`, `DQ[15:0]`, `CLK`) | Manual table 3-12 | 3.3-V LVTTL, 8 mA |

Other pins are tri-stated inputs. The loader UART ([8-N-1, 115200](../uart/HAS.md#link))
is **3.3 V logic**: 3.3 V TTL adapter, TXD to D0, RXD to D1, shared ground;
5 V or RS-232 damages the pins; the pull-up idles an unplugged adapter.

## Architecture

All on `clk_25`:

- `u_clock` (`areset` on KEY0); `u_reset` on `!KEY[0] || !locked`.
- `u_jtag` (`n2m_de10_lite_jtag`) and `u_jtag_keyboard` (`n2a_jtag_keyboard`, `inject_ready_i` high); `u_scancode`; `u_inputs` on `{!KEY[1], SW[7:0]}`.
- `u_system`: `CART_SDRAM` 1, `UART_CLKS_PER_BIT` 217, direct preload idle, `buttons_i = jtag_buttons | SW levels | (KEY1 << 7)`.
- Six [`n2m_seven_segment`](../../../../src/nand2mario/fpga/n2m_seven_segment.sv) decoders and status registers (`pc_q`, `serial_q`, `heartbeat_q`, one-shot).

Unused system outputs stay open under a local empty-port waiver. SDRAM pins
bind directly; `DRAM_DQ` is one resolved `tri` driven from `dram_dq_o`
while `dram_dq_oe_o` and sampled into `dram_dq_i`.

**JTAG backends.** `n2m_de10_lite_jtag` presents the Virtual JTAG scan
ports. The Intel file wraps `n2a_jtag_virtual` (`sld_virtual_jtag`,
instance 0, two-bit IR); the portable file drives bench-owned variables
(`tck_q`, `tdi_q`, `capture_q`, `shift_q`, `update_q`, `update_ir_q`,
`ir_q`, idle zero) under an `UNDRIVEN` waiver. The endpoint's reset
synchronizers carry `SYNCASYNCNET` in
[`n2m_de10_lite_lint.v`](../../../../src/nand2mario/dv/fpga/n2m_de10_lite_lint.v).

**Memory.** None added; the Quartus list selects Intel `n2a_sdp_ram` for the
frame banks, the [substrate](../memory/HAS.md#substrate-storage-and-ports)
stores are inferred.

## Timing and report gate

[`n2m_de10_lite.sdc`](../../../../src/nand2mario/fpga/n2m_de10_lite.sdc):

- 20 ns reference, derived PLL clock and uncertainty.
- JTAG: replaces the hub's TCK group with `jtag_tck` (100 ns) on `altera_reserved_tck`, times mailbox buses (80/100 ns max, 0 min), cuts only first synchronizer stages, bounds `altera_reserved_tdi/tms/tdo`; every named collection must exist.
- KEY, SW, `UART_RXD`: false path from the port; synchronizer stage-to-stage paths stay timed.
- VGA, LEDs, digits, `UART_TXD`: 10 ns output budget, zero external hold.
- SDRAM: exactly one system clock, target and `DRAM_CLK` port; `sdram_clock` is the PLL clock inverted at `DRAM_CLK`. IS42S16320D CL2 budget (tAC 6, tOH 2.5, tIS 1.8, tIH 0.8 ns) plus 1 ns board allowance: `DRAM_DQ` input delay max 7.0 / min 1.5 ns; outputs max 2.8 / min -1.8 ns; read capture into `state.read_data` and writes are 20 ns relationships. Datasheet assumptions, not measured delays.

The [Quartus tool](../../../tools/n2m-board/SPEC.md#quartus-build) gate
requires:

| Check | Requirement |
| --- | --- |
| Resources | Within the device; exactly one PLL; every M9K matched by `ram_requirements`. |
| System clock | Nonnegative setup, hold, recovery, removal and minimum pulse width at Slow 1200 mV 85 C, Slow 1200 mV 0 C, Fast 1200 mV 0 C; zero TNS; restricted Fmax at least 25 MHz at every corner. |
| `jtag_tck`, reference | Setup/hold/pulse width; reference pulse width. |
| `sdram_clock` | Setup and hold at every corner; twelve nonempty path reports (read from `DRAM_DQ` into `state.read_data`, write to a `DRAM_*` data or command pin; setup, hold; three corners), zero violations, consistent nonnegative margins, expected endpoints and launch/latch clocks; worst per direction and check recorded. |
| Clocks table | Exactly the reference, the divide-two PLL clock, `jtag_tck` and `sdram_clock` (inverted, rise 20 ns, fall 40 ns, master and source the PLL clock, sole target `DRAM_CLK`). |
| Constraints | No ignored constraint; zero unconstrained clocks, ports and port paths; `check_timing` only the vendor `pll_lock_sync` no-clock entry, the absent virtual clock and the `DRAM_CLK` output-with-clock entry. |
| Warnings | Connectivity warnings only for the 21 unused `sld_virtual_jtag` outputs; every other warning matched by a reviewed pattern. |

### Timing risk

The worst setup path is PPU `dot_q`/`fine_q` through `n2m_ppu_mix` to the
shade register; its Slow 85 C margin stays below 1 ns and moves with
placement (0.213, 0.883, now 0.335 ns), tracked in
[#332](https://github.com/amichai-bd/nand2anything/issues/332).

### Reviewed diagnostics

Each `reviewed_warnings` pattern matches only the named object and file;
any other warning fails.

| Diagnostic | Required interpretation |
| --- | --- |
| 10036, `unused_dma_active` in `n2m_system.sv` | DMA level is test observation; removed. |
| 10036, `fetch_busy` in `n2m_ppu_background.sv`, `scan_busy` in `n2m_ppu_objects.sv` | Assertion-only state; removed. |
| 13024/13410 | Only `HEX0..HEX5[7]` high (decimal points off); `DRAM_ADDR[12:11]`, `DRAM_BA[1:0]` low (cartridge below 2 MiB + 32 KiB: bank 0, rows below 2048); `LEDR[5]` low (every response has `fault` low). |
| 12241 | Only the validated unused-output set of `n2m_de10_lite_jtag:u_jtag\|n2a_jtag_virtual:u_virtual\|sld_virtual_jtag:u_vjtag`. |
| 15064 | Only PLL `clk[0]` to `DRAM_CLK` through fabric (L14 not a PLL output); `sdram_clock` covers the route. |
| 169177, 28 pins | MAX 10 AN 447 advisory for 3.3 V LVTTL inputs and bidirectionals (`DRAM_DQ[15:0]`, `SW[7:0]`, `MAX10_CLK1_50`, `UART_RXD`, `KEY[1:0]`). |
| 292013 | Lite lacks optional LogicLock; none assigned. |

## Fitted results

Fresh fit of the committed tree at source
`2c669dced5cc4608d16805782690d74a4abab70a`: Quartus Prime Lite 25.1std.0
Build 1129, 10M50DAF484C7G, fitter seed 1, 25 MHz. The report gate passed;
all 124 fitted pins match the manifest locations and standards. The compile
emitted 19 warnings, every one matching the
[reviewed diagnostics](#reviewed-diagnostics), and the audit emitted none;
0 critical warnings, 0 ignored constraints and 0 unconstrained clocks or ports.

| Resource | Used | Available | First SDRAM fit |
| --- | ---: | ---: | ---: |
| Logic elements | 10,022 (20%) | 49,760 | 8,361 |
| Registers | 4,651 | 51,509 | 4,172 |
| M9K | 51 (28%) | 182 | 51 |
| Memory bits | 398,336 | 1,677,312 | 398,336 |
| 9-bit multipliers | 0 | 288 | 0 |
| PLL | 1 | 4 | 1 |

| Corner | System setup | System hold | `jtag_tck` setup / hold | `sdram_clock` setup / hold | Restricted Fmax |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow 1200 mV 85 C | 0.335 ns | 0.346 ns | 27.953 / 0.321 ns | 10.289 / 19.689 ns | 25.21 MHz |
| Slow 1200 mV 0 C | 3.536 ns | 0.300 ns | 28.753 / 0.289 ns | 10.682 / 19.503 ns | 27.42 MHz |
| Fast 1200 mV 0 C | 9.450 ns | 0.155 ns | 33.794 / 0.139 ns | 13.079 / 18.782 ns | 62.56 MHz |

The first SDRAM fit had 0.213 ns system setup at Slow 85 C and restricted
Fmax 25.13, 27.22 and 62.5 MHz. Every recovery, removal and pulse-width
check is nonnegative, worst removal 0.563 ns (`jtag_tck`, Fast 0 C), and TNS
is zero at every corner. Worst SDRAM margins: read setup 6.299 ns and write
setup 10.289 ns (Slow 85 C), read hold 23.589 ns and write hold 18.782 ns
(Fast 0 C). The worst setup path is `u_timing|dot_q[2]` to
`u_mix|pixel_shade_o[0]`: 39.684 ns data delay against 40 ns with 0.026 ns
clock skew. These are static timing results, not board operation.

## DE2-115 profile

[`n2m_de2_115`](../../../../src/nand2mario/fpga/n2m_de2_115.sv) targets the
DE2-115 (Cyclone IV E `EP4CE115F29C7`) at 25 MHz with the same system,
JTAG pair, decoder, inputs and status; the
[profile](../../../../src/nand2mario/cfg/n2m_de2_115_quartus.json) owns
sources, pins and report requirements.

**Electrical.** All 135 used pins are checked against the Terasic
[2013 user manual](https://www.terasic.com.tw/wiki/images/f/ff/DE2_115_User_manual_2013.pdf)
(tables 4-1 to 4-4, 4-12, VGA, SDRAM); shared pins match the
[nand2linux QSF](../../../../src/nand2linux/fpga/n2l_de2_115.qsf) and
[nand2doom profile](../../../../src/nand2doom/cfg/n2d_quartus.json).

- `CLOCK_50` Y2 feeds a divide-two PLL.
- UART 115200 8-N-1: RX JP5 pin 1 (`GPIO[0]`, AB22), TX JP5 pin 2 (`GPIO[1]`, AC15), ground JP5 pin 12. **JP6 must select 3.3 V**; 3.3 V TTL adapter.
- **JP7 must select 2.5 V** for KEY, SW, LEDR, HEX0-2 and HEX3[1:0]; HEX3[6:2], HEX4-5 are 3.3-V LVTTL. Digits have no decimal point.
- Unused pins, including SDRAM DQ16-31, are tri-stated inputs; upper byte masks stay high.
- JTAG IDCODE `020F70DD` identifies the family (Quartus may say `10CL120(Y|Z)/EP3C120/..`, see [device resolution](../../../tools/n2d-jtag-keyboard/SPEC.md#device-resolution)); it does not prove package, board or jumpers ([#356](https://github.com/amichai-bd/nand2anything/issues/356)).

**SDRAM.** Two x16 parts share command, address, bank and clock; the
controller uses DQ15:0 and DQM1:0 with DQM3:2 held `11` (second part masked,
still initialized and refreshed). The [storage contract](../storage/HAS.md)
is unchanged (64 MiB usable of 128 MiB), with the same budget in
[`n2m_de2_115.sdc`](../../../../src/nand2mario/fpga/n2m_de2_115.sdc); the
two-load command bus needs fit and physical qualification.

**ADV7123 and memory family.** RGB expands to `{nibble,nibble}`
(FF/AA/55/00); `VGA_BLANK_N` 1, `VGA_SYNC_N` 0; the display itself blanks. `VGA_CLK` is the inverted clock
(mid-pixel latch, syncs lead DAC output by half a pixel, as the
[n2l DAC contract](../../nand2linux/fpga/DE2-115.md#vga)) with generated
`vga_dac_clock`; RGB, syncs and DAC controls have output delay max 0.7 /
min -2.0 ns (ADV7123 setup 0.2, hold 1.5, skew 0.5). The frame RAMs get
`INTEL_DEVICE_FAMILY="Cyclone IV E"` by QSF instance assignment.

**Gates.** A fresh fit must pass the [report gate](#timing-and-report-gate)
plus an inverted 40 ns `vga_dac_clock` with nonnegative DAC setup/hold at
every corner (both forwarded clocks are expected `check_timing` entries);
the [SOF identity package](../../../tools/n2m-board/SPEC.md#board-selection-and-image-identity)
is validated before programming. `reviewed_warnings` keep 10036, 13024,
12241 and 292013 from the DE10 table and replace the board ones:

| Diagnostic | Required interpretation |
| --- | --- |
| 13410, GND | `LEDR[5]`; `DRAM_ADDR[12:11]`, `DRAM_BA[1:0]`; `VGA_SYNC_N`. |
| 13410, VCC | `VGA_BLANK_N`; `DRAM_DQM[3:2]`. No `HEX[7]` (no decimal-point port). |
| 15064 | Only PLL `clk[0]` to `VGA_CLK` through fabric, covered by `vga_dac_clock`. Not reported for `DRAM_CLK` here; one would need review. |
| 169177, 18 pins | Cyclone IV E AN 447 for `DRAM_DQ[15:0]`, `CLOCK_50`, `UART_RXD` (KEY and SW are 2.5 V). |

### Menu library profile

`--board de2_115 --library` (`n2m_quartus.py`, `n2m_board.py compile`)
enables the [menu/library](../sw/HAS.md) via the
[library profile](../../../../src/nand2mario/cfg/n2m_library_quartus_profile.json):
only `CART_LIBRARY=1` (default 0), the active-store RAM requirement (65536 x
8 simple dual port, one 64-M9K instance) and reviewed library diagnostics,
inheriting every other contract; project `n2m_de2_115_library`. No gate is
relaxed; the programmer requires `--library` and exact profile equality.

It alone permits 14320 for `u_system|g_library.u_library|u_active|u_ram`
`ram_block1a0`-`ram_block1a7` (the unused 8 KiB save-RAM: the library
presents RAM size zero and never loads active RAM), with 14284/14285
summaries only with all eight exact details; any other memory diagnostic
fails. Physical menu operation needs its own authorized run.

## Files

| Path | Role |
| --- | --- |
| [`fpga/`](../../../../src/nand2mario/fpga/) | Board tops, clock and JTAG backends, decoder, inputs, digits, SDC |
| [`cfg/n2m_quartus.json`](../../../../src/nand2mario/cfg/n2m_quartus.json), [`n2m_de2_115_quartus.json`](../../../../src/nand2mario/cfg/n2m_de2_115_quartus.json) | Manifests |
| [`dv/fpga/`](../../../../src/nand2mario/dv/fpga/) | Fixtures, lint waivers, board smoke ([DV](DV.md)) |
