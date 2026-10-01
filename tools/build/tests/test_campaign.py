"""Bounded fake execution proves persistent admission, drift and stop semantics."""
from dataclasses import asdict
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
import subprocess
import signal
import tempfile
import threading
import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from tools.build import campaign_client as client, campaign_store, campaign_supervisor as supervisor
from tools.build import regression, run_history
from tools.build import process_worker


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / 'history.sqlite3'
        self.env = patch.dict(os.environ, N2A_RUN_DB=str(self.db))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.entries = [regression.Entry('check:one', 'infra', None, (sys.executable, '-c', 'pass'), 2, stage='test'),
                        regression.Entry('check:two', 'infra', None, (sys.executable, '-c', 'pass'), 2,
                                         dependencies=('check:one',), stage='test')]
        self.plan = dict(id='approved', campaign_id=uuid.uuid4().hex, root=str(self.root), python=sys.executable,
                         selection=dict(entry_ids=['check:two'], areas=[], levels=[]),
                         jobs=[dict(id=e.id, definition=asdict(e), missing_prerequisites=[]) for e in self.entries])

    def submit(self, key='request'):
        if key != 'request':
            self.plan = self.plan | dict(campaign_id=uuid.uuid4().hex)
        with patch.object(client, '_repreview', return_value=self.plan), patch.object(client, '_launch'):
            return client.submit(self.plan, request_id=key)

    def test_passive_read_does_not_create_database(self):
        self.assertEqual(client.campaigns(self.root), [])
        self.assertFalse(self.db.exists())

    def test_physical_dispatch_uses_registered_executor_not_regression(self):
        from tools.build import physical_executor, physical_service
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            physical = self.plan | dict(kind='physical', resources=['uart:COM7'])
            store.db.execute('UPDATE campaigns SET preview=? WHERE id=?', (json.dumps(physical), cid))
        with patch.object(physical_executor, 'run', return_value={'fixture': 'physical'}) as execute, \
             patch.object(supervisor.regression, 'run', side_effect=AssertionError('not an automated regression')):
            self.assertEqual(supervisor.run_campaign(self.db, cid), {'fixture': 'physical'})
        self.assertIs(execute.call_args.kwargs['adapter_factory'], physical_service.Adapter)
        self.assertIsInstance(execute.call_args.kwargs['lease_service'], physical_service.LeaseService)

    def test_physical_retry_requires_separate_new_launch(self):
        with patch.object(client, 'detail', return_value={'preview': {'kind': 'physical'}}):
            with self.assertRaisesRegex(ValueError, 'no automatic retry'):
                client.retry_failed(self.root, 'fixture')

    def test_physical_queued_cancel_stays_dispatchable_for_native_cleanup(self):
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('UPDATE campaigns SET preview=? WHERE id=?',
                             (json.dumps(self.plan | dict(kind='physical')), cid))
        with patch.object(client, '_launch') as launch:
            client.control(self.root, cid, 'cancel')
        launch.assert_called_once_with(str(self.root), sys.executable)
        with campaign_store.Store(self.db, readonly=True) as store:
            row = store.db.execute('SELECT status,command FROM campaigns WHERE id=?', (cid,)).fetchone()
        self.assertEqual(tuple(row), ('QUEUED', 'cancel'))

    def test_generic_manual_recovery_cannot_clear_physical_hold(self):
        audit = {key: 'explicit inspection details' for key in
                 ('reviewer', 'process_inspection', 'resource_inspection', 'receipt_inspection')}
        with patch.object(client, 'detail', return_value={'preview': {'kind': 'physical'}}):
            with self.assertRaisesRegex(ValueError, 'native identity'):
                client.manual_resolve(self.root, 'fixture', audit)

    def test_paused_physical_cancel_dispatches_without_programming_repreview(self):
        cid = self.submit()
        python = str(Path(sys.executable).resolve())
        physical = self.plan | dict(kind='physical', resources=['uart:COM7'], environment={}, python=python,
            physical_plan=dict(tools={python: hashlib.sha256(Path(python).read_bytes()).hexdigest()}))
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='PAUSED',preview=? WHERE id=?", (json.dumps(physical), cid))
        with patch.object(client, '_launch') as restart:
            client.control(self.root, cid, 'cancel')
        restart.assert_called_once()
        def completed(*args, **kwargs):
            self.assertEqual(args[0][-1], cid)
            def wait():
                with campaign_store.Store(self.db) as store, store.db:
                    self.assertEqual(store.db.execute('SELECT command FROM campaigns WHERE id=?', (cid,)).fetchone()[0], 'cancel')
                    store.db.execute("UPDATE campaigns SET status='COMPLETED',result='INCOMPLETE' WHERE id=?", (cid,))
                return 0
            return SimpleNamespace(wait=wait)
        with patch.object(client, '_repreview', side_effect=AssertionError('image drift cannot block close-only dispatch')), \
             patch.object(supervisor, 'external_conflicts', return_value=[]), \
             patch.object(supervisor.subprocess, 'Popen', side_effect=completed) as dispatch:
            supervisor.serve(self.db)
        self.assertEqual(dispatch.call_count, 1)

    def test_physical_facade_only_launches_admitted_queue(self):
        from tools.build import physical_admission, physical_service
        cid = self.submit()
        with patch.object(physical_admission, 'submit', return_value=cid) as admit, \
             patch.object(client, '_launch') as launch:
            result = client.CampaignClient(self.root).physical_submit(self.plan, request_id='physical-request')
            self.assertEqual(result, cid)
            self.assertIs(admit.call_args.kwargs['service_factory'], physical_service.Service)
            launch.assert_called_once_with(self.root, self.plan['python'])
            with campaign_store.Store(self.db) as store, store.db:
                store.db.execute("UPDATE campaigns SET status='REJECTED' WHERE id=?", (cid,))
            launch.reset_mock()
            client.CampaignClient(self.root).physical_submit(self.plan, request_id='physical-request')
            launch.assert_not_called()

    def test_physical_quarantine_does_not_prevent_independent_cpu_campaign(self):
        held = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            physical = self.plan | dict(kind='physical', resources=['uart:COM7'])
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED',result='UNKNOWN',hold=1,preview=? WHERE id=?",
                             (json.dumps(physical), held))
        queued = self.submit('cpu-after-physical-unknown')
        fresh = self.plan | dict(environment={}, python=sys.executable)
        def completed(*args, **kwargs):
            self.assertEqual(args[0][-1], queued)
            def wait():
                with campaign_store.Store(self.db) as store, store.db:
                    store.db.execute("UPDATE campaigns SET status='COMPLETED',result='PASS' WHERE id=?", (queued,))
                return 0
            return SimpleNamespace(wait=wait)
        with patch.object(client, '_repreview', return_value=fresh), \
             patch.object(supervisor, 'external_conflicts', return_value=[]), \
             patch.object(supervisor.subprocess, 'Popen', side_effect=completed) as launch:
            supervisor.serve(self.db)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(client.detail(self.root, queued)['result'], 'PASS')
        old = client.detail(self.root, held)
        self.assertEqual((old['status'], old['result'], old['hold']), ('INTERRUPTED', 'UNKNOWN', 1))

    def test_unfinished_physical_record_conflicts_only_with_declared_resources(self):
        with campaign_store.Store(self.db) as store:
            run = store.start('physical-program', 'physical', 'fixture',
                              metadata=dict(kind='physical', resources=['uart:COM7']))
            with patch.object(supervisor.process_worker, 'processes', return_value={}):
                self.assertEqual(supervisor.external_conflicts(store), [])
                self.assertEqual(supervisor.external_conflicts(store, frozenset(('uart:COM7',))),
                                 [f'unfinished recorded run {run}'])
            self.assertIsNone(store.db.execute('SELECT finished FROM runs WHERE id=?', (run,)).fetchone()[0])

    def test_duplicate_client_admission_and_queued_cancel(self):
        cid = self.submit()
        self.assertEqual(cid, self.submit())
        self.assertEqual(len(client.campaigns(self.root)), 1)
        client.control(self.root, cid, 'cancel')
        detail = client.detail(self.root, cid)
        self.assertEqual(detail['status'], 'CANCELLED')
        self.assertEqual([job['status'] for job in detail['jobs']], ['CANCELLED', 'CANCELLED'])

    def test_definition_drift_pauses_without_execution_and_persists(self):
        cid = self.submit()
        with patch.object(client, '_repreview', return_value=self.plan | dict(id='changed')), patch.object(supervisor.subprocess, 'Popen') as launch:
            supervisor.serve(self.db)
            launch.assert_not_called()
        self.assertEqual(client.detail(self.root, cid)['status'], 'PAUSED')
        supervisor.serve(self.db)
        self.assertEqual(client.detail(self.root, cid)['status'], 'PAUSED')

    def test_reapproval_cannot_resurrect_concurrent_cancellation(self):
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='PAUSED' WHERE id=?", (cid,))
        real_store = campaign_store.Store
        wrapped = False
        class Connection:
            def __init__(inner, db):
                inner.db = db
            def __getattr__(inner, name):
                return getattr(inner.db, name)
            def __enter__(inner):
                return inner.db.__enter__()
            def __exit__(inner, *args):
                return inner.db.__exit__(*args)
            def execute(inner, sql, *args):
                cursor = inner.db.execute(sql, *args)
                if sql.startswith('SELECT status,root,preview'):
                    stale = cursor.fetchone()
                    client.control(self.root, cid, 'cancel')
                    return SimpleNamespace(fetchone=lambda: stale)
                return cursor
        def open_store(*args, **kwargs):
            nonlocal wrapped
            store = real_store(*args, **kwargs)
            if not wrapped:
                wrapped = True
                store.db = Connection(store.db)
            return store
        with patch.object(campaign_store, 'Store', side_effect=open_store), \
             patch.object(client, '_repreview', return_value=self.plan), \
             patch.object(client, '_launch') as launch:
            with self.assertRaisesRegex(ValueError, 'campaign changed'):
                client.approve(self.root, cid, self.plan)
            launch.assert_not_called()
        result = client.detail(self.root, cid)
        self.assertEqual(result['status'], 'CANCELLED')
        self.assertTrue(all(job['status'] == 'CANCELLED' for job in result['jobs']))

    def test_crash_is_unknown_and_blocks_queue_without_replay(self):
        first = self.submit()
        self.submit('later')
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='RUNNING',owner=? WHERE id=?", (json.dumps(dict(pid=0,start=0,boot='dead')), first))
            store.db.execute("UPDATE campaign_jobs SET status='RUNNING' WHERE campaign_id=?", (first,))
        self.assertEqual(client.detail(self.root, first)['result'], 'UNKNOWN')
        with patch.object(supervisor.subprocess, 'Popen') as launch:
            supervisor.serve(self.db)
            launch.assert_not_called()
        self.assertTrue(client.detail(self.root, first)['hold'])
        with self.assertRaisesRegex(ValueError, 'no failed'):
            client.retry_failed(self.root, first)

    def test_success_failure_dependency_skip_and_receipts(self):
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='RUNNING',owner=? WHERE id=?", (json.dumps(supervisor.owner()), cid))
        def recorded(root, entry, metadata, action, **kwargs):
            return action()
        with patch.object(run_history, 'record_action', side_effect=recorded), patch.object(supervisor.regress, 'execute', return_value=regression.Outcome('FAIL', .1, 'intentional failure')) as execute:
            supervisor.run_campaign(self.db, cid)
        self.assertEqual(execute.call_count, 1)
        detail = client.detail(self.root, cid)
        self.assertEqual([j['status'] for j in detail['jobs']], ['FAIL', 'SKIPPED'])
        self.assertEqual(detail['result'], 'INCOMPLETE')
        self.assertTrue((self.root / 'workdir/campaigns' / cid / 'summary.json').exists())

    def test_stop_after_does_not_cancel_active(self):
        first_started, stop = threading.Event(), threading.Event()
        entries = [regression.Entry(str(i), 'infra', None, ('fake',), 2, workers=8) for i in range(3)]
        def execute(entry, cancelled):
            first_started.set()
            stop.set()
            self.assertFalse(cancelled())
            return regression.Outcome('PASS', .01)
        report = regression.run(entries, execute, stop_after=stop.is_set)
        self.assertEqual([o.result for o in report['outcomes'].values()].count('PASS'), 1)
        self.assertEqual([o.result for o in report['outcomes'].values()].count('CANCELLED'), 2)

    def test_log_isolation_bounds_missing_and_escape_sanitization(self):
        cid = self.submit()
        missing = client.read_log(self.root, cid, 'check:one')
        self.assertFalse(missing['available'])
        detail = client.detail(self.root, cid)
        log = Path(detail['jobs'][0]['log_path'])
        log.parent.mkdir(parents=True)
        log.write_bytes(b'one\x1b[31m\x00\n')
        self.assertEqual(client.read_log(self.root, cid, 'check:one')['text'], 'one\n')
        self.assertFalse(client.read_log(self.root, cid, 'check:two')['available'])
        with self.assertRaises(ValueError):
            client.read_log(self.root, cid, 'check:one', limit=65537)
        log.unlink()
        log.symlink_to(self.db)
        with self.assertRaises(ValueError):
            client.read_log(self.root, cid, 'check:one')

    def test_fifo_log_refused_without_blocking(self):
        cid = self.submit()
        path = Path(client.detail(self.root, cid)['jobs'][0]['log_path'])
        path.parent.mkdir(parents=True)
        os.mkfifo(path)
        with self.assertRaisesRegex(ValueError, 'regular file'):
            client.read_log(self.root, cid, 'check:one')

    def test_log_control_payloads_and_unicode_at_every_chunk_boundary(self):
        cid = self.submit()
        log = Path(client.detail(self.root, cid)['jobs'][0]['log_path'])
        log.parent.mkdir(parents=True)
        for control in ('\x1b]0;title\x1b\\', '\x1b]title\x07',
                        '\x1bPprivate\x1b\\', '\x1bXprivate\x1b\\',
                        '\x1b^private\x1b\\', '\x1b_private\x1b\\',
                        '\x1b[31m', '\x1b(B', '\x9dtitle\x9c',
                        '\x90private\x9c', '\x9b31m'):
            raw = ('before café ' + control + 'actual result PASS 🚀\n').encode()
            log.write_bytes(raw)
            self.assertEqual(client.read_log(self.root, cid, 'check:one')['text'],
                             'before café actual result PASS 🚀\n')
            for split in range(1, len(raw)):
                with self.subTest(control=repr(control), split=split):
                    first = client.read_log(self.root, cid, 'check:one', limit=split)
                    second = client.read_log(self.root, cid, 'check:one',
                                             first['next_offset'], state=first['state'])
                    self.assertEqual(first['text'] + second['text'],
                                     'before café actual result PASS 🚀\n')
                    self.assertEqual(second['next_offset'], len(raw))

    def test_log_unterminated_payload_carries_constant_state_and_recovers(self):
        state, output = None, ''
        # Feed bytewise, including the two-byte string terminator and UTF-8.
        for byte in b'prefix\x1b]title\x1b\\caf\xc3\xa9\n':
            text, state = client._clean_log(bytes([byte]), state)
            output += text
        self.assertEqual(output, 'prefixcafé\n')
        _, state = client._clean_log(b'\x1bP')
        for _ in range(16):
            text, state = client._clean_log(b'x' * 65536, state)
            self.assertEqual(text, '')
            self.assertEqual(state, dict(mode='string', utf8=''))
        text, state = client._clean_log(b'\x1b\\PASS\n', state)
        self.assertEqual(text, 'PASS\n')
        self.assertEqual(state, dict(mode='text', utf8=''))
        for invalid in ({}, {'mode': 'bad', 'utf8': ''},
                        {'mode': 'text', 'utf8': 'ff'},
                        {'mode': 'text', 'utf8': '61'},
                        {'mode': 'text', 'utf8': 'f0908080'},
                        {'mode': 'text', 'utf8': 'e2', 'payload': 'x'}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                client._clean_log(b'', invalid)

    def test_preview_has_dependency_closure_and_stable_selection(self):
        discovered = dict(entries=[dict(id=e.id, kind='check', stages=['test']) for e in self.entries])
        with patch.object(client.regress, 'load', return_value=(self.entries, discovered, {})), \
             patch.object(run_history, 'revision', return_value='fixture'), \
             patch.object(client.subprocess, 'run', return_value=subprocess.CompletedProcess([],0,b'',b'')):
            first = client.preview(self.root, ['check:two'])
            second = client.preview(self.root, ['check:two', 'check:two'])
        self.assertEqual(first['selection_digest'], second['selection_digest'])
        self.assertNotEqual(first['campaign_id'], second['campaign_id'])
        self.assertEqual([job['id'] for job in first['jobs']], ['check:one', 'check:two'])
        self.assertTrue(first['jobs'][0]['dependency_only'])
        self.assertFalse(self.db.exists())

    def test_database_unavailable_refuses_detached_launch(self):
        self.db.mkdir()
        with patch.object(client, '_repreview', return_value=self.plan), patch.object(client, '_launch') as launch:
            with self.assertRaises(run_history.sqlite3.Error):
                client.submit(self.plan)
            launch.assert_not_called()

    def test_manual_resolution_refuses_live_owned_identity(self):
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED',hold=1,result='UNKNOWN' WHERE id=?", (cid,))
        audit = {key: 'inspected independently with retained process evidence' for key in
                 ('reviewer', 'process_inspection', 'resource_inspection', 'receipt_inspection')}
        job = client.detail(self.root, cid)['jobs'][0]
        path = Path(job['log_path']).parent / 'ownership.json'
        path.parent.mkdir(parents=True)
        identity = supervisor.owner()
        path.write_text(json.dumps(dict(boot=identity['boot'], owned={identity['pid']:identity['start']})))
        with self.assertRaisesRegex(ValueError, 'still alive'):
            client.manual_resolve(self.root, cid, audit)
        self.assertTrue(client.detail(self.root, cid)['hold'])
        path.write_text(json.dumps(dict(boot='previous-boot', owned={})))
        client.manual_resolve(self.root, cid, audit)
        self.assertFalse(client.detail(self.root, cid)['hold'])
        self.assertEqual(client.detail(self.root, cid)['result'], 'UNKNOWN')
        with campaign_store.Store(self.db, readonly=True) as store:
            self.assertEqual(store.db.execute('SELECT count(*) FROM campaign_resolutions').fetchone()[0], 1)

    def test_retention_rollup_is_idempotent_and_keeps_unknown(self):
        terminal = self.submit()
        unknown = self.submit('unknown')
        old = time.time() - 91*86400
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='COMPLETED',started=?,finished=?,result='PASS' WHERE id=?",
                             (old-1,old,terminal))
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED',started=?,finished=?,result='UNKNOWN',hold=1 WHERE id=?",
                             (old-1,old,unknown))
        with run_history.History(self.db) as store:
            store.prune()
            store.prune()
            self.assertEqual(store.db.execute('SELECT count,total FROM campaign_daily').fetchone()[:], (1,1.0))
            self.assertEqual(store.db.execute('SELECT id FROM campaigns').fetchone()[0],unknown)

    def test_detached_job_survives_client_exit_and_reconnects(self):
        # A tiny independent git fixture supplies provenance; no product tools.
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True, timeout=5)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Fixture', '-c',
                        'user.email=fixture@example.invalid', 'commit', '--allow-empty', '-qm', 'fixture'],
                       check=True, timeout=5)
        entry = regression.Entry('check:quiet', 'infra', None,
            (sys.executable, '-c', 'import time; print("started",flush=True); time.sleep(.3); print("done")'), 3, stage='test')
        self.plan['jobs'] = [dict(id=entry.id, definition=asdict(entry), missing_prerequisites=[])]
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='RUNNING',owner=?,started=? WHERE id=?",
                             (json.dumps(supervisor.owner()),time.time(),cid))
        env = os.environ.copy()
        env['PYTHONPATH'] = str(Path(__file__).resolve().parents[3])
        launcher = subprocess.run([sys.executable, '-B', '-c',
            'import subprocess,sys; p=subprocess.Popen([sys.executable,"-B","-m","tools.build.campaign_supervisor",'
            '"--database",sys.argv[1],"--campaign",sys.argv[2]],stdin=subprocess.DEVNULL,'
            'stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True); print(p.pid)',
            str(self.db),cid], cwd=self.root, env=env, capture_output=True, text=True, check=True, timeout=5)
        self.assertGreater(int(launcher.stdout),0)
        for _ in range(100):
            state = client.detail(self.root,cid)
            if state['status'] == 'COMPLETED':
                break
            time.sleep(.05)
        self.assertEqual(state['result'],'PASS',state)
        self.assertEqual(client.read_log(self.root,cid,entry.id)['text'],'started\ndone\n')

    def test_launch_failure_retry_ensures_dispatcher_without_duplicate_jobs(self):
        with patch.object(client, '_repreview', return_value=self.plan), patch.object(client, '_launch', side_effect=OSError('fixture failure')):
            with self.assertRaises(OSError):
                client.submit(self.plan, request_id='request')
        with patch.object(client, '_repreview', return_value=self.plan), patch.object(client, '_launch') as launch:
            cid = client.submit(self.plan, request_id='request')
            launch.assert_called_once()
        self.assertEqual(len(client.campaigns(self.root)),1)
        self.assertEqual(client.detail(self.root,cid)['total'],2)

    def test_interruption_fences_admission_and_cannot_clear_hold(self):
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED',hold=1,result='UNKNOWN',owner=? WHERE id=?",
                             (json.dumps(supervisor.owner()),cid))
        with patch.object(run_history,'record_action',side_effect=lambda root,entry,metadata,action,**kw: action()), \
             patch.object(supervisor.regress,'execute') as execute:
            supervisor.run_campaign(self.db,cid)
            execute.assert_not_called()
        final = client.detail(self.root,cid)
        self.assertEqual(final['status'],'INTERRUPTED')
        self.assertEqual(final['result'],'UNKNOWN')
        self.assertTrue(final['hold'])

    def test_external_resolution_preserves_original_and_removes_exact_conflict(self):
        audit = {key:'independent inspection of the exact original operation' for key in
                 ('reviewer','process_inspection','resource_inspection','receipt_inspection')}
        with campaign_store.Store(self.db) as store:
            rid = store.start('external-fixture','unknown','revision')
            before = dict(store.db.execute('SELECT * FROM runs WHERE id=?',(rid,)).fetchone())
        client.resolve_external_run(self.root,rid,audit)
        with campaign_store.Store(self.db,readonly=True) as store:
            self.assertEqual(before,dict(store.db.execute('SELECT * FROM runs WHERE id=?',(rid,)).fetchone()))
            self.assertNotIn(f'unfinished recorded run {rid}',supervisor.external_conflicts(store))

    def test_adapter_recorder_failure_holds_later_campaign_despite_writable_projection(self):
        for result, metrics in (('RECORDING_ERROR', {'actual_result': 'PASS'}),
                                ('PASS', {'recording_failed': True})):
            with self.subTest(result=result):
                cid = self.submit('broken-' + result)
                queued = self.submit('later-' + result)
                with campaign_store.Store(self.db) as store, store.db:
                    store.db.execute("UPDATE campaigns SET status='RUNNING',owner=? WHERE id=?",
                                     (json.dumps(supervisor.owner()), cid))
                # Adapter failure is transient: all later live-state/history
                # projection writes succeed, but cannot recover its lost finish.
                outcome = regression.Outcome(result, .1, 'tool PASS; adapter finish recording failed', metrics)
                with patch.object(run_history, 'record_action',
                                  side_effect=lambda root, entry, metadata, action, **kw: action()), \
                     patch.object(supervisor.regress, 'execute', return_value=outcome) as execute:
                    supervisor.run_campaign(self.db, cid)
                    self.assertEqual(execute.call_count, 1)
                state = client.detail(self.root, cid)
                self.assertEqual(state['status'], 'INTERRUPTED')
                self.assertTrue(state['hold'])
                self.assertIsNotNone(state['recording_error'])
                job = state['jobs'][0]
                self.assertEqual(job['status'], 'RECORDING_ERROR')
                self.assertEqual(job['outcome']['metrics']['actual_result'], 'PASS')
                output = self.root / 'workdir/campaigns' / cid
                receipt = json.loads((output / (client._hash(job['id']) + '.outcome.json')).read_text())
                self.assertEqual(receipt['metrics']['actual_result'], 'PASS')
                self.assertIsNotNone(json.loads((output / 'summary.json').read_text())['recording_error'])
                with patch.object(supervisor.subprocess, 'Popen') as launch:
                    supervisor.serve(self.db)
                    launch.assert_not_called()
                self.assertEqual(client.detail(self.root, queued)['status'], 'QUEUED')

    def test_projection_failure_keeps_nested_actual_result(self):
        cid = self.submit()
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='RUNNING',owner=? WHERE id=?",
                             (json.dumps(supervisor.owner()), cid))
        fail_projection = False
        real_store = campaign_store.Store
        def open_store(path, **kwargs):
            nonlocal fail_projection
            if fail_projection and not kwargs.get('readonly'):
                fail_projection = False
                raise run_history.sqlite3.OperationalError('transient projection write failure')
            return real_store(path, **kwargs)
        def execute(*args):
            nonlocal fail_projection
            fail_projection = True
            return regression.Outcome('RECORDING_ERROR', .1, 'adapter recorder failed', {'actual_result': 'PASS'})
        with patch.object(run_history, 'record_action',
                          side_effect=lambda root, entry, metadata, action, **kw: action()), \
             patch.object(supervisor.regress, 'execute', side_effect=execute), \
             patch.object(campaign_store, 'Store', side_effect=open_store):
            supervisor.run_campaign(self.db, cid)
        state = client.detail(self.root, cid)
        self.assertTrue(state['hold'])
        self.assertEqual(state['jobs'][0]['outcome']['metrics']['actual_result'], 'PASS')

    def test_real_dispatcher_death_retains_unknown_while_owned_job_survives(self):
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True, timeout=5)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Fixture', '-c',
                        'user.email=fixture@example.invalid', 'commit', '--allow-empty', '-qm', 'fixture'],
                       check=True, timeout=5)
        first = regression.Entry('check:survivor', 'infra', None,
            (sys.executable, '-c', 'import os,time; print(os.getpid(),flush=True); time.sleep(2); print("finished")'),
            4, workers=8, stage='test')
        second = regression.Entry('check:never-admit', 'infra', None,
            (sys.executable, '-c', 'raise AssertionError("admitted after dispatcher death")'),
            2, dependencies=(first.id,), stage='test')
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[3]))
        self.plan['jobs'] = [dict(id=e.id, definition=asdict(e), missing_prerequisites=[]) for e in (first, second)]
        self.plan['environment'] = env
        cid = self.submit()
        queued = self.submit('queued-after-crash')
        output = self.root / 'workdir/campaigns' / cid
        first_output = output / hashlib.sha256(first.id.encode()).hexdigest()[:20]
        second_output = output / hashlib.sha256(second.id.encode()).hexdigest()[:20]
        # Only fixture admission discovery is substituted. Dispatcher locking,
        # subprocess launch, ownership, adapter execution and recording are real.
        code = ('import sys; from pathlib import Path; from unittest.mock import patch; '
                'from tools.build import campaign_client as c,campaign_supervisor as s; '
                'exec("with patch.object(c, \'_repreview\', side_effect=lambda approved, **kw: approved), "'
                '"patch.object(s, \'external_conflicts\', return_value=[]):\\n s.serve(Path(sys.argv[1]))")')
        command = [sys.executable, '-B', '-c', code, str(self.db)]
        # Adopt and reap this fixture's orphan executor, avoiding zombie leakage.
        libc = ctypes.CDLL(None, use_errno=True)
        previous = ctypes.c_int()
        self.assertEqual(libc.prctl(37, ctypes.byref(previous), 0, 0, 0), 0)
        self.assertEqual(libc.prctl(36, 1, 0, 0, 0), 0)
        owned = {}
        dispatcher = None
        try:
            with (self.root / 'dispatcher.log').open('wb') as log:
                dispatcher = subprocess.Popen(command, cwd=self.root, env=env,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            row = process_worker.processes()[dispatcher.pid]
            owned[dispatcher.pid] = row[1]
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if (first_output / 'tool.log').exists() and (first_output / 'tool.log').stat().st_size:
                    record = json.loads((first_output / 'ownership.json').read_text())
                    tool_pid = int((first_output / 'tool.log').read_text().splitlines()[0])
                    if str(tool_pid) in record['owned']:
                        break
                time.sleep(.01)
            else:
                self.fail('fake job did not start: ' + (self.root / 'dispatcher.log').read_text())
            owned.update({int(pid): start for pid, start in record['owned'].items()})
            executor = json.loads((output / 'executor.json').read_text())
            owned[executor['pid']] = executor['start']
            process_worker.signal_identity(dispatcher.pid, owned[dispatcher.pid], signal.SIGKILL)
            dispatcher.wait(timeout=2)
            self.assertTrue(supervisor.alive(executor))
            self.assertEqual(process_worker.processes()[tool_pid][1], owned[tool_pid])
            observed = client.detail(self.root, cid)
            self.assertEqual((observed['status'], observed['result'], observed['hold']), ('INTERRUPTED', 'UNKNOWN', 1))
            # Replacement dispatcher may record interruption, but may not adopt,
            # replay, cancel the survivor, or admit the next queued campaign.
            subprocess.run(command, cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, check=True, timeout=3)
            self.assertTrue(supervisor.alive(executor))
            deadline = time.monotonic() + 6
            while supervisor.alive(executor) and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertFalse(supervisor.alive(executor), 'orphan executor did not finish bounded owned cleanup')
            final = client.detail(self.root, cid)
            self.assertEqual((final['status'], final['result'], final['hold']), ('INTERRUPTED', 'UNKNOWN', 1))
            self.assertEqual(client.detail(self.root, queued)['status'], 'QUEUED')
            self.assertFalse(second_output.exists())
            self.assertEqual((first_output / 'tool.log').read_text().splitlines(), [str(tool_pid), 'finished'])
            self.assertEqual(json.loads((first_output / 'result.json').read_text())['result'], 'PASS')
            self.assertEqual(json.loads((first_output / 'result.json').read_text())['leftover_owned'], {})
        finally:
            # Signals are bounded to identities captured from our own dispatcher
            # and its worker/executor receipts, including assertion failure paths.
            for receipt in output.glob('*/ownership.json'):
                record = json.loads(receipt.read_text())
                owned.update({int(pid): start for pid, start in record['owned'].items()})
            if (output / 'executor.json').exists():
                executor = json.loads((output / 'executor.json').read_text())
                owned[executor['pid']] = executor['start']
            for pid, start in owned.items():
                row = process_worker.processes().get(pid)
                if row and row[1] == start and row[2] != 'Z':
                    process_worker.signal_identity(pid, start, signal.SIGKILL)
            if dispatcher is not None:
                dispatcher.wait(timeout=2)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                for pid in owned:
                    try:
                        os.waitpid(pid, os.WNOHANG)
                    except ChildProcessError:
                        pass
                table = process_worker.processes()
                if not any(pid in table and table[pid][1] == start for pid, start in owned.items()):
                    break
                time.sleep(.01)
            self.assertEqual(libc.prctl(36, previous.value, 0, 0, 0), 0)
            self.assertFalse(any(pid in table and table[pid][1] == start for pid, start in owned.items()),
                             'test-owned process survived identity-verified cleanup')


if __name__ == '__main__':
    unittest.main()
