# nand2doom FPGA verification

## Behavior

`n2d_de10_lite` (seed 59, 8 ms simulation timeout, 120 s wall timeout) exercises
the full board wrapper with its portable clock model. A Python SDRAM BFM
observes the exported clock and resolved DQ pins. It checks initialization,
reset hold, UART Poke/Peek in all four banks, a row crossing, masked writes,
and the 195-clock refresh deadline, using the shared burst-eight pin model for
command and timing checks. The first CAS-two beat appears 46 ns after the
external READ edge (device edge n+1 plus 6 ns tAC; valid by n+2) and each later beat one clock
after it, so wrong clock phase or capture timing fails readback. No Quartus simulation model is used.

`n2d_de2_115` (seed 59, 25 ms simulation timeout, 300 s wall timeout) runs
the DE2-115 board top through
[`n2d_de2_115_fixture`](../../../../src/nand2doom/dv/fpga/n2d_de2_115_fixture.sv)
with its portable clock model and the same SDRAM BFM on the low chip. It
repeats the DE10-Lite initialization, reset-hold, four-bank Poke/Peek, row
crossing, `DQM[1:0]` byte-mask and refresh-deadline checks over the JP5 UART
pins, and adds:

- `DQM[3:2]` high on every SDRAM command edge, so the high chip never drives;
- `LEDR[17:4]`, `LEDG` and all 7-segment digits off, `VGA_BLANK_N` high and
  `VGA_SYNC_N` low;
- PS/2: with a halted-loaded program running, one Set-2 make code driven on
  the on-board `PS2_CLK`/`PS2_DAT` pins reaches the input FIFO. The program
  stores the popped DATA word, and a UART Halt and Peek read it back;
- VGA: a palette entry and framebuffer pixels poked over UART, and a commit
  by the program, reach the DAC pins on the next frame. Every sample has each
  8-bit channel equal to its replicated 4-bit value. The border line before
  output line 40 stays black, and the first 16 scaled pixels show the exact
  replicated color. RGB never changes at a rising `VGA_CLK` edge (it launches
  on the falling DAC clock edge).

Existing cache targets cover synchronous RAM reads, dirty eviction, partial
stores, maintenance, delayed memory, and retry. Their maintenance watchdog
remains unchanged. Both framebuffer targets retain lane/tail/read-first,
palette isolation, and actual frame CRC coverage. `n2d_sdram_controller`
retains its independent command BFM. `n2d_debug_memory` checks equivalent
enum decoding. The portable integrated smoke retains its existing CRCs and
four input events; the C-runtime target covers serial loading and error retry.
Common reset/CDC parameter, UART, and VGA tests cover generate/attribute
compatibility changes.

## Structural and hardware gates

Builder unit tests check confinement, exact pin coverage, duplicate pins,
source exclusions, planning, failed tool runs, and missing/stale artifacts.
Board-selection tests check that the DE10-Lite resolution is exactly the
manifest's top level, with generated I/O standards unchanged. They check that
the DE2-115 board covers every top-level bit once and matches the nand2linux
DE2-115 pin and I/O-standard assignments. Its closure must swap only the clock
backend and board top, with the RAM requirements shared. `--plan --board
de2_115` must stay tool- and write-free, and the generated DE2-115 project
must select the Cyclone IV E device, the Intel clock backend and the 2.5 V
banks. Unknown boards and invalid overrides are rejected, and the report gate
requires the forwarded `vga_dac_clock` relationship and its check entries.
Board simulation compiles warning-fatally. A synthesis-defined Verilator
compile never counts as FPGA evidence.

Sanitized actual Quartus table fixtures cover AUTO RAM allocations, both port
geometries, role-dependent OLD_DATA and Single Clock modes, and generated-clock
master/source/target and waveform fields. Negative controls corrupt every RAM
role, the SDRAM clock phase/pin binding, and each of the twelve external path
reports (missing, empty, zero paths, violations, negative/inconsistent margin,
wrong corner, endpoint or launch/latch clock). Each must fail the report gate;
correct real reports passing alone does not establish these checks.

The elaboration-only check (`--elaborate-only`, see the
[FPGA MAS](MAS.md#tool-compatibility-and-warnings)) runs Quartus analysis and
elaboration on each board top. Builder tests check that it invokes only
`quartus_map --analysis_and_elaboration` per board with the board timeout,
in its own output below `workdir/`, and never the full report gate. Its gate
accepts a successful summary with reviewed warnings and rejects error lines
(including the two Quartus Std rejections of #271: a module-scope `if`
without `generate`, and an elaboration `$error` inside a generate block), a
failed status, unreviewed or truncation warnings, mismatched connectivity
evidence and missing reports. Without Quartus it exits 77 with `SKIPPED`,
never 0. Acceptance evidence for #271: both boards fail at `eecd1a6` with
those errors and pass at `8eeb212`.

The warning audit unit fixtures cover both boards independently of the
production rule generator. Every ordinary warning is deleted and duplicated
in turn; each mutation must fail, including an entirely missing expected set
and a duplicate split across compile/audit logs. Same-count substitutions
exercise constant pin/value/source, PLL output/hierarchy/generated-file
identity, advisory family/count and severity. Harmless source-line and
staging-root changes preserve the semantic result. Evidence must preserve
raw order and multiplicity while reporting the exact category/code counts.

AN447 negatives change a child pin, pad, standard, source and severity,
remove or duplicate children, detach them from their summary, and change or
duplicate the headline. Both exact 20-pin Cyclone IV and 21-pin MAX 10 sets
(including the Schmitt-trigger reset) must pass; the reset standard also
passes in mixed case and with extra spacing, while another standard on
`RESET_N` fails. Generated-discovery fixtures
exercise all four supported families, absent discovery, duplicate files,
family limits, unknown/missing files, wrong Source Files Read provenance,
and a mismatched primitive or SUBDESIGN. Elaboration fixtures prove that
zero front-end warnings can pass without fitter evidence, preserve the
strict JTAG contract, bound duplicates and reject fitted-only diagnostics.

The full Quartus command must produce map RAM summaries, fitter resources and
pin report, all-corner STA summary, setup/hold paths, unconstrained paths,
ignored constraints, and assembly artifacts. Record commands, tool version,
exact commit, utilization, worst timing, warning ownership, and limitations
in the PR. Reports stay under the issue worktree's `workdir/`. Physical
programming and observed monitor behavior remain outside this issue.
