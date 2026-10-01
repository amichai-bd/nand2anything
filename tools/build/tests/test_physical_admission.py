"""Launch admission against temporary SQLite and fake native acquisition only."""
import copy
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import uuid
from unittest.mock import patch

from tools.build import campaign_store, physical_admission as admission, physical_contract, run_history
from tools.build.physical_executor import BusyError


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = self.root / 'history.sqlite3'
        self.cid, self.request = uuid.uuid4().hex, uuid.uuid4().hex
        self.plan = self.make_plan(self.cid)
        environment = patch.dict(os.environ, N2A_RUN_DB=str(self.db))
        environment.start()
        self.addCleanup(environment.stop)
        previews = patch.object(admission.physical_actions, 'preview',
                               side_effect=lambda root, action, binding, campaign_id: self.make_plan(campaign_id))
        previews.start()
        self.addCleanup(previews.stop)
        self.calls = []
        self.acquire_hook = lambda: None
        self.validate_result = True
        test = self
        class Service:
            def __init__(self, database, approved, token):
                self.token = token
                test.calls.append('factory')
            def acquire(self, event):
                test.calls.append('acquire')
                with campaign_store.Store(test.db, readonly=True) as store:
                    test.assertEqual(store.db.execute('SELECT status FROM campaigns WHERE id=?', (test.cid,)).fetchone()[0], 'PREPARING')
                    test.assertEqual(store.db.execute("SELECT count(*) FROM physical_resource_claims WHERE state='RESERVED'").fetchone()[0], 1)
                    test.assertEqual(store.db.execute("SELECT count(*) FROM runs WHERE entry='physical-acquire' AND result='RUNNING'").fetchone()[0], 1)
                event(dict(kind='stage-start', stage='acquire'))
                test.acquire_hook()
                event(dict(kind='stage-finish', stage='acquire', returncode=0, actual_result='PASS'))
                return dict(token=self.token, native_state='READY', fixture=True)
            def validate(self, reservation):
                test.calls.append('validate')
                test.assertEqual(reservation['token'], self.token)
                return test.validate_result
        self.factory = Service

    def make_plan(self, cid):
        action = physical_contract.Action('physical:program-sram', 'shared', 'wiki/spec', ('/fake/tool',),
                                          ('uart:COM7',), ('replace image',), 30, 'finish-active')
        contract = physical_contract.preview({action.id: action}, [action.id], campaign_id=cid,
                    device=dict(device='fake', cable='fake', chain='fake'), images={}, inputs={},
                    tools={'/fake/tool': '1' * 64}, ownership={'uart:COM7': 'unobserved'})
        return dict(kind='physical', root=str(self.root), campaign_id=cid, id=contract['digest'],
                    physical_plan=contract, resources=['uart:COM7'], binding_path='/fake/binding',
                    available=True, jobs=[dict(id=action.id, argv=['/fake/tool'], missing_prerequisites=[])])

    def submit(self, plan=None, request=None):
        return admission.submit(plan or self.plan, request or self.request, service_factory=self.factory)

    def campaign(self):
        with campaign_store.Store(self.db, readonly=True) as store:
            return dict(store.db.execute('SELECT * FROM campaigns WHERE id=?', (self.cid,)).fetchone())

    def claims(self):
        with campaign_store.Store(self.db, readonly=True) as store:
            return [dict(row) for row in store.db.execute('SELECT * FROM physical_resource_claims')]

    def test_acquire_is_recorded_before_queue_and_repeat_never_reacquires(self):
        self.assertEqual(self.submit(), self.cid)
        self.assertEqual(self.campaign()['status'], 'QUEUED')
        retained = admission.read_reservation(self.db, self.cid)
        self.assertEqual(retained['descriptor']['token'], retained['token'])
        self.assertEqual(self.calls, ['factory', 'acquire', 'validate'])
        with patch.object(admission.physical_actions, 'preview', side_effect=AssertionError('must not repreview acquired output')):
            self.assertEqual(self.submit(), self.cid)
        self.assertEqual(self.calls.count('acquire'), 1)
        with run_history.History(self.db, readonly=True) as history:
            self.assertEqual(history.db.execute('SELECT result FROM runs').fetchone()[0], 'PASS')
            self.assertEqual(history.db.execute('SELECT result FROM steps').fetchone()[0], 'PASS')

    def test_changed_preview_and_request_substitution_do_not_acquire(self):
        changed = copy.deepcopy(self.plan)
        changed['jobs'][0]['argv'] = ['unapproved-shell']
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.submit(changed)
        self.assertEqual(self.calls, [])
        self.submit()
        with self.assertRaisesRegex(ValueError, 'different'):
            self.submit(changed)
        with self.assertRaises(ValueError):
            self.submit(request=uuid.uuid4().hex)
        self.assertEqual(self.calls.count('acquire'), 1)

    def test_overlapping_campaign_rejected_before_native_acquisition(self):
        self.submit()
        other = self.make_plan(uuid.uuid4().hex)
        with self.assertRaisesRegex(BusyError, 'busy|unresolved'):
            self.submit(other, uuid.uuid4().hex)
        self.assertEqual(self.calls.count('acquire'), 1)
        with campaign_store.Store(self.db, readonly=True) as store:
            self.assertEqual(store.db.execute('SELECT count(*) FROM campaigns').fetchone()[0], 2)
            rejected = store.db.execute("SELECT result,metadata FROM runs WHERE entry='physical-launch-rejected'").fetchone()
            self.assertEqual(rejected['result'], 'FAIL')
            record = json.loads(rejected['metadata'])
            self.assertEqual(record['campaign'], other['campaign_id'])
            self.assertEqual(record['actual_acquisition'], 'NOT_STARTED')
            self.assertEqual(record['conflicting_campaigns'], [self.cid])
            self.assertEqual(store.db.execute('SELECT count(*) FROM physical_resource_claims WHERE campaign_id=?',
                                             (other['campaign_id'],)).fetchone()[0], 0)

    def test_busy_rejection_recording_failure_never_invokes_native_factory(self):
        self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("CREATE TRIGGER deny_rejection BEFORE INSERT ON runs WHEN NEW.entry='physical-launch-rejected' BEGIN SELECT RAISE(FAIL,'recording unavailable'); END")
        other = self.make_plan(uuid.uuid4().hex)
        with self.assertRaisesRegex(sqlite3.Error, 'recording unavailable'):
            self.submit(other, uuid.uuid4().hex)
        self.assertEqual(self.calls.count('factory'), 1)
        with campaign_store.Store(self.db, readonly=True) as store:
            self.assertEqual(store.db.execute('SELECT count(*) FROM campaigns').fetchone()[0], 1)

    def test_preparing_duplicate_never_retries_live_acquisition(self):
        entered, release = threading.Event(), threading.Event()
        def wait():
            entered.set()
            self.assertTrue(release.wait(3))
        self.acquire_hook = wait
        failures = []
        def launch():
            try:
                self.submit()
            except Exception as error:
                failures.append(error)
        thread = threading.Thread(target=launch)
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            with self.assertRaisesRegex(ValueError, 'preparing'):
                self.submit()
        finally:
            release.set()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(self.calls.count('acquire'), 1)

    def test_trusted_busy_is_terminal_rejection_and_releases_only_sql_claim(self):
        def busy():
            raise BusyError('known cooperative owner')
        self.acquire_hook = busy
        with self.assertRaises(BusyError):
            self.submit()
        self.assertEqual((self.campaign()['status'], self.campaign()['hold']), ('REJECTED', 0))
        self.assertEqual({claim['state'] for claim in self.claims()}, {'RELEASED'})
        self.assertEqual(self.submit(), self.cid)
        self.assertEqual(self.calls.count('acquire'), 1)

    def test_uncertain_failure_preserves_claim_and_never_retries(self):
        def uncertain():
            raise ValueError('native ownership receipt missing')
        self.acquire_hook = uncertain
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual((self.campaign()['result'], self.campaign()['hold']), ('UNKNOWN', 1))
        self.assertEqual({claim['state'] for claim in self.claims()}, {'UNKNOWN'})
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.submit()
        self.assertEqual(self.calls.count('acquire'), 1)

    def test_cancellation_during_acquisition_cannot_be_revived_as_queued(self):
        def cancel():
            with campaign_store.Store(self.db) as store, store.db:
                store.db.execute("UPDATE campaigns SET command='cancel',status='CANCELLED' WHERE id=?", (self.cid,))
        self.acquire_hook = cancel
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(self.campaign()['status'], 'INTERRUPTED')
        self.assertEqual(self.campaign()['command'], 'cancel')
        self.assertEqual(self.campaign()['hold'], 1)
        self.assertEqual(admission.read_reservation(self.db, self.cid)['descriptor']['native_state'], 'READY')

    def test_history_failure_before_acquire_has_no_native_effect(self):
        with patch.object(run_history.History, 'start', side_effect=sqlite3.OperationalError('fixture DB unavailable')):
            with self.assertRaises(sqlite3.OperationalError):
                self.submit()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.campaign()['hold'], 1)

    def test_acquired_state_survives_history_finish_failure(self):
        with patch.object(run_history.History, 'finish', side_effect=sqlite3.OperationalError('fixture finish unavailable')):
            with self.assertRaises(sqlite3.OperationalError):
                self.submit()
        self.assertEqual(self.campaign()['result'], 'UNKNOWN')
        directory = self.root / 'workdir/physical-admission' / self.cid
        receipt = json.loads((directory / 'reservation.json').read_text())
        self.assertEqual(receipt['descriptor']['native_state'], 'READY')
        self.assertEqual(json.loads((directory / 'history.json').read_text())['result'], 'PASS')
        failure = json.loads(next(directory.glob('failure-*.json')).read_text())
        self.assertEqual(failure['actual_acquisition'], 'ACQUIRED')
        self.assertEqual({claim['state'] for claim in self.claims()}, {'UNKNOWN'})

    def test_passive_native_validation_must_be_explicitly_true(self):
        self.validate_result = None
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.submit()
        self.assertEqual(self.campaign()['hold'], 1)

    def test_keyboard_interrupt_retains_unknown_and_real_acquisition_owner(self):
        def interrupt():
            identity = json.loads(self.campaign()['owner'])
            self.assertEqual(identity['pid'], os.getpid())
            self.assertTrue(admission._alive(identity))
            self.assertEqual(identity['acquisition_token'], self.claims()[0]['token'])
            raise KeyboardInterrupt()
        self.acquire_hook = interrupt
        with self.assertRaises(KeyboardInterrupt):
            self.submit()
        row = self.campaign()
        self.assertEqual((row['status'], row['result'], row['hold']), ('INTERRUPTED', 'UNKNOWN', 1))
        self.assertEqual({claim['state'] for claim in self.claims()}, {'UNKNOWN'})
        self.assertIn('KeyboardInterrupt', row['report'])
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.submit()

    def test_actual_acquisition_process_death_is_observed_without_replay(self):
        self.acquire_hook = lambda: os._exit(0)  # Only this test-owned child.
        child = multiprocessing.get_context('fork').Process(target=self.submit)
        child.start()
        child.join(timeout=3)
        if child.is_alive():
            child.terminate()
            child.join(timeout=2)
            self.fail('bounded fake acquisition did not exit')
        self.assertEqual(child.exitcode, 0)
        row = self.campaign()
        self.assertEqual(row['status'], 'PREPARING')
        self.assertEqual(json.loads(row['owner'])['pid'], child.pid)
        self.assertEqual(admission.observe_preparing(self.db), [self.cid])
        row = self.campaign()
        self.assertEqual((row['status'], row['result'], row['hold']), ('INTERRUPTED', 'UNKNOWN', 1))
        self.assertEqual({claim['state'] for claim in self.claims()}, {'UNKNOWN'})
        self.assertEqual(admission.observe_preparing(self.db), [])
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.submit()
        self.assertEqual(self.calls, [])  # Parent never re-enters fake service.
        with run_history.History(self.db, readonly=True) as history:
            self.assertEqual(history.db.execute('SELECT result FROM runs').fetchone()[0], 'RUNNING')

    def test_cancel_command_during_preparing_keeps_late_acquisition_held(self):
        def cancel():
            self.assertEqual(admission.observe_preparing(self.db), [])
            with campaign_store.Store(self.db) as store, store.db:
                store.db.execute("UPDATE campaigns SET command='cancel' WHERE id=?", (self.cid,))
            self.assertEqual(self.campaign()['status'], 'PREPARING')
        self.acquire_hook = cancel
        with self.assertRaises(ValueError):
            self.submit()
        row = self.campaign()
        self.assertEqual((row['status'], row['command'], row['hold']), ('INTERRUPTED', 'cancel', 1))
        self.assertEqual(admission.read_reservation(self.db, self.cid)['descriptor']['native_state'], 'READY')

    def test_owner_generation_change_fences_late_acquisition(self):
        def replace_owner():
            identity = json.loads(self.campaign()['owner']) | dict(acquisition_token=uuid.uuid4().hex)
            with campaign_store.Store(self.db) as store, store.db:
                store.db.execute('UPDATE campaigns SET owner=? WHERE id=?', (json.dumps(identity), self.cid))
        self.acquire_hook = replace_owner
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual((self.campaign()['status'], self.campaign()['hold']), ('INTERRUPTED', 1))

    def test_missing_owner_legacy_preparing_is_uncertain_not_released(self):
        def legacy():
            with campaign_store.Store(self.db) as store, store.db:
                store.db.execute('UPDATE campaigns SET owner=NULL WHERE id=?', (self.cid,))
            self.assertEqual(admission.observe_preparing(self.db, self.cid), [self.cid])
        self.acquire_hook = legacy
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual((self.campaign()['status'], self.campaign()['hold']), ('INTERRUPTED', 1))
        self.assertEqual({claim['state'] for claim in self.claims()}, {'UNKNOWN'})


if __name__ == '__main__':
    unittest.main()
