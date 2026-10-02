"""Hack emulator: CPU semantics against the DV model, I/O map, PNG, halt, both paths."""
import contextlib
import io
import random
import struct
import tempfile
from pathlib import Path
import time
import unittest
import zlib

from src.nand2tetris.dv.core import hack_model
from src.nand2tetris.tools import hack_emu
from src.nand2tetris.tools.hack_asm import assemble
from src.nand2tetris.tools.hack_emu import (FRAME, FRAME_INSTRUCTIONS, KBD, SCREEN_BASE, UART_TX,
                                            HackEmulator)

ROOT = Path(__file__).resolve().parents[4]


def both_paths(rom):
    return [HackEmulator(rom, jit=True), HackEmulator(rom, jit=False)]


class SemanticsTests(unittest.TestCase):
    def test_alu_table_matches_the_dv_model(self):
        ram = [0] * 32768
        for control in range(128):
            for d, a in [(0, 0), (5, 3), (0xFFFF, 1), (0x8000, 0x7FFF), (0x1234, 0x0FF0)]:
                ram[a & 0x7FFF] = (a * 7 + 1) & 0xFFFF
                y = ram[a & 0x7FFF] if control & 0x40 else a
                expected, _, _ = hack_model.alu_reference(d, y, control & 0x3F)
                self.assertEqual(expected, hack_emu._ALU[control](d, a, a & 0x7FFF, ram), control)

    def test_random_programs_match_the_dv_step_model(self):
        """Random A/C words (all dest/jump/comp combinations) executed one at a
        time by the public-port DV model, including memory effects, must give
        the same A, D, PC, RAM and UART as both emulator paths."""
        seed = 48
        rng = random.Random(seed)
        for trial in range(6):
            rom = []
            for _ in range(512):
                if rng.random() < 0.4:
                    rom.append(rng.choice([rng.randrange(0x4000), rng.randrange(0x4000, 0x6003),
                                           rng.randrange(0x7FFF)]))
                else:
                    rom.append(0x8000 | rng.randrange(0x8000))  # bits 13/14 random too
            budget = rng.choice([1, 31, 32, 33, 1000, 5000])
            state, ram, uart = hack_model.HackState(), [0] * 32768, bytearray()
            for _ in range(budget):
                instruction = rom[state.pc] if state.pc < len(rom) else 0
                read = ram[state.a & 0x7FFF]
                next_state, write = hack_model.step(state, instruction, read)
                if hack_emu.is_halt_candidate(instruction) and (
                        state.a == state.pc or (state.a == state.pc - 1 and rom[state.a] == state.a)):
                    break  # documented halt idiom: the emulator stops before executing `0;JMP`
                if write.enable:
                    if write.address < KBD:
                        ram[write.address] = write.data
                    elif write.address == UART_TX:
                        uart.append(write.data & 0xFF)
                state = next_state
            for emulator in both_paths(rom):
                emulator.run(budget)
                self.assertEqual((state.a, state.d, state.pc), (emulator.a, emulator.d, emulator.pc),
                                 f"seed={seed} trial={trial} jit={emulator.jit}")
                self.assertEqual(ram, emulator.ram[:], f"seed={seed} trial={trial}")
                self.assertEqual(uart, emulator.uart)

    def test_jit_and_interpreter_agree_across_budget_boundaries(self):
        program = assemble("""
            @100
            M=0
            (LOOP)
            @100
            DM=M+1
            @KBD
            D=D+M
            @UART_TX
            M=D
            @200
            AM=M-1
            @LOOP
            0;JMP
        """)
        for budget in (1, 5, 31, 32, 33, 64, 777):
            runs = both_paths(program)
            for emulator in runs:
                emulator.set_key(3)
                self.assertEqual(budget, emulator.run(budget))
            self.assertEqual([(e.a, e.d, e.pc, e.ram[100], e.ram[200], bytes(e.uart)) for e in runs][0],
                             [(e.a, e.d, e.pc, e.ram[100], e.ram[200], bytes(e.uart)) for e in runs][1], budget)
            self.assertEqual(budget, runs[0].instructions)


class HaltAndWrapTests(unittest.TestCase):
    def test_only_side_effect_free_self_jumps_halt(self):
        """Unconditional jumps that write or compute keep running with identical
        state and counts on both paths; `0;JMP` idioms halt before the jump."""
        active = [("@0\nM=M+1;JMP\n", 100, 50), ("@7\nD=D+1;JMP\n", 64, 0), ("@0\nA=A;JMP\n", 33, 0),
                  ("@0\nM=0;JMP\n", 32, 0)]
        for text, budget, ram0 in active:
            for emulator in both_paths(assemble(text)):
                self.assertEqual(budget, emulator.run(budget), text)
                self.assertFalse(emulator.halted)
                self.assertEqual(ram0, emulator.ram[0])
                self.assertEqual(budget, emulator.instructions)
        self.assertTrue(all(not hack_emu.is_halt_candidate(w) for w in assemble("M=M+1;JMP\nD;JMP\n0;JEQ\nA=0;JMP\n")))
        self.assertTrue(hack_emu.is_halt_candidate(assemble("0;JMP\n")[0]))
        for text, executed in [("0;JMP\n", 0), ("(END)\n@END\n0;JMP\n", 1), ("@5\nD=A\n@2\n0;JMP\n@9\n", 3)]:
            for emulator in both_paths(assemble(text)):
                self.assertEqual(executed, emulator.run(1000), text)
                self.assertTrue(emulator.halted)
                self.assertEqual(executed, emulator.instructions)
                self.assertEqual(0, emulator.frame)

    def test_pc_wraps_at_the_rom_end_on_both_paths(self):
        for first, second in [(32767, 2), (32766, 3), (32768, 1), (10, 32760), (32769, 0)]:
            for emulator in both_paths([]):
                self.assertEqual(first, emulator.run(first))
                self.assertEqual(second, emulator.run(second))
                self.assertEqual((first + second) % 32768, emulator.pc)
        rom = [0] * 32767 + assemble("D=D+1\n")
        for emulator in both_paths(rom):
            emulator.run(32768 * 2 + 5)
            self.assertEqual((2, 5), (emulator.d, emulator.pc))


class IoTests(unittest.TestCase):
    def test_keyboard_and_uart(self):
        rom = assemble("@KBD\nD=M\n@100\nM=D\n@UART_TX\nD=M\n@101\nM=D\n@72\nD=A\n@UART_TX\nM=D\n"
                       "@105\nD=A\n@UART_TX\nM=D\n(END)\n@END\n0;JMP\n")
        for emulator in both_paths(rom):
            emulator.set_key(hack_emu.KEY_LEFT)
            executed = emulator.run(1000)
            self.assertEqual(17, executed, "the halt jump itself is not counted")
            self.assertTrue(emulator.halted)
            self.assertEqual(130, emulator.ram[100])
            self.assertEqual(0, emulator.ram[101], "UART_TX reads not busy")
            self.assertEqual(b"Hi", bytes(emulator.uart))
            self.assertEqual(0, emulator.ram[UART_TX], "transmitted byte is not stored")
            self.assertEqual(0, emulator.run(10), "halted stays halted")
            self.assertEqual(17, emulator.pc)

    def test_writes_to_read_only_io_words_are_ignored(self):
        rom = assemble("@KBD\nM=1\n@FRAME\nM=-1\n@24579\nM=1\n(END)\n@END\n0;JMP\n")
        for emulator in both_paths(rom):
            emulator.set_key(9)
            emulator.run(100)
            self.assertEqual(9, emulator.ram[KBD])
            self.assertEqual(0, emulator.ram[FRAME])
            self.assertEqual(0, emulator.ram[24579])

    def test_frame_counter_advances_every_210000_instructions(self):
        rom = assemble("(LOOP)\n@FRAME\nD=M\n@300\nM=D\n@LOOP\n0;JMP\n")
        for emulator in both_paths(rom):
            emulator.run(FRAME_INSTRUCTIONS - 1)
            self.assertEqual(0, emulator.frame)
            emulator.run(1)
            self.assertEqual(1, emulator.frame)
            self.assertEqual(1, emulator.ram[FRAME])
            self.assertEqual(2 * FRAME_INSTRUCTIONS, emulator.run_until_frame(3))
            self.assertEqual((3, 3 * FRAME_INSTRUCTIONS), (emulator.frame, emulator.instructions))
            emulator.run(6)
            self.assertEqual(3, emulator.ram[300])
            self.assertEqual(10, emulator.run_until_frame(99, max_instructions=10))

    def test_frame_only_advances_when_execution_crosses_a_boundary(self):
        for emulator in both_paths(assemble("0;JMP\n")):
            self.assertEqual(0, emulator.run(100))
            self.assertEqual((0, 0, True), (emulator.frame, emulator.ram[FRAME], emulator.halted))
        loop = assemble("(LOOP)\n@LOOP\nD=D+1;JMP\n(END)\n@END\n0;JMP\n")  # 2-word active loop, then a halt idiom
        for emulator in both_paths(loop):
            emulator.run(FRAME_INSTRUCTIONS)
            self.assertEqual((1, 1), (emulator.frame, emulator.ram[FRAME]))
            emulator.pc = 2  # halt immediately after the boundary: one instruction, then stop
            self.assertEqual(1, emulator.run(1000))
            self.assertEqual((1, 1, FRAME_INSTRUCTIONS + 1, True),
                             (emulator.frame, emulator.ram[FRAME], emulator.instructions, emulator.halted))
        for emulator in both_paths(loop):
            emulator.run(FRAME_INSTRUCTIONS)
            emulator.pc = emulator.a = 3  # sit on the `0;JMP` self-loop: zero progress at the boundary
            self.assertEqual(0, emulator.run(1000))
            self.assertEqual((1, FRAME_INSTRUCTIONS), (emulator.frame, emulator.instructions))

    def test_screen_pixels_and_png(self):
        rom = assemble("@SCREEN\nM=1\n@5\nD=A\n@16416\nM=D\n@24575\nM=-1\n(END)\n@END\n0;JMP\n")
        emulator = HackEmulator(rom)
        emulator.run(100)
        self.assertEqual(1, emulator.pixel(0, 0))
        self.assertEqual(0, emulator.pixel(1, 0))
        self.assertEqual((1, 0, 1), (emulator.pixel(0, 1), emulator.pixel(1, 1), emulator.pixel(2, 1)))
        self.assertEqual(1, emulator.pixel(511, 255))
        with tempfile.TemporaryDirectory(dir=ROOT / "workdir") as directory:
            path = Path(directory) / "screen.png"
            emulator.screen_png(path)
            data = path.read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        chunks, offset = {}, 8
        while offset < len(data):
            length, kind = struct.unpack(">I4s", data[offset:offset + 8])
            body = data[offset + 8:offset + 8 + length]
            self.assertEqual(struct.unpack(">I", data[offset + 8 + length:offset + 12 + length])[0],
                             zlib.crc32(kind + body) & 0xFFFFFFFF)
            chunks[kind] = body
            offset += 12 + length
        self.assertEqual((512, 256, 1, 0), struct.unpack(">IIBB", chunks[b"IHDR"][:10]))
        rows = zlib.decompress(chunks[b"IDAT"])
        self.assertEqual(256 * 65, len(rows))
        self.assertEqual(0x80, rows[1], "pixel (0,0) is the leftmost bit of the first byte")
        self.assertEqual(0xA0, rows[66], "pixels 0 and 2 of row 1")
        self.assertEqual(0xFF, rows[255 * 65 + 64])
        self.assertEqual(b"", chunks[b"IEND"])


class LoadingTests(unittest.TestCase):
    def test_hex_round_trip_and_bad_images(self):
        rom = assemble("@7\nD=A\n")
        with tempfile.TemporaryDirectory(dir=ROOT / "workdir") as directory:
            path = Path(directory) / "rom.hex"
            path.write_text("".join(f"{w:04x}\n" for w in rom + [0] * (32768 - len(rom))))
            emulator = HackEmulator.from_hex(path)
            self.assertEqual(rom, emulator.rom[:2])
            path.write_text("0007\n")
            with self.assertRaises(ValueError):
                HackEmulator.from_hex(path)
        with self.assertRaises(ValueError):
            HackEmulator([0] * 32769)
        with self.assertRaises(ValueError):
            HackEmulator().set_key(70000)

    def test_cli_runs_rom_and_writes_outputs(self):
        rom = assemble("@65\nD=A\n@UART_TX\nM=D\n@SCREEN\nM=-1\n(END)\n@END\n0;JMP\n")
        with tempfile.TemporaryDirectory(dir=ROOT / "workdir") as directory:
            directory = Path(directory)
            (directory / "rom.hex").write_text("".join(f"{w:04x}\n" for w in rom + [0] * (32768 - len(rom))))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = hack_emu.main([str(directory / "rom.hex"), "--instructions", "50", "--png",
                                      str(directory / "s.png"), "--uart-out", str(directory / "u.bin")])
                missing = hack_emu.main([str(directory / "missing.hex")])
            self.assertEqual((0, 2), (code, missing))
            self.assertIn("instructions=7 frames=0 pc=7 halted=True", out.getvalue())
            self.assertIn("uart: A", out.getvalue())
            self.assertIn("hack_emu:", err.getvalue())
            self.assertEqual(b"A", (directory / "u.bin").read_bytes())
            self.assertTrue((directory / "s.png").stat().st_size > 50)


class ThroughputTests(unittest.TestCase):
    def test_report_throughput(self):
        """Prints instructions per second for the PR; not asserted (shared host)."""
        rom = assemble("@0\nM=0\n(LOOP)\n@0\nDM=M+1\n@SCREEN\nD=D&A\n@300\nM=D\n@3\nD=A\n@LOOP\nD;JGT\n@LOOP\n0;JMP\n")
        emulator = HackEmulator(rom)
        start = time.perf_counter()
        count = emulator.run(2_000_000)
        elapsed = time.perf_counter() - start
        print(f"\nhack_emu throughput: {count / elapsed:,.0f} instructions/s ({elapsed:.2f}s)")
        self.assertEqual(2_000_000, count)


if __name__ == "__main__":
    unittest.main()
