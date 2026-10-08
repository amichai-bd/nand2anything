# nand2doom software verification plan

## Image-build contract

Builder unit tests verify explicit RV32IM/ILP32 freestanding flags,
non-mutating planning, and output confinement. The integration test invokes the
installed GNU cross-toolchain, records its version, and consumes the manifest
and binary it produced. Generated ELF, binary, map, objects, and manifests
remain under `workdir/`.

## Compiled-C integration contract

Target `n2d_c_runtime_system`, deterministic seed 35, runs at 25 MHz with a
1,600,000-cycle execution bound. It must:

1. serialize every image word in groups of at most eight through real UART
   `LOAD` packets and require an acknowledged response for every group;
2. issue reset-PC and resume through the same wire protocol, with no backdoor
   memory preload;
3. observe trap-free retirement and hit and miss activity in both caches;
4. observe accepted writes to every byte of the real framebuffer port and
   compare CRC-32 with the independent `(3*x + 5*y) & 0xff` model;
5. see the completion store, request UART halt, and wait for precise cache
   maintenance; and
6. peek the first eight signature words through UART and compare call/stack, multiply,
   divide, remainder, byte-exact odd-sized copied data, odd-sized cleared BSS,
   adjacent guards, and heap results;
7. inject a no-side-effect D-cache writeback error, require Halt timeout and a
   rejected Peek with no debug memory request, then clear the fault and prove
   automatic maintenance retry, successful Halt, and coherent Peek recovery; and
8. consume identical serialized make/release pairs from physical PS/2 and UART
   injection through one translator, reflect their digest in the ninth
   signature word while retaining the first-make framebuffer effect, validate
   identity and tick in word ten, and prove UART Poke plus Peek readback.

The faster `n2d_integrated_system` target uses the exact same manifest and
execution path but preloads SDRAM only while reset is asserted. It additionally
checks one complete displayed VGA-frame CRC. The
[platform DV plan](../platform/DV.md) owns those integrated checks.

The test fails on a UART status error, trap, timeout, missing framebuffer byte,
CRC difference, incomplete cache activity, or signature difference. The log
records image size and digest, compiler version, retirement count, CRC, cache
events, simulator version, seed, and bound.

The fast SDRAM model is used because this is a software/platform behavioral
test. Pin-level SDRAM timing remains independently covered by the memory DV
plan; the DE10-Lite Quartus issue owns FPGA fitting and timing evidence.

## Doom keyboard map

[test_n2d_doom_keymap.py](../../../../src/nand2doom/tools/tests/test_n2d_doom_keymap.py)
compiles the production `keymap.h` with the host C compiler and the
`doomkeys.h` of the vendored engine archive (SHA-256 checked) and probes all
1,024 ten-bit events. The oracle takes Doom key values from that header and
printable Set-2 codes from the common JTAG keyboard host's independent table.
It checks break events equal their make, every local-control action maps, the
named Y/N/Tab/weapon bindings, and that E0 multimedia keys are not letters.

Gameplay consumption uses the native harness's `--input` events, queued in
the input FIFO before Resume and consumed on Doom's first tic. `--input 0x016`
(`1` held) must produce the `DG_GetKey` marker `0xd00d3931` and the ticcmd
button marker `0xd00d4008` (weapon change), then switch to the fist in
gameplay; existing input goldens remain scoped to their original firmware and
script. The no-input render-verification oracle does not approve these goldens.
`1`, Escape, Up, Enter and `y`
(`0x016 0x076 0x275 0x05a 0x035`) must produce the five key markers
(`0xd00d3931`, `391b`, `39ad`, `390d`, `3979`), with Up wrapping the main menu
to Quit Game, then the engine's `exit(0)` marker `0xd00de000` from the
confirmed quit prompt. A run without input must pass the pinned first-scene
CRCs.

## Focused Doom firmware clock

`n2d_doom_clock`, seed 67, compiles the production helper and callbacks as
RV32IM/ILP32 at `-Os` and executes them on the product `n2d_rv32im_core` using
the existing public instruction/data-port runner. Its bound is 300,000 cycles
and 90 seconds wall time, with assertions and warnings fatal. Timestamp input
is a verification-only C function selected by `N2D_CLOCK_TRACE`, not a forced
RTL counter or billions of simulated clocks. The probe's memory starts from
the compiled image; software publishes actual results at `0x8000`. Terminal
ebreak is the only allowed trap. The generated image, digest/compiler manifest,
and `observed.json` remain under the target's `workdir/` tree.

[`clock_vectors.py`](../../../../src/nand2doom/dv/software/clock_vectors.py)
owns absolute-cycle traces and an independent Python integer-division oracle.
Coverage includes nonzero initialization, zero elapsed queries, 24,999/25,000
cycles, repeated fractional samples, hardware-zero crossing, >172 seconds,
repeated legal wraps, `UINT32_MAX` deltas with saved fraction, and intentional
millisecond rollover. The latter seeds a valid accumulator state with a known
absolute age near 2^32 milliseconds, avoiding 25,000 counter periods on RTL.
The old fixed-origin formula must agree before a full period and fail at that
period. Runtime vectors execute real initialization/query/sleep callbacks,
including zero sleep, fractional start, hardware wrap, and a 172-second sleep
split into chunks; both elapsed results and exact timestamp-read counts are
checked against absolute durations rounded up to the supplied sampling step.

The project host unit test compiles the identical C probe as a shared library
and checks every result against that oracle. Target configuration tests prove
reuse of the existing product core source closure and deterministic limits.
These tests prove arithmetic under legal sampling gaps, not recovery of
unobservable missed periods. Compatibility gates remain the UART-loaded C
runtime, manifest-preloaded integrated system, loader/build unit tests, and
the complete opt-in Doom gate below.

## Actual Doom selectable gate

`n2d_doom_system`, seed 37, stays outside the normal fast regression. It
rebuilds the pinned engine/WAD manifest of the real-time production image,
preloads its two sparse segments only
while reset is asserted, and runs the product CPU/cache/device path. Acceptance
requires trap-free boot, the runtime/TLS self-check, an engine boot marker, all
64,000 framebuffer bytes, an explicit `D_Display` completed-scene marker after
the final normal update or the completed melt wipe, a pinned recognizable-scene
CRC and artifact, committed-palette VGA RGB evidence, and cache activity. An
intermediate wipe frame is not acceptance. With unified input,
the final gate sends one real PS/2 make/release pair and the equivalent UART
`CMD_INPUT` pair. Each make must produce a non-zero Doom gameplay ticcmd; the
test then sends release before waiting for the player update, requires break
consumption, and checks the resulting player angle. Waiting for a player update
before releasing is invalid: the slow renderer can let additional turn commands
queue, and those earlier turns must not satisfy the following transport's check.
The physical-input frame must complete with exactly one turn before UART
baselines are established. The later UART frame must complete with exactly two
turns and differ from that settled physical frame. No extra angle updates are
accepted. The pinned Freedoom E1M1 player starts at angle zero; Doom's initial
slow right-turn command is -320, applied at 16-bit angle scale. Thus the upper
12-bit angle observations must be exactly `fec`, then `fd8` (20 units per turn
modulo 4096). Both transports still require make, nonzero command, consumed
release, and independently attributable player change.

UART release is event-triggered, rather than waiting for a polled TURN marker.
Before MAKE injection, the passive ledger synchronizes to a fresh retired
`BuildNewTic` entry; preparation may begin mid-invocation, but those partial
seams and counter publications remain recorded and cannot count as a complete
input construction. The actual fresh production ELF and bin bind instruction
bytes, unique symbols, call destinations/link values, and `I_StartTic`'s
tailjump to `I_GetEvent`. Successful public retired loads must have full word
masks, the exact MMIO address, destination register and returned value; control
returns must reach the bound caller. STATUS qualification includes receiver
enable, FIFO count and consistent ready/empty/full flags, and rejects reserved
or error bits. DATA includes the valid bit and exact extended make/break code.

In the invocation that consumes MAKE, the observer requires a later EMPTY
STATUS, zero result, `DG_GetKey` return, and `I_GetEvent` return to the bound
`BuildNewTic` post-input instruction. This complete chain latches an event,
including when it occurs before waiter registration. After the MAKE UART
transaction's ACK completes, the test awaits that event directly with the
original observation bound, then crosses the next rising edge before starting
the complete BREAK packet at a writable falling edge. The MAKE boundary uses
the same synchronization. A falling edge immediately after a ReadOnly event
still carries the retirement's cycle count; explicit rising-then-falling
synchronization requires the driver tick to be strictly greater than the
witnessed boundary or chain/ACK ticks. MAKE ACK, EMPTY retirement, chain completion, release
start and BREAK ACK timestamps are retained separately. The original store and
trap checks remain concurrent during send/ACK; commands cannot overlap.

The next identified invocation must consume BREAK in slot `m+1`, immediately
after MAKE slot `m`. Keyup exits `I_GetEvent` directly: its exact BREAK DATA,
marker and `DG_GetKey` return qualify this path, rather than a MAKE-style EMPTY
chain. Both invocations require the actual `D_ProcessEvents` and
`G_BuildTiccmd` callbacks, unchanged slot argument, successful slot publication,
one MAKE TURN and a neutral BREAK command. Aborted input construction,
intervening construction, missing BREAK, extra TURN or malformed witness fails.
The ledger uses the full initialized counter history described below, including
nonzero slots and neutral invocations; it never rebases phase counts to zero.
Architectural returned values and slot witnesses establish realized behavior.
No enqueue-to-device-sampling margin is inferred from ACK or retirement timing.
The passive retirement observer starts before initial CPU resume and resolves
the exact ELF's unique aligned four-byte BSS symbols `gametic`, `maketic`, and
`ticdup`. It reconstructs startup byte stores using their already shifted lane
masks and values; unknown bytes never count as zero. Only successful valid
architectural memory-store retirements count, in strictly increasing retirement
order, including repeated equal stores and contiguous valid cycles. Once each
word is initialized, counter stores must be aligned/full-width, nonnegative,
and advance by zero or one; `gametic <= maketic` and `ticdup == 1` are required.

At each consumed break, the same observer snapshots `maketic = m`. The pinned
single-player `BuildNewTic` processes key release before constructing slot m;
without further input this slot is neutral. The phase barrier requires both
`maketic >= m+1` (slot published) and `gametic >= m+1` (slot applied). Thus all
earlier turn commands and a post-break neutral command have run before UART
stimulus or final frame acceptance. Comparisons are non-modular in this short
bounded run; counter wrap is a failure. Each accepted frame must START after
its phase's angle, consumed break, and neutral barrier. The cumulative angle
sequence is never cleared and remains checked through final halt/VGA capture.

Cycle and IPC measurement of the same image uses the
[native performance harness](../platform/DV.md#native-performance-harness), not this gate.

Target `n2d_doom_observer`, seed 67, tests the actual public-port monitor with
byte initialization, contiguous valid stores, repeated equal values, and
invalid/trapping/non-memory cases in at most 128 cycles and 30 seconds. Its
verification-only fixture also drives successful load/control retirements
through the actual ordered dispatcher, with nonzero MAKE/BREAK slots, the
latched MAKE chain, direct BREAK return and a falling-edge stimulus driver.
An independent posedge-driven counter, synchronously reset before stimulus,
and a UART pin echo additionally check
same-cycle ReadOnly wakeups: the old falling-edge-only driver must fail strict
cycle ordering, while the next rising-then-falling driver succeeds for already
latched and pending events, including a MAKE ACK arriving after the release
event. The corrected driver performs a real pin write in its writable phase.
These independent synthetic records qualify observation and scheduling; they
are not execution of Doom or proof of UART wire timing. The same target ends,
as the Doom gate does, by stopping monitors suspended in a two-trigger
`First`, on a plain edge, already finished and the unarmed retirement observer
through the shared `stop_monitors` helper, which awaits each cancellation
before the test returns: cocotb's test shutdown cancels every still-scheduled
task a second time, and a coroutine suspended in `First` then continues
running, which cocotb reports as a `RuntimeError`. Returning with monitors
only cancelled fails this fixture the same way. The
[input ledger](../../../../src/nand2doom/dv/software/input_witness.py) binds the
actual image at production-gate startup. Focused
[ledger negatives](../../../../src/nand2doom/tools/tests/test_input_witness.py)
and [dispatcher host tests](../../../../src/nand2doom/tools/tests/test_gameplay_retirement_dispatch.py)
precede the canonical production-input run. Host
unit tests reject unknown initialization, malformed symbols/masks, counter
resets/jumps, stale player witnesses, pre-barrier frame starts, and extra turns.
Logs record timestamped marker/angle and completed-frame CRC sequences alongside
load/execution cycles, retirements, hashes,
CRCs, seed, and Verilator version. Boot through the first completed scene has a
200-million-cycle bound and the complete test has a 28,800-second (8-hour)
wall bound. The cocotb gate runs at roughly 9,000 to 15,000 cycles per second
on a shared 4-core development host, where a complete passing run of about
218 million cycles takes about 6 hours. The wall bound leaves margin for host
load while keeping the run finite; the cycle bounds, not wall time, define
functional acceptance.
Each later input/state/frame observation has its own 50-million-cycle bound.
The scene bound is based on measured full initialization reaching the renderer
after 90 million cycles; the separate bounds preserve finite failures while
covering a complete software-rendered frame and post-input frame on the
cycle-accurate CPU.
The first completed-scene VGA raster is also written as a disposable binary PPM
below `workdir/cocotb/n2d_doom_system/` for recognizable-frame inspection;
the artifact is evidence, never checked-in source.
The post-input indexed frame and VGA raster are captured, and their observed
CRCs and spatial statistics are reported, before the sanity assertions, so a
failing run retains inspectable image evidence rather than only counts.
The deterministic seed-37 completed scene is pinned to indexed-frame CRC
`9da80229` and VGA-raster CRC `516470a8`; the spatial gates additionally require
at least 102,400 nonblack visible pixels across at least 320 rows. These
initial scene pins precede all input and are independent of the input sequence.

Gameplay after the injected turns is accepted on playability, by owner
decision, not on exact pixels. The gate keeps the real-time production image,
and its input arrives at a test-bench cycle, so the game tic at which a turn
lands and the tic of the final capture depend on CPU timing: any correct
performance change moves the post-input pixel CRCs even though rendering is
unchanged. The gate therefore requires, after both transports, exactly the
two expected angles with their consumed breaks and neutral barriers, the
settled UART frame differing from the settled physical frame and from every
earlier completed frame, the final VGA raster differing from the committed
scene raster, and a sane settled frame: at least 64 distinct palette indices,
32,000 nonblack indexed pixels on at least 160 rows, and at least 48 RGB444
colors, 102,400 nonblack visible pixels on at least 320 rows in its VGA
raster. The bounds derive from the retained passing and bit-identical
faster-run evidence (129 to 136 indices, about 58,000 nonblack pixels on all
200 rows; 96 VGA colors, 210,228 nonblack visible pixels on all 400 rows);
every bound is at most 80% of the lowest observed value, so a blank,
single-color, letterboxed or half-drawn frame fails while legitimate timing
drift passes. The observed
gameplay CRCs remain logged evidence, never expectations. The ordinary
deterministic image defines an instruction-count time policy; it does not
guarantee identical game state or frame ordinals across execution schedules.
The separate no-input
[native rendering oracle](../platform/DV.md#native-performance-harness)
requires matching game state and raw pixels in explicit render-verification
mode. It does not replace this production input gate.
Cache acceptance latches the presence of at least one instruction hit, one
instruction miss, one data hit, and one data miss; it does not count every
per-access pulse in Python during this long simulation. Every monitor is
stopped through `stop_monitors` before the test returns, so the long run ends
with exactly one cancellation per task.

## Coherent capture

The production C helper is shared by the real Doom adapter, host-compiled probe,
RV32IM core probe and real-MMIO UART/cache fixture. Tests do not substitute a
second handshake algorithm. Host vectors use independent fake video/time devices
and expected state/error/ready observations: ordinary empty/title paths, unknown
initial palette, delayed and immediate commits, serialized uploads, clean repeated
captures, duplicate/exhausted IDs, pending-wait cancellation, preparing/parked
request replacement, mandatory zero release after error, bank mismatch, commit/raster
failure bounds and wrapping counters. The compiler treats local warnings as errors.

`n2d_capture`, seed 68, executes that exact C probe on the existing public-port
RV32IM core runner, checking 117 result words and allowing only terminal ebreak.
Its bounds are 1,500,000 cycles/200 seconds; the probe compiles `-Os` RV32IM/ILP32.
The host variant and exact scene-adaptation checks live in
[`test_capture_helper.py`](../../../../src/nand2doom/tools/tests/test_capture_helper.py).

`n2d_capture_system`, seed 68, uses the existing integrated product core/caches,
UART endpoint and real-geometry video, with fast simulation SDRAM. Its small
renderer links production `capture.c` and `clock.c`; like the Doom platform it
draws each frame into the back framebuffer bank, requests the swap, waits for
it and copies the displayed bank back through the front view before the
capture seam. It loads the executable via
physical UART pins, warms the cached mailbox, requests/cancels during partial
frame writes, and performs two subsequent captures through production
`n2d_capture.Capture` and the same production `n2d_uart.Client`. Each capture
negotiates the bulk capability before Halt (cached on a reused Client), then
reads sixteen framebuffer blocks (15x4096+2560) and one 1024-byte SDRAM shadow
block through maintained Halt, compares every byte
to independent `(3*x+5*y+frame)&255` / `(13*index+frame)&4095` models, rechecks the
header, compares every public RGB and sync sample over 800x525 clocks including
borders and scaling, and verifies release plus a new clock generation. Bounds
are 62,500,000 cycles/3600 seconds. No product RTL or internal-array observation
is introduced. Existing UART-loaded C runtime coverage continues to own failed
Halt/no-debug-access and dirty-cache writeback error/retry behavior.

The fixture uses cocotb 2.1 `bridge`/`resume` to run the synchronous host: all
pin access, raw byte reception, simulated clock and sleeps stay on the scheduler
thread. The adapter neither decodes responses nor implements a second capture
algorithm. At the production host's release-write boundary, an observer compares
its captured bytes and the full public raster while Halt remains asserted. The
observer does not issue mailbox commands. The production host owns header
validation, request, READY polling, payload validation and release acknowledgement.
Handwritten setup traffic owns only fixture load and partial-frame cancellation.

[`test_n2d_capture.py`](../../../../src/nand2doom/tools/tests/test_n2d_capture.py)
uses a fragmenting byte transport around the unchanged production Client. It
checks snapshot ordering/counts, request-only writes, initialization/identity,
foreign and exhausted IDs, sample-generation progress, partial/mismatched READY,
header/palette corruption, poisoned transport with no cleanup, and healthy
budget abort with verified release. CLI planning must remain standard-library
only and nonmutating on Linux and native Windows. Raw artifacts/provenance are
separate from the already delivered offline decoder.

Host release negatives inject a same-image reset both before the release write
and after release Resume, including a later acknowledgement poll. They require
no subsequent command after the complete invalid header, no successful raw
files/provenance, and unknown continuity. Controls cover u32 generation wrap,
pre-acceptance deadline cancellation and poisoned responses throughout release.
CLI negatives cover non-directory workdir/nested ancestors, existing outputs,
valid/broken symlinks and a symlink workdir root in both dry-run and live entry;
they assert no mkdir, write, serial opener or ancestor replacement. A missing
directory hierarchy remains a valid nonmutating plan.

Bulk host negatives retain these original controls and inject bad CRC, sequence,
address, length, checked error status, truncation, missing response and short
write at each of the 17 blocks. No command follows poison; no failed block prefix
is accepted. Old/incompatible endpoints must fail after Ping/capability only.
Deadline cases reserve the whole fixed timeout, discard a validated but late
block, and preserve healthy cleanup between 105 and 120 seconds. A 16ms response
latency plus 1Mbaud byte model and sequence-wrap controls are host evidence only.

After focused tests, run the exact-head complete opt-in Doom gate described
above once, preserving the scene pins, the two-turn playability checks,
neutral barriers, both transports, cache acceptance and public raster checks.
Physical capture and curated media are separately owned by the firstmate and
are not inferred from these tests.

The compiled capture-helper probe requires an accepted sequence in PREPARING
before acquisition, and requires that same acquired sequence before observing
READY, including a request injected during scene service after the platform
seam. The platform acquires through this helper hook, so a request arriving
at the completed-scene seam cannot bypass front-to-back preparation.

## Register-resident drawer equivalence

The [drawer rewrite](MAS.md#register-resident-drawers) must preserve every
pixel and game state. `test_n2d_doom.py` checks the pinned active upstream
seams, idempotence, and rejection of modified or partial rewrites.

The existing host harness compares 20,000 seeded columns and 20,000 valid,
nonempty spans directly against pinned upstream. Upstream span do/while
semantics assume nonempty input: empty or negative spans must never be passed
to that oracle. A separate independent scalar form of the prior maintained
main contract checks 6,804 boundary cases, including nonpositive counts with
no writes, all remainder lengths, right/bottom edges, guard bytes, negative
and large steps, and modulo-32-bit wrapping coordinates. Changing the column
encoding shift or removing the empty-span guard must fail this test.

Whole-frame equivalence uses an instruction-independent fixed time base:
compare at least 20 gameplay frames plus scene, melt wipe, menu and automap.
Require matching tic, level time, random indices, fuzz position, mode/view
state and framebuffer CRC, with ELF-resolved wipe call witnesses. Scratch ISS
results qualify software state/pixels only, never RTL timing or admissibility;
strict load/store alignment controls are required. The native harness must
also pass the unchanged state-qualified render-verification oracle.
Production comparisons qualify the actual start/end game state before
claiming equal-work savings; matching framebuffer CRC alone is insufficient.

## Wall-loop consumer-state equivalence

`test_n2d_wall_loop.py` compares the active, unchanged pinned upstream loop
against the adaptation. A seed-370 host fixture covers 2,048 combinations of
texture tiers, masked columns, plane marking, clipped/empty columns, signed
steps, right-edge spans and zero/negative iteration counts. It compares every
texture-lookup/draw callback's wall and draw globals, clipping/plane/masked
state, final globals and framebuffer bytes. Omitting index or scale publication
must fail. Prepared-source tests reject changed upstream, missing publication,
wrong initializer, duplicate and misplaced markers and prove idempotence.

The fixture observes the callback boundary, rather than assuming a callback
can never read global state. Production callback ownership is separately
audited against pinned source. Existing valid-input drawer oracles stay
unchanged; no unsafe upstream empty-span execution is added.
Full acceptance also requires 24 fixed-time scripted gameplay frames plus
scene, wipe, menu and automap with matching CRC and all state fields, strict
alignment controls, immutable full/half native render oracles, state-qualified
production two-frame measurement and a selected twenty-frame extension.

## Persistence and visplane equivalence

[Status-bar-only persistence](MAS.md#status-bar-only-persistence) and the
[lazy visplane fill](MAS.md#lazy-visplane-fill) must not change a pixel.
`test_n2d_doom.py` covers the seams from the pinned engine archive (skipped
only when the LFS object is absent):

- the `D_Display` hook keeps the full copy unless every
  status-bar-only condition holds, the wipe step always copies everything, and
  a tree prepared with the earlier full-copy hook is upgraded to the same text;
- the visplane seam replaces exactly the two active `r_plane.c` bodies, is
  idempotent, and rejects a changed upstream body or a partial rewrite;
- a host C harness runs one seeded workload (400 frames of random
  `R_FindPlane`, `R_CheckPlane` and seg-loop `top[]` writes over stale,
  differing visplane memory) through the upstream and lazy bodies, and
  requires the same returned planes, plane fields and `top[minx..maxx]` after
  every call. The workload must exceed 1,000 creations, grows and splits.
  Dropping either gained-side fill or shortening one fill by a byte fails it.

Whole-frame equivalence compares the unpatched and patched production and
render-verification images under the same scripted input and a fixed time
base, as for the drawers below: the melt wipe, the first scene, then at least
20 status-bar gameplay frames with walking, turning and firing, plus the
automap, the menu, two smaller view sizes and the full-screen view. Every
framebuffer CRC must match, and the acquire arguments must show each path:
`viewheight` in plain gameplay, 0 for wipe, automap, menu, resize and smaller
views, and 200 in the full-screen view. The native harness then checks the
render-verification oracle on the patched image.

## Engine compiler profile acceptance

[#75](https://github.com/amichai-bd/nand2anything/issues/75) selects the
engine compiler profiles. Cheap planner/unit checks cover all `Os`/`O2`/`O3`
profiles with and without LTO, each variant's default profile, explicit
overrides including `--no-engine-lto`, local objects remaining `-Os` outside
LTO, serial LTO link options, strict local diagnostics, output confinement and
plans with no compiler/download/write side effects.

A profile change requires actual warning-free builds of every variant with the
pinned dependency digests and recorded compiler versions, successful capture
BSS/read-only-symbol checks, and:

- rendering at matching game state: the fixed-time-base ISS comparison
  ([drawer equivalence](#register-resident-drawer-equivalence)) of each
  changed variant against its previous profile must keep every framebuffer
  CRC over the melt wipe, the scene and at least 20 gameplay frames with the
  scripted walk, turn, fire, automap, menu and view-size inputs;
- the render-verification oracle on the render-verification image;
- a timing-faithful production measurement on the sdram backend recording
  cycles per frame, IPC, I-cache misses and image size against the previous
  profile. Fewer instructions or a different elapsed-time schedule alone does
  not justify CRC changes; the production gameplay frames move with real time
  and are not pinned.

Under the owner's acceptance rule for these simulation PRs (clean simulation,
no long Doom demonstrations), the profile selection does not run the
`n2d_doom_system` gate; it and physical validation stay with the board
milestone ([#126](https://github.com/amichai-bd/nand2anything/issues/126)).

Render verification resolves its call witnesses from each actual ELF before
native compilation or simulation. Optimized/LTO images that remove `G_Ticker`
or `D_Display` cannot supply that witness and fail closed. Any verification-only
retained/noinline policy for the compiler matrix needs separately identified,
symmetric correctness evidence; it must not affect production FPS images.
The default `Os` no-input proof does not approve optimized input goldens.

The [native state-qualified rendering gate](../platform/DV.md#native-performance-harness)
selects full or half geometry explicitly. Half pixels are independently projected
from the hash-pinned full baseline; both geometries retain all state, compiled
call/mode and zero swap-guard checks. This no-input verification workload does
not replace production input assertions or timing-faithful FPS measurement.
