# nand2doom FPGA hardware architecture

nand2doom has two thin board tops around the same portable
[platform](../platform/HAS.md) `n2d_system` and `n2d_memory_controller`:
the Terasic DE10-Lite and the Terasic DE2-115, the primary physical target.
Both run the system at 25 MHz and share the source closure, address map,
serial protocol and RAM geometry. Only the board files differ.

## DE10-Lite board contract

[`n2d_de10_lite`](../../../../src/nand2doom/rtl/other/n2d_de10_lite.sv) binds the
portable [platform](../platform/HAS.md) to the Terasic DE10-Lite,
device **10M50DAF484C7G**. It contains the RV32IM platform, both 16 KiB caches,
the framebuffer, and the three-master SDRAM controller. No fast-memory,
preload, or fault-injection module belongs to the hardware source closure.

The 50 MHz oscillator feeds a MAX 10 PLL at divide-by-two. The resulting
25 MHz clock drives the system, VGA, and SDRAM controller. SDRAM receives
the inverted system clock, giving command/write data half a cycle to settle
and allowing read capture after CAS-two plus device output delay. Reset from
KEY0 or loss of PLL lock asserts asynchronously through the common reset
synchronizer and releases on a 25 MHz edge. SDRAM then initializes for at
least 200 microseconds; the platform remains reset until initialization
completes. UART loading starts with the CPU halted at PC zero.

LEDR bits are: 0 PLL locked, 1 SDRAM initialized, 2 CPU halted, 3 platform
reset. VGA retains RGB444 and the existing 800x525 raster. Cache geometry,
address map, palette semantics, serial protocol, and unified Set-2 FIFO retain
their subsystem contracts. The framebuffer is double-buffered: at half
horizontal resolution on the DE10-Lite (`FRAMEBUFFER_FULL_WIDTH=0`), within
the embedded memory of one full-width image, and at full width on the
DE2-115 (`FRAMEBUFFER_FULL_WIDTH=1`).

## DE10-Lite electrical interfaces

The top level of
[`src/nand2doom/cfg/n2d_quartus.json`](../../../../src/nand2doom/cfg/n2d_quartus.json) owns every DE10-Lite
pin and the shared source manifest. UART RX/TX use Arduino D0/D1 (AB5/AB6); PS/2
clock/data use GPIO0/1 (V10/W10). These are **3.3 V logic** interfaces;
a 5 V keyboard requires suitable level conversion. The board has no native
PS/2 connector or USB-to-UART adapter. RX and PS/2 inputs have weak pull-ups.
KEY0 uses the board's Schmitt-trigger standard; other used pins use
3.3-V LVTTL. SDRAM and VGA outputs use 8 mA drive; UART TX and LEDs use
4 mA. This bounds drive for the single SDRAM load and VGA resistor DAC while
avoiding excessive drive on status/serial pins. Unused pins are inputs.

Pin/device facts follow the Terasic DE10-Lite User Manual, tables 3-2, 3-3,
3-5, 3-7, 3-8, 3-10, and 3-12
([manufacturer manual hosted by TI](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/73/DE10_2D00_Lite_5F00_User_5F00_Manual.pdf)).
The owner-authored Linux baseline and nand2mario board references were inspected read-only for
cross-checking. No product RTL or build-tool code is imported from them.

## DE2-115 board contract

[`n2d_de2_115`](../../../../src/nand2doom/rtl/other/n2d_de2_115.sv) binds the
same platform to the Terasic DE2-115, device **EP4CE115F29C7** (Cyclone IV E).
Its composition, reset order, SDRAM initialization hold, LED status meanings
and SDRAM clocking equal the DE10-Lite top. Only what the board forces differs:

| Area | DE10-Lite | DE2-115 |
| --- | --- | --- |
| Clock | `MAX10_CLK1_50` into a MAX 10 `altpll`, divide by two | `CLOCK_50` into a Cyclone IV E `altpll`, divide by two |
| Reset | KEY0 (`RESET_N`), Schmitt trigger | `KEY[0]`, 2.5 V bank (the board debounces it) |
| SDRAM | One IS42S16320D, 16-bit | Low chip of the two-chip 32-bit bus: `DQ[15:0]`, `DQM[1:0]`; `DQM[3:2]` held high, `DQ[31:16]` unassigned; 64 MiB map unchanged |
| VGA | 4-bit resistor DAC | ADV7123: each 4-bit channel replicated to 8 bits (`{c, c}`); `VGA_CLK` is the inverted system clock; `VGA_BLANK_N` high, `VGA_SYNC_N` low |
| UART | Arduino D0/D1 | JP5 `GPIO[0]` (RX, cable TXD) and `GPIO[1]` (TX, cable RXD), 3.3 V |
| PS/2 | GPIO0/1 through an external connector | On-board PS/2 connector |
| Status | `LEDR[3:0]` | `LEDR[3:0]` with the same meanings; `LEDR[17:4]`, `LEDG` and all eight 7-segment digits off |

The high SDRAM chip shares every command, including initialization and
refresh. Its masked byte lanes never drive the shared data bus. The controller,
its CAS-two capture point and the falling-edge `DRAM_CLK` are the DE10-Lite
ones. The ADV7123 latches RGB on the rising `VGA_CLK` edge, half a pixel after
the system edge that launches it. HS/VS bypass the DAC. The platform already
drives black outside the active area, so `VGA_BLANK_N` is not needed for
blanking.

Keyboard input is the on-board PS/2 connector and the host
[JTAG keyboard](../io/HAS.md#jtag-keyboard) over the board's USB-Blaster, both
through the unified Set-2 input FIFO. The Virtual JTAG primitive lives inside
`n2d_system` and is selected by the Quartus source list, so neither board top
changes for it.

## DE2-115 electrical interfaces

The `boards.de2_115` entry of
[`n2d_quartus.json`](../../../../src/nand2doom/cfg/n2d_quartus.json) owns every
DE2-115 pin, its per-pin I/O standard and the board file swaps. Pin locations
follow the Terasic DE2-115 User Manual pin tables and equal the cross-checked
[nand2linux DE2-115 assignments](../../nand2linux/fpga/DE2-115.md#pins). A
unit test compares every shared pin and standard against that QSF.

| Signal | Pin | Standard |
| --- | --- | --- |
| `CLOCK_50` | Y2 | 3.3-V LVTTL |
| `KEY[0]` (reset) | M23 | 2.5 V |
| `UART_RX` (JP5 pin 1, `GPIO[0]`) | AB22 | 3.3-V LVTTL, weak pull-up |
| `UART_TX` (JP5 pin 2, `GPIO[1]`) | AC15 | 3.3-V LVTTL |
| `PS2_CLK`, `PS2_DAT` | G6, H5 | 3.3-V LVTTL, weak pull-ups |
| `DRAM_CLK` | AE5 | 3.3-V LVTTL |
| `VGA_CLK`, `VGA_BLANK_N`, `VGA_SYNC_N` | A12, F11, C10 | 3.3-V LVTTL |
| `VGA_HS`, `VGA_VS` | G13, C13 | 3.3-V LVTTL |
| `LEDR`, `LEDG`, `HEX0`-`HEX2`, `HEX3[1:0]` | manual tables | 2.5 V |
| `HEX3[6:2]`, `HEX4`-`HEX7` | manual tables | 3.3-V LVTTL |

The JP5 I/O voltage jumper must select 3.3 V; GND is JP5 pin 12. The host
serial link is a 3.3 V TTL-232R cable at 3 Mbaud, 8-N-1, the FT232R maximum
and the nand2doom [load rate](../io/MAS.md#link-rate); the DE10-Lite stays at
1 Mbaud. Host tools take the cable's port explicitly and `--baud de2_115`
([UART tools](../../../tools/n2d-uart/SPEC.md)). SDRAM and VGA outputs use
8 mA drive; UART TX, LEDs and 7-segment digits use 4 mA. Unused pins are
inputs.

## DE2-115 bring-up

The [play command](../../../tools/n2d-play/SPEC.md) automates the bring-up
sequence; each step is also available on its own:

1. `jtagconfig` lists exactly one cable, `USB-Blaster [1-1]`, whose chain is
   the one device `020F70DD` (EP4CE115). `quartus_stp` names that device
   after its install's part list for the IDCODE, for example
   `@1: EP4CE115 (0x020F70DD)` or `@1: 10CL120(Y|Z)/EP3C120/.. (0x020F70DD)`,
   so the JTAG keyboard tools
   [resolve the name by IDCODE](../../../tools/n2d-jtag-keyboard/SPEC.md#device-resolution)
   rather than assume one.
2. `quartus_pgm -c "USB-Blaster [1-1]" -m jtag -o "p;n2d_de2_115.sof@1"`
   configures the FPGA from the
   [Quartus build](../../../tools/build/SPEC.md#quartus-hardware-build). The
   image must contain the streaming loader and the JTAG keyboard endpoint.
3. `n2d_uart.py --baud de2_115 --port PORT ping` answers the N2D1 identity;
   `halt` must follow before any load.
4. `n2d_uart.py --baud de2_115 --port PORT load MANIFEST --stream --resume`
   streams the image, checks every segment's stored SDRAM digest, sets the PC
   to the entry and resumes. The play command skips segments whose stored
   digest already matches, so a reload sends only the program segment.
5. Input reaches Doom as ten-bit Set-2 events: Right is make `0x274`, break
   `0x374`. The [local controls](../../../tools/n2d-control/SPEC.md) send them
   from held host keys over UART `CMD_INPUT` or the JTAG keyboard.

Programming resets the design and SDRAM refresh stops while the FPGA
configures, so a programmed board always needs a full load. A stream load
interrupted on the host needs no reprogramming: the device drops a partial
frame after 40 ms and closes the session after 2 s idle; the play command also
ends the session itself on Ctrl-C. The CPU stays halted until a complete load
resumes it. A killed legacy bulk transfer can latch the bulk framer's quarantine until a
hardware reset (`KEY[0]` or reprogramming), which is why loading uses the stream
session.

## Embedded-memory budget

Both boards hold the same I-cache, staging and loader arrays. The M9K block
is identical on MAX 10 and Cyclone IV E. The framebuffer differs by geometry:
the DE10-Lite's two half-width banks are four CPU and four scan lane copies
(128 M9Ks), the DE2-115's two full-width banks eight of each (256 M9Ks)
([packing](MAS.md#memory-implementation)). The
[D-cache geometry](../memory/HAS.md#cache-and-line-contracts) differs too:
two ways (18 M9Ks) on the DE10-Lite, four ways (36 M9Ks) on the DE2-115:

| Board | Device | M9K blocks | Embedded bits | Required | Fitted | Fitted use | Remaining |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DE10-Lite | 10M50DAF484C7G | 182 | 1,638 Kbit | 170 | 169 | 92.9% | 13 |
| DE2-115 | EP4CE115F29C7 | 432 | 3,888 Kbit | 316 | 315 | 72.9% | 117 |

The fitted RAM requirements are written once for the DE10-Lite; the DE2-115
board entry overrides them with its eight-plus-eight framebuffer arrays and
four D-cache data and tag arrays. The fitted count adds the one block Quartus
infers for the core's branch-target-buffer tags
([fitted results](MAS.md#fitted-results)). The fitted columns predate the
two palette M9Ks included in the required counts, so a refit is expected to
use 171 and 317 blocks.

## Acceptance

For each board, the
[Quartus command](../../../tools/build/SPEC.md#quartus-hardware-build)
(`--board de10_lite` or `--board de2_115`) must complete analysis/synthesis, fitting, timing, and assembly. All generated
projects, inputs, databases, reports, and images stay under `workdir/`.
Acceptance requires M9K mapping of cache data/tags, framebuffer and the 4096-byte
bulk UART staging buffer, resource
fit, nonnegative setup/hold/recovery/removal timing, and no unexplained
unconstrained clocks or I/O. Warning ownership belongs to the [MAS](MAS.md).

Verilator requires no vendor libraries. The portable clock model checks board
wiring/reset/division; fitted PLL and timing reports establish hardware clock
evidence. Simulation and compilation do not claim physical operation.
Programming requires separate authorization.

The [bulk UART](../io/MAS.md#bulk-wire-extension) and the
[stream session](../io/MAS.md#streaming-load-session) use each board's pins and
link rate (DE10-Lite 1 Mbaud, DE2-115 3 Mbaud), require no driver latency change and uses no external staging memory.
Every RTL change requires a new fitted source closure and SOF; an older retained
image is not bulk support evidence. Compile workers are capped at two.

- [Microarchitecture](MAS.md)
- [Verification](DV.md)
