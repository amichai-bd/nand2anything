"""Isolated POSIX fake guardian: no Windows tools, COM or hardware access."""
import functools
import hashlib
import json
import multiprocessing
from pathlib import Path
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools.build import fpga_program_guardian as guardian, fpga_program_native as native, physical_uart as uart, fpga_program as fpga


class FakeHandle:
    def __init__(self, port, token, *, authorize, output):
        authorize(port, token)
        self.port, self.token = port, token
        self.identity = '123:abc:' + token
        self.output = output
        (output / 'fake-open').touch()

    def proof(self):
        return dict(port=self.port, token=self.token, state='OPEN', native_pid_start_token=self.identity)

    def close(self, identity):
        assert identity == self.identity
        (self.output / 'fake-closed').touch()
        return self.proof() | dict(state='CLOSED')


class GuardianTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name)
        self.token = 'a' * 32
        sof = self.output / 'test.sof'
        sof.write_bytes(b'fixture')
        self.requests = {}
        for stage in ('identify', 'program'):
            tool = self.output / (stage + '.py')
            code = ('print("identity")' if stage == 'identify' else
                    'import subprocess,sys\nsubprocess.Popen([sys.executable,"-c",'
                    '"import time; time.sleep(.35); print(123)"],start_new_session=True)')
            tool.write_text('#!' + sys.executable + '\n' + code + '\n')
            tool.chmod(0o700)
            self.requests[stage] = dict(stage=stage, tool=str(tool), tool_sha256=guardian.digest(tool),
                cable='FakeCable', device_position=1, sof=str(sof), sof_sha256=guardian.digest(sof),
                token=self.token, helper_sha256=guardian.digest(native.__file__), output=str(self.output))
        config = dict(output=str(self.output), token=self.token, port='COM7', requests=self.requests)
        self.process = multiprocessing.get_context('fork').Process(target=guardian.serve,
            args=(config, native, None), kwargs=dict(handle_factory=functools.partial(FakeHandle, output=self.output)))
        self.process.start()
        self.addCleanup(self.cleanup_process)
        self.await_file('guardian.open.json')

    def await_file(self, name):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if (self.output / name).exists():
                return
            time.sleep(.01)
        self.fail('missing fixture receipt: ' + name)

    def permit(self, stage):
        path = self.output / (stage + '.request.json')
        native.receipt(path, self.requests[stage])
        native.receipt(self.output / (stage + '.permit.json'),
                       dict(token=self.token, stage=stage, request_sha256=guardian.digest(path)))

    def cleanup_process(self):
        if self.process.is_alive():
            path = self.output / 'guardian.finish.json'
            if not path.exists():
                native.receipt(path, dict(token=self.token, operation='finish'))
            self.process.join(timeout=4)
        if self.process.is_alive():
            self.process.terminate()  # Test-owned fixture only; bounded children already expired.
            self.process.join(timeout=2)

    def test_continuous_handle_and_no_implicit_finish_after_parent_timeout(self):
        self.permit('identify')
        self.await_file('identify.result.json')
        self.assertFalse((self.output / 'program.intent.json').exists())
        self.assertFalse((self.output / 'fake-closed').exists())
        self.permit('program')
        self.await_file('program.owner.json')
        time.sleep(.1)  # Leader exited; descendant remains, as at a parent deadline.
        self.assertFalse((self.output / 'program.result.json').exists())
        self.assertFalse((self.output / 'fake-closed').exists())
        self.await_file('program.result.json')
        time.sleep(.05)
        self.assertTrue(self.process.is_alive())
        self.assertFalse((self.output / 'fake-closed').exists())
        native.receipt(self.output / 'guardian.finish.json', dict(token=self.token, operation='finish'))
        self.process.join(timeout=2)
        self.assertEqual(self.process.exitcode, 0)
        self.assertEqual(json.loads((self.output / 'guardian.closed.json').read_text())['state'], 'CLOSED')

    def test_program_permit_cannot_skip_identification(self):
        self.permit('program')
        time.sleep(.1)
        self.assertFalse((self.output / 'program.intent.json').exists())
        self.assertFalse((self.output / 'fake-closed').exists())

    def test_attachment_is_exact_known_campaign_once_only_not_recovery(self):
        (self.output / '.git').mkdir()
        lease = uart.Lease(self.output, 'COM7', approval_id='server-campaign')
        lease.begin_native()
        proof = json.loads((self.output / 'guardian.open.json').read_text())
        proof['token'] = lease.token
        proof['native_pid_start_token'] = '123:abc:' + lease.token
        lease.opened(proof)
        native.receipt(self.output / 'guardian.request.json', dict(requests=self.requests))
        approved = dict(root=str(self.output), output=str(self.output), plan_sha256='approved',
                        spec=dict(uart_port='COM7'))
        descriptor = dict(plan_sha256='approved', output=str(self.output), record=dict(lease.record),
                          config_sha256=guardian.digest(self.output / 'guardian.request.json'))
        with patch.object(guardian.Client, 'inspect', return_value=True):
            with self.assertRaises(ValueError):
                guardian.Client.attach(approved, descriptor, 'other-campaign', str)
            client = guardian.Client.attach(approved, descriptor, 'server-campaign', str)
            self.assertEqual(client.lease.token, lease.token)
            with self.assertRaises(FileExistsError):
                guardian.Client.attach(approved, descriptor, 'server-campaign', str)
        lease.unknown('fixture interrupted')
        with self.assertRaises(uart.Busy):
            guardian.validate_descriptor(approved, descriptor, 'server-campaign')

    def test_native_identity_probe_rejects_pid_reuse_and_checks_exit(self):
        calls = []
        active = True
        def opened(access, inherit, pid):
            calls.append((access, inherit, pid))
            return 42
        def times(handle, created, *rest):
            created._obj.dwLowDateTime = 123
            return True
        def waited(handle, timeout):
            return 258 if active else 0
        def closed(handle):
            calls.append(('close', handle))
            return True
        kernel = SimpleNamespace(OpenProcess=opened, GetProcessTimes=times,
                                 WaitForSingleObject=waited, CloseHandle=closed)
        with patch.object(guardian, 'os', SimpleNamespace(name='nt')), \
             patch.object(guardian.ctypes, 'WinDLL', return_value=kernel, create=True):
            self.assertTrue(guardian.inspect_native('123:7b:' + 'a' * 32))
            active = False
            self.assertFalse(guardian.inspect_native('123:7b:' + 'a' * 32))
            with self.assertRaisesRegex(ValueError, 'reused'):
                guardian.inspect_native('123:7c:' + 'a' * 32)
        self.assertEqual(calls.count(('close', 42)), 3)
        self.assertEqual(calls[0], (0x101000, False, 123))

    def test_native_close_retains_guard_until_separate_durable_release(self):
        (self.output / '.git').mkdir()
        with patch.object(uart.secrets, 'token_hex', return_value=self.token):
            lease = uart.Lease(self.output, 'COM7', approval_id='campaign')
        lease.begin_native()
        lease.opened(json.loads((self.output / 'guardian.open.json').read_text()))
        client = guardian.Client.__new__(guardian.Client)
        client.fpga, client.output, client.lease = fpga, self.output, lease
        def wait(timeout):
            self.process.join(timeout=timeout)
            return self.process.exitcode
        client.helper = SimpleNamespace(wait=wait)
        with patch.object(client, 'inspect', return_value=False):
            proof = client.close_native()
            self.assertTrue(lease.path.exists())
            self.assertEqual(lease.record['state'], 'OPEN')
            self.assertTrue((self.output / 'fake-closed').exists())
            # Simulated DB recording window: TUI acquisition is still blocked.
            with self.assertRaises(uart.Busy):
                uart.Lease(self.output, 'COM7', approval_id='other')
            client.release_guard(proof)
            self.assertFalse(lease.path.exists())

    def test_abort_untouched_reservation_rejects_wrong_token_and_started_evidence(self):
        (self.output / '.git').mkdir()
        with patch.object(uart.secrets, 'token_hex', return_value=self.token):
            lease = uart.Lease(self.output, 'COM7', approval_id='campaign')
        lease.begin_native()
        lease.opened(json.loads((self.output / 'guardian.open.json').read_text()))
        native.receipt(self.output / 'guardian.request.json', dict(requests=self.requests))
        approved = dict(root=str(self.output), output=str(self.output), plan_sha256='approved',
                        spec=dict(uart_port='COM7'))
        descriptor = dict(plan_sha256='approved', output=str(self.output), record=dict(lease.record),
                          config_sha256=guardian.digest(self.output / 'guardian.request.json'))
        events = []
        kwargs = dict(authorization='campaign', authorize=lambda *_: None, event=events.append)
        with patch.object(guardian.Client, 'inspect', return_value=True) as inspect:
            wrong = descriptor | dict(record=descriptor['record'] | dict(token='b' * 32))
            with self.assertRaises(uart.Busy):
                fpga.abort_reserved(approved, wrong, **kwargs)
            intent = self.output / 'identify.intent.json'
            intent.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'stage evidence'):
                fpga.abort_reserved(approved, descriptor, **kwargs)
            intent.unlink()  # Remove test arrangement only; never recovery.
            result = fpga.abort_reserved(approved, descriptor, **kwargs)
            inspect.assert_called_once()
        self.assertEqual((result['status'], result['actual_program_result'], result['hold']),
                         ('CANCELLED', 'NOT_STARTED', True))
        self.assertTrue(result['release_deferred'])
        self.assertTrue(self.process.is_alive())
        self.assertTrue(lease.path.exists())
        self.assertFalse((self.output / 'fake-closed').exists())
        for stage in ('identify', 'program'):
            self.assertFalse((self.output / (stage + '.permit.json')).exists())
            self.assertFalse((self.output / (stage + '.intent.json')).exists())


if __name__ == '__main__':
    unittest.main()
