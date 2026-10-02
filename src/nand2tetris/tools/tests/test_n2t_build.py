"""Build CLI: Jack/VM/asm directories to ROM images, end-to-end run, output scope and errors."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

from src.nand2tetris.tools import n2t_build
from src.nand2tetris.tools.hack_emu import HackEmulator
from src.nand2tetris.tools.n2t_build import ROOT, BuildError, build

sys.path.insert(0, str(ROOT / "tools/build"))
import rom_image  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class BuildTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "workdir/n2t/unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temporary.cleanup)
        self.tree = Path(self.temporary.name)

    def test_multi_class_jack_program_runs_end_to_end(self):
        """Demo classes plus the test-local OS stub: compile, translate,
        assemble, load the exact ROM image, run, check RAM and UART."""
        summary = build([FIXTURES / "demo", FIXTURES / "os_stub"], self.tree / "demo")
        image = rom_image.parse_hex_file(summary["rom"], 16, 32768)
        self.assertEqual(32768, len(image.words))
        self.assertLess(summary["words"], 32768)
        self.assertTrue(all(word == 0 for word in image.words[summary["words"]:]))
        self.assertEqual({"Main.vm", "Counter.vm", "Sys.vm", "Memory.vm", "Math.vm", "Array.vm",
                          "String.vm", "program.asm", "rom.hex"},
                         {path.name for path in (self.tree / "demo").iterdir()})
        emulator = HackEmulator.from_hex(summary["rom"])
        executed = emulator.run(2_000_000)
        self.assertTrue(emulator.halted, "Sys.init returned to the halt loop")
        self.assertEqual([55, 2, 100], emulator.ram[1000:1003])
        self.assertEqual(b"sum=55\n", bytes(emulator.uart))
        self.assertEqual(executed, emulator.instructions)
        self.assertEqual(256 + 1, emulator.ram[0], "stack holds only Sys.init's return value")

    def test_vm_without_bootstrap_and_asm_only(self):
        (self.tree / "Loop.vm").write_text("push constant 3\npush constant 4\nadd\npop static 0\n")
        summary = build([self.tree / "Loop.vm"], self.tree / "vm", bootstrap=False)
        emulator = HackEmulator.from_hex(summary["rom"])
        emulator.ram[0] = 256
        emulator.run(1000)
        self.assertTrue(emulator.halted)
        self.assertEqual(7, emulator.ram[16])
        self.assertNotIn("Sys.init", (self.tree / "vm/program.asm").read_text())

        asm = self.tree / "asm"
        asm.mkdir()
        (asm / "b.asm").write_text("@7\nD=D+A\n@100\nM=D\n(END)\n@END\n0;JMP\n")
        (asm / "a.asm").write_text("@5\nD=A\n")
        summary = build([asm], self.tree / "asm-out")
        emulator = HackEmulator.from_hex(summary["rom"])
        emulator.run(100)
        self.assertEqual(12, emulator.ram[100], "files assemble in name order")
        self.assertEqual(8, summary["words"])

    def test_errors(self):
        (self.tree / "x.asm").write_text("@1\n")
        (self.tree / "Y.jack").write_text("class Y { function void f() { return; } }")
        with self.assertRaisesRegex(BuildError, "mix"):
            build([self.tree / "x.asm", self.tree / "Y.jack"], self.tree / "out")
        with self.assertRaisesRegex(BuildError, "below"):
            build([self.tree / "x.asm"], ROOT / "src/nand2tetris/out")
        with self.assertRaisesRegex(BuildError, "below"):
            build([self.tree / "x.asm"], ROOT / "workdir")
        empty = self.tree / "empty"
        empty.mkdir()
        with self.assertRaisesRegex(BuildError, "no .jack"):
            build([empty], self.tree / "out")
        with self.assertRaisesRegex(BuildError, "not a"):
            build([self.tree / "missing.jack"], self.tree / "out")
        (self.tree / "Y.vm").write_text("push constant 1\n")
        with self.assertRaisesRegex(BuildError, "duplicate unit names: \\['Y'\\]"):
            build([self.tree / "Y.jack", self.tree / "Y.vm"], self.tree / "out")
        (self.tree / "Bad.jack").write_text("class Bad { function void f() { let q = 1; return; } }")
        with self.assertRaisesRegex(BuildError, "Bad.jack: line 1: undefined variable 'q'"):
            build([self.tree / "Bad.jack"], self.tree / "out")
        (self.tree / "Bad.vm").write_text("push constant 1\npop constant 1\n")
        with self.assertRaisesRegex(BuildError, "Bad.vm line 2"):
            build([self.tree / "Bad.vm"], self.tree / "out")
        (self.tree / "big.asm").write_text("@0\n" * 32769)
        with self.assertRaisesRegex(BuildError, "ROM holds"):
            build([self.tree / "big.asm"], self.tree / "out")

    def test_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = n2t_build.main([str(FIXTURES / "demo"), str(FIXTURES / "os_stub"), "-o", str(self.tree / "cli")])
            bad = n2t_build.main([str(FIXTURES / "demo"), "-o", str(self.tree / "cli2")])
        self.assertEqual((0, 2), (code, bad))
        self.assertIn("rom.hex", out.getvalue())
        self.assertIn("of 32768 ROM words", out.getvalue())
        self.assertTrue((self.tree / "cli/rom.hex").is_file())
        self.assertIn("n2t_build: call to undefined function(s): Array.new, ", err.getvalue())
        self.assertIn("Sys.init", err.getvalue())


if __name__ == "__main__":
    unittest.main()
