# Project architectures

This page owns the five destinations and the distinction between goals,
implemented checkpoints and evidence. The mission is to build a repeatable AI-driven engineering factory: the human
specifies the desired computer system, and the workflow carries it through
architecture, RTL and supporting software, verification, independent review,
and FPGA bring-up with recorded evidence. The reusable methodology is the
product; increasingly complex systems are demonstrations of its capabilities
and limitations. The human owns product direction; agents execute engineering
through independently reviewed delivery. This is not a claim of autonomous
silicon tapeout or fabrication. Existing
owner-authored work and upstream software retain their authorship and licenses.

Block HAS pages own detailed behavior; tool SPEC pages own commands.
These are different architectures, not five configurations of one CPU or a
requirement to implement every gate literally from NAND primitives.

## Target comparison

These are destinations, not assertions of delivered features. DE10-Lite is the
initial FPGA target of nand2tetris, nand2mario and nand2doom; nand2linux
targets the [DE2-115 only](#nand2linux-board); mesh size and board mapping
remain unselected.

| Project | CPU/execution and memory | Display and software/tools | Complexity added |
| --- | --- | --- | --- |
| **nand2tetris** | Our own Hack-ISA computer: 2-cycle Hack CPU, 32K ROM, 16K RAM, 512x256 1-bpp screen memory, keyboard, UART transmit and frame counter, with simple FPGA I/O (VGA, PS/2, UART). | Tetris written in Jack on a minimal Jack OS, built by [our own Python toolchain](../tools/n2t-sw/SPEC.md) (Jack compiler, VM translator, Hack assembler, fast emulator) and shown through dedicated VGA frame-display hardware. Inspired by [Nand to Tetris](https://www.nand2tetris.org/), written from the public ISA/VM/Jack definitions; no course files, no self-hosting, no RTOS. [Owner](../src/nand2tetris/README.md). | Complete small hardware-to-game stack. |
| **nand2mario** | Original Game Boy/LR35902-compatible architecture, **not RISC-V**; cartridge banking and SDRAM controller, **no CPU caches, MMU/TLB or OS**. | Original Game Boy games on our FPGA, gameplay/game switching, UART and VGA. Local assembler/packaging tools serve verification; another full compiler/OS stack is not the goal. [System](../src/nand2mario/system/HAS.md). | Fixed-console compatibility and peripheral timing. |
| **nand2doom** | Our compatible RISC-V CPU with extensions needed for Doom; current RV32IM/machine-mode contract, I/D caches, memory controller and SDRAM. **No MMU/TLB or Linux**. | Bare-metal Doom, indexed framebuffer/VGA and input/debug tools. Licensed engine/data remain upstream work. [Platform](../src/nand2doom/platform/HAS.md). | Cached memory and a substantial bare-metal application. |
| **nand2linux** | One canonical RISC-V platform with M/S/U privilege, Sv32 MMU, I/D TLBs, I/D caches, memory controller and SDRAM. No alternative cacheless product selection. | OpenSBI/Linux and real software; dedicated text/ASCII-font VGA, UART, PS/2 keyboard, [UART host bridge](../src/nand2linux/hostbridge/HAS.md), host GUI/TUI control, debugging and testing. [Platform](../src/nand2linux/platform/HAS.md), [input](../src/nand2linux/input/HAS.md), [host tools](../tools/n2l-console/SPEC.md). | Privileged OS, translation and peripheral/host integration. |
| **nand2fabric** | Multiple RISC-V CPUs communicating through a router mesh; size, core variant, memory/coherence and board partition unresolved. | Distributed computations with a specified demonstration and VGA presentation; no existing implementation/display output inferred. [Mesh owner](../src/nand2fabric/README.md). | Multi-processor communication and distributed computation. |

Common RTL under `src/common/` is reusable infrastructure, not the definition
of nand2fabric. Sharing requires neutral contracts, real consumers and compatible
verification, not a forced common architecture.

## Experimental playground

**nand2playground** is a sixth repository area, not a sixth destination. Its
first [UART–SDRAM DMA experiment](../src/nand2playground/dma/HAS.md) isolates
host transfer, 16-byte SDRAM line operations, and exact backing-memory readout
from any CPU or OS. Standalone simulation results bound an architecture option;
they do not claim nand2linux integration, fit timing, or physical throughput.
Its first 12.5 MHz memory clock is an explicit comparison with nand2linux's
former DE10-Lite SDRAM profile, not a change to the default 25 MHz rule. The
[chip-to-chip bridge experiment](../src/nand2playground/c2c/HAS.md) defines a
symmetric GPIO link and hop-routed peek/poke/burst protocol between two boards
before any destination adopts it.

## Clocks and board profiles

The default system clock is **25 MHz**. Different clocks require an explicit
owning specification and validation; see the [FPGA BKM](../bkm/bkm_fpga.md).
Mario's [Game Boy-rate enables](../src/nand2mario/core/HAS.md#initial-timebase-interface)
stay inside that domain. Doom's [board wrapper](../src/nand2doom/fpga/HAS.md)
owns SDRAM phase. Canonical Linux runs its CPU, memory controller, caches
and peripherals at **25 MHz**, its SDRAM controller and IO at **100 MHz**, and
its SDRAM device clock at **100 MHz**, nominally **-3 ns** relative to the
controller clock. Pixels remain **25 MHz** on the DE2-115; software-visible
time (CLINT `mtime`, 16550 divisor) keeps 12.5 MHz units, scaled by `CLK_SCALE`.
The [platform owner](../src/nand2linux/platform/HAS.md) and
[DE2-115 clock table](../src/nand2linux/fpga/DE2-115.md#board-facts)
own the clock domains and phase contract.
Intermediate boot profiles do not redefine other destinations.

### nand2linux board

Owner decision: **nand2linux supports the Terasic DE2-115 (Cyclone IV E
EP4CE115) only.** The DE10-Lite (MAX 10 10M50) is not a nand2linux target: its
logic and memory capacity are already exhausted by the current platform, and
the planned nand2linux logic will not fit it. No nand2linux DE10-Lite top,
constraints, build profile, fit contract or tool option is maintained; the
other destinations keep their DE10-Lite flows.

## Implemented checkpoints and evidence

Simulation, native fit/timing and physical behavior are separate gates. Exact
executed revisions and failed attempts retain their original attribution;
later documentation is not a rebuild or a new physical run.

| Project | Available checkpoint/evidence | Remaining destination boundary |
| --- | --- | --- |
| nand2tetris | [Hack ALU/CPU and bounded RAM program smoke](../src/nand2tetris/core/HAS.md); [software toolchain and emulator](../tools/n2t-sw/SPEC.md) with unit and end-to-end Jack evidence; [complete Hack computer](../src/nand2tetris/system/HAS.md) in simulation; [minimal Jack OS and Tetris](../tools/n2t-sw/SPEC.md#tetris) playing in the emulator and on the simulated computer with PS/2 input and captured VGA frames.  [DE2-115 board top, Quartus flow, first synthesis and first physical run](../src/nand2tetris/system/HAS.md#de2-115-board-port): Tetris on the VGA monitor, webcam stills and an advancing frame counter over UART, from the source the board page records as compiled. | Physical keyboard input unproven (no PS/2 keyboard attached; input on the board belongs to the JTAG keyboard and console work). Later source (the UART block read) is simulated but not yet compiled or run on the board. [Showcase pending](../showcase/README.md#replacement-ownership). |
| nand2mario | [LR35902 core](../src/nand2mario/core/HAS.md), [local tools](../tools/n2m-sw/SPEC.md), [memory map and dual-port RAM](../src/nand2mario/memory/HAS.md), [timer](../src/nand2mario/timer/HAS.md), [interrupt flags](../src/nand2mario/interrupts/HAS.md), [joypad](../src/nand2mario/joypad/HAS.md) and [serial port](../src/nand2mario/serial/HAS.md), the [background PPU](../src/nand2mario/video/HAS.md), the [`n2m_system` CPU/program smoke and background frame](../src/nand2mario/system/HAS.md#composition-n2m_system) with timer, joypad, serial and VBlank interrupts, bench-pressed buttons and a serial byte string in simulation, scoped Python/Verilator evidence., the [SDRAM cartridge backing](../src/nand2mario/storage/HAS.md) (adapted MIT controller against an owned device model) and the [UART cartridge loader](../src/nand2mario/uart/HAS.md) with the [`n2m_system` SDRAM boot](../src/nand2mario/system/DV.md#n2m_system-sdram-boot) of a UART-loaded multi-bank image, all simulation evidence | Subsystem checks and the CPU/program smoke do not establish composed gameplay/board/media acceptance; the composed system smoke with audio, captures are not implemented; the [DE10-Lite board top](../src/nand2mario/fpga/HAS.md) is simulated with the SDRAM model; its Quartus fit/timing evidence is recorded with its delivery and it is not programmed ([source lineage](../src/nand2mario/source-lineage.md)). [Showcase pending](../showcase/README.md#replacement-ownership). |
| nand2doom | Integrated cached platform, real Doom simulation, qualified native board work and [actual physical framebuffer samples/webcam evidence](../showcase/doom/README.md). | Capture-specific evidence does not prove arbitrary current-head hardware, exhaustive timing or real-time FPS. |
| nand2linux | Canonical implementation and scoped architectural evidence; [qualified image003](../tools/n2l-linux/SPEC.md#image003-diagnostic-disposition), actual destination OpenSBI/Linux boot and [two actual character/font-memory captures](../showcase/nand2linux/README.md) with loaded-image provenance. | Physical keyboard→VT delivery unproven; driver build/registration is not input proof. Host TUI/Files/concurrent-input acceptance and physical reset acceptance are separate gates, not inferred from boot/media. |
| nand2fabric | Common components exist, but no project CPU/router mesh or distributed-computation result is claimed. | Mesh choices, simulation/native/physical demonstration and [both showcase assets](../showcase/README.md#replacement-ownership) pending. |

Linux's raw image supervisor FAIL remains alongside its exact source/artifact
adjudication; original native/replay FAIL records likewise are not replaced by
separate fit qualification. Boot proves neither all peripherals nor backing-SDRAM
persistence.

## Software, tools and source closure

- **n2t** owns its own standard-library Python toolchain, the
  [Jack compiler, VM translator, assembler, build command and emulator](../tools/n2t-sw/SPEC.md),
  plus the minimal Jack OS and Tetris written in Jack. The ISA is standard Hack
  and the language is Jack; nothing is copied from course or online sources,
  and no self-hosting or RTOS is planned.
- **n2m** implements the Game Boy architecture for existing games. Its
  [assembler/linker and packager](../tools/n2m-sw/SPEC.md) build original test
  programs, not a replacement commercial-game toolchain. Commercial ROMs/assets
  are not redistributable repository inputs by default.
- **n2d** uses an explicit cross-compiler, project startup/runtime and
  [software contract](../src/nand2doom/software/HAS.md), with licensed Doom engine
  and data. Their authorship is not reassigned to AI agents.
- **n2l** uses pinned OpenSBI, Linux, device tree, BusyBox/rootfs and a compatible
  cross-toolchain. [Linux tooling](../tools/n2l-linux/SPEC.md) owns the inputs;
  these images are not interchangeable with Doom firmware.
- **n2f** will own distributed workloads and mesh-specific tooling; protocol,
  runtime/OS choice and demonstration remain unresolved in its architecture owner.

Tracked project source/tools/specifications remain repository-local: no hidden
sibling imports or source symlinks. External Python packages, Verilator, Quartus,
compilers and licensed upstream inputs remain explicit dependencies; the mission
does not require rebuilding the engineering tool ecosystem from scratch.
The [root layout](root-layout.md) separates shared tooling from project policy.
Generated output stays under ignored `workdir/` except the explicit
[showcase](../showcase/README.md)/DevOps publication allowances.

## Open scope choices

- **nand2tetris:** ISA (Hack), language (Jack), toolchain (our own Python
  tools) and software (minimal Jack OS plus Tetris) are decided. The service set
  of the minimal OS is whatever Tetris needs and is fixed by the
  [n2t-sw specification](../tools/n2t-sw/SPEC.md#jack-os); a minimal
  RV32I/text demo is not the destination.
- **Common infrastructure smoke:** the reset/UART/VGA common smoke exercises
  shared components and their interface checks. It does not deliver a mesh or
  own nand2fabric architecture; common pages must not become product mesh owners.
- **Showcase:** nand2tetris and nand2mario captures are pending; nand2linux
  supplies digital character/font-memory media. Presentation of the five
  projects does not create captures or authorize physical operations.

## Reuse without identical architectures

Shared [reset/CDC](../src/common/clock_reset/HAS.md),
[RAM](../src/common/memory/HAS.md), [RV32 register state](../src/common/riscv/HAS.md),
[UART transport](../src/common/uart/HAS.md) and [VGA timing](../src/common/vga/HAS.md)
retain consumer/compatibility gates. A shared UART PHY does not make loaders
compatible; VGA timing does not impose one renderer on Tetris frames, Game Boy
tiles/sprites, Doom indexed pixels, Linux text/font or a mesh demonstration.
CPU policy, memory maps, software and host protocols stay project-owned.
