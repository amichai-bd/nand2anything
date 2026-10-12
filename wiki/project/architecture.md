# Project architectures

This page owns the five destinations and their status. The mission is a repeatable AI-driven engineering
factory: the human specifies the desired computer system, and the workflow
carries it through architecture, RTL and supporting software, verification,
independent review and FPGA bring-up with recorded evidence. The reusable
methodology is the product; increasingly complex systems demonstrate its
capabilities and limitations. It is not a claim of autonomous silicon tapeout
or fabrication. Owner-authored and upstream work keep their authorship and licenses. These
are five different architectures, not configurations of one CPU, and nothing
requires literal gate-level NAND construction.

## Target comparison

Destinations, not delivered features. DE10-Lite is the initial FPGA target of
nand2tetris, nand2mario and nand2doom; nand2linux targets the
[DE2-115 only](#nand2linux-board); the mesh's size and board mapping are
unselected.

| Project | CPU/execution and memory | Display and software/tools | Complexity added |
| --- | --- | --- | --- |
| **nand2tetris** | Our own Hack-ISA computer: 2-cycle Hack CPU, 32K ROM, 16K RAM, 512x256 1-bpp screen memory, keyboard, UART transmit and frame counter, with simple FPGA I/O (VGA, PS/2, UART). | Tetris in Jack on a minimal Jack OS, built by our own Python toolchain ([below](#software-tools-and-source-closure)) and shown by dedicated VGA frame hardware. Inspired by [Nand to Tetris](https://www.nand2tetris.org/). [Owner](../src/nand2tetris/README.md). | Complete small hardware-to-game stack. |
| **nand2mario** | Original Game Boy/LR35902-compatible, **not RISC-V**; cartridge banking and SDRAM controller; **no CPU caches, MMU/TLB or OS**. | Original Game Boy games, gameplay and game switching, UART and VGA. Local assembler/packaging tools serve verification, not a second compiler/OS stack. [System](../src/nand2mario/system/HAS.md). | Fixed-console compatibility and peripheral timing. |
| **nand2doom** | Our RISC-V CPU with the extensions Doom needs (current RV32IM machine-mode contract), I/D caches, memory controller, SDRAM. **No MMU/TLB or Linux**. | Bare-metal Doom, indexed framebuffer/VGA, input/debug tools. Engine and data stay upstream work. [Platform](../src/nand2doom/platform/HAS.md). | Cached memory and a substantial bare-metal application. |
| **nand2linux** | One canonical RISC-V platform: M/S/U privilege, Sv32 MMU, I/D TLBs, I/D caches, memory controller, SDRAM. No cacheless product variant. | OpenSBI/Linux and real software; text/ASCII-font VGA, UART, PS/2 keyboard, [UART host bridge](../src/nand2linux/hostbridge/HAS.md), host GUI/TUI control, debug and test. [Platform](../src/nand2linux/platform/HAS.md), [input](../src/nand2linux/input/HAS.md), [host tools](../tools/n2l-console/SPEC.md). | Privileged OS, translation, peripheral and host integration. |
| **nand2fabric** | Multiple RISC-V CPUs on a router mesh; size, core variant, memory/coherence and board partition unresolved. | Distributed computations with a specified demonstration and VGA presentation; no implementation or display inferred. [Mesh owner](../src/nand2fabric/README.md). | Multi-processor communication and distributed computation. |

`src/common/` is reusable infrastructure, not nand2fabric. The shared
[reset/CDC](../src/common/clock_reset/HAS.md),
[RAM](../src/common/memory/HAS.md), [RV32 register state](../src/common/riscv/HAS.md),
[UART transport](../src/common/uart/HAS.md) and [VGA timing](../src/common/vga/HAS.md)
keep their consumer gates; sharing a PHY or VGA timing imposes no loader or
renderer, and CPU policy, memory maps, software and host protocols stay
project-owned. The common reset/UART/VGA smoke owns no mesh.

**nand2playground** is an experiment area, not a destination: the
[UART–SDRAM DMA](../src/nand2playground/dma/HAS.md) and
[chip-to-chip bridge](../src/nand2playground/c2c/HAS.md) experiments claim no
destination integration.

## Clocks and board profiles

Default **25 MHz** (AGENTS.md). Per-project contracts:

| Project | Clock contract |
| --- | --- |
| nand2mario | [Game Boy-rate enables](../src/nand2mario/core/HAS.md#initial-timebase-interface) inside the 25 MHz domain |
| nand2doom | the [board wrapper](../src/nand2doom/fpga/HAS.md) owns SDRAM phase |
| nand2linux | CPU, memory controller, caches and peripherals **25 MHz**; SDRAM controller and IO **100 MHz**; SDRAM device clock **100 MHz**, nominally **-3 ns** from the controller clock; pixels **25 MHz**; software-visible time (CLINT `mtime`, 16550 divisor) keeps 12.5 MHz units, scaled by `CLK_SCALE`. The [platform owner](../src/nand2linux/platform/HAS.md) and [DE2-115 clock table](../src/nand2linux/fpga/DE2-115.md#board-facts) own domains and phase. |

### nand2linux board

Owner decision: **nand2linux supports only the DE2-115 (Cyclone IV E
EP4CE115)**; the platform does not fit the DE10-Lite (MAX 10 10M50), so no
nand2linux DE10-Lite top, constraints, profile, fit contract or tool option
exists. Other destinations keep their DE10-Lite flows.

## Implemented checkpoints and evidence

Simulation, fit/timing and physical behavior are separate gates; executed
revisions and failed attempts keep their attribution.

| Project | Available checkpoint/evidence | Remaining destination boundary |
| --- | --- | --- |
| nand2tetris | [Hack ALU/CPU and RAM program smoke](../src/nand2tetris/core/HAS.md); [software toolchain and emulator](../tools/n2t-sw/SPEC.md) with unit and end-to-end Jack evidence; [complete Hack computer](../src/nand2tetris/system/HAS.md) in simulation; [minimal Jack OS and Tetris](../tools/n2t-sw/SPEC.md#tetris) in the emulator and on the simulated computer with PS/2 input and captured VGA frames. [DE2-115 board top, Quartus flow and first physical run](../src/nand2tetris/system/HAS.md#de2-115-board-port): Tetris on the VGA monitor, webcam stills and an advancing UART frame counter, from the source that page records as compiled. | Physical keyboard input unproven (no PS/2 keyboard attached; board input belongs to the JTAG keyboard and console work). Later source (the UART block read) is simulated, not yet compiled or run on the board. No current-image board photograph is planned ([#230 closed](../showcase/tetris/README.md#no-de2-115-webcam-photograph-planned)). |
| nand2mario | Simulation: the [subsystems](../src/nand2mario/README.md) composed in [`n2m_system`](../src/nand2mario/system/HAS.md) with SDRAM cartridge boot of a UART-loaded multi-bank image, and [pinned homebrew games](../showcase/nand2mario/README.md). Fit: [DE10-Lite top](../src/nand2mario/fpga/HAS.md) and [DE2-115 profile](../src/nand2mario/fpga/HAS.md#de2-115-profile). **Board:** on 2026-10-10 a DE2-115 ran SOF `e709dc42…a601e4` from source `132ea2b` (#397 profile, 25 MHz, all corners met); five games loaded over UART and played with the JTAG keyboard all PASS, with frame-store snapshots and a webcam photograph ([board captures](../showcase/nand2mario/board/README.md), [#505](https://github.com/amichai-bd/nand2anything/pull/505)); Super Mario Land's board capture stays under its [private notice](../../src/nand2mario/sw/roms/private/README.md). | No audio output: the APU is a [silent register block](../src/nand2mario/audio/HAS.md) by owner decision. The DE10-Lite top has not been programmed. Physical menu/library operation needs its own board run. Board snapshots are frame-store readback, not electrical VGA capture, and the five games are not a commercial-compatibility claim ([source lineage](../src/nand2mario/source-lineage.md)). |
| nand2doom | Integrated cached platform, real Doom simulation, qualified native board work and [physical framebuffer samples and webcam evidence](../showcase/doom/README.md). | Capture-specific evidence proves neither arbitrary current-head hardware, exhaustive timing nor real-time FPS. |
| nand2linux | Canonical implementation and scoped architectural evidence; [qualified image003](../tools/n2l-linux/SPEC.md#image003-diagnostic-disposition); OpenSBI/Linux boot on the DE2-115 with [live VGA text readouts, webcam stills and earlier DE10-Lite character/font-memory captures](../showcase/nand2linux/README.md) with loaded-image provenance. | Physical keyboard→VT delivery unproven; driver build or registration is not input proof. Host TUI/Files/concurrent-input acceptance and physical reset acceptance are separate gates, not inferred from boot or media. |
| nand2fabric | Common components only; no CPU/router mesh or distributed result claimed. | Mesh choices, simulation/native/physical demonstration and [showcase assets](../showcase/README.md#replacement-ownership) pending. |

Linux's raw image supervisor FAIL stays beside its exact source/artifact
adjudication; original native/replay FAIL records are not replaced by
separate fit qualification. Boot proves neither every peripheral nor
backing-SDRAM persistence.

## Software, tools and source closure

| Project | Software and tools |
| --- | --- |
| n2t | Own standard-library Python [Jack compiler, VM translator, assembler, build command and emulator](../tools/n2t-sw/SPEC.md), minimal Jack OS and Tetris in Jack, written from the public Hack/VM/Jack definitions; nothing copied from course or online sources; no self-hosting or RTOS. The OS provides what Tetris needs ([Jack OS](../tools/n2t-sw/SPEC.md#jack-os)); a minimal RV32I/text demo is not the destination. |
| n2m | Game Boy architecture for existing games; the [assembler/linker and packager](../tools/n2m-sw/SPEC.md) build original test programs, not a commercial-game toolchain. Commercial ROMs/assets are not redistributable inputs by default. |
| n2d | Explicit cross-compiler, project startup/runtime and [software contract](../src/nand2doom/software/HAS.md) with licensed Doom engine and data, whose authorship is not reassigned to agents. |
| n2l | Pinned OpenSBI, Linux, device tree, BusyBox/rootfs and cross-toolchain; [Linux tooling](../tools/n2l-linux/SPEC.md) owns the inputs. Not interchangeable with Doom firmware. |
| n2f | Will own distributed workloads and mesh tooling; protocol, runtime/OS and demonstration are unresolved in its owner. |

Source stays repository-local (no hidden sibling imports or source
symlinks); external packages, tools, compilers and licensed upstream inputs
are explicit dependencies, not rebuilt.
