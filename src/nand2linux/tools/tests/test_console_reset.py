import io
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from src.nand2linux.tools import n2l_console as core, n2l_console_reset as reset

NONCE = '0123456789abcdef0123456789abcdef'
DMA_REQUEST = reset.dma_request(NONCE)
DMA_MARKER = reset.dma_marker(NONCE)
DMA_COMMIT = reset.dma_commit(NONCE)


class Clock:
    now = 0
    def __call__(self): return self.now
    def sleep(self, value): self.now += value


class Transport:
    port = 'COM987'
    baudrate = 115200
    token = '0123456789abcdef0123456789abcdef'
    native_identity = '123:1dd4986379a2478:' + token
    def __init__(self):
        self.rx = b''
        self.tx = b''
        self.fail = None
        self.banner = reset.BANNER
        self.reply = b'\x06N2L1'
        self.dma_reply = reset.DMA_ID
        self.arming_reply = (core.expected_echo(b'# ', DMA_REQUEST[:-1].decode('ascii'))
                             + DMA_MARKER)
        self.on_write = lambda: None
        self.operations = []
        self.fail_drain = False
        self.fail_drain_at = None
        self.drain_calls = 0
        self.boot_baud = 500000
    def write(self, data):
        self.on_write()
        if self.fail == len(self.tx): raise OSError('uncertain write')
        self.tx += data
        self.operations.append(('write', data))
        if self.tx == reset.REQUEST:
            self.rx += self.arming_reply if self.baudrate == 2000000 else self.banner
        if self.tx == DMA_REQUEST and self.baudrate == 2000000:
            self.rx += self.arming_reply
        if self.tx == reset.REQUEST+b'P': self.rx += self.reply
        if self.tx == DMA_REQUEST+DMA_COMMIT+b'I' and self.baudrate == self.boot_baud:
            self.rx += self.dma_reply
        return 1
    def drain_dma(self, *, deadline):
        self.operations.append(('drain',))
        self.drain_calls += 1
        if self.fail_drain or self.drain_calls == self.fail_drain_at:
            raise OSError('uncertain native TX drain')
    def set_baud(self, baud, *, deadline):
        self.operations.append(('baud', baud))
        self.baudrate = baud
    def read(self, count):
        out, self.rx = self.rx[:count], self.rx[count:]
        return out
    def close(self): pass


class ResetTests(unittest.TestCase):
    def setUp(self):
        nonce_patch = patch.object(reset.secrets, 'token_hex', return_value=NONCE)
        nonce_patch.start()
        self.addCleanup(nonce_patch.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = pathlib.Path(self.tmp.name)
        self.image = self.directory/'helper'
        self.image.write_bytes(b'\x7fELFfake-host-test-only')
        self.profile = dict(schema='n2l.warm-reset-deployment.v1', port='COM987',
            native_identity=Transport.native_identity, native_token=Transport.token,
            source_head='a'*40, sof_sha256='a'*64, rom_bin_sha256='b'*64,
            kernel_sha256='c'*64, deployment_evidence_sha256='d'*64,
            helper_sha256=reset.digest(self.image.read_bytes()),
            helper_source_sha256=reset.digest((reset.ROOT/reset.SOURCE).read_bytes()),
            capability=0x57520100, baud=115200, guest=reset.GUEST)
        self.profile_path = self.directory/'deployment.json'
        self.prepare()
        self.clock = Clock()
        self.transport = Transport()
        self.s = self.session()
        self.commands = []
        def command(cmd, tag, budget):
            self.commands.append((cmd, tag, budget))
            return reset.READY if tag == 'wr_check' else b''
        self.s._command = command

    def prepare(self):
        self.profile_path.write_text(json.dumps(self.profile))
        self.args = (str(self.profile_path), reset.digest(self.profile_path.read_bytes()), str(self.image))
        self.plan = reset.read_plan(self.args)[1]

    def session(self):
        s = core.Session(self.transport, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                         clock=self.clock, sleep=self.clock.sleep, guest_directory=self.directory/'owners')
        s.status.mode = 'linux'
        return s

    def run_reset(self):
        return self.s.warm_reset(self.args, confirmation=self.plan['confirmation'])

    def test_500k_reset_requires_equal_explicit_v2_rates(self):
        self.profile.update(schema='n2l.warm-reset-deployment.v2', baud=500000, rom_baud=500000)
        self.transport.baudrate = self.s.status.baud = 500000
        self.prepare()
        self.assertEqual(self.run_reset()['mode'], 'loader')
        self.assertEqual(self.transport.tx, reset.REQUEST + b'P')
        self.assertEqual(self.s.status.baud, 500000)

    def test_dma_reset_switches_from_runtime_rate_to_one_boot_identity(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.prepare()
        result = self.run_reset()
        self.assertEqual((result['mode'], result['baud']), ('loader', 500000))
        self.assertEqual(self.transport.tx, DMA_REQUEST+DMA_COMMIT+b'I')
        self.assertEqual(self.s.rx.getvalue(), self.transport.arming_reply + reset.DMA_ID)
        self.assertEqual(self.transport.baudrate, self.s.status.baud)
        self.assertFalse(self.s.guest_guard.exists())
        self.assertEqual([op for op in self.transport.operations if op[0] in ('drain', 'baud')],
                         [('drain',), ('drain',), ('baud', 500000)])
        self.assertEqual(self.transport.operations[-1], ('write', b'I'))

    def use_v4(self):
        self.profile.update(schema=reset.DMA_2M_SCHEMA, baud=2000000, rom_baud=2000000,
                            boot_protocol='N2DMA-v1', sof_sha256=reset.production_dma_sof())
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.boot_baud = 2000000
        self.transport.banner = b''
        self.prepare()

    def test_dma_v4_reset_reidentifies_at_2m_without_any_baud_change(self):
        self.use_v4()
        self.assertFalse(self.plan['baud_change'])
        result = self.run_reset()
        self.assertEqual((result['mode'], result['baud']), ('loader', 2000000))
        self.assertEqual(self.transport.tx, DMA_REQUEST+DMA_COMMIT+b'I')
        self.assertEqual(self.s.rx.getvalue(), self.transport.arming_reply + reset.DMA_ID)
        self.assertEqual((self.transport.baudrate, self.s.status.baud), (2000000, 2000000))
        self.assertEqual([op for op in self.transport.operations if op[0] in ('drain', 'baud')],
                         [('drain',), ('drain',)])
        self.assertEqual(self.transport.operations[-1], ('write', b'I'))
        self.assertFalse(self.s.guest_guard.exists())
        self.assertIn(b'one I at 2000000 baud with no host baud change', self.s.ev.getvalue())

    def test_dma_v4_identity_waits_rearm_guard_and_needs_no_set_baud(self):
        self.use_v4()
        self.transport.set_baud = None
        original_drain = self.transport.drain_dma
        original_write = self.transport.write
        drained_at = None

        def drain(*, deadline):
            nonlocal drained_at
            original_drain(deadline=deadline)
            drained_at = self.clock()

        def write(data):
            if data == b'I' and self.transport.tx == DMA_REQUEST+DMA_COMMIT:
                self.assertGreaterEqual(self.clock() - drained_at,
                                        reset.DMA_REARM_GUARD_SECONDS)
            return original_write(data)

        self.transport.drain_dma = drain
        self.transport.write = write
        self.assertEqual(self.run_reset()['mode'], 'loader')

    def test_v4_and_v3_bind_their_boot_rate_to_the_selected_sof(self):
        self.use_v4()
        for changes, message in (({'rom_baud': 500000}, 'v4 DMA reset requires'),
                                 ({'sof_sha256': 'a'*64}, 'must name the selected'),
                                 ({'schema': reset.DMA_SCHEMA, 'rom_baud': 500000}, 'use v4')):
            with self.subTest(changes=changes):
                saved = dict(self.profile)
                self.profile.update(changes)
                with self.assertRaisesRegex(ValueError, message):
                    self.prepare()
                self.profile = saved
        self.assertEqual(self.transport.tx, b'')

    def test_dma_echo_without_helper_marker_never_changes_rate(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.prepare()
        self.transport.arming_reply = core.expected_echo(
            self.s.prompt, DMA_REQUEST[:-1].decode('ascii'))
        with self.assertRaisesRegex(core.ConsoleError, 'deadline waiting for'):
            self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST)
        self.assertEqual(self.transport.baudrate, 2000000)
        self.assertTrue(self.s.guest_guard.exists())

    def test_dma_nonce_is_durable_before_dispatch(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.prepare()
        def check():
            record = json.loads(self.s.guest_guard.path.read_bytes())
            self.assertEqual(record['reset_nonce'], NONCE)
            self.assertEqual(record['command_hex'], DMA_REQUEST.hex())
        self.transport.on_write = check
        self.assertEqual(self.run_reset()['mode'], 'loader')

    def test_dma_wrong_nonce_marker_never_commits(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.prepare()
        self.transport.arming_reply = (core.expected_echo(self.s.prompt,
            DMA_REQUEST[:-1].decode('ascii')) + reset.dma_marker('f'*32))
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST)
        self.assertEqual(self.transport.baudrate, 2000000)
        self.assertTrue(self.s.guest_guard.exists())

    def test_dma_uncertain_commit_write_or_drain_never_replays(self):
        for failed_at in (len(DMA_REQUEST), len(DMA_REQUEST)+len(DMA_COMMIT)-1, None):
            with self.subTest(failed_at=failed_at):
                self.transport = Transport()
                self.transport.baudrate = 2000000
                self.s = self.session()
                self.s.status.baud = 2000000
                self.s._command = lambda cmd, tag, budget: reset.READY if tag == 'wr_check' else b''
                self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                                    rom_baud=500000, boot_protocol='N2DMA-v1')
                self.prepare()
                self.transport.fail = failed_at
                self.transport.fail_drain_at = 2 if failed_at is None else None
                with self.assertRaises(core.ConsoleError): self.run_reset()
                self.assertTrue(self.s.guest_guard.exists())
                self.assertEqual(self.transport.baudrate, 2000000)
                before = self.transport.tx
                with self.assertRaises(core.ConsoleError): self.run_reset()
                self.assertEqual(self.transport.tx, before)
                self.s.guest_guard.path.unlink()

    def test_dma_waits_for_late_checked_helper_marker(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.arming_reply = core.expected_echo(
            self.s.prompt, DMA_REQUEST[:-1].decode('ascii'))
        self.prepare()
        original_read = self.transport.read
        empty_reads = 0

        def read(count):
            nonlocal empty_reads
            if self.transport.tx == DMA_REQUEST and not self.transport.rx:
                empty_reads += 1
                if empty_reads == 20:
                    self.transport.rx += DMA_MARKER
                else:
                    self.clock.sleep(.1)
            return original_read(count)

        self.transport.read = read
        self.assertEqual(self.run_reset()['mode'], 'loader')
        self.assertEqual(self.transport.tx, DMA_REQUEST+DMA_COMMIT+b'I')
        self.assertGreaterEqual(empty_reads, 20)
        self.assertFalse(self.s.guest_guard.exists())

    def test_dma_identity_is_sent_after_rearm_guard(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.prepare()
        original_set_baud = self.transport.set_baud
        original_write = self.transport.write
        switched_at = None

        def set_baud(baud, *, deadline):
            nonlocal switched_at
            original_set_baud(baud, deadline=deadline)
            switched_at = self.clock()

        def write(data):
            if data == b'I' and self.transport.tx == DMA_REQUEST+DMA_COMMIT:
                self.assertIsNotNone(switched_at)
                self.assertGreaterEqual(self.clock() - switched_at,
                                        reset.DMA_REARM_GUARD_SECONDS)
            return original_write(data)

        self.transport.set_baud = set_baud
        self.transport.write = write
        self.assertEqual(self.run_reset()['mode'], 'loader')

    def test_dma_unexpected_echo_suffix_after_marker_keeps_quarantine(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.prepare()
        self.transport.arming_reply += b'/tmp/n2lr'
        with self.assertRaisesRegex(core.ConsoleError, 'arming marker/echo mismatch'):
            self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST)
        self.assertEqual(self.transport.baudrate, 2000000)
        self.assertTrue(self.s.guest_guard.exists())

    def test_dma_prequeued_identity_refuses_probe_and_keeps_guard(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.prepare()
        self.transport.arming_reply += reset.DMA_ID
        with self.assertRaisesRegex(core.ConsoleError, 'arming marker/echo mismatch'):
            self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST)
        self.assertTrue(self.s.guest_guard.exists())
        self.assertEqual(self.s.status.mode, 'reset-pending')

    def test_dma_unexpected_post_request_byte_keeps_quarantine(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.prepare()
        echo = core.expected_echo(self.s.prompt, DMA_REQUEST[:-1].decode('ascii'))
        self.transport.arming_reply = echo + b'?' + DMA_MARKER
        with self.assertRaisesRegex(core.ConsoleError, 'arming marker/echo mismatch'):
            self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST)
        self.assertTrue(self.s.guest_guard.exists())

    def test_dma_failed_native_drain_quarantines_without_rate_change_or_probe(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.transport.fail_drain = True
        self.prepare()
        with self.assertRaises(core.ConsoleError):
            self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST)
        self.assertEqual(self.transport.operations[-1], ('drain',))
        self.assertEqual(self.transport.baudrate, 2000000)
        self.assertTrue(self.s.guest_guard.exists())

    def test_dma_reset_refuses_wrong_rates_and_retains_uncertain_identity(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=115200, boot_protocol='N2DMA-v1')
        with self.assertRaisesRegex(ValueError, 'DMA reset requires'):
            self.prepare()
        self.assertEqual(self.transport.tx, b'')
        self.profile['rom_baud'] = 500000
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.transport.dma_reply = b'N2DMA\x01\x01\n'
        self.prepare()
        with self.assertRaises(core.ConsoleError):
            self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST+DMA_COMMIT+b'I')
        self.assertTrue(self.s.guest_guard.exists())
        self.assertEqual(self.s.status.mode, 'reset-pending')

    def test_dma_late_baud_change_does_not_probe_or_clear_guard(self):
        self.profile.update(schema=reset.DMA_SCHEMA, baud=2000000,
                            rom_baud=500000, boot_protocol='N2DMA-v1')
        self.transport.baudrate = self.s.status.baud = 2000000
        self.transport.banner = b''
        self.prepare()
        self.transport.set_baud = lambda baud, *, deadline: self.clock.sleep(11)
        with self.assertRaises(core.ConsoleError):
            self.run_reset()
        self.assertEqual(self.transport.tx, DMA_REQUEST+DMA_COMMIT)
        self.assertTrue(self.s.guest_guard.exists())
        self.assertEqual(self.s.status.mode, 'reset-pending')

    def test_mixed_reset_rate_and_stale_owner_refused_before_request(self):
        self.profile.update(schema='n2l.warm-reset-deployment.v2', baud=500000, rom_baud=115200)
        with self.assertRaisesRegex(ValueError, 'mixed Linux/ROM'):
            self.prepare()
        self.assertEqual(self.transport.tx, b'')
        self.profile['rom_baud'] = 500000
        self.prepare()
        with self.assertRaises(core.WrongMode):
            self.run_reset()
        self.assertEqual(self.transport.tx, b'')

    def test_success_and_durable_intent_before_every_write(self):
        def check():
            record = json.loads(self.s.guest_guard.path.read_bytes())
            self.assertEqual(record['operation'], 'warm-reset')
            self.assertEqual(record['state'], 'UNKNOWN')
            self.assertEqual(record['profile'], self.profile)
        self.transport.on_write = check
        self.s._bridge_presence = self.s._bridge_provenance()
        self.assertEqual(self.run_reset()['mode'], 'loader')
        self.assertIsNone(self.s._bridge_presence, 'warm reset invalidates earlier bridge proof')
        self.assertEqual(self.transport.tx, reset.REQUEST+b'P')
        self.assertFalse(self.s.guest_guard.exists())
        self.assertEqual([x[1] for x in self.commands], ['wr_sync', 'wr_id', 'wr_check'])
        self.assertEqual(self.s.rx.getvalue(), reset.BANNER+b'\x06N2L1')
        self.assertLess(self.clock(), 45)

    def test_real_windows_startup_identity_admits_exact_owner(self):
        # Exercise the production OPEN parser/record without launching a process
        # or opening serial; only the packet and process boundary are mocked.
        with patch.object(core, 'ownership_directory', return_value=self.directory/'native'), \
             patch.object(core.secrets, 'token_hex', return_value=Transport.token), \
             patch.object(core.subprocess, 'Popen', return_value=Mock()), \
             patch.object(core.os, 'set_blocking'), \
             patch.object(core.WindowsSerial, '_packet', return_value=(
                 'OPEN '+Transport.native_identity+' com queues=65536/4096').encode()):
            native = core.WindowsSerial(self.image, 'COM987')
        # The pre-D2XX bare OPEN names no backend; the host must refuse it.
        with patch.object(core, 'ownership_directory', return_value=self.directory/'native'), \
             patch.object(core.secrets, 'token_hex', return_value=Transport.token), \
             patch.object(core.subprocess, 'Popen', return_value=Mock()), \
             patch.object(core.os, 'set_blocking'), \
             patch.object(core.WindowsSerial, '_packet', return_value=(
                 'OPEN '+Transport.native_identity).encode()), \
             self.assertRaisesRegex(core.ConsoleError, 'identity mismatch'):
            core.WindowsSerial(self.image, 'COM988')
        self.assertIsInstance(native.native_identity, str)
        record = json.loads(native.record.read_bytes())
        self.assertEqual(record['native_pid_start_token'], native.native_identity)
        self.profile['native_identity'] = self.transport.native_identity = native.native_identity
        self.profile['native_token'] = self.transport.token = native.token
        self.prepare()
        self.assertEqual(self.run_reset()['mode'], 'loader')
        self.assertEqual(self.transport.tx, reset.REQUEST+b'P')

    def test_malformed_native_identity_or_embedded_token_refuses_plan(self):
        for value in ({'pid': 123, 'start': 'fake'}, None, '', '123',
                      '0:abc:'+Transport.token, '123:XYZ:'+Transport.token,
                      '123:abc:'+'f'*32, Transport.native_identity+'\n'):
            with self.subTest(identity=value):
                self.profile['native_identity'] = value
                with self.assertRaises(ValueError): self.prepare()
        self.profile['native_identity'] = Transport.native_identity
        for value in ('', 'f'*31, 'F'*32, None):
            with self.subTest(token=value):
                self.profile['native_token'] = value
                with self.assertRaises(ValueError): self.prepare()
        self.assertEqual(self.commands, [])
        self.assertEqual(self.transport.tx, b'')

    def test_changed_native_pid_or_start_refuses_before_any_command(self):
        for value in ('124:1dd4986379a2478:'+Transport.token,
                      '123:1dd4986379a2479:'+Transport.token):
            with self.subTest(identity=value):
                self.transport.native_identity = value
                with self.assertRaises(core.ConsoleError): self.run_reset()
                self.s.status.health = 'ok'
        self.assertEqual(self.commands, [])
        self.assertEqual(self.transport.tx, b'')
        self.assertFalse(self.s.guest_guard.exists())

    def test_real_shell_echo_status_prompt_before_reset(self):
        self.s._command = core.Session._command.__get__(self.s)
        original_write = self.transport.write
        line = bytearray()
        def write(data):
            line.extend(data)
            if b'\n' not in line:
                return 1
            text = bytes(line[:-1]).decode(); line.clear()
            if '; printf ' in text:
                marker = text.split("printf '\\n", 1)[1].split(':', 1)[0]
                body = reset.READY if '--check' in text else b''
                self.transport.rx += (core.expected_echo(self.s.prompt, text) + body +
                                      ('\n'+marker+':0\n').encode()+self.s.prompt)
                return 1
            # Now restore actual request/P fake transport without bypassing Session code.
            self.transport.write = original_write
            for byte in (text+'\n').encode(): original_write(bytes([byte]))
            return 1
        self.transport.write = write
        self.assertEqual(self.run_reset()['mode'], 'loader')
        self.assertEqual(self.transport.tx, reset.REQUEST+b'P')

    def test_cancel_and_baseexception_leave_persistent_intent(self):
        for error in (KeyboardInterrupt(), core.ConsoleError('cancel')):
            self.s = self.session()
            self.s._command = lambda cmd, tag, budget: reset.READY if tag == 'wr_check' else b''
            def fail(): raise error
            self.transport.on_write = fail
            with self.assertRaises(type(error)): self.run_reset()
            self.assertTrue(self.s.guest_guard.exists())
            self.assertEqual(self.transport.tx, b'')
            with self.assertRaises(core.ConsoleError): self.session().input(b'x')
            self.s.guest_guard.path.unlink()

    def test_wrong_check_and_busy_fail_before_request(self):
        self.s._busy = True
        with self.assertRaises(core.Busy): self.run_reset()
        self.s._busy = False
        self.s._command = lambda *args: b'wrong'
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.transport.tx, b'')
        self.assertFalse(self.s.guest_guard.exists())

    def test_late_write_and_nonempty_pending_fail(self):
        self.s._pending = reset.BANNER
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.transport.tx, b'')
        self.s._pending = b''; self.s.status.health = 'ok'
        self.transport.on_write = lambda: self.clock.sleep(3)
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(len(self.transport.tx), 1)
        self.assertTrue(self.s.guest_guard.exists())

    def test_handoff_storage_failure_and_late_quiet_read(self):
        with patch.object(self.s.guest_guard, 'complete', side_effect=OSError('durable removal failed')):
            with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.s.status.mode, 'reset-pending')
        self.assertEqual(self.s.status.health, 'faulted')
        self.assertTrue(self.s.guest_guard.exists())
        with self.assertRaises(core.ConsoleError): self.s.input(b'x')
        self.s.guest_guard.path.unlink()
        self.transport.tx = self.transport.rx = b''
        self.s = self.session()
        self.s._command = lambda cmd, tag, budget: reset.READY if tag == 'wr_check' else b''
        def late_read(count):
            self.clock.sleep(46)
            return b''
        self.transport.read = late_read
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.transport.tx, b'')
        self.assertFalse(self.s.guest_guard.exists())

    def test_p_response_at_or_after_rom_deadline_retains_unknown(self):
        for late in (0, .001):
            self.s = self.session()
            self.s._command = lambda cmd, tag, budget: reset.READY if tag == 'wr_check' else b''
            actual = self.s._read_until
            def read(terminator, deadline, cap):
                value = actual(terminator, deadline, cap)
                if terminator == b'\x06N2L1': self.clock.now = deadline+late
                return value
            self.s._read_until = read
            with self.assertRaises(core.ConsoleError): self.run_reset()
            self.assertEqual(self.s.status.mode, 'reset-pending')
            self.assertTrue(self.s.guest_guard.exists())
            self.s.guest_guard.path.unlink()
            self.transport.tx = self.transport.rx = b''

    def test_each_uncertain_write_boundary_blocks_restart_and_replay(self):
        for index in range(len(reset.REQUEST)+1):
            with self.subTest(index=index):
                self.transport.tx = self.transport.rx = b''
                self.transport.fail = index
                self.s = self.session()
                self.s._command = lambda cmd, tag, budget: reset.READY if tag == 'wr_check' else b''
                with self.assertRaises(core.ConsoleError): self.run_reset()
                self.assertTrue(self.s.guest_guard.exists())
                before = self.transport.tx
                with self.assertRaises(core.ConsoleError): self.s.input(b'x')
                restarted = self.session()
                with self.assertRaises(core.ConsoleError): restarted.input(b'x')
                with self.assertRaises(core.ConsoleError): self.run_reset()
                self.assertEqual(self.transport.tx, before)
                # Test-only teardown, never a product recovery path.
                self.s.guest_guard.path.unlink()

    def test_bad_profile_and_changed_artifact_refuse(self):
        old = json.loads((reset.ROOT/'src/nand2linux/cfg/console_loader.json').read_text())['hardware']
        for key, value in [('sof_sha256', old['sof_sha256']), ('baud', 500000),
                           ('capability', 0), ('helper_source_sha256', 'f'*64)]:
            previous = self.profile[key]
            self.profile[key] = value
            with self.assertRaises(ValueError): self.prepare()
            self.profile[key] = previous
        self.prepare()
        self.image.write_bytes(b'changed')
        with self.assertRaises(ValueError): self.run_reset()
        self.assertEqual(self.transport.tx, b'')

    def test_bad_mode_owner_pending_or_live_refuse_without_command(self):
        changes = [('mode', 'live'), ('baud', 500000), ('port', 'COM986')]
        for key, value in changes:
            old = getattr(self.s.status, key)
            setattr(self.s.status, key, value)
            with self.assertRaises(core.ConsoleError): self.run_reset()
            setattr(self.s.status, key, old); self.s.status.health = 'ok'
        self.s.live_state = {'end': False}
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.commands, [])
        self.assertEqual(self.transport.tx, b'')

    def test_native_owner_and_confirmation_mismatch_no_write(self):
        with self.assertRaises(ValueError):
            self.s.warm_reset(self.args, confirmation='f'*64)
        self.transport.token = 'replacement'
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.commands, [])
        self.assertEqual(self.transport.tx, b'')

    def test_tui_plan_confirmation_routes_only_explicit_reset(self):
        from src.nand2linux.tools.n2l_console_tui import Controller
        ctl = Controller()
        ctl.command('/warm-reset '+' '.join(self.args))
        with patch.object(ctl, 'submit') as submit:
            ctl.command('/confirm '+self.plan['confirmation'])
            submit.assert_called_once_with('warm-reset', (self.args, self.plan))
        ctl.live_blocked = True
        with self.assertRaises(core.Busy): ctl.command('/warm-reset '+' '.join(self.args))

    def test_console_contract_and_reset_have_separate_dispatch_and_confirmation(self):
        from src.nand2linux.tools.n2l_console_tui import Controller
        ctl = Controller()
        with patch.object(ctl, 'submit') as submit:
            self.assertTrue(ctl.command('/console-input persistent-v1'))
            self.assertEqual(ctl.console_input, 'persistent-v1')
            self.assertIsNone(ctl.pending_program)
            submit.assert_not_called()
            self.assertTrue(ctl.command('/warm-reset '+' '.join(self.args)))
            self.assertEqual(ctl.pending_program, (self.args, self.plan))
            self.assertEqual(ctl.console_input, 'persistent-v1')
            submit.assert_not_called()
            # Selecting a contract invalidates an old confirmation, never resets.
            self.assertTrue(ctl.command('/console-input legacy'))
            self.assertIsNone(ctl.pending_program)
            with self.assertRaises(ValueError):
                ctl.command('/confirm '+self.plan['confirmation'])
            submit.assert_not_called()
            ctl.command('/warm-reset '+' '.join(self.args))
            ctl.command('/confirm '+self.plan['confirmation'])
            submit.assert_called_once_with('warm-reset', (self.args, self.plan))
            self.assertEqual(ctl.console_input, 'legacy')
        ctl.closing = True
        for command in ('/console-input persistent-v1', '/warm-reset '+' '.join(self.args)):
            with self.subTest(command=command), self.assertRaises(core.Busy):
                ctl.command(command)

    def test_stale_rx_and_failed_persist_never_dispatch(self):
        self.transport.rx = reset.BANNER
        with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.s.rx.getvalue(), reset.BANNER)
        self.assertEqual(self.transport.tx, b'')
        self.s.status.health = 'ok'
        with patch.object(self.s.guest_guard, 'begin', side_effect=OSError('fsync')):
            with self.assertRaises(core.ConsoleError): self.run_reset()
        self.assertEqual(self.transport.tx, b'')

    def test_missing_banner_wrong_p_and_prequeued_ack_remain_unknown(self):
        for banner, reply in [(b'partial', b''), (reset.BANNER, b'bad'),
                              (reset.BANNER+b'\x06N2L1', b'\x06N2L1')]:
            self.transport.tx = self.transport.rx = b''
            self.transport.banner, self.transport.reply = banner, reply
            self.s = self.session()
            self.s._command = lambda cmd, tag, budget: reset.READY if tag == 'wr_check' else b''
            with self.assertRaises(core.ConsoleError): self.run_reset()
            self.assertTrue(self.s.guest_guard.exists())
            self.s.guest_guard.path.unlink()


class ActualCHelper(unittest.TestCase):
    def test_actual_single_store_logic(self):
        # Include actual production body with fake volatile reads/writes; never open /dev/mem.
        source = reset.ROOT/reset.SOURCE
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <poll.h>
#include <stdio.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>
static unsigned writes;
static unsigned announcements;
static unsigned drains;
static unsigned sleeps;
static int tail_error;
static int input_mode;
static int flush_error;
static unsigned tty_sets;
static const char *nonce="0123456789abcdef0123456789abcdef";
static volatile uint32_t *where;
static uint32_t value;
static void store(volatile uint32_t *p, uint32_t v) {
    assert(announcements==drains && drains==sleeps);
    writes++; where=p; value=v;
}
static ssize_t mock_write(int fd, const void *buf, size_t count) {
    assert(fd==STDOUT_FILENO);
    char expected[96];
    int n=snprintf(expected,sizeof(expected),"N2L_RESET_ARMING 57520100 00000040 %s\n",nonce);
    assert((count==35 && memcmp(buf,"N2L_RESET_ARMING 57520100 00000040\n",35)==0) ||
           (count==(size_t)n && memcmp(buf,expected,count)==0));
    announcements++;
    return (ssize_t)count;
}
static int mock_tcdrain(int fd) { assert(fd==STDOUT_FILENO && announcements==drains+1); drains++; return 0; }
static int mock_nanosleep(const struct timespec *req, struct timespec *rem) {
    (void)rem;
    assert(req->tv_sec==0 && req->tv_nsec==10000000 && drains==sleeps+1);
    sleeps++;
    if (tail_error) { errno=EIO; return -1; }
    return 0;
}
static int mock_tcgetattr(int fd, struct termios *t) {
    assert(fd==STDIN_FILENO); memset(t,0,sizeof(*t)); t->c_lflag=ECHO;
    return 0;
}
static int mock_tcsetattr(int fd, int when, const struct termios *t) {
    assert(fd==STDIN_FILENO && when==TCSANOW);
    if (tty_sets++%2==0) assert(!(t->c_lflag&ECHO) && (t->c_lflag&ICANON));
    else assert(t->c_lflag&ECHO);
    return 0;
}
static int mock_tcflush(int fd, int queue) {
    assert(fd==STDIN_FILENO && queue==TCIFLUSH);
    return flush_error ? -1 : 0;
}
static int mock_poll(struct pollfd *p, nfds_t count, int timeout) {
    assert(count==1 && p->fd==STDIN_FILENO && timeout==10000);
    p->revents=POLLIN;
    return input_mode==2 ? 0 : 1;
}
static ssize_t mock_read(int fd, void *buf, size_t size) {
    assert(fd==STDIN_FILENO);
    char line[64];
    int n=snprintf(line,sizeof(line),"N2L_RESET_COMMIT %s\n",nonce);
    if (input_mode==1) line[17]='f';
    assert(size>(size_t)n); memcpy(buf,line,(size_t)n);
    return n;
}
#define N2L_RESET_READ(p) (*(p))
#define N2L_RESET_WRITE(p,v) store(p,v)
#define write mock_write
#define tcdrain mock_tcdrain
#define nanosleep mock_nanosleep
#define tcgetattr mock_tcgetattr
#define tcsetattr mock_tcsetattr
#define tcflush mock_tcflush
#define poll mock_poll
#define read mock_read
#define main production_main
#include "SOURCE"
#undef main
int main(void) {
    volatile uint32_t regs[3] = {0x57520100, 0x40, 0};
    assert(request_once(regs, 0, NULL)==0 && writes==0 && announcements==0);
    for (unsigned bit=0; bit<32; bit++) {
        regs[0]=0x57520100u^(1u<<bit);
        assert(request_once(regs, 1, NULL)==1 && writes==0);
        assert(request_once(regs, 2, NULL)==1 && writes==0 && announcements==0);
        assert(request_once(regs, 3, nonce)==1 && writes==0 && announcements==0);
    }
    regs[0]=0x57520100;
    for (unsigned bit=0; bit<32; bit++) {
        regs[1]=0x40u^(1u<<bit);
        assert(request_once(regs, 1, NULL)==1 && writes==0);
        assert(request_once(regs, 2, NULL)==1 && writes==0 && announcements==0);
        assert(request_once(regs, 3, nonce)==1 && writes==0 && announcements==0);
    }
    regs[1]=0x40;
    tail_error=1;
    assert(request_once(regs, 1, NULL)==1 && writes==0 && announcements==1);
    assert(request_once(regs, 2, NULL)==1 && writes==0 && announcements==2);
    tail_error=0;
    assert(request_once(regs, 2, NULL)==0 && writes==0 && announcements==3);
    assert(announcements==drains && drains==sleeps);
    assert(request_once(regs, 1, NULL)==2 && writes==1 && announcements==4);
    assert(where==regs+2 && value==0x5741524d);
    flush_error=1;
    assert(request_once(regs,3,nonce)==1 && writes==1 && announcements==4);
    flush_error=0; input_mode=2;
    assert(request_once(regs,3,nonce)==1 && writes==1 && announcements==5);
    input_mode=1;
    assert(request_once(regs,3,nonce)==1 && writes==1 && announcements==6);
    input_mode=0;
    assert(request_once(regs,3,nonce)==2 && writes==2 && announcements==7);
    assert(tty_sets==8 && where==regs+2 && value==0x5741524d);
    assert(valid_nonce(nonce) && !valid_nonce("invalid") && !valid_nonce("FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"));
    char *bad[]={"n2lr", "--address", 0};
    assert(production_main(2,bad)==64 && writes==2);
    char *missing[]={"n2lr", "--request-ack", 0};
    assert(production_main(2,missing)==64 && writes==2);
    char *invalid[]={"n2lr", "--request-ack", "invalid", 0};
    assert(production_main(3,invalid)==64 && writes==2);
    return 0;
}
'''.replace('SOURCE', str(source))
        with tempfile.TemporaryDirectory() as tmp:
            c = pathlib.Path(tmp)/'test.c'; binary = pathlib.Path(tmp)/'test'
            c.write_text(harness)
            compiled = subprocess.run(['/usr/bin/gcc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                                       str(c), '-o', str(binary)], capture_output=True, timeout=5)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            self.assertEqual(compiled.stderr, b'')
            result = subprocess.run([str(binary)], capture_output=True, timeout=2)
            self.assertEqual(result.returncode, 0, result.stderr)
