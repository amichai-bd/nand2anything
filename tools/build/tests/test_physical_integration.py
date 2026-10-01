"""Production physical admission/service/executor over temporary SQLite.

Only the passive preview and native API boundaries are faked.
No native executable, UART, JTAG or FPGA is accessed.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

from tools.build import (campaign_store, campaign_supervisor, fpga_program,
    physical_actions, physical_admission, physical_contract, physical_service,
    physical_uart, run_history)


class PhysicalIntegrationFixture:
    """Shared setup without discoverable test methods."""
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / '.git').mkdir()
        self.database = self.root / 'history.sqlite3'
        self.cid = uuid.uuid4().hex
        self.binding = self.root / 'binding.json'
        self.binding.write_text('{"fixture": "approved image"}')
        self.native_output = self.root / 'workdir/physical-reservations' / self.cid
        argv = ['/fake/pinned-programmer', '-m', 'jtag', '-o', 'p;/fake/approved.sof@1']
        action = physical_contract.Action(physical_actions.PROGRAM, 'shared', 'wiki/tools/build/SPEC.md',
            tuple(argv), ('uart:COM7',), physical_actions.EFFECTS, 2, 'finish-active')
        facts = physical_contract.preview({action.id: action}, [action.id], campaign_id=self.cid,
            device=dict(device='fake-device', cable='fake-cable', chain='fake-chain'), images={},
            inputs={str(self.binding): hashlib.sha256(self.binding.read_bytes()).hexdigest(),
                    'policy:exclusive-bench-session': hashlib.sha256(physical_actions.BENCH_POLICY.encode()).hexdigest()},
            tools={argv[0]: '1' * 64}, ownership={'uart:COM7': 'unobserved'})
        native = dict(root=str(self.root), output=str(self.native_output), plan_sha256='fake-native-plan',
                      spec=dict(uart_port='COM7', native_python={'path': '/fake/native-python'}), program_argv=argv)
        self.approved = dict(kind='physical', root=str(self.root), campaign_id=self.cid, id=facts['digest'],
            physical_plan=facts, programmer_plan=native, binding_path=str(self.binding), revision='fake-revision',
            available=True, resources=['uart:COM7'], jobs=[dict(id=action.id, missing_prerequisites=[])])
        self.calls = []
        self.lease = None
        self.descriptor = None
        self.cancel_case = False
        self.start_patch(patch.dict(os.environ, N2A_RUN_DB=str(self.database)))
        self.start_patch(patch.object(physical_actions, 'preview', return_value=copy.deepcopy(self.approved)))
        for name in ('acquire', 'validate_reserved', 'execute', 'abort_reserved', 'close_native', 'release_guard'):
            self.start_patch(patch.object(fpga_program, name, side_effect=getattr(self, 'native_' + name)))

    def start_patch(self, value):
        value.start()
        self.addCleanup(value.stop)

    def campaign(self):
        with campaign_store.Store(self.database, readonly=True) as store:
            return campaign_store.decode(store.db.execute('SELECT * FROM campaigns WHERE id=?', (self.cid,)).fetchone())

    def claim_states(self):
        with campaign_store.Store(self.database, readonly=True) as store:
            return [row[0] for row in store.db.execute('SELECT state FROM physical_resource_claims WHERE campaign_id=?', (self.cid,))]

    def history(self):
        with run_history.History(self.database, readonly=True) as history:
            return [dict(row) for row in history.db.execute('SELECT * FROM runs ORDER BY id')]

    def native_acquire(self, approved, *, authorization, authorize, event):
        authorize(authorization, approved)
        self.assertEqual(self.campaign()['status'], 'PREPARING')
        self.assertEqual(self.claim_states(), ['RESERVED'])
        self.calls.append('acquire')
        self.native_output.mkdir(parents=True)
        self.lease = physical_uart.Lease(self.root, 'COM7', approval_id=authorization)
        self.lease.begin_native()
        proof = dict(port='COM7', token=self.lease.token, state='OPEN',
                     native_pid_start_token='123:abc:' + self.lease.token)
        self.lease.opened(proof)
        event(dict(kind='uart-open', **proof))
        self.descriptor = dict(plan_sha256=approved['plan_sha256'], output=str(self.native_output),
                               record=dict(self.lease.record), config_sha256='2' * 64)
        return copy.deepcopy(self.descriptor)

    def native_validate_reserved(self, approved, descriptor):
        self.assertEqual(descriptor, self.descriptor)
        self.lease.check()
        self.calls.append('validate')
        return approved

    def native_execute(self, approved, *, authorization, authorize, event, cancel_requested, reservation, defer_release):
        self.assertTrue(defer_release)
        self.assertFalse(cancel_requested())
        self.assertEqual(reservation, self.descriptor)
        authorize(authorization, approved)
        self.assertEqual(self.campaign()['status'], 'RUNNING')
        self.assertEqual(self.claim_states(), ['RESERVED'])
        self.calls.append('execute')
        for stage in ('identify', 'program'):
            authorize(authorization, approved)
            event(dict(kind='stage-start', stage=stage))
            (self.native_output / (stage + '.log')).write_text(stage + ': fake success\n')
            event(dict(kind='stage-finish', stage=stage, returncode=0, actual_result='PASS'))
        result = dict(status='PASS', actual_program_result='PASS', hold=True, release_deferred=True)
        event(dict(kind='programmer-result', **result))
        return result

    def native_abort_reserved(self, approved, reservation, *, authorization, authorize, event):
        authorize(authorization, approved)  # Real service must allow cancel despite binding drift.
        self.assertEqual(reservation, self.descriptor)
        self.assertEqual(self.campaign()['command'], 'cancel')
        self.assertNotIn('execute', self.calls)
        self.calls.append('abort')
        result = dict(status='CANCELLED', actual_program_result='NOT_STARTED', hold=True, release_deferred=True)
        event(dict(kind='programmer-result', **result))
        return result

    def native_close_native(self, approved, reservation, *, authorization, authorize, event):
        authorize(authorization, approved)
        self.assertEqual(reservation, self.descriptor)
        self.assertEqual(self.campaign()['status'], 'COMPLETED')
        self.assertEqual(self.claim_states(), ['RESERVED'])
        rows = self.history()
        self.assertEqual([row['entry'] for row in rows if row['finished'] is None], ['physical-release'])
        self.assertTrue(self.lease.path.exists())
        with campaign_store.Store(self.database, readonly=True) as store:
            job = store.db.execute('SELECT * FROM campaign_jobs WHERE campaign_id=?', (self.cid,)).fetchone()
            self.assertEqual(job['status'], 'CANCELLED' if self.cancel_case else 'PASS')
            self.assertIsNotNone(job['outcome'])
        self.assertTrue((self.root / 'workdir/campaigns' / self.cid / 'summary.json').exists())
        self.calls.append('close-native')
        completion = dict(closed=dict(port='COM7', token=self.lease.token, state='CLOSED',
            native_pid_start_token=self.lease.record['native_pid_start_token']), native_exit_verified=True)
        event(dict(kind='uart-close-authorized'))
        return completion

    def native_release_guard(self, approved, reservation, completion, *, authorization, authorize, event):
        authorize(authorization, approved)
        self.assertEqual(self.claim_states(), ['RESERVED'])
        self.assertTrue(self.lease.path.exists())
        event(dict(kind='uart-guard-release-authorized', completion=completion))
        # Production callback must commit release history and SQL claims BEFORE
        # the fake native boundary removes the real shared temporary guard.
        self.assertEqual(self.claim_states(), ['RELEASED'])
        self.assertTrue(all(row['finished'] is not None for row in self.history()))
        release = next(row for row in self.history() if row['entry'] == 'physical-release')
        self.assertEqual(release['result'], 'PASS')
        self.assertIn('native-closed', [item['kind'] for item in json.loads(release['metadata'])['events']])
        self.calls.append('release-guard')
        self.lease.release(completion['closed'], verify_native_exit=lambda _: True)
        return completion

    def admit_and_dispatch(self, cancel=False):
        self.assertTrue(physical_actions.actions()[0]['available'])  # Approval is still mandatory.
        cid = physical_admission.submit(self.approved, uuid.uuid4().hex, service_factory=physical_service.Service)
        self.assertEqual(cid, self.cid)
        self.assertEqual(self.campaign()['status'], 'QUEUED')
        self.assertEqual(physical_admission.read_reservation(self.database, cid)['descriptor'], self.descriptor)
        if cancel:
            self.cancel_case = True
            self.binding.write_text('{"fixture": "changed after launch"}')
        # Reproduce the dispatcher's ownership handoff; run_campaign routes to
        # the real physical executor/LeaseService/Adapter, not injected stand-ins.
        with campaign_store.Store(self.database) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='RUNNING',owner=?,started=?,command=? WHERE id=? AND status='QUEUED'",
                (json.dumps(campaign_supervisor.owner()), time.time(), 'cancel' if cancel else None, cid))
        return campaign_supervisor.run_campaign(self.database, cid)


class PhysicalIntegrationTests(PhysicalIntegrationFixture, unittest.TestCase):
    def test_production_service_pass_records_before_native_close_and_guard_release(self):
        report = self.admit_and_dispatch()
        self.assertEqual(report['returncode'], 0, report)
        self.assertEqual((self.campaign()['result'], self.campaign()['hold']), ('PASS', 0))
        self.assertEqual(self.calls.count('acquire'), 1)
        self.assertEqual(self.calls.count('execute'), 1)
        self.assertEqual(self.calls[-2:], ['close-native', 'release-guard'])
        self.assertNotIn('abort', self.calls)
        self.assertFalse(self.lease.path.exists())
        self.assertTrue(all(row['result'] == 'PASS' for row in self.history()))
        self.assertEqual({row['entry'] for row in self.history()},
                         {'physical-acquire', 'physical-campaign', physical_actions.PROGRAM, 'physical-release'})
        with campaign_store.Store(self.database, readonly=True) as store:
            outcome = json.loads(store.db.execute('SELECT outcome FROM campaign_jobs WHERE campaign_id=?',
                                                  (self.cid,)).fetchone()[0])
        self.assertEqual(outcome['metrics']['actual_result'], 'PASS')
        job_output = self.root / 'workdir/campaigns' / self.cid / hashlib.sha256(physical_actions.PROGRAM.encode()).hexdigest()[:20]
        self.assertEqual((job_output / 'tool.log').read_text(), 'identify: fake success\nprogram: fake success\n')
        with run_history.History(self.database, readonly=True) as history:
            self.assertEqual([row[0] for row in history.db.execute('SELECT result FROM steps')], ['PASS', 'PASS'])

    def test_queued_cancel_after_binding_drift_aborts_only_and_releases_after_records(self):
        report = self.admit_and_dispatch(cancel=True)
        self.assertEqual(report['returncode'], 75, report)
        self.assertEqual((self.campaign()['status'], self.campaign()['hold']), ('COMPLETED', 0), report)
        self.assertEqual(self.calls, ['acquire', 'validate', 'abort', 'close-native', 'release-guard'])
        self.assertFalse(self.lease.path.exists())
        self.assertEqual(self.claim_states(), ['RELEASED'])
        with run_history.History(self.database, readonly=True) as history:
            self.assertEqual(history.db.execute('SELECT count(*) FROM steps').fetchone()[0], 0)
        self.assertFalse((self.native_output / 'identify.log').exists())
        self.assertFalse((self.native_output / 'program.log').exists())


if __name__ == '__main__':
    unittest.main()
