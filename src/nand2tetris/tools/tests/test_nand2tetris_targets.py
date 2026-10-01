"""Project target compatibility and product source-closure checks."""
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tools/build"))
import build


class ProjectTargetTests(unittest.TestCase):
    def test_project_targets(self):
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        self.temp_path = REPO_ROOT / "workdir/unit-tests"
        self.assertEqual("cocotb", targets["hack_alu"].kind)
        self.assertEqual(4_096, targets["hack_alu"].max_cycles)
        self.assertEqual(
            "src.nand2tetris.dv.core.test_hack_alu",
            targets["hack_alu"].test_module,
        )
        self.assertEqual("cocotb", targets["hack_cpu_step"].kind)
        self.assertEqual(16, targets["hack_cpu_step"].max_cycles)
        self.assertEqual(
            "src.nand2tetris.dv.core.test_hack_cpu",
            targets["hack_cpu_step"].test_module,
        )
        self.assertEqual("cocotb", targets["hack_program_smoke"].kind)
        self.assertEqual(12, targets["hack_program_smoke"].max_cycles)
        self.assertEqual(
            "src.nand2tetris.dv.core.test_hack_program",
            targets["hack_program_smoke"].test_module,
        )
