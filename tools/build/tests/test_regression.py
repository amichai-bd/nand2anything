"""Regression policy checked with bounded fake adapters, never HDL or devices."""
from dataclasses import replace
import threading
import time
import unittest

from tools.build.regression import Entry, Outcome, LEVELS, cost, recipe_digest, membership_digest, run, select, validate


def entry(name, **changes):
    job = replace(Entry(name, "infra", "level0", ("fake", name), 1,
                         measurement={"run_id": "fake-receipt", "cache": "clean",
                                      "elapsed": 0.01, "profile": "fake", "entry": name,
                                      "result": "FAIL" if changes.get('level') == 'levelfail' else "PASS"}), **changes)
    if 'measurement' not in changes:
        job = replace(job, measurement=job.measurement | {'recipe_sha256': recipe_digest(job)})
    return job


class RegressionTests(unittest.TestCase):
    def test_group_membership_binds_recipes_level_and_selected_set(self):
        a, b = entry('a'), entry('b')
        digest = membership_digest([a, b])
        self.assertEqual(digest, membership_digest([b, a]))
        self.assertEqual(digest, membership_digest([replace(a, owner='other'), b]))
        for members in ([a], [a, replace(b, level='level1')],
                        [a, replace(b, argv=('different',))],
                        [a, replace(b, workers=3)]):
            self.assertNotEqual(digest, membership_digest(members))
        report = run([a, b], lambda *_: Outcome('PASS', 0.001))
        self.assertEqual(report['groups'][0]['members'], ['a', 'b'])
        self.assertEqual(report['groups'][0]['membership_sha256'], digest)

    def test_measurement_rejects_recipe_drift_without_reclassifying(self):
        original = entry('a')
        for changes in ({'argv': ('fake', 'different')}, {'timeout': 2}, {'workers': 3},
                        {'heavy': True}, {'dependencies': ('other',)}, {'inputs': ('input.bin',)},
                        {'artifacts': ('output.bin',)}, {'stage': 'compile'},
                        {'configuration_sha256': 'a' * 64},
                        {'tools': {'CC': 'clang'}}, {'area': 'common'}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'measurement'):
                validate([replace(original, **changes)], allow_missing_dependencies=True)
        changed = replace(original, level='level1', owner='new owner', optimization_issue='#2')
        self.assertEqual(recipe_digest(original), recipe_digest(changed))
        validate([changed])
        negative = entry('registry:negative', expected_fatal={
            'file': 'fixture.sv', 'hierarchy': 'fixture.dut', 'message': 'expected'})
        with self.assertRaisesRegex(ValueError, 'measurement'):
            validate([replace(negative, expected_fatal=negative.expected_fatal | {'message': 'other'})])

    def test_configuration_fingerprint_is_not_arbitrary_metadata(self):
        for value in ('', 'a' * 63, 'A' * 64, True, [], 7):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'fingerprint'):
                validate([entry('a', level=None, configuration_sha256=value)])

    def test_exclusive_selection_and_no_implicit_nesting(self):
        entries = [entry("a"), entry("b", level="level1"), entry("c", area="common")]
        self.assertEqual([e.id for e in select(entries, {"infra"}, {"level1"})], ["b"])
        self.assertEqual([e.id for e in select(entries, {"infra"}, set(LEVELS))], ["a", "b"])
        with self.assertRaises(ValueError):
            validate(entries + [entries[0]])

    def test_no_classification_without_measurement(self):
        for evidence in (None, {}, {"run_id": "x", "cache": "cached", "elapsed": 1, "profile": "host"}):
            with self.subTest(evidence=evidence), self.assertRaises(ValueError):
                validate([entry("a", measurement=evidence)])
        validate([entry("a", level=None, measurement=None)])
        with self.assertRaisesRegex(ValueError, "classification incomplete"):
            select([entry("a", level=None)], {"infra"}, set(LEVELS))

    def test_debt_precedence_and_required_links(self):
        validate([entry("a", level="levelfail", failure_issue="#1", optimization_issue="#2", owner="crew")])
        for changes in ({"level": "levelfail"}, {"level": "levellong", "owner": "crew"},
                        {"level": "levellong", "failure_issue": "#1", "optimization_issue": "#2", "owner": "crew"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate([entry("a", **changes)])

    def test_measurement_requires_same_entry_and_completed_matching_result(self):
        good = entry('a').measurement
        for change in ({'entry': 'b'}, {'entry': None}, {'run_id': True},
                       {'run_id': ' '}, {'profile': []}, {'profile': 1},
                       {'profile': ' '}, {'profile': 'unknown'},
                       *({'result': result} for result in
                         ('FAIL', 'SKIPPED', 'TIMEOUT', 'CANCELLED', 'INTERRUPTED',
                          'INCOMPLETE', 'RECORDING_ERROR', None))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate([entry('a', measurement=good | change)])
        with self.assertRaises(ValueError):
            validate([entry('a', level='levelfail', failure_issue='#1', owner='crew',
                            measurement=good)])
        # A clean expected-negative oracle is PASS, not a quarantine candidate.
        validate([entry('a', measurement=good)])
        with self.assertRaises(ValueError):
            validate([entry('a', level='levellong', optimization_issue='#2', owner='crew',
                            measurement=good | {'result': 'TIMEOUT'})])

    def test_physical_entries_never_automated(self):
        physical = entry("board", physical=True, level=None, measurement=None)
        self.assertEqual(select([physical], {"infra"}, set(LEVELS)), [])
        with self.assertRaises(ValueError):
            run([physical], lambda *_: self.fail("must not execute"))
        with self.assertRaises(ValueError):
            validate([physical, entry("needs-board", dependencies=("board",))])

    def test_independent_work_continues_after_failure(self):
        jobs = [entry("bad"), entry("dependent", dependencies=("bad",)), entry("good")]
        called = []
        def execute(job, _):
            called.append(job.id)
            return Outcome("FAIL" if job.id == "bad" else "PASS", 0.01)
        result = run(jobs, execute)
        self.assertEqual(result["returncode"], 1)
        self.assertEqual(result["outcomes"]["dependent"].result, "SKIPPED")
        self.assertEqual(set(called), {"bad", "good"})
        self.assertEqual(jobs[0].level, "level0")  # No automatic quarantine.

    def test_missing_dependency_is_explicit_incomplete_not_implicit_run(self):
        result = run([entry("x", dependencies=("not-selected",))], lambda *_: self.fail("must not execute"))
        self.assertEqual(result["returncode"], 1)
        self.assertIn("not-selected", result["outcomes"]["x"].detail)

    def test_fixed_resource_limits(self):
        lock = threading.Lock()
        active = workers = heavy = 0
        peak = [0, 0, 0]
        def execute(job, _):
            nonlocal active, workers, heavy
            with lock:
                active += 1
                workers += job.workers
                heavy += int(job.heavy)
                peak[:] = [max(peak[0], active), max(peak[1], workers), max(peak[2], heavy)]
            time.sleep(0.01)
            with lock:
                active -= 1
                workers -= job.workers
                heavy -= int(job.heavy)
            return Outcome("PASS", 0.01)
        jobs = [entry(str(i), workers=3 if i % 2 else 2, heavy=i % 3 == 0) for i in range(20)]
        self.assertEqual(run(jobs, execute)["returncode"], 0)
        self.assertLessEqual(peak[0], 4)
        self.assertLessEqual(peak[1], 8)
        self.assertEqual(peak[2], 1)
        self.assertGreater(peak[0], 1)

    def test_adapter_bound_serializes_and_is_bound_into_digests(self):
        lock = threading.Lock()
        active, peak = 0, 0
        def execute(job, _):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.01)
            with lock:
                active -= 1
            return Outcome("PASS", 0.01)
        jobs = [entry(str(i), workers=1) for i in range(8)]
        result = run(jobs, execute, adapters=1)
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(peak, 1)
        self.assertEqual(result["adapters"], 1)
        self.assertEqual(result["groups"][0]["membership_sha256"], membership_digest(jobs, 1))
        self.assertNotEqual(membership_digest(jobs, 1), membership_digest(jobs))
        self.assertEqual(run(jobs, lambda *_: Outcome("PASS", 0.01))["adapters"], 4)
        for bad in (0, 5, 2.0):
            with self.assertRaises(ValueError):
                run(jobs, lambda *_: self.fail("must not execute"), adapters=bad)

    def test_soft_budget_never_changes_correctness(self):
        values = iter([0, 1, 32, 33])
        result = run([entry("a")], lambda *_: Outcome("PASS", 31), clock=lambda: next(values))
        self.assertEqual(result["returncode"], 0)
        self.assertTrue(result["groups"][0]["over_budget"])
        self.assertEqual(result["groups"][0]["result"], "PASS")

    def test_cancelled_work_not_started(self):
        result = run([entry("a")], lambda *_: self.fail("must not execute"), cancelled=lambda: True)
        self.assertEqual(result["outcomes"]["a"].result, "CANCELLED")
        self.assertEqual(result["returncode"], 1)

    def test_recording_failure_blocks_new_admissions(self):
        calls = []
        def execute(job, _):
            calls.append(job.id)
            return Outcome("RECORDING_ERROR", 0.01, "repair database")
        result = run([entry("a", workers=8), entry("b", workers=8)], execute)
        self.assertEqual(calls, ["a"])
        self.assertEqual(result["outcomes"]["b"].result, "SKIPPED")
        self.assertEqual(result["returncode"], 1)

    def test_no_pass_for_empty_and_no_unbounded_timeout(self):
        self.assertTrue(run([], lambda *_: None)["empty"])
        self.assertEqual(run([], lambda *_: None)["returncode"], 1)
        for limit in (0, -1, float("inf"), float("nan"), True):
            with self.assertRaises(ValueError):
                validate([entry("a", timeout=limit)])

    def test_leftover_processes_block_new_admissions_even_on_claimed_pass(self):
        calls = []
        def execute(job, _):
            calls.append(job.id)
            return Outcome("PASS", 0.01, metrics={"leftover_owned": {123: 456}})
        result = run([entry("a", workers=8), entry("b", workers=8)], execute)
        self.assertEqual(calls, ["a"])
        self.assertEqual(result["outcomes"]["a"].result, "FAIL")
        self.assertEqual(result["outcomes"]["b"].result, "SKIPPED")
        self.assertEqual(result["returncode"], 1)

    def test_deadlock_and_missing_dependencies_rejected_in_catalog(self):
        for jobs in ([entry("a", dependencies=("b",)), entry("b", dependencies=("a",))],
                     [entry("a", dependencies=("missing",))]):
            with self.assertRaises(ValueError):
                validate(jobs)

    def test_long_cost_has_finite_bound_but_no_invented_measurement(self):
        summary = cost([entry("a"), entry("b", level=None, measurement=None)])
        self.assertEqual(summary["unknown_entries"], 1)
        self.assertEqual(summary["serial_timeout_bound"], 2)
        result = run([entry("a", level="levellong", owner="crew", optimization_issue="#2")],
                     lambda *_: Outcome("PASS", 0.01))
        self.assertIsNone(result["groups"][0]["budget_seconds"])


if __name__ == "__main__":
    unittest.main()
