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
| ROM image | The common `n2a_rom` portable `$readmemh` image defined by [`rom_image.py`](../../../tools/build/rom_image.py): exactly 32768 lines of 4 lowercase hex digits; unused words are 0. |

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
one shared `$RETURN` routine; `gt` and `lt` are signed comparisons through
shared `$GT`/`$LT` routines that decide mixed-sign operands by the sign of
the first operand, so they are exact over the whole 16-bit range. R13-R15
are translator scratch. The bootstrap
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
`src/nand2tetris/tools/tests/fixtures/os_stub/`; the product Jack OS is a
separate deliverable.

## Emulator

`HackEmulator(rom=None, jit=True)` holds `ram` (a 32768-entry list covering
RAM, SCREEN and the I/O words), `uart` (a `bytearray` of transmitted bytes),
`a`, `d`, `pc`, `instructions`, `frame` and `halted`. `load_rom(words)` and
`HackEmulator.from_hex(path)` load a program (the latter requires 32768
lines). `set_key(code)` holds a key; `run(n)` executes at most `n`
instructions and returns the number executed; `run_until_frame(f, n)` runs
until FRAME reaches `f` within a budget; `pixel(x, y)` reads the screen;
`screen_png(path)` writes a 512x256 1-bit grayscale PNG (zlib only) with set
pixels white. Instruction counting is exact, FRAME advances on the exact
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

## Tests and regression

`python3 -m unittest discover -s src/nand2tetris/tools/tests` runs the
units: assembler encodings checked against the Hack ALU reference model in
`src/nand2tetris/dv/core/hack_model.py`, symbols and errors; VM arithmetic,
segments, branching, recursion, frame restoration and bootstrap executed on
the emulator; Jack exact code generation, error diagnostics and semantics
(operators, control flow, objects, arrays, strings, recursion) executed with
the stub OS; emulator ALU and random-program equivalence with the DV step
model on both execution paths, I/O words, FRAME timing, PNG structure, halt
idioms and CLI; and the build command end to end on the multi-class demo
under `tests/fixtures/demo/`. The emulator test prints the measured
throughput. Each test module is a `level0` entry of the `tetris` area in
`cfg/regression.json`.
