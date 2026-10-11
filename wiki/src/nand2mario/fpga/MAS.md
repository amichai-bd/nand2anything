# nand2mario DE10-Lite board microarchitecture

The additional 25 MHz [DE2-115 profile](DE2-115.md) preserves this DE10-Lite
contract and owns its electrical adapter and verification.

## Composition

[`n2m_de10_lite`](../../../../src/nand2mario/fpga/n2m_de10_lite.sv) instantiates,
all on the 25 MHz clock `clk_25`:

- `u_clock`, `n2m_de10_lite_clock` (below), from `MAX10_CLK1_50` with
  `areset` on KEY0;
- `u_reset`, the common `n2a_reset_sync` on `!KEY[0] || !locked`; its output
  is the system reset;
- `u_jtag`, `n2m_de10_lite_jtag` (below), and `u_jtag_keyboard`, the common
  `n2a_jtag_keyboard` on `clk_25` and the system reset, with
  `inject_ready_i` tied high;
- `u_scancode`, [`n2m_scancode_buttons`](../../../../src/nand2mario/fpga/n2m_scancode_buttons.sv),
  on the endpoint's `inject_valid_o`/`inject_byte_o`;
- `u_inputs`, [`n2m_board_inputs`](../../../../src/nand2mario/fpga/n2m_board_inputs.sv)
  (`WIDTH` 9), on `{!KEY[1], SW[7:0]}`;
- `u_system`, `n2m_system` with `CART_SDRAM` 1 and the top's
  `UART_CLKS_PER_BIT` (217, 115200 baud), the system reset from `u_reset`,
  `UART_RXD`/`UART_TXD` on its loader link, the direct preload port tied idle,
  the SDRAM pins bound below and `buttons_i = jtag_buttons | SW levels |
  (KEY1 << 7)`;
- six [`n2m_seven_segment`](../../../../src/nand2mario/fpga/n2m_seven_segment.sv)
  decoders and the status registers.

The pixel-stream, frame-marker, bank-policy and preload-ready observation
ports of `n2m_system` have no pin and stay open under a local Verilator
empty-port waiver; only `pc_after` of the retirement record is used.

The board top binds the SDRAM pins itself: command, address, bank and
`LDQM`/`UDQM` come straight from the system's `dram_*` outputs, `DRAM_CLK`
is the controller's `dram_clk_o` (the inverted system clock), and `DRAM_DQ`
is the one resolved `tri` bus, driven from `dram_dq_o` only while
`dram_dq_oe_o` is high and sampled back into `dram_dq_i`. There is no pin
adapter module, as in the nand2doom board top.

## Clock backends

`n2m_de10_lite_clock` is one module contract with two source-list-selected
files that are never compiled together. `n2m_de10_lite_clock_intel.sv`
(Quartus list only) instantiates `altpll` `u_pll` with a 20,000 ps reference
period, multiply 1, divide 2, 50 percent duty cycle and zero phase; dynamic
phase and scan controls are declared unused so no vendor phase logic is
instantiated. `n2m_de10_lite_clock_portable.sv` (Verilator) divides the
reference by two and reports lock three reference edges after reset release.
Neither file carries a synthesis conditional. This repeats the nand2doom
pair rather than sharing it: each board top owns its PLL, and the reuse rule
moves a block into common only with a project-neutral interface
([AGENTS.md](../../../../AGENTS.md#canonical-layout-and-reuse)).

## JTAG backends

`n2m_de10_lite_jtag` presents the Virtual JTAG hub's scan ports (`tck`,
`tdi`, IR, capture/shift/update DR, update IR, `tdo`) to the endpoint. The
Intel file wraps the common `n2a_jtag_virtual` (`sld_virtual_jtag`, manual
instance 0, two-bit IR) and is listed only with that file in the Quartus
list. The portable file drives every scan output from undriven bench-owned
variables (`tck_q`, `tdi_q`, `capture_q`, `shift_q`, `update_q`,
`update_ir_q`, `ir_q`) under a local `UNDRIVEN` waiver: with no bench they
are zero, so the endpoint stays idle exactly like an unused cable, and the
[board smoke](DV.md) deposits real scan sequences into them. The endpoint's
two reset synchronizers carry the same `SYNCASYNCNET` lint waiver as in
nand2doom, listed by the board target's
[`n2m_de10_lite_lint.v`](../../../../src/nand2mario/dv/fpga/n2m_de10_lite_lint.v).

## Scan-code decoder

`n2m_scancode_buttons` keeps two prefix flags and the button byte, each a
reset register. A valid `E0` sets `extended`, a valid `F0` sets `release`;
any other valid byte is a completing code: both flags clear and, if the
code matches the map under the current `extended` flag, its button bit is
set (no `release`) or cleared (`release`). Matching is one case table per
flag value, so an extended arrow code never matches a plain key and the
reverse. Assertions require a known byte when valid and both prefixes clear
after a completing byte.

## Board inputs

`n2m_board_inputs` synchronizes each bit through `n2a_cdc_bit_sync`, counts
`SAMPLE_CYCLES` (25,000: 1 ms at 25 MHz) system clocks, and on each tick
stores the synchronized vector in `sample_q` and updates `level_q` to the
synchronized vector only when it equals the previous sample. A change thus
reaches `level_o` on the first tick after it has been stable across one full
sample period: between one and two periods after it settles. Reset clears
the counter, the sample and the levels.

## Status logic

`pc_q` loads `retirement.pc_after` on every valid retirement and `serial_q`
loads the serial byte on every transmission; both reset with the console
core (`core_reset_o`), as does the serial one-shot. LEDR1 shows that core
reset.
`heartbeat_q` is a free-running counter from reset whose bit
`HEARTBEAT_BIT` (parameter, 24 on the board) drives LEDR7. The serial
activity flag is a 23-bit one-shot: a transmission loads its top bit and
the counter then runs until it wraps, 2^22 clocks (168 ms) later.

## Memory implementation

The board adds no memory of its own. Every array of `n2m_system` is an
inferred or explicit single-clock RAM; the Quartus list selects the Intel
backend of the common `n2a_sdp_ram` for the three frame banks and leaves the
project `n2m_dual_port_ram` stores (VRAM, WRAM, OAM, HRAM) to inference
([memory MAS](../memory/MAS.md#substrate-storage-and-ports)). The cartridge
lives in SDRAM, so no cartridge array is on chip. The fitted RAM table in the
[report gate](#timing-and-report-gate) accounts for every M9K by instance
name, geometry and mode.

## Timing and report gate

[`n2m_de10_lite.sdc`](../../../../src/nand2mario/fpga/n2m_de10_lite.sdc)
declares the 20 ns reference, derives the PLL clock and uncertainty, and
carries the JTAG keyboard block of the other projects: it removes the vendor
hub's asynchronous TCK group and clock, creates `jtag_tck` (100 ns) on
`altera_reserved_tck`, keeps the mailbox command and response buses timed
(80 ns and 100 ns maximum, 0 ns minimum), cuts only the first stages of the
endpoint's request, acknowledge and two reset synchronizers, and bounds
`altera_reserved_tdi/tms/tdo`; every named collection must exist after
synthesis. KEY and SW are asynchronous inputs terminating in synchronizers:
a false path from the ports, with synchronizer stage-to-stage paths still
timed. `UART_RXD` is asynchronous in the same way (the common UART
receiver's synchronizer). VGA, LEDs, digits and `UART_TXD` have no external
capture clock: a 10 ns output budget against the system clock with zero
external hold.

After deriving the PLL clock the SDC resolves its target and requires
exactly one system clock, one target and one `DRAM_CLK` port, then creates
`sdram_clock` as the PLL clock inverted at `DRAM_CLK`. The SDRAM budget is
the nand2doom DE10-Lite one for the same ISSI IS42S16320D CAS-two profile
(tAC 6 ns, tOH 2.5 ns, tIS 1.8 ns, tIH 0.8 ns) with a 1 ns board
allowance that also covers forwarded-clock skew: `DRAM_DQ` input delay
max 7.0 / min 1.5 ns, command, address, mask and data output delay max 2.8 /
min -1.8 ns against `sdram_clock`. The read word launched after device edge
n+1 is captured by `state.read_data` at the next controller edge, a
half-cycle (20 ns) relationship, as are the write paths. These are
datasheet and board assumptions; the routed design reports the margins,
and static timing does not measure switching-induced jitter on the fabric
clock route or establish physical operation.

The [Quartus tool](../../../tools/n2m-board/SPEC.md#quartus-build) gate
requires: fitted resources within the device and exactly one PLL; every
fitted M9K accounted for by the manifest's `ram_requirements`; nonnegative
setup, hold, recovery, removal and minimum pulse width for the system clock,
setup/hold/pulse width for `jtag_tck` and reference pulse width at Slow
1200 mV 85 C, Slow 1200 mV 0 C and Fast 1200 mV 0 C, with zero TNS; a
restricted system Fmax of at least 25 MHz at every corner; setup and hold
of `sdram_clock` at every corner; twelve nonempty SDRAM path reports (read
from `DRAM_DQ` into the controller's `state.read_data`, write from the
controller to a `DRAM_*` data or command pin; setup and hold; three
corners), each with zero violations, a nonnegative margin consistent between
summary and path, the expected endpoints and the expected launch and latch
clocks, with the worst of each direction/check recorded; the fitted Clocks
table holding exactly the reference, the divide-two PLL clock, `jtag_tck`
and `sdram_clock` (inverted, rise 20 ns, fall 40 ns, master and source the
PLL clock, sole target `DRAM_CLK`) with their periods, edges and targets; no
ignored constraint; zero unconstrained clocks, ports and port paths;
`check_timing` with only the vendor `pll_lock_sync` no-clock entry, the
absent virtual clock and the `DRAM_CLK` output-with-clock entry;
connectivity warnings only for the 21 unused `sld_virtual_jtag` outputs;
and every other warning matched by a reviewed pattern below.

### Timing risk

The worst system-clock setup path is existing PPU logic, not board logic:
`n2m_ppu_timing`'s dot position (`dot_q`, or its fine-scroll counter
`fine_q`) through `n2m_ppu_mix` to its registered pixel shade in one 40 ns
cycle. Its Slow 1200 mV 85 C margin has stayed below 1 ns in every fit:
0.213 ns (25.13 MHz) on the first SDRAM board fit, 0.883 ns (25.56 MHz) on
the frame-snapshot fit with unchanged logic and different placement, and
0.335 ns (25.21 MHz) in the [current fit](#fitted-results). The margin moves
with placement, not only with the path's logic, so any growth of that path
can break 25 MHz closure. The board does not change the PPU; the margin is
tracked in [issue #332](https://github.com/amichai-bd/nand2anything/issues/332).

## Reviewed diagnostics

Every other warning fails the gate until it is reviewed here; each pattern
in the manifest's `reviewed_warnings` matches only the named object and
file.

| Diagnostic | Required interpretation |
| --- | --- |
| 10036, `unused_dma_active` in `n2m_system.sv` | The DMA transfer level is a system-test observation; synthesis removes it. |
| 10036, `fetch_busy` in `n2m_ppu_background.sv`, `scan_busy` in `n2m_ppu_objects.sv` | Assertion-only state of the PPU fetch and OAM-scan blocks; Quartus ignores the concurrent assertions, so the objects are unread and removed. |
| 13024/13410 | Only these constant outputs: `HEX0`..`HEX5[7]` high (decimal points off); `DRAM_ADDR[12:11]` and `DRAM_BA[1:0]` low (the cartridge occupies device bytes below 2 MiB + 32 KiB, bank 0, rows below 2048, so those row and bank bits never change); `LEDR[5]` low (every memory-map response carries `fault` low, so the CPU fault output is constant in this composition; the LED keeps its meaning for a future faulting source). |
| 12241 | Allowed only with the validated unused-output set of `n2m_de10_lite_jtag:u_jtag|n2a_jtag_virtual:u_virtual|sld_virtual_jtag:u_vjtag`. |
| 15064 | Only the board PLL `clk[0]` to `DRAM_CLK` through fabric: L14 is not a dedicated PLL clock output, as on nand2doom. The generated `sdram_clock` covers the route at every corner; static timing does not measure switching-induced jitter. |
| 169177, 28 pins | MAX 10 AN 447 advisory for the 3.3 V LVTTL input and bidirectional pins (`DRAM_DQ[15:0]`, `SW[7:0]`, `MAX10_CLK1_50`, `UART_RXD`, `KEY[1:0]`); compilation does not establish electrical acceptance. |
| 292013 | Lite does not support the optional LogicLock; the design has no LogicLock assignment. |

The [fitted results](#fitted-results) record the exact source revision, tool and seed.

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
check is nonnegative, worst removal 0.563 ns (`jtag_tck`, Fast 0 C), and TNS is zero at
every corner. The worst SDRAM path margins are read setup 6.299 ns and write
setup 10.289 ns (Slow 85 C), read hold 23.589 ns and write hold 18.782 ns
(Fast 0 C). The worst setup path is `u_timing|dot_q[2]` to
`u_mix|pixel_shade_o[0]`: 39.684 ns of data delay against the 40 ns
relationship with 0.026 ns of clock skew ([timing risk](#timing-risk)).
These are static timing results; they do not establish board operation.
