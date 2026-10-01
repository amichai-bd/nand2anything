"""Offline syscall fixtures only below workdir; no transport or target execution."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_file_service as f
from src.nand2linux.tools.n2l_child_service import ChildSlot, CAPABILITIES
from src.nand2linux.tools.n2l_workbench import WORKDIR


class FileTests(unittest.TestCase):
    def setUp(self):
        WORKDIR.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix='file103-', dir=WORKDIR)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def upload(self, data, digest=None):
        store = f.AtomicFile(self.root, 'hello')
        self.addCleanup(store.abort)
        return f.Upload(store, 42, 7, len(data), digest or hashlib.sha256(data).hexdigest())

    def fill(self, u, data):
        for offset in range(0, len(data), f.CHUNK):
            u.submit(42, 7, u.sequence, offset, data[offset:offset+f.CHUNK])
            while u.pending is not None:
                u.step()
        u.seal()

    def test_binary_digest_explicit_atomic_publish(self):
        data = bytes(range(256))*3
        u = self.upload(data)
        self.fill(u, data)
        self.assertFalse((self.root/'hello').exists())
        self.assertEqual(u.state, 'SEALED')
        u.publish()
        self.assertEqual((self.root/'hello').read_bytes(), data)
        self.assertEqual((self.root/'hello').stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.root.iterdir()), [self.root/'hello'])
        with self.assertRaises(f.ServiceError): u.publish()

    def test_one_credit_and_partial_write_ack(self):
        u = self.upload(b'abc')
        u.submit(42, 7, 0, 0, b'abc')
        self.assertEqual(u.credit, 0)
        real = u.store.write
        with patch.object(u.store, 'write', side_effect=lambda data: real(data[:1])):
            self.assertIsNone(u.step())
            self.assertEqual((u.offset, u.sequence), (0, 0))
            self.assertIsNone(u.step())
            self.assertEqual(u.step(), (1, 3))
        u.seal(); u.publish()
        self.assertEqual((self.root/'hello').read_bytes(), b'abc')

    def test_bad_order_length_hash_and_stale_identity(self):
        u = self.upload(b'abc')
        with self.assertRaises(f.ServiceError): u.submit(43, 7, 0, 0, b'abc')
        self.assertEqual(u.credit, 1)
        with self.assertRaises(f.ServiceError): u.submit(42, 7, 1, 0, b'abc')
        self.assertEqual(u.state, 'FAILED')
        u.cancel()
        for data in (b'', b'abcd', b'x'*(f.CHUNK+1)):
            u = self.upload(b'abc')
            with self.assertRaises(f.ServiceError): u.submit(42, 7, 0, 0, data)
            u.cancel()
        u = self.upload(b'abc', '0'*64)
        with self.assertRaisesRegex(f.ServiceError, 'SHA256'): self.fill(u, b'abc')
        self.assertFalse((self.root/'hello').exists())
        u.cancel()

    def test_duplicate_no_replay_and_incomplete_seal(self):
        u = self.upload(b'abcd')
        u.submit(42, 7, 0, 0, b'ab')
        with self.assertRaises(f.ServiceError): u.submit(42, 7, 1, 2, b'cd')
        self.assertEqual(u.state, 'FAILED')
        u.cancel()
        u = self.upload(b'abcd')
        u.submit(42, 7, 0, 0, b'ab'); u.step()
        with self.assertRaises(f.ServiceError): u.seal()
        with self.assertRaises(f.ServiceError): u.submit(42, 7, 0, 0, b'ab')
        self.assertEqual(u.state, 'FAILED')
        u.cancel()

    def test_publication_conflict_race_never_overwrites(self):
        u = self.upload(b'new')
        self.fill(u, b'new')
        (self.root/'hello').write_bytes(b'other-writer')
        with self.assertRaises(FileExistsError): u.publish()
        self.assertEqual(u.state, 'CONFLICT')
        self.assertEqual((self.root/'hello').read_bytes(), b'other-writer')
        with self.assertRaises(f.ServiceError): u.publish()
        u.cancel()
        self.assertEqual(list(self.root.iterdir()), [self.root/'hello'])

    def test_post_link_failure_is_unknown_no_delete_or_retry(self):
        u = self.upload(b'new')
        self.fill(u, b'new')
        with patch.object(f.os, 'fsync', side_effect=OSError('directory sync failure')):
            with self.assertRaises(OSError): u.publish()
        self.assertEqual(u.state, 'UNKNOWN')
        self.assertEqual((self.root/'hello').read_bytes(), b'new')
        for action in (u.cancel, u.publish, u.step):
            with self.assertRaises(f.ServiceError): action()
        u.store.abort()  # worker-owned fd cleanup never deletes published file
        self.assertEqual((self.root/'hello').read_bytes(), b'new')

    def test_cancel_before_publish_and_zero_length(self):
        u = self.upload(b'x')
        u.submit(42, 7, 0, 0, b'x')
        u.cancel()
        self.assertEqual(u.state, 'CANCELLED')
        self.assertEqual(list(self.root.iterdir()), [])
        u = self.upload(b'')
        self.assertEqual(u.credit, 0)
        u.seal(); u.publish()
        self.assertEqual((self.root/'hello').read_bytes(), b'')

    def test_uncertainty_and_invalid_write_counts(self):
        u = self.upload(b'x')
        u.uncertain()
        with self.assertRaises(f.ServiceError): u.submit(42, 7, 0, 0, b'x')
        with self.assertRaises(f.ServiceError): u.cancel()
        for result in (0, -1, 2, True):
            u = self.upload(b'x')
            u.submit(42, 7, 0, 0, b'x')
            with patch.object(u.store, 'write', return_value=result):
                with self.assertRaises(f.ServiceError): u.step()
            self.assertEqual(u.state, 'FAILED')
            u.cancel()

    def test_read_ranges_sequence_hash_and_no_host_policy_on_reads(self):
        source = self.root/'outside-host'
        data = bytes(range(256))*2
        source.write_bytes(data)
        reader = f.ReadFile(source, offset=100, length=200)
        self.addCleanup(reader.close)
        first, last = reader.next(), reader.next()
        self.assertEqual((first['sequence'], first['offset']), (0, 100))
        self.assertEqual((last['sequence'], last['offset']), (1, 228))
        self.assertEqual(first['data']+last['data'], data[100:300])
        self.assertTrue(last['done'])
        self.assertEqual(last['sha256'], hashlib.sha256(data[100:300]).hexdigest())
        with self.assertRaises(f.ServiceError): reader.next()
        reader = f.ReadFile(source, offset=500)
        self.addCleanup(reader.close)
        self.assertEqual(reader.next()['data'], data[500:])
        self.assertTrue(reader.next()['done'])

    def test_explicit_mode_retarget_and_byte_path_bound(self):
        u = self.upload(b'abc')
        self.fill(u, b'abc')
        u.mode(0o700)
        (self.root/'hello').write_bytes(b'old')
        with self.assertRaises(FileExistsError): u.publish()
        u.retarget(os.fsdecode(b'new-\xff'))
        u.publish()
        result = self.root/os.fsdecode(b'new-\xff')
        self.assertEqual(result.read_bytes(), b'abc')
        self.assertEqual(result.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root/'hello').read_bytes(), b'old')
        f.guest_path('/'+'x'*4094)
        with self.assertRaises(f.ServiceError): f.guest_path('/'+'x'*4095)
        self.assertEqual(os.fsencode(str(f.guest_path(os.fsdecode(b'/a/\xff')))), b'/a/\xff')

    def test_replaced_temporary_is_not_deleted(self):
        u = self.upload(b'abc')
        self.fill(u, b'abc')
        temp = self.root/u.store.temporary
        temp.unlink()
        temp.write_bytes(b'foreign')
        with self.assertRaises(f.ServiceError): u.cancel()
        self.assertEqual(u.state, 'UNKNOWN')
        self.assertEqual(temp.read_bytes(), b'foreign')

    def test_host_owned_area_paths_and_strict_numbers(self):
        self.assertEqual(str(f.guest_path('/etc/passwd')), '/etc/passwd')
        self.assertEqual(str(f.offered_write('/host/hello')), '/host/hello')
        self.assertEqual(str(f.write_path('/host/hello')), '/.host-rw/hello')
        self.assertEqual(str(f.write_path('/host/dir/a.bin')), '/.host-rw/dir/a.bin')
        self.assertEqual(str(f.visible_path('/host/hello')), '/host/hello')
        for hidden in ('/.host-rw', '/.host-rw/hello'):
            with self.assertRaisesRegex(f.ServiceError, 'internal mount'): f.visible_path(hidden)
        self.assertEqual((str(f.HOST_VIEW), str(f.HOST_WRITE)), ('/host', '/.host-rw'))
        for path in ('/host', '/hosted/a', '/.host-rw/a', '/host/../etc/x', '/host//x', '/host/x\0', '/tmp/a',
                     '/host/.n2l-probe', '/host/.n2l-1-2.tmp', '/host/d/.n2l-x'):  # reserved worker/probe names
            with self.assertRaises(f.ServiceError): f.offered_write(path)
            with self.assertRaises(f.ServiceError): f.write_path(path)
        for number in (True, 1.0, float('inf'), -1):
            with self.assertRaises(f.ServiceError): f.integer(number, 0, 42)

    def test_host_area_commands_fail_closed_shape(self):
        steps = f.host_area_commands()
        self.assertEqual([expected for _, expected in steps], [b'', 1, 1, b'', b'', b'', b''])
        establish = steps[0][0]
        self.assertIn('test ! -e /host && test ! -e /.host-rw', establish)  # never bind over unknown directories
        self.assertIn('mount -t tmpfs -o size=4m tmpfs /.host-rw', establish)
        self.assertIn('mount -o bind /.host-rw /host && mount -o remount,bind,ro,noexec /host', establish)
        self.assertIn("grep -c '^tmpfs /host tmpfs ro,noexec,' /proc/mounts", steps[1][0])
        self.assertIn("grep -c '^tmpfs /[.]host-rw tmpfs rw,' /proc/mounts", steps[2][0])  # literal dot
        self.assertIn('mktemp /.host-rw/.n2l-probe-XXXXXX', steps[4][0])
        self.assertIn('! (: > /host/${p##*/}) 2>/dev/null', steps[4][0])
        self.assertEqual(steps[3], ('test /host -ef /.host-rw', b''))
        self.assertIn('cat /host/${p##*/}', steps[4][0])
        self.assertNotIn('test -w', steps[4][0])  # BusyBox test -w is true for root regardless of EROFS
        self.assertIn('test ! -L /tmp/n2l-inbox', steps[5][0])
        self.assertIn('mkdir -m 700 /tmp/n2l-inbox', steps[5][0])
        self.assertIn('set -- $(ls -ldn /tmp/n2l-inbox)', steps[5][0])
        self.assertIn('test "$1" = drwx------ && test "$3" = 0', steps[5][0])
        self.assertNotIn('stat ', steps[5][0])
        self.assertIn('mktemp /tmp/n2l-inbox/.n2l-probe-XXXXXX', steps[6][0])
        for command, _ in steps:
            self.assertTrue(all(32 <= ord(ch) <= 126 for ch in command) and len(command) <= 1024)

    def test_inbox_bootstrap_needs_no_stat_and_checks_busybox_ls_owner_mode(self):
        inbox = self.root / 'inbox'
        inbox.mkdir(mode=0o700)
        fakebin = self.root / 'bin'
        fakebin.mkdir()
        listed = self.root / 'listing'
        script = fakebin / 'ls'
        script.write_text('#!/bin/sh\ncat "' + str(listed) + '"\n')
        script.chmod(0o700)
        (fakebin / 'cat').symlink_to('/bin/cat')
        with patch.object(f, 'INBOX', inbox):
            command = f.host_area_commands()[5][0]
        def result(listing):
            listed.write_text(listing + '\n')
            return subprocess.run(['/bin/sh', '-c', command],
                                  env={'PATH': str(fakebin)}, capture_output=True, timeout=3).returncode
        self.assertEqual(result('drwx------    2 0        0          40 Sep 23 00:00 ' + str(inbox)), 0)
        self.assertNotEqual(result('drwxr-xr-x    2 0        0          40 Sep 23 00:00 ' + str(inbox)), 0)
        self.assertNotEqual(result('drwx------    2 1000     0          40 Sep 23 00:00 ' + str(inbox)), 0)
        inbox.rename(self.root / 'real-inbox')
        inbox.symlink_to(self.root / 'real-inbox', target_is_directory=True)
        self.assertNotEqual(result('drwx------    2 0        0          40 Sep 23 00:00 ' + str(inbox)), 0)

    def test_inbox_write_is_fixed_and_rejects_internal_names(self):
        self.assertEqual(str(f.inbox_write('/tmp/n2l-inbox/program')), '/tmp/n2l-inbox/program')
        for path in ('/tmp/n2l-inbox', '/tmp/else/program', '/tmp/n2l-inbox/.n2l-tmp',
                     '/tmp/n2l-inbox/a/../b'):
            with self.assertRaises(f.ServiceError):
                f.inbox_write(path)


class ChildTests(unittest.TestCase):
    def slot(self): return ChildSlot(42, 1, CAPABILITIES, initial='IDLE')

    def test_new_capability_matched_session_only(self):
        for revision, caps, initial in ((True, CAPABILITIES, 'IDLE'), (2, CAPABILITIES, 'IDLE'),
                (1, set(), 'IDLE'), (1, CAPABILITIES, 'RUNNING')):
            with self.assertRaises(f.ServiceError): ChildSlot(42, revision, caps, initial=initial)

    def test_literal_run_exclusion_and_exact_exit(self):
        s = self.slot()
        args = ('/host/hello', '', 'x;$(no shell)', 'two words')
        request = s.reserve(1, 'run', args, '/tmp')
        self.assertEqual((request.argv, request.cwd), (args, '/tmp'))
        with self.assertRaises(f.ServiceError): s.reserve(2, 'shell', ('/bin/sh',), '/')
        with self.assertRaises(f.ServiceError): s.started(43, 1)
        s.started(42, 1)
        with self.assertRaises(f.ServiceError): s.exited(42, 1, code=True)
        s.exited(42, 1, code=127)
        with self.assertRaises(f.ServiceError): s.reserve(2, 'shell', ('/bin/sh',), '/')
        self.assertEqual(s.acknowledge(42, 1), ('exit', 127))
        s.reserve(2, 'shell', ('/bin/sh',), '/')
        s.started(42, 2); s.exited(42, 2, signal=15)
        self.assertEqual(s.acknowledge(42, 2), ('signal', 15))

    def test_launch_error_unknown_and_stale_events(self):
        s = self.slot()
        s.reserve(1, 'run', ('/absent',), '/')
        s.failed(42, 1, 2)
        self.assertEqual(s.acknowledge(42, 1), ('launch-error', 2))
        with self.assertRaises(f.ServiceError): s.reserve(1, 'run', ('/absent',), '/')
        s.reserve(2, 'run', ('/host/hello',), '/')
        s.uncertain()
        with self.assertRaises(f.ServiceError): s.started(42, 2)
        with self.assertRaises(f.ServiceError): s.reserve(3, 'run', ('/host/hello',), '/')

    def test_argv_cwd_bounds_and_no_implicit_shell(self):
        for argv, cwd in ((('x\0',), '/'), (('x'*4096,), '/'), (('x',)*33, '/'),
                          ((), '/'), (('x',), 'relative'), (('x',), '/a/../b')):
            with self.assertRaises(f.ServiceError): self.slot().reserve(1, 'run', argv, cwd)


if __name__ == '__main__': unittest.main()
