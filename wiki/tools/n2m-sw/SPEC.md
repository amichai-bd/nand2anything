# nand2mario CPU software tools specification

The project-local Python standard-library entry point is
`python3 src/nand2mario/tools/cpu_sw.py`. `--help` documents explicit source,
layout, entry, output and dry-run inputs. Paths are resolved from the invoking
repository; output must resolve below its workdir. Dry-run validates inputs and
prints the plan without creating images. Successful build emits an original
32 KiB direct-entry image plus object/map evidence. Failures return nonzero with
assembler/linker diagnostic codes. `dmg-direct-v1` and the menu-only `dmg-loader-v1` profile are supported; the latter reserves ROM1 for the native library snapshot window.

The adapted assembler supports named ROM/RAM sections, symbols, exports/imports,
integer expressions, includes, byte/word data and all legal base/CB forms.
The linker validates object/layout versions, resolves imports and relocations,
checks overlap/reserved vector/header space and branch ranges. The packager
creates a direct-entry header without Nintendo logo/commercial bytes.
Project metadata under `src/nand2mario/cfg/` supplies memory bounds and vectors;
these are software placement facts, not a memory-controller implementation.

Run from the repository root (Python 3.12 or later):

```sh
python3 src/nand2mario/tools/cpu_sw.py --help
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/cpu/smoke.asm \
  --layout src/nand2mario/sw/cpu/layout.json --entry smoke::start \
  --output workdir/nand2mario/cpu/software --dry-run
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/cpu/smoke.asm \
  --layout src/nand2mario/sw/cpu/layout.json --entry smoke::start \
  --output workdir/nand2mario/cpu/software
N2M_CPU_IMAGE=workdir/nand2mario/cpu/software/program.gb \
  python3 tools/build/build.py test n2m_cpu --verilator /path/to/verilator
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/system_smoke.asm \
  --layout src/nand2mario/sw/system/layout.json --entry system_smoke::start \
  --output workdir/nand2mario/system/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system/software/program.gb \
  python3 tools/build/build.py test n2m_system --verilator /path/to/verilator
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/background.asm \
  --layout src/nand2mario/sw/system/background_layout.json --entry background::start \
  --output workdir/nand2mario/system_background/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system_background/software/program.gb \
  python3 tools/build/build.py test n2m_system_background --verilator /path/to/verilator
```

The second program is the system smoke (memory map, timer, interrupt
flags, joypad and serial port) and the third the background frame program
(PPU and the VBlank interrupt), both consumed by the
[system DV plan](../../src/nand2mario/system/DV.md); their layouts place the
handlers in the `TIMER`, `SERIAL`, `JOYPAD` and `VBLANK` vector slots, and
the system test reads the program labels of its button script from the
`symbols.json` written next to the image. The `LDH` high-RAM forms are
bounded by the prelude's `GB_IO_START` and `GB_IE_END`; a source must not
redefine prelude symbols (the assembler rejects a duplicate).

## Interface prelude and assets

Every build is preceded by the generated prelude
`src/nand2mario/sw/cpu/interfaces.inc`, rendered from
[`src/nand2mario/cfg/sw-interfaces.json`](../../../src/nand2mario/cfg/sw-interfaces.json)
by `python3 src/nand2mario/tools/sw/interfaces_inc.py --write` (`--check`
fails on a stale prelude). It defines the DMG architectural constants:
`GB_*` regions, `GB_REG_*` registers, `GB_VIEW_*` windows, `VECTOR_*`,
`BUTTON_*` and the `MBC1_*` register windows. Names and values match the
standalone nand2mario prelude so that its original programs assemble
unchanged; host transport symbols are excluded; the menu/exit-demo's required `LIBRARY_*` constants and `PROFILE_JOYP_SELECT` are included with pinned values. A unit test
checks the regions against `n2m_memory_pkg.sv`.

`--asset NAME=PATH` (repeatable) declares an `ASSET "NAME"` byte source: a
shade JSON (`schema_version` 1, `width`/`height` multiples of 8, rows of
shades 0..3) encoded as 2bpp tiles, left-to-right then top-to-bottom, eight
rows of low/high plane pairs per tile. An undeclared or malformed asset
fails the build. `--title` sets the 16-byte header title (default
`CPU SMOKE`). The encoder is adapted from the standalone repository; see
[`src/nand2mario/cfg/sw-import.json`](../../../src/nand2mario/cfg/sw-import.json).

The shared build command requires the repository's cocotb 2.1.0 environment.
The CPU target requires `N2M_CPU_IMAGE` to name the explicit image created above
under repository `workdir` and rejects a missing image. The original program sums 1..10,
calls a rotate helper, stores `$6e,$a5` at `$c000,$c001`, and halts within 100
instructions. The target compares every retirement and acknowledged write
against an independent Python model, including the header entry stub.

Each `--source` filename stem is its unit name; repeat the option to link units.
The layout schema assigns every named section to one region, with optional
fixed address/alignment/vector reservation. The entry is an instruction symbol
outside reserved header/vector space. Outputs are `program.gb`, one
`<unit>.object.json` per source, and `map.json`, `symbols.json`, `listing.json`.
The CLI uses exit 0 for success/help and exit 2 for syntax, I/O, placement,
relocation, source-scope or output-scope errors. Dry-run validates the complete
assembly/link/package path without writing generated artifacts.
Before any output directory or file is created, both build and dry-run validate
every image/object/map/symbol/listing destination and all existing ancestors.
Symlinks, non-directory ancestors and incompatible destination types are rejected;
an existing child link cannot redirect a write outside workdir. The caller must
not concurrently replace output paths while a build is running.

The opcode matrix unit derives expected encoding bytes from ISA fields, without
reading imported tables. Cross-unit relocations, overlap, branch overflow,
malformed objects, illegal operands and includes have negative checks. A fresh
isolated Python subprocess removes PYTHONPATH/user-site imports and rejects
opening any sibling donor file while building the original image.

Units run with `python3 -m unittest discover -s src/nand2mario/tools/tests`.
The CPU [DV plan](../../src/nand2mario/core/DV.md) owns execution coverage.

## Original games

`src/nand2mario/sw/games/` holds the original Stackdrop, Springtrail and menu
programs, owner-adapted from the standalone nand2mario `src/sw` at
`510be34b` (per-file provenance in
[`src/nand2mario/cfg/sw-import.json`](../../../src/nand2mario/cfg/sw-import.json)).
[`src/nand2mario/cfg/sw-games.json`](../../../src/nand2mario/cfg/sw-games.json)
names each game's sources, layout, entry, title, shade assets (with author
notes), recorded image SHA-256, profile and (for the two games) button scenario.

```sh
python3 src/nand2mario/tools/sw_games.py build all --output workdir/games
python3 src/nand2mario/tools/sw_games.py run stackdrop --output workdir/sw-games
```

`build` produces images byte-identical to the standalone repository build.
`run` accepts one or more named programs, or `all`. For Springtrail and
Stackdrop it builds each game and runs `n2m_system_sw_games`: title (30 frames), Start
(4), play (40), Right (20). Every step must complete frames with no fault,
lock or STOP; title, play and right frames must be non-blank and pairwise
different. Frames are written as PNG/shades under the output directory.
`N2M_SIM_LAUNCHER` optionally prefixes the simulation with a host queue
wrapper. The original menu is built unchanged with `--profile dmg-loader-v1`;
`sw_games.py run menu` dispatches to its
[native library scenario](../../src/nand2mario/sw/menu.md), which checks independent
pixel frames, navigation, refusal and switch/return behavior. `game_library.py
build` packs the approved original games and menu for the enabled system.
`game_library.py run --backing sdram` uses the same complete scenario with the
real SDRAM controller and UART loading transport.
