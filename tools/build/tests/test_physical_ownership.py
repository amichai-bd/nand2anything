import json
from pathlib import Path
import tempfile
import threading
import unittest

from tools.build import campaign_store, physical_ownership as ownership


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'runs.sqlite3'
        self.cid, self.token = 'a' * 32, 'b' * 32
        self.resources = ['uart:COM7', 'fpga:jtag:fixture']
        with campaign_store.Store(self.db) as store, store.db:
            for cid in (self.cid, 'c' * 32):
                store.db.execute('INSERT INTO campaigns(id,request_id,root,status,created,preview) VALUES(?,?,?,?,?,?)',
                    (cid, cid, str(temp.name), 'QUEUED', 0,
                     json.dumps(dict(id=cid, kind='physical', resources=self.resources))))

    def reserve(self, cid=None, token=None):
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            ownership.reserve(store, cid or self.cid, self.resources, token or self.token)

    def test_atomic_two_clients_only_one_wins(self):
        barrier = threading.Barrier(2)
        outcomes = []
        def attempt(cid, token):
            barrier.wait(timeout=5)
            try:
                self.reserve(cid, token)
                outcomes.append('reserved')
            except ValueError:
                outcomes.append('busy')
        workers = [threading.Thread(target=attempt, args=pair) for pair in
                   ((self.cid, self.token), ('c' * 32, 'd' * 32))]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
        self.assertCountEqual(outcomes, ['reserved', 'busy'])

    def test_exact_retry_is_idempotent_but_other_token_rejected(self):
        self.reserve()
        self.reserve()
        with self.assertRaises(ValueError):
            self.reserve(token='e' * 32)
        with campaign_store.Store(self.db, readonly=True) as store:
            self.assertEqual(len(ownership.conflicts(store, self.resources)), 2)
            self.assertEqual(ownership.conflicts(store, ['host:cpu']), [])

    def test_quarantine_survives_reopen_and_has_no_automatic_release(self):
        self.reserve()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            ownership.quarantine(store, self.cid, self.token, 'native completion unknown')
        with self.assertRaises(ValueError):
            self.reserve('c' * 32, 'd' * 32)
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            with self.assertRaisesRegex(ValueError, 'UNKNOWN is manual'):
                ownership.release(store, self.cid, self.token, {'closed': True},
                                  verify_native_completion=lambda *args: True)
            self.assertEqual({row['state'] for row in ownership.conflicts(store, self.resources)}, {'UNKNOWN'})

    def test_release_requires_trusted_positive_native_proof(self):
        self.reserve()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            with self.assertRaises(ValueError):
                ownership.release(store, self.cid, self.token, {'actual': 'PASS'},
                                  verify_native_completion=lambda *args: False)
            ownership.release(store, self.cid, self.token, {'native_tree': 'terminal', 'uart': 'closed'},
                              verify_native_completion=lambda proof, rows:
                              proof['native_tree'] == 'terminal' and len(rows) == 2)
        self.reserve('c' * 32, 'd' * 32)
        with self.assertRaises(ValueError):
            self.reserve()  # completed campaign never reacquires its old identity

    def test_transaction_and_approved_resource_set_required(self):
        with campaign_store.Store(self.db) as store:
            with self.assertRaisesRegex(ValueError, 'transaction'):
                ownership.reserve(store, self.cid, self.resources, self.token)
            with store.db:
                store.db.execute('BEGIN IMMEDIATE')
                with self.assertRaisesRegex(ValueError, 'differ'):
                    ownership.reserve(store, self.cid, ['uart:COM8'], self.token)
                self.assertFalse(ownership.conflicts(store, self.resources))

    def test_partial_reservation_rolls_back_with_failed_admission(self):
        with self.assertRaises(RuntimeError):
            with campaign_store.Store(self.db) as store, store.db:
                store.db.execute('BEGIN IMMEDIATE')
                ownership.reserve(store, self.cid, self.resources, self.token)
                raise RuntimeError('later admission rejected')
        with campaign_store.Store(self.db, readonly=True) as store:
            self.assertFalse(ownership.conflicts(store, self.resources))

    def test_retention_drops_released_claims_but_never_active_ownership(self):
        self.reserve()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            ownership.release(store, self.cid, self.token, {'fixture_native_closed': True},
                              verify_native_completion=lambda *args: True)
        self.reserve('c' * 32, 'd' * 32)
        with campaign_store.Store(self.db) as store:
            with store.db:
                # Even a prematurely terminal projection cannot age out a real
                # unresolved claim; retention is not ownership reconciliation.
                store.db.execute("UPDATE campaigns SET status='COMPLETED',finished=1,result='PASS',hold=0")
            store.prune()
            remaining = [row['id'] for row in store.db.execute('SELECT id FROM campaigns')]
            self.assertEqual(remaining, ['c' * 32])
            self.assertFalse(store.db.execute('SELECT 1 FROM physical_resource_claims WHERE campaign_id=?',
                                             (self.cid,)).fetchone())
            self.assertEqual(len(ownership.conflicts(store, self.resources)), 2)
            self.assertEqual(store.db.execute('SELECT count FROM campaign_daily').fetchone()[0], 1)
