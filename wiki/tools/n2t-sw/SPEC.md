# nand2tetris software tools specification

Project-local, standard-library Python under `src/nand2tetris/tools/`:
[`hack_asm.py`](../../../src/nand2tetris/tools/hack_asm.py) (assembler),
[`hack_vm.py`](../../../src/nand2tetris/tools/hack_vm.py) (VM translator),
[`jack_compiler.py`](../../../src/nand2tetris/tools/jack_compiler.py),
[`hack_emu.py`](../../../src/nand2tetris/tools/hack_emu.py) (emulator and
CLI) and [`n2t_build.py`](../../../src/nand2tetris/tools/n2t_build.py) (build
CLI). The first three are libraries; the build and emulator commands are the
command-line interface. Run from the repository root (Python 3.12 or later):

```sh
python3 src/nand2tetris/tools/n2t_build.py <dir or files...> -o workdir/n2t/<name> [--no-bootstrap]
python3 src/nand2tetris/tools/hack_emu.py workdir/n2t/<name>/rom.hex \
  [--instructions N] [--frames F] [--key CODE] [--png out.png] [--uart-out out.bin]
```

## System contract

The toolchain and the Hack computer RTL share this contract; the
[core HAS](../../src/nand2tetris/core/HAS.md) owns CPU semantics and the
system HAS owns the RTL realization.

| Item | Contract |
| --- | --- |
| ISA | Standard Hack: 16-bit A/C instructions, 15-bit addresses, 32768-word ROM. |
| RAM | `0x0000-0x3FFF`, 16K x 16. |
| SCREEN | `0x4000-0x5FFF`, 8K x 16: 512x256 pixels, 1 bit per pixel, 32 words per row, bit 0 of a word is its leftmost pixel, 1 = white. |
| KBD | `0x6000`: Hack code of the key currently held, 0 when none. Read-only. |
| UART_TX | `0x6001`: a write transmits the low byte at 115200 baud; a read returns busy in bit 0 (always 0 in the emulator, which transmits instantly). |
| FRAME | `0x6002`: read-only counter, +1 per 640x480 VGA frame; the emulator advances it every 210000 executed instructions (420000 cycles per frame at 25 MHz, 2 cycles per instruction). |
| Key codes | Printable ASCII; 128 newline, 129 backspace, 130 left, 131 up, 132 right, 133 down, 134 home, 135 end, 136 page up, 137 page down, 138 insert, 139 delete, 140 escape, 141-152 F1-F12. |
| ROM image | The common `n2a_rom` portable `$readmemh` image defined by [`rom_image.py`](../../../tools/build/rom_image.py): exactly 32768 lines of 4 lowercase hex digits; unused words are 0. Generated VM, assembly and hex output is encoded explicitly with LF on Linux and Windows; input source bytes and strict ROM validation are preserved. |

Writes to KBD, FRAME and addresses above `0x6002` are ignored; reads above
`0x6002` return 0. Memory addresses are A[14:0].

## Assembler

`assemble(text) -> list[int]` accepts `@decimal`, `@symbol`, `(LABEL)` and
`dest=comp;jump` lines, `//` comments and arbitrary whitespace (also inside
instructions). All 28 comp mnemonics plus the commutative spellings `A+D`,
`M+D`, `A&D`, `M&D`, `A|D`, `M|D` are accepted; dest letters may appear in
any order. C-instructions encode as `111 a cccccc ddd jjj`. Predefined
symbols are `R0`-`R15`, `SP`, `LCL`, `ARG`, `THIS`, `THAT`, `SCREEN`
(16384), `KBD` (24576), `UART_TX` (24577) and `FRAME` (24578). Labels are
collected first, then other symbols become RAM variables from 16 upward in
first-use order; the 241st variable, a literal above 32767, a duplicate or
reserved label, an unknown mnemonic or more than 32768 instructions raise
`AsmError` naming the line.

## VM translator

`translate(units, bootstrap=True) -> str` takes `(unit name, VM text)`
pairs and returns one assembly program. It implements the standard stack VM:
`push`/`pop` over `constant`, `local`, `argument`, `this`, `that`, `temp`
(0-7, RAM 5-12), `pointer` (0/1 = THIS/THAT) and `static` (RAM variable
`<unit>.<index>`); `add sub neg eq gt lt and or not` with true = -1; `label`,
`goto`, `if-goto` scoped as `<function>$<label>`; `function`, `call`,
`return` with the standard frame (return address, LCL, ARG, THIS, THAT below
the callee's arguments). Each call site is 16 words that jump to one shared
`$CALL` routine (R13 = argument count, R14 = callee); `return` is a jump to
one shared `$RETURN` routine. `gt` and `lt` of two runtime values are signed
comparisons through shared `$GT`/`$LT` routines that decide mixed-sign
operands by the sign of the first operand, so they are exact over the whole
16-bit range; `eq`, and `gt`/`lt` against a constant, are emitted inline and
are exact the same way. Within a straight-line run the translator folds
constant arithmetic, keeps a push in a register until the pop or operator
that consumes it, and updates a segment word in place when it is only
incremented, decremented, or combined with a constant (`M=M+1`, `M=M-1`).
A comparison followed by `not` and `if-goto` becomes one conditional jump.
A label, goto, call or return ends the run, and a `push` reads the segment
at that command, so a later write cannot change the value already pushed.
Alias rule: two segment words are assumed distinct only when both use the
same base pointer (`local`, `argument`, `this` or `that`) with different
indices, or both are fixed-address words (`temp`, `static`, `pointer`) at
different addresses. Every other pair may be the same RAM word, including a
pointer-based word against SP or an operand-stack word. Hence a delayed read
is written out before any store that may name the same word, and the pushes
still held in registers are written to the stack before any `local`,
`argument`, `this` or `that` word is pushed or popped. The program then reads
and writes every live stack word, SP, pointer and segment word exactly as the
unoptimized code would, for any LCL, ARG, THIS and THAT. A real stack top
consumed by an operator with a delayed right operand is updated in place, and
compared with a constant by popping it into D. A store of a constant or one
segment word to `local`/`argument`/`this`/`that` index 2 or more computes the
address into R13 first. A final pass drops stack traffic that only writes a
word above SP: a push popped at once, and a stack-top update popped at once,
across constant stores to `temp`/`static`, become one `@SP AM=M-1` with the
result in D.
Expression runs spill after at most 32 operators, bounding recursive
lowering for arbitrarily long VM input. R13-R15 are translator scratch, and
words at or above SP hold no defined value: neither the unoptimized nor the
optimized code promises what a temporary left there. The bootstrap
sets SP = 256, calls `Sys.init` with no arguments and halts if it returns.
Without bootstrap, execution starts at the first unit's first command and the
caller initializes SP. After the last unit the translator emits the halt loop
`($HALT) @$HALT 0;JMP`, which the emulator detects. A call to a function no
unit defines, a function defined twice, a bad segment, index or constant, or a
malformed line raises `VmError` naming the unit and line.

## Jack compiler

`compile_jack(text, name) -> str` compiles one class per file to VM text
following the public Jack grammar: `static`/`field` class variables,
`constructor`/`function`/`method` subroutines with `var` locals, `let` (with
array element targets), `if`/`else`, `while`, `do`, `return`, integer,
string and keyword constants (`true` = -1, `false`/`null` = 0, `this`),
array access, subroutine calls, binary operators `+ - * / & | < > =`
evaluated left to right without precedence, and unary `-` `~`. One
extension: the character constant `'x'` is the integer code of `x`.

Code generation follows the standard conventions so standard VM and OS
contracts apply: fields map to `this`, statics to `static`, parameters to
`argument` (a method's `this` is argument 0), locals to `local`;
constructors call `Memory.alloc` with the field count and return `this`;
methods set `pointer 0` from argument 0; `*` and `/` call `Math.multiply`
and `Math.divide`; string constants call `String.new` then
`String.appendChar` per character; array element access uses `pointer 1` and
`that 0`; `do` discards the result into `temp 0`; `void` subroutines return
0. Labels are `IF_ELSE<n>`, `IF_END<n>`, `WHILE<n>`, `WHILE_END<n>` with one
counter per class. Every subroutine must end with a `return` statement or
with an `if`/`else` whose two branches both end that way; a non-void
subroutine returns a value and a void one does not. Undefined
variables, field or `this` use in a function, a method call without an object
from a function, a constructor whose type is not its class, duplicate names,
a second class in a file, bad integers and unterminated comments raise
`JackError` naming the file and line.

A Jack program therefore needs an OS (`Memory.alloc`, `Math.multiply`,
`Math.divide`, `String.new`, `String.appendChar`, `Sys.init`) supplied as
Jack or VM units in the same build. The tests use a test-local stub under
`src/nand2tetris/tools/tests/fixtures/os_stub/`; products build with the
[Jack OS](#jack-os).

## Emulator

`HackEmulator(rom=None, jit=True)` holds `ram` (a 32768-entry list covering
RAM, SCREEN and the I/O words), `uart` (a `bytearray` of transmitted bytes),
`a`, `d`, `pc`, `instructions`, `frame` and `halted`. `load_rom(words)` and
`HackEmulator.from_hex(path)` load a program (the latter requires 32768
lines). `set_key(code)` holds a key; `run(n)` executes at most `n`
instructions and returns the number executed; `run_until_frame(f, n)` runs
until FRAME reaches `f` within a budget; `pixel(x, y)` reads the screen;
`screen_png(path)` writes a 512x256 1-bit grayscale PNG (zlib only) with set
pixels white (`screen_words_png_bytes(words)` renders the 8192 screen words
alone, as the UART `frame` readout does, and `png_1bit_bytes(width, height,
rows)` any packed 1-bit image the same way). Instruction counting is exact, FRAME advances on the exact
210000-instruction boundary, and runs are deterministic.

Execution stops, before executing the jump and without counting it, at a
halt idiom: the side-effect-free instruction `0;JMP` (comp 0, no
destination) whose target is itself, or the two-word `(END) @END 0;JMP`
loop (as emitted by the translator). Unconditional jumps with a destination
or another comp are ordinary instructions. A Jack `while (true) {}` is not
detected; use an instruction budget. Two execution paths share one generated ALU expression per control
word: an interpreter over pre-decoded instructions (the reference semantics)
and lazily compiled basic blocks, each one generated Python function running
up to 32 straight-line instructions. The last 31 instructions of every budget
run on the interpreter so counts stay exact; `jit=False` disables blocks.
The CLI prints executed instructions, frames, PC, halt state, elapsed time
and instructions per second, then the UART bytes as text.

## Build command

`n2t_build.py` expands directories to their `.jack`, `.vm` and `.asm` files
in name order. `.jack` files compile to `<Class>.vm` in the output
directory; all `.vm` units (compiled and given) translate to `program.asm`
with the bootstrap unless `--no-bootstrap`; an `.asm`-only input is
concatenated and assembled directly. Mixing `.asm` with `.jack`/`.vm`,
duplicate unit names, an output outside the repository `workdir/`, a missing
source or any tool error exits 2 with `n2t_build: <reason>`. Success writes
`rom.hex` and prints its used word count. The Python entry point is
`build(sources, output, bootstrap=True) -> dict`.

## Jack OS

[`src/nand2tetris/sw/os/`](../../../src/nand2tetris/sw/os/) is the minimal
Jack OS: eight classes written here from the public Jack semantics, limited
to what the compiler's conventions and [Tetris](#tetris) need. A program
builds by naming its own directory and the OS directory together. The VM
bootstrap calls `Sys.init`, which initializes Memory, Math, Screen and
Output, calls the program's `Main.main()` and then halts.

| Class | Services |
| --- | --- |
| `Sys` | `init()`; `halt()` spins forever; `error(code)` transmits `ERR<code>` and a newline, then halts; `putc(c)` waits while UART_TX bit 0 is busy and writes the byte; `print(String)`; `printInt(int)` transmits a signed decimal (digits by repeated subtraction of powers of ten, no division); `println()` transmits 10. |
| `Memory` | `init()`, `peek(address)`, `poke(address, value)`; `alloc(size)` is a bump allocator from 2048 (above the VM stack) to 16368 that never frees and raises error 1 when exhausted. Words 16368-16383 (`0x3FF0`-`0x3FFF`) are reserved for program configuration and debug words. |
| `Math` | `init()` builds the 16-entry power-of-two table read by `bit(i)`; `abs`, `min`, `max`; `multiply` is a 16-step shift-and-add, exact modulo 2^16 for any signs; `divide` truncates toward zero for magnitudes up to 32767 and raises error 2 for a zero divisor; `mod(x, y)` for positive `y`. |
| `Array` | `new(size)` is `Memory.alloc`. |
| `String` | `new(maxLength)`, `length()`, `charAt(i)`, `appendChar(c)` (ignored when full). Since nothing is freed, a program creates its constant strings once at start-up and keeps them. |
| `Screen` | `init()` clears the screen; `clear()`; `wordAddress(x, y)` is the address of the word holding pixel `x` on row `y`; `fillColumn(address, value, count)` writes `count` words one row apart; `fillRow(address, value, count)` writes consecutive words. There is no pixel-level drawing. |
| `Keyboard` | `keyPressed()` returns the KBD word. |
| `Output` | `init()` builds the font below. `word(address, which)` draws `SCORE` when `which` is 0 and `LINES` otherwise, five glyphs starting at the screen word `address`. `number(address, value)` draws a non-negative value in five positions there: leading blanks, and the ones place always drawn. There is no cursor and no arbitrary string. |

Error codes: 1 heap exhausted, 2 division by zero.

`Font.paint(address, rows)` copies seven words from `rows` to the screen
words `address`, `address + 32`, ... . Each glyph is those seven words, a
5-pixel shape in bits 0-4 (bit 0 is the leftmost pixel) and the rest dark,
one screen word wide. Glyphs are stored eight words apart; initialization
also caches their row addresses in a 19-entry table. `Font.put(address, digit, show, glyphs)`
selects a digit or the leading blank through that table and copies the seven
rows directly, avoiding nested Jack calls and repeated offset arithmetic.
`Output.number` extracts thousands, hundreds and tens with four bounded
comparisons (8, 4, 2 and 1 units) rather than up to nine single subtractions;
its five positions and leading-blank behavior are unchanged. Indices 0-9 are
the digits, then C E I L N O R S, then a blank. Rows, top to bottom: 0
`14 25 21 17 21 19 14` (slashed, so it is not O), 1 `4 10 4 4 4 4 14`, 2
`14 17 16 8 4 2 31`, 3 `14 17 16 12 16 17 14`, 4 `8 12 10 9 31 8 8`, 5
`31 1 15 16 16 17 14`, 6 `14 1 1 15 17 17 14`, 7 `31 16 8 4 2 2 2`, 8
`14 17 17 14 17 17 14`, 9 `14 17 17 31 16 16 14`, C `14 17 1 1 1 17 14`, E
`31 1 1 15 1 1 31`, I `14 4 4 4 4 4 14`, L `1 1 1 1 1 1 31`, N
`17 19 21 25 17 17 17`, O `14 17 17 17 17 17 14`, R `15 17 17 15 5 9 17`,
S `31 1 1 14 16 16 15`. The shapes are written for this OS, not taken from
a course font. `Font.paint` is VM rather than a Jack loop because a line
clear already uses most of the frame budget and a compiled array store is
several times a direct `pop that` word write.

## Tetris

[`src/nand2tetris/sw/tetris/`](../../../src/nand2tetris/sw/tetris/) holds
`Main.jack` (calls `Tetris.run()`), `Tetris.jack` and `Cell.vm`, a
hand-written VM function `Cell.fill(address, value)` that writes one cell's
ten pixel rows with `pop that <row>` (17 instructions per word against
about 60 for a compiled Jack array store), the hot path of a line clear.
`Cell.move(source, target, shown, address)` is the line-clear row shift:
it copies ten 0/1 board words from `source` to `target` and, for each cell
whose `shown` flag differs, updates the flag and writes the same ten pixel
rows from `address + c` with `(-value) & 0x7FFE`. `Tetris.moveRow` copies the
fill count and passes the source row, or a ten-word empty row for rows
vacated at the top, to this helper.
`Cell.preview(addresses, shown, mask, bits)` scans exactly 16 preview cells,
compares each 0/1 cached flag with the mask, and writes the same ten pixel
rows only for changed cells. `Tetris.initHud` caches the 16 first-lit-row
addresses; `Tetris.paintPreview` passes the rotation-zero mask to this local
VM helper. The helper changes drawing costs without consuming RNG state or
altering the sequence, board rules, colors, geometry or unchanged-cell policy.

```sh
python3 src/nand2tetris/tools/n2t_build.py src/nand2tetris/sw/tetris src/nand2tetris/sw/os \
  -o workdir/n2t/tetris
python3 src/nand2tetris/tools/hack_emu.py workdir/n2t/tetris/rom.hex --frames 60 --key 133 \
  --png workdir/n2t/tetris/screen.png
```

| Item | Contract |
| --- | --- |
| Board | 10 columns by 20 rows. Cell `(r, c)` is the 16 by 12 pixel block at `x = 176 + 16c`, `y = 8 + 12r`: exactly one screen word per pixel row. A block lights the cell's pixel rows 1-10 with the word `0x7FFE` (pixels 1-14), so blocks stay separated by one dark pixel; an empty cell is dark. One-pixel border lines at `x = 175`, `x = 336`, `y = 7` and `y = 248`. Every drawing operation is a whole-word write, and only cells whose state changes are rewritten. |
| Pieces | I, O, T, S, Z, J, L as 4x4 masks (bit `4r + c`), four clockwise rotations each, normalized to the top-left of the box: I `15 4369 15 4369`, O `51`, T `39 562 114 305`, S `54 561 54 561`, Z `99 306 99 306`, J `113 275 71 802`, L `116 785 23 547`. A piece spawns at column 3, row 0, rotation 0. |
| Sequence | 16-bit linear congruential generator `seed = seed * 25173 + 13849`; `piece = (seed & 32767) mod 7` in the order above. The default seed is 12345; a non-zero word at `0x3FF0` when the game starts overrides it. The state continues across games, so the sequence is reproducible from power-up. |
| Timing | One game step per change of FRAME: refresh the HUD, read the key, apply input, gravity and locking. A step that overruns one frame period simply delays the next step. Gravity drops the piece one row every `G` frames, where `G` is the word at `0x3FF1` when positive, else `20 - lines / 10` with a floor of 4; `G` is read every frame and a running countdown longer than it is shortened to it, so a change of the word takes effect within a frame. |
| Keys | Left 130 and right 132 move one cell per key press: a key code acts once when it differs from the previous frame's code, holding does not repeat. Up 131 rotates clockwise, kicked sideways by the first fitting offset of `0 -1 1 -2 2 -3 3`. Down 133 soft-drops one row per frame while held. Other codes are ignored. |
| Locking and lines | A piece that cannot move down locks. Full rows are removed and the rows above shift down; 1, 2, 3 or 4 rows score 100, 300, 500 or 800 and transmit `lines=<n> score=<s>` with a newline over UART. |
| Game over | When the next piece does not fit at its spawn position the game transmits `GAME OVER lines=<n> score=<s>` and a newline and waits; the next key press (after release) clears the board and starts again. |
| UART | `TETRIS` and a newline when the game starts, then the score lines above. |
| Debug word | `0x3FF2` holds the address of the board array once the game has started: 200 row-major cell words (1 = block) followed by 20 per-row block counts. Tests may place blocks there before a lock; the screen is not updated for them. |
| HUD | Left of the board, drawn with `Output` and the same cell pattern as the board. `SCORE` at (0, 8) and its five-digit field at (0, 16); `LINES` at (0, 28) and its field at (0, 36). The next piece, rotation 0, occupies the 4x4 whose cell `(r, c)` is the 16 by 12 block at `x = 16c`, `y = 56 + 12r`. Labels and the initial fields are drawn at start. Each step first refreshes the HUD for the state the previous step left: a digit field is rewritten only when its number changes, and the preview only when the next piece index changes. A lock's new score, lines and preview therefore appear one frame later and never share the line clear's frame. The generator runs one value ahead: each spawn takes the cached next piece and steps the generator once, so the sequence is unchanged and the preview needs no arithmetic of its own. |

The same ROM boots on the Hack computer RTL. No built image is tracked:
[`tetris_sim.py`](../../../src/nand2tetris/tools/tetris_sim.py) builds it
from these sources with `n2t_build.py` into a fresh directory below
`workdir/`, writes a one-target registry that adds the image as the
`hack_tetris` target's only runtime input (basename `hack_tetris_rom.hex`,
the fixture's `ROM_INIT_FILE`), and runs the builder on it; the
[system DV plan](../../src/nand2tetris/system/DV.md) owns that target.

```sh
python3 -m src.nand2tetris.tools.tetris_sim --target hack_tetris \
  --output workdir/n2t/hack_tetris/prepare --workdir workdir/n2t/hack_tetris/sim
```

Both directories must not exist yet and must lie below `workdir/`; an
existing, nested or outside path, or an unknown target, exits 1 with
`tetris_sim: <reason>`, and the builder's status is returned otherwise.

Boot (OS initialization including the screen clear, the font and cached
row addresses, the game tables, the HUD labels, the preview cell addresses,
the first spawn and the first HUD fields) takes about 526000 instructions,
under three frames; the first step runs at the first frame change after it.
The ROM is 12972 words. Ordinary directed steps use well under half of the
210000-instruction frame budget. The costliest steps are line clears, which
shift and redraw the rows above the cleared ones. Because each step refreshes
the HUD for the state the previous step left, a clear's frame does no HUD
drawing: it costs what it cost before the HUD plus about 370 instructions of
comparisons that find nothing to redraw. The next step redraws both
five-digit fields and up to six changed preview cells in about 7200
instructions.

The frame limit is 210000 instructions. Every directed clear step below
keeps half a frame, the
[toolchain headroom target](https://github.com/amichai-bd/nand2anything/issues/93)
of 105000 instructions, free; the emulator test asserts 105000 on each:

| Clear step (vertical I locked in column 9) | Instructions |
| --- | --- |
| Zero counters, soft drop, four rows under a 19-row stack | 75264 (256-instruction samples) |
| Score 29100, lines 195, newly pressed UP whose rotation fails, gravity due, four rows under a 15-row stack | 80958 |
| As above with a partly filled top row (sixteen rows shift; seeds 15 and 351) | 82917, 83071 |
| As above, a single floor clear (nineteen rows shift) | 86192 |

The largest leaves 123808 of the frame. The fixture places
blocks without drawing them, so every lit destination cell of a shift is
redrawn, close to a shift in which every destination cell changes. These are
directed measurements, not an exhaustive proof over every reachable state.
Drawing changes must keep HUD work out of the clear's frame or show that it
still fits. The emulator test prints the measured values.

## Showcase capture

[`tetris_showcase_capture.py`](../../../src/nand2tetris/tools/tetris_showcase_capture.py)
builds the Tetris ROM, boots it in the Hack emulator with a recorded seed
(default 15), writes three 512x256 1-bit screen PNGs and a sampled GIF
(1000 ms/frame, loop=0), and records provenance (commit, seed, command,
hashes) under a fresh directory strictly below `workdir/`. It reuses
`hack_emu.screen_png`; it does not run RTL or touch a board. Boot waits for
the real `Tetris.waitFrame` function, after initialization. Each sample waits
for drawing to finish: initialized spawn, three gravity drops (after one
counter-clamp step), then a left move with the next pending gravity drop.
An independent oracle written from the Board row above checks every pixel of
all 200 cells against the exact block or empty pattern (any other content
fails), identifies the spawned piece from the Pieces row's rotation-0 masks at
row 0, column 3, and asserts the expected translations. Labels name that piece
and its observed rows and columns, so they are truthful for every accepted
seed 0..65535; provenance records the piece, each sample's occupied cells and
the Pillow version. `test_tetris_showcase_capture.py` (level0) covers the
default seed, the 0, 1 and 65535 boundary seeds, partial-cell and
uninitialized-screen rejection, and out-of-range seed/output rejection. Output is
**simulation** media for [`wiki/showcase/tetris/`](../../showcase/tetris/README.md).
Only the curated stills, GIF and provenance named by the DevOps output policy
may be promoted; ROMs, build trees and logs stay ignored.

```sh
python3 -B src/nand2tetris/tools/tetris_showcase_capture.py \
  --output workdir/n2t/tetris-showcase/capture --seed 15
```

## Tests and regression

`python3 -m unittest discover -s src/nand2tetris/tools/tests` runs the
units: assembler encodings checked against the Hack ALU reference model in
`src/nand2tetris/dv/core/hack_model.py`, symbols and errors; VM arithmetic,
segments, branching, recursion, frame restoration and bootstrap executed on
the emulator, plus the optimizer's snapshot and aliasing cases (pushes held
across direct and indirect stores, `this`/`that` and `local`/`argument` reads
of SP and of operand-stack words under delayed pushes, `argument 5` against
`local 0` of a zero-argument call in both directions, all on both emulator
paths; long expressions) and seeded random programs run on both emulator paths
against a direct VM interpreter in the test: seeds 93 and 102, 800 top-level
programs each with branches, pointer writes and LCL/ARG/THIS/THAT aimed at SP,
the stack and the heap, and 1200 function bodies each on a frame of 0-3
arguments and 0-3 locals whose `local`/`argument` indices reach every frame
word and one past it (programs that read unallocated or scratch words are
skipped; 1605 are checked, in about 9 seconds); Jack exact code generation, error diagnostics and semantics
(operators, control flow, objects, arrays, strings, recursion) executed with
the stub OS; emulator ALU and random-program equivalence with the DV step
model on both execution paths, I/O words, FRAME timing, PNG structure, halt
idioms and CLI; and the build command end to end on the multi-class demo
under `tests/fixtures/demo/`. The emulator test prints the measured
throughput. Each test module is a `level0` entry of the `tetris` area in
`cfg/regression.json`.

`test_tetris_emulator.py` builds the Jack OS and Tetris ROM into
`workdir/n2t/tetris/`, boots it in the emulator and checks, through screen
pixels, the board debug word and the UART bytes: the title and border, the
predicted first piece of the default seed and the first three shapes of a seed
override (a Python replica of the generator and the mask table is the
reference; the first two are locked and the third is checked at spawn), gravity at the configured
period (period 2: one row per period and no drop on the in-between frame),
one move per key press with a second frame of the same key proving that
holding does not repeat, rotation with a wall kick, soft drop, a single line
clear with the rows above shifting down, a blocked spawn ending the game and
a key restarting it, the HUD (`SCORE`/`LINES`, the digit fields after a
one-line and a four-line clear, the preview matching the next piece of the
seeded sequence, and a digit left dark when a frame does not change the
score), and the per-frame instruction counts (ordinary frames below half the
budget, the zero-counter tall-stack four-row clear within 105000
instructions, half a frame).
The budget sample is the instructions each measured frame spends outside
`Tetris.waitFrame`, at 256-instruction resolution. Once that return to the
wait loop is observed, and once a game frame's step has returned there, the
rest of the frame is the spin and is not executed; the 210000-instruction
FRAME period remains the emulator unit test's contract. Compiled blocks
depend only on the ROM words and are reused across the games of the same
ROM in this module. The soft-drop down a 19-row well is not re-measured:
those frames are the same one-row budget already sampled.

The nonzero-counter boundary cases (a newly pressed UP whose rotation fails
with gravity due, from score 29100 and lines 195) are a four-row clear under
a fifteen-row stack (seed 15), the same with a partial top row at seeds 15
and 351 (two and six changed preview cells), and the single floor clear that
shifts nineteen rows. Each single-steps the exact instructions from the frame boundary
through first re-entry into the frame-wait loop, even if that crosses another
frame boundary, asserts the UART, the reference-cleared board and that
the HUD still shows the old counters and preview, and requires the step to
finish within 105000 instructions, half the frame. The following step is
measured the same way and must draw the new counters and preview within half
the budget. A deliberate edge-bit marker checks that an unchanged preview
cell is not rewritten. An independent specification model then compares all
8192 screen words, including all ten lit pixel rows, cell gaps, numeric
glyphs and unchanged words outside the drawing regions. A separate Output
fixture checks decimal carry boundaries and every digit across 0–32767
against Python decimal strings. Screens are written to
`workdir/n2t/tetris/png/` (`spawn`, `fell`, `left`, `right`, `rotated`,
`cleared`, `game_over`, `restarted`, `tetris`, `simultaneous_four_15`,
`simultaneous_four_top_15`, `simultaneous_four_top_351`,
`simultaneous_floor_351`). It is a `level1`
entry of the `tetris` area.

`registry:hack_tetris:test` declares both `Output.jack` and `Font.vm` as
ROM build inputs. That changed its execution recipe, so it was re-measured
with a clean `python3 tools/build/regress.py calibrate --entry
registry:hack_tetris:test` run under the
[build SPEC](../build/SPEC.md#execution-and-bounded-calibration) and remains a
`level1` entry of the `tetris` area.
