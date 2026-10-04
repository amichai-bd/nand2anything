"""Record corruption, one-window ownership and durable uncertainty contracts.

These boundaries are new to Files: existing relay tests cannot catch an old
mailbox daemon ACKing a request without publishing a response, or WRITE replay.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_mailbox_wire as wire
from src.nand2linux.tools import n2l_mailbox_transport as transport
from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_mailbox_session as service
from src.nand2linux.tools.tests.test_n2l_console import Clock, Shell

# Durable guard/record files live below the repository's own workdir, never
# below whatever directory the runner happens to start from.
MAILBOX = Path(__file__).resolve().parents[4] / 'workdir/mailbox'


def setUpModule():
    MAILBOX.mkdir(parents=True, exist_ok=True)


def readiness_body(epoch=123, *, start=456, actual_start=456, state=b'S'):
    return (f'n2l-mailbox-files-v2 123 {start} {epoch:016x}\n'.encode()+
            b'123 (n2l hostd) '+state+b' '+b'0 '*18+str(actual_start).encode()+
            b' 0 0\nN2L_INBOX_READY\n')


class ReadyShell(Shell):
    def __init__(self, clock, **kw):
        super().__init__(clock, **kw)
        self.ready_body = readiness_body()
        self.helper = False  # default: an older image without /usr/bin/n2l-files-preflight
        self.commands = []

    def execute(self, cmd):
        self.commands.append(cmd)
        if cmd == service.READY_COMMAND or (self.helper and cmd == service.HELPER_COMMAND):
            return self.ready_body.replace(b'\n', b'\r\n'), b'0'
        return super().execute(cmd)


class ReadinessTests(unittest.TestCase):
    def test_helper_when_installed_and_inline_only_after_not_found(self):
        for helper, body in ((True, readiness_body()), (False, readiness_body()), (True, b''), (False, b'')):
            with self.subTest(helper=helper, ready=bool(body)):
                clock = Clock(); target = ReadyShell(clock, prompt=b'# ')
                target.helper, target.ready_body = helper, body
                session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                    clock=clock, sleep=clock.sleep)
                session.status.mode = 'linux'
                if body:
                    self.assertEqual(service.preflight(session), 123)
                else:
                    with self.assertRaises(service.NotReady): service.preflight(session)
                self.assertEqual(target.commands, [service.HELPER_COMMAND] + ([] if helper else [service.READY_COMMAND]),
                                 'a not-ready helper reply is final; only a missing helper types the inline line')
                self.assertLessEqual(len(service.HELPER_COMMAND), 80)
                self.assertEqual((session.status.mode, session.status.health), ('linux', 'ok'))

    def test_birth_identity_and_exact_marker(self):
        self.assertEqual(service.ready_epoch(readiness_body()), 123)
        for body in (b'', readiness_body(epoch=0), readiness_body(start=455),
                     readiness_body(state=b'Z'), readiness_body().replace(b'000000000000007b', b'7B'),
                     readiness_body()+b'extra\n', readiness_body().replace(b'123 (', b'124 (')):
            with self.subTest(body=body), self.assertRaises(service.NotReady):
                service.ready_epoch(body)

    def test_checked_refusal_keeps_linux_and_controller_healthy_without_claim(self):
        from src.nand2linux.tools.n2l_console_tui import Controller
        with tempfile.TemporaryDirectory(dir=MAILBOX) as directory:
            for body in (b'', readiness_body(start=455), readiness_body(state=b'Z')):
                clock = Clock(); target = ReadyShell(clock, prompt=b'# ')
                target.port = 'FAKE-MB02'
                target.ready_body = body
                session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                    clock=clock, sleep=clock.sleep, guest_directory=directory)
                session.status.mode = 'linux'
                controller = Controller(port='FAKE-MB02')
                controller.session = session
                controller.live_controls = service.MailboxControls()
                with patch.object(service, 'BridgeMemory') as bridge:
                    controller.submit('mailbox-files')
                    controller.thread.join(timeout=5); controller.poll()
                    self.assertFalse(controller.busy)
                    self.assertIn('not ready', controller.results['mailbox-files']['error'])
                    bridge.assert_not_called()
                self.assertEqual((session.status.mode, session.status.health), ('linux', 'ok'))
                self.assertFalse(controller.live_blocked)
                self.assertFalse(session.guest_guard.exists())

    def test_bad_checked_shell_status_remains_uncertain(self):
        clock = Clock(); target = ReadyShell(clock, prompt=b'# ', status_fail=True)
        session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
            clock=clock, sleep=clock.sleep)
        session.status.mode = 'linux'
        with patch.object(service, 'BridgeMemory') as bridge, self.assertRaises(core.ConsoleError):
            service.run(session, service.MailboxControls(), lambda *_: None)
        bridge.assert_not_called()
        self.assertEqual(session.status.health, 'faulted')

    def test_shell_rechecks_inbox_and_marker_metadata_each_interval(self):
        # Run the actual readonly shell expression against private paths and our
        # live process; map only expected root UID to the native test user's UID.
        with tempfile.TemporaryDirectory(dir=MAILBOX) as directory:
            root = Path(directory).resolve(); inbox = root/'inbox'; marker = root/'ready'
            inbox.mkdir(mode=0o700)
            start = Path('/proc/self/stat').read_bytes().rpartition(b') ')[2].split()[19]
            marker.write_bytes(b'n2l-mailbox-files-v2 '+str(os.getpid()).encode()+b' '+start+b' 000000000000007b\n')
            marker.chmod(0o600)
            from src.nand2linux.tools.tests.test_n2l_build_run import guest_shell, install_helper
            owner = [('/tmp/n2l-inbox', str(inbox)), ('/run/n2l-hostd.ready', str(marker)),
                     ('test "$3" = 0', f'test "$3" = {os.getuid()}')]
            command = service.READY_COMMAND
            for old, new in owner:
                command = command.replace(old, new)
            bindir = install_helper(service.HELPER, root/'bin', owner)
            def check(ready):
                result = subprocess.run(['sh', '-c', command], capture_output=True, timeout=2)
                self.assertEqual(result.returncode, 0)
                helper = guest_shell(service.HELPER_COMMAND, bindir)
                def stable(body):  # the live process's counters move between the two runs
                    lines = body.split(b'\n')
                    if len(lines) == 4:
                        head, _, tail = lines[1].rpartition(b') ')
                        lines[1] = head + b') ' + tail.split()[19]
                    return lines
                self.assertEqual((helper.returncode, stable(helper.stdout), helper.stderr),
                                 (0, stable(result.stdout), result.stderr), 'helper differs from the inline command')
                if ready:
                    self.assertEqual(service.ready_epoch(result.stdout), 123)
                else:
                    with self.assertRaises(service.NotReady): service.ready_epoch(result.stdout)
            check(True)
            inbox.chmod(0o755); check(False)
            inbox.chmod(0o700); check(True)
            inbox.rmdir(); inbox.symlink_to(root, target_is_directory=True); check(False)
            inbox.unlink(); check(False)
            inbox.write_text('not a directory'); check(False)
            inbox.unlink(); inbox.mkdir(mode=0o700)
            marker.chmod(0o644); check(False)
            marker.chmod(0o600); check(True)
            wrong = (f'test "$3" = {os.getuid()}', f'test "$3" = {os.getuid()+1}')
            command = command.replace(*wrong)
            install_helper(service.HELPER, bindir, owner[:2] + [('test "$3" = 0', wrong[1])])
            check(False)
            command = command.replace(wrong[1], wrong[0])
            install_helper(service.HELPER, bindir, owner)
            good = marker.read_bytes()
            marker.write_bytes(good.replace(str(os.getpid()).encode()+b' ', b'2147483647 '))
            check(False)  # stale PID has no live /proc identity
            marker.write_bytes(good); check(True)
            moved = root/'real-ready'; marker.rename(moved); marker.symlink_to(moved); check(False)
            marker.unlink(); check(False)


class Memory(transport.Operations):
    def __init__(self):
        self.window = bytearray(65536)
        self.registers = {0: 0x4d420100, 4: 0, 8: 0}
        self.writes = []
        self.reply = self.respond

    def read32(self, address):
        return self.registers.get(address-transport.MAILBOX, 0)

    def write32(self, address, value):
        self.writes.append((address, value))
        self.registers[address-transport.MAILBOX] = value
        if address == transport.MAILBOX+8:
            self.registers[4] = 1
            request = bytes(self.window[:self.registers[16]])
            response = self.reply(request)
            if response is not None:
                self.window[:len(response)] = response
                self.registers[4] = 0

    def write(self, address, data, *, accepted=None):
        self.writes.append((address, data))
        if address == transport.WINDOW:
            self.window[:len(data)] = data
            if accepted is not None:
                accepted(len(data))
        else:
            for at in range(0, len(data), 4):
                self.registers[address-transport.MAILBOX+at] = int.from_bytes(data[at:at+4], 'little')

    def descriptor(self):
        """The committed 32-byte descriptor digest (registers +0x40..+0x5c)."""
        return b''.join(self.registers.get(64+4*i, 0).to_bytes(4, 'little') for i in range(8))

    def read(self, address, count):
        start = address-transport.WINDOW
        return bytes(self.window[start:start+count])

    @staticmethod
    def respond(data):
        request = wire.Record.decode(data, response=False)
        if request.version != 2:  # a v2-only daemon: bare version-2 MALFORMED
            return wire.Record(request.opcode, request.transaction, 123, request.nonce,
                               wire.MALFORMED.to_bytes(4, 'little'), True).encode()
        body = wire.CAPABILITY if request.opcode == wire.HELLO else b''
        return wire.Record(request.opcode, request.transaction, 123, request.nonce,
                           bytes(4)+body, True).encode()


class FilesBridgeProofTests(unittest.TestCase):
    def closed_session(self, failure=None):
        from src.nand2linux.tools.tests.test_n2l_mailbox_native import PacketBridge
        from src.nand2linux.tools.n2l_console_tui import Controller
        directory = tempfile.TemporaryDirectory(dir=MAILBOX)
        self.addCleanup(directory.cleanup)
        memory = Memory()
        if failure == 'close':
            original = memory.reply
            def reply(raw):
                request = wire.Record.decode(raw, response=False)
                if request.opcode == wire.CLOSE:
                    return wire.Record(request.opcode, request.transaction, 123, request.nonce,
                                       (9).to_bytes(4, 'little'), True).encode()
                return original(raw)
            memory.reply = reply
        target = PacketBridge(memory)
        original_write = target.write_bridge
        def write(packet, *, deadline):
            count = original_write(packet, deadline=deadline)
            if packet[2] == hb.CMD['PING']:
                claim = int.from_bytes(packet[8:12], 'little') != 0
                if failure == 'claim-version' and claim:
                    target.rx[8] = 99
                elif failure == 'release-owned' and not claim:
                    target.rx[10] |= 2
                elif failure == 'release-write' and not claim:
                    raise OSError('release delivery unresolved')
                target.rx[14:16] = hb.crc16(target.rx[:14]).to_bytes(2, 'big')
            return count
        target.write_bridge = write
        session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
            clock=target.shell.clock, sleep=target.shell.clock.sleep, guest_directory=directory.name)
        session.status.mode = 'linux'
        controller = Controller(port=target.port)
        controller.session = session
        controller.model.status = core.Status(**session.status.as_dict())
        controller.live_controls = service.MailboxControls()
        controller.live_controls.exit.set()
        if failure is not None:
            session.record_mailbox_version(4)  # an earlier proof the failing interval must end
        # Exercise actual HELLO/OPEN/CLOSE and packet claim/release. There are
        # no file operations here; the mounted native test covers real Copy.
        completion = (patch.object(session, '_guest_complete', side_effect=OSError('guard unresolved'))
                      if failure == 'guard' else patch.object(session, '_guest_complete', wraps=session._guest_complete))
        with patch.object(service.Pump, 'open', lambda pump, expected: pump.mailbox.open(expected)), completion:
            controller.submit('mailbox-files')
            controller.thread.join(3)
            self.assertFalse(controller.thread.is_alive())
            controller.poll()
        return session, controller

    def test_closed_files_proof_is_required_and_stale_owner_cannot_run_bridge(self):
        session, controller = self.closed_session()
        self.assertIsNone(controller.results['mailbox-files']['error'])
        events = [json.loads(line) for line in session.ev.getvalue().splitlines()]
        self.assertEqual([e['phase'] for e in events if e['kind'] == 'mailbox-files-phase'],
                         ['preflight', 'claim', 'hello-open', 'service', 'close', 'release'])
        summary, = [e for e in events if e['kind'] == 'mailbox-files-timing']
        self.assertEqual((summary['outcome'], sorted(summary['requests'])), ('closed', ['close', 'hello', 'open']))
        self.assertEqual(session._bridge_presence, session._bridge_provenance())
        self.assertTrue(controller.bridge_present)
        self.assertIsNone(session._foreground_run)
        payload = b'/tmp/n2l-inbox/demo 12 0\n'
        session.input(payload, approved_run=core.ApprovedRunInput(payload, '/tmp/n2l-inbox/demo', 'a' * 64))
        self.assertTrue(session.foreground_bridge_ready())
        session.t.native_identity = {'owner': 'replacement'}
        self.assertFalse(session.can_bridge())
        self.assertIsNone(session._foreground_run)

    def test_failed_or_unsupported_files_never_publish_bridge_proof(self):
        for failure in ('claim-version', 'close', 'release-owned', 'release-write', 'guard'):
            with self.subTest(failure=failure):
                session, controller = self.closed_session(failure)
                self.assertIsNotNone(controller.results['mailbox-files']['error'])
                self.assertIsNone(session._bridge_presence)
                self.assertIsNone(session._foreground_run)
                self.assertIsNone(controller.bridge_present)
                self.assertTrue(session.guest_guard.exists())
                self.assertFalse(session.can_bridge())
                self.assertIsNone(session.mailbox_version(), 'an unchecked interval proves no version')
        self.assertNotIn(b'bridge-presence-verified', session.ev.getvalue())

    def test_a_checked_close_proves_its_files_version_until_the_guest_may_change(self):
        session, controller = self.closed_session()
        self.assertIsNone(controller.results['mailbox-files']['error'])
        self.assertEqual(session.mailbox_version(), 2)  # the scripted daemon is v2-only
        self.assertIn(b'"files_version": 2', session.ev.getvalue())
        session._bridge_presence = None  # a later bridge operation ends its presence, not the proof
        session.t.token = 0x5a5a         # and a bridge claim, which this fake records as t.token
        self.assertEqual(session.mailbox_version(), 2)
        session.t.native_identity = {'owner': 'replacement'}  # another native owner is another transport
        self.assertIsNone(session.mailbox_version())
        del session.t.native_identity
        self.assertEqual(session.mailbox_version(), 2)
        session._operation(lambda: None, invalidate_bridge=True)  # DMA load, reset or loader
        self.assertIsNone(session.mailbox_version())

    def test_the_real_dma_load_path_ends_the_proof(self):
        from src.nand2linux.tools import n2l_console_dma as dma
        from src.nand2linux.tools.tests import test_n2l_dma_transfer as wire_test
        session, controller = self.closed_session()
        self.assertEqual(session.mailbox_version(), 2)
        with tempfile.TemporaryDirectory(dir=MAILBOX) as directory:
            args = []
            for role, payload in wire_test.IMAGES.items():
                path = Path(directory) / role
                path.write_bytes(payload)
                args += [str(path), hashlib.sha256(payload).hexdigest()]
            prepared, plan = dma.read_plan(args + ['LOADER_READY'], production=False)
        for name in ('write_dma', 'drain_dma', 'read_binary', 'set_baud'):
            setattr(session.t, name, lambda *a, **k: None)
        # The checked Linux shell is no idle boot loader: the load is refused inside
        # its operation, after the operation already ended any guest proof.
        with self.assertRaisesRegex(Exception, 'idle boot loader'):
            dma.execute(session, prepared, plan, confirmation=plan['confirmation'], loader_ready=True)
        self.assertIsNone(session.mailbox_version())
        self.other_session_has_no_proof(session)

    def test_the_real_reset_and_loader_paths_end_the_proof(self):
        """Only plan parsing is stubbed; each real execute() refuses the checked Linux shell
        inside its operation, after that operation already ended the proof."""
        import types
        from unittest.mock import patch
        from src.nand2linux.tools import n2l_console_loader as loader, n2l_console_reset as reset
        profile = dict(schema=sorted(reset.DMA_SCHEMAS)[0], baud=-1, port='not-this-port',
                       native_identity=None, native_token=None)
        reset_plan = dict(confirmation='reviewed', profile=profile, baud_change=False)
        with patch.object(reset, 'read_plan', return_value=(None, reset_plan)):
            session, _ = self.closed_session()
            self.assertEqual(session.mailbox_version(), 2)
            with self.assertRaisesRegex(core.WrongMode, 'reset needs verified Linux'):
                reset.execute(session, [], confirmation='reviewed')
            self.assertIsNone(session.mailbox_version())
        with patch.object(loader, 'plan', return_value=dict(confirmation='reviewed')):
            session, _ = self.closed_session()
            self.assertEqual(session.mailbox_version(), 2)
            for name in ('write_loader', 'read_binary', 'set_baud'):
                setattr(session.t, name, lambda *a, **k: None)
            with self.assertRaisesRegex(core.ConsoleError, 'loader admission refused outside unknown/loader mode'):
                from src.nand2linux.tools.tests import loader_profile_fixture as fixture
                loader.execute(session, types.SimpleNamespace(profile=fixture.PROFILE), 'load', 2000000,
                               confirmation='reviewed', loader_ready=True)
            self.assertIsNone(session.mailbox_version())

    def other_session_has_no_proof(self, session):
        directory = tempfile.TemporaryDirectory(dir=MAILBOX)
        self.addCleanup(directory.cleanup)
        other = core.Session(session.t, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                             clock=session.clock, sleep=session.sleep, guest_directory=directory.name)
        other._mailbox_proof = session._mailbox_proof
        self.assertIsNone(other.mailbox_version(), 'another Session never inherits the proof')


class HelloDiagnosticTests(unittest.TestCase):
    def make_session(self, *, reply=None, release_failure=False):
        from src.nand2linux.tools.tests.test_n2l_mailbox_native import PacketBridge
        directory = tempfile.TemporaryDirectory(dir=MAILBOX)
        self.addCleanup(directory.cleanup)
        memory = Memory()
        if reply is not None:
            memory.reply = reply
        target = PacketBridge(memory)
        if release_failure:
            original = target.write_bridge
            def write(packet, *, deadline):
                releasing = (packet[2] == hb.CMD['PING'] and
                             int.from_bytes(packet[4:8], 'little') == target.token and target.token != 0)
                count = original(packet, deadline=deadline)
                if releasing:
                    # A release response claiming ownership is not proof.
                    target.rx[10] |= 2
                    target.rx[14:16] = hb.crc16(target.rx[:14]).to_bytes(2, 'big')
                return count
            target.write_bridge = write
        session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
            clock=target.shell.clock, sleep=target.shell.clock.sleep, guest_directory=directory.name)
        session.status.mode = 'linux'
        return session, target, memory

    def test_one_hello_commits_seq_and_checked_reply_then_releases(self):
        from src.nand2linux.tools.n2l_console_tui import Controller
        session, target, memory = self.make_session()
        controller = Controller(port=target.port)
        controller.session = session
        controller.command('/mailbox-hello')
        controller.thread.join(3)
        self.assertFalse(controller.thread.is_alive())
        controller.poll()
        result = controller.results['mailbox-hello']['result']
        self.assertIsNone(controller.results['mailbox-hello']['error'])
        self.assertEqual((result['before_seq'], result['committed_seq'], result['after_seq']), (0, 1, 1))
        self.assertEqual((result['before_status'], result['after_status'], result['response_status']), (0, 0, wire.OK))
        self.assertEqual((result['response_transaction'], result['response_epoch'], result['expected_epoch']), (1, 123, 123))
        self.assertEqual(result['response_nonce'], f'{wire.Record.decode(bytes(memory.window[:64+len(wire.CAPABILITY)+4]), response=True).nonce:016x}')
        self.assertEqual(result['response_sha256'], hashlib.sha256(memory.window[:64+len(wire.CAPABILITY)+4]).hexdigest())
        self.assertTrue(result['released'])
        self.assertEqual(target.token, 0)
        self.assertEqual([x[1] for x in memory.writes if x[0] == transport.MAILBOX+8], [1])
        self.assertFalse(session.guest_guard.exists())
        self.assertEqual(session._bridge_presence, session._bridge_provenance())
        self.assertIn(b'mailbox-hello-verified', session.ev.getvalue())

    def test_malformed_reply_is_quarantined_without_replay_or_release_proof(self):
        def corrupt(raw):
            value = bytearray(Memory.respond(raw)); value[40] ^= 1
            return bytes(value)
        session, target, memory = self.make_session(reply=corrupt)
        session._bridge_presence = session._bridge_provenance()
        with self.assertRaises(core.ConsoleError):
            service.hello_diagnostic(session, lambda *_: None)
        self.assertEqual(len([x for x in memory.writes if x[0] == transport.MAILBOX+8]), 1)
        self.assertTrue(session.guest_guard.exists())
        self.assertIsNone(session._bridge_presence)
        self.assertNotEqual(target.token, 0)
        self.assertEqual((session.status.mode, session.status.health), ('unknown', 'faulted'))

    def test_failed_release_retains_guard_and_no_bridge_proof(self):
        session, target, memory = self.make_session(release_failure=True)
        with self.assertRaises(core.ConsoleError):
            service.hello_diagnostic(session, lambda *_: None)
        self.assertEqual(len([x for x in memory.writes if x[0] == transport.MAILBOX+8]), 1)
        self.assertTrue(session.guest_guard.exists())
        self.assertIsNone(session._bridge_presence)
        self.assertNotIn(b'mailbox-hello-verified', session.ev.getvalue())

    def test_checked_not_ready_refuses_without_claim_and_stays_healthy(self):
        session, target, memory = self.make_session()
        target.shell.ready_body = b''
        with self.assertRaises(service.NotReady):
            service.hello_diagnostic(session, lambda *_: None)
        self.assertEqual(target.requests, [])
        self.assertEqual(memory.writes, [])
        self.assertEqual((session.status.mode, session.status.health), ('linux', 'ok'))
        self.assertFalse(session.guest_guard.exists())

    def test_changed_daemon_epoch_is_quarantined(self):
        def changed(raw):
            request = wire.Record.decode(raw, response=False)
            return wire.Record(request.opcode, request.transaction, 124, request.nonce,
                               bytes(4)+wire.CAPABILITY, True).encode()
        session, target, memory = self.make_session(reply=changed)
        with self.assertRaises(core.ConsoleError):
            service.hello_diagnostic(session, lambda *_: None)
        self.assertEqual(len([x for x in memory.writes if x[0] == transport.MAILBOX+8]), 1)
        self.assertTrue(session.guest_guard.exists())
        self.assertIsNone(session._bridge_presence)


class CodecTests(unittest.TestCase):
    def test_independent_header_digest_and_mutation_matrix(self):
        # Header encoded independently with a literal wire vector.
        prefix = bytes.fromhex('4e324d5102000100070000000000000000000000000000000800000000000000')
        expected = prefix+hashlib.sha256(prefix).digest()
        request = wire.Record(wire.HELLO, 7, 0, 8)
        self.assertEqual(request.encode(), expected)
        self.assertEqual(wire.Record.decode(expected, response=False), request)
        for offset in range(len(expected)):
            bad = bytearray(expected); bad[offset] ^= 0x80
            with self.subTest(offset=offset), self.assertRaises(live.ProtocolError):
                wire.Record.decode(bytes(bad), response=False)
        for bad in (expected[:-1], expected+b'\0', bytes(65537)):
            with self.assertRaises(live.ProtocolError):
                wire.Record.decode(bad, response=False)

    def test_response_identity_epoch_status(self):
        request = wire.Record(wire.EXCHANGE, 1, 99, 8)
        for op, tx, epoch, nonce, body in ((1, 1, 99, 8, bytes(4)), (3, 2, 99, 8, bytes(4)),
                (3, 1, 100, 8, bytes(4)), (3, 1, 99, 9, bytes(4)), (3, 1, 99, 8, b'\1\0\0\0x')):
            value = wire.Record(op, tx, epoch, nonce, body, True)
            with self.assertRaises(live.ProtocolError):
                wire.reply(request, value.encode())
        stale = wire.Record(3, 1, 100, 8, struct.pack('<I', wire.STALE_EPOCH), True)
        self.assertEqual(wire.reply(request, stale.encode())[1], wire.STALE_EPOCH)

    def test_batch_allowlist_nonce_and_bounds(self):
        from src.nand2linux.tools.n2l_workbench_wire import BlockFrame
        frame = BlockFrame(live.FILE_EVENT, 8, seq=1, base=1, version=2)
        encoded = wire.batch([frame], 8, response=True)
        self.assertEqual(wire.parse_batch(encoded, 8), [frame])
        for data in (b'', b'\5\0', encoded[:-1], encoded+b'x', b'\1\0\xff\xff'):
            with self.assertRaises(live.ProtocolError):
                wire.parse_batch(data, 8)
        with self.assertRaises(live.ProtocolError):
            wire.parse_batch(encoded, 9)
        with self.assertRaises(live.ProtocolError):
            wire.batch([live.Frame(live.FULL, 8, version=2)], 8, response=True)
        with self.assertRaises(live.ProtocolError):
            wire.batch([frame], 8)


class MailboxTests(unittest.TestCase):
    def setUp(self):
        root = MAILBOX
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.guard = GuestQuarantine(self.temp.name, 'COM99')
        self.guard.begin(operation='mailbox-files')
        self.memory = Memory()
        self.mailbox = transport.Mailbox(self.memory, self.guard, nonce=8)

    def test_descriptor_and_guard_precede_commit_and_hold_until_close(self):
        write = self.memory.write
        updates = []
        update = self.guard.update
        def durable(**facts):
            update(**facts)
            updates.append(facts)
        self.guard.update = durable
        def first_write(address, data):
            if address == transport.WINDOW:
                evidence = json.loads(self.guard.path.read_text())
                record = wire.Record.decode(data, response=False)
                self.assertEqual(evidence['mailbox_nonce'], record.nonce)
                self.assertEqual(evidence['mailbox_epoch'], record.epoch)
                self.assertEqual(evidence['mailbox_transaction'], record.transaction)
                self.assertEqual(evidence['mailbox_request_sha256'], hashlib.sha256(data).hexdigest())
            write(address, data)
        self.memory.write = first_write
        original = self.memory.write32
        def checked(address, value):
            if address == transport.MAILBOX+8:
                evidence = json.loads(self.guard.path.read_text())
                self.assertEqual(evidence['phase'], 'prepared-or-committed')
                self.assertEqual(evidence['mailbox_transaction'], value)
                raw = bytes(self.memory.window[:self.memory.registers[16]])
                self.assertEqual(evidence['mailbox_request_sha256'], hashlib.sha256(raw).hexdigest())
            original(address, value)
        self.memory.write32 = checked
        self.mailbox.request(wire.HELLO)
        self.mailbox.close()
        self.assertEqual(len(updates), 2, 'one durable update per transaction before first WRITE')
        self.assertTrue(self.guard.exists(), 'CLOSE alone cannot prove bridge release')
        with self.assertRaises(RuntimeError):
            GuestQuarantine(self.temp.name, 'com99').check()
        self.guard.complete()
        GuestQuarantine(self.temp.name, 'COM99').check()

    def test_restart_after_readiness_sends_no_open_or_retry(self):
        with self.assertRaisesRegex(live.ProtocolError, 'changed after readiness'):
            self.mailbox.open(expected_epoch=124)
        self.assertEqual(self.mailbox.transaction, 1)
        count = len(self.memory.writes)
        with self.assertRaisesRegex(live.ProtocolError, 'unresolved'):
            self.mailbox.open(expected_epoch=123)
        self.assertEqual(len(self.memory.writes), count)
        self.assertTrue(self.guard.exists())

    def test_pending_refuses_before_any_write(self):
        self.memory.registers[4] = 1
        with self.assertRaisesRegex(live.ProtocolError, 'pending'):
            self.mailbox.request(wire.HELLO)
        self.assertEqual(self.memory.writes, [])

    def test_legacy_ack_and_corruption_never_reuse_or_fallback(self):
        self.memory.reply = lambda raw: raw
        with self.assertRaisesRegex(live.ProtocolError, 'capability'):
            self.mailbox.request(wire.HELLO)
        count = len(self.memory.writes)
        with self.assertRaisesRegex(live.ProtocolError, 'unresolved'):
            self.mailbox.request(wire.OPEN)
        self.assertEqual(len(self.memory.writes), count)
        self.assertTrue(self.guard.exists())

    def test_lost_write_is_not_retried(self):
        def lost(address, data):
            self.memory.writes.append((address, data))
            raise OSError('lost WRITE response')
        self.memory.write = lost
        with self.assertRaises(OSError):
            self.mailbox.request(wire.HELLO)
        self.assertEqual(len(self.memory.writes), 1)
        self.assertTrue(self.guard.exists())
        self.assertEqual(json.loads(self.guard.path.read_text())['phase'], 'prepared-or-committed')

    def test_close_busy_polls_with_new_ids(self):
        self.mailbox.request(wire.HELLO)
        requests = []
        def reply(raw):
            request = wire.Record.decode(raw, response=False)
            requests.append(request.transaction)
            return wire.Record(wire.CLOSE, request.transaction, 123, 8,
                struct.pack('<I', wire.BUSY if len(requests) == 1 else wire.OK), True).encode()
        self.memory.reply = reply
        self.mailbox.sleep = lambda _: None
        self.mailbox.close()
        self.assertEqual(requests, [2, 3])

    def test_timeout_and_legacy_exclusion(self):
        from src.nand2linux.tools import n2l_hostdrop
        from types import SimpleNamespace
        fake_exchange = SimpleNamespace(s=SimpleNamespace(guest_guard=self.guard, _guest_write_guard=self.guard.check))
        with self.assertRaisesRegex(n2l_hostdrop.DropError, 'active guest owner'):
            n2l_hostdrop.drop(fake_exchange, b'legacy', 'payload', seq=1)
        with self.assertRaises(n2l_hostdrop.DropError):
            n2l_hostdrop.valid_name('.n2l-rpc-v2')
        self.memory.reply = lambda _: None
        now = [0.0]
        self.mailbox.clock = lambda: now[0]
        self.mailbox.sleep = lambda delay: now.__setitem__(0, now[0]+delay)
        with self.assertRaisesRegex(live.ProtocolError, 'timeout'):
            self.mailbox.request(wire.HELLO)
        commits = [x for x in self.memory.writes if x[0] == transport.MAILBOX+8]
        self.assertEqual(len(commits), 1)
        self.assertTrue(self.guard.exists())

    def test_bridge_write_lost_response_single_packet(self):
        class Lost:
            baudrate = 115200
            closed = False
            def __init__(self): self.packets = []
            def write_bridge(self, data, *, deadline):
                self.packets.append(data)
                return len(data)
            def read_binary(self, count, *, deadline): return b''
        target = Lost()
        session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO())
        memory = transport.BridgeMemory(session, lambda *_: None)
        with patch('src.nand2linux.tools.n2l_bridge_session.RESPONSE_DEADLINE_S', .01):
            with self.assertRaises(core.ConsoleError):
                memory.write32(transport.WINDOW, 42)
        self.assertEqual(len(target.packets), 1)
        self.assertEqual(target.packets[0][2], hb.CMD['WRITE'])


if __name__ == '__main__':
    unittest.main()

class BlockContractTests(unittest.TestCase):
    def test_full_block_layout_and_immutable_receipt_budget(self):
        from src.nand2linux.tools import n2l_workbench_wire as file
        from src.nand2linux.tools.n2l_workbench_channel import FileChannel, DELETE_READY
        channel = FileChannel(8, block=True)
        channel.accept_ready(live.Frame(live.READY,8,total=len(DELETE_READY),data=DELETE_READY,version=2))
        channel.start(1,file.Request(file.Operation.BEGIN,data=file.Begin(2,2,65400).encode()),0)
        event=file.Event(file.Operation.BEGIN,1,1,0,0,generation=1).frame(8,1,1,block=True)
        channel.receive(event,17)
        ack=channel.acknowledgement(300)
        self.assertEqual(channel.deadline,600)
        channel.ack_sent(ack,599)
        channel.start(1,file.Request(file.Operation.NEXT),600)
        event=file.Event(file.Operation.NEXT,1,5,0,0,count=65400,data=b'x'*65400,generation=2).frame(8,1,2,block=True)
        raw=wire.Record(wire.EXCHANGE,9,123,8,bytes(4)+wire.batch([event],8,response=True),True).encode()
        self.assertEqual(len(raw),65525)
        self.assertEqual(wire.parse_batch(wire.Record.decode(raw,response=True).body[4:],8),[event])
        channel.receive(event,900)
        self.assertEqual(channel.deadline,1200)
        with self.assertRaisesRegex(live.ProtocolError,'deadline'):
            channel.acknowledgement(1200)
        with self.assertRaises(live.ProtocolError):
            file.Request(file.Operation.CHUNK,data=b'x'*65401).frame(8,1,3,block=True)

    def test_hardware_chunk_count_and_no_payload_before_admission(self):
        from types import SimpleNamespace
        from src.nand2linux.tools.tests.test_n2l_mailbox_native import PacketBridge
        memory=Memory(); target=PacketBridge(memory)
        def fault(message): raise live.ProtocolError(message)
        session=SimpleNamespace(t=target,_check_stop=lambda:None,_guest_write_guard=lambda:None,
            event=lambda *a,**k:None,tx=io.BytesIO(),_retain=lambda data:None,fault=fault,sleep=lambda _:None)
        bridge=transport.BridgeMemory(session,lambda *a:None);bridge.claim()
        for size in (16,256,1024):
            data=bytes(i%256 for i in range(size));start=len(target.requests)
            bridge.write(transport.WINDOW,data)
            self.assertEqual(len(target.requests)-start,2*((size+255)//256))
            start=len(target.requests)
            self.assertEqual(bridge.read(transport.WINDOW,size),data)
            self.assertEqual(len(target.requests)-start,(size+255)//256)
        bridge.release()
        # A mismatched refusal cannot authorize any raw payload write.
        bridge.exchange.transact=lambda *a,**k:hb.Response(9,0,transport.WINDOW,0,15,0)
        before=len(target.requests)
        with self.assertRaisesRegex(live.ProtocolError,'not admitted'):
            bridge.exchange.write_burst(transport.WINDOW,b'1234')
        self.assertEqual(len(target.requests),before)
