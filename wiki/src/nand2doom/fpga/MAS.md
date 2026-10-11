# nand2doom FPGA microarchitecture

The DE10-Lite sections below define the shared composition, memory
implementation and report gate. The DE2-115 sections give only its deltas.

## Composition

`n2d_de10_lite_clock` is one module contract with two source-list-selected
backend files, never compiled together: `n2d_de10_lite_clock_intel.sv`
(Quartus list only) instantiates `altpll` `u_pll` with a 20,000 ps reference
period, multiply 1, divide 2, 50 percent duty cycle, and zero phase; dynamic
phase/scan controls are explicitly unused because tying those optional ports
low would unnecessarily instantiate vendor phase-control logic.
`n2d_de10_lite_clock_portable.sv` (Verilator targets) divides the reference by
two and reports lock three reference edges after reset release without a
vendor model. Neither file carries a synthesis conditional; the project tool
tests reject a list with both or neither backend.
`n2a_reset_sync` synchronizes release after KEY0 release and PLL lock.
`n2d_memory_controller` gets that reset; `n2d_system` additionally remains reset
until initialization completes. Memory ports retain instruction/data/debug
owner order. The instruction write payload is unused because that port is
read-only. Architectural observation outputs intentionally have no board pins;
the local Verilator empty-port waiver covers only those connections.

The board top `n2d_de10_lite` binds the SDRAM pins itself with continuous
assignments: command, address, bank and DQM pins come straight from the
controller, `DRAM_CLK` is the inverted 25 MHz system clock (commands and write
data get half a cycle to settle), and `DRAM_DQ` is the single resolved `tri`
bus, driven from the controller's data only while its output enable is high
and sampled back into the controller otherwise. There is no pin adapter
module. Controller states and address mapping retain the
[memory contract](../memory/MAS.md#sdram-controller).

## DE2-115 composition

`n2d_de2_115_clock` follows the same two-backend contract:
`n2d_de2_115_clock_intel.sv` (Quartus list only) instantiates the same
`altpll` `u_pll` ratio for `intended_device_family` Cyclone IV E, and
`n2d_de2_115_clock_portable.sv` (Verilator targets) is the same behavioral
divider. The board top `n2d_de2_115` repeats the DE10-Lite composition:
`n2a_reset_sync` from `KEY[0]` and lock, `n2d_system` held in reset until
SDRAM initialization completes, and `n2d_memory_controller` on the same three
owner ports. It differs only in pin binding:

- `DRAM_DQM` is `{2'b11, dqm}`: the controller's two masks drive the low chip
  and the high chip stays masked;
- `VGA_R/G/B` are `{c, c}` of the platform's 4-bit channels, `VGA_CLK` is the
  inverted 25 MHz clock (the same 180-degree relationship as `DRAM_CLK`),
  `VGA_BLANK_N` is 1 and `VGA_SYNC_N` is 0;
- `LEDR[3:0]` are the DE10-Lite status bits; `LEDR[17:4]` and `LEDG` are 0
  and the active-low `HEX0`-`HEX7` are all 1.

`DRAM_DQ` is the top's single resolved bus, as on the DE10-Lite. The Quartus
tool resolves this board from the shared manifest by swapping
`n2d_de10_lite_clock_intel.sv` and `n2d_de10_lite.sv` for their DE2-115 files.

## Memory implementation

Each I-cache way is one synchronous-read 512x141 RAM holding the packed
tag and line; each D-cache way has a 512x128 data RAM and the D-cache keeps
one 512-word metadata RAM (tags, valid, dirty, PLRU; 31 bits two-way, 63 bits
four-way) because its maintenance walk reads a different set than it writes. Request
capture precedes a RAM-read state and lookup. Full-line store merging occurs
outside the D-cache RAM write port. Maintenance prefetches the next set while
retiring way one, preserving one clean entry per scan cycle.

Valid/dirty/replacement bits remain resettable registers. The common RV32
register file uses registers for its two asynchronous reads and architectural
reset. Small debug transaction queues and the reset-black palette also use
registers. No capacity or interface is reduced to obtain fit.

Each cache metadata bank has one decoded write address and enable per cycle;
hit, refill, writeback and maintenance events select that port before the
array. This preserves reset and maintenance semantics while avoiding multiple
independent indexed write networks. The core uses the
[shared iterative RV32 divider](../core/MAS.md#rv32im-product-core) for DIV/REM.

The DE10-Lite framebuffer uses the half-width geometry: two banks of two
16,384x8 byte lanes indexed by framebuffer word, holding word bytes 0 and 2.
Each lane has two synchronized physical copies, one for software read-first
access and one for scanout: a single-port `n2a_sync_ram` and a
simple-dual-port `n2a_sdp_ram` from the
[common memory contracts](../../common/memory/SHARED_CONTRACTS.md), each
realized by the explicit Intel `altsyncram` backend in the Quartus source list
and by the portable backend under Verilator. Both copies receive identical
writes. The four lanes are `g_framebuffer[0..3]` (bank 0 lanes 0 and 1, then
bank 1), so the arrays, their geometry and the RAM accounting below match a
single full-width framebuffer. Every software request accesses each lane of
its bank once; a registered bank and range bit preserve read-first accesses,
partial writes, reserved-tail zeros, and one-cycle responses. Scanout reads
the front bank's lanes at the raster word, selects the registered lane, and
retains the two-cycle VGA pipeline without external-memory traffic.

Fitter RAM accounting must include all 16 physical arrays: two combined
512x141 I-cache data/tag banks (eight M9Ks each), two 512x128 D-cache data
banks (eight each), two 512x13 D-cache tag banks (one each), and all eight
16,384x8 framebuffer CPU/scan lane copies (16 each), the bulk UART's 4096x8
synchronous single-port staging array (four M9Ks) and the stream loader's
512x32 simple-dual-port payload array (two M9Ks). The two palette arrays,
512x8 `u_palette_low` and 512x4 `u_palette_high` true-dual-port
`n2a_tdp_ram` instances ([video MAS](../video/MAS.md)), take one M9K each.
Required allocation is 170/182 M9Ks, leaving 12.
The DE2-115 uses the full-width framebuffer geometry: two banks of four lanes
are `g_framebuffer[0..7]` (bank 0 lanes 0 to 3, then bank 1), sixteen
16,384x8 CPU/scan lane copies of 16 M9Ks each, and its four-way D-cache has
four data and four tag arrays (36 M9Ks). Its 30 arrays need 316 of its
432 M9Ks, leaving 116; its board entry in `n2d_quartus.json` overrides the RAM
requirements with these counts. On both boards the core's 1024x36 fetch BTB
table is four more simple-dual-port M9Ks, a named requirement
([BTB storage](#btb-storage)): 174 of 182 M9Ks (8 left) on the DE10-Lite and
320 of 432 on the DE2-115. The [fitted images](#fitted-results) predate
it: they used 169 and 315 blocks, one of them a Quartus copy of the former
16x14 BTB tag array, before the palette moved to the two palette arrays,
which add two blocks on each board.
`ram_requirements` gates the single-port and simple-dual-port arrays by name,
mode and geometry; the palette arrays are covered by the whole-table M9K
accounting, not by a named requirement.
The RAM report `Type` column is not gated (`AUTO` for inferred arrays, `M9K`
for the explicit backends); the positive fitted M9K allocation establishes
the implementation. Rows are matched by the explicit instance paths named in
`ram_requirements` (`<consumer>|n2a_sync_ram:<instance>|altsyncram:u_ram`, or
`<consumer>|n2a_sdp_ram:<instance>|n2a_sdp_ram_enabled:u_enabled|altsyncram:u_ram`
for the simple-dual-port backend's selection level) and each requirement states `single_port`
explicitly. Logical
capacity and byte-write/read-first semantics remain unchanged.

### BTB storage

The [fetch BTB](../core/MAS.md#fetch-branch-target-buffer) is one
`n2a_sdp_ram` of 1024 36-bit entries (`u_if|n2a_sdp_ram:g_btb.u_table`),
fitted as four simple-dual-port M9Ks (1024x36, 36,864 bits) with old-data
read-during-write. The [#364 capacity study](../performance-btb-capacity-364.md)
records its fits against the former 256-entry table (one M9K). Its
registered read address is the next fetch PC. Valid bits live in the RAM and
a reset sweep clears them, so no per-entry flops remain. It replaced a
16-entry register BTB whose tag array Quartus Auto RAM Replacement also
copied into an M9K (warning 276020, no longer reviewed). Quartus Std 25.1
silently ignores `ramstyle "logic"` for such a copy; `AUTO_RAM_RECOGNITION
OFF` on the module removes it.

Fitted at 25 MHz, at the original 256 entries, on base `ff6a5f2` and on the fetch-BTB source (Quartus Prime
25.1std.0, fitter seed 1, full hardware gate passed on both):

| Fit | DE10-Lite base | DE10-Lite fetch BTB | DE2-115 base | DE2-115 fetch BTB |
| --- | ---: | ---: | ---: | ---: |
| Logic elements | 25,796 | 25,354 | 27,958 | 27,496 |
| Registers | 11,712 | 11,089 | 12,379 | 11,756 |
| LABs | 1,979 / 3,110 | 1,894 / 3,110 | 2,114 / 7,155 | 2,013 / 7,155 |
| M9Ks | 171 / 182 | 171 / 182 | 317 / 432 | 317 / 432 |
| Worst system-clock setup slack | 4.728 ns | 4.432 ns | 6.341 ns | 6.759 ns |
| Worst system-clock hold slack | 0.150 ns | 0.044 ns | 0.125 ns | 0.130 ns |

The worst setup paths are the SDRAM `DRAM_DQ` read captures on both boards,
not BTB paths. Hold slack is the fitter-closed minimum (Fast 0 C corner).
The table moves the buffer from about 600 registers into the block that the
tag copy used, so the DE10-Lite keeps its M9K count and frees 85 LABs.

## Timing assumptions

[`de10_lite.sdc`](../../../../src/nand2doom/fpga/de10_lite.sdc) declares the
50 MHz input, derives PLL clocks/uncertainty, and declares the inverted SDRAM
clock at the output pin. The
[ISSI IS42S16320D data sheet](https://www.issi.com/WW/pdf/42-45R-S_86400D-16320D-32160D.pdf)
CAS-two profile uses tAC 6 ns,
tOH 2.5 ns, tIS 1.8 ns, tIH 0.8 ns, with a 1 ns board allowance. DQ input
delays are max 7/min 1.5 ns; command/data output delays are max 2.8/min -1.8 ns.
These are external device/board assumptions, not measured board delays.
The 1 ns allowance includes board skew and variation on the forwarded clock.
The [memory capture timeline](../memory/MAS.md#sdram-controller) launches
CL2 beat zero after device edge n+1 plus tAC and captures it on the next
controller rising edge; CAS latency does not add a second output-launch delay.
The board fixes `DRAM_CLK` to L14. The Intel
[10M50DA F484 pin table](https://cdrdv2-public.intel.com/748245/10m50da.pdf)
identifies this as bank 6 I/O/DPCLK3, not a dedicated PLL clock output.
Consequently the inverted clock reaches the pin through fabric. A second
PLL output cannot make that fixed pin a dedicated output. Report the worst
SDRAM read/write setup and hold margins from the actual routed design;
static timing under the stated allowance does not measure switching-induced
jitter or establish physical board operation.

After deriving the PLL clocks, resolve its target with `get_clock_info -targets`
and require exactly one clock, one target and one DRAM clock port. Generated
clock creation and all SDRAM delays must bind before fitting. An STA-only
probe diagnoses constraints; acceptance requires fitting with those constraints.

The JTAG keyboard endpoint inside `n2d_system` adds the Virtual JTAG hub
TCK. Both board SDCs carry the same JTAG block: it removes the vendor hub's asynchronous TCK group and its clock,
creates `jtag_tck` (100 ns) on `altera_reserved_tck`, keeps the endpoint's
command and response mailbox buses timed (80 ns and 100 ns maximum, 0 ns
minimum), cuts only the first stages of its request, acknowledge and two reset
synchronizers, and bounds `altera_reserved_tdi/tms/tdo` against TCK. Every
named collection must exist after synthesis; a missing one fails the timing
analysis rather than silently constraining nothing
([io MAS](../io/MAS.md#jtag-keyboard-composition)).

### DE2-115 timing

[`n2d_de2_115.sdc`](../../../../src/nand2doom/fpga/n2d_de2_115.sdc) is the
DE10-Lite constraint set on `CLOCK_50` with one more forwarded clock. Both
`sdram_clock` on `DRAM_CLK` and `vga_dac_clock` on `VGA_CLK` are generated as
the inverted PLL `clk[0]` at their pins. The SDRAM delays are the DE10-Lite
IS42S16320D budget, applied to `DRAM_DQM[*]` in place of LDQM/UDQM. The RGB
outputs are timed against `vga_dac_clock` with the ADV7123 3.3 V input budget:
0.2 ns setup and 1.5 ns hold, each with 0.5 ns of board skew (max 0.7 ns,
min -2.0 ns). HS/VS, the constant DAC controls, LEDs, 7-segment digits and
UART TX take the DE10-Lite 10 ns budget against the system clock. `KEY[0]`,
UART RX and PS/2 are asynchronous inputs, as on the DE10-Lite. These are
datasheet and board assumptions; the fitted design reports the margins.

### Build deadline

The board-selected Quartus launcher deadline is owned by the
[build specification](../../../tools/build/SPEC.md#quartus-hardware-build):
1800 s on DE10-Lite and 5400 s on DE2-115, separately for compile and audit.
Both bounds are positive integer seconds. The longer DE2-115 allowance
accommodates synthesis and fitting under shared-host load; it does not alter
the 25 MHz clock or any fitted-resource, warning, or timing acceptance gate.
The plan exposes the deadline before a costly invocation.

### Fitted results

Both images are built by `quartus.py --board de2_115|de10_lite` with Quartus
Prime 25.1std.0 Build 1129 Lite Edition (native Linux), fitter seed 1, at the
25 MHz system clock. Each passes the full hardware gate: every check is
non-negative at all three corners and every warning is reviewed. The DE2-115
source is `c506a56` and the DE10-Lite source `939c653`; the two have
byte-identical RTL, constraints and settings (only the reviewed-warning list
differs). `n2d_timing.py --board BOARD --mhz 25 --sta-only --build-dir
workdir/quartus/n2d_BOARD` regenerates the timing tables from a fitted
database.

| Resource | DE2-115 (EP4CE115F29C7) | DE10-Lite (10M50DAF484C7G) |
| --- | ---: | ---: |
| Logic elements | 51,349 / 114,480 (45%) | 42,879 / 49,760 (86%) |
| Combinational functions | 47,594 (42%) | 39,568 (80%) |
| Dedicated logic registers | 24,026 (21%) | 20,351 (41%) |
| LABs | 4,022 / 7,155 (56%) | 2,979 / 3,110 (96%) |
| M9K blocks | 315 / 432 (73%) | 169 / 182 (93%) |
| Memory bits | 2,579,680 / 3,981,312 (65%) | 1,386,720 / 1,677,312 (83%) |
| Embedded 9-bit multipliers | 8 / 532 | 8 / 288 |
| PLLs | 1 / 4 | 1 / 4 |
| Pins | 159 / 529 | 63 / 360 |
| SOF sha256 | `a0e92a83...4995` | `ee22eb02...4e09` |

Each M9K count is the required allocation of the
[memory implementation](#memory-implementation) at those sources (314 and 168;
316 and 170 with the palette arrays) plus one block
Quartus inferred for the 16x14 BTB tag array of that source (reviewed warning
276020 then; the [fetch BTB](#btb-storage) replaced it).
The eight multiplier elements are the core's registered 33x33 RV32M product
in four 18x18 embedded multipliers, with its operand registers packed into
them. The full SOF digests are
`a0e92a8365a192a5d119fcd24708bfcdc36c96092b58ae18bfe634e5fa424995` (DE2-115)
and `ee22eb02a4d95a682567e944cf218af66281408b9ac31bd4a808f4b8888c4e09`
(DE10-Lite).

| Board | Corner | System clock Fmax | Setup | Hold | Recovery | Removal |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| DE2-115 | Slow 1200 mV 85 C | 32.10 MHz | 6.265 ns | 0.359 ns | 15.293 ns | 1.187 ns |
| DE2-115 | Slow 1200 mV 0 C | 35.08 MHz | 7.179 ns | 0.336 ns | 15.623 ns | 1.090 ns |
| DE2-115 | Fast 1200 mV 0 C | 62.20 MHz | 9.305 ns | 0.152 ns | 17.553 ns | 0.563 ns |
| DE10-Lite | Slow 1200 mV 85 C | 31.89 MHz | 2.329 ns | 0.264 ns | 12.530 ns | 1.070 ns |
| DE10-Lite | Slow 1200 mV 0 C | 34.08 MHz | 3.250 ns | 0.227 ns | 12.961 ns | 0.992 ns |
| DE10-Lite | Fast 1200 mV 0 C | 64.72 MHz | 7.480 ns | 0.121 ns | 16.292 ns | 0.465 ns |

Setup, hold, recovery and removal are the worst over every clock, including
`jtag_tck`. The worst SDRAM margins over all corners are, on the DE2-115,
read setup 7.065 ns, read hold 22.700 ns, write setup 6.265 ns and write hold
20.564 ns, with VGA DAC setup at least 11.846 ns; on the DE10-Lite, read
setup 2.329 ns, read hold 23.873 ns, write setup 7.862 ns and write hold
19.003 ns. The DE10-Lite read setup is its overall worst path: `DRAM_CLK`
leaves through the L14 fabric route described above.

The overall worst setup paths are SDRAM pin paths with a half-cycle
relationship to the inverted forwarded clock. The current system-clock path
analysis is the [timing baseline](#timing-baseline-and-50-mhz-analysis).

### Timing baseline and 50 MHz analysis

Source `4fc59c7` (nand2doom and common RTL identical to `1ce8014`), Quartus
Prime 25.1std.0 Build 1129 Lite Edition, native WSL Linux, fitter seed 1.
The 25 MHz builds are the `quartus.py --board BOARD` hardware build, which
passes the full gate. DE10-Lite uses 25,615 LEs (51%), 1,919 LABs (62%) and
171 of 182 M9Ks; DE2-115 uses 27,886 LEs (24%), 2,113 LABs (30%) and 317 of
432 M9Ks. The 50 MHz rows are the scratch what-if
(`n2d_timing.py --board BOARD --mhz 50`): the same sources, refitted
against a 20 ns system clock. That is analysis only; the shipped constraints
stay at 25 MHz. Rerunning either step is one command per board
([build specification](../../../tools/build/SPEC.md#timing-analysis)).

Quartus Fmax covers only paths whose source and destination (registers or
ports) are clocked by the same clock. It excludes transfers between different
clocks, including generated clocks, so the SDRAM paths between the system
clock and `sdram_clock` are not in it. Fmax is the same restricted and
unrestricted on every row. Setup slack is the worst per latch clock, I/O
and cross-clock transfers included:

| Board, fit | Corner | System Fmax | System setup | `sdram_clock` setup | `vga_dac_clock` setup | `jtag_tck` setup |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| DE10-Lite, 25 MHz | Slow 85 C | 34.88 MHz | 4.806 ns | 9.831 ns | | 27.449 ns |
| DE10-Lite, 25 MHz | Slow 0 C | 37.60 MHz | 5.447 ns | 10.396 ns | | 28.266 ns |
| DE10-Lite, 25 MHz | Fast 0 C | 63.91 MHz | 8.688 ns | 13.689 ns | | 33.538 ns |
| DE2-115, 25 MHz | Slow 85 C | 34.83 MHz | 5.601 ns | 5.911 ns | 9.587 ns | 26.242 ns |
| DE2-115, 25 MHz | Slow 0 C | 38.04 MHz | 6.267 ns | 6.947 ns | 10.279 ns | 27.330 ns |
| DE2-115, 25 MHz | Fast 0 C | 64.81 MHz | 8.467 ns | 11.041 ns | 14.511 ns | 32.375 ns |
| DE10-Lite, 50 MHz what-if | Slow 85 C | 47.79 MHz | -4.353 ns | 1.528 ns | | 28.850 ns |
| DE10-Lite, 50 MHz what-if | Slow 0 C | 52.02 MHz | -3.737 ns | 1.917 ns | | 29.550 ns |
| DE10-Lite, 50 MHz what-if | Fast 0 C | 68.98 MHz | -0.842 ns | 4.222 ns | | 34.231 ns |
| DE2-115, 50 MHz what-if | Slow 85 C | 47.13 MHz | -2.319 ns | -1.016 ns | 2.320 ns | 27.273 ns |
| DE2-115, 50 MHz what-if | Slow 0 C | 51.45 MHz | -1.855 ns | -0.272 ns | 2.846 ns | 28.258 ns |
| DE2-115, 50 MHz what-if | Fast 0 C | 69.21 MHz | -0.381 ns | 2.737 ns | 5.740 ns | 32.944 ns |

`jtag_tck` is a 100 ns clock (Fmax 21 to 32 MHz). The 25 MHz builds had no
timing pressure, so their 35 MHz same-clock Fmax understates the logic: at 50
MHz the fitter reaches 47 to 48 MHz on the same RTL.

At Slow 85 C every worst system-clock path is one of two long combinational
cones, with 18 to 25 logic levels and 27.7 to 28.7 ns of data delay at 25 MHz.
On the 30 worst paths, 67% to 72% of that is routing. Of the 2,000 worst
endpoints at 25 MHz, all but one start in Q102H or the I-cache request
register. A cone's figures below are its own worst path from the per-feature
report, because a one-path-per-endpoint list hides the slower cone where both
reach the same register:

| Cause | Chain | DE10-Lite, 25 MHz fit | DE2-115, 25 MHz fit | 50 MHz what-if (DE10-Lite / DE2-115) |
| --- | --- | ---: | ---: | ---: |
| A. Q102H operand to fetch request | `slot_Q102H.instruction`, rs1 forwarding, effective-address adder, system MMIO decode (framebuffer, video, keyboard), `data_request_ready`, `advance_Q102H`, late flush, RAS pop/push, IF `request_accept`, to `u_icache` `request_address`, IF `pc`/`outstanding_pc`, PMON `pending`, `minstret`, divider, BTB/RAS arrays, keyboard FIFO and debug engine | 11.334 ns, 25 levels (PMON `pending`); 11.683 ns, 22 levels (I-cache request) | 12.533 ns, 18 levels (I-cache request); 13.098 ns, 20 levels (PMON `pending`) | -0.927 / -1.216 ns |
| B. I-cache hit to fetch request | `u_icache` `request_address` (M9K read), way compare and `selected_hit_way`, bypassed `cpu_response_data`, IF return/branch predecode (`head_return`, `predicted_taken`), queue valid, `request_accept`, back to `request_address`, `pc` and `outstanding_pc` | 11.723 ns, 22 levels | 11.289 ns, 24 levels | -0.066 / 0.449 ns |
| C. SDRAM DQ read capture | `DRAM_DQ` input (7 ns external delay after inverted `DRAM_CLK`) to `u_sdram` `read_data`, a half-cycle relationship | 4.806 ns | 5.601 ns | -4.353 / -2.319 ns |
| D. SDRAM command and data outputs | `u_sdram` `state`/`beat` decode to `DRAM_ADDR`/`DRAM_WE_N`/`DRAM_CAS_N`/`DRAM_DQ`, half cycle to `sdram_clock` | 9.831 ns | 5.911 ns | 1.528 / -1.016 ns |

Under cause A, independent features sit near zero at 50 MHz. D-cache
prefetch-buffer match to the arbiter and the SDRAM command decode had 14.062
and 15.674 ns at 25 MHz, and 0.385 / 0.819 ns at 50 MHz. Q102H to the
framebuffer scan-RAM write enable had 14.365 and 16.560 ns, then 0.626 /
0.788 ns. The palette to `VGA_G` slow output had 0.384 ns on DE10-Lite. The
RV32M product register to the cause-A cone had 0.059 / 0.042 ns. The
multiplier itself (operand to product, 3 levels, 9.2 to 9.4 ns) has 28 ns
of slack at 25 MHz.

The cause-C and cause-D paths do not scale with the same-clock Fmax. Their
arrival is fixed after the inverted launch edge at mid-cycle. Requiring
slack of at least zero gives a period limit of `2 x (half-period - slack)`:

| Board | Same-clock Fmax (25 MHz fit / 50 MHz fit) | DQ capture limit (25 / 50) | SDRAM output limit (25 / 50) | Implied maximum system clock |
| --- | ---: | ---: | ---: | ---: |
| DE10-Lite | 34.9 / 47.8 MHz | 32.9 / 34.8 MHz | 49.2 / 59.0 MHz | 32.9 MHz as built; about 35 MHz with refitting; DQ capture limits it |
| DE2-115 | 34.8 / 47.1 MHz | 34.7 / 40.6 MHz | 35.5 / 45.4 MHz | 34.7 MHz as built; about 40 MHz with refitting; DQ capture limits it, then the core and SDRAM outputs |

Reaching 50 MHz (20 ns) therefore needs four changes, all owned by
[#77](https://github.com/amichai-bd/nand2anything/issues/77) unless noted:

1. SDRAM clocking (causes C and D). The inverted-clock, half-cycle scheme
   cannot close: DQ capture lands 12.3 to 14.4 ns after the launch edge,
   against a 10 ns half period. Use a phase-shifted PLL output for `DRAM_CLK`, and capture
   DQ in a full cycle or on a phase-tuned capture clock. Register commands,
   address and write data in I/O registers. On DE10-Lite `DRAM_CLK` still
   leaves L14 through fabric.
2. Cause A: register the data address and MMIO decode, so that
   `data_request_ready` no longer reaches `advance_Q102H` and the fetch
   request combinationally. This is the split cache timing of
   [#124](https://github.com/amichai-bd/nand2anything/issues/124): a
   registered address and a late hit verdict.
3. Cause B: break the I-cache response to fetch request loop. Use a
   registered fetch address with a late verdict (#124), or predict from the
   queue head only, without the bypass, as the
   [core MAS](../core/MAS.md) already names.
4. The near-zero 50 MHz paths listed under cause A, the 10 ns LED/VGA output
   budgets, and the retuned constants listed in #77.

The cause-A and cause-B fixes need 1 to 1.3 ns more at Slow 85 C on top of
the 50 MHz refit, 5% to 6% of the period. That still leaves the near-zero paths above with
no margin.

### Asynchronous inputs and slow outputs

UART RX, PS/2, and KEY0 are asynchronous inputs terminating in synchronizers.
Their input false paths do not cut synchronizer stage-to-stage paths. VGA,
UART TX, and LEDs have no external synchronous receiver: output budget is
10 ns against the system clock with zero external hold. Internal setup and
hold are never waived.

## Tool compatibility and warnings

Quartus Standard requires explicit generate blocks and separate genvars in
this closure. A type declared inside a generate block must not take its
widths from a generate-local parameter: Quartus sizes such a packed struct
without it, so generate-local state uses plain sized signals. Parameter
legality checks use `N2A_ASSERT_INITIAL`, not an elaboration `$error` inside
a generate block. Enum membership uses equivalent equality/OR expressions.
Verilator accepts constructs that break these rules, so every nand2doom RTL
change runs the fast Quartus front-end check on both boards:
`quartus.py --board de10_lite|de2_115 --elaborate-only` (analysis and
elaboration only, about 25 s and 0.8 GB peak each). It uses a separate
front-end occurrence contract: each reviewed unread object and the exact
connectivity aggregate may occur at most once, generated-IP discovery remains
bounded as below, and the LogicLock advisory may occur at most once. A
connectivity aggregate still requires its complete 21-row report. It never
requires fitted pin, constant-output, electrical or clock-routing diagnostics,
and rejects them if supplied as elaboration evidence. It is registered as the level1
regression entries `check:doom:quartus-elaborate:de10-lite` and
`check:doom:quartus-elaborate:de2-115`. It is front-end acceptance, not
fitting or timing evidence.
Simulation assertions remain enabled. Intel `SYNCHRONIZER_IDENTIFICATION
FORCED` is the supported synchronizer attribute; unrecognized `ASYNC_REG`
is omitted.

The generated QSF explicitly defines `SYNTHESIS=1` and the existing
`N2A_DISABLE_ASSERTIONS=1` switch. The latter is local to Quartus and removes
only the two D-cache stable-request assertion history flops in this source
closure; no functional logic reads them. The common error-assertion macros
and their active-edge history sampling are unchanged. Verilator simulation,
including its `SYNTHESIS`-defined product closure, does not select that opt-out.
The build structure test checks this separation and excludes simulation models.
Four intentionally discarded-field reductions use the common lint-only
`N2A_UNUSED_BITS` form: exact bit intent remains visible to Verilator, while
Quartus sees neither sink declarations nor assignments. No Doom product file carries
a synthesis conditional. The Quartus source list selects the Intel backends
(`n2a_sync_ram_intel.sv`, `n2a_sdp_ram_intel.sv`, `n2a_tdp_ram_intel.sv`,
`n2d_de10_lite_clock_intel.sv`,
`n2d_jtag_tap_intel.sv` with the common `n2a_jtag_virtual.sv` it wraps)
in place of the portable files; never both of a pair.
The build retains the unmodified compile/audit logs and every warning
occurrence in original order in `evidence.json`; it never deduplicates before
checking or reporting. `warning_summary` records stage, total occurrences,
counts by diagnostic code and category, and each semantic identity with its
required minimum, maximum and observed count. The successful CLI prints the
total and category counts. Unknown, critical, duplicate, missing or changed
ordinary diagnostics fail. Source line numbers and the absolute staging
prefix may move, but source ownership, object, pin/value, PLL hierarchy and
routing endpoint cannot. The generated PLL name in a routing diagnostic must
agree with its file name.

The board's `reviewed_warnings` configuration owns the complete constant-pin
and electrical-pin sets and the routed PLL output. `reviewed_unused_objects`
is empty: all 10036 unread-object warnings fail after removal of unused
reduction aliases and exclusion of assertion-only synthesis history.
A full compile requires exactly one each of 13024, 12241, 292013,
15064 and 169177, plus exactly one 13410 for every configured constant pin:
two on DE10-Lite and 85 on DE2-115. Thus the ordinary totals are seven and
90 respectively, before any supported optional generated discovery. The
13024 aggregate alone cannot pass.

Optional 12125 discovery identifies Quartus-created implementation files,
not a broad message-ID exception. Each exact `db/<entity>.tdf` may occur at
most once, must have exactly one `Source Files Read` row marked `yes` and
`Auto-Generated Megafunction` at that path, and must exist as a non-symlinked
generated file with the matching primitive header and sole `SUBDESIGN`
identity. The allowed families and maximum distinct files are one `altpll`,
ten `altsyncram` (eight configured RAM roles and two palette lane roles),
two `decode` and one `mux` (RAM implementation helpers), shared by the two
board closures. Generated discovery may be absent; excess occurrences,
unsupported families, missing files or contradictory evidence fail. These
files stay generated output and must not become checked-in sources.
The following diagnostics have narrow ownership:

| Diagnostic | Required interpretation |
| --- | --- |
| 12125 | Optional generated PLL, RAM and RAM-helper discovery, only with the bounded file/provenance checks above. |
| 12241 | Allowed only after validating every actual map-report connectivity warning against the exact Virtual JTAG output contract below. Aggregate text/count alone never establishes safety. |
| 13024/13410 | Only `DRAM_CKE=1` and `DRAM_CS_N=0`; the controller always enables the single SDRAM chip, with command pins selecting NOP/operations. Other constant outputs fail. |
| 292013 | Lite does not support optional LogicLock; this design has no LogicLock assignments or floorplan dependency. |
| 169177/169178, 21 pins | MAX 10 AN447 advisory: exactly `DRAM_DQ[15:0]`, `MAX10_CLK1_50`, `RESET_N`, `UART_RXD`, `PS2_CLK`, `PS2_DAT`; every pad must agree with the configured pin map. `RESET_N` uses `3.3 V SCHMITT TRIGGER`; the other 20 use `3.3-V LVTTL`. Compilation does not establish electrical/physical acceptance. |
| 15064 | Only this board PLL `clk[0]` to `DRAM_CLK` through the fixed L14 fabric route described above. Other PLL/pin routing warnings fail. |

The shared connectivity contract is in `n2d_quartus.json` under
`reviewed_connectivity`. Its sole hierarchy is
`n2d_system:u_system|n2d_jtag_tap:u_jtag_tap|n2a_jtag_virtual:u_virtual|sld_virtual_jtag:u_vjtag`.
The 21 intentionally unconnected vendor outputs are `virtual_state_e1dr`,
`virtual_state_pdr`, `virtual_state_e2dr`, `virtual_state_cir`, `tms`,
`jtag_state_tlr`, `jtag_state_rti`, `jtag_state_sdrs`, `jtag_state_cdr`,
`jtag_state_sdr`, `jtag_state_e1dr`, `jtag_state_pdr`, `jtag_state_e2dr`,
`jtag_state_udr`, `jtag_state_sirs`, `jtag_state_cir`, `jtag_state_sir`,
`jtag_state_e1ir`, `jtag_state_pir`, `jtag_state_e2ir`, and `jtag_state_uir`.
The keyboard wrapper consumes TCK, TDI, IR, virtual capture/shift/update DR
and update IR; it drives TDO and constant-zero IR response. The unused states
and TMS are vendor observation outputs, not required mailbox controls.

The validator requires exactly that warning-row set, each with type `Output`,
severity `Warning`, and detail `Declared by entity but not connected by instance.
Logic that only feeds a dangling port will be removed.` Duplicate, missing,
additional or changed rows fail, including same-count rows from another
hierarchy. Critical severity, changed type/detail and malformed tables fail. The parser
requires the actual four-column header/separator/closing borders and complete
semicolon framing for every row. Only a closing border ends an active table;
a scalar row, missing leading delimiter or trailing diagnostic text fails
instead of losing the table's hierarchy.
Informational rows remain diagnostic evidence and do not grant warning
exceptions. The exact one-hierarchy aggregate is accepted only with the
validated complete warning set; a warning set without its aggregate fails too.
Both boards share this contract and retain every original diagnostic.

The DE2-115 project owns its reviewed diagnostics in its board entry. The
shared 12125 and 292013 rows apply unchanged. It adds:

| Diagnostic | Required interpretation |
| --- | --- |
| 13024/13410 | Constant outputs by design: `DRAM_CKE=1`, `DRAM_CS_N=0`, `DRAM_DQM[3:2]=1` (high chip masked), `VGA_BLANK_N=1`, `VGA_SYNC_N=0`, `LEDR[17:4]=0`, `LEDG=0`, `HEX0`-`HEX7=1` (off). Other constant outputs fail. |
| 15064 | Only the board PLL `clk[0]` to `VGA_CLK` through fabric. The fitted image reports no such route for `DRAM_CLK`. Both forwarded clocks sit inside their generated clocks, so setup/hold is timed at every corner. |
| 169177/169178, 20 pins | Cyclone IV E AN 447 advisory for the 20 3.3 V LVTTL input and bidirectional pins: `DRAM_DQ[15:0]`, `CLOCK_50`, `UART_RX`, `PS2_CLK` and `PS2_DAT`. These are the board's 3.3 V connections; compilation does not establish electrical or physical acceptance. |

For both boards, the fitter report must contain exactly one matching AN447
summary followed by the complete 169178 detail set. Each child must identify
an exact configured port, physical pad and I/O standard and the board-top
source. I/O standards compare without regard to case or repeated whitespace
(Quartus 25.1 reports `3.3 V SCHMITT TRIGGER` as `3.3 V Schmitt Trigger`);
the evidence records the configured spelling, and any other standard still
fails. Duplicate, missing, changed, additional or unowned child diagnostics
fail even when the headline count is unchanged. The 20/21 rows are included
as categorized electrical evidence, separately from the raw warning count.
This validates report identity, not voltage, overshoot or physical safety.

The settings fragment gives every output an explicit drive: 8 mA for SDRAM and
VGA, 4 mA for the rest, and the default slew rate 2 stated explicitly on the
2.5 V LED and 7-segment outputs, so the fitter reports no incomplete I/O
assignment (15714). Any other new diagnostic fails until it is reviewed here.

Timing acceptance requires setup/hold/recovery/removal and minimum pulse width
for the system clock, setup/hold for the forwarded SDRAM clock, and reference
minimum pulse width, at Slow 1200 mV 85 C, Slow 1200 mV 0 C and Fast 1200 mV
0 C. Missing, negative or truncated results fail. No SDC constraint may be
ignored. `check_timing` permits only the specific `DRAM_CLK` output-with-clock
entry, absence of virtual clocks (every interface references a real clock),
and the single vendor `u_clock|u_pll|auto_generated|pll_lock_sync` no-clock
entry. Quartus implements the last as D=1 clocked by the PLL's lock assertion,
asynchronously cleared by PLL reset; it is a lock-event qualifier, not a
periodically clocked product register. Its output only qualifies the common
asynchronous-assert/synchronous-release reset circuit, which times release
on the actual 25 MHz clock. The gate checks this exact hierarchy/object and
reason; a second or different unclocked register fails. All other categories
must be zero. Unconstrained-path setup/hold counts
must all be zero. Unsupported attributes, incomplete pin assignments and
unused dynamic-phase constraints are fixed, not classified as safe warnings.

The DE10-Lite fitted RAM table must account for all 174 M9Ks: I-cache 16,
D-cache 18, framebuffer CPU/scan lane copies 64 each, bulk staging four,
stream payload two, palette two and the fetch BTB table four, leaving 8 of
182 blocks; on the DE2-115 the framebuffer copies are 128 each and the
four-way D-cache 36, 320 of 432 blocks. Validate
each array's count, both used port geometries, mode and Single Clock setting.
I-cache, framebuffer CPU, and bulk staging arrays require Single Port with Port A RDW
`Old data`; D-cache, framebuffer scan, stream payload and fetch BTB arrays require Simple Dual Port with
Mixed Width RDW `Old data`. Unused RDW fields may report `Don't care` or
`New data with NBE Read`; they do not describe the used read/write relationship.

Every corner must also have nonempty SDRAM read/write setup/hold path reports
(twelve reports). Require zero violations, nonnegative and consistent summary/
path margins, controller/DRAM endpoints and the expected launch/latch clocks.
Record each path and the worst of each of the four direction/check margins.
The fitted Clocks table must identify the 20 ns board reference, divide-two
40 ns PLL clock and generated SDRAM clock with that PLL as master and source,
DRAM_CLK as its sole target, inversion true and rise/fall at 20/40 ns, plus
the 100 ns base `jtag_tck` on `altera_reserved_tck`; no clock other than these
and the board's forwarded clocks may exist.
Matching periods alone do not establish the required phase or pin binding.
On the DE2-115 the reference is `CLOCK_50` and the gate additionally requires
`vga_dac_clock` with the same inverted relationship and `VGA_CLK` as its sole
target, its setup/hold at every corner, and exactly the two forwarded clock
pins as `check_timing` output-with-clock entries. The vendor no-clock entry
names `n2d_de2_115_clock`. The RAM and SDRAM path gates are unchanged; a
DE2-115 write path may end on `DRAM_DQM[*]`.
