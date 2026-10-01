"""Real SQLite and retained guard files; native exit inspection is fake only."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tools.build import (campaign_store, fpga_program, physical_ownership,
                         physical_recovery as recovery, physical_uart,
                         physical_uart_recovery, run_history)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '.git').mkdir()
        self.db = self.root / 'history.sqlite3'
        self.cid, self.token = 'a' * 32, 'b' * 32
        self.output = self.root / 'workdir/native'
        self.output.mkdir(parents=True)
        self.lease = physical_uart.Lease(self.root, 'COM7', approval_id=self.token)
        self.lease.begin_native()
        closed = dict(port='COM7', token=self.lease.token, state='CLOSED',
                      native_pid_start_token='123:abc:' + self.lease.token)
        self.lease.opened(closed | dict(state='OPEN'))
        original = dict(self.lease.record)
        config = self.output / 'guardian.request.json'
        config.write_text(json.dumps(dict(token=self.lease.token, port='COM7')))
        self.closed = self.output / 'guardian.closed.json'
        self.closed.write_text(json.dumps(closed))
        native = dict(root=str(self.root), output=str(self.output), plan_sha256='c' * 64,
                      spec=dict(uart_port='COM7', native_python={'path': '/fake/native-python'}))
        descriptor = dict(plan_sha256=native['plan_sha256'], output=str(self.output), record=original,
                          config_sha256=hashlib.sha256(config.read_bytes()).hexdigest())
        self.approved = dict(kind='physical', campaign_id=self.cid, root=str(self.root),
                             resources=['uart:COM7'], programmer_plan=native)
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('INSERT INTO campaigns(id,request_id,root,status,created,preview) VALUES(?,?,?,?,?,?)',
                             (self.cid, self.cid, str(self.root), 'RUNNING', 0, json.dumps(self.approved)))
            store.db.execute('INSERT INTO physical_reservations VALUES(?,?,?,?)',
                             (self.cid, self.token, json.dumps(descriptor), 0))
            store.db.execute('INSERT INTO campaign_jobs(campaign_id,id,status,outcome) VALUES(?,?,?,?)',
                             (self.cid, 'physical:program-sram', 'INTERRUPTED', json.dumps(dict(result='UNKNOWN', actual_result='UNKNOWN'))))
            physical_ownership.reserve(store, self.cid, ['uart:COM7'], self.token)
            physical_ownership.quarantine(store, self.cid, self.token, 'fixture lost observer')
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED' WHERE id=?", (self.cid,))
        self.lease.unknown('fixture lost observer')
        native_exit = patch.object(physical_uart_recovery, '_native_exited', return_value=None)
        self.exited = native_exit.start()
        self.addCleanup(native_exit.stop)
        self.audit = {name: 'Fixture independent inspection completed' for name in
                      ('reviewer', 'process_inspection', 'resource_inspection', 'receipt_inspection')}

    def state(self):
        with campaign_store.Store(self.db, readonly=True) as store:
            campaign = dict(store.db.execute('SELECT * FROM campaigns WHERE id=?', (self.cid,)).fetchone())
            job = dict(store.db.execute('SELECT * FROM campaign_jobs WHERE campaign_id=?', (self.cid,)).fetchone())
            claims = [dict(row) for row in store.db.execute('SELECT * FROM physical_resource_claims')]
        return campaign, job, claims

    def test_release_records_before_guard_removal_and_preserves_unknown(self):
        before, old_job, _ = self.state()
        approved = recovery.preview(self.db, self.cid)
        self.assertTrue(self.lease.path.exists(), 'preview must be passive')
        store_type = campaign_store.Store
        def only_before_unlink(*args, **kwargs):
            self.assertTrue(self.lease.path.exists(), 'no mandatory DB access after final guard removal')
            return store_type(*args, **kwargs)
        with patch.object(campaign_store, 'Store', side_effect=only_before_unlink):
            result = recovery.release(self.db, approved, self.audit)
        self.assertTrue(result['released'])
        self.assertFalse(self.lease.path.exists())
        after, new_job, claims = self.state()
        self.assertEqual((after['status'], after['result']), (before['status'], before['result']))
        self.assertEqual(after['hold'], 0)
        self.assertEqual(old_job, new_job)
        self.assertEqual({claim['state'] for claim in claims}, {'RELEASED'})
        with run_history.History(self.db, readonly=True) as history:
            self.assertEqual(history.db.execute('SELECT result FROM runs').fetchone()[0], 'PASS')
            audit = json.loads(history.db.execute('SELECT audit FROM campaign_resolutions').fetchone()[0])
            self.assertEqual(audit['recovery_id'], approved['id'])
            self.assertEqual(audit['native_proof'], approved['native_proof'])
        self.assertFalse((self.output / 'guardian.finish.json').exists())
        self.assertFalse((self.output / 'program.permit.json').exists())

    def test_missing_closed_or_live_guardian_cannot_preview(self):
        data = self.closed.read_bytes()
        self.closed.unlink()
        with self.assertRaises(FileNotFoundError):
            recovery.preview(self.db, self.cid)
        self.closed.write_bytes(data)
        self.exited.side_effect = ValueError('native guardian is still alive')
        with self.assertRaisesRegex(ValueError, 'still alive'):
            recovery.preview(self.db, self.cid)
        self.assertTrue(self.lease.path.exists())
        self.assertEqual(self.state()[0]['hold'], 1)

    def test_guard_drift_requires_new_explicit_preview(self):
        approved = recovery.preview(self.db, self.cid)
        self.lease.unknown('different inspection reason after preview')
        with self.assertRaisesRegex(ValueError, 'changed'):
            recovery.release(self.db, approved, self.audit)
        self.assertTrue(self.lease.path.exists())
        self.assertEqual(self.state()[2][0]['state'], 'UNKNOWN')

    def test_history_failure_preserves_guard_and_claims(self):
        approved = recovery.preview(self.db, self.cid)
        with patch.object(run_history.History, 'finish', side_effect=sqlite3.OperationalError('fixture recording failure')):
            with self.assertRaises(sqlite3.OperationalError):
                recovery.release(self.db, approved, self.audit)
        self.assertTrue(self.lease.path.exists())
        self.assertEqual(self.state()[2][0]['state'], 'UNKNOWN')
        self.assertEqual(self.state()[0]['hold'], 1)

    def test_final_native_recheck_failure_restores_hold_without_resurrecting_claim(self):
        approved = recovery.preview(self.db, self.cid)
        real = fpga_program.release_recovered
        def change_after_callback(native, reservation, proof, *, before_release):
            def callback(value):
                before_release(value)
                self.lease.unknown('new uncertainty after durable manual audit')
            return real(native, reservation, proof, before_release=callback)
        with patch.object(fpga_program, 'release_recovered', side_effect=change_after_callback):
            with self.assertRaisesRegex(ValueError, 'changed after'):
                recovery.release(self.db, approved, self.audit)
        self.assertTrue(self.lease.path.exists())
        campaign, _, claims = self.state()
        self.assertEqual((campaign['hold'], campaign['result']), (1, 'UNKNOWN'))
        self.assertEqual(claims[0]['state'], 'RELEASED')

    def test_another_token_or_live_supervisor_blocks(self):
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('UPDATE physical_resource_claims SET token=?', ('c' * 32,))
        with self.assertRaisesRegex(ValueError, 'claims'):
            recovery.preview(self.db, self.cid)
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('UPDATE physical_resource_claims SET token=?', (self.token,))
        with patch('tools.build.campaign_supervisor.alive', return_value=True):
            with self.assertRaisesRegex(ValueError, 'supervisor'):
                recovery.preview(self.db, self.cid)

    def test_postcallback_failure_allows_fresh_manual_retry_preserving_audits(self):
        approved = recovery.preview(self.db, self.cid)
        def fail_after_callback(native, descriptor, proof, *, before_release):
            before_release(proof)
            raise OSError('fixture guard removal failed')
        with patch.object(fpga_program, 'release_recovered', side_effect=fail_after_callback):
            with self.assertRaisesRegex(OSError, 'guard removal failed'):
                recovery.release(self.db, approved, self.audit)
        campaign, _, _ = self.state()
        self.assertEqual((campaign['hold'], campaign['result']), (1, 'UNKNOWN'))
        self.assertIn('fixture guard removal failed', campaign['recording_error'])
        self.assertTrue(self.lease.path.exists())
        retry = recovery.preview(self.db, self.cid)
        self.assertNotEqual(retry['id'], approved['id'])
        second_audit = self.audit | {'reviewer': 'Second independent manual reviewer'}
        recovery.release(self.db, retry, second_audit)
        self.assertFalse(self.lease.path.exists())
        with run_history.History(self.db, readonly=True) as history:
            audits = [json.loads(row[0]) for row in history.db.execute(
                'SELECT audit FROM campaign_resolutions ORDER BY resolved')]
            self.assertEqual([item['audit'] for item in audits], [self.audit, second_audit])
            self.assertEqual([item['recovery_id'] for item in audits], [approved['id'], retry['id']])
            runs = history.db.execute('SELECT entry,result,metadata FROM runs').fetchall()
            self.assertEqual(len(runs), 2)
            for run in runs:
                self.assertEqual((run['entry'], run['result']), ('physical-closed-exit-verification', 'PASS'))
                self.assertIn('not completed guard removal', json.loads(run['metadata'])['pass_meaning'])

    def test_explicit_audit_is_required_and_released_campaign_is_not_replayed(self):
        approved = recovery.preview(self.db, self.cid)
        with self.assertRaisesRegex(ValueError, 'audit'):
            recovery.release(self.db, approved, {})
        self.assertTrue(self.lease.path.exists())
        recovery.release(self.db, approved, self.audit)
        with self.assertRaisesRegex(ValueError, 'held physical'):
            recovery.release(self.db, approved, self.audit)


if __name__ == '__main__':
    unittest.main()
