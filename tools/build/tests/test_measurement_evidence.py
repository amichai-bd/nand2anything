"""Retained evidence cross-checks; synthetic records, no tools or real database."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace

from tools.build.measurement_evidence import read_candidate, verify
from tools.build.regression import Entry, recipe_digest
from tools.build.run_history import History


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.entry = Entry('python:fixture', 'infra', None, ('python3', 'fixture.py'), 10)
        identity = dict(entry=self.entry.id, revision='a'*40, clean_checkout=True,
                        recipe_sha256=recipe_digest(self.entry))
        identity['snapshot_sha256'] = hashlib.sha256(json.dumps(
            identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        stability = dict(before=identity['snapshot_sha256'], after=identity['snapshot_sha256'],
                         unchanged=True, clean_before=True, clean_after=True)
        initial = dict(execution_identity=identity)
        self.receipt = dict(run_id='run', entry='regression:'+self.entry.id, revision='a'*40,
                            profile='unknown', cache='unknown', started='start', finished='end',
                            duration=1.0, result='PASS', returncode=0,
                            metadata=initial | dict(post_run_identity_check=stability,
                                                    preparation_inclusive_seconds=1.1))
        self.row = {k: v for k, v in self.receipt.items() if k not in ('metadata', 'run_id')}
        self.row.update(id='run', metadata=json.dumps(initial))
        self.outcome = dict(result='PASS', elapsed=1.1, metrics=dict(
            identity_stability=stability, leftover_owned={}, monitor_error=None,
            cancelled=False, unexpected_descendants=False, result='PASS',
            returncode=0, elapsed=0.9, owned_recorded=1))

    def test_consistent_evidence_does_not_invent_clean_profile(self):
        result = verify(self.entry, self.receipt, self.row, self.outcome)
        self.assertEqual((result['elapsed'], result['cache'], result['profile']), (1.1, 'unknown', 'unknown'))
        self.assertIn('pending', result['qualification'])

    def test_independent_record_disagreement_rejected(self):
        for key, value in [('entry', 'other'), ('result', 'FAIL'), ('returncode', 1),
                           ('duration', 9), ('revision', 'b'*40), ('id', 'other')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(self.entry, self.receipt, self.row | {key: value}, self.outcome)
        for change in ({'elapsed': 2}, {'result': 'FAIL'}):
            with self.assertRaises(ValueError):
                verify(self.entry, self.receipt, self.row, self.outcome | change)

    def test_cleanup_and_stability_fail_closed(self):
        for key, value in [('leftover_owned', {'1': 2}), ('monitor_error', 'lost'),
                           ('cancelled', True), ('unexpected_descendants', True),
                           ('recording_failed', True), ('identity_stability', {})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(self.entry, self.receipt, self.row,
                       self.outcome | {'metrics': self.outcome['metrics'] | {key: value}})
        for key in ('unchanged', 'clean_before', 'clean_after'):
            receipt = copy.deepcopy(self.receipt)
            receipt['metadata']['post_run_identity_check'][key] = False
            with self.assertRaises(ValueError):
                verify(self.entry, receipt, self.row, self.outcome)

    def test_raw_worker_failure_and_missing_fields_cannot_claim_pass(self):
        for change in ({'result': 'FAIL', 'returncode': 7}, {'returncode': True},
                       {'result': 'TIMEOUT'}, {'returncode': 75}, {'owned_recorded': -1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(self.entry, self.receipt, self.row,
                       self.outcome | {'metrics': self.outcome['metrics'] | change})
        for key in ('result', 'returncode', 'monitor_error', 'owned_recorded', 'elapsed'):
            metrics = dict(self.outcome['metrics']); metrics.pop(key)
            with self.subTest(missing=key), self.assertRaises(ValueError):
                verify(self.entry, self.receipt, self.row, self.outcome | {'metrics': metrics})

    def test_expected_negative_requires_explicit_witness_and_raw_failure(self):
        self.entry = replace(self.entry, expected_fatal={
            'file': 'fixture.sv', 'hierarchy': 'fixture.dut', 'message': 'expected'})
        identity = self.receipt['metadata']['execution_identity']
        identity['recipe_sha256'] = recipe_digest(self.entry)
        identity.pop('snapshot_sha256')
        identity['snapshot_sha256'] = hashlib.sha256(json.dumps(
            identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        self.row['metadata'] = json.dumps({'execution_identity': identity})
        stability = self.receipt['metadata']['post_run_identity_check']
        stability.update(before=identity['snapshot_sha256'], after=identity['snapshot_sha256'])
        metrics = self.outcome['metrics'] | dict(result='FAIL', returncode=1, expected_fatal_matched=True)
        verify(self.entry, self.receipt, self.row, self.outcome | {'metrics': metrics})
        for change in ({'expected_fatal_matched': False}, {'result': 'PASS', 'returncode': 0},
                       {'returncode': 124}, {'returncode': 130}, {'returncode': 75}):
            with self.assertRaises(ValueError):
                verify(self.entry, self.receipt, self.row, self.outcome | {'metrics': metrics | change})

    def test_tampered_identity_and_incomplete_result_rejected(self):
        receipt = copy.deepcopy(self.receipt)
        receipt['metadata']['execution_identity']['recipe_sha256'] = 'b'*64
        row = self.row | {'metadata': json.dumps({'execution_identity': receipt['metadata']['execution_identity']})}
        with self.assertRaisesRegex(ValueError, 'digest'):
            verify(self.entry, receipt, row, self.outcome)
        for result in ('TIMEOUT', 'SKIPPED', 'CANCELLED', 'INCOMPLETE'):
            with self.assertRaises(ValueError):
                verify(self.entry, self.receipt | {'result': result}, self.row | {'result': result}, self.outcome)

    def test_file_reader_uses_exact_record_and_preserves_database(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root/'runs.sqlite3'
            with History(database) as store:
                rid = store.start(self.receipt['entry'], 'unknown', 'a'*40,
                                  metadata=json.loads(self.row['metadata']))
                store.finish(rid, 'PASS', 1.0, 0)
                row = dict(store.db.execute('SELECT * FROM runs WHERE id=?', (rid,)).fetchone())
            receipt = self.receipt | {k: v for k, v in row.items() if k not in ('id', 'metadata')}
            receipt['run_id'] = rid
            rp, sp = root/'receipt.json', root/'summary.json'
            rp.write_text(json.dumps(receipt)); sp.write_text(json.dumps({'outcomes': {self.entry.id: self.outcome}}))
            before = database.read_bytes()
            candidate = read_candidate(self.entry, database, rp, sp)
            self.assertEqual(candidate['run_id'], rid)
            self.assertEqual(candidate['receipt_sha256'], hashlib.sha256(rp.read_bytes()).hexdigest())
            self.assertEqual(before, database.read_bytes())
            linked = root/'linked.json'; linked.symlink_to(rp)
            with self.assertRaises(ValueError):
                read_candidate(self.entry, database, linked, sp)


if __name__ == '__main__':
    unittest.main()
