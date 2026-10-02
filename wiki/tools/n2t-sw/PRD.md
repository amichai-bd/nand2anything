# nand2tetris software tools requirements

Build and run original Hack programs entirely from this repository. The
project-local Python toolchain compiles Jack classes to the stack VM,
translates VM units to Hack assembly, assembles Hack ROM images, and runs
them in a fast emulator of the n2t computer (Hack CPU, 32K ROM, 16K RAM,
512x256 screen, keyboard, UART transmit and frame counter). One build command
turns a directory of `.jack`, `.vm` or `.asm` sources into the common
`n2a_rom` image under `workdir/`; one emulator command runs that image,
captures UART bytes and writes the screen as PNG.

The tools are written here from the public Hack ISA, VM and Jack language
definitions; no Nand to Tetris course files, OS or online implementations
are copied or vendored. They use only the Python standard library. The
emulator is the first target for Jack software (the minimal Jack OS and
Tetris are developed emulator-first) and exposes a small Python API for
tests: load a ROM, hold a key, run a bounded number of instructions or until
a frame count, read RAM, screen and UART, write a PNG. It sustains at least
one million Hack instructions per second on the development host.

The first products built with the toolchain are the minimal Jack OS and
Tetris, both written in Jack in this repository: the OS offers only the
services the compiler's conventions and Tetris need, and Tetris plays on a
10 by 20 board of whole-word cells, paced by the frame counter, with a
seedable deterministic piece sequence, so the same program runs identically
in the emulator and on the Hack computer RTL and its behavior can be checked
by tests. The [SPEC](SPEC.md) owns the contracts, commands and tests; the
[Hack core](../../src/nand2tetris/core/HAS.md) owns CPU behavior.
