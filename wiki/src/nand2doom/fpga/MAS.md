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
requirements with these counts. On both boards Quartus also infers one M9K for
the core's 16x14 BTB tag array ([BTB tag storage](#btb-tag-storage)), so the
[fitted images](#fitted-results) used 169 and 315 blocks before the palette
moved to the two palette arrays, which add two blocks on each board.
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

### BTB tag storage

`n2d_if` holds the BTB tags and targets in register arrays. The update-side
tag read (`update_tag_match`) is addressed by `btb_update_pc_i`, the
registered Q102H PC, so Quartus Auto RAM Replacement copies `g_btb.tag_q`
into a 16x14 simple-dual-port M9K for that read. It adds pass-through logic
for read-during-write (reviewed warning 276020). The lookup address selects
between two registers, so that read stays on the flops. Quartus Std 25.1
ignores a `ramstyle "logic"` attribute here, silently. That held for the
`(* *)` and `/* synthesis */` forms and with the array at module scope. The
276020 RAM comes from replacing register logic ("from synchronous design
logic"), not from HDL memory inference. `AUTO_RAM_RECOGNITION OFF` on
`n2d_if` (an `altera_attribute`) does remove it.

The M9K is kept on purpose, because the DE10-Lite is LAB-bound. The same
DE10-Lite netlist, fitted both ways at 25 MHz at the
[fitted-results](#fitted-results) sources (before the palette moved to block
RAM):

| DE10-Lite | M9K copy (kept) | Logic only |
| --- | ---: | ---: |
| LABs | 2,979 / 3,110 (131 free) | 2,997 (113 free) |
| Logic elements | 42,879 | 42,881 |
| Registers | 20,351 | 20,328 |
| M9Ks | 169 / 182 (13 free) | 168 (14 free) |
| Worst setup slack | 2.329 ns | 3.543 ns |

Forcing logic gives up 18 of the 131 free LABs to free one M9K. Both worst
setup paths are SDRAM `DRAM_DQ` input paths whose slack moves with placement.
They are not BTB paths. The DE2-115 has headroom in both resources and uses
the same RTL.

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
Quartus infers for the 16x14 BTB tag array (reviewed warning 276020 below).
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
relationship to the inverted forwarded clock. The full-cycle system-clock
paths at the slow 85 C corner, by owning feature:

| Path class | DE2-115 | DE2-115 levels | DE10-Lite |
| --- | ---: | ---: | ---: |
| D-cache lookup: per-set valid/dirty/PLRU metadata, hit and victim select to `regs_q.state` | 8.848 ns | 31 | 15.880 ns |
| Q102H rs1 forwarding, effective address, MMIO ready, Q102H advance, fetch accept to I-cache request capture | 11.677 ns | 24 | 9.903 ns |
| Q102H store data into the framebuffer palette response | | | 8.642 ns |
| Q102H resolution to the RAS top/count and entries | 12.763 ns | | 10.111 ns |
| Q102H resolution to the BTB update | 13.303 ns | | 10.872 ns |
| D-cache next-line prefetch install | 23.331 ns | | 25.550 ns |
| RV32M multiply, operand register to product register | 28.606 ns | | 28.439 ns |

No path through the multiplier is among the 400 worst system-clock paths on
either board.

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
elaboration only, about 25 s and 0.8 GB peak each). It applies the same
reviewed-warning list as the full build and is registered as the level1
regression entries `check:doom:quartus-elaborate:de10-lite` and
`check:doom:quartus-elaborate:de2-115`. It is front-end acceptance, not
fitting or timing evidence.
Simulation assertions remain enabled. Intel `SYNCHRONIZER_IDENTIFICATION
FORCED` is the supported synchronizer attribute; unrecognized `ASYNC_REG`
is omitted.

The generated QSF explicitly defines `SYNTHESIS=1` so the common assertion
headers select their synthesis configuration; the build structure test checks
that definition and excludes simulation models. No Doom product file carries
a synthesis conditional. The Quartus source list selects the Intel backends
(`n2a_sync_ram_intel.sv`, `n2a_sdp_ram_intel.sv`, `n2a_tdp_ram_intel.sv`,
`n2d_de10_lite_clock_intel.sv`,
`n2d_jtag_tap_intel.sv` with the common `n2a_jtag_virtual.sv` it wraps)
in place of the portable files; never both of a pair.
The build retains all diagnostics. Generated `db/altsyncram_*.tdf` discovery
warnings identify Quartus-created implementation files of the explicit
`altsyncram` instances; these remain generated output and must not become
checked-in sources.
The following additional diagnostics have narrow ownership:

| Diagnostic | Required interpretation |
| --- | --- |
| 12125, `altpll_*.tdf` | Quartus-generated implementation of the board PLL, staged only in workdir. |
| 10036, `data_request_held_held_prev` in `n2d_dcache.sv` | The flop that `N2A_ASSERT_ERROR_STABLE_WHEN` declares for the D-cache stable-request assertion. Quartus ignores the concurrent assertion, so the flop is unread and removed; it is assertion state, not design state. Other unread objects fail. |
| 10036, `unused_base` in `n2d_exe.sv` | Reduction of the base decoder's operand indices/use flags, destination intent and immediate. The pipeline owns those fields in `n2d_dec`; EXE consumes the base ALU result instead. This reduction has no functional consumer and synthesis removes it. Only the exact object and core source file match. |
| 10036, `unused_wb` in `n2d_wb.sv` | Local observation alias of the writeback record's `counted_at_commit` field. The core consumes the original field to prevent double counting CSR/MRET retirement; only this WB alias has no consumer and synthesis removes it. Only the exact object and core source file match. |
| 10036, `unused_update_bits` in `n2d_if.sv` | Reduction of the BTB update PC bits above the partial tag and the PC/target byte offsets, which the buffer does not store. It has no consumer and synthesis removes it. Only the exact object and core source file match. |
| 10036, `unused_mul_full` in `n2d_muldiv.sv` | Reduction of the 33x33 signed product's two extension bits, which never reach a result word. It has no consumer and synthesis removes it. Only the exact object and core source file match. |
| 276020, `g_btb.tag_q_rtl_0` in `n2d_if` | Quartus Auto RAM Replacement copies the 16-entry BTB tag array into one M9K for the update-side tag read. It adds pass-through logic that keeps the RTL's read-during-write result. The copy is kept because it saves 18 DE10-Lite LABs ([BTB tag storage](#btb-tag-storage)). The block is the one M9K above the arrays listed in [memory implementation](#memory-implementation). Only this exact node matches; any other inferred RAM fails. |
| 12241 | Allowed only after validating every actual map-report connectivity warning against the exact Virtual JTAG output contract below. Aggregate text/count alone never establishes safety. |
| 13024/13410 | Only `DRAM_CKE=1` and `DRAM_CS_N=0`; the controller always enables the single SDRAM chip, with command pins selecting NOP/operations. Other constant outputs fail. |
| 292013 | Lite does not support optional LogicLock; this design has no LogicLock assignments or floorplan dependency. |
| 169177, 21 pins | MAX 10 AN447 electrical advisory for the specified 3.3 V interfaces; compilation does not establish electrical/physical acceptance. |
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
shared 10036, 12125 and 292013 rows apply unchanged. It adds:

| Diagnostic | Required interpretation |
| --- | --- |
| 13024/13410 | Constant outputs by design: `DRAM_CKE=1`, `DRAM_CS_N=0`, `DRAM_DQM[3:2]=1` (high chip masked), `VGA_BLANK_N=1`, `VGA_SYNC_N=0`, `LEDR[17:4]=0`, `LEDG=0`, `HEX0`-`HEX7=1` (off). Other constant outputs fail. |
| 15064 | Only the board PLL `clk[0]` to `VGA_CLK` through fabric. The fitted image reports no such route for `DRAM_CLK`. Both forwarded clocks sit inside their generated clocks, so setup/hold is timed at every corner. |
| 169177, 20 pins | Cyclone IV E AN 447 advisory for the 20 3.3 V LVTTL input and bidirectional pins: `DRAM_DQ[15:0]`, `CLOCK_50`, `UART_RX`, `PS2_CLK` and `PS2_DAT`. These are the board's 3.3 V connections; compilation does not establish electrical or physical acceptance. |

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

The DE10-Lite fitted RAM table must account for all 170 M9Ks: I-cache 16,
D-cache 18, framebuffer CPU/scan lane copies 64 each, bulk staging four,
stream payload two and palette two, leaving 12 of 182 blocks; on the DE2-115
the framebuffer copies are 128 each and the four-way D-cache 36, 316 of 432
blocks. Validate
each array's count, both used port geometries, mode and Single Clock setting.
I-cache, framebuffer CPU, and bulk staging arrays require Single Port with Port A RDW
`Old data`; D-cache, framebuffer scan and stream payload arrays require Simple Dual Port with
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
