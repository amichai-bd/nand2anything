"""Temporary SQLite evidence and fake physical adapters; never device access."""
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

from tools.build import campaign_store, physical_contract, physical_executor as executor, regression, run_history


class Lease:
    def __init__(self):
        self.calls = []
        self.verified = True

    def release(self):
        self.calls.append('release')
        return self.verified

    def quarantine(self, reason):
        self.calls.append(('quarantine', reason))


class Leases:
    def __init__(self, lease):
        self.lease = lease
        self.calls = []
        self.busy = False

    def acquire(self, cid, resources):
        self.calls.append((cid, resources))
        if self.busy:
            raise executor.BusyError('fixture resource already owned')
        return self.lease


class PhysicalExecutorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = self.root / 'history.sqlite3'
        self.cid = uuid.uuid4().hex
        self.alive = True
        alive = patch.object(executor, '_owner_alive', side_effect=lambda _: self.alive)
        alive.start()
        self.addCleanup(alive.stop)
        actions = [physical_contract.Action('physical:' + key, 'shared', 'wiki/spec',
                   ('/fake/programmer', key), ('jtag:fake',), ('replace image',), 10, 'finish-active')
                   for key in ('first', 'second')]
        plan = physical_contract.preview({a.id: a for a in actions}, [a.id for a in actions],
                   campaign_id=self.cid, device=dict(device='fake', cable='fake', chain='fake'),
                   images={}, tools={'/fake/programmer': '1' * 64}, inputs={}, ownership={'jtag:fake': 'free'})
        self.preview = dict(kind='physical', id=plan['digest'], physical_plan=plan, revision='fixture',
                            jobs=[dict(id=a.id, missing_prerequisites=[]) for a in actions])
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('INSERT INTO campaigns(id,request_id,root,status,created,preview,owner) VALUES(?,?,?,?,?,?,?)',
                             (self.cid, 'fixture-request', str(self.root), 'RUNNING', time.time(),
                              json.dumps(self.preview), json.dumps(dict(pid=123, boot='fixture', start=1))))
            store.db.executemany('INSERT INTO campaign_jobs(campaign_id,id,status) VALUES(?,?,?)',
                                 [(self.cid, a.id, 'QUEUED') for a in actions])
        self.lease = Lease()
        self.leases = Leases(self.lease)
        self.executed = []
        self.validated = []
        test = self

        class Adapter:
            def validate(self, approved, lease):
                test.validated.append(approved['id'])
                test.assertIs(lease, test.lease)

            def execute(self, action, *, log_path, cancelled, stage):
                test.executed.append(action['id'])
                test.assertEqual(test.job(action['id'])['status'], 'RUNNING')
                def operation():
                    with run_history.History(test.db, readonly=True) as history:
                        test.assertEqual(history.db.execute("SELECT count(*) FROM steps WHERE result='RUNNING'").fetchone()[0], 1)
                    log_path.parent.mkdir(parents=True)
                    log_path.write_text('fake physical output\n')
                    return 0
                stage('program', operation)
                return regression.Outcome('PASS', .01, 'fake only', {'safe_terminal': True})
        self.adapter = Adapter()

    def job(self, key):
        with campaign_store.Store(self.db, readonly=True) as store:
            return campaign_store.decode(store.db.execute('SELECT * FROM campaign_jobs WHERE campaign_id=? AND id=?',
                                                          (self.cid, key)).fetchone())

    def campaign(self):
        with campaign_store.Store(self.db, readonly=True) as store:
            return campaign_store.decode(store.db.execute('SELECT * FROM campaigns WHERE id=?', (self.cid,)).fetchone())

    def command(self, value):
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('UPDATE campaigns SET command=? WHERE id=?', (value, self.cid))

    def run_campaign(self):
        return executor.run(self.db, self.cid, adapter_factory=lambda _: self.adapter, lease_service=self.leases)

    def test_ordered_actions_record_real_history_and_release_only_after_completion(self):
        release = self.lease.release
        def checked_release():
            with run_history.History(self.db, readonly=True) as history:
                self.assertEqual(history.db.execute("SELECT count(*) FROM runs WHERE result='RUNNING'").fetchone()[0], 0)
                self.assertEqual(history.db.execute("SELECT count(*) FROM steps WHERE result='PASS'").fetchone()[0], 2)
            self.assertEqual(self.campaign()['status'], 'COMPLETED')
            return release()
        self.lease.release = checked_release
        report = self.run_campaign()
        self.assertEqual(self.executed, ['physical:first', 'physical:second'])
        self.assertEqual(len(self.validated), 2)
        self.assertEqual(report['returncode'], 0)
        self.assertEqual(self.lease.calls, ['release'])
        self.assertEqual(self.campaign()['result'], 'PASS')
        with run_history.History(self.db, readonly=True) as history:
            rows = history.db.execute('SELECT * FROM runs').fetchall()
            self.assertEqual(len(rows), 3)
            self.assertTrue(all(row['result'] == 'PASS' for row in rows))
            self.assertTrue(all(json.loads(row['metadata'])['approval']['digest'] == self.preview['id'] for row in rows))
        with self.assertRaises(ValueError):
            self.run_campaign()
        self.assertEqual(len(self.executed), 2)

    def test_cancel_before_start_never_acquires_or_executes(self):
        self.command('cancel')
        self.run_campaign()
        self.assertEqual(self.leases.calls, [])
        self.assertEqual(self.executed, [])
        self.assertEqual(self.job('physical:first')['status'], 'CANCELLED')

    def reserve_native(self):
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('INSERT INTO physical_reservations VALUES(?,?,?,?)',
                             (self.cid, 'b' * 32, '{}', time.time()))

    def test_queued_cancel_closes_existing_reservation_before_release(self):
        self.reserve_native()
        self.command('cancel')
        def abort(event):
            self.lease.calls.append('abort-unstarted')
            event(dict(kind='cancel-unstarted', actual_program_result='NOT_STARTED'))
        self.lease.abort_unstarted = abort
        self.run_campaign()
        self.assertEqual(self.executed, [])
        self.assertEqual(self.lease.calls, ['abort-unstarted', 'release'])
        self.assertEqual(self.campaign()['hold'], 0)
        with run_history.History(self.db, readonly=True) as history:
            metadata = json.loads(history.db.execute("SELECT metadata FROM runs WHERE entry='physical-campaign'").fetchone()[0])
        self.assertEqual(metadata['events'][0]['kind'], 'cancel-unstarted')

    def test_failed_unstarted_abort_keeps_reservation_quarantined(self):
        self.reserve_native()
        self.command('cancel')
        self.lease.abort_unstarted = lambda event: (_ for _ in ()).throw(ValueError('native identity mismatch'))
        self.run_campaign()
        self.assertEqual(self.executed, [])
        self.assertNotIn('release', self.lease.calls)
        self.assertEqual(self.campaign()['hold'], 1)

    def test_finish_active_sees_cancel_and_prevents_later_action(self):
        def execute(action, *, cancelled, stage, log_path):
            self.executed.append(action['id'])
            self.assertEqual(action['safe_cancel'], 'finish-active')
            self.command('cancel')
            self.assertTrue(cancelled())
            self.assertIn('CANCELLATION REQUESTED', self.campaign()['report']['reason'])
            return regression.Outcome('PASS', .01, 'active operation completed without a kill', {'safe_terminal': True})
        self.adapter.execute = execute
        self.run_campaign()
        self.assertEqual(self.executed, ['physical:first'])
        self.assertEqual(self.job('physical:first')['outcome']['result'], 'PASS')
        self.assertEqual(self.job('physical:second')['status'], 'CANCELLED')
        self.assertEqual(self.lease.calls, ['release'])

    def test_drain_and_safe_cancel_stop_sequence(self):
        def execute(action, *, cancelled, stage, log_path):
            self.executed.append(action['id'])
            self.command('stop_after')
            self.assertFalse(cancelled())
            return regression.Outcome('PASS', .01, 'drain', {'safe_terminal': True})
        self.adapter.execute = execute
        self.run_campaign()
        self.assertEqual(self.executed, ['physical:first'])
        self.assertEqual(self.job('physical:second')['status'], 'SKIPPED')

    def test_busy_is_rejected_without_lease_release_or_action(self):
        self.leases.busy = True
        self.run_campaign()
        self.assertEqual(self.executed, [])
        self.assertEqual(self.lease.calls, [])
        self.assertEqual(self.campaign()['hold'], 0)
        self.assertIn('busy', self.campaign()['report']['reason'])

    def test_failure_preserves_tool_result_and_skips_remaining(self):
        self.adapter.execute = lambda *a, **k: regression.Outcome('FAIL', .01, 'tool refused image', {'safe_terminal': True})
        self.run_campaign()
        self.assertEqual(self.job('physical:first')['outcome']['result'], 'FAIL')
        self.assertEqual(self.job('physical:second')['status'], 'SKIPPED')
        self.assertEqual(self.campaign()['hold'], 0)

    def test_timeout_does_not_imply_native_termination_or_release(self):
        self.adapter.execute = lambda *a, **k: regression.Outcome('TIMEOUT', .01, 'native completion unknown', {'safe_terminal': False})
        self.run_campaign()
        self.assertEqual(self.job('physical:first')['outcome']['result'], 'TIMEOUT')
        self.assertEqual((self.campaign()['result'], self.campaign()['hold']), ('UNKNOWN', 1))
        self.assertNotIn('release', self.lease.calls)
        receipts = list((self.root / 'workdir').rglob('history.json'))
        self.assertTrue(any(json.loads(path.read_text())['result'] == 'TIMEOUT' for path in receipts))
        self.assertTrue(all('parent_confirmed_termination' not in json.loads(path.read_text()) for path in receipts))

    def test_owner_loss_preserves_actual_pass_but_holds_and_never_replays(self):
        def execute(*a, **k):
            self.alive = False
            return regression.Outcome('PASS', .01, 'tool completed', {'safe_terminal': True})
        self.adapter.execute = execute
        self.run_campaign()
        self.assertEqual(self.job('physical:first')['outcome']['result'], 'PASS')
        self.assertEqual(self.job('physical:second')['status'], 'SKIPPED')
        self.assertEqual((self.campaign()['status'], self.campaign()['result'], self.campaign()['hold']),
                         ('INTERRUPTED', 'UNKNOWN', 1))
        self.assertNotIn('release', self.lease.calls)
        with self.assertRaises(ValueError):
            self.run_campaign()

    def test_dead_owner_before_entry_requires_manual_recovery(self):
        self.alive = False
        with self.assertRaises(ValueError):
            self.run_campaign()
        self.assertEqual(self.campaign()['hold'], 1)
        self.assertEqual(self.leases.calls, [])

    def test_recording_failure_keeps_actual_pass_and_claim(self):
        finish = run_history.History.finish
        failed = False
        def fail_once(history, rid, *args, **kwargs):
            nonlocal failed
            entry = history.db.execute('SELECT entry FROM runs WHERE id=?', (rid,)).fetchone()[0]
            if entry == 'physical:first' and not failed:
                failed = True
                raise sqlite3.OperationalError('fixture recording failure')
            return finish(history, rid, *args, **kwargs)
        with patch.object(run_history.History, 'finish', fail_once):
            self.run_campaign()
        self.assertEqual(self.job('physical:first')['outcome']['result'], 'PASS')
        self.assertEqual(self.executed, ['physical:first'])
        self.assertEqual(self.campaign()['hold'], 1)
        self.assertTrue(self.campaign()['recording_error'])
        self.assertNotIn('release', self.lease.calls)

    def test_safe_terminal_flag_cannot_replace_native_release_verification(self):
        self.lease.verified = False
        self.run_campaign()
        self.assertEqual(self.lease.calls[0], 'release')
        self.assertEqual(self.lease.calls[1][0], 'quarantine')
        self.assertEqual((self.campaign()['result'], self.campaign()['hold']), ('UNKNOWN', 1))

    def test_validation_drift_is_quarantined_and_cannot_execute(self):
        def invalid(*args):
            raise ValueError('image changed since approval')
        self.adapter.validate = invalid
        self.run_campaign()
        self.assertEqual(self.executed, [])
        self.assertEqual(self.campaign()['hold'], 1)
        self.assertNotIn('release', self.lease.calls)

    def test_native_stage_events_record_identity_audit_and_steps(self):
        def execute(action, *, cancelled, stage, log_path):
            stage.event(dict(kind='programmer-approved', plan_sha256=self.preview['id']))
            stage.event(dict(kind='stage-start', stage='identify', argv=['fake-identify']))
            stage.event(dict(kind='stage-finish', stage='identify', returncode=0, actual_result='PASS'))
            stage.event(dict(kind='device-verified', device='fake'))
            stage.event(dict(kind='stage-start', stage='program', argv=action['argv']))
            stage.event(dict(kind='stage-finish', stage='program', returncode=0, actual_result='PASS'))
            return regression.Outcome('PASS', .01, 'fake native event flow', {'safe_terminal': True})
        self.adapter.execute = execute
        self.run_campaign()
        with run_history.History(self.db, readonly=True) as history:
            self.assertEqual(history.db.execute("SELECT count(*) FROM steps WHERE result='PASS'").fetchone()[0], 4)
            for row in history.db.execute("SELECT metadata FROM runs WHERE entry!='physical-campaign'"):
                self.assertIn('device-verified', [event['kind'] for event in json.loads(row[0])['events']])

    def test_campaign_history_failure_never_releases_native_claim(self):
        finish = run_history.History.finish
        def fail_campaign(history, rid, *args, **kwargs):
            if history.db.execute('SELECT entry FROM runs WHERE id=?', (rid,)).fetchone()[0] == 'physical-campaign':
                raise sqlite3.OperationalError('fixture final history failure')
            return finish(history, rid, *args, **kwargs)
        with patch.object(run_history.History, 'finish', fail_campaign):
            self.run_campaign()
        self.assertNotIn('release', self.lease.calls)
        self.assertEqual(self.campaign()['result'], 'UNKNOWN')
        self.assertEqual(self.job('physical:second')['outcome']['result'], 'PASS')

    def test_safe_boundary_cancellation_records_actual_cancelled(self):
        self.preview['physical_plan']['actions'][0]['safe_cancel'] = 'safe-boundary'
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('UPDATE campaigns SET preview=? WHERE id=?', (json.dumps(self.preview), self.cid))
        def execute(action, *, cancelled, stage, log_path):
            self.assertEqual(action['safe_cancel'], 'safe-boundary')
            self.command('cancel')
            self.assertTrue(cancelled())
            return regression.Outcome('CANCELLED', .01, 'safe boundary reached', {'safe_terminal': True})
        self.adapter.execute = execute
        self.run_campaign()
        self.assertEqual(self.job('physical:first')['outcome']['result'], 'CANCELLED')
        self.assertEqual(self.lease.calls, ['release'])

    def test_history_unavailable_before_admission_prevents_device_work(self):
        with patch.object(run_history.History, 'start', side_effect=sqlite3.OperationalError('fixture start failure')):
            self.run_campaign()
        self.assertEqual(self.leases.calls, [])
        self.assertEqual(self.executed, [])
        self.assertEqual(self.campaign()['hold'], 1)

    def test_native_actual_pass_survives_failed_stage_recording(self):
        def execute(action, *, stage, **kwargs):
            self.executed.append(action['id'])
            stage.event(dict(kind='stage-start', stage='program', argv=action['argv']))
            try:
                stage.event(dict(kind='stage-finish', stage='program', returncode=0, actual_result='PASS'))
            except run_history.RecordingError:
                pass  # Native completion is known; recording failed separately.
            return regression.Outcome('PASS', .01, 'native receipt proves PASS', {'safe_terminal': True})
        self.adapter.execute = execute
        with patch.object(run_history.History, 'finish_step', side_effect=sqlite3.OperationalError('fixture step write failure')):
            self.run_campaign()
        self.assertEqual(self.executed, ['physical:first'])
        self.assertEqual(self.job('physical:first')['outcome']['result'], 'PASS')
        self.assertEqual(self.campaign()['result'], 'UNKNOWN')
        self.assertNotIn('release', self.lease.calls)


if __name__ == '__main__':
    unittest.main()
