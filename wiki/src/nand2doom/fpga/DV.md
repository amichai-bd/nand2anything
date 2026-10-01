# nand2doom DE10-Lite verification

## Behavior

`n2d_de10_lite` (seed 59, 8 ms simulation timeout, 120 s wall timeout) exercises
the full board wrapper with its portable clock model. A Python SDRAM BFM
observes the exported clock and resolved DQ pins. It checks initialization,
reset hold, UART Poke/Peek in all four banks, a row crossing, masked writes,
and the 195-clock refresh deadline. CAS-two data appears 86 ns after the
external command edge (two clocks plus 6 ns tAC), so wrong clock phase or
capture timing fails readback. No Quartus simulation model is used.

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
Board simulation compiles warning-fatally. A synthesis-defined Verilator
compile never counts as FPGA evidence.

Sanitized actual Quartus table fixtures cover AUTO RAM allocations, both port
geometries, role-dependent OLD_DATA and Single Clock modes, and generated-clock
master/source/target and waveform fields. Negative controls corrupt every RAM
role, the SDRAM clock phase/pin binding, and each of the twelve external path
reports (missing, empty, zero paths, violations, negative/inconsistent margin,
wrong corner, endpoint or launch/latch clock). Each must fail the report gate;
correct real reports passing alone does not establish these checks.

The full Quartus command must produce map RAM summaries, fitter resources and
pin report, all-corner STA summary, setup/hold paths, unconstrained paths,
ignored constraints, and assembly artifacts. Record commands, tool version,
exact commit, utilization, worst timing, warning ownership, and limitations
in the PR. Reports stay under the issue worktree's `workdir/`. Physical
programming and observed monitor behavior remain outside this issue.
