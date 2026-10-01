"""Isolated SQLite lifecycle, comparability and retention checks; no real DB."""
from datetime import datetime, timedelta, timezone
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from concurrent.futures import ThreadPoolExecutor

from tools.build.run_history import (History, RecordingError, default_path,
                                     duration, record_action, recover_receipt, database_path,
                                     call_step, child_environment)

NOW = datetime(2026, 9, 21, tzinfo=timezone.utc)


class HistoryTests(unittest.TestCase):
    def qualify(self, rid, **changes):
        values = dict(profile='reviewed-host', elapsed=3, evidence_sha256='a'*64,
                      audit={key: 'reviewed fixture evidence' for key in
                             ('review', 'source', 'inputs', 'tools', 'resources', 'clean_build')}, now=NOW)
        values.update(changes)
        self.store.annotate_qualification(rid, **values)

    def test_qualification_preserves_raw_facts_and_is_idempotent(self):
        rid = self.record(cache='unknown', profile='unknown')
        before = tuple(self.store.db.execute('SELECT * FROM runs WHERE id=?', (rid,)).fetchone())
        self.qualify(rid); self.qualify(rid)
        self.assertEqual(before, tuple(self.store.db.execute('SELECT * FROM runs WHERE id=?', (rid,)).fetchone()))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM qualifications').fetchone()[0], 1)
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            self.qualify(rid, elapsed=4)

    def test_qualification_rejects_unfinished_and_incomplete_audits(self):
        rid = self.store.start('test:a', 'unknown', 'a', now=NOW)
        with self.assertRaises(ValueError): self.qualify(rid)
        self.store.finish(rid, 'SKIPPED', 0, 77, now=NOW)
        with self.assertRaises(ValueError): self.qualify(rid)
        rid = self.record()
        for changes in ({'profile': 'unknown'}, {'elapsed': float('nan')}, {'elapsed': True},
                        {'evidence_sha256': 'bad'}, {'audit': {}},
                        {'audit': dict(review='a', source='b', inputs='c', tools='d', resources='e', clean_build=' ')}):
            with self.subTest(changes=changes), self.assertRaises(ValueError): self.qualify(rid, **changes)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM qualifications').fetchone()[0], 0)

    def test_prune_retains_separate_raw_and_qualified_daily_cost(self):
        rid = self.record(elapsed=2, days=91, profile='unknown', cache='unknown')
        self.qualify(rid, elapsed=3)
        self.assertEqual(self.store.prune(now=NOW), 1)
        self.assertEqual(self.store.prune(now=NOW), 0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM qualifications').fetchone()[0], 0)
        self.assertEqual(tuple(self.store.db.execute('SELECT profile,total,count FROM daily').fetchone()), ('unknown', 2, 1))
        self.assertEqual(tuple(self.store.db.execute('SELECT profile,total,count FROM qualified_daily').fetchone()), ('reviewed-host', 3, 1))

    def test_schema_one_is_readable_and_migrates_only_on_write_open(self):
        self.store.db.execute('DROP TABLE qualifications')
        self.store.db.execute('DROP TABLE qualified_daily')
        self.store.db.execute('PRAGMA user_version=1')
        self.store.db.commit()
        with History(self.path, readonly=True) as old:
            self.assertEqual(old.db.execute('PRAGMA user_version').fetchone()[0], 1)
        with History(self.path) as upgraded:
            self.assertEqual(upgraded.db.execute('PRAGMA user_version').fetchone()[0], 2)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM qualifications').fetchone()[0], 0)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "sql-db" / "runs.sqlite3"
        self.store = History(self.path)
        self.addCleanup(self.store.close)

    def record(self, elapsed=2, *, days=0, cache="clean", profile="host", revision="a", result="PASS"):
        when = NOW - timedelta(days=days)
        rid = self.store.start("test:a", profile, revision, cache=cache, now=when)
        self.store.finish(rid, result, elapsed, 0 if result == "PASS" else 1, now=when)
        return rid

    def test_steps_and_idempotent_recovery(self):
        rid = self.store.start("test:a", "host", "a", now=NOW)
        ordinal = self.store.start_step(rid, "compile", now=NOW)
        with self.assertRaisesRegex(ValueError, "previous step"):
            self.store.start_step(rid, "test", now=NOW)
        with self.assertRaisesRegex(ValueError, "active steps"):
            self.store.finish(rid, "PASS", 1, 0, now=NOW)
        self.store.finish_step(rid, ordinal, "PASS", 1, 0, now=NOW)
        self.store.finish_step(rid, ordinal, "PASS", 1, 0, now=NOW)
        self.store.finish(rid, "PASS", 2, 0, now=NOW)
        self.store.finish(rid, "PASS", 2, 0, now=NOW)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.store.finish(rid, "FAIL", 2, 1, now=NOW)
        with self.assertRaisesRegex(ValueError, "active recorded"):
            self.store.start_step(rid, "test", now=NOW)

    def test_only_completed_history_and_comparable_groups(self):
        self.store.start("test:a", "host", "a", now=NOW)
        self.assertIsNone(self.store.completed("test:a", now=NOW)["latest"])
        self.record(2)
        self.record(8)
        self.record(99, cache="cached")
        self.record(9, revision="b")
        self.record(1, result="FAIL")
        self.record(4, cache="unknown")
        self.record(5, cache="unknown")
        groups = self.store.completed("test:a", now=NOW)["groups"]
        self.assertEqual(len(groups), 6)
        comparable = next(g for g in groups if g["count"] == 2)
        self.assertEqual((comparable["median"], comparable["minimum"], comparable["maximum"]), (5, 2, 8))

    def test_retention_preserves_daily_summaries_once_and_running_records(self):
        for seconds in (2, 8):
            self.record(seconds, days=91)
        self.record(4, days=90)
        rid = self.store.start("test:a", "host", "a", now=NOW-timedelta(days=100))
        self.store.start_step(rid, "test", now=NOW-timedelta(days=100))
        self.assertEqual(self.store.prune(now=NOW), 2)
        self.assertEqual(self.store.prune(now=NOW), 0)
        daily = self.store.db.execute("SELECT * FROM daily").fetchone()
        self.assertEqual((daily["count"], daily["total"], daily["minimum"], daily["maximum"]), (2, 10, 2, 8))
        self.assertEqual(len(self.store.completed("test:a", now=NOW)["history"]), 1)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM steps").fetchone()[0], 1)

    def test_pruning_cascades_finished_steps(self):
        when = NOW-timedelta(days=91)
        rid = self.store.start("test:a", "host", "a", now=when)
        ordinal = self.store.start_step(rid, "test", now=when)
        self.store.finish_step(rid, ordinal, "FAIL", 2, 1, now=when)
        self.store.finish(rid, "FAIL", 2, 1, now=when)
        self.store.prune(now=NOW)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM steps").fetchone()[0], 0)

    def test_readonly_never_creates_database(self):
        with self.assertRaises(sqlite3.OperationalError):
            History(self.path.parent / "missing.sqlite3", readonly=True)
        self.assertFalse((self.path.parent / "missing.sqlite3").exists())
        self.record()
        with History(self.path, readonly=True) as reader:
            self.assertIsNotNone(reader.completed("test:a", now=NOW)["latest"])
            with self.assertRaises(sqlite3.OperationalError):
                reader.start("x", "x", "x")

    def test_invalid_values(self):
        for value in (-1, True, float("nan"), float("inf"), "3"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                duration(value)
        for value in ("", None):
            with self.assertRaises(ValueError):
                self.store.start(value, "host", "a")
        with self.assertRaises(ValueError):
            self.store.start("x", "host", "a", cache="warmish")
        with self.assertRaises(ValueError):
            self.store.start("x", "host", "a", metadata={"n": float("nan")})

    def test_symlink_and_unknown_schema_refused(self):
        alias = self.path.parent / "alias"
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError):
            History(alias)
        self.store.db.execute("PRAGMA user_version=42")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            History(self.path)

    def test_concurrent_writers(self):
        def write(index):
            with History(self.path) as store:
                rid = store.start("parallel", "host", "a", now=NOW)
                store.finish(rid, "PASS", index, 0, now=NOW)
                return rid
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(pool.map(write, range(12)))
        self.assertEqual(len(set(ids)), 12)
        self.assertEqual(len(self.store.completed("parallel", now=NOW)["history"]), 12)

    def test_concurrent_first_open_publishes_schema_atomically(self):
        for iteration in range(10):
            fresh = self.path.parent / f"fresh-{iteration}.sqlite3"
            def create(_):
                with History(fresh) as store:
                    return store.start("first", "host", "a", now=NOW)
            with ThreadPoolExecutor(max_workers=8) as pool:
                ids = list(pool.map(create, range(8)))
            self.assertEqual(len(set(ids)), 8)

    def test_database_selection_shared_precedence(self):
        with mock.patch.dict("os.environ", {"N2A_RUN_DB": str(self.path)}):
            self.assertEqual(database_path(Path(self.temp.name)), self.path)
            explicit = self.path.parent / "explicit.sqlite3"
            self.assertEqual(database_path(Path(self.temp.name), explicit), explicit)
        with mock.patch.dict("os.environ", {}, clear=True), mock.patch(
                "tools.build.run_history.default_path", return_value=self.path):
            self.assertEqual(database_path(Path(self.temp.name)), self.path)

    def test_unrelated_database_is_not_adopted(self):
        other = self.path.parent / "other.sqlite3"
        with sqlite3.connect(other) as db:
            db.execute("CREATE TABLE important (value TEXT)")
        with self.assertRaisesRegex(ValueError, "not a nand2anything"):
            History(other)
        with sqlite3.connect(other) as db:
            self.assertEqual(db.execute("PRAGMA application_id").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [("important",)])

    def test_default_is_shared_outside_main_workdir(self):
        root = Path(__file__).resolve().parents[3]
        path = default_path(root)
        self.assertEqual(path.parent.name, "sql-db")
        self.assertNotIn("workdir", path.parts)
        self.assertNotIn("worktrees", path.parts)

    def run_action(self, callback):
        with mock.patch.dict("os.environ", {"N2A_RUN_DB": str(self.path)}), mock.patch(
                "tools.build.run_history.revision", return_value="a"):
            return record_action(Path(self.temp.name), "test:a", {"tool": "fake"}, callback)

    def test_action_is_blocked_when_recording_unavailable(self):
        callback = mock.Mock(return_value=0)
        with mock.patch.object(History, "start", side_effect=sqlite3.OperationalError("full")):
            with self.assertRaisesRegex(RecordingError, "run not started"):
                self.run_action(callback)
        callback.assert_not_called()

    def test_action_blocked_if_fallback_receipt_unavailable(self):
        callback = mock.Mock(return_value=0)
        with mock.patch("tools.build.run_history._receipt", side_effect=OSError("full")):
            with self.assertRaisesRegex(RecordingError, "run not started"):
                self.run_action(callback)
        callback.assert_not_called()

    def test_failed_database_finish_recovers_result_without_rerun(self):
        callback = mock.Mock(return_value=3)
        with mock.patch.object(History, "finish", side_effect=sqlite3.OperationalError("full")):
            with self.assertRaisesRegex(RecordingError, "tool result FAIL rc=3"):
                self.run_action(callback)
        receipt = next(Path(self.temp.name).glob("workdir/run-history/*.json"))
        rid = recover_receipt(receipt, self.path)
        self.assertEqual(recover_receipt(receipt, self.path), rid)
        self.assertEqual(self.store.db.execute("SELECT result,returncode FROM runs WHERE id=?", (rid,)).fetchone()[:], ("FAIL", 3))
        callback.assert_called_once_with()

    def test_actual_action_results_and_exceptions_are_preserved(self):
        self.assertEqual(self.run_action(lambda: 124), 124)
        def cancelled():
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_action(cancelled)
        def failed():
            raise ValueError("original failure")
        with self.assertRaisesRegex(ValueError, "original failure"):
            self.run_action(failed)
        results = [row[0] for row in self.store.db.execute("SELECT result FROM runs")]
        self.assertEqual(results, ["TIMEOUT", "CANCELLED", "FAIL"])

    def test_named_stage_durations_and_child_context(self):
        captured = []
        def action():
            captured.append(child_environment())
            self.assertEqual(call_step("compile", lambda: 0), 0)
            return call_step("test", lambda: 7)
        self.assertEqual(self.run_action(action), 7)
        rows = self.store.db.execute("SELECT name,result,returncode,duration FROM steps ORDER BY ordinal").fetchall()
        self.assertEqual([tuple(r)[:3] for r in rows], [("compile", "PASS", 0), ("test", "FAIL", 7)])
        self.assertTrue(all(r[3] >= 0 for r in rows))
        self.assertIn("N2A_RUN_CONTEXT", captured[0])
        self.assertEqual(child_environment(), {})

    def test_step_recording_failure_blocks_next_stage_and_is_recoverable(self):
        next_stage = mock.Mock(return_value=0)
        def action():
            call_step("compile", lambda: 0)
            return call_step("test", next_stage)
        with mock.patch.object(History, "finish_step", side_effect=sqlite3.OperationalError("full")):
            with self.assertRaises(RecordingError):
                self.run_action(action)
        next_stage.assert_not_called()
        receipts = list(Path(self.temp.name).glob("workdir/run-history/*.json"))
        root_receipt = next(p for p in receipts if ".step-" not in p.name)
        recover_receipt(root_receipt, self.path)
        row = self.store.db.execute("SELECT name,result FROM steps").fetchone()
        self.assertEqual(tuple(row), ("compile", "PASS"))
        overall = self.store.db.execute("SELECT result,returncode FROM runs").fetchone()
        self.assertEqual(tuple(overall), ("INCOMPLETE", 75))

    def test_parent_timeout_finishes_killed_child_stage_without_inventing_duration(self):
        def action():
            import json
            context = json.loads(child_environment()["N2A_RUN_CONTEXT"])
            with History(Path(context["database"])) as child:
                child.start_step(context["run_id"], "compile")
            return 124  # Fake adapter has confirmed the child is terminated.
        self.assertEqual(self.run_action(action), 124)
        stage = self.store.db.execute("SELECT result,duration FROM steps").fetchone()
        self.assertEqual(tuple(stage), ("TIMEOUT", None))
        receipt = next(p for p in Path(self.temp.name).glob("workdir/run-history/*.json") if ".step-" not in p.name)
        recover_receipt(receipt, self.path)
        overall = self.store.db.execute("SELECT result,returncode FROM runs").fetchone()
        self.assertEqual(tuple(overall), ("TIMEOUT", 124))

    def test_timeout_step_database_failure_recovers_parent_and_step(self):
        def action():
            import json
            context = json.loads(child_environment()["N2A_RUN_CONTEXT"])
            with History(Path(context["database"])) as child:
                child.start_step(context["run_id"], "compile")
            return 124
        with mock.patch.object(History, "finish_step", side_effect=sqlite3.OperationalError("full")):
            with self.assertRaises(RecordingError):
                self.run_action(action)
        receipt = next(p for p in Path(self.temp.name).glob("workdir/run-history/*.json") if ".step-" not in p.name)
        # Also exercise recovery when failure prevented even the step receipt.
        for step_receipt in receipt.parent.glob(receipt.stem + ".step-*.json"):
            step_receipt.unlink()
        recover_receipt(receipt, self.path)
        recover_receipt(receipt, self.path)
        self.assertEqual(tuple(self.store.db.execute("SELECT result,returncode FROM runs").fetchone()),
                         ("TIMEOUT", 124))
        self.assertEqual(tuple(self.store.db.execute("SELECT result,duration,returncode FROM steps").fetchone()),
                         ("TIMEOUT", None, None))


if __name__ == "__main__":
    unittest.main()
