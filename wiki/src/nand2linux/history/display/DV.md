# Linux display verification

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/display/DV.md`; describes the retained implementation (verification-only under `src/nand2linux/dv/retained/`; its obligations stay listed in `src/nand2linux/cfg/consolidation_map.json` until canonical tests prove retirement). Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

## Cheap host tier

The display decoder tests use synthetic text/font/state, independently compute
glyph bit positions and all palette values, decode the generated PNG back to
RGB bytes, and compare every active pixel. Tests reject wrong lengths, versions,
CRC, geometry, stale epochs, changed generations, invalid cursor metadata,
insufficient/reversed frame progress, missing proof flags and nonzero reserved
fields. Actual-font reference mismatch is a failure, not a fallback-font choice.
Reject modular deltas 2 and 3; accept 4 and 300, including counter wrap;
reject 301 and mutations at either acceptance boundary. Metadata tests alone
do not verify the C producer's retry behavior.
Confinement tests cover existing output, symlink leaves/ancestors, special files
and escaped paths before mutation. Help/plan never opens a serial device.

## Scheduled RTL tier

`n2l_board_clock_reset` is the small portable board boundary:50 MHz reference,
128 reference-clock budget,120 seconds,seed85. It checks12.5/25 MHz periods,
aligned rising edges and opposite SDRAM phase, common asynchronous assertion
and independent two-edge synchronized releases, including a second reset epoch.
The existing clock-only target remains available. This fixture does not model
analog PLL lock acquisition/loss or establish fitted CDC timing.

Focused targets use at most two compile jobs, one simulation, 2 million pixel
clocks and 120 seconds each, seed 85. Split scenarios across bounded targets
rather than raising limits implicitly. Public ports alone provide observations.

The initial `n2l_display` target uses the existing focused package wrapper's
UNUSEDPARAM exception only for unconsumed CPU/device declarations. It does not
relax display/fixture warnings. Its 25 MHz target clock describes the pixel
budget; the fixture drives the bus at 12.5 MHz with an explicit phase offset.
Scheduled executions retain exact source/config identities and bounded results.

`n2l_display_bus` adds the real bus response and lookup boundary, checks enabled
versus flat-disabled decode, byte lanes/sign extension, held response, host
readback, four observed frame advances and common reset. `n2l_display_age` adds
the real CPU/SoC/blocking adapter with a bounded DV instruction memory. Original
Python-supplied instruction words read CLINT time and the display witness;
the test holds an eligible Q104 load before its committing edge for20ms, then
checks retained read data, subsequent frame progress and elapsed time through
public retirement ports. Neither test executes the production C snapshot driver;
both require separately identified scheduled compilation/execution evidence.

- RAM: every byte lane, word boundary, held response, same-port read-first;
  collision-free pixel reads compare known initialized contents. Collision
  intervals during live writes are explicitly outside the pixel oracle.
- MMIO: masks, reserved/RO words, register aliases, stalls, identical consecutive
  stores, host/core exclusion, fetch faults and device-AMO rejection.
- Raster: all 800x525 coordinates, full active RGB from independently modeled
  text/font, blanking and exact sync intervals; first/last glyph/cell/row edges,
  disable/enable and reset. At least two complete frames per settings scenario.
- CDC: several CPU/pixel phases, settings written around frame start, multiple
  queued settings, active acknowledgement, frame-counter rollover, reset and
  PLL loss. No torn settings or pre-commit active report is allowed.
- Witness ownership: check the source-event-to-device-sample CDC bound below
  16.8 ms and scanout tail independently below 16.8 ms. A retained owned response
  may exceed one frame. Prove the protected earlier-anchor raster interval and
  reject pre-request/stale response substitution at the bus boundary. Exercise
  earliest/latest observations, mutations at baseline/copy/final boundaries,
  and common reset invalidation. Delta 4 is required even with short CDC delay.
- Compatibility: common raster/reset/CDC targets, existing flat and blocking
  Linux privileged/AMO/MMU/halt tests and #73 loader poison/certificates/baud
  guards. The display path must not alter N2A1 transfer pacing.

## Driver and software tier

### RAM and consecutive-frame oracles

`n2l_display_ram_read_first` uses the production RAM directly as its
top, seed85,128 CPU clocks at12.5MHz/30s; its closure lists the portable
`n2a_sync_ram` and `n2a_sdp_ram_dc` backends that the RAM composes, and every
display target that lists `n2l_display_ram.sv` lists both. The common
`common_sdp_ram_dc_1024x8` target supplies the independent-clock and
collision-masking coverage of the replica class; it does not replace this
consumer oracle. `test_display_ram.py` initializes an
independent pixel word before starting that clock. It checks each pixel lane,
all15 nonzero CPU write masks with simultaneous read returning the old word,
subsequent new data, consecutive different-address reads, write-only held
responses at the same and different addresses, and immediate read-to-reset
hold with reset-gated CPU read/write. Pixel
reads never address the word being written; cross-port collisions stay outside
the oracle. No unspecified power-up value is checked.

`n2l_display_palette_two_frames` and `n2l_display_disabled_two_frames` reuse the
existing public display fixture and `test_display.py` independent text/font
oracle. After public VSYNC alignment and a full settling frame, each compares
840000 consecutive output samples: two complete800x525 frames, including all
active pixels, blanking and sync. The enabled case uses IRGB color0x2d; disabled
RGB must remain black while sync and frame progress continue. Each retains
seed85/2M pixel clocks/120s; startup, memory initialization and settling count
toward the cap. No internal state observations or hardware changes are needed.

### Public boundary cases

`n2l_display_counter_events` uses the unmodified public fixture at seed85,
2M pixel clocks/120s. After common reset it reads counter zero while reset is
asserted and one after the first disabled frame event propagates. Public VSYNC
anchors each following frame event (35x800 pixel periods later); MMIO reads
before/after a +/-2us exclusion window require exactly one increment. Selected
points between events require hold, with enable zero and one, then a second
common reset must begin the same epoch again. These are sampled public-port
checks, not every-edge observations or a proof of metastability apertures.

Finite rollover composition uses
`display_arithmetic.py` (retired by #102)
to hash the complete production source before uniquely extracting its unsigned32
increment, next-count Gray expression and full decode generate block. The same
read bytes supply hashes and extraction; RHS expressions and decode text remain
unchanged in the simulation-only fixture, without widened intermediates.
Independent Python oracles check modular increment, per-bit Gray encoding,
one-bit Gray adjacency and prefix-parity decode, including all32 carry boundaries,
their neighbors, all32 single Gray bits, encoded successors and seed85 vectors.
Enumeration is hashed and capped without truncation. This is finite arithmetic
composition, not sequential execution of2^32 frames or exhaustive RTL proof.

The baseline and syntactically valid +2, old-count Gray, widened-carry Gray and
high-bit decode mutants must all compile. Mutants must fail the intended numeric
assertion; a compile failure is not credited. Python preparation tests reject
wrong source identity, missing/duplicate selectors, changed signedness/width,
literal/decode bounds and unsafe output paths. Actual-product enable/reset/frame
progression, fitted CDC and production-C modular acceptance remain separate.

Production-C `modular_boundary_tests` drives exact2/3/4/300/301 progress for
ordinary and two wrapping baselines, after a distinct copy witness. Held2/3
must reach the original deadline without publishing bytes;4/300 must latch READY
with exact frame fields;301 must fail EIO. Latched error/no partial byte checks
reuse the existing callback harness. The actual production header is unchanged.
Compile/runtime results are required; source presence is not a PASS claim.

`n2l_display_boundaries_7` and `n2l_display_boundaries_19` reuse the bus fixture
with pixel clocks offset 7ns and 19ns from the SoC clock. Each selects one case
from `test_display_boundaries.py`, seed85, 2M pixel clocks/120 seconds. No internal
register forcing or observations are used. Public VSYNC anchors writes 1us
before/after the output frame boundary; this margin exceeds the specified
pipeline tail and does not claim an exact internal-edge setup/hold test.

Each case holds an owned frame response while address inputs change, crosses a
frame boundary, and requires a new accepted request to replace the stale sample.
Three queued colors must publish their ordered epochs only at successive frame
commits. A common reset during a held response and fourth pending write must
invalidate valid context, clear requested/active epochs and restore disabled
settings; a fresh request must not return the old witness. Host requests remain
zero throughout the lifetime. These tests do not deliberately violate that
composition premise or claim hardware can identify an arbitrary stale value
injected outside its public request protocol. Development execution evidence
does not replace the final scoped run at the reviewed source checkpoint.

Verify resolved kernel/Buildroot configs and final artifacts include the built-in
driver, exact font, PTYs, script applet/options, devpts and one mirrored shell.
Exercise probe, font upload/readback, putcs, both scroll directions, clear,
cursor, blanking and VT switch. Snapshot tests inject mutation before/during/
after copy, repeated short reads, overlap, allocation/user-copy failure, signal,
timeout, reset and stalled raster. Export must leave display bytes, settings and
generation unchanged; output is never the mirrored PTY. A UART fallback is
reported explicitly and fails VGA acceptance.

The host C fixture `src/nand2linux/tools/tests/snapshot_production.c` includes
the actual snapshot producer header. Kernel API doubles model nonseekable_open,
mutex trylocks, ordered MMIO, console ownership, clock, sleep and user copy.
Deterministic nested callbacks cover two simultaneous opens, global acquisition
contention and latched EBUSY, same-object callback exclusion, zero reads,
immutable short reads/EOF and copy errors without reacquisition. Inject signal,
overflow, missing/reset device, mutation, stalled raster and exact deadline
boundaries, including CRC and READY publication. Delayed owned responses longer
than a frame must succeed within the five-second deadline. The independent
Python interval test rejects violated ownership/settings/generation/reset
premises; it cannot establish them in hardware. The C fixture is a decision
test, not a faithful scheduler or a measured CDC timing model.

Schedule one destination software/SoC integration run after focused gates.
Derive finite backend-specific bounds before launch; the donor simulation
budget multiplier is not adopted. Preserve the #60 compatibility shell bounds
of 200M clocks/1800 seconds for its unchanged flat profile.

## Native and physical tier

Fresh exact-source Quartus fit, warning, RAM inference and all-corner internal/
SDRAM/pixel timing are required. The pre-VGA #73 SOF is not a display image.
Only the firstmate schedules native execution and physical operations.
Destination-built firmware/kernel/DTB/ROM/SOF and all hashes precede actual
Linux commands: pwd, ls, mkdir /tmp/n2a-proof, cd, pwd, printf to proof.txt,
cat, ls -la, final fresh pwd; verify effects and prompt after each command.
Bind coherent raw display/font/state to the physical session and decode it
independently. Publish only separately reviewed memory PNG, labelled UART replay
GIF and bounded no-audio webcam still. Simulation is not physical acceptance.
