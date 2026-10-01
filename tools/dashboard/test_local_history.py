"""Isolated local database projection; no machine history or tool execution."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import json
import unittest

from local_history import attach, attach_budgets, history_api
from observations import summaries


class LocalHistoryTests(unittest.TestCase):
    def test_budget_is_independent_of_correctness_and_bound_to_full_membership(self):
        def record(seconds, result='PASS', **changes):
            metadata = dict(schema_version=1, groups=[dict(area='linux', level='level0')],
                            membership_sha256='a'*64)
            metadata.update(changes)
            return dict(metadata=json.dumps(metadata), duration=seconds, result=result,
                        revision='r', finished='2026-09-22T00:00:00Z')
        def rows():
            return [dict(area='linux', level='level0', regression_membership_sha256='a'*64,
                         budget_status='pending')]
        for seconds, result, expected in [(31, 'PASS', 'OVER BUDGET'),
                                           (30, 'PASS', 'within budget'),
                                           (1, 'INCOMPLETE', 'budget not established')]:
            items = rows()
            attach_budgets(items, [record(seconds, result)])
            self.assertIn(expected, items[0]['budget_status'])
            self.assertTrue(items[0]['budget_status'].startswith(result))
        for bad in (record(1, membership_sha256='b'*64),
                    record(1, groups=[dict(area='linux', level='level0'), dict(area='doom', level='level0')]),
                    record(float('nan'))):
            items = rows()
            attach_budgets(items, [bad])
            self.assertEqual(items[0]['budget_status'], 'pending')
        items = rows()
        attach_budgets(items, [record(31), record(1)])
        self.assertIn('OVER BUDGET', items[0]['budget_status'])

    def test_qualified_projection_retains_raw_facts_without_duplicate_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runs.sqlite3'
            api = history_api()
            audit = {key: 'reviewed test fixture' for key in
                     ('review', 'source', 'inputs', 'tools', 'resources', 'clean_build')}
            with api.History(path) as db:
                for elapsed in (2, 4):
                    rid = db.start('regression:python:one', 'unknown', 'a'*40)
                    db.finish(rid, 'PASS', elapsed - 0.25, 0)
                    db.annotate_qualification(rid, profile='audited-host', elapsed=elapsed,
                                               evidence_sha256='a'*64, audit=audit)
            before = path.read_bytes()
            rows = [dict(id='python:one', observations=[])]
            attach(Path(directory), rows, database=path)
            history = rows[0]['observations']
            self.assertEqual(len(history), 2)
            self.assertEqual([r['total_s'] for r in history], [2, 4])
            self.assertEqual([r['original_observation']['duration'] for r in history], [1.75, 3.75])
            self.assertTrue(all(r['original_observation']['profile'] == 'unknown' for r in history))
            self.assertTrue(all(r['qualification'] == 'reviewed annotation' for r in history))
            self.assertEqual(summaries(history)[0]['median'], 3)
            self.assertEqual(path.read_bytes(), before)

    def test_schema_one_projection_stays_readonly_without_annotations(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runs.sqlite3'
            api = history_api()
            with api.History(path) as db:
                rid = db.start('python:one', 'unknown', 'a'*40)
                db.finish(rid, 'PASS', 2, 0)
                db.db.execute('DROP TABLE qualifications')
                db.db.execute('DROP TABLE qualified_daily')
                db.db.execute('PRAGMA user_version=1'); db.db.commit()
            before = path.read_bytes()
            rows = [dict(id='python:one', observations=[])]
            attach(Path(directory), rows, database=path)
            self.assertEqual(rows[0]['observations'][0]['qualification'], 'original observation')
            self.assertEqual(path.read_bytes(), before)

    def test_named_steps_retain_actual_duration_and_unknown_timeout_cost(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runs.sqlite3'
            api = history_api()
            with api.History(path) as db:
                rid = db.start('check:build', 'unknown', 'a'*40)
                ordinal = db.start_step(rid, 'compile')
                db.finish_step(rid, ordinal, 'PASS', 1.25, 0)
                ordinal = db.start_step(rid, 'test')
                db.finish_step(rid, ordinal, 'TIMEOUT', None, None)
                db.finish(rid, 'TIMEOUT', 3, 124)
            rows = [dict(id='check:build', observations=[])]
            attach(Path(directory), rows, database=path)
            steps = rows[0]['observations'][0]['steps']
            self.assertEqual([(s['name'], s['result'], s['duration']) for s in steps],
                             [('compile', 'PASS', 1.25), ('test', 'TIMEOUT', None)])

    def test_missing_database_is_not_created(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'missing.sqlite3'
            notes = attach(Path(directory), [], database=path)
            self.assertIn('absent', notes[0])
            self.assertFalse(path.exists())

    def test_only_matching_completed_recent_rows_and_comparable_statistics(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runs.sqlite3'
            now = datetime.now(timezone.utc)
            api = history_api()
            with api.History(path) as db:
                for seconds, age in [(2, 2), (4, 1), (100, 91)]:
                    instant = now-timedelta(days=age)
                    rid = db.start('python:one', 'pinned', 'a'*40, cache='clean', now=instant)
                    db.finish(rid, 'PASS', seconds, 0, now=instant)
                db.start('python:one', 'pinned', 'a'*40, now=now)
                rid = db.start('other', 'pinned', 'a'*40, now=now)
                db.finish(rid, 'FAIL', 9, 1, now=now)
            rows = [dict(id='python:one', observations=[{'curated': True}])]
            attach(Path(directory), rows, database=path, now=now)
            history = rows[0]['observations']
            self.assertTrue(all(r['source'] == 'sqlite' for r in history))
            self.assertEqual([r['total_s'] for r in history], [2, 4])
            self.assertEqual(rows[0]['curated_observations'], [{'curated': True}])
            group = summaries(history)[0]
            self.assertEqual((group['samples'], group['median'], group['minimum'], group['maximum']), (2, 3, 2, 4))

    def test_unrelated_database_preserves_curated_records(self):
        from contextlib import closing
        import sqlite3
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'other.sqlite3'
            # sqlite3's own context manager commits but does not close.
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE unrelated(value)')
            rows = [dict(id='python:one', observations=[{'curated': True}])]
            self.assertIn('unavailable', attach(Path(directory), rows, database=path)[0])
            self.assertEqual(rows[0]['observations'], [{'curated': True}])

    def test_orchestration_identity_maps_without_mixing_direct_tool_cost(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runs.sqlite3'
            api = history_api()
            with api.History(path) as db:
                for entry, seconds in [('regression:python:one', 3),
                                       ('regression:registry:x:test', 7), ('registry:x:test', 5)]:
                    rid = db.start(entry, 'unknown', 'a'*40)
                    db.finish(rid, 'PASS', seconds, 0)
            rows = [dict(id=key, observations=[]) for key in ('python:one', 'registry:x:test')]
            attach(Path(directory), rows, database=path)
            self.assertEqual([r['observations'][0]['total_s'] for r in rows], [3, 7])
            self.assertTrue(rows[0]['observations'][0]['scope'].startswith('Regression orchestration'))
            self.assertTrue(rows[1]['observations'][-1]['scope'].startswith('Direct tool'))
            self.assertEqual(len(summaries(rows[1]['observations'])), 2)

    def test_newer_outer_timeout_is_not_hidden_by_older_inner_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'runs.sqlite3'
            api = history_api()
            with api.History(path) as db:
                rid = db.start('registry:x:test', 'p', 'a'*40)
                db.finish(rid, 'PASS', 2, 0)
                rid = db.start('regression:registry:x:test', 'p', 'a'*40)
                db.finish(rid, 'TIMEOUT', 5, 124)
            rows = [dict(id='registry:x:test', observations=[])]
            attach(Path(directory), rows, database=path)
            self.assertEqual(rows[0]['observations'][-1]['result'], 'TIMEOUT')
