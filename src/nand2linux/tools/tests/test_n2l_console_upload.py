"""Helper-only upload on the existing fake UART; no device or target execution."""
import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c
from src.nand2linux.tools.tests.test_n2l_console import Clock, Shell, PROMPT


def elf(size=336):
    """Independent minimal static ELF fixture, not a deployable helper."""
    data = bytearray(size)
    data[:16] = b'\x7fELF\x01\x01\x01' + bytes(9)
    struct.pack_into('<HHIIIIIHHHHHH', data, 16, 2, 243, 1, 0x10080, 52, 256, 0, 52, 32, 2, 40, 2, 0)
    struct.pack_into('<IIIIIIII', data, 52, 1, 128, 0x10080, 0x10080, 8, 8, 5, 4096)
    struct.pack_into('<IIIIIIII', data, 84, 0x6474e551, 0, 0, 0, 0, 0, 6, 16)
    data[128:136] = bytes.fromhex('1300000073000000')
    attrs = bytes.fromhex('413a0000007269736376000130000000041005') + b'rv32i2p1_m2p0_a2p1_zicsr2p0_zifencei2p0\0'
    data[160:160+len(attrs)] = attrs
    struct.pack_into('<IIIIIIIIII', data, 296, 0, 0x70000003, 0, 0, 160, len(attrs), 0, 0, 1, 0)
    return bytes(data)


class UploadShell(Shell):
    def __init__(self, clock, failure=None):
        super().__init__(clock)
        self.failure = failure
        self.commands = []
        self.encoded = b''
        self.part = None
        self.installed = None
        self.chunks = 0
        self.hook = None

    def execute(self, cmd):
        if cmd == ':':
            return super().execute(cmd)
        self.commands.append(cmd)
        if self.hook:
            self.hook(cmd)
        if cmd == "printf 'TjJM' | base64 -d":
            return (b'bad', b'127') if self.failure == 'capability' else (b'N2L', b'0')
        if cmd == "printf 'N2L' | wc -c":
            return (b'0\r\n', b'127') if self.failure == 'wc-capability' else (b'3\r\n', b'0')
        if cmd == "printf 'N2L' | sha256sum":
            if self.failure == 'sha-capability':
                return b'unsupported\r\n', b'127'
            return hashlib.sha256(b'N2L').hexdigest().encode()+b'  -\r\n', b'0'
        if cmd.startswith('mkdir -m 700 '):
            return b'', b'1' if self.failure == 'existing' else b'0'
        match = re.fullmatch(r"printf '%s' '([A-Za-z0-9+/=]+)' >> /tmp/n2l87-[0-9a-f]{8}/helper.b64", cmd)
        if match:
            self.chunks += 1
            self.encoded += match[1].encode()
            if self.failure == 'interrupted' and self.chunks == 2:
                raise OSError('fake cable interruption')
            return b'', b'0'
        if cmd.startswith('base64 -d '):
            self.part = base64.b64decode(self.encoded, validate=True)
            if self.failure == 'corrupt':
                self.part = bytes([self.part[0]^1])+self.part[1:]
            if self.failure == 'truncated':
                self.part = self.part[:-1]
            return b'', b'0'
        if cmd.startswith('wc -c < '):
            return f'{len(self.part)}\r\n'.encode(), b'0'
        if cmd.startswith('sha256sum < '):
            return hashlib.sha256(self.part).hexdigest().encode()+b'  -\r\n', b'0'
        if cmd.startswith('chmod 500 '):
            self.installed = self.part
            return b'', b'0'
        raise AssertionError('unexpected guest command: '+cmd)


def session(failure=None):
    clock = Clock()
    shell = UploadShell(clock, failure)
    s = c.Session(shell, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                  clock=clock, sleep=clock.sleep, prompt=PROMPT, nonce='87ca0102')
    s.sync_linux()
    return s, shell


class UploadTests(unittest.TestCase):
    def test_mode_change_before_lock_refuses_upload_exec_and_input(self):
        # Pause precisely after the pre-lock mode check. A second caller writes
        # raw input, invalidating Linux mode; its echo is deliberately delayed
        # so residual-byte detection cannot accidentally mask the mode race.
        for operation in ('upload', 'exec', 'input'):
            with self.subTest(operation=operation):
                s, shell = session()
                shell.latency = 100
                data = elf()
                calls = {'upload': lambda: s.upload_helper(data, hashlib.sha256(data).hexdigest()),
                         'exec': lambda: s.exec('pwd'), 'input': lambda: s.input(b'y')}
                entered, release = threading.Event(), threading.Event()
                outcome = []
                original = s._operation

                def paused(fn):
                    if threading.current_thread() is worker:
                        entered.set()
                        if not release.wait(2):
                            raise AssertionError('test barrier timed out')
                    return original(fn)

                def run():
                    try:
                        calls[operation]()
                    except BaseException as exc:
                        outcome.append(exc)

                worker = threading.Thread(target=run)
                with patch.object(s, '_operation', side_effect=paused):
                    worker.start()
                    try:
                        self.assertTrue(entered.wait(2))
                        self.assertEqual(s.input(b'x'), 1)
                        self.assertEqual(s.status.mode, 'unknown')
                        count, reads = len(shell.writes), shell.reads
                    finally:
                        release.set()
                        worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(len(shell.writes), count, 'no extra byte after raw input invalidates mode')
                self.assertEqual(shell.reads, reads, 'mode must be rechecked before even reading transport')
                self.assertEqual(len(outcome), 1)
                self.assertIsInstance(outcome[0], c.WrongMode)
                self.assertEqual(s.status.health, 'faulted')
                events = [json.loads(line) for line in s.ev.getvalue().splitlines()]
                self.assertNotIn('upload-start', [e['kind'] for e in events])

    @unittest.skipUnless(os.environ.get('N2L_VGA_ELF'), 'set N2L_VGA_ELF for actual artifact fake transfer')
    def test_actual_helper_through_fake_transport(self):
        data = Path(os.environ['N2L_VGA_ELF']).read_bytes()
        s, shell = session()
        result = s.upload_helper(data, hashlib.sha256(data).hexdigest())
        self.assertEqual(shell.installed, data)
        self.assertEqual(result['chunks'], (len(data)+191)//192)

    def test_success_and_maximum_bounds(self):
        for size in (336, 32768):
            with self.subTest(size=size):
                s, shell = session()
                data = elf(size)
                result = s.upload_helper(data, hashlib.sha256(data).hexdigest())
                self.assertEqual(shell.installed, data)
                self.assertEqual(result['path'], '/tmp/n2l87-87ca0102/vga_text_read')
                self.assertEqual(result['commands'], (size+191)//192+8)
                self.assertLessEqual(result['commands'], 180)
                self.assertLessEqual(shell.chunks, 171)
                self.assertEqual(s.status.health, 'ok')
                self.assertTrue(shell.commands[-1].startswith('chmod 500 '))
                self.assertNotIn(result['path'], shell.commands)  # never execute helper

    def test_failures_stop_without_any_later_write(self):
        for failure in ('capability', 'wc-capability', 'sha-capability', 'existing', 'corrupt', 'truncated', 'interrupted'):
            with self.subTest(failure=failure):
                s, shell = session(failure)
                data = elf()
                with self.assertRaises(c.ConsoleError):
                    s.upload_helper(data, hashlib.sha256(data).hexdigest())
                self.assertIsNone(shell.installed)
                self.assertEqual(s.status.health, 'faulted')
                count = len(shell.writes)
                with self.assertRaises(c.ConsoleError):
                    s.exec('pwd')
                with self.assertRaises(c.ConsoleError):
                    s.upload_helper(data, hashlib.sha256(data).hexdigest())
                self.assertEqual(len(shell.writes), count)
                self.assertFalse(any('rm ' in cmd or 'chmod' in cmd for cmd in shell.commands))
                if failure == 'capability':
                    self.assertEqual(len(shell.commands), 1)
                if failure.endswith('capability'):
                    self.assertFalse(any(cmd.startswith('mkdir') for cmd in shell.commands))
                if failure == 'truncated':
                    self.assertTrue(shell.commands[-1].startswith('wc -c < '))
                if failure == 'corrupt':
                    self.assertTrue(shell.commands[-1].startswith('sha256sum < '))

    def test_cancel_and_single_owner(self):
        s, shell = session()
        def hook(cmd):
            with self.assertRaises(c.Busy):
                s.exec('pwd')
            if cmd.startswith("printf '%s'"):
                s.cancel()
        shell.hook = hook
        data = elf()
        with self.assertRaises(c.ConsoleError):
            s.upload_helper(data, hashlib.sha256(data).hexdigest())
        count = len(shell.writes)
        with self.assertRaises(c.ConsoleError):
            s.exec('pwd')
        self.assertEqual(len(shell.writes), count)
        self.assertIsNone(shell.installed)

    def test_fifteen_second_command_deadline(self):
        s, shell = session()
        shell.hook = lambda cmd: setattr(shell.clock, 'now', shell.clock.now+16)
        data = elf()
        with self.assertRaisesRegex(c.ConsoleError, 'deadline'):
            s.upload_helper(data, hashlib.sha256(data).hexdigest())
        self.assertEqual(len(shell.commands), 1)

    def test_total_deadline_prevents_next_command(self):
        s, shell = session()
        original = s._command
        def delayed(*args):
            body = original(*args)
            shell.clock.now += 2700  # simulated scheduler stall between commands
            return body
        data = elf()
        with patch.object(s, '_command', side_effect=delayed):
            with self.assertRaisesRegex(c.ConsoleError, 'ceiling'):
                s.upload_helper(data, hashlib.sha256(data).hexdigest())
        self.assertEqual(len(shell.commands), 1)
        count = len(shell.writes)
        with self.assertRaises(c.ConsoleError):
            s.exec('pwd')
        self.assertEqual(len(shell.writes), count)

    def test_invalid_artifacts_before_writes(self):
        good = elf()
        variants = [good[:-1], good+bytes(32769), b'x'*100,
                    good[:36]+struct.pack('<I', 1)+good[40:],
                    good[:52]+struct.pack('<I', 3)+good[56:],
                    good[:28]+struct.pack('<I', 0xfffffff0)+good[32:],
                    good.replace(b'rv32i', b'rv64i'),
                    good[:128]+b'\x01\x00'+good[130:]]
        s, shell = session()
        count = len(shell.writes)
        for data in variants:
            with self.assertRaises(ValueError):
                s.upload_helper(data, hashlib.sha256(data).hexdigest())
        with self.assertRaises(ValueError):
            s.upload_helper(good, '0'*64)
        self.assertEqual(len(shell.writes), count)

    def test_cli_validates_before_open_and_retains_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'helper'
            data = elf()
            source.write_bytes(data)
            clock = Clock()
            shell = UploadShell(clock)
            original = c.Session
            def make_session(*args, **kwargs):
                return original(*args, **kwargs, clock=clock, sleep=clock.sleep)
            args = ['--port', 'FAKE', '--output', str(root/'workdir/result'), '--listen', '0',
                    '--mode', 'linux', '--prompt', PROMPT.decode(), '--nonce', '87ca0102',
                    'upload', str(source)]
            with patch.object(c, 'ROOT', root), contextlib.redirect_stdout(io.StringIO()):
                with patch.object(c, 'WindowsSerial', side_effect=AssertionError('must not launch native')):
                    self.assertEqual(c.main(args+['0'*64], opener=lambda _: self.fail('port opened')), 2)
                    for invalid in (bytes(32769), data[:-1], data.replace(b'rv32i', b'rv64i')):
                        source.write_bytes(invalid)
                        self.assertEqual(c.main(args+[hashlib.sha256(invalid).hexdigest()],
                                                opener=lambda _: self.fail('port opened')), 2)
                    source.write_bytes(data)
                self.assertFalse((root/'workdir/result').exists())
                with patch.object(c, 'Session', side_effect=make_session):
                    self.assertEqual(c.main(args+[hashlib.sha256(data).hexdigest()], opener=lambda _: shell), 0)
            self.assertEqual(shell.closed, 1)
            self.assertEqual((root/'workdir/result/helper.elf').read_bytes(), data)
            provenance = json.loads((root/'workdir/result/helper-provenance.json').read_text())
            self.assertEqual(provenance['sha256'], hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    unittest.main()
