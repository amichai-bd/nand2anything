# nand2tetris software tools

A project-local, standard-library Python toolchain (Python 3.12+) that builds
and runs original Hack programs: Jack to VM, VM to Hack assembly, assembly to
the common `n2a_rom` image under `workdir/`, and a fast emulator of the n2t
computer that captures UART bytes and writes the screen as PNG. Written here
from the public Hack ISA, VM and Jack definitions; no course files, OS or
online implementations are copied. The emulator is the first target for Jack
software and sustains at least one million Hack instructions per second. The
first products are the minimal [Jack OS](#jack-os) and [Tetris](#tetris),
which run identically in the emulator and on the Hack RTL. The
[core HAS](../../src/nand2tetris/core/HAS.md) owns CPU semantics.

<!-- wiki-budget: one owner for the toolchain, the Jack OS and Tetris contracts, whose font, piece and budget tables are normative test references -->

## Command line

```sh
python3 src/nand2tetris/tools/n2t_build.py <dir or files...> -o workdir/n2t/<name> [--no-bootstrap]
python3 src/nand2tetris/tools/hack_emu.py workdir/n2t/<name>/rom.hex \
  [--instructions N] [--frames F] [--key CODE] [--png out.png] [--uart-out out.bin]
```

**Build** expands directories to `.jack`, `.vm`, `.asm` in name order.
`.jack` compiles to `<Class>.vm` in the output directory; all `.vm` units
translate to `program.asm` with the bootstrap unless `--no-bootstrap`; an
`.asm`-only input is concatenated and assembled. Mixing `.asm` with
`.jack`/`.vm`, duplicate unit names, output outside `workdir/`, a missing
source or any tool error exits 2 with `n2t_build: <reason>`. Success writes
`rom.hex` and prints the used word count. Python: `build(sources, output,
bootstrap=True) -> dict`.

**Emulator CLI** prints executed instructions, frames, PC, halt state,
elapsed time and instructions per second, then UART bytes as text.

## System contract

Shared with the Hack computer RTL (the system HAS owns the realization).

| Item | Contract |
| --- | --- |
| ISA | Standard Hack: 16-bit A/C instructions, 15-bit addresses, 32768-word ROM. Memory addresses are A[14:0]. |
| RAM | `0x0000-0x3FFF`, 16K x 16. |
| SCREEN | `0x4000-0x5FFF`, 8K x 16: 512x256, 1 bpp, 32 words per row, bit 0 the leftmost pixel, 1 = white. |
| KBD | `0x6000`: held key's Hack code, 0 when none; read-only. |
| UART_TX | `0x6001`: write transmits the low byte at 115200 baud; read returns busy in bit 0 (always 0 in the emulator). |
| FRAME | `0x6002`: read-only, +1 per 640x480 VGA frame; the emulator advances it every 210000 instructions (420000 cycles at 25 MHz, 2 cycles per instruction). |
| Other | Writes to KBD, FRAME and above `0x6002` ignored; reads above `0x6002` return 0. |
| Key codes | Printable ASCII; 128 newline, 129 backspace, 130 left, 131 up, 132 right, 133 down, 134 home, 135 end, 136 page up, 137 page down, 138 insert, 139 delete, 140 escape, 141-152 F1-F12. |
| ROM image | Common `n2a_rom` `$readmemh` image ([`rom_image.py`](../../../tools/build/rom_image.py)): exactly 32768 lines of 4 lowercase hex digits, unused words 0. |

## Assembler

[`hack_asm.py`](../../../src/nand2tetris/tools/hack_asm.py):
`assemble(text) -> list[int]` accepts `@decimal`, `@symbol`, `(LABEL)`,
`dest=comp;jump`, `//` comments and any whitespace (also inside
instructions). All 28 comp mnemonics plus commutative `A+D`, `M+D`, `A&D`,
`M&D`, `A|D`, `M|D`; dest letters in any order. C-instructions encode
`111 a cccccc ddd jjj`. Predefined: `R0`-`R15`, `SP`, `LCL`, `ARG`, `THIS`,
`THAT`, `SCREEN` (16384), `KBD` (24576), `UART_TX` (24577), `FRAME` (24578).
Labels are collected first; other symbols become RAM variables from 16 in
first-use order. `AsmError` naming the line: the 241st variable, a literal
above 32767, a duplicate or reserved label, an unknown mnemonic, more than
32768 instructions.

## VM translator

[`hack_vm.py`](../../../src/nand2tetris/tools/hack_vm.py):
`translate(units, bootstrap=True) -> str` takes `(unit name, VM text)` pairs.

| Feature | Contract |
| --- | --- |
| Segments | `push`/`pop` over `constant`, `local`, `argument`, `this`, `that`, `temp` (0-7, RAM 5-12), `pointer` (0/1 = THIS/THAT), `static` (RAM variable `<unit>.<index>`). |
| Arithmetic | `add sub neg eq gt lt and or not`, true = -1. Runtime `gt`/`lt` go through shared `$GT`/`$LT`, deciding mixed signs by the first operand's sign; `eq` and constant comparisons are inline; all exact over 16 bits. |
| Branching | `label`, `goto`, `if-goto` scoped `<function>$<label>`. |
| Calls | Standard frame (return address, LCL, ARG, THIS, THAT below the callee's arguments). Each call site is 16 words jumping to shared `$CALL` (R13 = argument count, R14 = callee); `return` jumps to shared `$RETURN`. |
| Bootstrap | SP = 256, calls `Sys.init` with no arguments, halts if it returns. Without it, execution starts at the first unit's first command and the caller sets SP. |
| End | After the last unit, the halt loop `($HALT) @$HALT 0;JMP`. |
| Errors | `VmError` naming unit and line: undefined callee, function defined twice, bad segment, index or constant, malformed line. |

**Optimizer.** Within a straight-line run (ended by a label, goto, call or
return) the translator folds constant arithmetic, keeps a push in a register
until consumed, updates a segment word in place when only incremented,
decremented or combined with a constant (`M=M+1`, `M=M-1`), and turns a
comparison followed by `not` and `if-goto` into one conditional jump. A `push`
reads the segment at that command. Alias rule: two segment words are distinct
only when both use the same base pointer (`local`, `argument`, `this`,
`that`) with different indices, or both are fixed-address words (`temp`,
`static`, `pointer`) at different addresses; any other pair, including a
pointer-based word against SP or an operand-stack word, may alias. So a
delayed read is written out before any store that may name its word, and
register-held pushes are flushed before any `local`/`argument`/`this`/`that`
push or pop; the program reads and writes every live stack word, SP, pointer
and segment word exactly as unoptimized code would, for any LCL, ARG, THIS,
THAT. A real stack top consumed with a delayed right operand is updated in
place, and compared with a constant by popping into D. A store of a constant
or one segment word to `local`/`argument`/`this`/`that` index ≥ 2 computes the
address into R13 first. A final pass drops traffic that only writes above SP:
a push popped at once, or a stack-top update popped at once across constant
stores to `temp`/`static`, becomes one `@SP AM=M-1` with the result in D.
Expression runs spill after at most 32 operators. R13-R15 are scratch; words
at or above SP hold no defined value.

## Jack compiler

[`jack_compiler.py`](../../../src/nand2tetris/tools/jack_compiler.py):
`compile_jack(text, name) -> str`, one class per file, public Jack grammar:
`static`/`field`, `constructor`/`function`/`method` with `var` locals, `let`
(including array elements), `if`/`else`, `while`, `do`, `return`, integer,
string and keyword constants (`true` = -1, `false`/`null` = 0, `this`), array
access, calls, binary `+ - * / & | < > =` left to right without precedence,
unary `-` `~`. Extension: `'x'` is the integer code of `x`.

Standard conventions: fields → `this`, statics → `static`, parameters →
`argument` (method `this` is argument 0), locals → `local`; constructors call
`Memory.alloc` with the field count and return `this`; methods set `pointer
0` from argument 0; `*` and `/` call `Math.multiply`/`Math.divide`; string
constants call `String.new` then `String.appendChar` per character; arrays
use `pointer 1` and `that 0`; `do` discards into `temp 0`; `void` returns 0.
Labels `IF_ELSE<n>`, `IF_END<n>`, `WHILE<n>`, `WHILE_END<n>`, one counter
per class. Every subroutine ends in `return` or an `if`/`else` whose branches
both do; non-void returns a value, void does not. `JackError` naming file and
line: undefined variables, field or `this` in a function, method call without
an object from a function, constructor type not its class, duplicate names, a
second class, bad integers, unterminated comments. Programs need an OS
(`Memory.alloc`, `Math.multiply`, `Math.divide`, `String.new`,
`String.appendChar`, `Sys.init`) in the same build: tests use
`src/nand2tetris/tools/tests/fixtures/os_stub/`, products the Jack OS.

## Emulator

[`hack_emu.py`](../../../src/nand2tetris/tools/hack_emu.py):
`HackEmulator(rom=None, jit=True)` holds `ram` (32768 entries covering RAM,
SCREEN and I/O), `uart` (`bytearray`), `a`, `d`, `pc`, `instructions`,
`frame`, `halted`.

| API | Contract |
| --- | --- |
| `load_rom(words)`, `HackEmulator.from_hex(path)` | Load; `from_hex` requires 32768 lines. |
| `set_key(code)` | Hold a key. |
| `run(n)` | At most `n` instructions; returns the count. |
| `run_until_frame(f, n)` | Until FRAME reaches `f` within budget `n`. |
| `pixel(x, y)` | Screen read. |
| `screen_png(path)` | 512x256 1-bit grayscale PNG (zlib only), set pixels white. `screen_words_png_bytes(words)` renders the 8192 screen words alone (as the UART `frame` readout); `png_1bit_bytes(width, height, rows)` any packed 1-bit image. |

Counting is exact, FRAME advances on the exact 210000-instruction boundary,
runs are deterministic. Execution stops, before and without counting the
jump, at a halt idiom: side-effect-free `0;JMP` (comp 0, no destination)
targeting itself, or the two-word `(END) @END 0;JMP` loop. Jumps with a
destination or another comp are ordinary; Jack `while (true) {}` is not
detected (use a budget). Two paths share one generated ALU expression per
control word: an interpreter over pre-decoded instructions (reference) and
lazily compiled basic blocks of up to 32 straight-line instructions. The last
31 instructions of every budget run interpreted so counts stay exact;
`jit=False` disables blocks.

## Jack OS

[`src/nand2tetris/sw/os/`](../../../src/nand2tetris/sw/os/): eight classes
limited to what the compiler conventions and Tetris need; a program builds by
naming its directory and the OS directory. `Sys.init` initializes Memory,
Math, Screen and Output, calls `Main.main()`, then halts.

| Class | Services |
| --- | --- |
| `Sys` | `init()`; `halt()` spins; `error(code)` transmits `ERR<code>` and newline, then halts; `putc(c)` waits while UART_TX bit 0 is busy, then writes; `print(String)`; `printInt(int)` signed decimal by repeated subtraction of powers of ten; `println()` transmits 10. |
| `Memory` | `init()`, `peek`, `poke`; `alloc(size)` bump allocator 2048 (above the VM stack) to 16368, never frees, error 1 when exhausted. Words 16368-16383 (`0x3FF0`-`0x3FFF`) are reserved for program configuration and debug. |
| `Math` | `init()` builds the 16-entry power-of-two table for `bit(i)`; `abs`, `min`, `max`; `multiply` 16-step shift-and-add, exact mod 2^16 for any signs; `divide` truncates toward zero for magnitudes ≤ 32767, error 2 on zero divisor; `mod(x, y)` for positive `y`. |
| `Array` | `new(size)` is `Memory.alloc`. |
| `String` | `new(maxLength)`, `length()`, `charAt(i)`, `appendChar(c)` (ignored when full). Nothing is freed, so constant strings are created once at start-up. |
| `Screen` | `init()` clears; `clear()`; `wordAddress(x, y)`; `fillColumn(address, value, count)` writes `count` words one row apart; `fillRow(address, value, count)` consecutive words. No pixel drawing. |
| `Keyboard` | `keyPressed()` returns KBD. |
| `Output` | `init()` builds the font. `word(address, which)` draws `SCORE` (0) or `LINES` (else), five glyphs from screen word `address`. `number(address, value)` draws a non-negative value in five positions, leading blanks, ones always drawn; thousands, hundreds and tens come from four bounded comparisons (8, 4, 2, 1 units). No cursor or arbitrary strings. |

Error codes: 1 heap exhausted, 2 division by zero.

**Font.** `Font.paint(address, rows)` (VM, since a compiled array store costs
several times a `pop that` write) copies seven words to `address`, `address +
32`, ... . A glyph is seven words, a 5-pixel shape in bits 0-4 (bit 0
leftmost), the rest dark; glyphs are stored eight words apart and their row
addresses cached in a 19-entry table. `Font.put(address, digit, show,
glyphs)` selects a digit or the leading blank through that table and copies
the rows directly. Indices 0-9 are digits, then C E I L N O R S, then blank.
Rows, top to bottom (written for this OS):

| Glyph | Rows | Glyph | Rows |
| --- | --- | --- | --- |
| 0 (slashed) | `14 25 21 17 21 19 14` | C | `14 17 1 1 1 17 14` |
| 1 | `4 10 4 4 4 4 14` | E | `31 1 1 15 1 1 31` |
| 2 | `14 17 16 8 4 2 31` | I | `14 4 4 4 4 4 14` |
| 3 | `14 17 16 12 16 17 14` | L | `1 1 1 1 1 1 31` |
| 4 | `8 12 10 9 31 8 8` | N | `17 19 21 25 17 17 17` |
| 5 | `31 1 15 16 16 17 14` | O | `14 17 17 17 17 17 14` |
| 6 | `14 1 1 15 17 17 14` | R | `15 17 17 15 5 9 17` |
| 7 | `31 16 8 4 2 2 2` | S | `31 1 1 14 16 16 15` |
| 8 | `14 17 17 14 17 17 14` | | |
| 9 | `14 17 17 31 16 16 14` | | |

## Tetris

[`src/nand2tetris/sw/tetris/`](../../../src/nand2tetris/sw/tetris/):
`Main.jack` calls `Tetris.run()`; `Tetris.jack`; `Cell.vm`, hand-written VM
for the line-clear hot path:

| Helper | Contract |
| --- | --- |
| `Cell.fill(address, value)` | Writes one cell's ten pixel rows with `pop that <row>` (17 instructions per word against about 60 for a compiled store). |
| `Cell.move(source, target, shown, address)` | Row shift: copies ten 0/1 board words and, for each cell whose `shown` flag differs, updates it and writes ten rows from `address + c` with `(-value) & 0x7FFE`. `Tetris.moveRow` copies the fill count and passes the source row, or a ten-word empty row for rows vacated at the top. |
| `Cell.preview(addresses, shown, mask, bits)` | Scans exactly 16 preview cells and writes only changed ones. `Tetris.initHud` caches the 16 first-lit-row addresses; `Tetris.paintPreview` passes the rotation-zero mask. Consumes no RNG state. |

```sh
python3 src/nand2tetris/tools/n2t_build.py src/nand2tetris/sw/tetris src/nand2tetris/sw/os \
  -o workdir/n2t/tetris
python3 src/nand2tetris/tools/hack_emu.py workdir/n2t/tetris/rom.hex --frames 60 --key 133 \
  --png workdir/n2t/tetris/screen.png
```

| Item | Contract |
| --- | --- |
| Board | 10 columns by 20 rows. Cell `(r, c)` is the 16x12 block at `x = 176 + 16c`, `y = 8 + 12r`, one screen word per pixel row. A block lights pixel rows 1-10 with `0x7FFE` (pixels 1-14), leaving one dark pixel between blocks; empty is dark. One-pixel borders at `x = 175`, `x = 336`, `y = 7`, `y = 248`. Only whole-word writes, only for changed cells. |
| Pieces | I, O, T, S, Z, J, L as 4x4 masks (bit `4r + c`), four clockwise rotations, normalized top-left: I `15 4369 15 4369`, O `51`, T `39 562 114 305`, S `54 561 54 561`, Z `99 306 99 306`, J `113 275 71 802`, L `116 785 23 547`. Spawn at column 3, row 0, rotation 0. |
| Sequence | `seed = seed * 25173 + 13849` (16-bit); `piece = (seed & 32767) mod 7` in the order above. Default seed 12345; a non-zero word at `0x3FF0` at game start overrides. State continues across games (reproducible from power-up). The generator runs one ahead: each spawn takes the cached next piece and steps once. |
| Timing | One step per FRAME change: refresh HUD, read key, apply input, gravity, locking. An overrun delays the next step. Gravity drops one row every `G` frames: the word at `0x3FF1` when positive, else `20 - lines / 10`, floor 4; read every frame, and a longer running countdown is shortened to it. |
| Keys | Left 130 and right 132 move one cell per press (acts when the code differs from the previous frame's; no repeat). Up 131 rotates clockwise, kicked by the first fitting offset of `0 -1 1 -2 2 -3 3`. Down 133 soft-drops one row per frame while held. Others ignored. |
| Locking | A piece that cannot move down locks; full rows are removed and rows above shift down; 1, 2, 3, 4 rows score 100, 300, 500, 800 and transmit `lines=<n> score=<s>` and newline. |
| Game over | Next piece does not fit at spawn: transmit `GAME OVER lines=<n> score=<s>` and newline, wait; the next press (after release) clears and restarts. |
| UART | `TETRIS` and newline at start, then the lines above. |
| Debug word | `0x3FF2` holds the board array address once started: 200 row-major cell words (1 = block) then 20 per-row counts. Tests may place blocks before a lock; the screen is not updated for them. |
| HUD | Left of the board, same cell pattern. `SCORE` at (0, 8), field at (0, 16); `LINES` at (0, 28), field at (0, 36). Next piece (rotation 0) in the 4x4 whose cell `(r, c)` is the 16x12 block at `x = 16c`, `y = 56 + 12r`. Each step first refreshes the HUD for the previous step's state, rewriting a field only when its number changes and the preview only when the next index changes, so a lock's new HUD appears one frame later, never in the clear's frame. |

### Simulation target

No built image is tracked.
[`tetris_sim.py`](../../../src/nand2tetris/tools/tetris_sim.py) builds the ROM
into a fresh `workdir/` directory, writes a one-target registry adding it as
the `hack_tetris` target's only runtime input (basename
`hack_tetris_rom.hex`, the fixture's `ROM_INIT_FILE`), and runs the builder;
the [system DV plan](../../src/nand2tetris/system/DV.md) owns the target.

```sh
python3 -m src.nand2tetris.tools.tetris_sim --target hack_tetris \
  --output workdir/n2t/hack_tetris/prepare --workdir workdir/n2t/hack_tetris/sim
```

Both directories must not exist and must be below `workdir/`; an existing,
nested or outside path, or an unknown target, exits 1 with `tetris_sim:
<reason>`; otherwise the builder's status is returned.
`registry:hack_tetris:test` declares `Output.jack` and `Font.vm` as ROM
inputs and was calibrated with `python3 tools/build/regress.py calibrate
--entry registry:hack_tetris:test`
([build SPEC](../build/SPEC.md#execution-and-bounded-calibration)); it is a
`level1` entry of the `tetris` area.

### Frame budget

Boot (OS init with screen clear, font and row caches, game tables, HUD
labels, preview addresses, first spawn and fields) takes about 526000
instructions, under three frames. The ROM is 12972 words. The frame limit is
210000 instructions; ordinary steps use well under half. A clear's frame does
no HUD drawing (about 370 instructions of comparisons); the next step redraws
both fields and up to six preview cells in about 7200. Every directed clear
keeps half a frame free, the
[headroom target](https://github.com/amichai-bd/nand2anything/issues/93) of
105000 instructions, asserted by the emulator test:

| Clear step (vertical I locked in column 9) | Instructions |
| --- | --- |
| Zero counters, soft drop, four rows under a 19-row stack | 75264 (256-instruction samples) |
| Score 29100, lines 195, newly pressed UP whose rotation fails, gravity due, four rows under a 15-row stack | 80958 |
| As above with a partly filled top row (sixteen rows shift; seeds 15 and 351) | 82917, 83071 |
| As above, a single floor clear (nineteen rows shift) | 86192 |

The fixture places blocks without drawing them, so every lit destination of a
shift is redrawn. These are directed measurements, not a proof over every
state; drawing changes must keep HUD work out of the clear's frame or show it
still fits.

## Showcase capture

[`tetris_showcase_capture.py`](../../../src/nand2tetris/tools/tetris_showcase_capture.py)
builds the ROM, boots it in the emulator with a recorded seed (default 15),
and writes three 512x256 1-bit PNGs, a sampled GIF (1000 ms/frame, loop=0)
and provenance (commit, seed, command, hashes, piece, each sample's occupied
cells, Pillow version) under a fresh directory strictly below `workdir/`. No
RTL, no board. Boot waits for `Tetris.waitFrame`; each sample waits for
drawing: initialized spawn, three gravity drops (after one counter-clamp
step), then a left move with the next gravity drop pending. An independent
oracle from the Board row checks every pixel of all 200 cells against the
exact block or empty pattern, identifies the piece from the rotation-0 masks
at row 0, column 3, and asserts the translations; labels name the observed
piece, rows and columns, truthful for every seed 0..65535. Output is
**simulation** media for [`wiki/showcase/tetris/`](../../showcase/tetris/README.md);
only the curated stills, GIF and provenance named by the DevOps output policy
are promoted.

```sh
python3 -B src/nand2tetris/tools/tetris_showcase_capture.py \
  --output workdir/n2t/tetris-showcase/capture --seed 15
```

## Tests

Each module is an entry of the `tetris` area in `cfg/regression.json`.

| Module (level) | Coverage |
| --- | --- |
| `python3 -m unittest discover -s src/nand2tetris/tools/tests` (level0) | Assembler encodings against the ALU model in `src/nand2tetris/dv/core/hack_model.py`, symbols, errors. VM arithmetic, segments, branching, recursion, frame restoration, bootstrap on the emulator; optimizer snapshot and aliasing (pushes held across direct and indirect stores, `this`/`that` and `local`/`argument` reads of SP and operand-stack words under delayed pushes, `argument 5` against `local 0` of a zero-argument call both ways, long expressions) on both paths; seeded random programs on both paths against an in-test VM interpreter (seeds 93 and 102: 800 top-level programs with branches, pointer writes and LCL/ARG/THIS/THAT aimed at SP, stack and heap, and 1200 function bodies on frames of 0-3 arguments and 0-3 locals reaching every frame word and one past; programs reading unallocated or scratch words skipped; 1605 checked in about 9 s). Jack code generation, diagnostics and semantics with the stub OS. Emulator ALU and random-program equivalence with the DV step model on both paths, I/O, FRAME timing, PNG structure, halt idioms, CLI, printed throughput. Build end to end on `tests/fixtures/demo/`. |
| `test_tetris_showcase_capture.py` (level0) | Default seed; boundary seeds 0, 1, 65535; partial-cell and uninitialized-screen rejection; out-of-range seed and output rejection. |
| `test_tetris_emulator.py` (level1) | Builds into `workdir/n2t/tetris/` and checks through pixels, the debug word and UART: title and border; predicted first piece of the default seed and first three of a seed override (Python replica of generator and masks; two locked, third at spawn); gravity at period 2 (no drop on the in-between frame); one move per press (second frame proves no repeat); rotation with kick; soft drop; single clear with shift; blocked spawn ending and a key restarting; HUD fields after one- and four-line clears, preview matching the sequence, a digit left dark when unchanged; per-frame budgets. |

Budget sampling counts instructions each frame spends outside
`Tetris.waitFrame` at 256-instruction resolution; once a step returns to the
wait loop the spin is not executed (the 210000 FRAME period remains the
emulator unit test's contract). Compiled blocks depend only on ROM words and
are reused across games. Soft drop down a 19-row well is not re-measured
(same one-row budget). The nonzero-counter cases (newly pressed UP whose
rotation fails with gravity due, from score 29100 and lines 195): four-row
clear under a 15-row stack (seed 15), the same with a partial top row at
seeds 15 and 351 (two and six changed preview cells), and the 19-row floor
clear. Each single-steps from the frame boundary through first re-entry into
the wait loop (even across another boundary), asserts UART, the
reference-cleared board and the unchanged old HUD, and requires ≤ 105000
instructions; the next step must draw the new HUD within half a frame. An
edge-bit marker proves unchanged preview cells are not rewritten; an
independent model compares all 8192 screen words (lit rows, gaps, glyphs,
untouched words). An Output fixture checks carry boundaries and every value
0–32767 against Python decimal strings. Screens go to
`workdir/n2t/tetris/png/` (`spawn`, `fell`, `left`, `right`, `rotated`,
`cleared`, `game_over`, `restarted`, `tetris`, `simultaneous_four_15`,
`simultaneous_four_top_15`, `simultaneous_four_top_351`,
`simultaneous_floor_351`).
