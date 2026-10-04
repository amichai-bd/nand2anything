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

`n2d_sdram_device_model` is a cycle-level x16 SDRAM with the same command semantics as the controller pin-contract model:
- The mode register must select burst length eight, sequential, CAS latency two.
- READ returns eight beats; the controller samples beat k on the (2+k)th edge after READ.
- WRITE takes eight beats, each with its own DQM byte mask.
- Each bank tracks one open row; PRECHARGE closes one bank or all banks.
- Command spacing, burst interruption, DQ turnaround and row-state violations are fatal.

Its storage is indexed by byte address `[25:1]` and it inverts the controller's bank map from the [memory MAS](../memory/MAS.md#sdram-controller), so preload and line traffic agree. As on the board, `n2d_sdram_system` holds the system in reset until SDRAM initialization completes. In the harness trace, a line read takes the controller's closed-bank, row-hit or row-miss read service (12, 10 or 14 clocks) plus one arbiter handoff cycle.

`src/nand2doom/tools/n2d_perf.py` builds or reuses the image, compiles the selected target, runs it, and writes `report.txt`, `summary.json` and VGA PPM and PNG images below `workdir/perf/<backend>/`. The summary reports scene and gameplay IPC, cycles per gameplay frame, frames per second at 25 MHz, cache hit ratios and simulation speed. `--variant` selects the firmware: `deterministic` (the default) or `production`. The deterministic-time image ([software MAS](../software/MAS.md#deterministic-time-verification-build)) renders the same frames on every core and memory backend, so its CRCs are a functional oracle and its cycles per frame compare the same game states across designs. The production image runs on real time, so its frames depend on timing. The tool refuses an `--image-dir` whose manifest is the other variant. `summary.json` records `image_variant` and an `oracle` object with the scene and gameplay-frame CRCs. `--check-pins` (deterministic only) compares that oracle with the pins below, up to the number of gameplay frames recorded. `--expect-scene-crc` and `--expect-scene-vga-crc` check one scene pair explicitly, for either variant. `--input EVENT` (repeatable, at most eight, the input FIFO depth) queues Set-2 events with UART Input packets between Reset-PC and Resume, so Doom consumes them on its first tics. `--trace-cycles START:END` writes a text trace of retirements, cache events and line-request and response traffic. `--stream` writes `stream.bin.gz`, a compact binary memory stream for offline cache studies: every retired load and store with its address, byte mask, PC and data, every accepted I-cache request that moves to a new 16-byte line, D- and I-cache miss events, I- and D-side line requests and responses, and each completed frame copy, with the cycle relative to resume and the low 16 bits of the retired-instruction count, which is valid on load and store records. The record layout is documented in `n2d_perf_tb.sv`; the stream starts at the first-scene marker unless `--stream-start CYCLES` is given. The [cache study](../performance-roadmap.md#cache-study) converts it to the [shared cache model](../../../tools/cache-model/SPEC.md) trace format. `--fst START:END` builds the FST variant of the backend, `n2d_perf_fast_fst` or `n2d_perf_sdram_fst`, and writes `window.fst`. Tracing starts with `$dumpvars` on the first sampled cycle at or after START, for every signal below the system under test, and an FST run ends at the first sampled cycle at or after END. A run that ends before the window opens fails with status `fst-window-not-reached`. This Verilator does not act on `$dumpon` or `$dumpoff`, so the window is bounded by when tracing starts and when the run ends. The file's value-change blocks then cover exactly that window; a 500-cycle window is about 60 kB. The harness captures the VGA raster that follows the first scene, and one more for each requested gameplay frame. Each raster is reported with its CRC and written as `doom-scene-vga.ppm` or `doom-frame-NNN-vga.ppm`. The harness runs about 30,000 cycles per second on a loaded 4-core host. Its purpose is RTL performance measurement; it does not replace the cocotb functional gate.

Deterministic-image CRC pins:

| Frame | Framebuffer CRC | VGA raster CRC |
| --- | --- | --- |
| First completed scene | `9da80229` | `516470a8` |
| Gameplay frame 1 | `53dfbd59` | `d4cec909` |
| Gameplay frame 2 | `a4c3aa79` | `855eb305` |

These pins were produced identically by the FSM core on the fast and SDRAM backends, by the burst/open-row SDRAM controller, and by the six-stage pipelined core.

The harness also counts every supported PMON event from the core's registered per-ID event vector, `u_system.pmon_events` (see [core HAS](../core/HAS.md#performance-monitor)). It needs no firmware support and uses no core state encodings. `report.txt` gets one `pmon` line (event totals) and one `cycles` line (cycle classes) for the whole run (`scope=total`) and for each interval between consecutive completed frame copies (`scope=frame` or `scope=gameplay`). These are the same intervals used for cycles per frame.

`summary.json` leads with IPC: `overall_ipc`, `scene_ipc`, `gameplay_ipc` and `gameplay_frame_ipc` (one value per gameplay frame). It then adds `pmon_total` and `pmon_gameplay`, each with IPC, event totals, the share of cycles in each class as `cycle_percent`, the classification's `coverage_percent`, I/D hit ratios and derived latencies. The latencies are cycles per I-miss (IFETCH_WAIT less two refill clocks per BRANCH_REDIRECT) and per D-miss, line-read service cycles, and uncached wait per access. The raw totals and per-interval values are kept under `result.pmon`.

The classification assigns every clock to exactly one class, the first rule that matches (an exclusive CPI stack, reported as cycle shares). A clock that retires an instruction is `retire`. A clock without a retirement is attributed to the stall that removed an instruction from that retirement slot of the six-stage core: a memory-stage hold one clock earlier, an execute-stage stall two clocks earlier, or execute starved by fetch three clocks earlier. Delays are counted in samples of the registered event vector.

| Class | Rule |
| --- | --- |
| `retire` | INSTRET (an instruction retired) |
| `divide` | MULDIV_HOLD two clocks earlier |
| `uncached_wait` | UNCACHED_WAIT one clock earlier: an accepted framebuffer or MMIO access awaiting its response |
| `dmiss_wait` | DATA_HOLD one clock earlier otherwise: a cacheable access awaiting its D-cache response |
| `load_use` | LOAD_USE_HOLD two clocks earlier |
| `mul_use` | MUL_USE_HOLD two clocks earlier |
| `data_admission` | DATA_ADMISSION_HOLD two clocks earlier |
| `serialize` | SYSTEM_SERIALIZE_HOLD two clocks earlier |
| `ifetch_wait` | IFETCH_WAIT three clocks earlier, including the refill bubbles after a taken branch or jump |
| `halted` | DEBUG_HALTED |
| `other` | none of the above; this is the unattributed remainder |

Coverage is 100% minus the `other` share. The priority resolves the event overlaps: UNCACHED_WAIT is a subset of DATA_HOLD, and a retiring clock never counts as a stall. Occurrence events such as accesses, misses, refills and line traffic, and the memory-side cycle events MEM_READ_SERVICE, MEM_BACKPRESSURE and MEM_MASTER_WAIT, overlap the core wait classes. They are reported as totals, never added into the classification. The rules use only PMON events. The unattributed remainder holds the issue clock of each divide, serialized SYSTEM commits, and traps.
