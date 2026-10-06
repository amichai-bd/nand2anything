"""tetris_showcase_capture: initialized states, the SPEC-geometry pixel oracle,
seed-truthful labels at the default and 16-bit boundary seeds, and output and
seed rejection."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from src.nand2tetris.tools import tetris_showcase_capture as capture
from src.nand2tetris.tools.hack_emu import HackEmulator
from src.nand2tetris.tools.n2t_build import ROOT, build

# Expected spawn cells written out from the SPEC piece masks (rotation 0 at
# row 0, column 3), independent of the tool's mask table.
SPAWNS = {
    "I": {(0, 3), (0, 4), (0, 5), (0, 6)},
    "O": {(0, 3), (0, 4), (1, 3), (1, 4)},
    "S": {(0, 4), (0, 5), (1, 3), (1, 4)},
}


class ShowcaseCaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = ROOT / "workdir/n2t/unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(dir=parent)
        cls.tree = Path(cls.temporary.name)
        cls.summary = build(list(capture.SOURCES), cls.tree / "build")

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def capture(self, seed):
        return capture.run(self.tree / f"seed-{seed}", seed, self.summary)

    def check_sequence(self, seed, piece):
        provenance = self.capture(seed)
        self.assertEqual((seed, piece), (provenance["seed"], provenance["piece"]))
        spawn = SPAWNS[piece]
        expected = [spawn, {(r + 3, c) for r, c in spawn}, {(r + 4, c - 1) for r, c in spawn}]
        for frame, cells in zip(provenance["frames"], expected):
            self.assertEqual(sorted(cells), [tuple(cell) for cell in frame["occupied_cells"]])
            self.assertIn(f"{piece} piece at row", frame["label"])
            self.assertTrue(frame["label"].endswith("(simulation)"), frame["label"])
            for other in set("IOTSZJL") - {piece}:
                self.assertNotIn(f"{other} piece", frame["label"])
        labels = [frame["label"] for frame in provenance["frames"]]
        return labels

    def test_default_seed_labels_name_the_spawned_i(self):
        self.assertEqual([
            "initialized spawn: I piece at row 0, columns 3..6 (simulation)",
            "after three gravity drops: I piece at row 3, columns 3..6 (simulation)",
            "one left move and the next gravity drop: I piece at row 4, columns 2..5 (simulation)",
        ], self.check_sequence(capture.DEFAULT_SEED, "I"))

    def test_boundary_seeds_label_their_own_pieces(self):
        self.check_sequence(0, "O")
        self.assertEqual(
            "initialized spawn: S piece at rows 0..1, columns 3..5 (simulation)",
            self.check_sequence(1, "S")[0])
        self.check_sequence(0xFFFF, "S")
        written = json.loads((self.tree / "seed-1/provenance.json").read_text())
        self.assertEqual(1, written["seed"])
        self.assertIn("--seed 1", written["command"])

    def test_oracle_rejects_uninitialized_and_partial_cells(self):
        rom = [int(line, 16) for line in self.summary["rom"].read_text().splitlines()]
        emu = HackEmulator(rom)
        self.assertEqual(set(), capture.cells(emu))
        with self.assertRaises(RuntimeError):
            capture.spawn_piece(set())
        # One stray pixel inside an otherwise empty cell is not a block.
        x, y = capture.CELL_X0 + 5, capture.CELL_Y0 + 2
        emu.ram[0x4000 + 32 * y + x // 16] |= 1 << (x % 16)
        with self.assertRaises(RuntimeError):
            capture.cells(emu)

    def test_rejects_out_of_range_seeds_and_unsafe_outputs(self):
        cases = [["--seed", "-1"], ["--seed", "65536"]]
        for extra in cases:
            fresh = (self.tree / f"reject{len(extra[1])}").relative_to(ROOT)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(1, capture.main(["--output", str(fresh), *extra]))
            self.assertFalse((ROOT / fresh).exists())
        for output in ("workdir", str(self.tree.relative_to(ROOT)), "wiki/showcase/tetris/x"):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(1, capture.main(["--output", output]))


if __name__ == "__main__":
    unittest.main()
