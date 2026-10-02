"""hack_tetris adapter: fresh-path rules, the ROM built from the Jack sources,
the generated one-target registry, and the builder command it dispatches."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from src.nand2tetris.tools import tetris_sim
from src.nand2tetris.tools.n2t_build import ROOT, build

sys.path.insert(0, str(ROOT / "tools/build"))
import rom_image  # noqa: E402


class TetrisSimTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "workdir/n2t/unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temporary.cleanup)
        self.tree = Path(self.temporary.name)

    def test_execute_builds_rom_registry_and_dispatches_builder(self):
        calls = []

        def fake_run(argv, cwd, timeout):
            calls.append((argv, cwd, timeout))
            return type("Done", (), {"returncode": 0})()

        output, workdir = self.tree / "prepare", self.tree / "sim"
        with contextlib.redirect_stdout(io.StringIO()):
            status = tetris_sim.execute("hack_tetris", output, workdir, run=fake_run)
        self.assertEqual(0, status)
        image = output / tetris_sim.ROM_IMAGE_NAME
        fresh = build(list(tetris_sim.SOURCES), self.tree / "reference")
        self.assertEqual(rom_image.read_text_exact(image), fresh["rom"].read_text(encoding="ascii"),
                         "the staged image is a fresh build of sw/tetris and sw/os")
        registry = json.loads((output / "registry.json").read_text())
        original = json.loads(tetris_sim.REGISTRY.read_text())["targets"]["hack_tetris"]
        self.assertEqual({"hack_tetris"}, set(registry["targets"]))
        prepared = registry["targets"]["hack_tetris"]
        self.assertEqual([image.relative_to(ROOT).as_posix()], prepared.pop("runtime_inputs"))
        self.assertEqual(original, prepared, "only the runtime input is added")
        [(argv, cwd, timeout)] = calls
        self.assertEqual(["-B", "tools/build/build.py", "--registry", str(output / "registry.json"),
                          "--workdir", str(workdir), "test", "hack_tetris"], argv[1:])
        self.assertEqual((ROOT, original["timeout_seconds"] + 5), (cwd, timeout))

    def test_paths_must_be_fresh_separate_and_below_workdir(self):
        existing = self.tree / "exists"
        existing.mkdir()
        with self.assertRaisesRegex(ValueError, "fresh"):
            tetris_sim.execute("hack_tetris", existing, self.tree / "sim")
        with self.assertRaisesRegex(ValueError, "fresh"):
            tetris_sim.execute("hack_tetris", ROOT / "src/out", self.tree / "sim")
        with self.assertRaisesRegex(ValueError, "separate"):
            tetris_sim.execute("hack_tetris", self.tree / "a", self.tree / "a/b")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            tetris_sim.execute("hack_vga", self.tree / "a", self.tree / "b")

    def test_cli_rejects_bad_paths_and_prints_help(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = tetris_sim.main(["--target", "hack_tetris", "--output", str(self.tree / "x"),
                                    "--workdir", str(self.tree / "x/y")])
        self.assertEqual(1, code)
        self.assertIn("tetris_sim: preparation and simulator directories must be separate", err.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            tetris_sim.main(["--help"])
        self.assertIn("--workdir", out.getvalue())


if __name__ == "__main__":
    unittest.main()
