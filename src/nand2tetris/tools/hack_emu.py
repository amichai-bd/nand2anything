#!/usr/bin/env python3
"""Fast Hack computer emulator with the n2t memory map.

Memory map (wiki/tools/n2t-sw/SPEC.md): RAM 0x0000-0x3FFF, SCREEN
0x4000-0x5FFF (512x256 1 bpp, bit 0 of a word is its leftmost pixel, 32
words per row), KBD 0x6000, UART_TX 0x6001 (write: byte transmitted; read:
busy, always 0 here), FRAME 0x6002 (read-only, +1 every FRAME_INSTRUCTIONS
executed instructions). ROM holds 32768 words.

Two execution paths share one ALU expression generator: an interpreter over
pre-decoded instructions (the reference semantics, used for the tail of every
budget so instruction counts stay exact) and lazily compiled basic blocks,
each a generated Python function, for speed. Python API: `HackEmulator`.
PNG output uses only zlib.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import struct
import sys
import time
import zlib

ROM_WORDS = 32768
SCREEN_BASE = 0x4000
SCREEN_WIDTH = 512
SCREEN_HEIGHT = 256
SCREEN_WORDS = SCREEN_WIDTH * SCREEN_HEIGHT // 16
KBD = 0x6000
UART_TX = 0x6001
FRAME = 0x6002
FRAME_INSTRUCTIONS = 210000  # 420000 cycles per 640x480 frame at 25 MHz / 2 cycles per instruction
MASK = 0xFFFF

# Hack key codes beyond printable ASCII (contract in the n2t-sw SPEC).
KEY_NEWLINE, KEY_BACKSPACE, KEY_LEFT, KEY_UP, KEY_RIGHT, KEY_DOWN = 128, 129, 130, 131, 132, 133
KEY_HOME, KEY_END, KEY_PAGE_UP, KEY_PAGE_DOWN, KEY_INSERT, KEY_DELETE, KEY_ESC = 134, 135, 136, 137, 138, 139, 140
KEY_F1 = 141  # F1..F12 are 141..152


def alu_expression(control: int, use_m: bool) -> str:
    """Python expression computing the Hack ALU result for one 6-bit control
    word over d, a and ram[m] (m = a & 0x7FFF, the 15-bit memory address); the
    result is already masked to 16 bits."""
    zx, nx, zy, ny, f, no = ((control >> shift) & 1 for shift in range(5, -1, -1))
    x = "0" if zx else "d"
    y = "0" if zy else ("ram[m]" if use_m else "a")
    if nx:
        x = f"(~{x})"
    if ny:
        y = f"(~{y})"
    result = f"({x} + {y})" if f else f"({x} & {y})"
    if no:
        result = f"(~{result})"
    return f"{result} & 0xFFFF"


_ALU = [eval(f"lambda d, a, m, ram: {alu_expression(control & 0x3F, bool(control & 0x40))}")
        for control in range(128)]
# Jump field -> condition on the 16-bit result r (signed interpretation).
_JUMP = {1: "0 < r < 0x8000", 2: "r == 0", 3: "r < 0x8000", 4: "r > 0x7FFF",
         5: "r != 0", 6: "r == 0 or r > 0x7FFF", 7: "True"}
BLOCK_MAX = 32  # instructions per compiled block; the tail of a budget is interpreted


HALT_JUMP = 8  # decoded jump code for the side-effect-free `0;JMP` (unconditional, no dest)


def is_halt_candidate(word: int) -> bool:
    """`0;JMP`: a C-instruction with comp 0, no destination and an unconditional jump."""
    return word & 0x8FFF == 0x8A87


def decode(word: int) -> tuple:
    """Decode one ROM word into (alu or None, dest/value, jump)."""
    if not word & 0x8000:
        return (None, word & 0x7FFF, 0)
    jump = HALT_JUMP if is_halt_candidate(word) else word & 7
    return (_ALU[(word >> 6) & 0x7F], (word >> 3) & 7, jump)


class HackEmulator:
    """Hack CPU plus n2t memory map. State is plain attributes; `ram` is a
    32768-entry list covering RAM, SCREEN and the I/O words."""

    def __init__(self, rom: list[int] | None = None, jit: bool = True) -> None:
        self.ram = [0] * ROM_WORDS
        self.uart = bytearray()
        self.a = self.d = self.pc = 0
        self.instructions = 0
        self.frame = 0
        self.halted = False
        self.jit = jit
        self._cache: dict[int, tuple] = {}
        self.code: list[tuple] = []
        self.rom: list[int] = []
        self._blocks: list = []
        self.load_rom(rom or [])

    # -- loading -------------------------------------------------------------
    def load_rom(self, words: list[int]) -> None:
        if len(words) > ROM_WORDS:
            raise ValueError(f"ROM holds {ROM_WORDS} words, got {len(words)}")
        cache = self._cache
        self.rom = list(words) + [0] * (ROM_WORDS - len(words))
        self.code = [cache.setdefault(word, decode(word)) for word in self.rom]
        self._blocks = [None] * ROM_WORDS
        self.a = self.d = self.pc = 0
        self.halted = False

    @classmethod
    def from_hex(cls, path: Path | str) -> "HackEmulator":
        """Load the common `n2a_rom` portable image (32768 lines of 4 hex digits)."""
        lines = Path(path).read_text(encoding="ascii").splitlines()
        if len(lines) != ROM_WORDS:
            raise ValueError(f"{path}: expected {ROM_WORDS} lines, found {len(lines)}")
        return cls([int(line, 16) for line in lines])

    # -- I/O -----------------------------------------------------------------
    def set_key(self, code: int) -> None:
        """Key currently held (0 = none), as read at KBD."""
        if not 0 <= code <= MASK:
            raise ValueError(f"key code {code} out of range")
        self.ram[KBD] = code

    def pixel(self, x: int, y: int) -> int:
        return (self.ram[SCREEN_BASE + y * 32 + (x >> 4)] >> (x & 15)) & 1

    def screen_png(self, path: Path | str) -> None:
        Path(path).write_bytes(screen_png_bytes(self.ram))

    # -- execution -----------------------------------------------------------
    def run(self, max_instructions: int) -> int:
        """Execute up to `max_instructions`. Stops early, without counting the
        jump, at a halt idiom: the side-effect-free `0;JMP` instruction jumping
        to itself, or the two-word `(END) @END 0;JMP` loop (as emitted by the
        translator). Returns the number executed."""
        executed = 0
        while executed < max_instructions and not self.halted:
            until_frame = FRAME_INSTRUCTIONS - self.instructions % FRAME_INSTRUCTIONS
            budget = min(max_instructions - executed, until_frame)
            count = self._run_blocks(budget) if self.jit else 0
            if not self.halted:
                count += self._run_chunk(budget - count)
            executed += count
            self.instructions += count
            if count == until_frame:  # execution reached the next boundary
                self.frame += 1
                self.ram[FRAME] = self.frame & MASK
        return executed

    def run_until_frame(self, frame: int, max_instructions: int = 1 << 62) -> int:
        """Run until the FRAME counter reaches `frame`, a halt loop, or the budget."""
        executed = 0
        while self.frame < frame and not self.halted and executed < max_instructions:
            executed += self.run(min(max_instructions - executed,
                                     FRAME_INSTRUCTIONS - self.instructions % FRAME_INSTRUCTIONS))
        return executed

    def _run_blocks(self, budget: int) -> int:
        """Run whole compiled basic blocks while at least BLOCK_MAX instructions
        remain, so a block never overruns the budget. Returns the count run."""
        blocks, ram, uart = self._blocks, self.ram, self.uart
        a, d, pc = self.a, self.d, self.pc
        done = 0
        while budget - done >= BLOCK_MAX:
            block = blocks[pc]
            if block is None:
                block = blocks[pc] = self._compile_block(pc)
            run, length = block
            a, d, pc, halted = run(a, d, ram, uart)
            if halted:
                self.halted = True
                done += length - 1  # the halting jump itself is not counted
                break
            done += length
        self.a, self.d, self.pc = a, d, pc
        return done

    def _compile_block(self, start: int) -> tuple:
        """Translate the straight-line run of instructions at `start` (ending
        at the first jump, BLOCK_MAX instructions or the ROM end) into one
        Python function (a, d, ram, uart) -> (a, d, pc, halted)."""
        lines = ["def block(a, d, ram, uart):"]
        pc = start
        while True:
            word = self.rom[pc]
            if not word & 0x8000:
                lines.append(f"    a = {word & 0x7FFF}")
                jump = 0
            else:
                dest, jump = (word >> 3) & 7, word & 7
                if word & 0x1000 or dest & 1:
                    lines.append("    m = a & 0x7FFF")
                lines.append(f"    r = {alu_expression((word >> 6) & 0x3F, bool(word & 0x1000))}")
                if jump and dest & 4:
                    lines.append("    t = a")
                if dest & 1:
                    lines.append(f"    if m < {KBD}:\n        ram[m] = r\n"
                                 f"    elif m == {UART_TX}:\n        uart.append(r & 0xFF)")
                if dest & 2:
                    lines.append("    d = r")
                if dest & 4:
                    lines.append("    a = r")
                if jump:
                    target = "t" if dest & 4 else "a"
                    if is_halt_candidate(word):  # halt idioms: `0;JMP` to itself or `(L) @L 0;JMP`
                        halt = f"a == {pc}"
                        if self.rom[pc - 1] == pc - 1:
                            halt += f" or a == {pc - 1}"
                        lines.append(f"    if {halt}:\n        return a, d, {pc}, True")
                    lines.append(f"    if {_JUMP[jump]}:\n        return a, d, {target} & 0x7FFF, False")
            pc = (pc + 1) & 0x7FFF
            if jump or pc - start >= BLOCK_MAX or pc == 0:
                break
        lines.append(f"    return a, d, {pc}, False")
        namespace: dict = {}
        exec("\n".join(lines), namespace)
        return namespace["block"], (pc - start) & 0x7FFF

    def _run_chunk(self, count: int) -> int:
        # Interpreter: the reference semantics, also used for the last
        # BLOCK_MAX-1 instructions of every budget so counts stay exact.
        ram, code, uart, rom = self.ram, self.code, self.uart, self.rom
        a, d, pc = self.a, self.d, self.pc
        remaining = count
        while remaining:
            remaining -= 1
            alu, dest, jump = code[pc]
            if alu is None:
                a = dest
                pc = (pc + 1) & 0x7FFF
                continue
            m = a & 0x7FFF
            r = alu(d, a, m, ram)
            if jump and (jump >= 7 or (jump & 1 and 0 < r < 0x8000)
                         or (jump & 2 and r == 0) or (jump & 4 and r > 0x7FFF)):
                if jump == HALT_JUMP and (a == pc or (a == pc - 1 and rom[a] == a)):
                    self.halted = True
                    remaining += 1
                    break
                next_pc = a
            else:
                next_pc = pc + 1
            if dest:
                if dest & 1:
                    if m < KBD:
                        ram[m] = r
                    elif m == UART_TX:
                        uart.append(r & 0xFF)
                if dest & 2:
                    d = r
                if dest & 4:
                    a = r
            pc = next_pc & 0x7FFF
        self.a, self.d, self.pc = a, d, pc
        return count - remaining


# -- PNG -------------------------------------------------------------------
_REVERSE = bytes(int(f"{i:08b}"[::-1], 2) for i in range(256))


def png_1bit_bytes(width: int, height: int, rows: list[bytes]) -> bytes:
    """1-bit grayscale PNG from packed rows (MSB first, set bits white)."""
    body = bytearray()
    for row in rows:
        body.append(0)  # filter: none
        body += row

    def chunk(kind: bytes, data: bytes) -> bytes:
        payload = kind + data
        return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(body), 9)) + chunk(b"IEND", b""))


def screen_png_bytes(ram: list[int]) -> bytes:
    """1-bit grayscale PNG of the screen words: set bits are white pixels."""
    return screen_words_png_bytes(ram[SCREEN_BASE:SCREEN_BASE + SCREEN_WORDS])


def screen_words_png_bytes(words: list[int]) -> bytes:
    """PNG of the 8192 screen words alone (bit 0 of a word is its leftmost pixel)."""
    rows = []
    for y in range(SCREEN_HEIGHT):
        base = y * 32
        rows.append(bytes(b for word in words[base:base + 32] for b in (_REVERSE[word & 0xFF], _REVERSE[word >> 8])))
    return png_1bit_bytes(SCREEN_WIDTH, SCREEN_HEIGHT, rows)


# -- CLI -------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run a Hack ROM image in the n2t emulator.")
    parser.add_argument("rom", type=Path, help="ROM hex image (32768 lines)")
    parser.add_argument("--instructions", type=int, default=10_000_000,
                        help="instruction budget (default 10000000)")
    parser.add_argument("--frames", type=int, help="stop once FRAME reaches this count")
    parser.add_argument("--key", type=int, default=0, help="key code held at KBD during the run")
    parser.add_argument("--png", type=Path, help="write the final screen to this PNG")
    parser.add_argument("--uart-out", type=Path, help="write captured UART bytes to this file")
    args = parser.parse_args(argv)
    try:
        emulator = HackEmulator.from_hex(args.rom)
    except (OSError, ValueError) as error:
        print(f"hack_emu: {error}", file=sys.stderr)
        return 2
    emulator.set_key(args.key)
    start = time.perf_counter()
    if args.frames is not None:
        executed = emulator.run_until_frame(args.frames, args.instructions)
    else:
        executed = emulator.run(args.instructions)
    elapsed = time.perf_counter() - start
    if args.png:
        emulator.screen_png(args.png)
    if args.uart_out:
        args.uart_out.write_bytes(bytes(emulator.uart))
    rate = executed / elapsed if elapsed else float("inf")
    print(f"instructions={executed} frames={emulator.frame} pc={emulator.pc} "
          f"halted={emulator.halted} seconds={elapsed:.3f} rate={rate:,.0f}/s")
    if emulator.uart:
        print("uart:", emulator.uart.decode("ascii", "replace"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
