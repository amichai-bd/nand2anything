# nand2doom platform architecture

## System contract

nand2doom is a 25 MHz RV32IM machine-mode system whose product milestone is a
freestanding C build of Doom with VGA video and keyboard input. It has no MMU
or TLB. The project uses modern SystemVerilog at architectural block boundaries;
the `nand2` name does not imply NAND-gate decomposition.

The cross-project [RISC-V ownership boundary](../../riscv/ownership.md) owns
neutral RV32IM execution ports and architectural observation. nand2doom owns
the machine-mode trap adapter, physical address map, caches, precise debug
stop, and all Doom devices around that boundary. nand2linux privilege, MMU,
TLB, interrupt-controller, firmware, and address-map policy are not parameters
of this platform.

The platform integrates these owners:

| Owner | Responsibility | Primary interfaces |
| --- | --- | --- |
| [RV32IM core](../core/HAS.md) | Six-stage in-order pipelined execution, traps, retirement, precise debug stop by drain | instruction/data word ports, retirement, debug control |
| [Memory](../memory/HAS.md) | I-cache, D-cache, line arbitration, SDRAM, coherence at debug halt | core word ports, 128-bit SDRAM lines, physical SDRAM pins |
| [Video](../video/HAS.md) | Double-buffered 8bpp framebuffer, palette, 2x scanout, RGB/sync | uncached CPU/host port, VGA RGB444/HSYNC/VSYNC |
| [I/O](../io/HAS.md) | UART packet debug and unified PS/2/host Set-2 input | serial pins, host-memory master, Virtual JTAG keyboard, input MMIO |
| [Software](../software/HAS.md) | `ilp32` runtime, linker/image format, Doom platform shim | SDRAM image, MMIO, framebuffer, external game-data manifest |

Shared blocks are reused only through stable project-neutral contracts. Address
decode, cacheability, boot policy, and error responses remain thin nand2doom
integration policy rather than parameters forced into common RTL.

## Clock, reset, and boot

The DE10-Lite board wrapper derives one 25 MHz system/pixel clock from its
50 MHz oscillator using a board-specific clock block. Portable Verilator tops
receive 25 MHz directly and do not instantiate vendor simulation libraries.
SDRAM clock phase and pin timing belong to the
[FPGA specification](../fpga/HAS.md) and memory specification.

External reset assertion is synchronized into the 25 MHz domain and reset
deassertion is synchronous. Reset starts SDRAM initialization, clears valid and
control state, blanks VGA, empties input queues, invalidates caches, and holds
the CPU stopped at PC `0x0000_0000`. Once SDRAM reports initialized, UART host
commands may load an image. Only explicit resume lets the CPU execute. No
implicit boot ROM, filesystem, MMU, or firmware monitor is required for the
first milestone.

## Address map

All addresses are 32-bit byte addresses. Configuration will become the
executable source for these values when RTL is introduced; until then this page
owns them.

| Inclusive range | Owner | Behavior |
| --- | --- | --- |
| `0x0000_0000`-`0x03ff_ffff` | SDRAM | 64 MiB cached executable/read/write memory; reset vector at the first word. |
| `0x1000_0000`-`0x1000_ffff` | Framebuffer | Uncached 64 KiB back-bank window; first 64,000 bytes are 320x200 indices. |
| `0x1001_0000`-`0x1001_0fff` | Palette | Uncached inactive-bank entries and defined readback; 256 32-bit entries. |
| `0x1002_0000`-`0x1002_ffff` | Framebuffer front view | Uncached read-only view of the displayed bank in the same layout; a write is an access error. |
| `0x2000_0000`-`0x2000_0fff` | System | Identification, completion/failure marker, monotonic tick, reset/halt status. |
| `0x2000_1000`-`0x2000_1fff` | Video control | Palette commit, framebuffer swap, active banks, frame sequence, and video status. |
| `0x2000_2000`-`0x2000_2fff` | Input | Unified FIFO data/status/control/inject for PS/2, UART and JTAG events. |
| `0x2000_3000`-`0x2000_3fff` | UART application/status | Optional software byte queues and transport diagnostics; not the host debug master. |
| all other addresses | Platform decoder | Access error with no side effect. |

Individual register offsets and bit fields belong to subsystem MAS documents
and generated configuration. An implementation must reject overlap and ensure
that each accepted request selects exactly one owner.

## Integrated validation platform

[`n2d_system`](../../../../src/nand2doom/rtl/other/n2d_system.sv) is the
synthesizable portable 25 MHz integration top. It composes the product RV32IM
core, I- and D-caches, precise UART debug path, embedded framebuffer/palette/
VGA, and unified PS/2/UART/JTAG Set-2 input FIFO behind an external three-master
line-memory boundary. System
registers provide identity at offset `0x000`, software completion at `0x004`,
a wrapping 25 MHz tick at `0x008`, and halt/maintenance status at `0x00c`.
Video-control offset `0x000` requests a palette commit, offset `0x004`
reports palette and frame status, and offset `0x008` requests a framebuffer
swap, optionally together with a palette commit, and reports the front bank
and swap pending. The
`FRAMEBUFFER_FULL_WIDTH` parameter selects the [bank geometry](../video/HAS.md#framebuffer-and-palette):
full width by default and on the DE2-115, half width on the DE10-Lite.

The product top has no preload, fault-injection, direct-array, or fast-memory
port. A simulation-only wrapper excluded under `SYNTHESIS` preloads the exact
manifest as byte-enabled 256-byte bursts while reset holds product logic inactive;
an assertion rejects use after reset release. The serial wrapper instead loads
the identical manifest through UART. The `n2d_system_product` target compiles
only the synthesizable source closure and structurally excludes both wrappers.

## Bandwidth and progress

Framebuffer scanout uses embedded RAM and therefore cannot starve SDRAM. SDRAM
bandwidth is shared only by instruction fills, data fills/writebacks, and
halted-host traffic. The blocking first implementation values bounded progress
over throughput: every accepted operation completes or returns an error, cache
arbitration is starvation-free, and no block silently drops backpressure.

Software draws each frame directly into the back framebuffer bank with
uncached embedded-RAM stores that never wait, so screen writes neither miss in
nor evict from the D-cache. VGA reads the front bank on independent RAM
ports. A framebuffer swap takes effect only at a vertical-blank boundary, so
the display never tears. A swap and a palette commit requested by the same
video-control write take effect at the same vertical blank, so no raster
shows a frame with another frame's palette; a palette commit requested alone
applies at the next vertical blank on its own.

A precise debug halt is not complete merely because both maintenance engines
pulse done. I-cache invalidation and D-cache maintenance must both succeed.
A D-cache writeback error keeps debug memory closed, causes the active UART
Halt command to time out, and leaves the dirty line valid while the platform
retries maintenance. A later command can succeed only after an error-free
retry makes memory coherent.
The [memory timing owner](../memory/MAS.md#maintained-halt-bound) derives the
separate 65,536-cycle maintained-Halt allowance. The platform's 4,096-cycle
short debug transaction watchdog is unchanged; Ping's core-halted bit does not
prove maintenance completion. A timeout never implies automatic Resume.

## Verification ladder

All RTL simulation uses Verilator and Python is the primary stimulus, model,
scoreboard, and orchestration language. Generated output stays under
`workdir/`.

| Tier | Required evidence | Speed policy |
| --- | --- | --- |
| Sub-IP | Focused core, M-unit, cache, arbiter, framebuffer, UART, and PS/2 tests against independent Python models | Default edit loop; compile only the changed dependency cone. |
| Compiled C | Fresh RV32IM image loaded over serialized UART debug, fast abstract line memory, retirement scoreboard, completion signature, cache activity, and framebuffer hash | Bounded default project smoke; no backdoor preload. |
| Integrated system | CPU, caches, memory controller, framebuffer, real serial UART, and real PS/2 pins; both input transports feed one software FIFO | Level above the C smoke; still uses portable memories. |
| Pin protocols | SDRAM command/DQ BFM, UART serial timing, PS/2 serialized frames, and one actual-size VGA frame | Focused and bounded; not multiplied into every software test. |
| Doom E2E | Authorized engine/data manifests, boot marker, deterministic first frame, injected key press/release, later state/frame marker | Opt-in slow gate with explicit timeout and artifact digest. |
| FPGA | Structural checks, Quartus resource/timing evidence at 25 MHz, then separately authorized physical observation | Never substitutes for Verilator behavior. |

Tests fail on timeout, warning, unknown architectural result, duplicate or
missing retirement, protocol instability, signature mismatch, or frame-hash
mismatch. Seeded tests print their seed. Fast C and system tests preload exact
manifest bytes through a harness; a distinct UART test proves serial loading so
every regression does not pay serial-wire time.

## Ordered implementation milestones

1. Build/DV, reset/assertion, and portable RAM foundations.
2. Register file, RV32I decode/ALU, control/load-store, and retirement.
3. Generated RV32I program followed by all RV32M operations and compiled-C
   execution.
4. I-cache, D-cache, memory controller, fast line memory, then pin-level SDRAM.
5. UART host halt/load/peek/poke and its Python host utility.
6. PS/2 FIFO and true indexed framebuffer/palette/VGA scanout.
7. Integrated owned C renderer and Doom-shaped cache/input/video stress test.
8. Separately licensed Doom source integration and authorized game-data policy.
9. Bounded Doom boot, frame, and input E2E evidence.
10. DE10-Lite Quartus integration and separately authorized physical bring-up.

Each milestone is delivered through one or more bounded issues. A later issue
may tune cache geometry or M-unit latency only after behavior is preserved and
measurement shows a need.

## Provenance and reuse

Local reference designs are evidence for interface hazards and test ideas, not
an implicit source license. Product code may be copied or adapted only when its
provenance record names the exact source revision, file list, compatible license, retained
notice, adaptation, and independent verification. Files without an explicit
grant are clean-room concept references only.

The available MIT provenance record for a 25 MHz SDRAM controller makes that
controller a possible later adaptation; this architecture does not import it.
UART, PS/2, CPU, cache, framebuffer, software, and DV are independently
specified here unless their own implementation issue establishes compatible
provenance. Proprietary game assets and commercial build output are excluded.
