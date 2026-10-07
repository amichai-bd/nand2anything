# nand2doom software architecture

## C ABI and image contract

nand2doom software is freestanding little-endian RV32IM using the `ilp32` ABI.
The normal compiler flags are `-march=rv32im -mabi=ilp32 -O2 -ffreestanding`;
linking uses no host runtime or operating-system syscall ABI. The accepted
cross-toolchain executable names and version recording belong to the build-tool
specification.

Startup initializes the stack pointer, global pointer when required, copied
data, and zeroed BSS before calling `main`. A platform linker script places
executable code, read-only data, writable data, BSS, heap, stack, and an
optional externally loaded game-data window within the 64 MiB SDRAM region.
It reserves framebuffer and MMIO windows rather than treating them as RAM.

Every built image has a machine-readable manifest containing architecture,
ABI, entry address, load segments, byte lengths, SHA-256 digests, memory-map
revision, and expected completion marker. Simulation may preload those exact
segments through a harness for speed. The UART loader sends the same segments
as acknowledged writes while the CPU is held; reset-only harness preload and serial
load are separate evidence.

The checked-in milestone-2 image is built by
[`src/nand2doom/tools/n2d_image.py`](../../../../src/nand2doom/tools/n2d_image.py):

```text
python3 src/nand2doom/tools/n2d_image.py --output workdir/software/n2d_validation
```

The builder invokes `riscv64-unknown-elf-gcc` with explicit
`-march=rv32im -mabi=ilp32 -O2 -ffreestanding -fno-builtin`, disables PIC,
relaxation, hosted startup, and hosted libraries, and emits deterministic
fixed-name objects before linking. It produces `n2d_validation.elf`, a flat
little-endian `n2d_validation.bin`, `n2d_validation.map`, and `manifest.json`.
All outputs are disposable and confined below `workdir/`.

The current linker map places reset and text at `0x0000_0000`, gives writable
data a run address of `0x0000_8000` with a compact load image, grows the heap
from the aligned end of BSS through `0x000e_ffff`, and initializes the stack at
`0x0010_0000`. Startup copies initialized data from its load address, zeros
BSS, and calls `main`. The manifest identifies the single load segment, entry,
byte length and SHA-256, ELF and map hashes, compiler tools, memory-map
revision, and completion marker at `0x0000_4000`.

## Freestanding platform surface

The runtime supplies only functions actually required by the selected Doom
port. Expected responsibilities are startup, deterministic memory primitives,
an SDRAM heap allocator, monotonic ticks, keyboard event polling, framebuffer
and palette access, diagnostic completion/failure markers, and a read-only view
of the loaded game-data region. Filesystem, processes, virtual memory, dynamic
linking, sockets, audio, and operating-system services are not assumed.

Doom draws palette indices directly into the 320x200 framebuffer and submits
palette changes through the inactive-bank/commit interface. It consumes the
unified physical-PS/2/UART Set-2 FIFO through one small software translation
layer. A host-provided WAD is
treated as a fixed memory blob with bounds-checked reads, not as a writable
filesystem.

### Doom time contract

`DG_Init` initializes the firmware clock at the current read-only 25 MHz MMIO
tick. That instant is zero elapsed milliseconds even at a nonzero hardware
counter value. `DG_GetTicksMs` returns floor(total elapsed cycles / 25,000)
modulo 2^32, retaining fractional cycles between calls. Crossing hardware zero
or running for multiple counter periods does not reset elapsed time.

Consecutive clock samples **must be less than 2^32 cycles apart** (strictly
less than 171.79869184 seconds at 25 MHz). Normal engine tick queries and every
sleep polling iteration service the same accumulator. Firmware cannot infer
one or more complete hardware periods missed between samples, including a
long debugger halt; callers must reinitialize after such a discontinuity.
The 32-bit millisecond result intentionally wraps after 2^32 milliseconds
(about 49.71 days); consumers use unsigned elapsed subtraction.

`DG_SleepMs` retains cycle-based deadlines without rounding to the current
millisecond boundary. It services the clock even for a zero-duration call and
splits long requests into intervals below half a hardware-counter period.
The active sleep loop must run often enough that a deadline is observed before
it is 2^31 cycles old. Sleep, like the engine clock, cannot recover time lost
during an unobserved full counter period. No timer/MMIO interface changes are
required.

The deterministic-time verification build replaces the cycle tick with
retired instructions at the same nominal 25,000 per millisecond, advances
sleeps without waiting, and excludes hardware waits from elapsed time. Its
frames are therefore the same on every microarchitecture; the
[software MAS](MAS.md#deterministic-time-verification-build) owns the details.
Production firmware always uses the cycle tick.

## Doom source and assets

The selectable Doom gate uses `ozkl/doomgeneric` revision
`dcb7a8dbc7a16ce3dda29382ac9aae9d77d21284`, licensed GPL-2.0-or-later, and Freedoom
Phase 1 v0.13.0 under its three-clause BSD terms. The manifest records complete
URLs plus the engine archive SHA-256 `1bd3f7f2...18001148`, release ZIP
SHA-256 `3f9b264f...b9688f59`, and `freedoom1.wad` SHA-256
`7323bcc1...f9e703d`.

Upstream archives, WAD data, libc packages, and generated firmware are not
committed. The builder verifies complete digests before extraction and retains
Freedoom COPYING/credits, Doom source/license, and libc notices below
`workdir/`. The checked-in platform adapter and recipe are
corresponding source for the GPL combined firmware; distributing a generated
image requires satisfying the same source and notice obligations.

Game data is never committed merely because it exists on a developer machine.
An E2E test may consume only a separately authorized redistributable fixture or
an external user-supplied file whose expected digest is recorded outside the
repository's source history. Missing optional game data skips the opt-in Doom
run; it must not turn an ordinary platform regression red or encourage an
unlicensed fixture to be added.

## Doom memory layout

The Doom image occupies contiguous low SDRAM. Link assertions keep text,
data, TLS, and BSS below the libc heap, which ends at `0x0070_0000`. A dedicated
non-cleared 16 MiB Doom zone spans `0x0080_0000` through `0x017f_ffff`; the
stack spans `0x01e0_0000` through `0x01fe_ffff` (with exclusive top
`0x01ff_0000`), and read-only Freedoom begins
at `0x0200_0000`. The exact
Phase 1 WAD has exclusive end `0x03b7_60c4`, within 64 MiB. Framebuffer, palette, and
devices remain uncached outside SDRAM. The fixed-memory WAD backend accepts
only `freedoom1.wad` and bounds every read.

The single-thread runtime points `tp` at its explicit ELF TLS block, zeros
`.tbss` independently, and places ordinary BSS after the complete TLS extent.
A pre-engine self-check makes a failing host call and proves `errno` and heap
sentinels remain independent before Doom starts.

The engine uses `CMAP256` at 320x200 and draws directly into the back
[framebuffer bank](../video/HAS.md#framebuffer-and-palette): `DG_ScreenBuffer`,
and through it the engine's `I_VideoBuffer` (`screens[0]`), is the uncached
back-bank window `0x1000_0000`. The same image runs on both boards; the
half-width DE10-Lite banks simply keep even-x pixels. A completed engine frame
converts the pending Doom palette to RGB444, uploads it, and requests the
framebuffer swap and the palette commit in one write without waiting, so both
flip at the same vertical blank while game logic runs. Before the next frame's first screen access the
platform waits for the swap and copies the displayed bank into the back bank
through the read-only front view; when a full-width level view will redraw
every row above the status bar, only the rows below it are copied
([status-bar-only persistence](MAS.md#status-bar-only-persistence)). The back
bank therefore always starts as the displayed image wherever the frame does
not redraw every pixel, which Doom relies on: the status bar, view border and
melt-wipe columns are redrawn only where they change, the wipe reads the
current screen as its start image, and the fuzz effect reads back the pixels
it is drawing over. A narrow `D_Display` observation hook marks scene
readiness only after the final normal update or completed melt-wipe update.

## Verification milestones

1. A generated assembly program establishes reset, retirement, branches, and
   loads/stores without a C toolchain.
2. A small owned C image exercises startup, BSS/data, stack, heap, compiler-
   emitted RV32M, input polling, and a deterministic framebuffer pattern. It
   ends with a memory signature and frame hash under a strict cycle bound.
3. A larger Doom-shaped owned program repeatedly renders, changes palettes,
   consumes injected key events, and stresses a working set larger than each
   cache without containing third-party Doom code.
4. After source and asset authorization, the actual Doom E2E gate loads the
   recorded image and game-data manifests, reaches a named boot marker, emits a
   deterministic first-frame hash, consumes one key press/release sequence, and
   produces a later expected frame or state marker within its own generous but
   finite timeout.

Only milestones 1-3 belong in the normal fast regression. Actual Doom is a
separately selectable system test because cycle-accurate execution cost and
external asset availability must not slow every RTL edit.

Milestone 2 is implemented by
[`n2d_c_runtime_system`](../../../../src/nand2doom/dv/platform/n2d_c_runtime_system.sv)
and its [DV contract](DV.md). Its full image is loaded only through serialized
UART debug `LOAD` commands, then reset-PC and resume commands start execution.
After the completion store, the same path requests a precise halt, waits for
cache writeback/invalidation, and peeks the durable SDRAM signature. This test
therefore proves the serial loader rather than relying on a memory backdoor.

## Coherent capture

The optional host request in the startup-initialized capture mailbox selects one
**completed gameplay D_Display**, after its final normal update or completed
melt wipe. `gamestate == GS_LEVEL` is checked at that exact seam; prior gameplay
history does not qualify a title screen or an intermediate wipe DrawFrame.
Ordinary unrequested DrawFrame retains the same framebuffer bytes, completion
markers and gameplay/input contract. Palette uploads now serialize after any
prior commit, so their execution timing can change; existing strict Doom scene
and two-turn CRC acceptance remains mandatory, with no automatic repinning.

Capture requires a known fully uploaded palette and proof that its expected
bank is active with no commit pending. Inactive palette MMIO and mutable
`pending_palette` are never capture provenance. Firmware finishes all framebuffer
stores, settles that bank, waits two subsequent VGA sequence increments, and
publishes READY sequence last. At least one complete stable raster has then
finished. Until explicit release it permits no new game tick, framebuffer write,
palette upload or commit, while continuing to sample the production clock.

A successful maintained Halt, including D-cache writeback/invalidation, makes
cached header/shadow writes durable and host request changes visible on resume.
Neither C volatile, RISC-V FENCE nor a hypothetical independent Resume flush
substitutes for maintenance. Requests before initialization, unknown palette,
wrong bank, timeouts and stale/replaced sequences cannot produce a successful
snapshot. The [mailbox MAS](MAS.md#capture-mailbox) owns exact layout and state;
the [host SPEC](../../../tools/n2d-capture/SPEC.md) owns deadlines, conditional
clock continuity, output provenance and operator reconciliation.
