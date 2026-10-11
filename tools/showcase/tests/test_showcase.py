"""Unit tests and the repository freshness check for tools/showcase."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import hierarchy  # noqa: E402
import replay  # noqa: E402
import showcase  # noqa: E402
import stats  # noqa: E402

# Every file the committed panels are rendered from, named literally so CI's
# path selection (tools/ci/ci.py) runs this suite whenever one of them changes.
# test_selection_anchors_match_inputs keeps this list equal to the configs.
SELECTION_ANCHORS = (
    "src/nand2tetris/cfg/showcase.json",
    "wiki/showcase/tetris/build-and-tests.svg",
    "wiki/showcase/tetris/project-stats.svg",
    "wiki/showcase/tetris/regress-level0-summary.json",
    "wiki/showcase/tetris/system-hierarchy.svg",
    "wiki/src/nand2tetris/fpga/DE2-115.md",
    "wiki/src/nand2tetris/rtl-diagram/nand2tetris-rtl-diagram.json",
    "src/nand2mario/cfg/showcase.json",
    "wiki/showcase/nand2mario/build-and-tests.svg",
    "wiki/showcase/nand2mario/project-stats.svg",
    "wiki/showcase/nand2mario/regress-level0-summary.json",
    "wiki/showcase/nand2mario/system-hierarchy.svg",
    "wiki/src/nand2mario/fpga/MAS.md",
    "wiki/src/nand2mario/rtl-diagram/nand2mario-rtl-diagram.json",
    "src/nand2doom/cfg/showcase.json",
    "wiki/showcase/doom/build-and-tests.svg",
    "wiki/showcase/doom/project-stats.svg",
    "wiki/showcase/doom/regress-level0-summary.json",
    "wiki/showcase/doom/system-hierarchy.svg",
    "wiki/src/nand2doom/fpga/MAS.md",
    "wiki/src/nand2doom/rtl-diagram/nand2doom-rtl-diagram.json",
    "src/nand2linux/cfg/showcase.json",
    "wiki/perf-history/n2l/records/2026-10-11-pr0544.json",
    "wiki/showcase/nand2linux/build-and-tests.svg",
    "wiki/showcase/nand2linux/project-stats.svg",
    "wiki/showcase/nand2linux/regress-level0-summary.json",
    "wiki/showcase/nand2linux/system-hierarchy.svg",
    "wiki/src/nand2linux/rtl-diagram/nand2linux-rtl-diagram.json",
)


def diagram(children_of_soc=2):
    """A minimal rtl_diagram document: top -> {u_soc -> leaves, u_pll}."""
    mods = {
        "top": {"source": "src/p/rtl/other/top.sv", "loc": 10},
        "soc": {"source": "src/p/rtl/other/soc.sv", "loc": 20},
        "ram__D8": {"source": "src/common/rtl/ram.sv", "loc": 5, "orig_name": "ram"},
        "cpu": {"source": "src/p/rtl/core/cpu.sv", "loc": 30},
        "pll": {"source": "src/p/rtl/other/pll.sv", "loc": 3},
    }
    inst = [
        {"id": 0, "name": "top", "module": "top", "parent": None, "children": [1, 4]},
        {"id": 1, "name": "u_soc", "module": "soc", "parent": 0, "children": [2]},
        {"id": 2, "name": "u_cpu", "module": "cpu", "parent": 1, "children": list(range(5, 5 + children_of_soc))},
        {"id": 4, "name": "u_pll", "module": "pll", "parent": 0, "children": []},
    ] + [{"id": 5 + k, "name": "u_ram", "module": "ram__D8", "parent": 2, "children": []}
         for k in range(children_of_soc)]
    return {"profiles": [{
        "name": "sys", "instances": inst, "modules": mods, "identity_sha256": "ab" * 32,
        "stats": {"instances": len(inst), "modules": 5, "max_depth": 3, "packages": 1},
        "sources": [{"path": "src/common/rtl/ram.sv"}, {"path": "src/p/rtl/core/cpu.sv"}]}]}


LANES = [{"title": "Core", "color": "#123456", "sources": ["src/p/rtl/core/*"]},
         {"title": "Board", "color": "#654321", "top_level": True}]


class HierarchyTest(unittest.TestCase):
    def test_expand_groups_and_lanes(self):
        svg = hierarchy.render(diagram(3), {"profile": "sys", "expand": ["u_soc"], "lanes": LANES}, "d.json")
        self.assertIn("u_cpu", svg)
        self.assertIn("u_ram : ram ×3", svg)  # identical siblings collapse
        self.assertIn("u_pll", svg)
        self.assertNotIn(">u_soc<", svg)  # expanded, not drawn as a box
        self.assertIn("45 LOC", svg)  # cpu 30 + 3 x ram 5
        self.assertIn("Expanded: u_soc (soc)", svg)

    def test_unmatched_lane_and_bad_expand_fail(self):
        with self.assertRaisesRegex(ValueError, "no lane matches"):
            hierarchy.render(diagram(), {"profile": "sys", "expand": ["u_soc"], "lanes": LANES[:1]}, "d")
        with self.assertRaisesRegex(ValueError, "expand names"):
            hierarchy.render(diagram(), {"profile": "sys", "expand": ["u_nope"], "lanes": LANES}, "d")

    def test_clip(self):
        self.assertEqual(hierarchy.clip("abcdef", 1000, 10), "abcdef")
        self.assertTrue(hierarchy.clip("x" * 80, 100, 10).endswith("…"))


class ReplayTest(unittest.TestCase):
    def summary(self):
        return {"elapsed": 9.5, "returncode": 1, "outcomes": {
            "python:src/nand2doom/tools/tests/test_b.py": {"result": "PASS", "elapsed": 2.0},
            "registry:n2d_a:test": {"result": "FAIL", "elapsed": 1.0},
            "check:c": {"result": "SKIPPED", "elapsed": 3.0}}}

    def test_every_result_is_shown_in_duration_order(self):
        svg = replay.render(self.summary(), {"revision": "abc1234", "host": "box", "jobs": 2}, "doom", "s.json")
        self.assertLess(svg.index("n2d_a"), svg.index("test_b.py"))
        self.assertLess(svg.index("test_b.py"), svg.index(">c<"))
        self.assertIn('class="f">FAIL', svg)
        self.assertIn('class="w">SKIPPED', svg)
        self.assertIn("1/3 PASS · 1 FAIL · 1 SKIPPED · wall 9.5s · exit 1", svg)
        self.assertIn("--area doom --level level0 --jobs 2", svg)
        self.assertIn("revision abc1234", svg)

    def test_empty_summary_fails(self):
        with self.assertRaises(ValueError):
            replay.render({"outcomes": {}, "elapsed": 0, "returncode": 0}, {"revision": "r", "host": "h", "jobs": 1}, "a", "s")


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class CountingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        files = {
            "src/p/rtl/core/cpu.sv": "module cpu;\n\n  // c\nendmodule\n",
            "src/p/dv/cpu/test_cpu.py": ("import cocotb\n@cocotb.test()\nasync def runs(dut):\n    pass\n"
                                         "def helper():\n    pass\nclass T:\n    def test_a(self):\n        pass\n"),
            "src/p/sw/main.c": "int main(void)\n{\n\n  return 0;\n}\n",
            "src/p/sw/third_party/vendored.c": "int x;\n",
            "src/p/sw/data.json": "{}\n",
            "src/p/tools/tool.py": "def test_not_a_test_file():\n    pass\n",
            "src/p/fpga/Makefile": "all:\n\techo\n",
            "src/p/README.md": "# p\n",
            "src/common/rtl/ram.sv": "module ram;\nendmodule\n",
            "src/common/rtl/unused.sv": "module unused;\nendmodule\n",
            "d.json": json.dumps(diagram()),
        }
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text)
        (self.root / "workdir").mkdir()
        (self.root / "workdir/big.py").write_text("x = 1\n" * 100)
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text("workdir/\n")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        self.cfg = {"project": "p", "area": "parea", "hierarchy": {"diagram": "d.json"}}

    def tearDown(self):
        self.tmp.cleanup()

    def entries(self):
        e = lambda area, level, physical=False: SimpleNamespace(area=area, level=level, physical=physical)
        return [e("parea", "level0"), e("parea", "level0"), e("parea", "level1"), e("parea", None),
                e("parea", "levellong"), e("parea", "level0", True), e("other", "level0")]

    def test_snapshot_counts(self):
        snap = stats.snapshot(self.root, self.cfg, entries=self.entries())
        code = snap["code"]
        self.assertEqual(code["rtl"], {"files": 1, "loc": 3})
        self.assertEqual(code["dv"], {"files": 1, "loc": 9})
        self.assertEqual(code["sw"], {"files": 1, "loc": 4})  # third_party and JSON excluded
        self.assertEqual(code["tools"], {"files": 1, "loc": 2})
        self.assertEqual(code["other"], {"files": 1, "loc": 2})  # Makefile; README not code
        self.assertEqual(snap["common"], {"files": 1, "loc": 2})  # only the diagram-named file
        self.assertEqual(snap["tests"], {"levels": {"level0": 2, "level1": 1, "level2": 0, "levellong": 1},
                                         "functions": 2})  # test_a and the cocotb test
        self.assertEqual(len(snap["revision"]), 7)

    def test_dirty_tree_is_refused_unless_allowed(self):
        (self.root / "src/p/rtl/core/cpu.sv").write_text("module cpu;\nendmodule\n")
        with self.assertRaisesRegex(ValueError, "uncommitted"):
            stats.snapshot(self.root, self.cfg, entries=[])
        self.assertTrue(stats.snapshot(self.root, self.cfg, entries=[], allow_dirty=True)["revision"].endswith("-dirty"))

    def test_fit_values_must_appear_in_named_section(self):
        doc = self.root / "fit.md"
        doc.write_text("# Board EP4\n\n## Fitted results\n\n| LE | 1,000 of 2,000 | regs 300 | M9K 4 of 8 | slack 1.5 ns |\n\n## Other\n9,999\n")
        spec = {"kind": "markdown", "source": "fit.md", "section": "Fitted results", "board": "B", "device": "EP4",
                "recorded": "#1", "le": "1,000", "le_total": "2,000", "registers": "300", "m9k": "4",
                "m9k_total": "8", "setup_slack_ns": "1.5"}
        self.assertEqual(stats.fit(self.root, spec)["le"], "1,000")
        with self.assertRaisesRegex(ValueError, "le '9,999' not recorded"):
            stats.fit(self.root, dict(spec, le="9,999"))

    def test_perf_record_fit(self):
        (self.root / "r.json").write_text(json.dumps({"quartus": {
            "le": 67613, "regs": 30370, "m9k": 190, "measured": "40db2d6" + "0" * 33,
            "slack_ns": {"a": 0.884, "b": 1.5}}}))
        (self.root / "totals.md").write_text("EP4CE115F29C7 has 114,480 LEs and 432 M9Ks")
        spec = {"kind": "n2l-perf-record", "source": "r.json", "totals_source": "totals.md", "board": "DE2-115",
                "device": "EP4CE115F29C7", "recorded": "r", "le_total": "114,480", "m9k_total": "432"}
        got = stats.fit(self.root, spec)
        self.assertEqual((got["le"], got["setup_slack_ns"], got["revision"]), ("67,613", "0.884", "40db2d6"))

    def test_snapshot_round_trips_through_svg_metadata(self):
        snap = stats.snapshot(self.root, self.cfg, entries=self.entries())
        hw = stats.hardware(diagram(), "sys")
        svg = stats.render(dict(self.cfg, accent="#000000"), snap, hw, [], "d.json")
        self.assertEqual(stats.read_snapshot(svg), snap)
        self.assertIn("no recorded fit", svg)
        with self.assertRaisesRegex(ValueError, "metadata"):
            stats.read_snapshot("<svg/>")


class RepositoryTest(unittest.TestCase):
    """The freshness check over the committed panels (runs in the ci-gate pool)."""

    def run_check(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = showcase.main(["check", *argv])
        return code, out.getvalue()

    def test_committed_panels_are_fresh(self):
        code, out = self.run_check()
        self.assertEqual(code, 0, out)

    def test_selection_anchors_match_inputs(self):
        found = [p for rel, cfg in showcase.configs(showcase.ROOT) for p in showcase.inputs(rel, cfg)]
        self.assertEqual(sorted(set(found)), sorted(set(SELECTION_ANCHORS)))

    def test_stale_svg_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in set(SELECTION_ANCHORS):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(showcase.ROOT / rel, root / rel)
            self.assertEqual(self.run_check("--root", tmp, "--project", "nand2tetris")[0], 0)
            svg = root / "wiki/showcase/tetris/system-hierarchy.svg"
            svg.write_text(svg.read_text().replace("u_cpu", "u_cpx", 1))
            code, out = self.run_check("--root", tmp, "--project", "nand2tetris")
            self.assertEqual(code, 1)
            self.assertIn("system-hierarchy.svg is stale", out)


if __name__ == "__main__":
    unittest.main()
