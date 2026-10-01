"""COM-only native serial link (local-N2L-HOST-D2XX-REMOVE-01): the embedded adapter, OPEN parsing, the removed
D2XX paths and saved-settings compatibility. No hardware, no Windows."""
import contextlib
import ctypes
import io
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c
from src.nand2linux.tools import n2l_console_setup as setup
from src.nand2linux.tools.tests.native_fakes import with_fake_comm


def frames(raw):
    """Length-prefixed replies; R's unframed 'R'/'D' phase markers are skipped."""
    packets = []
    while raw:
        if raw[:2] == b'RD':
            raw = raw[2:]; continue
        size = int.from_bytes(raw[:2], 'big'); packets.append(raw[2:2 + size]); raw = raw[2 + size:]
    return packets


class RemovedPathTests(unittest.TestCase):
    def test_no_d2xx_backend_remains(self):
        for name in ('_WINDOWS_D2XX', 'SERIAL_BACKENDS', 'AUTO_SERIAL_BACKEND'):
            self.assertFalse(hasattr(c, name), name)
        self.assertNotIn('d2xx', c._WINDOWS_SERIAL.lower())
        self.assertNotIn('ftd2xx', c._WINDOWS_SERIAL)
        self.assertNotIn('REFUSED', c._WINDOWS_SERIAL)
        for name in ('SERIAL_BACKENDS',):
            self.assertFalse(hasattr(setup, name), name)
        for table in (setup.KEYS, setup.DEFAULTS, setup.HINTS):
            self.assertNotIn('serial_backend', table)
        with self.assertRaises(TypeError):
            c.WindowsSerial(sys.executable, 'COM7', backend='com')

    def test_serial_backend_flag_is_gone_from_both_entry_points(self):
        from src.nand2linux.tools import n2l_console_app as app
        for main in (c.main, app.main):
            for value in ('d2xx', 'com'):
                with self.subTest(main=main.__module__, value=value), \
                        contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as done:
                    main(['--port', 'COM7', f'--serial-backend={value}', 'status'])
                self.assertEqual(done.exception.code, 2)
                self.assertIn(f'unrecognized arguments: --serial-backend={value}', err.getvalue())


class ComQueueTests(unittest.TestCase):
    """open_serial in-process: SetupComm rx 65536 / tx 4096, its BOOL checked, read-back sizes reported."""
    def open_serial(self, result=1, reported=None, backend='com', properties=1):
        namespace = {'ctypes': ctypes}
        exec(with_fake_comm(c._WINDOWS_COM), namespace)
        comm = namespace['FakeComm']
        comm.calls, comm.result, comm.reported, comm.properties = [], result, reported, properties
        opened = []
        class Serial:
            _port_handle = 7
            def __init__(self, **kw): self.kw = kw
            def open(self): opened.append(self.kw['baudrate'])
            def close(self): opened.append('closed')
        namespace['serial'] = types.SimpleNamespace(Serial=Serial)
        return namespace['open_serial'], comm, opened

    def test_com_open_requests_65536_rx_4096_tx_and_reports_the_read_back(self):
        open_serial, comm, opened = self.open_serial()
        port, note = open_serial('COM7', 2000000, 'com')
        self.assertEqual((note, opened, comm.calls), (b' com queues=65536/4096', [2000000], [(7, 65536, 4096)]))
        open_serial, comm, opened = self.open_serial(reported=(4096, 0))       # a driver may report other sizes
        self.assertEqual(open_serial('COM7', 2000000, 'com')[1], b' com queues=4096/0')
        open_serial, comm, opened = self.open_serial()
        self.assertEqual(open_serial('COM7', 2000000, None)[1], b'', 'the legacy harness keeps a plain OPEN')

    def test_setupcomm_false_fails_the_open_and_closes_the_port(self):
        open_serial, comm, opened = self.open_serial(result=0)
        with self.assertRaisesRegex(OSError, r'SetupComm\(65536, 4096\) failed: Windows error 87'):
            open_serial('COM7', 2000000, 'com')
        self.assertEqual(opened, [2000000, 'closed'])

    def test_getcommproperties_false_fails_the_open_and_closes_the_port(self):
        # Review V23: the read-back BOOL is checked too, after a successful SetupComm.
        open_serial, comm, opened = self.open_serial(properties=0)
        with self.assertRaisesRegex(OSError, r'GetCommProperties failed: Windows error 87'):
            open_serial('COM7', 2000000, 'com')
        self.assertEqual((comm.calls, opened), ([(7, 65536, 4096)], [2000000, 'closed']))


ADAPTER = '''
import ctypes, sys, types
sys.path.insert(0, {root!r})
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools.tests.native_fakes import with_fake_comm
COM_FAIL = False
COMM_SETUP = ''
READ = lambda n: b''
{setup}
loads = []
ctypes.WinDLL = lambda name, **kw: loads.append(name)
class Serial:
    def __init__(self, **kw): self.baudrate = kw['baudrate']; self.write_timeout = kw['write_timeout']
    def open(self):
        if COM_FAIL: raise OSError('could not open port COM7: access denied')
        sys.stderr.write('COM-OPEN\\n')
    _port_handle = 7
    def close(self): sys.stderr.write('COM-CLOSE\\n')
    def read(self, n): return READ(n)
    def write(self, data): return len(data)
    out_waiting = 0
sys.modules['serial'] = types.SimpleNamespace(Serial=Serial)
sys.argv = ['native', 'COM7', 'token', '2000000'] + {extra!r}
try:
    exec(with_fake_comm(core._WINDOWS_SERIAL.replace('owner = identity()', "owner = b'fake-owner'"), COMM_SETUP))
finally:
    sys.stderr.write(f'SETUPCOMM={{globals().get("FakeComm") and FakeComm.calls}} LOADS={{loads}}\\n')
'''


class AdapterTests(unittest.TestCase):
    def run_adapter(self, backend, request, *, setup=''):
        extra = [] if backend is None else [backend]
        script = ADAPTER.format(root=str(c.ROOT), extra=extra, setup=setup)
        return subprocess.run([sys.executable, '-c', script], input=request, capture_output=True, timeout=10)

    def test_com_child_opens_with_the_queue_read_back_and_loads_no_dll(self):
        done = self.run_adapter('com', b'C')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(frames(done.stdout), [b'OPEN fake-owner com queues=65536/4096', b'CLOSED fake-owner'])
        self.assertIn(b'SETUPCOMM=[(7, 65536, 4096)] LOADS=[]', done.stderr)
        done = self.run_adapter(None, b'C')
        self.assertEqual(frames(done.stdout)[0], b'OPEN fake-owner', 'no backend argument: legacy plain OPEN')

    def test_the_child_refuses_d2xx_auto_or_unknown_backends_unopened(self):
        for backend in ('d2xx', 'auto', 'usb'):
            with self.subTest(backend=backend):
                done = self.run_adapter(backend, b'C')
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, b'')
                self.assertIn(b'unsupported serial backend', done.stderr)
                self.assertNotIn(b'COM-OPEN', done.stderr)
                self.assertIn(b'LOADS=[]', done.stderr)

    def test_open_failures_send_no_open_reply(self):
        done = self.run_adapter('com', b'C', setup='COM_FAIL = True')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, b'', 'a failed COM open sends no OPEN and no REFUSED')
        self.assertIn(b'could not open port COM7', done.stderr)
        done = self.run_adapter('com', b'C', setup='COMM_SETUP = "FakeComm.result = 0"')
        self.assertNotEqual(done.returncode, 0, 'a SetupComm returning FALSE fails the open')
        self.assertEqual(done.stdout, b'')
        self.assertIn(b'SetupComm(65536, 4096) failed: Windows error 87', done.stderr)
        self.assertIn(b'COM-CLOSE', done.stderr)
        done = self.run_adapter('com', b'C', setup='COMM_SETUP = "FakeComm.properties = 0"')
        self.assertNotEqual(done.returncode, 0, 'a GetCommProperties returning FALSE fails the open')
        self.assertEqual(done.stdout, b'')
        self.assertIn(b'GetCommProperties failed: Windows error 87', done.stderr)
        self.assertIn(b'COM-CLOSE', done.stderr)

    def test_reads_up_to_4096_bytes(self):
        done = self.run_adapter('com', b'R\x10\x00C', setup="READ = lambda n: bytes(n % 251 for n in range(n))")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(frames(done.stdout)[1], bytes(n % 251 for n in range(4096)))
        self.assertEqual(c.READ_BINARY_MAX, 4096)
        done = self.run_adapter('com', b'R\x10\x01')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b'invalid size', done.stderr)


class HostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir'); self.addCleanup(temp.cleanup)
        root = patch.object(c, 'ROOT', Path(temp.name)); root.start(); self.addCleanup(root.stop)

    def adapter(self, suffix, head=b'OPEN 12:ab:'):
        real_popen = subprocess.Popen
        seen = []
        def launch(argv, **kw):
            seen.append(argv[5:])
            code = ("import sys; w=sys.stdout.buffer; ident=" + repr(head) + " + sys.argv[1].encode() + " + repr(suffix) +
                    "; w.write(len(ident).to_bytes(2,'big')+ident); w.flush(); sys.stdin.buffer.read(1); "
                    "r=b'CLOSED 12:ab:' + sys.argv[1].encode(); w.write(len(r).to_bytes(2,'big')+r); w.flush()")
            return real_popen([sys.executable, '-I', '-u', '-c', code, argv[6]], **kw)
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            return c.WindowsSerial(sys.executable, 'COM7'), seen

    def test_open_reply_must_be_com_with_queue_sizes(self):
        adapter, seen = self.adapter(b' com queues=65536/4096')
        self.assertEqual((adapter.backend, adapter.com_queues, seen[0][-1]), ('com', (65536, 4096), 'com'))
        self.assertEqual(adapter.backend_summary, 'COM port, driver queues rx 65536 / tx 4096 bytes')
        self.assertFalse(hasattr(adapter, 'latency_ms'))
        adapter.close()
        for head, suffix in ((b'OPEN 12:ab:', b' d2xx latency=1'), (b'OPEN 12:ab:', b' com'), (b'OPEN 12:ab:', b''),
                             (b'OPEN 12:ab:', b' com queues=65536'), (b'OPEN 12:ab:', b' com queues=x/1'),
                             (b'REFUSED 12:ab:', b' d2xx ftd2xx.dll unavailable')):
            with self.subTest(head=head, suffix=suffix), self.assertRaisesRegex(c.ConsoleError, 'identity mismatch'):
                self.adapter(suffix, head=head)
            records = list((c.ROOT / 'workdir').rglob('COM7.json'))
            self.assertEqual(len(records), 1, 'a refused open keeps its fail-closed ownership record')
            records[0].unlink()


def entry_args(**overrides):
    args = dict(interactive=False, port='COM7', output=None, prompt='# ', nonce='a5c0de00', helper=None,
                text_output='stdout', windows_python=sys.executable, host_directory=None, sdk_manifest=None)
    return types.SimpleNamespace(**dict(args, **overrides))


def opened_backend(opener):
    with tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir') as temp, \
            patch.object(c, 'ownership_directory', return_value=Path(temp)), \
            patch.object(c.subprocess, 'Popen', side_effect=OSError('recorded, not launched')) as launch:
        with contextlib.suppress(OSError):
            opener('COM7')
    return launch.call_args.args[0][-1]


class SettingsCompatibilityTests(unittest.TestCase):
    """A saved serial_backend from before the removal loads, opens COM and is retired once with a note."""
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir'); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'workdir').mkdir()
        root = patch.object(setup, 'ROOT', self.root); root.start(); self.addCleanup(root.stop)
        self.launcher = setup._launcher()

    def save(self, **values):
        base = {'transport': 'Start disconnected', 'port': 'COM7', 'prompt': '# ', 'files_backend': 'mailbox'}
        self.launcher.save_settings(dict(base, **values), self.root)

    def test_each_saved_value_is_retired_once_and_other_values_kept(self):
        for value, noted in (('d2xx', True), ('auto', True), ('usb', True), ('com', False)):
            with self.subTest(value=value):
                self.save(serial_backend=value, jtag_cable='USB-Blaster [USB-0]')
                self.assertNotIn('serial_backend', setup.load(), 'load never exposes the legacy key')
                note = setup.retire_serial_backend()
                if noted:
                    self.assertIn(f"'{value}' was removed with the D2XX backend", note)
                    self.assertIn('COM port', note)
                    self.assertIn('shown once', note)
                else:
                    self.assertIsNone(note, 'a saved com changes nothing the owner sees')
                saved = self.launcher.read_settings(self.root)
                self.assertNotIn('serial_backend', saved)
                self.assertEqual(saved['jtag_cable'], 'USB-Blaster [USB-0]')
                self.assertIsNone(setup.retire_serial_backend(), 'the note is shown once')

    def test_no_saved_key_changes_nothing(self):
        self.save()
        path = self.root / 'workdir/launchers/n2l_tui.json'
        before = path.read_bytes()
        self.assertIsNone(setup.retire_serial_backend())
        self.assertEqual(path.read_bytes(), before)
        self.assertNotIn('serial_backend', setup.validate(dict(setup.load(), serial_backend='d2xx')))

    def test_interactive_start_logs_the_note_once_and_opens_com(self):
        from src.nand2linux.tools import n2l_console_app as app
        self.save(serial_backend='d2xx')
        controller, _ = app.make(entry_args(interactive=True, port=None))
        notes = [line for line in controller.model.log if 'removed with the D2XX backend' in line]
        self.assertEqual(len(notes), 1)
        self.assertEqual(opened_backend(controller.opener), 'com')
        controller, _ = app.make(entry_args(interactive=True, port=None))
        self.assertFalse([line for line in controller.model.log if 'D2XX' in line])
        controller, _ = app.make(entry_args())
        self.assertEqual(opened_backend(controller.opener), 'com')

    def test_settings_form_has_no_serial_link_and_saving_drops_the_legacy_key(self):
        try:
            import textual  # noqa: F401
        except ImportError:
            self.skipTest('textual not installed; run with workdir/dashboard/venv')
        import asyncio
        from src.nand2linux.tools import n2l_console_app as app
        from src.nand2linux.tools.n2l_console_tui import Controller
        from src.nand2linux.tools.n2l_workbench_ui import Workbench
        self.save(transport='Native Windows Python (COM port)', windows_python=sys.executable, serial_backend='d2xx')
        async def scenario():
            controller = Controller(port=None, output=None)
            ui = app.build_app(controller, Workbench(self.root))
            async with ui.run_test(size=(130, 50)) as pilot:
                ui.action_settings()
                await pilot.pause(0.3)
                radios = len(ui.screen.query('#setup-serial_backend'))
                await pilot.click('#setup-save'); await pilot.pause(0.3)
                return radios, controller.opener
        radios, opener = asyncio.run(scenario())
        self.assertEqual(radios, 0)
        self.assertNotIn('serial_backend', self.launcher.read_settings(self.root))
        self.assertEqual(opened_backend(opener), 'com')

    def test_console_cli_launches_the_com_child(self):
        with tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir') as output, \
                patch.object(c, 'guest_connect_check'), \
                patch.object(c, 'ownership_directory', return_value=Path(output) / 'owners'), \
                patch.object(c.subprocess, 'Popen', side_effect=OSError('recorded, not launched')) as launch, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with contextlib.suppress(OSError, SystemExit):
                c.main(['--port', 'COM7', '--output', output + '/fresh', '--windows-python', sys.executable, 'status'])
        self.assertEqual(launch.call_args.args[0][-1], 'com')


class DoctorRelaunchTests(unittest.TestCase):
    def test_a_legacy_serial_backend_flag_is_dropped_from_the_relaunch(self):
        from src.nand2linux.tools import n2l_console_doctor_cli as cli
        for argv in (['python', '-m', 'app', '--interactive', '--serial-backend', 'd2xx', '--port', 'COM7'],
                     ['python', '-m', 'app', '--interactive', '--serial-backend=auto', '--port', 'COM7']):
            with self.subTest(argv=argv):
                command = cli.relaunch_command({'argv': argv, 'cwd': '/repo'}, Path('/repo'))
                self.assertNotIn('--serial-backend', command)
                self.assertNotIn('d2xx', command)
                self.assertTrue(command.endswith('--interactive --port COM7'))


if __name__ == '__main__':
    unittest.main()
