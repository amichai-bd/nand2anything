"""HOST data-snapshot upload: selection bounds, refusals, 0600-only, ELF path untouched, wire unchanged."""
import hashlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l_live as w
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_workbench_channel as channel
from src.nand2linux.tools.n2l_files_workspace import WorkspaceError
from src.nand2linux.tools import n2l_workbench_child_wire as cw
from src.nand2linux.tools import n2l_workbench_wire as f
from src.nand2linux.tools.n2l_workbench_remote import RemoteOperations
from src.nand2linux.tools.n2l_workbench_ui import Workbench
from src.nand2linux.tools.tests import test_n2l_workbench_throughput as model

EMPTY_SHA = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'


class Controls:
    """Mailbox stand-in with a negotiated window; records submissions, never transports."""
    def __init__(self, window=1):
        self.file_ready = True
        self.file_busy = False
        self.file_window = window
        self.submitted = []

    def submit_file(self, job, item):
        if self.file_busy:
            raise ValueError('credit unavailable')
        self.submitted.append((job, item))
        self.file_busy = True


class SelectionTests(unittest.TestCase):
    def setUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='test108-data-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.browser = host.HostBrowser(self.root)

    def test_size_bounds_zero_limit_and_over_limit(self):
        (self.root/'empty.bin').write_bytes(b'')
        (self.root/'limit.bin').write_bytes(b'\x5a'*262144)
        (self.root/'over.bin').write_bytes(b'\x5a'*262145)
        self.browser.select_data('empty.bin')
        self.assertEqual((self.browser.selected_data_bytes, self.browser.selected_data_sha256), (0, EMPTY_SHA))
        self.browser.select_data('limit.bin')
        self.assertEqual(self.browser.selected_data_bytes, 262144)
        with self.assertRaisesRegex(WorkspaceError, 'regular file within size limit'):
            self.browser.select_data('over.bin')
        self.assertIsNone(self.browser.selected_data)  # failed selection clears the snapshot

    def test_symlink_directory_and_c_source_as_data(self):
        (self.root/'target.bin').write_bytes(b'abc')
        os.symlink(self.root/'target.bin', self.root/'link.bin')
        (self.root/'sub').mkdir()
        (self.root/'hello.c').write_text('int main(void){return 0;}\n')
        with self.assertRaises((OSError, host.WorkbenchError, WorkspaceError)):
            self.browser.select_data('link.bin')  # NOFOLLOW: links are never snapshotted
        with self.assertRaises((OSError, host.WorkbenchError, WorkspaceError)):
            self.browser.select_data('sub')
        self.browser.select_data('hello.c')  # .c is legitimate data too; Build selection is separate
        self.assertEqual(self.browser.selected_data_bytes, len('int main(void){return 0;}\n'))
        self.assertIsNone(self.browser.selected)

    def test_ui_action_and_command_refusals(self):
        (self.root/'note.txt').write_bytes(b'hello data\n')
        ui = Workbench(self.root)
        controls = Controls()
        ui.attach_remote(controls, f, cw)
        with self.assertRaisesRegex(ValueError, 'requires a HOST data snapshot'):
            ui.remote_command('upload-data /host/note 0600')
        ui.action('cycle')
        deadline = time.monotonic()+2
        while ui.busy and time.monotonic() < deadline:
            ui.poll(); time.sleep(.001)
        self.assertFalse(ui.busy)
        ui.cursor = [e.name for e in ui.entries].index('note.txt')
        ui.action('data')
        self.assertIn('Data snapshot: note.txt 11 B sha256', ui.message)
        with self.assertRaisesRegex(ValueError, '0700 is reserved for validated ELF uploads'):
            ui.remote_command('upload-data /host/note 0700')
        with self.assertRaisesRegex(ValueError, 'requires a validated Build result'):
            ui.remote_command('upload /host/note 0600')  # the ELF path still demands a Build result
        (self.root/'note.txt').write_bytes(b'changed\n')
        with self.assertRaisesRegex(ValueError, 'data snapshot changed since selection'):
            ui.remote_command('upload-data /host/note 0600')
        (self.root/'note.txt').write_bytes(b'hello data\n')
        ui.remote_command('upload-data /host/note')
        self.assertEqual(len(controls.submitted), 1)
        self.assertEqual(ui.remote.file_status, 'Uploading 11 data bytes to /host/note; mode 0600; no replace; no Run offered')
        self.assertEqual(ui._pending_data['sha256'], hashlib.sha256(b'hello data\n').hexdigest())
        self.assertEqual(ui.data_uploads, [])  # evidence record only after publication completes
        with self.assertRaisesRegex(ValueError, 'below /host'):
            RemoteOperations(Controls(), f, cw).upload_data(dict(path=str(self.root/'note.txt'), sha256='x', bytes=1), '/tmp/note')


class RoundTripTests(model.ModelFixture, unittest.TestCase):
    def data_round_trip(self, content, window):
        s, controls, workbench, ui, pump, device = self.compose(window=window)
        source = self.root/'payload.bin'
        source.write_bytes(content)
        workbench.browser.select_data('payload.bin')
        workbench.remote_command('upload-data /host/payload 0600')
        destination = self.root/f'payload{window}.back'
        ui.actions.append((30.0+len(content)/50, lambda: workbench.remote_command(f'download /host/payload {destination}')))
        pump.run()
        self.assertEqual(device.published, content)
        self.assertEqual(destination.read_bytes(), content)
        self.assertEqual(workbench.remote.download['sha256'], hashlib.sha256(content).hexdigest())
        self.assertEqual(workbench.remote.uploaded['kind'], 'data')
        self.assertEqual(workbench.remote.uploaded['mode'], 0o600)
        modes = [f.parse_mode(r.data) for r in device.requests if r.operation == f.Operation.MODE]
        self.assertEqual(modes, [0o600])
        return device

    def test_eight_kib_data_round_trip_window_one_and_three(self):
        content = bytes((i*7+3) & 0xff for i in range(8192))
        for window in (1, 4):
            with self.subTest(window=window):
                with patch.object(channel, 'DEPLOYED_WINDOW', 3 if window == 4 else 1):
                    device = self.data_round_trip(content, window)
                self.assertEqual(device.max_slots, 1 if window == 1 else 3)

    def test_host_only_delete_refused_without_negotiated_capability(self):
        for window in (1, 4):
            s, controls, workbench, ui, pump, device = self.compose(window=window)
            self.assertFalse(controls.file_delete)
            with self.assertRaisesRegex(ValueError, 'did not advertise file-delete-v1'):
                workbench.remote_command('rm /host/payload')
            self.assertEqual(device.requests, [])  # nothing reached the relay

    def test_host_only_delete_removes_published_file_through_rw_view(self):
        s, controls, workbench, ui, pump, device = self.compose(window=4, delete=True)
        self.assertTrue(controls.file_delete)
        self.assertEqual(controls.file_window, 1)
        (self.root/'payload.bin').write_bytes(b'abc')
        workbench.browser.select_data('payload.bin')
        workbench.remote_command('upload-data /host/payload 0600')
        with self.assertRaisesRegex(ValueError, 'rm /host/NAME'):
            workbench.remote_command('rm')
        with self.assertRaisesRegex(ValueError, 'below /host'):
            workbench.remote_command('rm /tmp/payload')
        ui.actions.append((30.0, lambda: workbench.remote_command('rm /host/payload')))
        pump.run()
        self.assertEqual(device.published, b'abc')
        begins = [f.Begin.parse(r.data) for r in device.requests if r.operation == f.Operation.BEGIN]
        self.assertEqual([(b.kind, b.length, b.offset) for b in begins], [(1, 3, 0), (5, 0, 0)])
        paths = [r.data for r in device.requests if r.operation == f.Operation.PATH]
        self.assertEqual(paths, [b'/.host-rw/payload\0', b'/.host-rw/payload\0'])
        with self.assertRaisesRegex(ValueError, 'internal mount'):
            workbench.remote_command('download /.host-rw/payload '+str(self.root/'x'))
        with self.assertRaisesRegex(ValueError, 'internal mount'):
            workbench.remote_command('list /.host-rw')
        self.assertEqual(device.files, {})
        self.assertEqual(workbench.remote.file_status, 'Deleted /host/payload from the host-owned area')

    def test_empty_file_seals_and_publishes_without_chunk(self):
        device = self.data_round_trip(b'', 4)
        operations = [r.operation for r in device.requests]
        self.assertNotIn(f.Operation.CHUNK, operations)
        self.assertIn(f.Operation.SEAL, operations)
        self.assertIn(f.Operation.PUBLISH, operations)
        begin = [f.Begin.parse(r.data) for r in device.requests if r.operation == f.Operation.BEGIN][0]
        self.assertEqual((begin.length, begin.sha256.hex()), (0, EMPTY_SHA))

    def test_frame_sequence_identical_for_elf_and_data_of_equal_length(self):
        def frames(device):
            out = []
            for label, *_ in device.frames:
                if label is None or label.kind not in (w.FILE_REQUEST, w.FILE_EVENT_ACK):
                    continue
                if label.kind == w.FILE_REQUEST:
                    request = f.Request.parse(label, model.OWNER, label.base, label.seq)
                    out.append(('REQ', request.operation.name, len(request.data), request.sequence, request.offset))
                else:
                    out.append(('ACK',))
            return out
        for window in (1, 4):
            with self.subTest(window=window):
                s, controls, workbench, ui, pump, device = self.compose(window=window)
                data, result = self.artifact(4096)
                workbench.remote.upload(result, '/host/hello', 0o700)
                pump.run()
                elf_frames = frames(device)
                s, controls, workbench, ui, pump, device = self.compose(window=window)
                (self.root/'same.bin').write_bytes(bytes(range(256))*16)
                workbench.browser.select_data('same.bin')
                workbench.remote_command('upload-data /host/hello 0600')  # same destination length as the ELF run
                pump.run()
                data_frames = frames(device)
                self.assertEqual(elf_frames, data_frames)  # identical kinds/operations/sizes/sequence/offsets


if __name__ == '__main__':
    unittest.main()


class EvidenceRecordTests(model.ModelFixture, unittest.TestCase):
    def test_one_data_upload_record_per_publication_and_none_on_refusal(self):
        from src.nand2linux.tools import n2l_console_tui as tui
        content = b'evidence-bytes\n'
        s, controls, workbench, ui, pump, device = self.compose(window=4)
        (self.root/'ev.bin').write_bytes(content)
        workbench.browser.select_data('ev.bin')
        with self.assertRaisesRegex(ValueError, '0700 is reserved'):
            workbench.remote_command('upload-data /host/ev 0700')
        self.assertEqual(workbench.data_uploads, [])
        s.live_state = {'owner': f'{model.OWNER:016x}'}
        workbench.remote_command('upload-data /host/ev 0600')
        self.assertEqual(workbench.data_uploads, [])  # nothing until publication completes
        original_tick = ui.tick
        def tick(now):
            original_tick(now)
            tui.record_data_uploads(workbench, s)  # the controller drains after each remote event
        ui.tick = tick
        pump.run()
        records = [data for kind, data in s.events if kind == 'data-upload']
        self.assertEqual(len(records), 1)
        record = records[0]
        digest = hashlib.sha256(content).hexdigest()
        self.assertEqual(record['owner'], f'{model.OWNER:016x}')
        self.assertEqual(record['job'], workbench.remote.job)
        self.assertEqual((record['path'], record['sha256'], record['bytes'], record['mode']), (str(self.root/'ev.bin'), digest, len(content), 0o600))
        self.assertEqual((record['destination'], record['published'], record['published_sha256'], record['published_bytes']),
                         ('/host/ev', '/host/ev', digest, len(content)))
        self.assertEqual(workbench.data_uploads, [])
        self.assertEqual(tui.record_data_uploads(workbench, s), 0)
