# Project architectures

This page owns the five destinations and the distinction between goals,
implemented checkpoints and evidence. The mission is to demonstrate that AI
agents can design, implement, verify, debug and bring up increasingly complex
computer systems on real FPGA hardware. The human owns product direction;
agents execute engineering through independently reviewed delivery. Existing
owner-authored work and upstream software retain their authorship and licenses.

Project HAS/MAS pages own detailed behavior; tool PRD/SPEC pages own commands.
These are different architectures, not five configurations of one CPU or a
requirement to implement every gate literally from NAND primitives.

## Target comparison

These are destinations, not assertions of delivered features. DE10-Lite is the
initial FPGA target; mesh size and board mapping remain unselected.

| Project | CPU/execution and memory | Display and software/tools | Complexity added |
| --- | --- | --- | --- |
| **nand2tetris** | Our own simple computer and simple FPGA I/O. Destination ISA and detailed memory organization remain unresolved; retained Hack is a checkpoint, not an implicit new ISA decision. | Tetris on our own tools/compiler, minimal RTOS and game software, with dedicated VGA frame-display hardware. Inspired by [Nand to Tetris](https://www.nand2tetris.org/); no self-hosting or detailed RTOS design presumed. [Owner](../src/nand2tetris/README.md). | Complete small hardware-to-game stack. |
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
approved SDRAM profile, not a change to the default 25 MHz rule.

## Clocks and board profiles

The default system clock is **25 MHz**. Different clocks require an explicit
owning specification and validation; see the [FPGA BKM](../bkm/bkm_fpga.md).
Mario's [Game Boy-rate enables](../src/nand2mario/core/HAS.md#initial-timebase-interface)
stay inside that domain. Doom's [board wrapper](../src/nand2doom/fpga/HAS.md)
owns SDRAM phase. Canonical Linux has an approved **12.5 MHz** CPU/CLINT/controller
and phase-shifted SDRAM clock, with **25 MHz** pixels; its
[platform owner](../src/nand2linux/platform/HAS.md) records this exception.
Intermediate boot profiles and this exception do not redefine other destinations.

## Implemented checkpoints and evidence

Simulation, native fit/timing and physical behavior are separate gates. Exact
executed revisions and failed attempts retain their original attribution;
later documentation is not a rebuild or a new physical run.

| Project | Available checkpoint/evidence | Remaining destination boundary |
| --- | --- | --- |
| nand2tetris | [Legacy Hack ALU/CPU and bounded RAM program smoke](../src/nand2tetris/core/HAS.md). | Complete compiler/minimal-RTOS/Tetris/FPGA stack not delivered; ISA/software choices and #71 scope need reconciliation. [Showcase pending](../showcase/README.md#replacement-ownership). |
| nand2mario | [LR35902 core](../src/nand2mario/core/HAS.md), [local tools](../tools/n2m-sw/PRD.md), [dual-port RAM](../src/nand2mario/memory/HAS.md), scoped Python/Verilator evidence. | Subsystem checks do not establish composed gameplay/board/media acceptance; [migration sequence](../src/nand2mario/migration.md), #54 and #78 retain that work. [Showcase pending](../showcase/README.md#replacement-ownership). |
| nand2doom | Integrated cached platform, real Doom simulation, qualified native board work and [actual physical framebuffer samples/webcam evidence](../showcase/doom/README.md). | Capture-specific evidence does not prove arbitrary current-head hardware, exhaustive timing or real-time FPS. |
| nand2linux | Canonical implementation/scoped architectural evidence (#102/#63); [qualified image003](../tools/n2l-linux/IMAGE003_QUALIFICATION.md), actual destination OpenSBI/Linux boot and [two actual character/font-memory captures](../showcase/nand2linux/README.md) with loaded-image provenance. | Physical keyboard→VT delivery unproven; driver build/registration is not input proof. Host TUI/Files/concurrent-input acceptance (#108) and physical reset acceptance (#88) remain separate, not inferred from boot/media. |
| nand2fabric | Common components exist, but no project CPU/router mesh or distributed-computation result is claimed. | Mesh choices, simulation/native/physical demonstration and [both showcase assets](../showcase/README.md#replacement-ownership) pending. |

Linux's raw image supervisor FAIL remains alongside its exact source/artifact
adjudication; original native/replay FAIL records likewise are not replaced by
separate fit qualification. Boot proves neither all peripherals nor backing-SDRAM
persistence. Retired cacheless pages are history, not a current platform choice.

## Software, tools and source closure

- **n2t** owns the compiler/tools, minimal RTOS and Tetris goal; language, ISA,
  scheduling/services and self-hosting are not selected here.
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

## Scope reconciliation before further implementation

The owner's #89 clarification supersedes conflicting destination guidance from
closed #70; historical source and acceptance are not rewritten.

- [#71](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/71)
  is on hold for owner-aligned re-scoping: its minimal RV32I/text-demo proposal
  is **not** the approved full-stack Tetris destination or an ISA selection.
  Resolve ISA/software scope and revise acceptance before implementation;
  preserve the Hack checkpoint and historical issue text.
- [#18](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/18)
  is a bounded **common infrastructure** reset/UART/VGA smoke, retaining
  #7/#8/#9/#16 dependencies and interface checks. It does not deliver a mesh or
  own nand2fabric architecture. Reconcile its project wording before implementation;
  proposed common/fabric pages must not become product mesh owners.
- #77/#78 own n2t/n2m capture follow-ups; #79 supplies current Linux digital
  media. #89 specifies five-project presentation without creating captures,
  authorizing physical operations or closing unrelated issues.

## Reuse without identical architectures

Shared [reset/CDC](../src/common/clock_reset/HAS.md),
[RAM](../src/common/memory/HAS.md), [RV32 register state](../src/common/riscv/HAS.md),
[UART transport](../src/common/uart/HAS.md) and [VGA timing](../src/common/vga/HAS.md)
retain consumer/compatibility gates. A shared UART PHY does not make loaders
compatible; VGA timing does not impose one renderer on Tetris frames, Game Boy
tiles/sprites, Doom indexed pixels, Linux text/font or a mesh demonstration.
CPU policy, memory maps, software and host protocols stay project-owned.
