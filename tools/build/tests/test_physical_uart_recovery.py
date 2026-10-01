"""Temporary guards and fake exit inspectors only; no COM/JTAG access."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.build import fpga_program as fpga, physical_uart as uart, physical_uart_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / '.git').mkdir()
        self.output = self.root / 'workdir/fixture'
        self.output.mkdir(parents=True)
        self.lease = uart.Lease(self.root, 'COM7', approval_id='server-approval')
        self.lease.begin_native()
        self.closed = dict(port='COM7', token=self.lease.token, state='CLOSED',
                           native_pid_start_token='123:abc:' + self.lease.token)
        self.lease.opened(self.closed | dict(state='OPEN'))
        original = dict(self.lease.record)
        self.config_path = self.output / 'guardian.request.json'
        self.config_path.write_text(json.dumps(dict(token=self.lease.token, port='COM7')))
        self.closed_path = self.output / 'guardian.closed.json'
        self.closed_path.write_text(json.dumps(self.closed))
        self.approved = dict(root=str(self.root), output=str(self.output), plan_sha256='approved',
                             spec=dict(uart_port='COM7', native_python={'path': '/fake/native-python'}))
        self.descriptor = dict(plan_sha256='approved', output=str(self.output), record=original,
                              config_sha256=recovery._hash(self.config_path.read_bytes()))
        self.inspector = patch.object(recovery, '_native_exited', return_value=None)
        self.inspect = self.inspector.start()
        self.addCleanup(self.inspector.stop)

    def test_unknown_guard_closed_exit_proof_is_stable_and_release_records_first(self):
        self.lease.unknown('fixture lost final SQL recording')
        proof = fpga.recovery_preview(self.approved, self.descriptor)
        self.assertEqual(proof, fpga.recovery_preview(self.approved, self.descriptor))
        calls = []
        def record(value):
            self.assertTrue(self.lease.path.exists())
            self.assertEqual(value, proof)
            calls.append('durable SQL recovery')
        self.assertEqual(fpga.release_recovered(self.approved, self.descriptor, proof, before_release=record), proof)
        self.assertEqual(calls, ['durable SQL recovery'])
        self.assertFalse(self.lease.path.exists())
        self.assertFalse((self.output / 'guardian.finish.json').exists())
        self.assertFalse((self.output / 'program.permit.json').exists())

    def test_missing_closed_wrong_identity_or_changed_guard_blocks(self):
        self.closed_path.unlink()
        with self.assertRaises(FileNotFoundError):
            fpga.recovery_preview(self.approved, self.descriptor)
        self.closed_path.write_text(json.dumps(self.closed | dict(native_pid_start_token='124:abc:' + self.lease.token)))
        with self.assertRaisesRegex(ValueError, 'CLOSED'):
            fpga.recovery_preview(self.approved, self.descriptor)
        self.closed_path.write_text(json.dumps(self.closed))
        self.lease.path.write_text(json.dumps(self.lease.record | dict(approval_id='another-campaign')))
        with self.assertRaisesRegex(ValueError, 'immutable'):
            fpga.recovery_preview(self.approved, self.descriptor)
        self.inspect.assert_not_called()

    def test_callback_failure_never_removes_guard(self):
        proof = fpga.recovery_preview(self.approved, self.descriptor)
        def fail(value):
            raise RuntimeError('SQL unavailable')
        with self.assertRaises(RuntimeError):
            fpga.release_recovered(self.approved, self.descriptor, proof, before_release=fail)
        self.assertTrue(self.lease.path.exists())

    def test_changed_guard_or_inode_after_callback_is_retained(self):
        proof = fpga.recovery_preview(self.approved, self.descriptor)
        def replace(value):
            data = self.lease.path.read_bytes()
            self.lease.path.unlink()  # Controlled concurrent-recovery fixture only.
            self.lease.path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'replaced'):
            fpga.release_recovered(self.approved, self.descriptor, proof, before_release=replace)
        self.assertTrue(self.lease.path.exists())

    def test_guard_hash_drift_after_callback_is_retained(self):
        proof = fpga.recovery_preview(self.approved, self.descriptor)
        def change(value):
            self.lease.unknown('new independent uncertainty')
        with self.assertRaisesRegex(ValueError, 'changed after'):
            fpga.release_recovered(self.approved, self.descriptor, proof, before_release=change)
        self.assertTrue(self.lease.path.exists())

    def test_live_fake_process_blocks_even_with_closed_fixture(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(.15)'],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: child.wait(timeout=2))
        def exited(*args):
            if child.poll() is None:
                raise ValueError('native guardian is still alive')
        self.inspect.side_effect = exited
        with self.assertRaisesRegex(ValueError, 'still alive'):
            fpga.recovery_preview(self.approved, self.descriptor)
        child.wait(timeout=2)
        self.assertTrue(fpga.recovery_preview(self.approved, self.descriptor)['completion']['native_exit_verified'])


if __name__ == '__main__':
    unittest.main()
