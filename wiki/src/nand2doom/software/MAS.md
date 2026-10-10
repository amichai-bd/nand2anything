# nand2doom freestanding runtime microarchitecture

## Owned source

| Path | Responsibility |
| --- | --- |
| [`crt0.S`](../../../../src/nand2doom/sw/crt0.S) | Reset stack, initialized-data copy, BSS clear, and `main` entry. |
| [`n2d_runtime.ld`](../../../../src/nand2doom/sw/n2d_runtime.ld) | SDRAM load/run addresses, heap, stack, and overlap assertions. |
| [`runtime.c`](../../../../src/nand2doom/sw/runtime.c) | Byte-exact memory primitives and a 16-byte-aligned bounded bump allocator. |
| [`n2d_pmon.h`](../../../../src/nand2doom/sw/n2d_pmon.h) | Header-only access to the machine-mode [performance monitor](../core/HAS.md#performance-monitor): event IDs, counter configuration, 64-bit reads and a stopped-group snapshot. |
| [`validation.c`](../../../../src/nand2doom/sw/validation.c) | Owned ABI, RV32M, memory, and indexed-framebuffer acceptance workload. |
| [`doom/`](../../../../src/nand2doom/sw/doom/) | Actual-Doom startup/link layout, fixed-memory WAD, platform callbacks, and fail-closed host calls. |

The runtime has no syscall surface, file descriptors, hosted libc, dynamic
linker, MMU, TLB, or implicit firmware dependency. Allocation is monotonic and
returns null on overflow or heap exhaustion; freeing is intentionally absent.
Memory helpers have ordinary freestanding C semantics and introduce no hidden
alignment requirement.

The selectable Doom image links pinned Picolibc 1.8.6 for standard C behavior,
but its host calls fail closed: no writable filesystem or operating-system
service exists. `_sbrk` exposes only the linker-bounded SDRAM heap. The engine
receives a dedicated non-cleared 16 MiB zone independently of a stack larger than 1 MiB
and the fixed WAD. `-msmall-data-limit=0`, explicit RV32IM libgcc, non-PIC code,
and disabled relaxation keep output inside the implemented ISA/address model.
The linker reserves `.tdata`/`.tbss` before BSS, startup initializes `tp` and
zeros the TLS/BSS span, and a pre-engine errno/allocator self-check publishes a
distinct failure marker rather than silently corrupting address zero.

## Engine compiler experiments

The [build specification](../../../tools/build/SPEC.md) owns the
`--engine-opt`/`--engine-lto` recipes. Each firmware variant has a default
engine profile:

| Variant | Engine profile | Why |
| --- | --- | --- |
| production, deterministic | `-O2` with engine-only LTO | Measured speed winner ([#75](https://github.com/amichai-bd/nand2anything/issues/75)): LTO inlines across engine files (`FixedMul`/`FixedDiv`, the plane chain, the seg loop) and lowers both the instruction count and I-cache misses |
| render-verification | `-Os`, no LTO | A correctness workload, not a speed one: LTO inlines away the `G_Ticker`/`D_Display` call witnesses it resolves from the ELF |

The local adapters (platform, capture, startup, clock, memory and capture
identity objects) always stay `-Os` and outside LTO. In particular, the
mailbox remains a real 1120-byte aligned BSS symbol and its identity remains a
32-byte read-only symbol; existing post-link checks reject changed layouts.
Compiler options contribute to pre-link identity and are exposed in the final
manifest. They do not alter engine algorithms, timing variants or CRC oracles:
with game time held fixed, the `-O2`+LTO and `-Os` images draw identical
frames ([DV](DV.md#engine-compiler-profile-acceptance)). Production game time
follows the cycle clock, so a faster image legitimately reaches different tics
and different gameplay frames in real time.

Networking is out of scope. The platform adaptation therefore returns the
deterministic zero WAD-directory checksum instead of performing network peer
compatibility hashing; it does not bypass WAD parsing, texture initialization,
level setup, rendering, or gameplay.

## Direct framebuffer rendering

`n2d_doom.py` generates the direct-render adaptation in the disposable
extracted engine source, like the other upstream patches, so the build stays
reproducible from the pinned archive:

- `doomgeneric.c` sets `DG_ScreenBuffer` to the back framebuffer window
  `0x1000_0000` instead of allocating it.
- `i_video.c` points `I_VideoBuffer` at `DG_ScreenBuffer`, drops its zone
  allocation and release, and reduces `I_FinishUpdate` to `DG_DrawFrame`; the
  engine-to-`DG_ScreenBuffer` copy is gone.
- `d_main.c` calls `N2D_FramebufferAcquireFrom` right after the `nodrawers`
  return at the start of `D_Display` (see
  [status-bar-only persistence](#status-bar-only-persistence)), and
  `N2D_FramebufferAcquire` before each melt-wipe step draws.

Each patch checks its exact pinned seam and unique count, is idempotent, and
fails the build on an ambiguous seam.

In [`doom/platform.c`](../../../../src/nand2doom/sw/doom/platform.c),
`DG_DrawFrame` uploads a changed palette, writes the swap request to video
control `0x2000_1008` with bit 1 set when a palette was uploaded, records an
outstanding swap and returns. The capture upload's commit hook
`N2D_CaptureCommit` only marks the commit for that write, so a frame and its
palette always flip at the same vertical blank.
`N2D_FramebufferAcquireFrom(first_row)` does nothing without an outstanding
swap; otherwise it polls the swap-pending bit, copies rows `first_row` to 199
of the front view `0x1002_0000` into the back window in four-word groups (80
words per row; an argument outside 0..200 copies all 16,000 words), and clears
the outstanding flag. `N2D_FramebufferAcquire` is the full copy, row 0.
Game ticks between the request and the acquire never draw,
so nothing writes the back bank while the swap is pending; the native harness
fails a run that does. An eligible host capture request calls `N2D_CaptureAcquire` from
the capture helper after accepting its sequence at the gameplay seam, before
READY, so the host reads the displayed frame from the back window. Eligibility
and acquisition do not depend on two separate request snapshots.
The screenshot path reads the back bank too, but writes only to files, which
this platform does not have.

## Status-bar-only persistence

The back bank must start as the displayed image only where the next frame
does not redraw every pixel. A full-width level view redraws rows
`[0, viewheight)` completely: walls, flats and sky cover the window, the HUD
message is drawn over it, the fuzz effect reads back only rows of the view it
has already drawn, and at full width nothing erases into it. The `D_Display`
hook therefore passes `viewheight` (168 with the status bar, 200 in the
full-screen view, which then copies nothing) when all of these hold at the
start of the frame, and 0 (the full 64,000-byte copy) otherwise:

- `gamestate == GS_LEVEL` and `gametic` is nonzero, so the view is drawn;
- `gamestate == wipegamestate`, so no wipe reads the screen as its start image;
- no pending view resize (`setsizeneeded`);
- neither the automap nor a menu (including help and message prompts) is up;
- `scaledviewwidth == SCREENWIDTH`, so there is no view border to persist.

Each melt-wipe step and the capture acquire still copy the full frame. Rows
below the view (the status bar) are copied from the displayed image exactly
as before, so every displayed pixel is unchanged. The copy falls from 16,000
to 2,560 words in a status-bar frame. The one assumption is a map without
missing-texture holes: a hole would show the frame from two swaps earlier
instead of the previous one, both stale.

## Lazy visplane fill

Upstream `R_FindPlane` and `R_CheckPlane` set all 320 `top[]` bytes of each
new visplane to `0xff` (column unused). Only `top[minx..maxx]` is ever read:
`R_CheckPlane` scans the intersection of the old and new ranges, the seg loop
writes inside the range it just checked, and `R_DrawPlanes` reads
`[minx-1, maxx+1]` after setting both edge bytes itself. `n2d_doom.py`
replaces both active `r_plane.c` bodies (pinned SHA-256, idempotent, a partial
rewrite fails the build) so that a new plane starts with no columns and
`R_CheckPlane` marks only the columns a plane gains: the whole range of a new
or empty plane, and the extension on either side when a plane grows. Plane
selection, ranges and every value read are unchanged; bytes outside the range
keep stale values that nothing reads.

## Register-resident drawers

`R_DrawColumn` and `R_DrawSpan` are the two hottest engine loops (about 36% of
gameplay cycles in the #75 profile). Upstream reads `dc_source`/`dc_colormap`
(`ds_source`/`ds_colormap`) through globals on every pixel: a byte store may
alias them, so the compiler reloads both pointers after each store.
`n2d_doom.py` replaces the active definition of each function in the
extracted `r_draw.c` (the `#if 0` unrolled upstream variants stay untouched)
with a body that:

- copies the source and colormap pointers into locals once per column or span;
- consumes the zero-to-three-pixel remainder first, then computes four texels
  and stores them in the original pixel order;
- encodes column position and step as unsigned modulo-32-bit values shifted
  left nine, so `frac >> 25` equals the prior `(signed_frac >> 16) & 127`.
  Addition and initialization use unsigned modular arithmetic, preserving
  negative steps and the 128-texel wrap without one AND per pixel.

Span packed 6.10 position arithmetic, framebuffer byte stores and
`RANGECHECK` errors are preserved. Nonpositive counts produce no writes under
the maintained port's contract. The adaptation verifies each pinned upstream
body before replacement, and upgrades only the exact previous maintained
bodies; a partial or modified prepared rewrite fails closed. All firmware
variants use the same source adaptation, with their existing compiler profiles.
The measured selection and rejected alternatives belong to the
[#368 study](../performance-drawers-368.md).

## Wall-loop global contract

The hash-pinned `R_RenderSegLoop` adaptation keeps the wall index and three
accumulators (`rw_scale`, `topfrac`, `bottomfrac`) local across iterations.
Their original signed types and arithmetic are preserved; step/stop globals
remain read as before to limit register pressure. The loop publishes scale
and fractions at each original column-end update, and `rw_x` on increment.
`pixhigh`/`pixlow` retain their original pre-callback publications. Texture
lookup, column callbacks and the caller therefore observe the same public
state; zero-iteration calls leave globals unchanged.

The pinned engine's texture/cache/zone closure and column drawers do not
modify these wall controls. Every consumer of those globals remains in
`r_segs.c`. No global write may be deferred across an observable consumer
boundary, and no arbitrary callback mutation or unrestricted alias assumption
is introduced. The adaptation requires the exact upstream function hash;
prepared bodies must round-trip to that source and match the exact generated
body with one adjacent marker. Partial or modified prepared bodies fail closed.
Prior drawer and visplane adaptations remain independently pinned.
The [#370 study](../performance-wall-loop-370.md) owns measurements and the
callback/global audit supporting this bounded optimization.

Startup copies and clears one byte at a time, so linker symbols need not hide
padding or impose word-sized section ends. The validation link deliberately
ends initialized data and BSS at odd addresses. One-byte guard sections follow
each boundary; startup seeds the guards before copying/clearing, and the C
signature proves the exact three-byte objects and both adjacent guards survive.

## Doom clock accumulator

[`doom/clock.h`](../../../../src/nand2doom/sw/doom/clock.h) owns the production
arithmetic: last sampled uint32 tick, uint32 elapsed milliseconds, and a cycle
remainder in 0..24,999. Initialization clears elapsed time and remainder.
Each sample subtracts the previous tick modulo 2^32, adds the delta quotient
to milliseconds, and combines only the delta remainder with the saved fraction.
This bounds the fractional addition at 49,998 even for a `UINT32_MAX` delta;
at most one additional millisecond carries out. Millisecond overflow is
intentional unsigned wrap. For any elapsed age below a full hardware period,
the result equals the original fixed-origin subtraction/division exactly.

[`doom/clock.c`](../../../../src/nand2doom/sw/doom/clock.c) owns initialization,
`DG_GetTicksMs`, and `DG_SleepMs`; `DG_Init` calls its initializer. The production
timestamp source always reads existing MMIO `0x20000008`. Sleep chunks are at
most 85,899 ms (2,147,475,000 cycles), retaining signed cycle-deadline comparison
and servicing the accumulator at the initial read and every polling read.
The sampling and wrap contracts belong to [HAS](HAS.md#doom-time-contract).

Only the focused verification build defines `N2D_CLOCK_TRACE` to link a
software timestamp source instead of the MMIO read. It changes neither
production RTL nor its counter. Both callbacks and the exact production helper
are compiled into that probe; the normal Doom builder never sets this define.

## Doom keyboard map

[`doom/keymap.h`](../../../../src/nand2doom/sw/doom/keymap.h) owns the single
table from Set-2 input events to DoomGeneric key codes. `DG_GetKey` pops one
ten-bit event `{extended, break, scan_code}` from the
[input FIFO](../io/MAS.md#ps2-keyboard-receiver), looks up
`{extended, scan_code}` in a 512-entry byte table (plain keys first, then
`E0`-prefixed keys), reports press when the break bit is clear, and returns
no key for a zero entry, which consumes and ignores the event. Values are the
pinned engine's `doomkeys.h` constants and lowercase ASCII, which the engine's
default bindings use.

| Keys | Set-2 (plain unless E0) | Doom key | Default use |
| --- | --- | --- | --- |
| Arrows | E0 75/72/6b/74, keypad 75/72/6b/74 | `KEY_UP/DOWN/LEFT/RIGHTARROW` | move, turn, menu |
| Ctrl left/right | 14, E0 14 | `KEY_FIRE` | fire |
| Space | 29 | `KEY_USE` | use |
| Shift left/right | 12, 59, E0 12 | `KEY_RSHIFT` | run |
| Alt left/right | 11, E0 11 | `KEY_LALT` | strafe |
| Enter, keypad Enter | 5a, E0 5a | `KEY_ENTER` | menu select |
| Escape | 76 | `KEY_ESCAPE` | menu |
| Tab | 0d | `KEY_TAB` | automap |
| Backspace | 66 | `KEY_BACKSPACE` | menu back |
| `-`, `=` | 4e, 55 | `KEY_MINUS`, `KEY_EQUALS` | automap zoom, view size |
| `0`-`9` | 45, 16, 1e, 26, 25, 2e, 36, 3d, 3e, 46 | `'0'`-`'9'` | weapons 1-7, automap max zoom |
| `a`-`z` | standard Set-2 letter codes | `'a'`-`'z'` | Y/N prompts, automap f/g/m/c, cheats |

Other E0 keys, including multimedia keys that share a letter's low byte, map
to nothing. Every action of the [local controls](../../../tools/n2d-control/SPEC.md)
has a non-zero entry. The table is static read-only data, so the per-event cost
is one indexed load.

## Deterministic-time verification build

`n2d_doom.py` builds production and deterministic firmware by default. An
explicit `--variant render-verification` adds the no-input rendering oracle
workload; `--variant all` builds all three. Production
(`workdir/software/n2d_doom`) is the real-time firmware described above. The
deterministic-time variant (`workdir/software/n2d_doom_deterministic`) is
compiled with `-DN2D_DETERMINISTIC_TIME=1` and is for verification only: its
clock follows retired instructions rather than elapsed hardware cycles. This
is a reproducible input/time policy, not a guarantee of identical frame
ordinals or game states across execution schedules. The manifest's
`variant` object records the name, defines and time source, and the define is
part of the capture identity inputs. The verification-only define change does not alter the production clock or
game loop; source hashes still affect its capture identity words. This
statement scopes the verification-mode selection, not the production
direct-rendering changes described above.

Render verification adds `-DN2D_VERIFY_SINGLETICS=1` to the deterministic
define. The port includes upstream `d_loop.h` and sets its typed `singletics`
boolean before `doomgeneric_Create`, which itself performs the initial Tick
and display. The pinned engine exposes no generic `-singletics` argument.
Startup executes two `G_Ticker` calls before its first display, then one per
subsequent display. The engine source is unchanged. This conditional override
is absent from production and ordinary deterministic firmware. Actual port
bytes and both defines participate in capture identity; the loaded binary and
ELF are checked against that identity. The [platform DV](../platform/DV.md)
state/pixel fixture applies only to the explicit no-input verification workload.
Its FPS is verification throughput, not a performance acceptance metric.

In this variant the clock tick is `minstret` plus a software offset, at the
nominal 25,000 ticks per millisecond of the production cycle counter, which
is IPC 1 at 25 MHz. The existing accumulator converts ticks to milliseconds
unchanged. `DG_SleepMs` advances the offset by the requested time instead of
spinning. Each wait on video or host hardware runs paused: `N2D_ClockPause`
freezes the tick and `N2D_ClockResume` subtracts the instructions retired
during the wait, so a variable number of polling iterations never reaches game
time. Pauses nest. The paused waits are the capture palette settle, the
capture PREPARING-to-release sequence, and the three video waits below. Their
100-millisecond timeouts use real milliseconds from the cycle counter
(`N2D_ClockRealMs`), so a hung display still fails finitely.

Firmware changes that add or remove unpaused work (including framebuffer
copies), and differences in execution schedule, can change tic boundaries and
later gameplay images. Cross-architecture and cross-revision rendering
equivalence require matching-state evidence from the explicit witnessed
render-verification workload. Ordinary timing measurements keep their original
clock and loop and cannot count that workload's verification FPS.

The variant also makes the displayed raster independent of CPU speed. Video
status `0x2000_1004` holds the active palette bank (bit 0), a pending commit
(bit 1) and a frame-start sequence (bits 31:2):

- After uploading a palette and requesting the framebuffer swap,
  `DG_DrawFrame` waits until neither the palette commit nor the swap is
  pending. A request issued during vertical blank otherwise applies one frame
  later, so the raster after the frame marker could show the old frame or
  palette.
- The end of every frame and scene seam records the video sequence. Before
  requesting the next swap, `DG_DrawFrame` waits for two frame starts after
  that record, so at least one complete raster shows the finished frame before
  it is replaced. When rendering takes longer than two rasters, as it does
  on current designs, this wait ends immediately.
- `N2D_FramebufferAcquireFrom` polls the swap status as a paused video wait. In
  this variant the swap has already completed in `DG_DrawFrame`, so the poll
  ends at once; the front-to-back copy that follows is ordinary instruction
  work and is the same on every design.

Input is outside this contract: a key's arrival time relative to the
instruction stream is set by the test bench, so frames after injected input
remain timing-dependent. The cocotb Doom gate therefore still uses the
production image and accepts post-input gameplay on
[playability](DV.md#actual-doom-selectable-gate), not on exact pixels.

## Validation image behavior

The validation program makes non-inlined calls with stack locals, reads copied
initialized data, observes zeroed BSS, allocates and moves heap data, and uses
volatile operands so GCC emits RV32M multiply, divide, and remainder
instructions. It writes all 64,000 8bpp framebuffer bytes as aligned words in
the deterministic pattern `(3*x + 5*y) & 0xff`.

It writes nine result words plus completion value `0xd00d0035` at
`0x0000_4000`. Completion is written last. Software then spins without issuing
another device request so the host can request a precise halt and cache drain.
The exact expected words and framebuffer CRC are owned by the
[software DV plan](DV.md).

The integrated workload also programs all 256 RGB444 palette entries, requests
a frame-boundary commit, and polls unified-input status. One translator strips
the DATA valid flag and consumes a physical PS/2 make/release pair followed by
the identical UART-injected pair. A deterministic four-event digest is stored
as the ninth signature word; the first physical make scan code retains the
existing framebuffer-pixel-zero effect. A tenth word proves the system
identity and advancing tick reads.
Software finally writes the same completion marker to system MMIO
`0x2000_0004`; its one-instruction terminal loop stays in the resident cache
line so injected backing-memory maintenance faults cannot create a fetch fault.

## System integration

The milestone integration top decodes SDRAM and framebuffer accesses before
the D-cache. SDRAM uses the existing write-back cache and three-owner memory
arbiter; framebuffer word writes bypass the cache and use the existing embedded
framebuffer CPU port. Instruction, data, and halted-debug line traffic share
the fast SDRAM model contract.

On a UART halt transition the core first reaches its architectural halt point.
The integration controller then independently starts I-cache invalidation and
D-cache writeback/invalidation, remembers each completion, and acknowledges
maintenance to the UART only after both finish. Debug peek/load traffic thus
observes durable memory. Resume is allowed after maintenance and starts with
invalid caches.

## Capture mailbox

[`doom/capture.c`](../../../../src/nand2doom/sw/doom/capture.c) owns the
production handshake. [`capture.h`](../../../../src/nand2doom/sw/doom/capture.h)
defines one 32-byte-aligned, 1,120-byte BSS object. Startup clears it; DG_Init
explicitly initializes every word and publishes magic last after clock init.
All words are naturally aligned little-endian u32, ABI version 1:

| Word | Owner | Meaning |
| --- | --- | --- |
| 0..2 | firmware | Magic `0x4332444e`, ABI=1, object words=280. |
| 3 | host | Request sequence; zero releases/cancels. |
| 4 | firmware | IDLE=0, PREPARING=1, READY=2, ERROR=3. |
| 5 | firmware | Ready sequence; zero invalid; published last. |
| 6 | firmware | Last accepted nonzero sequence, never decreased in a boot. |
| 7 | firmware | Completed DrawFrame count, modulo 2^32. |
| 8 | firmware | Captured video status after two-frame guard. |
| 9 | firmware | Generation advanced after an actual clock sample. |
| 10 | firmware | Error: none=0, unknown palette=1, bank=2, timeout=3, sequence=4. |
| 11 | firmware | Fully uploaded palette known flag. |
| 12..19 | firmware | 32-byte input build identity, byte-preserving u32 storage. |
| 20..23 | firmware | Reserved zero. |
| 24..279 | firmware | Last fully uploaded 256-entry RGB444 shadow. |

The ELF symbol and linker assertions own its location. No address is guessed
from a map revision, heap gap or prior build. Identity generation and final
ELF/binary hash correspondence are defined in the
[host SPEC](../../../tools/n2d-capture/SPEC.md#identity-and-exact-addresses).

### Palette serialization

Before every upload, firmware waits at most 100 sampled milliseconds for prior
pending=0, servicing the clock. If a submitted shadow is known, the active bank
must also equal its expected bank. Then it uploads all 256 masked RGB444 values,
copies exactly those values into the submitted shadow, records the opposite
bank, and issues one commit. No observation of pending=1 is required: a commit
may complete immediately at vblank. A clean frame retains the shadow and, when
requested, settles that same expected bank. A palette wait timeout or unexpected
settled bank latches a fatal palette error; releasing a request cannot repair
unknown physical palette state.

Cancellation during an upload does not abort the palette halfway: the bounded
256-entry upload and its single commit finish, and the next eligible seam sees
the current request. The shadow is mutable only outside READY. Only a completed
full upload establishes known contents; reset-PC is not proof of video reset.

### State and ordering

A nonzero request greater than `last` is accepted only at an eligible seam.
Accepted IDs cannot be reused or wrap; `UINT32_MAX` exhausts future captures.
An unobserved request cancelled before that seam has no accepted ID or READY
publication. A subsequent request is compared against firmware's accepted-ID
high-water mark; it cannot adopt a stale READY. The host never replaces an
outstanding request with a new nonzero ID and never writes firmware-owned words.

PREPARING settles the submitted palette, then samples the 30-bit video sequence
and waits for two advances modulo 2^30 within 100 sampled milliseconds. The
bank must remain expected and pending clear throughout. Request cancellation
is checked while preparing and before publication; replacement enters ERROR.
Metadata/state stores precede a compiler barrier and `fence iorw,iorw`, then
ready sequence is stored last. A host halt between state and sequence is not
READY. A cancellation between the final request load and publication cannot
qualify at the host because success requires request==ready==owned sequence.

The park loop reloads volatile request and samples the real clock frequently.
Release samples again, invalidates ready sequence, orders that invalidation,
then publishes IDLE (or retained fatal ERROR). Only after this acknowledgement
can drawing continue. Protocol/unknown-palette errors have no valid READY;
request=0 at a later seam clears nonfatal error. Generation increments only
after `DG_GetTicksMs`, not on a host command or a test-only clock reset.

The existing platform completion markers remain for normal compatibility DV;
they are not host READY evidence. The gameplay seam adaptation validates exact
pinned source needles and their unique count, and is idempotent. It also upgrades
the prior maintained scene hook explicitly; ambiguous seams fail the build.
