"""Schema, budget and history cases for the retained-evidence tool."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/evidence"))
import evidence  # noqa: E402

VALID = {
    "schema": "n2a-evidence/1",
    "project": "n2l",
    "issue": 316,
    "pr": 330,
    "title": "n2l perf: translation cause counters",
    "date": "2026-10-07",
    "commits": {"head": "abc1234", "base": "ddbd94c", "squash": None},
    "checks": [{"name": "level0", "command": "python3 tools/build/regress.py run --level level0",
                "seed": 1, "result": "PASS", "duration_s": 61.5, "tools": {"verilator": "5.032"}}],
    "metrics": {"perf": {"fast": {"base_ipc": 0.43, "head_ipc": 0.44}},
                "quartus": {"de2_115": {"slack_ns": {"slow_85c": 1.25}, "le": 70000, "regs": 30000,
                                        "m9k": 300, "new_warnings": 0}},
                "board": {"boot_s": 90.0}},
    "links": {"verdict": "https://github.com/x/y/pull/330#issuecomment-1", "comments": [],
              "perf_history": None, "related": [304]},
    "limitations": ["simulation only"],
}


def write(directory: Path, doc, extra: dict | None = None) -> Path:
    directory.mkdir(parents=True)
    (directory / "evidence.json").write_text(json.dumps(doc))
    for name, size in (extra or {}).items():
        (directory / name).write_bytes(b"x" * size)
    return directory


class SchemaTests(unittest.TestCase):
    def test_valid_document(self):
        self.assertEqual(evidence.validate(VALID), [])

    def test_minimal_document(self):
        doc = copy.deepcopy(VALID)
        doc.update(issue=None, checks=[], metrics={}, links={}, limitations=[])
        self.assertEqual(evidence.validate(doc), [])

    def assertRejects(self, mutate, fragment):
        doc = copy.deepcopy(VALID)
        mutate(doc)
        errors = evidence.validate(doc)
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_rejections(self):
        cases = [
            (lambda d: d.update(schema="n2a-evidence/2"), "$.schema"),
            (lambda d: d.update(project="doom"), "$.project"),
            (lambda d: d.pop("limitations"), "$.limitations: missing"),
            (lambda d: d.update(extra=1), "$.extra: unknown key"),
            (lambda d: d.update(pr=0), "$.pr"),
            (lambda d: d.update(date="7 Oct 2026"), "$.date"),
            (lambda d: d["commits"].update(head="HEAD"), "$.commits.head"),
            (lambda d: d["checks"][0].update(result="ok"), "$.checks[0].result"),
            (lambda d: d["checks"][0].pop("command"), "$.checks[0].command: missing"),
            (lambda d: d["checks"][0].update(duration_s=-1), "$.checks[0].duration_s"),
            (lambda d: d["metrics"]["perf"].update(long={"head_ipc": 1}), "$.metrics.perf.long"),
            (lambda d: d["metrics"]["perf"]["fast"].update(head_ipc="0.4"), "head_ipc"),
            (lambda d: d["metrics"]["quartus"]["de2_115"].update(le=1.5), ".le"),
            (lambda d: d["metrics"]["quartus"]["de2_115"].update(slack_ns={"slow": "x"}), "slack_ns"),
            (lambda d: d["metrics"]["board"].update(fps=1), "$.metrics.board.fps"),
            (lambda d: d["links"].update(perf_history="workdir/x.json"), "perf_history"),
            (lambda d: d["links"].update(related=["304"]), "$.links.related"),
            (lambda d: d["links"].update(perf_history="wiki/perf-history/n2l/records/r.json"),
             "$.metrics.perf: must be omitted"),
            (lambda d: (d["links"].update(perf_history="wiki/perf-history/n2l/records/r.json"),
                        d["metrics"].pop("perf")), "$.metrics.quartus: must be omitted"),
        ]
        for mutate, fragment in cases:
            with self.subTest(fragment=fragment):
                self.assertRejects(mutate, fragment)

    def test_non_object(self):
        self.assertEqual(evidence.validate([]), ["$: must be an object"])


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_within_budget_passes(self):
        directory = write(self.root / "pr-330", VALID, {"notes.md": 30 * 1024})
        lines, failures = evidence.check([directory])
        self.assertEqual(failures, [])
        self.assertTrue(lines[0].startswith("PASS pr-330"))

    def test_over_budget_fails(self):
        directory = write(self.root / "pr-330", VALID, {"run.log": 60 * 1024})
        lines, failures = evidence.check([directory])
        self.assertTrue(lines[0].startswith("FAIL pr-330"))
        self.assertEqual(len(failures), 1)
        self.assertIn("pr 330", failures[0])

    def test_budget_sums_directories_of_one_pr(self):
        a = write(self.root / "330-a", VALID, {"a.json": 30 * 1024})
        b = write(self.root / "330-b", VALID, {"b.json": 30 * 1024})
        _lines, failures = evidence.check([a, b])
        self.assertEqual(len(failures), 1)
        self.assertIn("330-a, 330-b", failures[0])

    def test_more_than_one_file_beside_evidence_fails(self):
        directory = write(self.root / "pr-330", VALID, {"summary.md": 100, "run.log": 100})
        lines, failures = evidence.check([directory])
        self.assertTrue(lines[0].startswith("FAIL pr-330"))
        self.assertEqual(failures, ["pr-330: 2 files beside evidence.json (at most 1): run.log, summary.md"])

    def test_naming_one_directory_checks_its_whole_group(self):
        issue = copy.deepcopy(VALID)
        write(self.root / "issue316", issue, {"a.json": 30 * 1024})
        named = write(self.root / "pr-330", VALID, {"b.json": 30 * 1024})
        other = copy.deepcopy(VALID)
        other.update(pr=331)
        write(self.root / "pr-331", other, {"c.json": 40 * 1024})
        argv = ["check", str(named)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(evidence.main(argv), 1)
        self.assertIn("FAIL issue316", out.getvalue())
        self.assertNotIn("pr-331", out.getvalue())
        self.assertEqual([p.name for p in evidence.with_groups([named])], ["pr-330", "issue316"])

    def test_missing_and_invalid_evidence_fail(self):
        bare = self.root / "bare"
        bare.mkdir()
        bad = write(self.root / "bad", {"schema": "n2a-evidence/1"})
        _lines, failures = evidence.check([bare, bad])
        self.assertIn("bare: evidence.json: missing", failures)
        self.assertTrue(any(f.startswith("bad: $.project") for f in failures))

    def test_root_lists_child_directories(self):
        write(self.root / "b", VALID)
        write(self.root / "a", VALID)
        (self.root / "file.txt").write_text("not a directory")
        self.assertEqual([p.name for p in evidence.evidence_dirs([], self.root)], ["a", "b"])

    def test_cli_exit_status(self):
        argv = ["check", "--root", str(self.root)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            write(self.root / "ok", VALID)
            self.assertEqual(evidence.main(argv), 0)
            write(self.root / "big", VALID, {"big.log": 400 * 1024})
            self.assertEqual(evidence.main(argv), 1)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rows_are_ordered_and_read_linked_records(self):
        record = {"tiers": [{"tier": "fast", "head": {"metrics": {"weighted": {"ipc": 0.5}}},
                             "base": {"metrics": {"weighted": {"ipc": 0.4}}}}],
                  "quartus": {"board": "de2_115", "le": 57293, "slack_ns": {"slow_1200mv_85c": 4.652}},
                  "board": {"donut_fps": 2.24, "donut_ipc_milli": 466, "boot_s": None}}
        (self.root / "wiki/perf-history/n2l/records").mkdir(parents=True)
        (self.root / "wiki/perf-history/n2l/records/r.json").write_text(json.dumps(record))
        newer = copy.deepcopy(VALID)
        newer["links"]["perf_history"] = "wiki/perf-history/n2l/records/r.json"
        newer["metrics"] = {}
        older = copy.deepcopy(VALID)
        older.update(date="2026-10-01", pr=300)
        other = copy.deepcopy(VALID)
        other.update(project="n2d")
        dirs = [write(self.root / "e/new", newer), write(self.root / "e/old", older),
                write(self.root / "e/n2d", other)]
        rows = evidence.history_rows(dirs, ["perf.fast.base_ipc", "perf.fast.head_ipc"],
                                     project="n2l", root=self.root)
        self.assertEqual([r["pr"] for r in rows], [300, 330])
        self.assertEqual((rows[1]["perf.fast.base_ipc"], rows[1]["perf.fast.head_ipc"]), (0.4, 0.5))
        self.assertEqual(rows[0]["perf.fast.head_ipc"], 0.44)
        rows = evidence.history_rows(dirs[:1], ["quartus.de2_115.le", "quartus.de2_115.slack_ns.slow_1200mv_85c",
                                                "board.donut_fps", "board.donut_ipc"], root=self.root)
        self.assertEqual([rows[0][c] for c in ("quartus.de2_115.le", "quartus.de2_115.slack_ns.slow_1200mv_85c",
                                                "board.donut_fps", "board.donut_ipc")], [57293, 4.652, 2.24, 0.466])

    def test_invalid_documents_are_skipped_and_markdown_renders(self):
        dirs = [write(self.root / "ok", VALID), write(self.root / "bad", {"schema": "x"})]
        columns = ["quartus.de2_115.le", "board.donut_fps"]
        rows = evidence.history_rows(dirs, columns, root=self.root)
        out = io.StringIO()
        evidence.render(rows, columns, "markdown", out)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[2].endswith("| 70000 | - |"))


if __name__ == "__main__":
    unittest.main()
