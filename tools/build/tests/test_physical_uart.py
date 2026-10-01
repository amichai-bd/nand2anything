"""Persistent guard and fake Win32 calls only; never open a real COM port."""
import ctypes
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import patch

from tools.build import physical_uart as uart


class UartLeaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / '.git').mkdir()

    def lease(self):
        return uart.Lease(self.root, 'COM7', approval_id='campaign-fixture')

    def test_namespace_is_shared_with_worktree_and_existing_tui(self):
        gitdir = self.root / '.git/worktrees/linked'
        gitdir.mkdir(parents=True)
        (gitdir / 'commondir').write_text('../..')
        linked = self.root / 'linked'
        linked.mkdir()
        (linked / '.git').write_text('gitdir: ' + str(gitdir))
        self.assertEqual(uart.ownership_directory(linked), uart.ownership_directory(self.root))
        lease = self.lease()
        with self.assertRaises(uart.Busy):
            uart.Lease(linked, '\\\\.\\com7', approval_id='second-client')
        with self.assertRaises(FileExistsError):
            lease.path.open('x')  # Existing TUI's exact acquisition operation.

    def test_existing_unknown_or_guest_quarantine_rejects(self):
        lease = self.lease()
        lease.unknown('fixture uncertainty')
        with self.assertRaises(uart.Busy):
            self.lease()
        lease.path.unlink()  # Fixture teardown/setup only, never production recovery.
        lease.guest_path.write_text('{}')
        with self.assertRaises(uart.Busy):
            self.lease()

    def test_two_clients_race_only_one_reserves(self):
        barrier = threading.Barrier(2)
        results = []
        def reserve():
            barrier.wait()
            try:
                results.append(self.lease())
            except uart.Busy:
                results.append('BUSY')
        workers = [threading.Thread(target=reserve) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
        self.assertEqual(results.count('BUSY'), 1)

    def test_quarantine_appearing_during_reservation_keeps_guard(self):
        original = uart._sync
        def quarantine(directory):
            original(directory)
            digest = uart.hashlib.sha256(b'COM7').hexdigest()
            (directory / ('guest-' + digest + '.json')).write_text('{}')
        with patch.object(uart, '_sync', side_effect=quarantine):
            with self.assertRaises(uart.Busy):
                self.lease()
        self.assertTrue((uart.ownership_directory(self.root) / 'COM7.json').exists())

    def test_replaced_guard_cannot_be_released(self):
        lease = self.lease()
        lease.begin_native()
        proof = dict(port='COM7', token=lease.token, state='OPEN',
                     native_pid_start_token='123:abc:' + lease.token)
        lease.opened(proof)
        replacement = lease.record | dict(token='b' * 32)
        lease.path.write_text(json.dumps(replacement))
        with self.assertRaises(uart.Busy):
            lease.release(proof | dict(state='CLOSED'), verify_native_exit=lambda _: True)
        self.assertEqual(json.loads(lease.path.read_text()), replacement)

    def test_release_requires_exact_closed_owner_and_verified_exit(self):
        lease = self.lease()
        lease.begin_native()
        identity = '123:abc:' + lease.token
        proof = dict(port='COM7',token=lease.token,state='OPEN',native_pid_start_token=identity)
        lease.opened(proof)
        closed = proof | dict(state='CLOSED')
        with self.assertRaises(uart.Busy):
            lease.release(closed,verify_native_exit=lambda _:False)
        with self.assertRaises(ValueError):
            lease.release(closed | dict(native_pid_start_token='124:abc:'+lease.token),verify_native_exit=lambda _:True)
        self.assertTrue(lease.path.exists())
        lease.release(closed,verify_native_exit=lambda value:value==identity)
        self.assertFalse(lease.path.exists())

    def test_unknown_cannot_auto_release_on_late_close_receipt(self):
        lease = self.lease()
        lease.begin_native()
        proof = dict(port='COM7',token=lease.token,state='OPEN',native_pid_start_token='123:abc:'+lease.token)
        lease.opened(proof)
        lease.unknown('supervisor died while native programmer active')
        with self.assertRaisesRegex(ValueError,'manual inspection'):
            lease.release(proof | dict(state='CLOSED'),verify_native_exit=lambda _:True)
        self.assertTrue(lease.path.exists())

    def test_native_open_has_no_config_io_or_automatic_close(self):
        calls = []
        def create(*args):
            calls.append(('open', args))
            return 42
        def close(handle):
            calls.append(('close', handle))
            return True
        def current():
            return 9
        def times(handle, created, *rest):
            created._obj.dwLowDateTime = 1234
            return True
        kernel = SimpleNamespace(CreateFileW=create,CloseHandle=close,GetCurrentProcess=current,GetProcessTimes=times)
        with patch.object(uart,'os',SimpleNamespace(name='nt',getpid=lambda:123)), \
             patch.object(ctypes,'WinDLL',return_value=kernel,create=True):
            native = uart.NativeHandle('com7','a'*32,authorize=lambda port,token:calls.append(('authorize',port,token)))
            self.assertEqual(calls[0][0],'authorize')
            self.assertEqual(calls[1],('open',('\\\\.\\COM7',0xC0000000,0,None,3,0,None)))
            self.assertEqual(native.proof()['native_pid_start_token'],'123:4d2:'+'a'*32)
            self.assertEqual(len(calls),2)
            result = native.close(native.identity)
            self.assertEqual(result['state'],'CLOSED')
            self.assertEqual(calls[-1],('close',42))

            kernel.CreateFileW = lambda *args: ctypes.c_void_p(-1).value
            with patch.object(ctypes, 'get_last_error', return_value=0, create=True), self.assertRaises(uart.Busy):
                uart.NativeHandle('COM7', 'a' * 32, authorize=lambda *_: None)
            self.assertEqual(calls[-1], ('close', 42))  # No retry or cleanup close.


if __name__ == '__main__':
    unittest.main()
