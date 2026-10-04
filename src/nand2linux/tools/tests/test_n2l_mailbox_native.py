"""Real C guest workers through the host record transport and Files channels.

N2L_MAILBOX_GUEST_ROOT selects another checkout's guest sources; by default
the tests use this tree's guest sources. No UART, mounts or global guest paths.
"""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_mailbox_transport as transport
from src.nand2linux.tools import n2l_workbench_wire as files
from src.nand2linux.tools import n2l_workbench_child_wire as child
from src.nand2linux.tools import n2l_console_relay as relay
from src.nand2linux.tools import n2l_file_service as paths
from src.nand2linux.tools.n2l_mailbox_session import Pump, MailboxControls
from src.nand2linux.tools.n2l_workbench_ui import Workbench
from src.nand2linux.tools.n2l_workbench_remote import RemoteOperations, StatAbsent
from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
from src.nand2linux.tools.tests.test_n2l_mailbox_host import Memory, ReadyShell, Clock
from src.nand2linux.tools.tests.test_n2l_mailbox import guest_environment

ROOT = Path(__file__).resolve().parents[4]
GUEST = Path(os.environ.get('N2L_MAILBOX_GUEST_ROOT', ROOT))
SOURCES = ['hostd/mailbox_native.c', 'hostd/mailbox.c'] + [
    'workbench/'+name+'.c' for name in ('sha256', 'digest', 'service', 'worker_files', 'child_reaper', 'wire_adapter',
                                        'child_adapter')]


class Native:
    """``descriptor``: a callable returning the committed descriptor digest, which the
    harness checks with the guest's own function before the record (as hostd.c does)."""
    def __init__(self, executable, epoch=123, env=None, descriptor=None):
        self.record_count = 0
        self.record_wait_seconds = 0.0
        self.descriptor = descriptor
        env = dict(env or {}, **({'N2L_MAILBOX_TEST_DESCRIPTOR': '1'} if descriptor else {}))
        self.process = subprocess.Popen([str(executable), str(epoch)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=guest_environment(**env))

    def read(self, count):
        result = bytearray()
        deadline = time.monotonic()+8
        while len(result) < count:
            ready, _, _ = select.select([self.process.stdout], [], [], max(0, deadline-time.monotonic()))
            if not ready:
                raise TimeoutError('native guest response deadline')
            data = os.read(self.process.stdout.fileno(), count-len(result))
            if not data:
                raise RuntimeError('native guest short response')
            result += data
        return bytes(result)

    def request(self, raw):
        started = time.monotonic()
        self.process.stdin.write(struct.pack('<I', len(raw))+(self.descriptor() if self.descriptor else b'')+raw)
        self.process.stdin.flush()
        count = struct.unpack('<I', self.read(4))[0]
        if not 64 <= count <= 65536:
            raise ValueError('native guest response size')
        response = self.read(count)
        self.record_count += 1
        self.record_wait_seconds += time.monotonic()-started
        return response

    def close(self):
        if self.process.stdin.closed:
            return
        self.process.stdin.close()
        try:
            code = self.process.wait(timeout=8)
            diagnostic = self.diagnostic = self.process.stderr.read().decode()
        finally:
            if self.process.poll() is None:
                self.process.kill(); self.process.wait()
            self.process.stdout.close(); self.process.stderr.close()
        if code:
            raise AssertionError(f'native guest exited {code}: {diagnostic}')


NATIVE_GUEST = unittest.skipUnless((GUEST/'src/nand2linux/sw/hostd/mailbox_native.c').exists(),
                                   'native guest sources unavailable')


@NATIVE_GUEST
class NativeFixture(unittest.TestCase):
    """Real C guest, host Mailbox and Pump; subclasses own the tests."""
    OFFER_V3 = False  # the v2 host path against the current (v4-capable) guest
    OFFER_V4 = False
    BINARY = 'mailbox-native'
    DEFINES = ()      # extra compile flags, e.g. the test-only seams
    ENV = None        # native guest environment additions

    def guest_memory(self):
        """Record memory and its clock (None: the transport's real clock)."""
        return Memory(), None

    @classmethod
    def setUpClass(cls):
        output = ROOT/'workdir/mailbox/native'
        output.mkdir(parents=True, exist_ok=True)
        for name, text in relay.generated_headers().items():
            (output/name).write_text(text)
        cls.binary = output/cls.BINARY
        prefix = '' if cls.BINARY == 'mailbox-native' else cls.BINARY+'-'
        sw = GUEST/'src/nand2linux/sw'
        command = ['cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK', *cls.DEFINES, '-D_FILE_OFFSET_BITS=64',
            '-O2', '-Wall', '-Wextra', '-Werror', '-I'+str(output), '-I'+str(sw/'workbench'),
            *[str(sw/name) for name in SOURCES], '-o', str(cls.binary)]
        (output/(prefix+'build-command.txt')).write_text('\n'.join(command)+'\n')
        hashes = {str(sw/name): hashlib.sha256((sw/name).read_bytes()).hexdigest() for name in SOURCES}
        (output/(prefix+'source-sha256.json')).write_text(json.dumps(hashes, indent=2)+'\n')
        compiled = subprocess.run(command, capture_output=True, text=True, timeout=45)
        (output/(prefix+'build.log')).write_text(compiled.stdout+compiled.stderr)
        if compiled.returncode:
            raise RuntimeError(compiled.stderr)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT/'workdir/mailbox', prefix='native-files-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inbox = self.root/'inbox'; self.inbox.mkdir()
        self.host = self.root/'host'; self.host.mkdir()
        inbox = patch.object(paths, 'INBOX', self.inbox)
        inbox.start(); self.addCleanup(inbox.stop)
        # Native fixture maps only the offered Inbox root into its private directory.
        offered = patch.object(RemoteOperations, '_offered_wire', side_effect=lambda path: str(paths.inbox_write(path)))
        offered.start(); self.addCleanup(offered.stop)
        self.memory, self.clock = self.guest_memory()
        self.native = Native(self.binary, env=self.ENV, descriptor=self.memory.descriptor)
        self.addCleanup(self.native.close)
        guard = GuestQuarantine(self.root/'guards', 'COM99'); guard.begin(operation='mailbox-files')
        self.memory.reply = self.native.request
        clock = {} if self.clock is None else dict(clock=self.clock, sleep=self.clock.sleep)
        self.mailbox = transport.Mailbox(self.memory, guard, nonce=8, offer_v3=self.OFFER_V3 or self.OFFER_V4,
                                         offer_v4=self.OFFER_V4, **clock)
        self.controls = MailboxControls()
        self.workbench = Workbench(self.host)
        self.workbench.attach_remote(self.controls, files, child)
        self.remote = self.workbench.remote
        self.events = []
        def publish(kind, value):
            self.events.append((kind, value))
            self.workbench.remote_event(kind, value)
        self.pump = Pump(self.mailbox, self.controls, publish, clock=self.clock or time.monotonic)
        self.pump.open()

    def complete(self, channel='file', *, seconds=15):
        deadline = time.monotonic()+seconds
        while getattr(self.remote, channel+'_steps') is not None or getattr(self.remote, channel+'_pending') is not None:
            if time.monotonic() > deadline:
                self.fail('native Files operation timeout: '+getattr(self.remote, channel+'_status'))
            self.pump.step()
            time.sleep(.001)
        self.assertFalse(getattr(self.remote, channel+'_fault'), getattr(self.remote, channel+'_status'))

    def upload(self, name, data, *, seconds=15):
        source = self.host/name; source.write_bytes(data)
        destination = self.inbox/name
        snapshot = dict(path=str(source), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        self.remote.upload_data(snapshot, str(destination))
        self.complete(seconds=seconds)
        return destination


@NATIVE_GUEST
class NativeMailboxTests(NativeFixture):
    def test_optional_stat_native_cleanup_then_no_replace_race(self):
        import errno
        target = self.inbox/'absent'
        for index in range(12):
            (self.inbox/f'unrelated-{index}').write_bytes(b'unrelated')
        self.remote.inspect(str(target), missing_ok=True)
        self.complete()
        self.assertEqual(self.remote.stat_result, StatAbsent(str(target)))
        completed = [v for k, v in self.events if k == 'file-complete']
        # v3 completes BEGIN>PATH>COMMIT as one chain, reported by its failing COMMIT.
        setup = [] if self.OFFER_V3 else ['BEGIN'] + ['PATH'] * ((len(str(target).encode())+85)//85)
        self.assertEqual([files.Operation(v.operation).name for v in completed], setup + ['COMMIT', 'CANCEL'])
        self.assertEqual((completed[-2].outcome, completed[-2].error), (2, errno.ENOENT))
        self.assertEqual((completed[-1].outcome, completed[-1].state, completed[-1].cleanup), (1, 8, 2))
        self.assertTrue(self.pump.files.terminal)
        # Another writer wins after inspection. Existing publication must refuse.
        target.write_bytes(b'winner')
        self.upload('absent', b'loser')
        self.assertTrue(self.remote.conflict)
        self.assertIsNone(self.remote.uploaded)
        self.assertEqual(target.read_bytes(), b'winner')
        self.remote.cancel_file(); self.complete()
        self.assertFalse(self.remote.file_open)

    def test_optional_stat_native_existing_link_and_special(self):
        import stat
        import os
        target = self.inbox/'existing'; target.write_bytes(b'existing')
        self.remote.inspect(str(target), missing_ok=True); self.complete()
        info = self.remote.stat_result
        actual = target.stat()
        self.assertEqual((info['device'], info['inode'], info['size'], info['mode']),
                         (actual.st_dev, actual.st_ino, actual.st_size, actual.st_mode))
        link = self.inbox/'link'; link.symlink_to(target)
        self.remote.inspect(str(link), missing_ok=True); self.complete()
        self.assertIsNone(self.remote.stat_result)
        self.assertTrue(self.remote.file_open)
        self.remote.cancel_file(); self.complete()
        fifo = self.inbox/'fifo'; os.mkfifo(fifo)
        self.remote.inspect(str(fifo), missing_ok=True); self.complete()
        self.assertTrue(stat.S_ISFIFO(self.remote.stat_result['mode']))
        # The workspace, rather than STAT itself, rejects this collision type.

    def test_block_sizes_both_directions_and_native_timing(self):
        measurements = []
        for size in (16, 256, 1024, 4096, 65399, 65400, 65401, 66560):
            data = bytes((i*71+size) % 256 for i in range(size))
            before = len(self.events); records = self.native.record_count; started = time.monotonic()
            destination = self.upload(f'block-{size}', data)
            upload_seconds = time.monotonic()-started
            chunks = [v for k,v in self.events[before:] if k=='file-event' and v.operation==files.Operation.CHUNK]
            self.assertEqual(len(chunks), (size+65399)//65400)
            self.assertEqual(chunks[-1].offset, size)
            self.assertEqual(destination.read_bytes(), data)
            upload_records = self.native.record_count-records
            before = len(self.events); records = self.native.record_count; started = time.monotonic()
            result = self.host/f'download-{size}'
            self.remote.read(str(destination), result); self.complete()
            download_seconds = time.monotonic()-started
            blocks = [v for k,v in self.events[before:] if k=='file-event' and v.operation==files.Operation.NEXT]
            self.assertEqual(len(blocks), (size+65399)//65400+1)  # terminal digest owns its receipt
            self.assertEqual([len(v.data) for v in blocks[:-1]],
                             [min(65400,size-at) for at in range(0,size,65400)])
            self.assertEqual(result.read_bytes(),data)
            self.assertEqual(hashlib.sha256(result.read_bytes()).hexdigest(),self.remote.download['sha256'])
            measurements.append(dict(bytes=size, upload_seconds=upload_seconds, download_seconds=download_seconds,
                upload_records=upload_records, download_records=self.native.record_count-records,
                upload_blocks=len(chunks),download_blocks=len(blocks)-1,
                progress=self.remote.transfer))
        (ROOT/'workdir/mailbox/native/block-timing.json').write_text(json.dumps(dict(
            evidence='real native C worker and host Pump; no UART or FPGA throughput claim',
            measurements=measurements),indent=2)+'\n')
        self.mailbox.close()

    def test_staging_progress_precedes_guest_ack_and_cancel_keeps_current_block_bounded(self):
        import io
        from .. import n2l_console as core
        from ..n2l_copy_progress import copy_progress
        target = PacketBridge(self.memory)
        session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                               clock=target.shell.clock, sleep=target.shell.clock.sleep,
                               guest_directory=self.root/'bridge-guard')
        session.status.mode = 'linux'
        bridge = transport.BridgeMemory(session, lambda *_: None)
        bridge.claim()
        self.mailbox.memory = bridge
        original = self.pump.publish
        for cancelled, size in ((False, 33632), (True, 65401)):
            with self.subTest(cancelled=cancelled):
                samples, views = [], []
                state = dict(stage='upload-wait', index=0, files=[dict(size=size)])
                def publish(kind, value):
                    original(kind, value)
                    if kind == 'file-progress' and value['operation'] == 'CHUNK':
                        samples.append(value.copy())
                        if self.remote.transfer:
                            views.append(copy_progress(state, self.remote.transfer))
                        if cancelled and value.get('staged', 0) > 0 and not value['cancelled']:
                            self.remote.cancel_file()
                self.pump.publish = publish
                source = self.host/f'staged-{cancelled}'
                source.write_bytes(b'x' * size)
                destination = self.inbox/source.name
                self.remote.upload_data(dict(path=str(source), bytes=size,
                    sha256=hashlib.sha256(source.read_bytes()).hexdigest()), str(destination))
                self.complete()
                before_ack = [v for v in samples if v.get('staged', 0) and not v['acknowledged']]
                self.assertGreater(len(before_ack), 2)
                self.assertEqual(before_ack[0]['staged'], 151)  #256-byte burst minus105-byte headers
                self.assertTrue(all(v['sent'] == 0 for v in before_ack))
                self.assertEqual([v['staged'] for v in samples], sorted(v['staged'] for v in samples))
                self.assertTrue(any(v['phase'] == 'sending' and v['rate_bps'] for v in views))
                self.assertTrue(any(v['phase'] == 'awaiting acknowledgement' for v in views) or cancelled)
                if cancelled:
                    self.assertEqual(samples[-1]['staged'], 65400)
                    self.assertEqual(samples[-1]['acknowledged'], 65400)
                    self.assertFalse(destination.exists())
                    self.assertFalse(list(self.inbox.glob('.n2l-*')))
                else:
                    self.assertEqual(samples[-1]['staged'], size)
                    self.assertEqual(destination.read_bytes(), source.read_bytes())
                    self.assertEqual(self.remote.uploaded['bytes'], size)
        self.mailbox.close()
        bridge.release()

    def test_v2_session_refuses_one_byte_over_256_kib_without_records(self):
        if self.OFFER_V3:
            self.skipTest('v2 session only; v3 covers its own limit')
        self.assertEqual((self.mailbox.version, self.controls.file_limit), (2, 256*1024))
        source = self.host/'over'; source.write_bytes(bytes(256*1024+1))
        records = self.native.record_count
        with self.assertRaises(ValueError):
            self.remote.upload_data(dict(path=str(source), bytes=256*1024+1,
                                         sha256=hashlib.sha256(source.read_bytes()).hexdigest()), str(self.inbox/'over'))
        self.assertEqual(self.native.record_count, records)

    def test_cancel_before_first_block_and_after_consumed_block(self):
        from src.nand2linux.tools.n2l_workbench_channel import Stream
        for after_first in (False,True):
            name=f'cancel-{after_first}';data=b'x'*131000
            source=self.host/name;source.write_bytes(data)
            self.remote.upload_data(dict(path=str(source),bytes=len(data),sha256=hashlib.sha256(data).hexdigest()),str(self.inbox/name))
            end=time.monotonic()+5
            while not isinstance(self.remote.file_pending,Stream) or (after_first and not self.remote.file_pending.acknowledged):
                self.assertLess(time.monotonic(),end)
                self.pump.step()
            stream=self.remote.file_pending
            self.remote.cancel_file();self.complete()
            # Cancel stops future blocks; v3 credit 2 may already have the second in flight.
            self.assertIn(stream.acknowledged,((65400,130800) if self.OFFER_V3 else (65400,)) if after_first else (0,))
            self.assertFalse((self.inbox/name).exists())
            self.assertFalse(list(self.inbox.glob('.n2l-*')))
            self.assertFalse(self.remote.file_open)
        self.mailbox.close()

    def test_browse_preview_roundtrip_empty_boundary_folders_delete(self):
        folder = self.inbox/'folder'
        self.remote.guest_directory(str(folder)); self.complete()
        self.assertTrue(folder.is_dir())
        for name, data in [('empty', b''), ('boundary', bytes(range(256))*2+b'\0end')]:
            destination = self.upload(name, data)
            self.assertEqual(destination.read_bytes(), data)
            self.remote.inspect(str(destination)); self.complete()
            self.assertEqual(self.remote.stat_result['size'], len(data))
            self.remote.read(str(destination), self.host/('download-'+name)); self.complete()
            self.assertEqual((self.host/('download-'+name)).read_bytes(), data)
        self.remote.read(str(self.inbox/'boundary'), self.host/'preview', offset=5, length=32); self.complete()
        self.assertEqual((self.host/'preview').read_bytes(), (self.inbox/'boundary').read_bytes()[5:37])
        self.remote.browse(str(self.inbox)); self.complete()
        self.assertIn(b'boundary', self.remote.entries)
        self.remote.delete_guest(str(self.inbox/'boundary')); self.complete()
        self.assertFalse((self.inbox/'boundary').exists())
        self.remote.guest_directory(str(folder), remove=True); self.complete()
        self.assertFalse(folder.exists())
        self.mailbox.close()

    def test_conflict_rename_cancel_and_child_replacement_helper(self):
        original = self.upload('same', b'original')
        self.upload('same', b'new content')
        self.assertTrue(self.remote.conflict)
        self.assertEqual(original.read_bytes(), b'original')
        self.remote.rename('renamed'); self.complete()
        self.assertEqual((self.inbox/'renamed').read_bytes(), b'new content')
        self.remote.reserve(['/bin/mv', '-f', str(self.inbox/'renamed'), str(original)], '/')
        self.complete('child')
        self.remote.child_action('run'); self.complete('child')
        deadline = time.monotonic()+10
        while self.remote.child_state is not None:
            self.assertLess(time.monotonic(), deadline)
            self.pump.step(); time.sleep(.001)
        self.assertEqual(original.read_bytes(), b'new content')
        self.assertFalse((self.inbox/'renamed').exists())
        self.upload('same', b'cancelled')
        self.assertTrue(self.remote.conflict)
        self.remote.cancel_file(); self.complete()
        self.assertEqual(original.read_bytes(), b'new content')
        self.assertFalse(list(self.inbox.glob('.n2l-*')))
        self.mailbox.close()

    def test_maximum_file_and_worker_loss_remain_bounded(self):
        import signal
        data = bytes(range(256))*1024
        guard_seconds = 0.0
        guard_updates = 0
        update = self.mailbox.guard.update
        def timed_update(**facts):
            nonlocal guard_seconds, guard_updates
            begin = time.monotonic()
            update(**facts)
            guard_seconds += time.monotonic()-begin
            guard_updates += 1
        self.mailbox.guard.update = timed_update
        started = time.monotonic()
        before_count, before_wait = self.native.record_count, self.native.record_wait_seconds
        destination = self.upload('maximum', data, seconds=240)
        duration = time.monotonic()-started
        (ROOT/'workdir/mailbox/native/maximum-timing.json').write_text(json.dumps(dict(
            evidence='native harness only, not UART throughput', bytes=len(data), seconds=duration,
            records=self.native.record_count-before_count,
            guard_update_seconds=guard_seconds, guard_updates=guard_updates,
            record_wait_seconds=self.native.record_wait_seconds-before_wait), indent=2)+'\n')
        self.assertEqual(destination.stat().st_size, 256*1024)
        self.assertEqual(hashlib.sha256(destination.read_bytes()).digest(), hashlib.sha256(data).digest())
        self.remote.browse(str(self.inbox))
        self.pump.step()
        self.native.process.send_signal(signal.SIGUSR1)
        deadline = time.monotonic()+10
        with self.assertRaises((ValueError, RuntimeError)):
            while time.monotonic() < deadline:
                self.pump.step(); time.sleep(.005)
        self.assertTrue(self.mailbox.guard.exists())

    def test_daemon_restart_refuses_old_epoch_without_replay(self):
        self.mailbox.close()
        replacement = Native(self.binary, epoch=124)
        self.addCleanup(replacement.close)
        self.memory.reply = replacement.request
        before = len(self.memory.writes)
        with self.assertRaisesRegex(ValueError, 'status 3'):
            self.mailbox.exchange()
        count = len(self.memory.writes)
        self.assertGreater(count, before)
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            self.mailbox.exchange()
        self.assertEqual(len(self.memory.writes), count)
        self.assertTrue(self.mailbox.guard.exists())

    def test_real_cli_jobs_confirmed_delete_and_checked_session_close(self):
        import asyncio
        import io
        import json
        import sys
        from src.nand2linux.tools import n2l_console as core
        from src.nand2linux.tools import n2l_console_app as ui
        from src.nand2linux.tools.n2l_console_tui import Controller
        self.mailbox.close()
        self.workbench.remote = None
        target = PacketBridge(self.memory)
        session = core.Session(target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                               guest_directory=self.root/'session-guards')
        session.status.mode = 'linux'
        controller = Controller(port=target.port)
        controller.session = session
        controller.model.status = core.Status(**session.status.as_dict())
        controller.live_controls = MailboxControls()
        self.workbench.attach_remote(controller.live_controls, files, child)
        payload = self.inbox/'cli.txt'; payload.write_bytes(b'native CLI bytes')
        # The control socket path must fit AF_UNIX's 108-byte limit, so its
        # directory is pinned under /tmp rather than a possibly deep TMPDIR.
        with tempfile.TemporaryDirectory(prefix='mb02-ipc-', dir='/tmp') as runtime, \
             patch.dict(os.environ, {'N2L_CONSOLE_RUNTIME': runtime}), \
             patch.object(ui.pipeline, 'history_path', return_value=self.root/'history.json'):
            app = ui.build_app(controller, self.workbench)
            app._files_mode = dict(stage='launching', backend='mailbox', session=session,
                                   started=time.monotonic(), resume=False)
            controller.submit('mailbox-files')
            async def scenario():
                async def cli(*args):
                    process = await asyncio.create_subprocess_exec(sys.executable, '-m',
                        'src.nand2linux.tools.n2l_console_cli', '--session-file', str(self.root/'client.json'),
                        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                    out, err = await asyncio.wait_for(process.communicate(), 8)
                    self.assertFalse(err, err)
                    response = json.loads(out)
                    self.assertTrue(response['ok'], response)
                    return response['result']
                async with app.run_test(size=(120, 40)) as pilot:
                    for _ in range(1000):
                        if app._files_mode['stage'] == 'active': break
                        await pilot.pause(.03)
                    self.assertEqual(app._files_mode['stage'], 'active', controller.results)
                    self.assertTrue(session.guest_guard.exists())
                    self.assertFalse(app.live_routing())
                    await cli('take-control')
                    started = await cli('action', 'files.command.list', json.dumps({'arguments': str(self.inbox)}))
                    job = await cli('job', started['job'], '--wait')
                    self.assertEqual(job['state'], 'succeeded', job)
                    self.assertIn(b'cli.txt', self.workbench.remote.entries)
                    reading = await cli('action', 'files.command.download', json.dumps({
                        'arguments': f'{payload} {self.host / "cli-download"}'}))
                    job = await cli('job', reading['job'], '--wait')
                    self.assertEqual(job['state'], 'succeeded', job)
                    self.assertEqual((self.host/'cli-download').read_bytes(), payload.read_bytes())
                    offered = await cli('action', 'files.command.delete-guest', json.dumps({'arguments': str(payload)}))
                    self.assertTrue(payload.exists(), 'delete must wait for confirmation')
                    confirmed = await cli('confirm', offered['confirmations'][0]['token'])
                    job = await cli('job', confirmed['job'], '--wait')
                    self.assertEqual(job['state'], 'succeeded', job)
                    self.assertFalse(payload.exists())
                    ending = await cli('action', 'files.finish')
                    confirmed = await cli('confirm', ending['confirmations'][0]['token'])
                    job = await cli('job', confirmed['job'], '--wait')
                    self.assertEqual(job['state'], 'succeeded', job)
                    self.assertFalse(session.guest_guard.exists())
                    self.assertEqual(session.status.mode, 'linux')
                    self.assertEqual(target.token, 0)
                    self.assertIsNone(app._files_mode)
                    self.assertEqual(controller.results['mailbox-files']['result']['closed'], True)
            try:
                asyncio.run(scenario())
            finally:
                controller.live_controls.exit.set()
                if controller.thread:
                    controller.thread.join(timeout=10)
                    controller.poll()
                self.assertFalse(controller.busy)

class PacketBridge:
    """Existing hardware packet boundary model; C guest owns mailbox responses."""
    baudrate = 115200
    closed = False
    port = 'FAKE-MB02'

    def __init__(self, memory):
        self.memory, self.token, self.rx = memory, 0, bytearray()
        self.requests = []
        self.bulk_pending = None
        self.shell = ReadyShell(Clock(), prompt=b'# ')

    def write(self, data):
        return self.shell.write(data)

    def read(self, count):
        return self.shell.read(count)

    def write_bridge(self, packet, *, deadline):
        from src.nand2linux.tools import n2l_hostbridge_client as hb
        if self.bulk_pending is not None:
            seq,address,words = self.bulk_pending;self.bulk_pending=None
            assert len(packet)==words*4+2 and hb.crc16(packet[:-2])==int.from_bytes(packet[-2:],'big')
            off=address-transport.WINDOW;self.memory.window[off:off+len(packet)-2]=packet[:-2]
            head=bytes([hb.RESP_SOF,1,0,seq])+struct.pack('<II',address,0)+bytes([15,0])
            self.rx+=head+hb.crc16(head).to_bytes(2,'big')
            self.requests.append(packet)
            return len(packet)
        assert len(packet) == 16 and hb.crc16(packet[:14]) == int.from_bytes(packet[14:], 'big')
        self.requests.append(packet)
        opcode, seq = packet[2:4]
        address, data = struct.unpack('<II', packet[4:12])
        lanes, burst = packet[12:14]
        status, payload = 0, b''
        if opcode == hb.CMD['PING']:
            if data:
                assert self.token in (0, data)
                self.token = data; data = hb.VERSION | 0x10000 | hb.BULK_CAPABILITY
            else:
                assert address == self.token
                self.token = 0; data = hb.VERSION
        else:
            assert self.token
            if opcode == hb.CMD['WRITE']:
                if transport.WINDOW <= address < transport.WINDOW+65536:
                    off = address-transport.WINDOW
                    self.memory.window[off:off+4] = data.to_bytes(4, 'little')
                else:
                    self.memory.write32(address, data)
            elif opcode == hb.CMD['WRITE_BURST']:
                self.bulk_pending=(seq,address,burst);status=0x0c;burst=0
            elif opcode == hb.CMD['READ']:
                data = self.memory.read32(address)
            elif opcode == hb.CMD['READ_BURST']:
                payload = self.memory.read(address, 4*burst)
                data = int.from_bytes(payload[:4], 'little')
            else:
                raise AssertionError('unexpected hardware command')
        head = bytes([hb.RESP_SOF, 1, status, seq])+struct.pack('<II', address, data)+bytes([lanes, burst])
        self.rx += head+hb.crc16(head).to_bytes(2, 'big')
        if payload:
            self.rx += payload+hb.crc16(payload).to_bytes(2, 'big')
        return len(packet)

    def read_binary(self, count, *, deadline):
        data = bytes(self.rx[:count]); del self.rx[:count]
        return data


class NativeMailboxV3Tests(NativeMailboxTests):
    """The same real-guest Files operations over the negotiated v3 client."""
    OFFER_V3 = True
    VERSION = 3

    def setUp(self):
        super().setUp()
        self.assertEqual(self.mailbox.version, self.VERSION)

    def test_exact_limit_round_trip_over_limit_refusal_and_record_counts(self):
        from src.nand2linux.tools import n2l_mailbox_wire as mailbox_wire
        limit = mailbox_wire.FILE_LIMIT_V3
        self.assertEqual(self.controls.file_limit, limit)
        counts = {}
        for size in (33632, limit):
            data = bytes((i*131+size) % 251 for i in range(size))
            records = self.native.record_count
            destination = self.upload(f'v3-{size}', data, seconds=60)
            upload = self.native.record_count-records
            self.assertEqual(destination.read_bytes(), data)
            records = self.native.record_count
            self.remote.read(str(destination), self.host/f'v3-down-{size}'); self.complete(seconds=60)
            self.assertEqual((self.host/f'v3-down-{size}').read_bytes(), data)
            counts[size] = (upload, self.native.record_count-records)
        # Refused on the host before any record: one byte over the negotiated limit.
        source = self.host/'over'; source.write_bytes(bytes(limit+1))
        records = self.native.record_count
        with self.assertRaises(ValueError):
            self.remote.upload_data(dict(path=str(source), bytes=limit+1,
                                         sha256=hashlib.sha256(source.read_bytes()).hexdigest()), str(self.inbox/'over'))
        self.assertEqual(self.native.record_count, records)
        self.assertFalse((self.inbox/'over').exists())
        print(f'\nv{self.VERSION} production client records (upload, download): {counts}', flush=True)


@NATIVE_GUEST
class NativeMailboxV4Tests(NativeMailboxV3Tests):
    """The same real-guest Files operations over v4: xxHash32 record, descriptor and file digests."""
    OFFER_V4 = True
    VERSION = 4

    def test_v4_digests_on_the_wire_and_in_receipts(self):
        from src.nand2linux.tools import n2l_digest as digests
        self.assertEqual(self.controls.file_digest, 'xxh32')
        records, reply = [], self.memory.reply
        def capture(request):
            response = reply(request)
            records.append((request, self.memory.descriptor(), response))
            return response
        self.memory.reply = capture
        data = bytes((i*7+3) % 256 for i in range(70000))
        destination = self.upload('v4-wire', data)
        self.assertEqual(destination.read_bytes(), data)
        self.assertEqual({k: self.remote.uploaded[k] for k in ('sha256', 'check', 'verified_by')},
                         dict(sha256=hashlib.sha256(data).hexdigest(), verified_by='guest-xxh32',
                              check=dict(alg='xxh32', value=f'{digests.xxh32(data):08x}')))
        result = self.host/'v4-down'
        self.remote.read(str(destination), result); self.complete()
        self.assertEqual(result.read_bytes(), data)
        self.assertEqual((self.remote.download['sha256'], self.remote.download['verified_by']),
                         (hashlib.sha256(data).hexdigest(), 'guest-xxh32'))
        self.mailbox.close()
        # Every record after HELLO: xxHash32 outer digests both ways and an xxHash32 descriptor.
        self.assertGreater(len(records), 8)
        for request, descriptor, response in records:
            for value in (request, response):
                self.assertEqual(value[32:64], digests.field('xxh32', value[:32]+value[64:]))
            self.assertEqual(descriptor, digests.field('xxh32', request))


class SlowGuest(Memory):
    """Board-calibrated timing on a virtual clock around the real C guest.

    Board evidence (kernel dfcedcbe, SOF 1cf6b6ed): a 256 B window
    WRITE_BURST commits in about 32 ms, and the 12.5 MHz guest publishes its
    response about 0.1 s + 80 us per request and response byte after SEQ, plus
    the 1000 ms hold of a waiting v3 EXCHANGE. That is the donut chunk's
    observed 3.8 s (33,737 B, wait 2) and more than 5 s for the failed full
    65,505 B chunk (wait 0). The C guest answers at once; the model only
    delays when status clears and the response becomes visible.
    """
    BURST_SECONDS, FIXED_SECONDS, BYTE_SECONDS, HOLD_SECONDS = .032, .1, 80e-6, 1.0

    def __init__(self, clock, byte_seconds=BYTE_SECONDS):
        super().__init__()
        self.clock, self.byte_seconds = clock, byte_seconds
        self.pending, self.services = None, []  # services: (request, response, seconds)

    def write(self, address, data, *, accepted=None):
        if address == transport.WINDOW:
            self.clock.sleep(self.BURST_SECONDS * -(-len(data)//256))
        super().write(address, data, accepted=accepted)

    def write32(self, address, value):
        if address != transport.MAILBOX+8:
            return super().write32(address, value)
        self.writes.append((address, value))
        self.registers[8], self.registers[4] = value, 1
        request = bytes(self.window[:self.registers[16]])
        response = self.reply(request)
        version, opcode = struct.unpack_from('<HH', request, 4)
        wait = request[65] if version == 3 and opcode == 3 and len(request) > 65 else 0
        seconds = (self.FIXED_SECONDS + self.byte_seconds*(len(request)+len(response)) +
                   (self.HOLD_SECONDS if wait else 0))
        self.services.append((len(request), len(response), seconds))
        self.pending = (self.clock()+seconds, response)

    def read32(self, address):
        if address == transport.MAILBOX+4 and self.pending and self.clock() >= self.pending[0]:
            response = self.pending[1]; self.pending = None
            self.window[:len(response)] = response
            self.registers[4] = 0
        return super().read32(address)


@NATIVE_GUEST
class SlowGuestV3Tests(NativeFixture):
    """Full 65,400 B blocks with the board's guest service time."""
    OFFER_V3 = True

    def guest_memory(self):
        clock = Clock()
        return SlowGuest(clock), clock

    def test_full_blocks_both_directions_within_the_reply_deadline(self):
        size = 2*65400+1234
        data = bytes((i*131+7) % 251 for i in range(size))
        destination = self.upload('full-blocks', data, seconds=120)
        self.assertEqual(destination.read_bytes(), data)
        result = self.host/'full-blocks-down'
        self.remote.read(str(destination), result); self.complete(seconds=120)
        self.assertEqual(result.read_bytes(), data)
        full = [(r, p, s) for r, p, s in self.memory.services if max(r, p) >= 64+65400]
        self.assertGreaterEqual(len(full), 4, 'two full CHUNK requests and two full NEXT responses')
        self.assertGreater(max(s for _, _, s in full), 5, 'the model exceeds a fixed 5 s wait')
        self.mailbox.close()

    def test_a_guest_beyond_the_bound_fails_closed_without_replay(self):
        self.memory.byte_seconds = 4*transport.GUEST_BYTE_SECONDS
        with self.assertRaisesRegex(transport.ProtocolError, 'response timeout; outcome unresolved'):
            self.upload('too-slow', bytes(65400*2), seconds=120)
        self.assertTrue(self.mailbox.failed)
        sequences = [value for address, value in self.memory.writes if address == transport.MAILBOX+8]
        self.assertEqual(len(sequences), len(set(sequences)), 'no SEQ replayed')
        writes = len(self.memory.writes)
        with self.assertRaisesRegex(transport.ProtocolError, 'no window reuse or replay'):
            self.pump.step()
        self.assertEqual(len(self.memory.writes), writes, 'nothing written after the timeout')


class SlowHashFixture(NativeFixture):
    """The board's 1 MiB copy order with the guest's board-speed identity rehash.

    On the board (kernel dfcedcbe, SOF 1cf6b6ed) every CHUNK succeeded, then the
    first publish-chain event arrived 54-55 s after admission, when SEAL's fixed 55 s hash
    deadline expired. SEAL, MODE and PUBLISH each rehash the whole temporary file (PUBLISH
    twice). The spec estimates 3.7-4.0 s of worker time per 65,400 B block, so one 1 MiB
    rehash takes about 56 us per byte, or 58.7 s. The guest's worker clock runs CLOCK_SCALE
    times faster, so the board-length deadlines expire here in seconds.
    """
    OFFER_V3 = True
    BINARY = 'mailbox-native-slow-hash'
    DEFINES = ('-DN2L_WORKBENCH_HOST_TEST',)
    CLOCK_SCALE, HASH_SECONDS_PER_BYTE = 50, 56e-6
    HASH_FACTOR = 1  # multiple of the board rehash rate
    CHUNKS_1MIB = 17  # 16 full 65,400-byte CHUNKs and one short one

    @property
    def ENV(self):
        return dict(N2L_MAILBOX_TEST_CLOCK_SCALE=str(self.CLOCK_SCALE), N2L_MAILBOX_TEST_HASH_NS_PER_BYTE=str(
            round(self.HASH_FACTOR*self.HASH_SECONDS_PER_BYTE*1e9/self.CLOCK_SCALE)))

    def setUp(self):
        super().setUp()
        self.requests = []
        self.mailbox.event = lambda kind, **data: self.requests.append(data) if kind == 'mailbox-request' else None

    def copy_to_fpga(self, name, data):
        """The console Copy: optional STAT of the destination, its CANCEL, then the upload."""
        destination = self.inbox/name
        self.remote.inspect(str(destination), missing_ok=True); self.complete()
        self.assertEqual(self.remote.stat_result, StatAbsent(str(destination)))
        source = self.host/name; source.write_bytes(data)
        self.remote.upload_data(dict(path=str(source), bytes=len(data), sha256=hashlib.sha256(data).hexdigest()),
                                str(destination))
        # The console pump keeps stepping after an UNKNOWN event: its receipt goes to the guest.
        deadline = time.monotonic()+120
        while self.remote.file_steps is not None or self.remote.file_pending is not None or self.pump.files.unacked:
            self.assertLess(time.monotonic(), deadline, self.remote.file_status)
            self.pump.step(); time.sleep(.001)
        self.assertFalse(self.remote.file_fault, self.remote.file_status)
        return destination

    def labels(self):
        return [r['label'] for r in self.requests if r['label'] != 'poll']

    def assert_copy_order(self, labels, chunks, *, receipts=(1, 3)):
        assert_copy_order(self, labels, chunks, receipts=receipts)


# Request labels (polls excluded) of the console Copy that the host client fixes on
# every schedule (FILES.md "Request identity, credit and chains"): STAT setup chain,
# its receipt alone, CANCEL, its receipt alone, the upload setup chain, its receipt alone.
COPY_SETUP = ['file-begin+file-path+file-commit', 'file-ack', 'file-cancel', 'file-ack',
              'file-begin+file-path+file-commit', 'file-ack']
PUBLISH_CHAIN = 'file-seal+file-mode+file-publish'
CREDIT = 2  # v3/v4 streaming credit


def assert_copy_order(test, labels, chunks, *, receipts=(1, 3)):
    """The Copy's request order as invariants that hold on every valid schedule.

    Whether a CHUNK's event is back before the host builds its next record is a race
    between the host and the guest worker; the board's run happened to show two bare
    CHUNKs and then receipt+CHUNK throughout, but a bare CHUNK later, or two receipts
    after the last CHUNK, is an equally valid schedule. What the spec fixes:
    - the setup prefix (each step's final receipt alone);
    - every CHUNK sent exactly once (`chunks` CHUNK frames), the first with nothing to
      receipt yet;
    - credit: never more than CREDIT CHUNK requests without an intervening receipt;
    - after the last CHUNK only receipts, at least one, then exactly one publish chain;
    - after the chain only receipts, `receipts` = (fewest, most) of them.
    """
    message = f'request labels: {labels}'
    test.assertEqual(labels[:len(COPY_SETUP)], COPY_SETUP, message)
    test.assertEqual(labels.count(PUBLISH_CHAIN), 1, message)
    chain = labels.index(PUBLISH_CHAIN)
    stream = labels[len(COPY_SETUP):chain]
    carrying = [i for i, label in enumerate(stream) if 'file-chunk' in label]
    test.assertTrue(carrying, message)
    test.assertEqual(stream[0], 'file-chunk', message)
    test.assertTrue(set(stream[:carrying[-1]+1]) <= {'file-chunk', 'file-ack+file-chunk'}, message)
    test.assertEqual(sum(label.split('+').count('file-chunk') for label in stream), chunks, message)
    bare = 0
    for label in stream[:carrying[-1]+1]:
        bare = bare+1 if label == 'file-chunk' else 1
        test.assertLessEqual(bare, CREDIT, message)
    tail = stream[carrying[-1]+1:]
    test.assertTrue(tail and set(tail) == {'file-ack'}, message)
    after = labels[chain+1:]
    test.assertTrue(set(after) <= {'file-ack'} and receipts[0] <= len(after) <= receipts[1], message)


class CopyOrderOracleTests(unittest.TestCase):
    """The schedule invariants accept every valid schedule and catch each broken one."""
    BOARD = COPY_SETUP + ['file-chunk', 'file-chunk'] + ['file-ack+file-chunk']*15 + ['file-ack', PUBLISH_CHAIN, 'file-ack']

    def check(self, labels, receipts=(1, 3)):
        assert_copy_order(self, labels, 17, receipts=receipts)

    def test_valid_schedules_pass(self):
        stream = self.BOARD[len(COPY_SETUP):-3]
        for labels in (self.BOARD,                                                       # the board's run
                       COPY_SETUP + ['file-chunk', 'file-ack+file-chunk', 'file-chunk'] + stream[3:] + self.BOARD[-3:],
                       self.BOARD[:-3] + ['file-ack', 'file-ack', PUBLISH_CHAIN, 'file-ack', 'file-ack', 'file-ack']):
            with self.subTest(labels=labels):
                self.check(labels)

    def test_each_broken_schedule_fails(self):
        board, setup = self.BOARD, len(COPY_SETUP)
        for name, labels in (
                ('duplicated CHUNK', board[:-3] + ['file-ack+file-chunk'] + board[-3:]),
                ('dropped CHUNK', board[:setup+2] + board[setup+3:]),
                ('credit overflow', COPY_SETUP + ['file-chunk']*3 + board[setup+3:]),
                ('receipt before any event', COPY_SETUP + ['file-ack+file-chunk'] + board[setup+1:]),
                ('missing final receipt', board[:-3] + [PUBLISH_CHAIN, 'file-ack']),
                ('receipt alone mid-stream', board[:setup+4] + ['file-ack'] + board[setup+4:]),
                ('no publish chain', board[:-2]),
                ('second publish chain', board[:-1] + [PUBLISH_CHAIN, 'file-ack']),
                ('setup out of order', [board[2], board[1], board[0]] + board[3:]),
                ('no receipt after the chain', board[:-1]),
                ('request after the chain', board + ['file-chunk'])):
            with self.subTest(name), self.assertRaises(AssertionError):
                self.check(labels)
        with self.assertRaises(AssertionError):     # a failing chain receipt is exactly one record
            self.check(board[:-1] + ['file-ack', 'file-ack'], receipts=(1, 1))


@NATIVE_GUEST
class SlowHashV3Tests(SlowHashFixture):
    def test_board_order_1_mib_up_and_down_within_the_hash_deadlines(self):
        from src.nand2linux.tools import n2l_mailbox_wire as mailbox_wire
        size = mailbox_wire.FILE_LIMIT_V3
        data = bytes((i*131+5) % 251 for i in range(size))
        started = time.monotonic()
        destination = self.copy_to_fpga('board-1mib', data)
        # Each rehash outlasts the 1 s hold, so each chain event may get its own receipt.
        self.assert_copy_order(self.labels(), self.CHUNKS_1MIB)
        self.assertEqual(destination.read_bytes(), data)
        self.assertEqual(self.remote.uploaded['bytes'], size)
        chain = [v for k, v in self.events if k == 'file-event' and v.operation in
                 (files.Operation.SEAL, files.Operation.MODE, files.Operation.PUBLISH)]
        self.assertEqual([(v.outcome, v.state) for v in chain], [(1, 3), (1, 3), (1, 7)])
        # Four board-speed rehashes (SEAL, MODE, PUBLISH twice) of 58.7 s each on the board.
        self.assertGreater((time.monotonic()-started)*self.CLOCK_SCALE, 4*size*self.HASH_SECONDS_PER_BYTE)
        result = self.host/'board-1mib-down'
        self.remote.read(str(destination), result); self.complete(seconds=120)
        self.assertEqual(result.read_bytes(), data)
        self.assertFalse(list(self.inbox.glob('.n2l-*')))
        self.mailbox.close()


@NATIVE_GUEST
class SlowerHashV3Tests(SlowHashFixture):
    HASH_FACTOR = 4  # past the size-scaled SEAL deadline as well

    def test_a_rehash_beyond_the_scaled_deadline_still_fails_closed(self):
        from src.nand2linux.tools import n2l_mailbox_wire as mailbox_wire
        with self.assertRaisesRegex(transport.ProtocolError,
                                    r'status 7; 1 leading frames applied; no fallback or replay'):
            self.copy_to_fpga('too-slow', bytes(mailbox_wire.FILE_LIMIT_V3))
        # The chain's receipt (the UNKNOWN SEAL event) is the one failing record.
        self.assert_copy_order(self.labels(), self.CHUNKS_1MIB, receipts=(1, 1))
        self.assertEqual(self.requests[-1]['outcome'], 'failed')
        self.assertTrue(self.mailbox.failed)
        self.assertFalse((self.inbox/'too-slow').exists())
        sequences = [value for address, value in self.memory.writes if address == transport.MAILBOX+8]
        self.assertEqual(len(sequences), len(set(sequences)), 'no SEQ replayed')
        writes = len(self.memory.writes)
        with self.assertRaisesRegex(transport.ProtocolError, 'no window reuse or replay'):
            self.pump.step()
        self.assertEqual(len(self.memory.writes), writes, 'nothing written after the failure')


# v4 guest cost model from the 1 MiB board bench: SHA-256 38.2 us/B wall and 17.3 us/B CPU, xxHash32
# 1.54 us/B wall and 0.69 us/B CPU. Each v3 figure above swaps its SHA-256
# passes for xxHash32 passes in the same terms: the rehash (wall) 56 - 38.2 +
# 1.54 = 19.3 us/B, a block (worker CPU, one pass) 56 - 17.3 + 0.69 = 39.4 us/B,
# a record (daemon CPU, two passes) 80 - 2*(17.3 - 0.69) = 46.8 us/B.
V4_HASH_SECONDS_PER_BYTE, V4_RECORD_SECONDS_PER_BYTE, V4_BLOCK_SECONDS_PER_BYTE = 19.3e-6, 46.8e-6, 39.4e-6


@NATIVE_GUEST
class SlowHashV4Tests(SlowHashV3Tests):
    """The same board order with the v4 xxHash32 rehash cost."""
    OFFER_V4 = True
    BINARY = 'mailbox-native-slow-hash'
    HASH_SECONDS_PER_BYTE = V4_HASH_SECONDS_PER_BYTE


@NATIVE_GUEST
class SlowerHashV4Tests(SlowerHashV3Tests):
    """Past v4's 55 s + 40 us/B SEAL deadline (96.9 s at 1 MiB) but inside v3's 159.9 s:
    a v4 session fails closed on its own, tighter rehash bound."""
    OFFER_V4 = True
    HASH_SECONDS_PER_BYTE = V4_HASH_SECONDS_PER_BYTE
    HASH_FACTOR = 6  # 121.4 s per 1 MiB rehash


def clock_library():
    """mailbox_native_clock.h built as the host's shared library."""
    import ctypes
    output = ROOT/'workdir/mailbox/native'; output.mkdir(parents=True, exist_ok=True)
    library = output/'mailbox-native-clock.so'
    command = ['cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_NATIVE_CLOCK_LIBRARY', '-O2', '-Wall', '-Wextra',
               '-Werror', '-shared', '-fPIC', '-x', 'c', str(GUEST/'src/nand2linux/sw/hostd/mailbox_native_clock.h'),
               '-o', str(library)]
    compiled = subprocess.run(command, capture_output=True, text=True, timeout=45)
    if compiled.returncode:
        raise RuntimeError(compiled.stderr)
    loaded = ctypes.CDLL(str(library))
    loaded.onecpu_clock_ms.argtypes = [ctypes.c_char_p]
    loaded.onecpu_clock_ms.restype = ctypes.c_uint64
    loaded.onecpu_error.restype = ctypes.c_char_p
    loaded.onecpu_correct.argtypes = [ctypes.c_uint64]*4
    loaded.onecpu_correct.restype = ctypes.c_uint64
    loaded.onecpu_trajectory.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_uint]
    loaded.onecpu_trajectory.restype = ctypes.c_uint64
    loaded.onecpu_base_size.restype = ctypes.c_size_t
    loaded.onecpu_sampled.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_uint,
                                      ctypes.POINTER(ctypes.c_uint64), ctypes.c_uint]
    loaded.onecpu_sampled.restype = ctypes.c_uint64
    return loaded


@NATIVE_GUEST
class OneCpuClockArithmeticTests(unittest.TestCase):
    """The one-CPU correction over injected readings (ns since the baseline: wall, all
    run time on the CPU, the pair's own run time, the longest pair run delay)."""
    def test_only_foreign_time_that_held_the_pair_back_is_taken(self):
        correct = clock_library().onecpu_correct
        for name, (wall, busy, pair, waited), expected in (
                ('pair busy, no foreign time', (100, 100, 100, 40), 100),        # its own contention counts
                ('pair idle, a hog holds the CPU', (100, 100, 0, 0), 100),       # the model's time keeps flowing
                ('foreign time beyond the run delay', (100, 100, 40, 30), 70),   # the cap: only 30 held it back
                ('the pair\'s own run time grows', (100, 100, 70, 50), 70),     # 30 foreign, never the pair's 70
                ('CPU partly idle', (100, 60, 20, 25), 75)):                    # idle time is not foreign
            with self.subTest(name):
                self.assertEqual(correct(wall, busy, pair, waited), expected)

    def test_each_interval_is_charged_on_its_own_readings(self):
        """Cumulative readings (wall, busy, pair, daemon delay, worker delay, worker pid):
        foreign time saved while the pair was idle must not offset later self-contention."""
        import ctypes
        library = clock_library()
        def model(rows):
            flat = (ctypes.c_uint64*(6*len(rows)))(*[v for row in rows for v in row])
            return library.onecpu_trajectory(flat, len(rows))
        start = (0, 0, 0, 0, 0, 0)
        idle_hog = (100, 100, 0, 0, 0, 0)            # 100 foreign while the pair is idle
        alone = (200, 200, 100, 50, 0, 0)            # then the pair alone, 50 of self-wait
        self.assertEqual(model([start, idle_hog]), 100)
        self.assertEqual(model([start, idle_hog, alone]), 200)        # the second interval is charged 100
        # Mixed: idle with a hog, the pair sharing with a hog (60 foreign, 70 waited), then
        # a new worker (pid 7) whose own delay starts at 0.
        mixed = [start, idle_hog, (200, 200, 40, 70, 0, 0), (300, 280, 120, 70, 30, 7)]
        self.assertEqual(model(mixed), 100+40+100)    # 100; 100-60; 100 with no foreign time

    def test_one_sampler_makes_the_clock_independent_of_its_readers(self):
        """The sampler at a 1 ms period publishes; reads at any times, or none, see the
        same accumulation, and a sampling gap beyond 5 periods fails instead of merging."""
        import ctypes
        library, ms = clock_library(), 1000000
        def sampled(rows, reads=()):
            flat = (ctypes.c_uint64*(6*len(rows)))(*[v for row in rows for v in row])
            at = (ctypes.c_uint64*max(1, len(reads)))(*reads)
            return library.onecpu_sampled(flat, len(rows), at, len(reads))
        rows = [(0, 0, 0, 0, 0, 0), (ms, ms, 0, 0, 0, 0), (2*ms, 2*ms, ms, ms//2, 0, 0)]
        none, interleaved = sampled(rows), sampled(rows, (ms//3, ms+1, ms+ms//2, 2*ms))
        self.assertEqual((none, interleaved), (2*ms, 2*ms))    # idle hog then the pair alone: both charged in full
        gap = [rows[0], (6*ms, 6*ms, 0, 0, 0, 0)]               # an omitted sample: 6 periods in one interval
        self.assertEqual(sampled(gap), 2**64-1)
        self.assertEqual(sampled(rows, (8*ms,)), 2**64-1)     # a read 6 periods after the last sample


class OneCpuClock:
    """The daemon's one-CPU clock (mailbox_native_clock.h, loaded as a library): scaled
    time without other processes' time on the pinned CPU. Board seconds."""
    def __init__(self, library, base):
        self.library, self.base = library, base

    def __call__(self):
        deadline = time.monotonic()+10
        while not (self.base.exists() and self.base.stat().st_size == self.library.onecpu_base_size()):
            if time.monotonic() > deadline:
                raise RuntimeError('one-CPU clock baseline was never written')
            time.sleep(.001)
        ms = self.library.onecpu_clock_ms(str(self.base).encode())
        if ms == 2**64-1:
            raise RuntimeError('one-CPU clock unavailable: '+self.library.onecpu_error().decode())
        return ms/1000

    def sleep(self, seconds):
        target, deadline = self()+max(0, seconds), time.monotonic()+30
        while self() < target:
            if time.monotonic() > deadline:   # a clock that stops would otherwise hang the host
                raise RuntimeError('one-CPU clock stopped advancing')
            time.sleep(.0005)


class BridgeOnlyGuest(SlowGuest):
    """Board bridge burst timing only; the native daemon supplies its own service time."""
    FIXED_SECONDS = HOLD_SECONDS = 0


class OneCpuFixture(SlowHashFixture):
    """The board's 1 MiB Copy on one emulated 12.5 MHz guest CPU.

    On the board (image v3-007) the 16th and last full CHUNK came back UNKNOWN
    (ECANCELED, phase NONE) at its fixed 5 s worker deadline. Earlier blocks run while the
    host commits the next full record, about 8.5 s with the daemon idle. That block instead
    shares the CPU with the daemon's final short record and its holding polls. Here the
    daemon and its worker are pinned to one host CPU. A block costs the worker 56 us per
    byte of CPU (board estimate), a record costs the daemon 80 us per request and response
    byte (board measurement), and a hold competes for the CPU instead of sleeping. The
    host sees board bridge burst times, and every clock runs CLOCK_SCALE times faster.
    """
    BINARY = 'mailbox-native-one-cpu'
    BLOCK_SECONDS_PER_BYTE, RECORD_SECONDS_PER_BYTE = 56e-6, 80e-6
    BLOCK_FACTOR = 1  # multiple of the board block cost

    @property
    def ENV(self):
        def ns(seconds):
            return str(round(seconds*1e9/self.CLOCK_SCALE))
        return dict(super().ENV, N2L_MAILBOX_TEST_ONE_CPU='1', N2L_MAILBOX_TEST_CLOCK_BASE=str(self.clock_base),
                    N2L_MAILBOX_TEST_BLOCK_NS_PER_BYTE=ns(self.BLOCK_FACTOR*self.BLOCK_SECONDS_PER_BYTE),
                    N2L_MAILBOX_TEST_RECORD_NS_PER_BYTE=ns(self.RECORD_SECONDS_PER_BYTE))

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clock_library = clock_library()

    def guest_memory(self):
        self.clock_base = self.root/'onecpu-clock.bin'
        clock = OneCpuClock(self.clock_library, self.clock_base)
        return BridgeOnlyGuest(clock, byte_seconds=0), clock

    def chunk_events(self):
        return [v for k, v in self.events if k == 'file-event' and v.operation == files.Operation.CHUNK]


@NATIVE_GUEST
class OneCpuV3Tests(OneCpuFixture):
    MARGIN = .75  # a worker may use at most this fraction of its deadline

    def test_board_order_1_mib_up_and_down_on_one_guest_cpu(self):
        from src.nand2linux.tools import n2l_mailbox_wire as mailbox_wire
        size = mailbox_wire.FILE_LIMIT_V3
        data = bytes((i*131+9) % 251 for i in range(size))
        destination = self.copy_to_fpga('one-cpu-1mib', data)
        self.assert_copy_order(self.labels(), self.CHUNKS_1MIB)
        self.assertEqual([(v.outcome, v.sequence) for v in self.chunk_events()], [(1, n) for n in range(1, 18)])
        self.assertEqual(destination.read_bytes(), data)
        result = self.host/'one-cpu-1mib-down'
        self.remote.read(str(destination), result); self.complete(seconds=120)
        self.assertEqual(result.read_bytes(), data)
        self.assertFalse(list(self.inbox.glob('.n2l-*')))
        self.mailbox.close(); self.native.close()
        # Measured margin: each streaming worker's worst elapsed time against its own deadline.
        worst = {kind: (int(replies), int(elapsed), int(timeout)) for kind, replies, elapsed, timeout in
                 re.findall(r'stream (\w+) replies=(\d+) worst_elapsed_ms=(\d+) timeout_ms=(\d+)', self.native.diagnostic)}
        print(f'\none-CPU worst worker elapsed/deadline ms: {worst}', flush=True)
        self.assertEqual(sorted(worst), ['CHUNK', 'NEXT'])
        self.assertEqual((worst['CHUNK'][0], worst['NEXT'][0]), (17, 18))
        for kind, (_, elapsed, timeout) in worst.items():
            self.assertLess(elapsed, self.MARGIN*timeout, kind)


@NATIVE_GUEST
class OneCpuV4Tests(OneCpuV3Tests):
    """The board's 1 MiB Copy on one emulated guest CPU with the v4 costs; the
    unchanged CHUNK/NEXT deadlines keep their margin measured here."""
    OFFER_V4 = True
    HASH_SECONDS_PER_BYTE = V4_HASH_SECONDS_PER_BYTE
    BLOCK_SECONDS_PER_BYTE, RECORD_SECONDS_PER_BYTE = V4_BLOCK_SECONDS_PER_BYTE, V4_RECORD_SECONDS_PER_BYTE


@NATIVE_GUEST
class OneCpuSlowerV3Tests(OneCpuFixture):
    BLOCK_FACTOR = 4  # past the size-scaled block deadline even with the CPU to itself

    def test_a_block_beyond_the_scaled_deadline_still_fails_closed(self):
        # One full block: a second CHUNK record would race the expiry of the first. Arriving
        # after it, that record meets the halted adapter and is refused whole (status 6,
        # nothing applied), a specified outcome that ExpiredAdmissionV3Tests covers on its own.
        with self.assertRaisesRegex(transport.ProtocolError,
                                    r'status 7; 1 leading frames applied; no fallback or replay'):
            self.copy_to_fpga('too-slow', bytes(65400))
        # The block's own event is UNKNOWN for its deadline. Whether the worker's broken pipe
        # also surfaces as an asynchronous job-loss UNKNOWN before the failing receipt is a
        # race; that loss event (outcome 3, state 10, cleanup 3) is the only kind allowed after.
        chunks = self.chunk_events()
        self.assertEqual((chunks[0].outcome, chunks[0].error), (3, errno.ECANCELED), chunks)
        self.assertTrue(len(chunks) <= 2 and all((v.outcome, v.state, v.cleanup) == (3, 10, 3) for v in chunks[1:]), chunks)
        self.assertEqual(self.requests[-1]['outcome'], 'failed')
        self.assertTrue(self.mailbox.failed)
        self.assertFalse((self.inbox/'too-slow').exists())
        sequences = [value for address, value in self.memory.writes if address == transport.MAILBOX+8]
        self.assertEqual(len(sequences), len(set(sequences)), 'no SEQ replayed')
        writes = len(self.memory.writes)
        with self.assertRaisesRegex(transport.ProtocolError, 'no window reuse or replay'):
            self.pump.step()
        self.assertEqual(len(self.memory.writes), writes, 'nothing written after the failure')


@NATIVE_GUEST
class ExpiredAdmissionV3Tests(SlowHashFixture):
    """A record that reaches the guest strictly after its busy worker was lost is refused
    whole: the UNKNOWN CHUNK halted admission, so nothing in the record is dispatched."""
    @property
    def ENV(self):
        return dict(N2L_MAILBOX_TEST_BLOCK_NS_PER_BYTE='100000')   # 6.5 s per full block: the worker stays busy

    def test_a_record_after_worker_loss_is_refused_whole_without_dispatch(self):
        import signal
        exchange, chunks = self.mailbox.exchange, []
        pid = self.native.process.pid
        def children():
            return Path(f'/proc/{pid}/task/{pid}/children').read_text().split()
        def lose_the_worker_first(frames=(), **kwargs):
            if any(f.kind == live.FILE_REQUEST and f.data[:1] == bytes([files.Operation.CHUNK]) for f in frames):
                chunks.append(len(frames))
                if len(chunks) == 2:
                    worker = children()
                    self.assertEqual(len(worker), 1, 'the worker is busy with the first CHUNK')
                    self.native.process.send_signal(signal.SIGUSR1)   # the harness kills the worker
                    deadline = time.monotonic()+10
                    while worker[0] in children():                   # reaped: CHUNK UNKNOWN, admission halted
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.001)
            return exchange(frames, **kwargs)
        self.mailbox.exchange = lose_the_worker_first
        with self.assertRaisesRegex(transport.ProtocolError, r'status 6; 0 leading frames applied; no fallback or replay'):
            self.copy_to_fpga('lost', bytes(2*65400))
        self.assertEqual(len(chunks), 2)
        self.assertEqual(self.labels()[-2:], ['file-chunk', 'file-chunk'])
        self.assertEqual(self.requests[-1]['outcome'], 'failed')
        self.assertEqual([v for k, v in self.events if k == 'file-event' and v.operation == files.Operation.CHUNK], [])
        self.assertTrue(self.mailbox.failed)
        self.assertFalse((self.inbox/'lost').exists())
        sequences = [value for address, value in self.memory.writes if address == transport.MAILBOX+8]
        self.assertEqual(len(sequences), len(set(sequences)), 'no SEQ replayed')
        writes = len(self.memory.writes)
        with self.assertRaisesRegex(transport.ProtocolError, 'no window reuse or replay'):
            self.pump.step()
        self.assertEqual(len(self.memory.writes), writes, 'nothing written after the refusal')


@NATIVE_GUEST
class ExpiredAdmissionV4Tests(ExpiredAdmissionV3Tests):
    OFFER_V4 = True


@NATIVE_GUEST
class OneCpuSlowerV4Tests(OneCpuSlowerV3Tests):
    """v4 keeps the CHUNK deadline: a block past it still fails closed."""
    OFFER_V4 = True
    HASH_SECONDS_PER_BYTE = V4_HASH_SECONDS_PER_BYTE
    BLOCK_SECONDS_PER_BYTE, RECORD_SECONDS_PER_BYTE = V4_BLOCK_SECONDS_PER_BYTE, V4_RECORD_SECONDS_PER_BYTE
    BLOCK_FACTOR = 6  # 236 us/B: a full block needs 15.5 s against its 11.54 s deadline


if __name__ == '__main__':
    unittest.main()
