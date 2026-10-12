# nand2mario CPU software tools

Builds original LR35902 programs entirely from this repository: a local
assembler, linker and direct-image packager with explicit
source/layout/entry inputs, bounded failures and output only under
`workdir/`. No sibling checkout, donor command, commercial ROM, external
oracle, hardware transport or reference builder is needed. Opcode
dictionaries keep their MIT mgbdis notice and immutable provenance
([`sw-import.json`](../../../src/nand2mario/cfg/sw-import.json)).

## Command line

```sh
python3 src/nand2mario/tools/cpu_sw.py --source FILE.asm [--source ...] --layout LAYOUT.json \
  --entry UNIT::SYMBOL --output workdir/... [--asset NAME=PATH ...] [--title TEXT] \
  [--profile dmg-direct-v1|dmg-loader-v1] [--dry-run]
```

| Item | Contract |
| --- | --- |
| Sources | Each filename stem is its unit name; repeat to link units. |
| Layout | Assigns every named section to one region, with optional fixed address, alignment, vector reservation. |
| Entry | An instruction symbol outside reserved header and vector space. |
| Profiles | `dmg-direct-v1`; menu-only `dmg-loader-v1` reserves ROM1 for the native library snapshot window. |
| `--asset NAME=PATH` | Declares an `ASSET "NAME"` byte source: shade JSON (`schema_version` 1, `width`/`height` multiples of 8, rows of shades 0..3) encoded as 2bpp tiles, left-to-right then top-to-bottom, eight rows of low/high plane pairs per tile. Undeclared or malformed fails. |
| `--title` | 16-byte header title, default `CPU SMOKE`. |
| Outputs | `program.gb` (32 KiB direct-entry image, no Nintendo logo or commercial bytes), one `<unit>.object.json` per source, `map.json`, `symbols.json`, `listing.json`. |
| Dry run | Validates the full assemble/link/package path and prints the plan; writes nothing. |
| Exit | 0 success or help; 2 syntax, I/O, placement, relocation, source-scope or output-scope error, with assembler/linker diagnostic codes. |

Paths resolve from the invoking repository; output must be below its
`workdir/`. Before creating anything, build and dry run validate every
destination and existing ancestor: symlinks, non-directory ancestors and
incompatible types are rejected, so an existing child link cannot redirect a
write outside `workdir/`. Callers must not replace output paths concurrently.

The assembler supports named ROM/RAM sections, symbols, exports/imports,
integer expressions, includes, byte/word data and all legal base and CB forms.
The linker validates object/layout versions, resolves imports and relocations,
and checks overlap, reserved vector/header space and branch ranges. Memory
bounds and vectors come from `src/nand2mario/cfg/` (software placement facts,
not a memory controller).

## Interface prelude

Every build is preceded by `src/nand2mario/sw/cpu/interfaces.inc`, rendered
from [`sw-interfaces.json`](../../../src/nand2mario/cfg/sw-interfaces.json) by
`python3 src/nand2mario/tools/sw/interfaces_inc.py --write` (`--check` fails
when stale). It defines `GB_*` regions, `GB_REG_*` registers, `GB_VIEW_*`
windows, `VECTOR_*`, `BUTTON_*`, `MBC1_*` windows, and the menu/exit-demo's
`LIBRARY_*` constants and `PROFILE_JOYP_SELECT` with pinned values; names and
values match the standalone nand2mario prelude so its programs assemble
unchanged; host transport symbols are excluded. `LDH` high-RAM forms are
bounded by `GB_IO_START` and `GB_IE_END`. Redefining a prelude symbol is a
duplicate error. A unit test checks regions against `n2m_memory_pkg.sv`.

## Programs and targets

The shared build needs the repository's cocotb 2.1.0 environment; each target
requires its image variable to name an existing image under `workdir/`.

| Program (source, layout, entry) | Target, variable | Behavior |
| --- | --- | --- |
| `sw/cpu/smoke.asm`, `sw/cpu/layout.json`, `smoke::start` | `n2m_cpu`, `N2M_CPU_IMAGE` | Sums 1..10, calls a rotate helper, stores `$6e,$a5` at `$c000,$c001`, halts within 100 instructions; every retirement and write is compared with an independent Python model, header stub included. |
| `sw/system/system_smoke.asm`, `sw/system/layout.json`, `system_smoke::start` | `n2m_system`, `N2M_SYSTEM_IMAGE` | Memory map, timer, interrupt flags, joypad, serial. |
| `sw/system/background.asm`, `sw/system/background_layout.json`, `background::start` | `n2m_system_background`, `N2M_SYSTEM_IMAGE` | PPU and VBlank interrupt. |

```sh
python3 src/nand2mario/tools/cpu_sw.py --source src/nand2mario/sw/cpu/smoke.asm \
  --layout src/nand2mario/sw/cpu/layout.json --entry smoke::start \
  --output workdir/nand2mario/cpu/software
N2M_CPU_IMAGE=workdir/nand2mario/cpu/software/program.gb \
  python3 tools/build/build.py test n2m_cpu --verilator /path/to/verilator
```

System layouts place handlers in the `TIMER`, `SERIAL`, `JOYPAD` and `VBLANK`
slots; the system test reads its button-script labels from `symbols.json`.
The [system DV plan](../../src/nand2mario/system/DV.md) consumes both system
programs; the [CPU DV plan](../../src/nand2mario/core/DV.md) owns execution
coverage.

## Original games

`src/nand2mario/sw/games/` holds the original Stackdrop, Springtrail and menu,
owner-adapted from the standalone nand2mario `src/sw` at `510be34b`.
[`sw-games.json`](../../../src/nand2mario/cfg/sw-games.json) names each
game's sources, layout, entry, title, shade assets (with author notes),
recorded image SHA-256, profile and button scenario.

```sh
python3 src/nand2mario/tools/sw_games.py build all --output workdir/games
python3 src/nand2mario/tools/sw_games.py run stackdrop --output workdir/sw-games
```

`build` is byte-identical to the standalone build. `run` takes programs or
`all`. Springtrail and Stackdrop run `n2m_system_sw_games`: title (30
frames), Start (4), play (40), Right (20); every step completes frames with
no fault, lock or STOP, and title, play and right frames are non-blank and
pairwise different; frames are written as PNG/shades. `N2M_SIM_LAUNCHER`
optionally prefixes the simulation with a host queue wrapper. The menu builds
unchanged with `--profile dmg-loader-v1`; `run menu` dispatches to its
[native library scenario](../../src/nand2mario/sw/menu.md) (independent pixel
frames, navigation, refusal, switch/return). `game_library.py build` packs
the approved games and menu; `game_library.py run --backing sdram` runs the
same scenario with the real SDRAM controller and UART loading.

## Tests

`python3 -m unittest discover -s src/nand2mario/tools/tests`: an opcode
matrix derived from ISA fields without reading imported tables; negative
checks for cross-unit relocations, overlap, branch overflow, malformed
objects, illegal operands and includes; an isolated subprocess without
PYTHONPATH/user-site that rejects opening any sibling donor file while
building the original image.
