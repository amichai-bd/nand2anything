"""Fake Win32 refusal through real guardian/client/service/admission recording."""
import ctypes
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest
import uuid

from tools.build import (fpga_program as fpga, fpga_program_guardian as guardian,
    fpga_program_native as native, physical_uart as uart, physical_admission,
    physical_service, run_history)
from tools.build.physical_executor import BusyError
from tools.build.tests import test_physical_integration as integration

REAL_ACQUIRE = fpga.acquire


class NativeRefusalTests(integration.PhysicalIntegrationFixture, unittest.TestCase):
    def test_open_published_after_acquisition_deadline_does_not_admit(self):
        self.native_output.mkdir(parents=True, exist_ok=True)
        client = guardian.Client.__new__(guardian.Client)
        client.output = self.native_output
        client.fpga = fpga
        admitted = []
        client.lease = SimpleNamespace(opened=admitted.append)
        def publish_late():
            (self.native_output / 'guardian.open.json').write_text('{}')
            return None
        client.helper = SimpleNamespace(poll=publish_late)
        with patch.object(guardian.time, 'monotonic', side_effect=[0, 0, 2]), \
             patch.object(guardian.time, 'sleep'):
            with self.assertRaisesRegex(ValueError, 'open proof unavailable'):
                client.wait_open(1)
        self.assertEqual(admitted, [])

    def test_open_receipt_read_straddling_deadline_does_not_promote_lease(self):
        self.native_output.mkdir(parents=True, exist_ok=True)
        (self.native_output / 'guardian.open.json').write_text('{}')
        client = guardian.Client.__new__(guardian.Client)
        client.output, client.fpga = self.native_output, fpga
        admitted = []
        client.lease = SimpleNamespace(opened=admitted.append)
        with patch.object(guardian.time, 'monotonic', side_effect=[0, 0, 2]):
            with self.assertRaisesRegex(ValueError, 'after deadline'):
                client.wait_open(1)
        self.assertEqual(admitted, [])

    def prepare_refusal(self, winerror=32, recording_failure=False, alive=False, publish_on_exit=False):
        self.winerror, self.recording_failure = winerror, recording_failure
        self.closed_calls = []
        image = self.root / 'approved.sof'
        image.write_bytes(b'fake SOF')
        plan = self.approved['programmer_plan']
        plan['snapshot'] = str(self.native_output / 'approved.sof')
        plan['spec'].update(sof=dict(path=str(image), sha256=hashlib.sha256(image.read_bytes()).hexdigest()),
                            discovery_timeout_seconds=.2)
        self.start_patch(patch.object(physical_admission.physical_actions, 'preview', return_value=self.approved))
        self.start_patch(patch.object(fpga, 'plan', return_value=plan))
        self.start_patch(patch.object(fpga, 'acquire', side_effect=REAL_ACQUIRE))
        self.start_patch(patch.object(guardian.Client, 'inspect', return_value=alive))
        test = self
        def create(*args):
            return ctypes.c_void_p(-1).value
        def close(handle):
            test.closed_calls.append(handle)
            return True
        def times(handle, created, *rest):
            created._obj.dwLowDateTime = 123
            return True
        def current():
            return 42
        kernel = SimpleNamespace(CreateFileW=create, CloseHandle=close,
                                 GetProcessTimes=times, GetCurrentProcess=current)
        def client_init(client, approved, authorization, authorize, event, convert):
            client.fpga, client.approved, client.output = fpga, approved, test.native_output
            client.opened, client.convert = False, convert
            client.lease = uart.Lease(test.root, 'COM7', approval_id=authorization)
            test.lease = client.lease
            authorize(authorization, approved)
            client.lease.begin_native()
            def recorded(value):
                test.assertTrue(client.lease.path.exists())
                test.assertEqual(test.claim_states(), ['RESERVED'])
                if recording_failure:
                    raise run_history.RecordingError('fixture refusal recorder unavailable')
                event(value)
            client.event = recorded
            client.helper = SimpleNamespace(wait=lambda timeout: 0, poll=lambda: 0)
            with patch.object(uart, 'os', SimpleNamespace(name='nt', getpid=lambda: 123)), \
                 patch.object(ctypes, 'WinDLL', return_value=kernel, create=True), \
                 patch.object(ctypes, 'get_last_error', return_value=winerror, create=True):
                guardian.serve(dict(output=str(test.native_output), port='COM7', token=client.lease.token), native, uart)
            if publish_on_exit:
                path = test.native_output / 'guardian.refused.json'
                data = path.read_bytes()
                path.unlink()  # Fixture delays publication until the exit poll.
                def exited():
                    if not path.exists():
                        path.write_bytes(data)
                    return 0
                client.helper.poll = exited
        self.start_patch(patch.object(guardian.Client, '__init__', client_init))

    def submit_refused(self):
        return physical_admission.submit(self.approved, uuid.uuid4().hex, service_factory=physical_service.Service)

    def test_sharing_refusal_rejects_and_releases_only_own_guard_after_recording(self):
        self.prepare_refusal()
        with self.assertRaises(BusyError) as caught:
            self.submit_refused()
        self.assertIsInstance(caught.exception.__cause__, fpga.NativeBusy)
        self.assertTrue(caught.exception.__cause__.proof['guard_released'])
        self.assertEqual((self.campaign()['status'], self.campaign()['hold']), ('REJECTED', 0))
        self.assertEqual(self.claim_states(), ['RELEASED'])
        self.assertFalse(self.lease.path.exists())
        self.assertEqual(self.closed_calls, [])  # Never closes the external owner's handle.
        rows = self.history()
        self.assertEqual([row['result'] for row in rows], ['FAIL'])
        events = json.loads(rows[0]['metadata'])['events']
        self.assertEqual(events[-1]['kind'], 'uart-refused')
        proof = json.loads((self.native_output / 'guardian.refusal-verified.json').read_text())
        self.assertTrue(proof['native_exit_verified'])
        self.assertEqual(proof['refusal']['winerror'], 32)
        self.assertFalse((self.native_output / 'identify.intent.json').exists())
        self.assertFalse((self.native_output / 'program.intent.json').exists())
        # Native refusal left no stale cooperative owner blocking a fresh launch.
        replacement = uart.Lease(self.root, 'COM7', approval_id='new-explicit-launch')
        self.assertTrue(replacement.path.exists())

    def test_access_refusal_discloses_error_not_known_external_owner(self):
        self.prepare_refusal(winerror=5)
        with self.assertRaises(BusyError):
            self.submit_refused()
        proof = json.loads((self.native_output / 'guardian.refused.json').read_text())
        self.assertEqual(proof['winerror'], 5)
        self.assertEqual(proof['state'], 'NO_HANDLE_ACQUIRED')
        self.assertEqual(self.campaign()['status'], 'REJECTED')

    def test_ambiguous_failure_never_gets_no_handle_cleanup(self):
        self.prepare_refusal(winerror=31)
        with self.assertRaises(uart.Busy):
            self.submit_refused()
        self.assertEqual((self.campaign()['result'], self.campaign()['hold']), ('UNKNOWN', 1))
        self.assertTrue(self.lease.path.exists())
        self.assertFalse((self.native_output / 'guardian.refused.json').exists())

    def test_refusal_recording_failure_retains_guard_and_sql_claim(self):
        self.prepare_refusal(recording_failure=True)
        with self.assertRaises(run_history.RecordingError):
            self.submit_refused()
        self.assertEqual(self.claim_states(), ['UNKNOWN'])
        self.assertTrue(self.lease.path.exists())
        self.assertTrue((self.native_output / 'guardian.refusal-verified.json').exists())
        self.assertEqual(self.campaign()['hold'], 1)

    def test_refusal_with_live_native_identity_retains_guard(self):
        self.prepare_refusal(alive=True)
        with self.assertRaisesRegex(ValueError, 'exit is not verified'):
            self.submit_refused()
        self.assertTrue(self.lease.path.exists())
        self.assertEqual(self.claim_states(), ['UNKNOWN'])

    def test_refusal_published_by_exit_poll_is_consumed_before_missing_proof(self):
        self.prepare_refusal(publish_on_exit=True)
        with self.assertRaises(BusyError) as caught:
            self.submit_refused()
        self.assertIsInstance(caught.exception.__cause__, fpga.NativeBusy)
        self.assertEqual((self.campaign()['status'], self.campaign()['hold']), ('REJECTED', 0))
        self.assertEqual(self.claim_states(), ['RELEASED'])
        self.assertFalse(self.lease.path.exists())
        self.assertEqual(self.closed_calls, [])
        self.assertFalse((self.native_output / 'identify.intent.json').exists())
        self.assertFalse((self.native_output / 'program.intent.json').exists())


if __name__ == '__main__':
    unittest.main()
