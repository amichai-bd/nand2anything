# nand2doom integrated platform verification plan

## Fast integrated target

Target `n2d_integrated_system`, seed 36, preloads only the exact generated
manifest bytes while reset is asserted. It then uses UART Reset-PC/Resume and
runs the owned C image through the real RV32IM core, caches, arbiter, fast
SDRAM, uncached device decoder, framebuffer, palette, VGA, and PS/2 receiver.
It serializes a real PS/2 Set-2 `0x1c` make/release pair and then sends the
identical pair through serial UART `CMD_INPUT` while the CPU runs. Software
consumes all four DATA entries through one translator, records their
deterministic digest in SDRAM, and retains the original first-make framebuffer
effect at pixel zero. The test requires four FIFO pops in exact order and no
debug-memory request from either UART injection.

The test checks the ten-word durable signature using bounded UART Peek,
including system identity and advancing-tick evidence. It modifies the input
word using UART Poke and verifies readback. Real serialized UART commands also
Peek and byte-enable Poke two framebuffer words and one inactive palette entry
through their public ports. The framebuffer update is checked in the displayed
frame. The target requires I/D
cache hits and misses, checks all 64,000 framebuffer bytes, and computes CRC-32
over one actual 800x525 RGB444 frame. After the authorized UART framebuffer
Poke, seed 36 expects framebuffer CRC `0x8f603e6e` and displayed-frame CRC
`0x6f8b57c5`.

## Serial-load target

Target `n2d_c_runtime_system`, seed 35, disables preload and sends the same
manifest in real UART Load packets. It retains maintenance-error timeout,
debug exclusion, automatic retry, coherent signature Peek, and Poke/readback.
It also injects and checks the same physical/UART event sequence and
framebuffer result. Actual
frame geometry remains in the fast target so serial transport cost is not
multiplied by another complete raster.

Both targets use Verilator 5.052, are warning-fatal and bounded to 1,600,000
execution clocks with a 240-second wall timeout. Generated images and logs stay
below `workdir/`. Focused core, cache, memory, UART, PS/2, and video targets
remain independently runnable for failure localization.
Native target `n2d_system_product` warning-clean compiles the synthesizable
top and its source registry is unit-checked to contain neither fast-memory nor
preload sources; `n2d_system.sv` itself contains no `preload` interface.
`n2d_system_product_synthesis` warning-clean compiles that identical complete
closure with `SYNTHESIS` defined, permanently exercising assertion-excluded
elaboration as used by downstream FPGA builds.

## Structure and macro compatibility checks

For a source-layout-only change, compare every moved source byte-for-byte and
validate source lists, header staging, local links and target plans. Module names,
instance hierarchy and public target names are preserved. These checks do not
claim a new hardware run or replace behavioral acceptance for changed logic.

For assignment-level macro adoption, expand the committed common definitions
and compare the resulting token sequence with the pre-conversion product RTL.
Include synchronous and asynchronous processes, array writes, multiple writes
to a destination, and the debug response helper macro. Preserve immediate versus
concurrent assertion sampling and each original default, `$error`, or `$fatal`
failure action. Check assertion-excluded elaboration separately: empty macros
must leave caller semicolons and guards syntactically valid. Compare both normal and `SYNTHESIS` token sequences exactly; do not erase
original diagnostics from the baseline comparison. Assertions without an exact
shared form retain their original syntax and synthesis visibility.

Use the smallest scheduled asserted compile/elaboration checks covering the
board closure and retained teaching/cache-only compositions. Each heavy
check runs with a wall limit no greater than 30 seconds; timeout
is incomplete evidence. Full Doom execution, firmware rebuild, and Quartus are
not required solely to revalidate path relocation. Macro primitive behavior is
covered by the [common DV owner](../../common/clock_reset/DV.md); any changed
functional behavior still requires its own focused consumer test.

## Native performance harness

`n2d_perf_tb` is a self-contained SystemVerilog harness built as native Verilator targets. It measures Doom performance on the unchanged `n2d_system` product top. It preloads the pinned Doom manifest's sparse segments while reset is held. It starts the CPU with real UART Reset-PC and Resume packets. It then records boot and scene markers, per-frame cycles and retirements, I/D cache hit and miss events, framebuffer CRCs and VGA rasters, using the same CRC definitions as the cocotb gate. A trap, a runtime-failure marker or the cycle bound ends the run with a nonzero status.

| Target | Memory backend |
| --- | --- |
| `n2d_perf_fast` | `n2d_integrated_system`: the arbiter plus the fast line model, three-cycle latency |
| `n2d_perf_sdram` | `n2d_sdram_system`: the product `n2d_memory_controller` (arbiter plus `n2d_sdram_controller`) driving `n2d_sdram_device_model` |

`n2d_sdram_device_model` is a cycle-level x16 SDRAM with the same command semantics as the controller pin-contract test:
- CAS-two read data is sampled on the second edge after READ.
- WRITE applies the DQM byte masks.
- Each bank tracks one open row.
- Protocol violations are fatal.

Its flat word index `{bank, row, column}` equals byte address `[25:1]`. As on the board, `n2d_sdram_system` holds the system in reset until SDRAM initialization completes. In the harness trace, every line read takes 32 cycles from arbiter acceptance to response: the controller's 31-clock read service plus one handoff cycle.

`src/nand2doom/tools/n2d_perf.py` builds or reuses the image, compiles the selected target, runs it, and writes `report.txt`, `summary.json` and VGA PPM and PNG images below `workdir/perf/<backend>/`. The summary reports scene and gameplay IPC, cycles per gameplay frame, frames per second at 25 MHz, cache hit ratios and simulation speed.

Every run also writes one `stall` line whose buckets are exclusive and sum to `run_cycles` after Resume. `pipeline` is the non-pipelined hit path (fetch, execute, and data response while neither cache is servicing a line). `memory` is an I-cache line refill or a D-cache writeback or refill, so it is the fast-model or SDRAM wait. `divide` is the iterative divider. `halted` is debug halt. `line_read` and `line_write` count accepted line transactions. Retirements on that line are the delta since Resume. `--sample` stops at `--max-cycles` (default 1,000,000) and records status `sample` instead of failing the cycle bound. That is the standing IPC check; it is a prefix of Doom, not a rendered frame. A full scene remains `--frames 0` or the default two gameplay frames, without `--sample`. `--expect-scene-crc` and `--expect-scene-vga-crc` turn the pinned first-scene CRCs into pass/fail checks. `--trace-cycles START:END` writes a text trace of retirements, cache events and line-request and response traffic. The harness runs about 30,000 cycles per second on a loaded 4-core host. Its purpose is RTL performance measurement; it does not replace the cocotb functional gate.
