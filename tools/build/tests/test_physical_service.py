"""Real SQLite service boundaries; native operations replaced by strict fakes."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from tools.build import (campaign_store, campaign_supervisor, physical_actions,
                         physical_ownership, physical_service, run_history)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '.git').mkdir()
        self.db = self.root / 'runs.sqlite3'
        self.cid, self.token = 'a' * 32, 'b' * 32
        self.binding = self.root / 'binding.json'
        self.binding.write_text('{}')
        self.native = dict(root=str(self.root), output=str(self.root / 'workdir/native'),
                           plan_sha256='c' * 64, program_argv=['pinned-programmer'],
                           spec=dict(uart_port='COM7', native_python={}))
        self.resources = ['uart:COM7', 'fpga:jtag:test']
        self.approved = dict(kind='physical', id='d' * 64, campaign_id=self.cid,
            root=str(self.root), resources=self.resources, binding_path=str(self.binding),
            programmer_plan=self.native, physical_plan=dict(actions=[dict(
                id=physical_actions.PROGRAM, effects=list(physical_actions.EFFECTS),
                argv=self.native['program_argv'])], inputs={
                    str(self.binding): hashlib.sha256(self.binding.read_bytes()).hexdigest(),
                    'policy:exclusive-bench-session': hashlib.sha256(physical_actions.BENCH_POLICY.encode()).hexdigest()}))
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('INSERT INTO campaigns(id,request_id,root,status,created,preview,owner) VALUES(?,?,?,?,?,?,?)',
                (self.cid, self.cid, str(self.root), 'RUNNING', 0, json.dumps(self.approved),
                 json.dumps(campaign_supervisor.owner())))
            physical_ownership.reserve(store, self.cid, self.resources, self.token)
        self.service = physical_service.Service(self.db, self.approved, self.token)
        self.service.mode = 'execute'
        self.service.reservation = {'fixture': 'reservation'}

    def terminal(self):
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='COMPLETED',result='PASS',finished=1 WHERE id=?", (self.cid,))

    def test_cancelled_reservation_cleanup_does_not_validate_changed_program_inputs(self):
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute('INSERT INTO physical_reservations VALUES(?,?,?,?)',
                             (self.cid, self.token, json.dumps(self.service.reservation), 0))
            store.db.execute("UPDATE campaigns SET command='cancel' WHERE id=?", (self.cid,))
        self.binding.write_text('changed after preview')
        with patch.object(physical_service.fpga_program, 'validate_reserved', side_effect=AssertionError('not a programming request')), \
             patch.object(physical_service.fpga_program, 'execute') as program:
            lease = physical_service.LeaseService(self.db, self.approved).acquire(self.cid, self.resources)
            def abort(native, reservation, *, authorization, authorize, event):
                authorize(authorization, native)
                self.assertEqual(reservation, self.service.reservation)
                return {'status': 'CANCELLED'}
            with patch.object(physical_service.fpga_program, 'abort_reserved', side_effect=abort):
                self.assertEqual(lease.abort_unstarted(lambda value: None)['status'], 'CANCELLED')
            program.assert_not_called()

    def test_boundary_rejects_binding_change_and_cancelled_owner(self):
        self.service.authorize(self.token, self.native)
        self.binding.write_text('{"changed":true}')
        with self.assertRaisesRegex(ValueError, 'binding'):
            self.service.authorize(self.token, self.native)
        self.binding.write_text('{}')
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET command='cancel' WHERE id=?", (self.cid,))
        with self.assertRaisesRegex(ValueError, 'cancellation'):
            self.service.authorize(self.token, self.native)

    def test_existing_uart_guard_rejects_before_any_native_call(self):
        with campaign_store.Store(self.db) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='PREPARING' WHERE id=?", (self.cid,))
        self.service.mode = 'acquire'
        directory = self.root / 'workdir/n2l-console-owners'
        directory.mkdir(parents=True)
        (directory / 'COM7.json').write_text('another owner, never delete')
        with patch.object(physical_service.fpga_program, 'acquire') as native:
            with self.assertRaises(physical_service.physical_executor.BusyError):
                self.service.acquire(lambda event: None)
            native.assert_not_called()
        self.assertTrue((directory / 'COM7.json').exists())

    def release_fakes(self, guard):
        completion = {'closed': {'fixture': 'closed'}, 'native_exit_verified': True}
        def close(native, reservation, *, authorization, authorize, event):
            authorize(authorization, native)
            event({'kind': 'uart-close-authorized'})
            self.assertTrue(guard['present'])
            return completion
        def remove(native, reservation, supplied, *, authorization, authorize, event):
            authorize(authorization, native)
            self.assertEqual(supplied, completion)
            event({'kind': 'uart-guard-release-authorized', 'completion': supplied})
            # All mandatory results are committed BEFORE removing the last
            # cooperative guard visible to the separately managed Linux TUI.
            with campaign_store.Store(self.db, readonly=True) as store:
                self.assertEqual(store.db.execute("SELECT result FROM runs WHERE entry='physical-release'").fetchone()[0], 'PASS')
                self.assertEqual(store.db.execute('SELECT state FROM physical_resource_claims LIMIT 1').fetchone()[0], 'RELEASED')
            guard['present'] = False
            return completion
        return close, remove

    def test_release_records_closed_and_claims_before_guard_removal(self):
        self.terminal()
        guard = {'present': True}
        close, remove = self.release_fakes(guard)
        with patch.object(physical_service.fpga_program, 'close_native', side_effect=close), \
             patch.object(physical_service.fpga_program, 'release_guard', side_effect=remove):
            self.assertTrue(self.service.release())
        self.assertFalse(guard['present'])

    def test_final_history_failure_keeps_shared_guard_and_claim(self):
        self.terminal()
        guard = {'present': True}
        close, remove = self.release_fakes(guard)
        with patch.object(physical_service.fpga_program, 'close_native', side_effect=close), \
             patch.object(physical_service.fpga_program, 'release_guard', side_effect=remove), \
             patch.object(run_history.History, 'finish', side_effect=OSError('recording unavailable')):
            with self.assertRaises(OSError):
                self.service.release()
        self.assertTrue(guard['present'])
        with campaign_store.Store(self.db, readonly=True) as store:
            self.assertEqual(store.db.execute('SELECT state FROM physical_resource_claims LIMIT 1').fetchone()[0], 'RESERVED')

    def test_unknown_claim_prevents_release_even_with_old_pass(self):
        self.terminal()
        self.service.reservation = None
        self.service.quarantine('native identity no longer proven')
        with patch.object(physical_service.fpga_program, 'close_native') as native:
            with self.assertRaisesRegex(ValueError, 'ownership'):
                self.service.release()
            native.assert_not_called()

    def adapter_result(self, create_log):
        source = Path(self.native['output'])
        source.mkdir(parents=True)
        adapter = physical_service.Adapter(self.approved)
        adapter.lease = self.service
        log = self.root / 'adapter-output/tool.log'
        def execute(*args, **kwargs):
            create_log(source / 'program.log')
            return dict(status='PASS', release_deferred=True,
                        actual_program_result='PASS')
        with patch.object(physical_service.fpga_program, 'execute', side_effect=execute):
            result = adapter.execute(self.approved['physical_plan']['actions'][0],
                log_path=log, cancelled=lambda: False,
                stage=SimpleNamespace(event=lambda value: None))
        return result, log

    def test_final_burst_is_drained_including_terminal_line(self):
        payload = b'x' * (3 * 65536 + 13) + b'\nFINAL PASS\n'
        result, log = self.adapter_result(lambda path: path.write_bytes(payload))
        self.assertTrue(result.metrics['safe_terminal'])
        self.assertEqual(log.read_bytes(), payload)

    def test_fifo_log_is_recording_failure_not_blocking_read(self):
        result, _ = self.adapter_result(lambda path: os.mkfifo(path))
        self.assertFalse(result.metrics['safe_terminal'])
        self.assertTrue(result.metrics['recording_failed'])

    def test_symlink_log_is_recording_failure(self):
        target = self.root / 'outside.log'
        target.write_text('must not be read')
        result, log = self.adapter_result(lambda path: path.symlink_to(target))
        self.assertFalse(result.metrics['safe_terminal'])
        self.assertTrue(result.metrics['recording_failed'])
        self.assertEqual(log.read_bytes(), b'')
