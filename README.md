# nand2anything

**Live n2l performance dashboard:** [https://amichai-bd.github.io/nand2anything/n2l-perf/](https://amichai-bd.github.io/nand2anything/n2l-perf/)

**Build the computer. Run the game. Boot Linux.**

nand2anything explores complete computer systems in SystemVerilog: a Hack
computer running Tetris, Game Boy-compatible hardware, a RISC-V Doom platform,
and a Linux-capable RV32IMA system. A RISC-V processor mesh is the next
architectural destination, not an implemented product.

The mission is AI-assisted hardware engineering with real verification and FPGA
bring-up: the human sets direction, agents implement and independently review,
and evidence separates what is simulated from what has run on a board.
Owner-authored designs and upstream software retain their authorship and licenses.

[Project architectures](wiki/project/architecture.md) ·
[Screen showcase](wiki/showcase/README.md) ·
[Simulation quick-start](#simulation-quick-start) ·
[Documentation](wiki/README.md)

## Screens from the machines

### Doom · BOARD: DE2-115, physical framebuffer readback

<a href="wiki/showcase/doom/2026-10-08/README.md"><img src="wiki/showcase/doom/2026-10-08/sampled.gif" width="320" alt="Three sampled Doom framebuffer readbacks from the physical DE2-115: the Freedoom starting room, the room after a Right turn, and a side alcove after a second Right turn"></a>

[Static PNG](wiki/showcase/doom/2026-10-08/frame-041.png) ·
[Acquisition and qualification](wiki/showcase/doom/2026-10-08/README.md#acquisition-and-qualification) ·
[Recorded build](wiki/showcase/doom/2026-10-08/provenance.json) ·
[Freedoom notice](wiki/showcase/doom/FREEDOOM-COPYING.txt)

**BOARD: physical Terasic DE2-115, October 8, 2026**, from source commit
`206b4f74` at 25 MHz after a fresh SOF program and verified firmware/Freedoom
load. Three coherent framebuffer and palette snapshots, read back over the UART
at completed gameplay frames 41, 81 and 126, with one Right turn between each.
The loop uses 1000 ms editorial samples; capture pauses execution. It is
hardware memory readback, not a photograph, an electrical VGA capture or
measured real-time FPS. The earlier
[DE10-Lite gallery of September 18, 2026](wiki/showcase/doom/README.md#uart-framebuffer-samples)
keeps its original files and webcam photograph.

<a href="wiki/showcase/doom/README.md#architecture-and-tests"><img src="wiki/showcase/doom/project-stats.svg" width="720" alt="nand2doom project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a>

**nand2doom in numbers, repository data, not board evidence:** code and tests counted at commit `6749097`, hardware size from the RTL diagram, FPGA fit from recorded evidence only. The [nand2doom showcase page](wiki/showcase/doom/README.md#architecture-and-tests) adds its elaborated hierarchy and a level0 regression replay.

### Linux · DE2-115 OpenSBI boot and a live shell

<a href="wiki/showcase/nand2linux/README.md#opensbi-boot-and-a-live-shell"><img src="wiki/showcase/nand2linux/de2-115-uart-boot.gif" width="640" alt="Board UART capture, not VGA: the OpenSBI v1.3 banner and boot tables on the DE2-115, then the Linux kernel log up to the shell prompt, rendered as a green terminal"></a>

<a href="wiki/showcase/nand2linux/README.md#opensbi-boot-and-a-live-shell"><img src="wiki/showcase/nand2linux/de2-115-shell.gif" width="640" alt="A live shell on the DE2-115 Linux VGA console: pwd, ls, ls /, uname -a, cat /proc/cpuinfo, free and top typed at human speed, read live from VGA text memory"></a>

**Top: board UART capture, not VGA.** OpenSBI prints only to the UART in
this design; the VGA monitor stays dark until the Linux VGA console driver loads
its font. The GIF replays the real console bytes the **DE2-115** sent from CPU
release to the shell prompt, at their real arrival times, drawn in green so
it is never mistaken for a VGA readout. Two editorial holds are added, 4 s on
the complete OpenSBI banner and 3 s on its domain and hart table; the rest
plays in real time with no speed-up. **Bottom: the VGA console, read live, in
real time.** The commands were typed at human speed through the JTAG keyboard
and the 80x30 text memory was read out while Linux ran (1281 readouts, none
lost). Each readout is a sequential memory read of about 14 ms, **not an
atomic raster or a photograph**. Captured **October 11, 2026**, from main `58334368`.
[Capture method and evidence](wiki/showcase/nand2linux/README.md#opensbi-boot-and-a-live-shell) ·
[Manifest](wiki/showcase/nand2linux/de2-115-vga-manifest.json)

### Linux · DE2-115 boot and donut, read live from VGA memory

<a href="wiki/showcase/nand2linux/README.md"><img src="wiki/showcase/nand2linux/de2-115-boot.gif" width="640" alt="Linux 6.12 booting on the DE2-115: the VGA text console takes over, the kernel log scrolls and the shell prompt appears, read live from VGA text memory"></a>

<a href="wiki/showcase/nand2linux/README.md"><img src="wiki/showcase/nand2linux/de2-115-donut.gif" width="640" alt="The donut demo spinning an ASCII torus on the DE2-115 Linux VGA console, read live from VGA text memory"></a>

[Capture method and evidence](wiki/showcase/nand2linux/README.md#live-vga-text-readouts-on-the-de2-115) ·
[Manifest](wiki/showcase/nand2linux/de2-115-vga-manifest.json) ·
[Webcam check](wiki/showcase/nand2linux/de2-115-webcam-donut.jpg) ·
[Linux font notice](wiki/showcase/nand2linux/LINUX-FONT-NOTICE.md)

Linux booting from just before the VGA console takes over to the shell prompt,
then the donut demo. Both play in **real time** and were captured on the
**DE2-115, October 10, 2026**, from main `c9c2fa59`. The host read the 80x30
character memory through the hardware UART bridge while Linux kept running, at
most one readout every 30 ms, and no readout was lost. The frames use the
kernel font and color, which were checked against the board's font RAM and
registers. Recording leaves the boot unchanged: prompt and kernel times match
unrecorded boots. Each readout is a sequential memory read, **not an atomic
raster or a photograph**. Earlier DE10-Lite captures remain on the
[Linux showcase page](wiki/showcase/nand2linux/README.md#earlier-de10-lite-media).

**Linux · Verilator simulation (not board evidence):** animated terminal
captures of [OpenSBI banner](wiki/showcase/nand2linux/simulation/boot-banner.svg),
[Linux boot](wiki/showcase/nand2linux/simulation/linux-boot.svg),
[`pwd`](wiki/showcase/nand2linux/simulation/pwd.svg),
[`echo`](wiki/showcase/nand2linux/simulation/echo.svg),
[`top`](wiki/showcase/nand2linux/simulation/top.svg) and
[`donut`](wiki/showcase/nand2linux/simulation/donut.svg) from RTL simulation
with SDRAM preload (boot-ROM loader skipped), a fast SDRAM model and
time-compressed playback — [shortcuts and recipe](wiki/showcase/nand2linux/simulation/README.md).

<img src="wiki/showcase/nand2linux/simulation/donut.gif" width="640" alt="Time-compressed Verilator simulation of the nand2linux donut demo over UART">

GIF versions: [boot](wiki/showcase/nand2linux/simulation/boot-banner.gif) ·
[Linux](wiki/showcase/nand2linux/simulation/linux-boot.gif) ·
[pwd](wiki/showcase/nand2linux/simulation/pwd.gif) ·
[echo](wiki/showcase/nand2linux/simulation/echo.gif) ·
[top](wiki/showcase/nand2linux/simulation/top.gif) ·
[donut](wiki/showcase/nand2linux/simulation/donut.gif)

<a href="wiki/showcase/nand2linux/README.md#architecture-and-tests"><img src="wiki/showcase/nand2linux/project-stats.svg" width="720" alt="nand2linux project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a>

**nand2linux in numbers, repository data, not board evidence:** code and tests counted at commit `6749097`, hardware size from the RTL diagram, FPGA fit from recorded evidence only. The [nand2linux showcase page](wiki/showcase/nand2linux/README.md#architecture-and-tests) adds its elaborated hierarchy and a level0 regression replay.

### Tetris · emulator screen-memory simulation

<a href="wiki/showcase/tetris/README.md"><img src="wiki/showcase/tetris/sampled.gif" width="512" alt="Three Hack emulator screen-memory samples of the original Tetris program: spawn, gravity drop and left move"></a>

[Static PNG](wiki/showcase/tetris/frame-001.png) ·
[Capture recipe and evidence](wiki/showcase/tetris/README.md#reconstructing-the-media) ·
[Recorded source and provenance](wiki/showcase/tetris/provenance.json) ·
[Original software and notices](src/nand2tetris/README.md)

Three **Hack emulator simulation** samples of the original Jack Tetris program,
rendered from its 1-bit screen memory. The loop uses 1000 ms editorial samples,
not real-time FPS, Verilator raster capture or physical FPGA readback.
The separately recorded [physical Tetris run](wiki/src/nand2tetris/fpga/DE2-115.md)
is a different evidence class.

<a href="wiki/showcase/tetris/README.md#architecture-and-tests"><img src="wiki/showcase/tetris/project-stats.svg" width="720" alt="nand2tetris project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a>

**nand2tetris in numbers, repository data, not board evidence:** code and tests counted at commit `6749097`, hardware size from the RTL diagram, FPGA fit from recorded evidence only. The [nand2tetris showcase page](wiki/showcase/tetris/README.md#architecture-and-tests) adds its elaborated hierarchy and a level0 regression replay.

### Super Mario Land · BOARD: DE2-115, frame-store snapshots

<img src="src/nand2mario/sw/roms/private/media/sml-board-de2-115.gif" width="480" alt="Super Mario Land on a physical DE2-115: title screen, World 1-1 after Start, Mario jumping a Goomba while Right is held, and after a lost life the hit question block after A"> <img src="src/nand2mario/sw/roms/private/media/sml-board-de2-115-webcam.jpg" width="480" alt="Webcam photograph of the DE2-115 and its VGA monitor showing Super Mario Land World 1-1">

**BOARD: physical Terasic DE2-115, 2026-10-10.** The board ran SOF
`e709dc42…a601e4` (25 MHz, all corners met), built from source commit
`132ea2b9` ([#397](https://github.com/amichai-bd/nand2anything/pull/397)). The cartridge was loaded over the UART and
played with the JTAG keyboard. The four frames are snapshots of the displayed
160x144 frame, read back over the UART (not an electrical VGA capture), at
1000 ms editorial spacing: title, Start, Right held, A. Mario lost a life to
the Goomba before the A frame, which shows the restart (MARIO×01). The photograph is an
unchanged board-webcam still. [Provenance](src/nand2mario/sw/roms/private/media/sml-board-de2-115-provenance.json).

### Super Mario Land · Verilator RTL simulation, framebuffer extracted

<img src="src/nand2mario/sw/roms/private/media/sml-gameplay.gif" width="480" alt="Super Mario Land on the nand2anything n2m_system RTL in Verilator: power-on, title screen, Start, then Mario running right and jumping through World 1-1">

<img src="src/nand2mario/sw/roms/private/media/sml-frame-0150.png" width="160" alt="Title screen"> <img src="src/nand2mario/sw/roms/private/media/sml-frame-0330.png" width="160" alt="Mario mid-jump in World 1-1, time 397"> <img src="src/nand2mario/sw/roms/private/media/sml-frame-0420.png" width="160" alt="Running right"> <img src="src/nand2mario/sw/roms/private/media/sml-frame-0560.png" width="160" alt="Jumping over a pipe">

**Verilator RTL simulation of nand2anything hardware, framebuffer extracted.**
Every frame is the 160x144 `pixel_shade_o` stream of the full `n2m_system` RTL
(not an emulator), 638 consecutive frames at 25 MHz with scripted joypad input:
power-on, title, Start, then Right held with A jumps. The GIF holds 319
frames, every second captured frame (0, 2, ..., 636), at about 33.4 ms each
(3/3/4 cs delays, 10.66 s total), which is real-time speed; DMG palette, 2x scale.
The DMG boot ROM is not modelled, so there is no Nintendo logo scroll; the
cartridge starts at 0x0100. Not a board capture. **No sound:** the APU is
silent (full register behaviour, no audio output), so the GIF has no audio
by design. Recorded at commit `6554b95`
([#439](https://github.com/amichai-bd/nand2anything/pull/439)); the capture
needs the owner's private ROM and is not reproducible from a public checkout.

> **Private repository only.** Super Mario Land is proprietary Nintendo
> content from the owner's own cartridge
> ([notice](src/nand2mario/sw/roms/private/README.md)). Remove both Super Mario
> Land sections above (BOARD and simulation), their media and the ROM, and purge
> them from history, before any public release.

### Mario · homebrew games, BOARD: DE2-115, frame-store snapshots

<a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/max-pirate.gif" width="192" alt="Max Pirate on the DE2-115 board"></a> <a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/square-fall.gif" width="192" alt="Square Fall on the DE2-115 board"></a> <a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/unstoppable-knight.gif" width="192" alt="Unstoppable Knight on the DE2-115 board"></a> <a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/stackdrop.gif" width="192" alt="Stackdrop on the DE2-115 board"></a> <a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/springtrail.gif" width="192" alt="Springtrail on the DE2-115 board"></a>

<a href="wiki/showcase/nand2mario/board/README.md"><img src="wiki/showcase/nand2mario/board/webcam-square-fall.jpg" width="640" alt="Webcam photograph of the DE2-115 and its VGA monitor running Square Fall"></a>

**BOARD: physical Terasic DE2-115, 2026-10-10**, the same SOF as above. Three
pinned homebrew games and the two original nand2mario games, each loaded over
the UART, played with the JTAG keyboard and read back as four displayed-frame
snapshots at 1000 ms editorial spacing. All five passed.
[Results, credits and provenance](wiki/showcase/nand2mario/board/README.md).

### Mario · pinned homebrew games, Verilator system simulation

<a href="wiki/showcase/nand2mario/README.md"><img src="wiki/showcase/nand2mario/games-title-strip.png" width="640" alt="Title screens of Max Pirate, Square Fall and Unstoppable Knight rendered by the nand2mario Game Boy RTL in Verilator simulation"></a>

<a href="wiki/showcase/nand2mario/README.md"><img src="wiki/showcase/nand2mario/max-pirate.gif" width="213" alt="Max Pirate simulation samples"></a> <a href="wiki/showcase/nand2mario/README.md"><img src="wiki/showcase/nand2mario/square-fall.gif" width="213" alt="Square Fall simulation samples"></a> <a href="wiki/showcase/nand2mario/README.md"><img src="wiki/showcase/nand2mario/unstoppable-knight.gif" width="213" alt="Unstoppable Knight simulation samples"></a>

<a href="wiki/showcase/nand2mario/README.md#games-gallery-all-pinned-rom-only-homebrew"><img src="wiki/showcase/nand2mario/games-gallery.png" width="640" alt="Gallery of seven homebrew games rendered by n2m_system in Verilator simulation"></a>

[Capture recipe, credits and licences](wiki/showcase/nand2mario/README.md) ·
[Recorded source and provenance](wiki/showcase/nand2mario/provenance.json)

Seven pinned homebrew games (three #395-qualified, four showcase-only runs; per-game
status, licences and credits in the [showcase page](wiki/showcase/nand2mario/README.md))
rendered by the full `n2m_system` RTL in **Verilator simulation**, sampled at scripted input steps. The loops use
1000 ms editorial samples, not measured FPS, and are **not board captures**;
the board captures are the separately labelled section above.
See the [current project checkpoint](src/nand2mario/README.md).

<a href="wiki/showcase/nand2mario/README.md#architecture-and-tests"><img src="wiki/showcase/nand2mario/project-stats.svg" width="720" alt="nand2mario project stats: lines of code and files by category, regression entries by level, elaborated hardware size and the recorded FPGA fit"></a>

<a href="wiki/src/nand2mario/rtl-diagram/README.md"><img src="wiki/showcase/nand2mario/system-hierarchy.svg" width="720" alt="n2m_system elaborated RTL instance hierarchy generated from the tools/rtl_diagram system profile"></a>

<a href="wiki/showcase/nand2mario/regress-level0-summary.json"><img src="wiki/showcase/nand2mario/build-and-tests.svg" width="720" alt="Animated replay of a real nand2mario level0 regression run: 56 of 56 entries passed"></a>

**nand2mario in numbers, repository data, not board evidence:** code and tests counted at commit `6749097`, hardware size from the RTL diagram, FPGA fit from recorded evidence only. The block diagram is the Verilator-elaborated `n2m_system` instance hierarchy from the published [RTL diagram](wiki/src/nand2mario/rtl-diagram/README.md) (containment only, no invented connections). The replay is one recorded `regress.py run --area mario --level level0 --jobs 2` at main commit `6749097` (56/56 PASS); the [raw summary](wiki/showcase/nand2mario/regress-level0-summary.json) is the record. The [nand2mario showcase page](wiki/showcase/nand2mario/README.md#architecture-and-tests) owns the panel captions.

Each demonstration identifies its recorded revision in the linked provenance;
it does not automatically qualify today's source. The
[screen showcase](wiki/showcase/README.md) owns acquisition limits and notices.
Board media of the Linux OpenSBI banner and shell is tracked separately in
[#533](https://github.com/amichai-bd/nand2anything/issues/533).

## Pick a destination

These projects have different architectures and different levels of maturity.
They are not five configurations of one CPU, and the name does not require
every gate to be built literally from NAND primitives.

| Project | What it builds | Current checkpoint and limits | Board |
| --- | --- | --- | --- |
| [nand2tetris](src/nand2tetris/README.md) | Hack CPU/computer, Python Jack compiler → VM translator → assembler, minimal Jack OS, and Tetris. | Emulator and RTL simulation coverage; a revision-qualified [DE2-115 physical Tetris run](wiki/src/nand2tetris/fpga/DE2-115.md). Physical keyboard input remains unproven. | DE2-115 |
| [nand2mario](src/nand2mario/README.md) | Game Boy-compatible LR35902 CPU, cartridge banking, PPU, DMA, timer, joypad, silent APU (full register behaviour, no audio output), SDRAM, and VGA. Not RISC-V. | Composed gameplay demonstrated in Verilator RTL simulation (SML, pinned games); physical-board acceptance not established. | DE10-Lite (DE2-115 pending [#397](https://github.com/amichai-bd/nand2anything/pull/397)) |
| [nand2doom](src/nand2doom/README.md) | Cached RV32IM machine-mode platform, SDRAM, indexed framebuffer/VGA, and bare-metal Doom. No MMU or Linux. | Integrated simulation and [physical display evidence](wiki/showcase/doom/README.md) for recorded builds, not a blanket current-head hardware or performance claim. | DE10-Lite |
| [nand2linux](src/nand2linux/README.md) | RV32IMA CPU with M/S/U privilege, Sv32 MMU, I/D TLBs and caches, SDRAM, OpenSBI, and Linux. | [Real-time DE2-115 boot and donut captures](wiki/showcase/nand2linux/README.md#live-vga-text-readouts-on-the-de2-115) read live from VGA text memory, plus earlier DE10-Lite captures; the [current supported board is DE2-115 only](wiki/project/architecture.md#nand2linux-board). Boot does not prove every peripheral or physical keyboard input. | DE2-115 |
| [nand2fabric](wiki/src/nand2fabric/README.md) | Multiple RISC-V processors communicating through a router mesh. | Architectural destination only: no implemented mesh or distributed-computation result is claimed. | none (architectural) |

The [canonical architecture overview](wiki/project/architecture.md) owns the
full status, board profiles, and remaining acceptance boundaries. Historical
captures demonstrate their recorded revisions, not an automatic qualification
of today's source.

### nand2mario quick-start

All of these run in Verilator on the host; no board or Quartus is needed.

```sh
# every level0 Mario entry (unit, subsystem and diagram checks; ~35 s on the agent box)
python3 tools/build/regress.py run --area mario --level level0
# one full-system program test
python3 tools/build/build.py test n2m_system
# re-render the showcase images from game-qualification results
python3 -B src/nand2mario/tools/sim_showcase_render.py --catalog wiki/showcase/nand2mario/catalog.json \
  --results <qualification workdir>/results --output wiki/showcase/nand2mario --source-commit <sha>
```

The pinned-game runner (`src/nand2mario/tools/game_qualification.py run <game>`)
lands with [#395](https://github.com/amichai-bd/nand2anything/issues/395).
Compatibility: ROM-only and MBC1 cartridges; Super Mario Land (MBC1) runs in
simulation but needs the owner's private ROM; Mooneye/SameBoy conformance is in
progress ([#441](https://github.com/amichai-bd/nand2anything/issues/441)); the
DMG boot ROM is not modelled (cartridges start at 0x0100); the APU is silent.

## How the pieces fit

- **Hardware:** project-owned CPU, memory, peripheral, and board RTL lives in
  `src/<project>/`. [Common RTL](src/common/README.md) supplies reusable memory,
  reset/CDC, UART, VGA timing, and RISC-V building blocks where contracts match.
- **Verification:** Python models and tests drive **Verilator**, the supported
  RTL simulator. Tests range from individual blocks to composed systems;
  simulation does not require Quartus or an FPGA.
- **Software:** each machine has its own software boundary, from Jack and
  original Game Boy test programs to cross-compiled Doom and pinned Linux
  inputs. These are not interchangeable firmware images.
- **Physical builds:** Intel Quartus flows target Terasic boards with
  project-specific constraints. The default system clock is 25 MHz, with
  explicit exceptions owned by the [board profiles](wiki/project/architecture.md#clocks-and-board-profiles).
  Synthesis, timing, and physical operation are separate verification gates.

[`src/nand2playground/`](src/nand2playground/README.md) holds isolated experiments
such as UART-to-SDRAM DMA and a chip-to-chip GPIO bridge. It is not a sixth
product destination or evidence that those experiments are integrated.

## Simulation quick-start

**No board, Quartus, commercial ROM, or cross-compiler is needed for this
example.** Start with the Hack ALU: a small RTL test that checks all 64 control
combinations across 64 directed operand pairs.

Prerequisites: Python 3.12+, a C++ compiler and Make, Verilator **5.052** on
`PATH`, and **cocotb 2.1.0** installed for the Python interpreter you use.
Follow the [host setup guide](wiki/bkm/bkm_host.md) for supported Ubuntu/WSL2
and native Arch/Omarchy installation steps; the DV dependency pin is in
[`tools/build/requirements-dv.txt`](tools/build/requirements-dv.txt).

Clone the repository, then run from its root:

```bash
git clone https://github.com/amichai-bd/nand2anything.git
cd nand2anything

# Discover targets, then inspect the command without building anything.
python3 tools/build/build.py list
python3 tools/build/build.py plan hack_alu

# Compile and run the RTL test.
python3 tools/build/build.py test hack_alu
```

A successful run exits with status 0 and records the passing cocotb test in
the test log and XML results. Build/test logs and
`test/results.xml` are written below `workdir/cocotb/hack_alu/`; generated output
stays under ignored `workdir/`. This checks the ALU, not a complete computer or
a physical board. If Verilator is not on `PATH`, the `plan` and `test` commands
accept `--verilator /path/to/verilator`.

Next, try the bounded CPU/RAM program smoke:

```bash
python3 tools/build/build.py test hack_program_smoke
```

For a visual next step, follow the [Tetris software and simulation commands](src/nand2tetris/README.md).
For target selection, seeds, waveforms, and larger platform flows, see the
[build tool specification](wiki/tools/build/SPEC.md).

## Host setup

To run simulation and Quartus builds on a new machine (Ubuntu on WSL2 or
native Arch/Omarchy), follow the
[host setup BKM](wiki/bkm/bkm_host.md), then confirm with:

```bash
python3 tools/host/host_check.py check
```

This is a full host-readiness check: it also checks tools for synthesis and
larger software flows that the ALU example does not need. Follow its diagnostics
for your intended workflow; no board programming is part of the quick-start.

## Explore and contribute

- [Wiki index](wiki/README.md): architecture, specifications, verification plans,
  and engineering methodology.
- [Tools index](tools/README.md): build, debug, capture, and project-specific
  software entry points.
- [Repository layout](wiki/project/root-layout.md): where source, configuration,
  documentation, and generated output belong.
- [Open issues](https://github.com/amichai-bd/nand2anything/issues): scoped work
  and unresolved decisions.
- [Contributor/agent contract](AGENTS.md): issue-based changes, isolated
  worktrees, proportionate validation, and independent review.

Use original or properly licensed software and assets. In particular,
Game Boy compatibility is not permission to redistribute commercial ROMs;
Doom, Linux, and other upstream inputs keep their own licenses and notices.
