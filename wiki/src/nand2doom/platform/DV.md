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
through their public ports. The software requests a framebuffer swap after
drawing, waits for it, and copies the displayed bank back into the back bank
through the read-only front view, as the Doom platform does. The UART
framebuffer Peek and Poke therefore address the back bank, which equals the
displayed image, and the poked bytes stay invisible in the displayed frame.
The target requires I/D cache hits and misses, checks all 64,000 framebuffer
bytes, and computes CRC-32 over one actual 800x525 RGB444 frame. After the
authorized UART framebuffer Poke, seed 36 expects framebuffer write-stream
CRC `0x8f603e6e` and displayed-frame CRC `0xc1e70079` (the unpoked image).

## Video-control decode target

Target `n2d_video_control`, seed 37, preloads a 14-instruction program into
the integrated system and checks the architectural trap observation: a front
view read at `0x1002_0000` retires without a trap, a store there is a store
access fault, a byte store to video control `0x2000_1009` (no byte lane 0) is
a store access fault and requests no swap, and one word write of 3 to
`0x2000_1008` sets swap pending and swaps the front bank at the next vertical
blank. It is bounded to 1,000,000 clocks.

## Serial-load target

Target `n2d_c_runtime_system`, seed 35, disables preload and sends the same
manifest in real UART Load packets. It retains maintenance-error timeout,
debug exclusion, automatic retry, coherent signature Peek, and Poke/readback.
It also injects and checks the same physical/UART event sequence and
framebuffer result. Actual
frame geometry remains in the fast target so serial transport cost is not
multiplied by another complete raster.

Both targets use Verilator 5.052, are warning-fatal and bounded to 2,400,000
execution clocks with a 480-second wall timeout; the software waits up to one
raster for its framebuffer swap. Generated images and logs stay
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

| Target | Memory backend | Framebuffer geometry |
| --- | --- | --- |
| `n2d_perf_fast` | `n2d_integrated_system`: the arbiter plus the fast line model, three-cycle latency | full width (DE2-115) |
| `n2d_perf_sdram` | `n2d_sdram_system`: the product `n2d_memory_controller` (arbiter plus `n2d_sdram_controller`) driving `n2d_sdram_device_model` | full width (DE2-115) |
| `n2d_perf_fast_half`, `n2d_perf_sdram_half` | as above | half width (DE10-Lite), selected by the `N2D_PERF_HALF_WIDTH` define |

Both geometries run the same Doom image with the same CPU timing; the
full-width targets are the IPC measurement. The pinned first-scene CRCs are
framebuffer `9da80229` and VGA `516470a8` at full width, and framebuffer
`78ddab35` and VGA `98f7169b` at half width, where the framebuffer CRC covers
the 320x200 image with each stored pixel doubled.

A frame ends at a framebuffer bank swap. The harness shadows both banks as
displayed 320x200 index images: each observed framebuffer write goes to the
bank opposite `framebuffer_front_bank_o`, and a half-width write fills both
source pixels of an even-x byte. At each swap it reports the frame with the
CRC of the new front bank, the cycles from the swap request to the swap
(`wait`, what a blocking wait at frame end would spend) and the cycles the
software actually spent polling the swap status (`spin`). The first scene is
taken once the scene marker has been seen, no swap is requested or pending,
and the front bank is fully written. A framebuffer write accepted while a swap
is requested or pending ends the run with status `write-while-swap-pending`:
the software must not draw before the swap completes.

`n2d_sdram_device_model` is a cycle-level x16 SDRAM with the same command semantics as the controller pin-contract model:
- The mode register must select burst length eight, sequential, CAS latency two.
- READ returns eight beats; the controller samples beat k on the (1+k)th edge after READ.
- WRITE takes eight beats, each with its own DQM byte mask.
- Each bank tracks one open row; PRECHARGE closes one bank or all banks.
- Command spacing, burst interruption, DQ turnaround and row-state violations are fatal.

Its storage is indexed by byte address `[25:1]` and it inverts the controller's bank map from the [memory MAS](../memory/MAS.md#sdram-controller), so preload and line traffic agree. As on the board, `n2d_sdram_system` holds the system in reset until SDRAM initialization completes. In the harness trace, a line read takes the controller's closed-bank, row-hit or row-miss read service (10, 9 or 11 clocks) plus one arbiter handoff cycle.

`src/nand2doom/tools/n2d_perf.py` builds or reuses the image, compiles the target for `--backend` and `--geometry` (`full` by default, or `half`), runs it, and writes `report.txt`, `summary.json` and VGA PPM and PNG images below `workdir/perf/<backend>/` (`workdir/perf/<backend>-half/` at half width). The summary reports scene and gameplay IPC, cycles per gameplay frame, frames per second at 25 MHz, cache hit ratios and simulation speed. `--variant` selects `deterministic` (the default), `production` or the explicit `render-verification` correctness workload. Ordinary deterministic performance retains its instruction-count clock and game loop; firmware changes can change the game tics rendered at a given frame ordinal. Production uses real time. The tool rejects a manifest for another variant. `summary.json` records `image_variant`, `performance_workload` and the observed CRC `oracle`. Verification throughput is labeled `verification_fps_at_25mhz` and must not be presented as ordinary performance or physical FPS. Legacy `--check-pins` checks only the exact reference binary `b00113ee9f38aec8cfdeb1d6d24df4784a331c41b05c7d1391a6c8c36b750b98`, its reference ELF and full-width, no-input configuration; incompatible images fail before compilation. Because the pinned scene and gameplay CRCs describe a run with no injected input, argument parsing rejects `--check-pins` combined with `--input`, `--fst` or more than two gameplay frames with a usage error (exit status 2) before any build. `--expect-scene-crc` and `--expect-scene-vga-crc` check one scene pair explicitly, for either variant. `--input EVENT` (repeatable, at most eight, the input FIFO depth) queues Set-2 events with UART Input packets between Reset-PC and Resume, so Doom consumes them on its first tics. `--trace-cycles START:END` writes a text trace of retirements, cache events and line-request and response traffic. `--stream` writes `stream.bin.gz`, a compact binary memory stream for offline cache studies: every retired load and store with its address, byte mask, PC and data, every accepted I-cache request that moves to a new 16-byte line, D- and I-cache miss events, I- and D-side line requests and responses, and each completed framebuffer bank swap, with the cycle relative to resume and the low 16 bits of the retired-instruction count, which is valid on load and store records. The record layout is documented in `n2d_perf_tb.sv`; the stream starts at the first-scene marker unless `--stream-start CYCLES` is given. The [cache study](../performance-roadmap.md#cache-study) converts it to the [shared cache model](../../../tools/cache-model/SPEC.md) trace format. `--fst START:END` builds the full-width FST variant of the backend, `n2d_perf_fast_fst` or `n2d_perf_sdram_fst`, and writes `window.fst`. Tracing starts with `$dumpvars` on the first sampled cycle at or after START, for every signal below the system under test, and an FST run ends at the first sampled cycle at or after END. A run that ends before the window opens fails with status `fst-window-not-reached`. This Verilator does not act on `$dumpon` or `$dumpoff`, so the window is bounded by when tracing starts and when the run ends. The file's value-change blocks then cover exactly that window; a 500-cycle window is about 60 kB. The harness captures the VGA raster that follows the first scene, and one more for each requested gameplay frame. Each raster is reported with its CRC and written as `doom-scene-vga.ppm` or `doom-frame-NNN-vga.ppm`. The harness runs about 30,000 cycles per second on a loaded 4-core host. Its purpose is RTL performance measurement; it does not replace the cocotb functional gate.

`--game-state` resolves `gametic`, local `maketic`, `ticdup`, `leveltime`,
`prndindex`, `rndindex` and `fuzzpos` from the selected ELF with `nm -S`. The
native harness reconstructs each word only from successful retired stores,
including byte-masked BSS initialization, and fails if a reported word has
unobserved bytes. `state` records at scene completion and every frame boundary
are retained under `result.states`. This is passive architectural evidence,
not a peek of cached backing SDRAM. Resolve symbols separately for every ELF
when comparing copy-based and direct-framebuffer firmware.

Legacy deterministic-image CRC pins (reference image only):

| Frame | Framebuffer CRC | VGA raster CRC |
| --- | --- | --- |
| First completed scene | `9da80229` | `516470a8` |
| Gameplay frame 1 | `53dfbd59` | `d4cec909` |
| Gameplay frame 2 | `a4c3aa79` | `855eb305` |

These pins were produced identically by the FSM core on the fast and SDRAM backends, by the burst/open-row SDRAM controller, and by the six-stage pipelined core.

The canonical no-input correctness command is:

```sh
python3 src/nand2doom/tools/n2d_perf.py --variant render-verification --backend fast --geometry full --frames 2
```

This mode writes to `workdir/perf/<backend>-render-verification/` by default
and automatically enables state-qualified pin checks and passive state
observations. It rejects input events, other frame counts
and FST windows. [The render oracle fixture](../../../../src/nand2doom/dv/software/render_oracle.json)
owns the baseline-proven scene/two-gameplay states, framebuffer/VGA CRCs, raw
pixel SHA-256 hashes and exact differential image/source provenance. Every
seven-word state must match; every raw indexed framebuffer and emitted VGA PPM
must match. Traps, pending-swap writes and incomplete runs fail. Compiled ELF
symbols identify `G_Ticker`, `D_Display` and typed `singletics`; retired PC and
byte-masked store witnesses require enabled mode, two startup ticker calls
before the first display, then exactly one ticker call per subsequent display.
Source/define hashes, ELF bytes and the identity embedded in the loaded binary
must match the capture manifest; reused images with stale sources fail closed.
The full fixture's original comparison excludes the later #166 SDRAM correction.
For DE10-Lite, select `--geometry half`: the
[half fixture](../../../../src/nand2doom/dv/software/render_oracle_half.json)
references the unchanged full fixture for all states and provenance, and owns
only independently projected pixel hashes and CRCs. Both geometries require a
matching reported geometry and an explicit zero swap-guard count. Missing
witnesses fail. This proves rendering, not physical or input behavior.

The standalone [projection checker](../../../../src/nand2doom/tools/n2d_render_projection.py)
first verifies all six archived full baseline images against the full fixture,
duplicates each even logical framebuffer column and each first VGA pixel pair
within a four-pixel group, and reconstructs black raster blanking for RGB444
CRC checks. It verifies the tracked half expectations before reading candidate
pixels; candidate output never supplies expected values. Reproduce and compare:

```sh
python3 src/nand2doom/tools/n2d_render_projection.py --baseline workdir/reference-full --output workdir/projected-half --candidate workdir/perf/fast-half-render-verification
```

The baseline directory must contain the independently archived full reference
bytes named and hashed by the full fixture. Output must be a fresh directory;
the checker has no pin-update operation. Legacy deterministic pins remain
full-width only. Canonical
correctness uses this explicit workload; ordinary timing-faithful performance
and the historical legacy pins remain separate.

The harness includes write-buffer occupied and blocked-miss clocks (94/95),
which overlap the cycle stack and are never added to it. It also counts every supported PMON event from the core's registered per-ID event vector, `u_system.pmon_events` (see [core HAS](../core/HAS.md#performance-monitor)). It needs no firmware support and uses no core state encodings. `report.txt` gets one `pmon` line (event totals), one `cycles` line (cycle classes) and one `split` line ([stall split](#stall-split)) for the whole run (`scope=total`) and for each interval between consecutive bank swaps (`scope=frame` or `scope=gameplay`). These are the same intervals used for cycles per frame.

A final `swap` line reports the geometry, swap count, total `wait` and `spin` cycles and guard violations; the summary adds `swap_wait_cycles_per_frame` and `swap_spin_cycles_per_frame` for gameplay frames, and a guard violation is a check failure. `summary.json` leads with IPC: `overall_ipc`, `scene_ipc`, `gameplay_ipc` and `gameplay_frame_ipc` (one value per gameplay frame). It then adds `pmon_total` and `pmon_gameplay`, each with IPC, event totals, the share of cycles in each class as `cycle_percent`, the classification's `coverage_percent`, the `stall_split`, I/D hit ratios and derived latencies. The latencies are cycles per I-miss (IFETCH_WAIT less two refill clocks per BRANCH_REDIRECT) and per D-miss, line-read service cycles, and uncached wait per access. The raw totals and per-interval values are kept under `result.pmon`.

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

### Stall split

The two largest gameplay stall classes are split into root causes. Every `ifetch_wait` or `dmiss_wait` clock counts in exactly one split class, read from the same delayed event sample as its parent rule. The harness writes a `split` line after each `cycles` line. `summary.json` reports each parent under `stall_split` with each class's cycles, share of all cycles and share of the parent. The self-check requires each split to sum exactly to its parent class in the total and in every interval; a mismatch is a check failure.

| Class | Rule (first match) |
| --- | --- |
| `ifetch_predict` | IFETCH_PREDICT_BUBBLE (83): the one refill clock of a correct prediction |
| `ifetch_mispredict` | IFETCH_MISPREDICT_REFILL (84): the two refill clocks of a mispredict |
| `ifetch_redirect` | IFETCH_REDIRECT_REFILL (85): trap, MRET or resume refill |
| `ifetch_miss` | IFETCH_SUPPLY_WAIT (86): fetch owed or not accepted, i.e. an I-cache miss or fill |
| `ifetch_other` | none of these: no fetch owed or presented |
| `dmiss_service` | MEM_OWNER_DATA_READ (88): the D-cache's own demand line read, from acceptance through the response (SDRAM activate, column and burst) |
| `dmiss_fetch` | MEM_OWNER_FETCH (87): queued behind an I-cache line read |
| `dmiss_prefetch` | MEM_OWNER_DATA_PREFETCH (89): queued behind the D-cache's next-line prefetch |
| `dmiss_writeback` | MEM_OWNER_DATA_WRITE (90): queued behind a D-cache line write (victim writeback) |
| `dmiss_debug` | MEM_OWNER_DEBUG (91): queued behind the debug master |
| `dmiss_refresh` | MEM_BACKPRESSURE (33): the SDRAM controller refuses a request only for refresh (and initialization) |
| `dmiss_cache` | none of these: D-cache lookup, miss-to-request and install-to-response clocks with memory idle |

The framebuffer is on-chip, so no framebuffer traffic can queue a D-miss; framebuffer stores are `uncached_wait`. The fast backend has no refresh, so `dmiss_refresh` is zero there.
