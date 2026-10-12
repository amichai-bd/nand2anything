# nand2anything

**An AI-run chip factory: owner intent in, verified computer systems on FPGA out.**

[Docs site](https://amichai-bd.github.io/nand2anything/) ·
[n2l perf dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/) ·
[Architecture](wiki/project/architecture.md) ·
[Showcase](wiki/showcase/README.md) ·
[Quick start](#quick-start)

## Why a chip factory?

Traditional chip development coordinates architecture, RTL, verification,
software, physical implementation and bring-up across long engineering cycles.
This repository explores a different operating model: **the human defines the
intended system; an AI-driven engineering factory turns that intent into a
reviewed, reproducible implementation and demonstrated FPGA result.**

The **factory is the product**: reusable agent workflows, architecture and
verification practices, build infrastructure, regression evidence and FPGA
flows. Tetris, Mario, Doom and Linux are progressively more demanding systems
built to test and improve that factory, not separate claims that chip design
has been fully automated. The ambition is to compress the path from intent to
working computer system while keeping human direction, independent review,
and evidence-based engineering. This is an FPGA-based experiment, **not a claim
of tapeout, fabrication, or fully autonomous silicon delivery**.

nand2anything builds complete computer systems in SystemVerilog. The owner
sets each destination; AI agents implement RTL and supporting software,
verify in Verilator, review each other's work and support bring-up on Terasic
FPGA boards. Every demonstrated result is labeled with its evidence class.
Current examples include a Hack computer running Tetris, a Game Boy,
a RISC-V Doom platform and a Linux-capable RV32IMA SoC.

## The factory

```mermaid
flowchart TB
  subgraph build [Design and verify]
    direction LR
    A([Owner intent]) --> B[GitHub issue] --> C[Agent RTL + DV] --> D[Verilator sim] --> E[Independent review]
    D -. fails .-> C
    E -. changes .-> C
  end
  subgraph ship [Integrate and bring up]
    direction LR
    F[CI ci-gate] --> G[Quartus fit] --> H[Board bring-up] --> I([Evidence])
  end
  build --> ship
```

| Part | What it does | Owner |
| --- | --- | --- |
| Common RTL library | Memories, reset/CDC, UART, VGA timing and RISC-V blocks shared where contracts match | [`src/common/`](src/common/README.md) |
| Python DV on Verilator | cocotb tests from single blocks to full systems; Verilator is the only RTL simulator | [DV BKM](wiki/bkm/bkm_dv.md) |
| Build and regression tools | `build.py` targets, leveled `regress.py` runs, recorded regression evidence | [Build SPEC](wiki/tools/build/SPEC.md) · [DevOps BKM](wiki/bkm/bkm_devops.md#regression-evidence) |
| CI | Fast offline unit tests and static checks; the required `ci-gate` check | [CI SPEC](wiki/tools/ci/SPEC.md) |
| Quartus / FPGA flows | 25 MHz default clock, per-board constraints, fit and timing as a separate gate | [FPGA BKM](wiki/bkm/bkm_fpga.md) · [board profiles](wiki/project/architecture.md#clocks-and-board-profiles) |
| Agent workflow | Issue → worktree → draft PR → independent review → merge → cleanup | [AGENTS.md](AGENTS.md) · [skills](.agents/skills/) |
| Evidence classes | `BOARD` physical runs, `SYNTH` Quartus results, `SIM` Verilator or emulator, `DATA` repository data | [Showcase rules](wiki/showcase/README.md#media-and-captions) |

Each capture names its recorded revision in its provenance; it does not
automatically qualify today's source.

## Systems built by the factory

The systems differ in architecture and maturity; they are not one CPU in five
configurations, and the name does not mean every gate is built from NAND.

| Project | What it builds | Checkpoint (summary) | Boards | Showcase |
| --- | --- | --- | --- | --- |
| [nand2linux](src/nand2linux/README.md) | RV32IMA, M/S/U, Sv32 MMU, I/D TLBs and caches, SDRAM, OpenSBI, Linux | Linux boots to a shell on the board; physical keyboard input unproven | DE2-115 | [Linux](wiki/showcase/nand2linux/README.md) |
| [nand2doom](src/nand2doom/README.md) | Cached RV32IM machine-mode platform, SDRAM, indexed framebuffer, bare-metal Doom | Board framebuffer readbacks of recorded builds; no FPS claim | DE10-Lite, DE2-115 | [Doom](wiki/showcase/doom/README.md) |
| [nand2mario](src/nand2mario/README.md) | Game Boy LR35902 CPU, MBC1, PPU, DMA, SDRAM, VGA, silent APU; not RISC-V | Games played on the board and in Verilator | DE10-Lite, DE2-115 | [Mario](wiki/showcase/nand2mario/README.md) |
| [nand2tetris](src/nand2tetris/README.md) | Hack CPU/computer, Python Jack toolchain, minimal Jack OS, Tetris | Simulation coverage and a recorded [DE2-115 Tetris run](wiki/src/nand2tetris/system/HAS.md#de2-115-board-port); keyboard unproven | DE2-115 | [Tetris](wiki/showcase/tetris/README.md) |
| [nand2fabric](wiki/src/nand2fabric/README.md) | RISC-V processors on a router mesh | Architectural destination only | none yet | none |

The [architecture overview](wiki/project/architecture.md#implemented-checkpoints-and-evidence)
owns full status and limits.

### nand2linux

<table>
<tr>
<td width="33%" valign="top"><a href="wiki/showcase/nand2linux/README.md#opensbi-boot-and-a-live-shell"><img src="wiki/showcase/nand2linux/de2-115-uart-boot.gif" width="240" alt="Board UART capture, not VGA: the OpenSBI v1.3 banner and boot tables on the DE2-115, then the Linux kernel log up to the shell prompt, rendered as a green terminal"></a><br><sub><code>BOARD · DE2-115 · 2026-10-11</code></sub><br><sub>OpenSBI to shell, UART capture, not VGA</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/nand2linux/README.md#opensbi-boot-and-a-live-shell"><img src="wiki/showcase/nand2linux/de2-115-shell.gif" width="240" alt="A live shell on the DE2-115 Linux VGA console: pwd, ls, ls /, uname -a, cat /proc/cpuinfo, free and top typed at human speed, read live from VGA text memory"></a><br><sub><code>BOARD · DE2-115 · 2026-10-11</code></sub><br><sub>Live shell, VGA text memory read live</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/nand2linux/README.md#live-vga-text-readouts-on-the-de2-115"><img src="wiki/showcase/nand2linux/de2-115-donut.gif" width="240" alt="The donut demo spinning an ASCII torus on the DE2-115 Linux VGA console, read live from VGA text memory"></a><br><sub><code>BOARD · DE2-115 · 2026-10-10</code></sub><br><sub>Donut demo, VGA text memory, real time</sub></td>
</tr>
<tr>
<td valign="top"><a href="wiki/showcase/nand2linux/README.md#live-vga-text-readouts-on-the-de2-115"><img src="wiki/showcase/nand2linux/de2-115-boot.gif" width="240" alt="Linux 6.12 booting on the DE2-115: the VGA text console takes over, the kernel log scrolls and the shell prompt appears, read live from VGA text memory"></a><br><sub><code>BOARD · DE2-115 · 2026-10-10</code></sub><br><sub>Console boot, VGA text memory, real time</sub></td>
<td valign="top"><a href="wiki/showcase/nand2linux/simulation/README.md"><img src="wiki/showcase/nand2linux/simulation/donut.gif" width="240" alt="Time-compressed Verilator simulation of the nand2linux donut demo over UART"></a><br><sub><code>SIM · Verilator</code></sub><br><sub>Donut over UART, time-compressed</sub></td>
</tr>
</table>

### nand2doom

<table>
<tr>
<td width="33%" valign="top"><a href="wiki/showcase/doom/2026-10-08/README.md"><img src="wiki/showcase/doom/2026-10-08/sampled.gif" width="240" alt="Three sampled Doom framebuffer readbacks from the physical DE2-115: the Freedoom starting room, the room after a Right turn, and a side alcove after a second Right turn"></a><br><sub><code>BOARD · DE2-115 · 2026-10-08</code></sub><br><sub>Framebuffer readback, 1 s samples</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/doom/README.md#webcam-photograph"><img src="wiki/showcase/doom/webcam-vga.png" width="240" alt="Webcam photograph of the physical VGA monitor showing the Doom room, weapon and HUD"></a><br><sub><code>BOARD · DE10-Lite · 2026-09-18</code></sub><br><sub>Webcam photograph of the monitor</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/doom/README.md#uart-framebuffer-samples"><img src="wiki/showcase/doom/sampled.gif" width="240" alt="Three sampled Doom framebuffer readbacks from the physical DE10-Lite"></a><br><sub><code>BOARD · DE10-Lite · 2026-09-18</code></sub><br><sub>Framebuffer readback, 1 s samples</sub></td>
</tr>
</table>

### nand2mario

<table>
<tr>
<td width="33%" valign="top"><a href="src/nand2mario/sw/roms/private/README.md#media-captions"><img src="src/nand2mario/sw/roms/private/media/sml-board-de2-115.gif" width="200" alt="Super Mario Land on a physical DE2-115: title screen, World 1-1 after Start, Mario jumping a Goomba while Right is held, and after a lost life the hit question block after A"></a><br><sub><code>BOARD · DE2-115 · 2026-10-10</code></sub><br><sub>Super Mario Land, frame-store snapshots</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/square-fall.gif" width="200" alt="Square Fall on the DE2-115 board: title, board, cursor moves, A clears a chain"></a><br><sub><code>BOARD · DE2-115 · 2026-10-10</code></sub><br><sub>Square Fall, frame-store snapshots</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/webcam-square-fall.jpg" width="240" alt="Webcam photograph of the DE2-115 and its VGA monitor running Square Fall"></a><br><sub><code>BOARD · DE2-115 · 2026-10-10</code></sub><br><sub>Webcam photograph, Square Fall</sub></td>
</tr>
<tr>
<td valign="top"><a href="src/nand2mario/sw/roms/private/README.md#media-captions"><img src="src/nand2mario/sw/roms/private/media/sml-gameplay.gif" width="200" alt="Super Mario Land on the nand2anything n2m_system RTL in Verilator: power-on, title screen, Start, then Mario running right and jumping through World 1-1"></a><br><sub><code>SIM · Verilator</code></sub><br><sub>Super Mario Land on <code>n2m_system</code> RTL</sub></td>
<td valign="top"><a href="wiki/showcase/nand2mario/README.md#games-gallery-all-pinned-rom-only-homebrew"><img src="wiki/showcase/nand2mario/games-gallery.png" width="200" alt="Gallery of seven homebrew games rendered by n2m_system in Verilator simulation"></a><br><sub><code>SIM · Verilator</code></sub><br><sub>Seven pinned homebrew games</sub></td>
</tr>
</table>

### nand2tetris

<table>
<tr>
<td width="33%" valign="top"><a href="wiki/showcase/tetris/README.md#historical-webcam-photograph"><img src="wiki/showcase/tetris/webcam-vga.jpg" width="240" alt="Webcam photograph of a physical VGA monitor showing a Tetris well from the first DE2-115 run"></a><br><sub><code>BOARD · DE2-115 · PR #97</code></sub><br><sub>Webcam photograph, first board run</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/tetris/README.md"><img src="wiki/showcase/tetris/sampled.gif" width="240" alt="Three Hack emulator screen-memory samples of the original Tetris program: spawn, gravity drop and left move"></a><br><sub><code>SIM · Hack emulator</code></sub><br><sub>Screen memory, 1 s samples</sub></td>
<td width="33%" valign="top"><a href="wiki/showcase/tetris/README.md#architecture-and-tests"><img src="wiki/showcase/tetris/system-hierarchy.svg" width="240" alt="hack_computer elaborated RTL instance hierarchy"></a><br><sub><code>DATA · RTL diagram</code></sub><br><sub>Elaborated instance hierarchy</sub></td>
</tr>
</table>

### nand2fabric

Multiple RISC-V processors on a router mesh: an
[architectural destination](wiki/src/nand2fabric/README.md) with no
implementation or media yet.

## Progression and next frontiers

Each project raises the complexity of the *system* and the demands on the
factory, rather than representing variants of a single CPU:

- **Tetris:** a complete small computer and software stack.
- **Mario:** a different CPU architecture, cartridge compatibility and
  peripheral timing.
- **Doom:** a RISC-V platform with caches, SDRAM and graphics.
- **Linux:** privilege modes, virtual memory, firmware, OS boot and a shell.
- **Fabric (planned):** multiple processors connected by a router mesh;
  architecture only, no demonstrated implementation yet.

Longer-term ideas such as AI-inference systems are *aspirations*, not
implemented projects or verified hardware results. The
[architecture and evidence ledger](wiki/project/architecture.md#implemented-checkpoints-and-evidence)
remains authoritative for exactly what has been demonstrated.

## By the numbers

Repository data at commit `6749097`, not board evidence. Each panel links to
its project's "Architecture and tests" section.

<table>
<tr>
<td width="50%"><a href="wiki/showcase/nand2linux/README.md#architecture-and-tests"><img src="wiki/showcase/nand2linux/project-stats.svg" width="380" alt="nand2linux project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a></td>
<td width="50%"><a href="wiki/showcase/doom/README.md#architecture-and-tests"><img src="wiki/showcase/doom/project-stats.svg" width="380" alt="nand2doom project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a></td>
</tr>
<tr>
<td><a href="wiki/showcase/nand2mario/README.md#architecture-and-tests"><img src="wiki/showcase/nand2mario/project-stats.svg" width="380" alt="nand2mario project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a></td>
<td><a href="wiki/showcase/tetris/README.md#architecture-and-tests"><img src="wiki/showcase/tetris/project-stats.svg" width="380" alt="nand2tetris project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a></td>
</tr>
</table>

## Quick start

No board, Quartus or ROM needed. Prerequisites: Python 3.12+, a C++ compiler
and Make, Verilator **5.052** and **cocotb 2.1.0**
([host setup](wiki/bkm/bkm_host.md)). Run the Hack ALU test, which checks all
64 control combinations:

```bash
git clone https://github.com/amichai-bd/nand2anything.git && cd nand2anything
python3 tools/build/build.py list             # discover targets
python3 tools/build/build.py test hack_alu    # compile and run; output in workdir/
python3 tools/build/build.py test hack_program_smoke
python3 tools/host/host_check.py check        # full host readiness, including Quartus
```

Next: [Tetris commands](src/nand2tetris/README.md),
[nand2mario quick start](src/nand2mario/README.md#simulation-quick-start),
[build SPEC](wiki/tools/build/SPEC.md) for seeds, waves and larger flows.

## Repository map and docs

| Path | Contents |
| --- | --- |
| `src/` | `common/` shared RTL and DV, one folder per project, `nand2playground/` isolated experiments |
| `tools/` | Shared Python build, regression, CI and capture tools |
| `cfg/` | Target, regression and CI configuration |
| `wiki/` | Architecture, specifications, DV plans, BKMs and the showcase |
| `.agents/skills/` | Repeatable agent procedures |
| `workdir/` | All generated output; ignored |

[Wiki index](wiki/README.md) · [Tools index](tools/README.md) ·
[Root layout](wiki/project/root-layout.md) · [Agent contract](AGENTS.md) ·
[Open issues](https://github.com/amichai-bd/nand2anything/issues)

## Licensing

Use original or properly licensed software and assets. Game Boy compatibility
is not permission to redistribute commercial ROMs. Doom, Linux and other
upstream inputs keep their own licenses and notices
([Freedoom](wiki/showcase/doom/FREEDOOM-COPYING.txt),
[Linux font](wiki/showcase/nand2linux/LINUX-FONT-NOTICE.md)).

> **Private repository only.** Super Mario Land is proprietary Nintendo content
> from the owner's own cartridge ([notice](src/nand2mario/sw/roms/private/README.md)).
> Before any public release, remove both Super Mario Land images (board and
> simulation), their media and the ROM, and purge them from history.
