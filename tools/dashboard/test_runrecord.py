"""Recorder contracts: validation, dedupe, atomic writes, unittest wrapper, campaign."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import runrecord
from catalog import collect_catalog
from observations import validate


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


class Recorder(unittest.TestCase):
    def setUp(self):
        Path("workdir/dashboard").mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir="workdir/dashboard")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, {'N2A_RUN_DB': str(self.root / 'history.sqlite3')}))
        git(self.root, "init", "-q")
        git(self.root, "config", "user.name", "Fixture")
        git(self.root, "config", "user.email", "fixture@example.invalid")
        (self.root / "cfg").mkdir()
        (self.root / ".gitignore").write_text("workdir/\n")
        (self.root / "tools/suite").mkdir(parents=True)
        (self.root / "cfg/targets.json").write_text(json.dumps(dict(schema_version=2, targets={})))
        self.committed = dict(id="python:tools/suite/test_pass.py", run_id="published-1", revision="a" * 40,
                              observed_at="2026-09-20T00:00:00Z", recorded_at="2026-09-20T00:10:00Z", result="PASS",
                              cache="unknown", tool_profile="host unittest", evidence="retained", evidence_sha256="b" * 64,
                              command="python3 -m unittest", scope="historical", total_s=1.0, build_s=None,
                              execution_s=None, metrics={})
        (self.root / "cfg/dashboard-observations.json").write_text(json.dumps([self.committed]))
        (self.root / "tools/suite/test_pass.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n")
        (self.root / "tools/suite/test_fail.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): self.fail('no')\n")
        (self.root / "tools/suite/test_skip.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    @unittest.skip('x')\n    def test_a(self): pass\n    def test_b(self): pass\n")
        (self.root / "tools/suite/test_none.py").write_text("import unittest\n")
        (self.root / "tools/suite/test_slow.py").write_text(
            "import time, unittest\nclass T(unittest.TestCase):\n    def test_a(self): time.sleep(30)\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "fixture")
        self.revision = subprocess.check_output(["git", "-C", str(self.root), "rev-parse", "HEAD"], text=True).strip()

    def record(self, **changes):
        base = dict(self.committed, run_id="local-1", recorded_at="2026-09-21T00:00:00Z")
        base.pop("evidence_sha256"); base.pop("evidence")
        return dict(base, **changes)

    def test_write_record_validates_dedupes_and_is_atomic(self):
        path, evidence = runrecord.write_record(self.root, self.record(), dict(verdict="PASS"))
        self.assertEqual(path, self.root / "workdir/dashboard/runs/local-1.json")
        stored = json.loads(path.read_text())
        self.assertEqual(stored, validate(stored))
        self.assertEqual(stored["evidence"], "workdir/dashboard/runs/evidence/local-1/result.json")
        self.assertEqual(stored["evidence_sha256"], runrecord.sha256(evidence))
        rows = {r["id"]: r for r in collect_catalog(self.root)["rows"]}
        self.assertEqual([o["source"] for o in rows["python:tools/suite/test_pass.py"]["observations"]], ["committed", "local"])
        # Duplicate of a committed run, duplicate of a local run, private path, bad result: nothing new written.
        before = sorted(os.listdir(self.root / "workdir/dashboard/runs"))
        for bad in (self.record(run_id="published-1"), self.record(), self.record(run_id="local-2", command="/home/user/x"),
                    self.record(run_id="local-3", result="unknown"), self.record(run_id="local-4", total_s=None),
                    self.record(run_id="bad id!")):
            with self.subTest(run=bad["run_id"]), self.assertRaises(ValueError):
                runrecord.write_record(self.root, bad, dict())
        self.assertEqual(sorted(os.listdir(self.root / "workdir/dashboard/runs")), before)
        self.assertEqual(sorted(os.listdir(self.root / "workdir/dashboard/runs/evidence")), ["local-1"])
        # An explicit runs directory keeps records out of the dashboard's default location.
        other = self.root / "workdir/elsewhere/dashboard/runs"
        path, _ = runrecord.write_record(self.root, self.record(run_id="local-9"), dict(), runs_dir=other)
        self.assertEqual(path.parent, other)
        self.assertIn("workdir/elsewhere/dashboard/runs/evidence/local-9", json.loads(path.read_text())["evidence"])

    def test_public_command_hides_machine_paths(self):
        self.assertEqual(runrecord.public_command([str(self.root / "tools/x.py"), "/usr/bin/python3", "/home/someone/venv/bin/python", "a b"], self.root),
                         "tools/x.py /usr/bin/python3 python 'a b'")

    def test_unittest_wrapper_records_each_verdict_and_propagates_status(self):
        cases = [("test_pass.py", 0, "PASS", 2, 0), ("test_fail.py", 1, "FAIL", 1, 0),
                 ("test_skip.py", 0, "incomplete", 2, 1), ("test_none.py", 5, "incomplete", 0, 0)]
        for pattern, expected_rc, verdict, tests, skipped in cases:
            with self.subTest(pattern=pattern):
                rc, path = runrecord.record_unittest(self.root, "tools/suite", pattern, interpreter=sys.executable, cap_s=60)
                self.assertEqual(rc, expected_rc)
                record = json.loads(path.read_text())
                self.assertEqual(record, validate(record))
                self.assertEqual((record["id"], record["result"], record["revision"]), (f"python:tools/suite/{pattern}", verdict, self.revision))
                self.assertEqual((record["metrics"]["tests"], record["metrics"]["skipped"], record["metrics"]["return_code"]), (tests, skipped, expected_rc))
                if verdict == "incomplete":
                    self.assertIsNone(record["total_s"])
                    self.assertGreaterEqual(record["metrics"]["supervised_elapsed_s"], record["metrics"]["wall_s"])
                else:
                    self.assertGreaterEqual(record["metrics"]["supervised_elapsed_s"], record["total_s"])
                self.assertNotIn("/home/", record["command"])
                self.assertIn(f"-s tools/suite -p {pattern}", record["command"])
                self.assertNotIn("dirty worktree", record["tool_profile"])
                evidence = self.root / record["evidence"]
                self.assertEqual(runrecord.sha256(evidence), record["evidence_sha256"])
                self.assertTrue((evidence.parent / "stderr.log").is_file())
        # Timeout: the process group is killed, TIMEOUT recorded, status 124.
        rc, path = runrecord.record_unittest(self.root, "tools/suite", "test_slow.py", interpreter=sys.executable, cap_s=0.5)
        record = json.loads(path.read_text())
        self.assertEqual((rc, record["result"]), (124, "TIMEOUT"))
        self.assertLess(record["total_s"], 5)
        self.assertEqual(record["metrics"]["killed_by_signal"], 9)
        self.assertNotIn("return_code", record["metrics"])
        self.assertFalse(json.loads((self.root / record["evidence"]).read_text())["group_alive_after_wait"])
        # A dirty worktree is stated, never hidden.
        (self.root / "tools/suite/extra.txt").write_text("x")
        _, path = runrecord.record_unittest(self.root, "tools/suite", "test_pass.py", interpreter=sys.executable, cap_s=60)
        self.assertIn("dirty worktree", json.loads(path.read_text())["tool_profile"])
        # The dashboard collector sees every record as local, none as measurements when incomplete.
        rows = {r["id"]: r for r in collect_catalog(self.root)["rows"]}
        self.assertEqual([o["result"] for o in rows["python:tools/suite/test_skip.py"]["observations"]], ["incomplete"])
        self.assertIsNone(rows["python:tools/suite/test_skip.py"]["observations"][-1]["total_s"])

    def test_campaign_stops_at_first_non_pass(self):
        plan = [dict(start="tools/suite", pattern="test_pass.py", interpreter=sys.executable),
                dict(start="tools/suite", pattern="test_fail.py", interpreter=sys.executable),
                dict(start="tools/suite", pattern="test_none.py", interpreter=sys.executable)]
        rc = runrecord.campaign(self.root, plan, cap_each_s=60, cap_total_s=120)
        self.assertEqual(rc, 1)
        recorded = sorted(json.loads(p.read_text())["id"] for p in (self.root / "workdir/dashboard/runs").glob("*.json"))
        self.assertEqual(recorded, ["python:tools/suite/test_fail.py", "python:tools/suite/test_pass.py"])
        self.assertEqual(runrecord.campaign(self.root, plan[:1], cap_each_s=60, cap_total_s=120), 0)

    def test_build_action_mapping_and_skipped_statuses(self):
        artifact = self.root / "workdir/x/bin"; artifact.parent.mkdir(parents=True); artifact.write_text("bin")
        for status, verdict in ((0, "PASS"), (124, "TIMEOUT"), (1, "FAIL"), (7, "FAIL")):
            path = runrecord.record_build_action(self.root, "unit", "compile", "native", ["verilator", "--binary"], status, 2.5,
                                                 verilator="/opt/tools/verilator", artifacts=(("binary", artifact),))
            record = json.loads(path.read_text())
            self.assertEqual((record["id"], record["result"], record["total_s"]), ("registry:unit:compile", verdict, 2.5))
            self.assertIn("verilator verilator", record["tool_profile"])
            self.assertEqual(json.loads((self.root / record["evidence"]).read_text())["artifacts"]["binary"], runrecord.sha256(artifact))
        for status in (2, 127):
            self.assertIsNone(runrecord.record_build_action(self.root, "unit", "test", "native", ["x"], status, 0.1))
        self.assertEqual(len(list((self.root / "workdir/dashboard/runs").glob("*.json"))), 4)

    def test_cli_help_and_unittest_command(self):
        help_text = subprocess.run([sys.executable, "-B", "tools/dashboard/runrecord.py", "--help"], capture_output=True, text=True,
                                   cwd=Path(__file__).resolve().parents[2]).stdout
        self.assertIn("unittest", help_text); self.assertIn("campaign", help_text)
        done = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve().parents[2] / "tools/dashboard/runrecord.py"),
                               "--root", str(self.root), "unittest", "-s", "tools/suite", "-p", "test_pass.py", "--python", sys.executable],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('"exit": 0', done.stdout)


if __name__ == "__main__":
    unittest.main()
