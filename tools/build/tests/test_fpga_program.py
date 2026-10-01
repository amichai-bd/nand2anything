"""Fake executables only: no programmer, JTAG, UART or FPGA access."""
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools.build import fpga_program as fpga, process_worker


class ProgrammerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.output = self.root / 'workdir/action'
        self.sof = self.root / 'fixture.sof'
        self.sof.write_bytes(b'fixture SRAM bytes')
        self.events = []
        self.calls = []
        self.spec = dict(programmer=self.tool('programmer', 'print("programmed")'),
                         jtagconfig=self.tool('jtagconfig', 'print("1) TestCable [USB-0]\\n  031050DD 10M50DA")'),
                         cable='TestCable [USB-0]', chain=[dict(idcode='031050DD', name='10M50DA')],
                         device_position=1, device='10M50DAF484C7G',
                         sof=dict(path=str(self.sof), sha256=hashlib.sha256(self.sof.read_bytes()).hexdigest()),
                         timeout_seconds=2, discovery_timeout_seconds=2)

    def tool(self, name, code):
        path = self.root / name
        path.write_text('#!' + sys.executable + '\n' + code + '\n')
        path.chmod(0o700)
        return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def authorize(self, token, plan):
        self.assertEqual(token, 'approved-fixture')
        self.calls.append(plan['plan_sha256'])

    def execute(self, plan=None, **kwargs):
        return fpga.execute(plan or fpga.plan(self.root, self.spec, self.output),
                            authorization='approved-fixture', authorize=kwargs.pop('authorize', self.authorize),
                            event=kwargs.pop('event', self.events.append), **kwargs)

    def test_passive_plan_and_exact_sram_argv(self):
        plan = fpga.plan(self.root, self.spec, self.output)
        self.assertFalse(self.output.exists())
        self.assertEqual(plan['program_argv'], [self.spec['programmer']['path'], '-c', 'TestCable [USB-0]',
            '-m', 'jtag', '-o', f'p;{self.output}/approved.sof@1'])
        self.assertEqual(plan, fpga.plan(self.root, self.spec, self.output))

    def test_success_records_native_identity_and_snapshot(self):
        result = self.execute()
        self.assertEqual((result['status'], result['actual_program_result'], result['hold']), ('PASS', 'PASS', False))
        self.assertEqual(len(self.calls), 3)
        self.assertEqual((self.output / 'approved.sof').read_bytes(), self.sof.read_bytes())
        terminal = json.loads((self.output / 'program.result.json').read_text())
        self.assertGreater(terminal['identity']['pid'], 0)
        self.assertEqual(terminal['identity']['platform'], 'posix')

    def test_no_authorization_or_recording_no_launch(self):
        def reject(*args):
            raise RuntimeError('not authorized or recorder unavailable')
        for kwargs in (dict(authorize=reject), dict(event=reject)):
            with self.subTest(kwargs=kwargs), self.assertRaises(RuntimeError):
                self.execute(**kwargs)
            self.assertFalse(self.output.exists())

    def test_changed_image_or_tool_invalidates_plan(self):
        plan = fpga.plan(self.root, self.spec, self.output)
        self.sof.write_bytes(b'different')
        with self.assertRaisesRegex(ValueError, 'SOF bytes changed'):
            self.execute(plan)
        self.assertFalse(self.output.exists())

    def test_ambiguous_malformed_or_changed_chain_does_not_program(self):
        for text in ('1) same\n  031050DD part\n1) same\n  031050DD part',
                     '1) Cable\n  00000000 UNKNOWN', 'Warning: failed'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                fpga.parse_chain(text)
        self.spec['chain'] = [dict(idcode='031050DD', name='WRONG')]
        result = self.execute()
        self.assertEqual(result['status'], 'UNKNOWN')
        self.assertFalse((self.output / 'program.intent.json').exists())

    def test_cancellation_before_and_between_stages(self):
        result = self.execute(cancel_requested=lambda: True)
        self.assertEqual(result['status'], 'CANCELLED')
        self.assertFalse(self.output.exists())
        cancelled = False
        def event(value):
            nonlocal cancelled
            if value['kind'] == 'device-verified':
                cancelled = True
        result = self.execute(event=event, cancel_requested=lambda: cancelled)
        self.assertEqual(result['status'], 'CANCELLED')
        self.assertFalse((self.output / 'program.intent.json').exists())

    def test_active_cancellation_finishes_programmer(self):
        self.spec['programmer'] = self.tool('programmer', 'import time; time.sleep(.15); print("finished")')
        result = self.execute(cancel_requested=lambda: (self.output / 'program.owner.json').exists())
        self.assertEqual(result['actual_program_result'], 'PASS')
        self.assertTrue(result['cancellation_requested'])
        self.assertEqual((self.output / 'program.log').read_text(), 'finished\n')

    def test_cancellation_at_last_prelaunch_boundary(self):
        cancelled = threading.Event()
        def event(value):
            if value['kind'] == 'stage-start' and value['stage'] == 'program':
                cancelled.set()
        result = self.execute(event=event, cancel_requested=cancelled.is_set)
        self.assertEqual(result['status'], 'CANCELLED')
        self.assertEqual(result['actual_program_result'], 'NOT_STARTED')
        self.assertFalse((self.output / 'program.owner.json').exists())

    def test_snapshot_prevents_original_source_substitution(self):
        def authorize(token, plan):
            self.authorize(token, plan)
            if len(self.calls) == 3:
                self.sof.write_bytes(b'substituted after snapshot')
        result = self.execute(authorize=authorize)
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual((self.output / 'approved.sof').read_bytes(), b'fixture SRAM bytes')

    def test_busy_before_program_rejects_without_launch(self):
        def authorize(token, plan):
            self.authorize(token, plan)
            if len(self.calls) == 3:
                raise RuntimeError('server resource lease is busy')
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            self.execute(authorize=authorize)
        self.assertTrue((self.output / 'identify.result.json').exists())
        self.assertFalse((self.output / 'program.owner.json').exists())

    def test_program_timeout_is_unknown_and_never_kills_tool(self):
        self.spec['programmer'] = self.tool('programmer', 'import time; print("alive",flush=True); time.sleep(.8); print("finished")')
        self.spec['timeout_seconds'] = .15
        result = self.execute()
        self.assertEqual((result['status'], result['actual_program_result'], result['hold']), ('UNKNOWN', 'UNKNOWN', True))
        identity = result['process_identity']
        try:
            row = process_worker.processes().get(identity['pid'])
            self.assertIsNotNone(row)
            self.assertEqual(row[1], identity['start_ticks'])
            for helper in fpga._UNRESOLVED:
                helper.wait(timeout=3)
            self.assertEqual((self.output / 'program.log').read_text(), 'alive\nfinished\n')
            self.assertEqual(json.loads((self.output / 'result.json').read_text())['status'], 'UNKNOWN')
        finally:
            for helper in fpga._UNRESOLVED:
                if helper.poll() is None:
                    if identity:
                        process_worker.signal_identity(identity['pid'], identity['start_ticks'], signal.SIGKILL)
                    helper.wait(timeout=3)
            fpga._UNRESOLVED.clear()

    def test_recording_failure_after_completion_preserves_actual_result(self):
        def event(value):
            if value['kind'] == 'stage-finish' and value['stage'] == 'program':
                raise RuntimeError('mandatory DB write failed')
        result = self.execute(event=event)
        self.assertEqual((result['status'], result['actual_program_result'], result['hold']), ('UNKNOWN', 'PASS', True))

    def test_final_recording_failure_rewrites_receipt_without_losing_actual_pass(self):
        def event(value):
            if value['kind'] == 'programmer-result':
                raise RuntimeError('final recorder unavailable')
        result = self.execute(event=event)
        self.assertEqual((result['status'], result['actual_program_result'], result['hold']), ('UNKNOWN', 'PASS', True))
        self.assertEqual(json.loads((self.output / 'result.json').read_text()), result)
        self.assertIn('final recorder', result['recording_error'])

    def test_surviving_new_session_descendant_keeps_unknown_hold(self):
        self.spec['programmer'] = self.tool('programmer',
            'import subprocess,sys\n'
            'subprocess.Popen([sys.executable,"-c","import time; time.sleep(.7); print(123)"], start_new_session=True)')
        self.spec['timeout_seconds'] = .15
        try:
            result = self.execute()
            self.assertEqual((result['status'], result['hold']), ('UNKNOWN', True))
            self.assertFalse((self.output / 'program.result.json').exists())
            for helper in fpga._UNRESOLVED:
                helper.wait(timeout=3)
            terminal = json.loads((self.output / 'program.result.json').read_text())
            self.assertTrue(terminal['tree_terminal'])
            self.assertEqual(json.loads((self.output / 'result.json').read_text())['status'], 'UNKNOWN')
        finally:
            for helper in fpga._UNRESOLVED:
                helper.wait(timeout=3)
            fpga._UNRESOLVED.clear()

    def test_abnormal_helper_exit_does_not_accept_completion_receipt(self):
        original = fpga.subprocess.Popen
        def launch(*args, **kwargs):
            child = original(*args, **kwargs)
            real_wait = child.wait
            def abnormal_wait(*args, **kwargs):
                real_wait(*args, **kwargs)
                return 19 if (self.output / 'program.result.json').exists() else 0
            child.wait = abnormal_wait
            return child
        with patch.object(fpga.subprocess, 'Popen', side_effect=launch):
            result = self.execute()
        self.assertEqual((result['status'], result['actual_program_result'], result['hold']), ('UNKNOWN', 'PASS', True))

    def test_flash_unsafe_output_and_unknown_tool_rejected(self):
        for path in (self.root / 'outside', self.root / 'workdir/a;erase', self.root / 'workdir/../outside'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                fpga.plan(self.root, self.spec, path)
        self.spec['sof']['path'] = str(self.root / 'flash.pof')
        with self.assertRaisesRegex(ValueError, '.sof'):
            fpga.plan(self.root, self.spec, self.output)

    def test_windows_path_mapping_and_native_creation_identity_without_windows_io(self):
        self.assertEqual(fpga._windows('/mnt/c/tools/programmer.exe', None), 'C:\\tools\\programmer.exe')
        self.assertEqual(fpga._windows('/home/fixture/approved.sof', 'TestDistro'),
                         '\\\\wsl.localhost\\TestDistro\\home\\fixture\\approved.sof')
        with self.assertRaises(ValueError):
            fpga._windows('/home/fixture/approved.sof', 'bad\\share')
        def times(handle, created, exited, kernel, user):
            self.assertEqual(handle.value, 123)
            created._obj.dwHighDateTime = 3
            created._obj.dwLowDateTime = 7
            return True
        kernel = SimpleNamespace(GetProcessTimes=times)
        with patch.object(fpga.native, 'os', SimpleNamespace(name='nt')), \
             patch.object(fpga.native.ctypes, 'WinDLL', return_value=kernel, create=True):
            identity = fpga.native.process_identity(SimpleNamespace(pid=456, _handle=123))
        self.assertEqual(identity, dict(platform='windows', pid=456, created_filetime=(3 << 32) | 7))

    def test_windows_job_waits_for_descendants_and_never_sets_kill_flags(self):
        counts = iter((3, 2, 1))
        calls = []
        def create(security, name):
            calls.append('create')
            return 41
        def current():
            return 42
        def assign(job, process):
            self.assertEqual((job, process), (41, 42))
            calls.append('assign-before-launch')
            return True
        def query(job, kind, data, size, returned):
            self.assertEqual((job, kind, size), (41, 1, 48))
            data._obj.active = next(counts)
            calls.append('query')
            return True
        kernel = SimpleNamespace(CreateJobObjectW=create, GetCurrentProcess=current,
            AssignProcessToJobObject=assign, QueryInformationJobObject=query)
        with patch.object(fpga.native, 'os', SimpleNamespace(name='nt')), \
             patch.object(fpga.native.ctypes, 'WinDLL', return_value=kernel, create=True), \
             patch.object(fpga.native.time, 'sleep'):
            tree = fpga.native.ProcessTree()
            tree.wait()
        self.assertEqual(calls, ['create', 'assign-before-launch', 'query', 'query', 'query'])


if __name__ == '__main__':
    unittest.main()
