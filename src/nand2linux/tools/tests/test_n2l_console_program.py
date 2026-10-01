"""Bounded program operations on fake UART only; no target/native execution."""
import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import shlex
import struct
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c, n2l_console_tui as ui
from src.nand2linux.tools.tests.test_n2l_console import Clock, Shell, PROMPT
from src.nand2linux.tools.tests.test_n2l_console_upload import elf

GUEST = '/tmp/program87/hello'


def plan(op='upload-program', data=None, argv=(), **kw):
    data = elf() if data is None else data
    return c.program_plan(op, data, hashlib.sha256(data).hexdigest(), GUEST, argv, **kw)


def invoke(s, p, data=None):
    data = elf() if data is None else data
    if p['op'] == 'upload-program':
        return s.upload_program(data, p['sha256'], p['guest'], confirmation=p['confirmation'])
    return s.run_program(data, p['sha256'], p['guest'], p['argv'],
                         confirmation=p['confirmation'], budget=p['whole_seconds'])


class ProgramShell(Shell):
    def __init__(self, clock, failure=None, **kw):
        super().__init__(clock, **kw)
        self.failure = failure
        self.commands = []
        self.encoded = b''
        self.part = None
        self.installed = None
        self.executed = []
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
            return b'3\r\n', b'0'
        if cmd == "printf 'N2L' | sha256sum":
            return hashlib.sha256(b'N2L').hexdigest().encode()+b'  -\r\n', b'0'
        if 'command -v ln' in cmd:
            return b'', b'1' if self.failure in ('existing', 'symlink', 'tmp-symlink') else b'0'
        if cmd.startswith('mkdir -m 700 '):
            return b'', b'1' if self.failure == 'ln-capability' else b'0'
        match = re.fullmatch(r"printf '%s' '([A-Za-z0-9+/=]+)' >> /tmp/[\w-]+/.program.b64", cmd)
        if match:
            self.encoded += match[1].encode()
            if self.failure == 'interrupted':
                raise OSError('fake cable failure')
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
        if 'chmod 500 ' in cmd:
            if self.failure in ('publish-existing', 'publish-symlink', 'publish-directory'):
                return b'', b'1'
            self.installed = self.part
            return b'', b'0'
        if 'test "$(sha256sum' in cmd:
            if self.failure in ('run-identity', 'run-symlink', 'run-missing', 'run-nonzero'):
                return b'', b'1'
            self.executed.append(shlex.split(cmd.rsplit(' && ', 1)[1]))
            return b'hello program\r\n', b'0'
        raise AssertionError('unhandled fake command '+cmd)


def session(failure=None):
    clock = Clock()
    shell = ProgramShell(clock, failure)
    s = c.Session(shell, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                  clock=clock, sleep=clock.sleep, prompt=PROMPT, nonce='87ca0501')
    s.sync_linux()
    return s, shell


class ProgramTests(unittest.TestCase):
    def test_upload_success_and_exact_maximum_sequence(self):
        for size in (336, 32768):
            data = elf(size)
            p = plan(data=data)
            s, shell = session()
            result = invoke(s, p, data)
            self.assertEqual(shell.installed, data)
            self.assertEqual(len(shell.commands), p['commands'])
            self.assertEqual(result['commands'], (size+191)//192+9)
            self.assertEqual(shell.executed, [])
            self.assertEqual(s.status.health, 'ok')
            if size == 32768:
                self.assertEqual(len(shell.commands), 180)
                self.assertEqual(result['chunks'], 171)
            self.assertIn('ln -T ', shell.commands[-1])
            self.assertNotIn('mv ', shell.commands[-1])

    def test_long_publish_echo_retains_a_bounded_reply_window(self):
        # Board trace: the long final command echoed, but the old 15 s
        # whole-command bound expired before its status marker arrived.
        s, shell = session()
        original_run = shell.run

        def delayed_publish(line):
            original_run(line)
            if b'chmod 500 ' in line:
                arrival, reply = shell.arrivals[-1]
                shell.arrivals[-1] = (arrival + 8.0, reply)

        shell.run = delayed_publish
        p = plan()
        self.assertEqual(p['command_seconds'], 30)
        result = invoke(s, p)
        self.assertEqual(result['sha256'], p['sha256'])
        self.assertEqual(shell.installed, elf())
        self.assertEqual(s.status.health, 'ok')

    def test_run_quotes_and_verifies_before_invocation(self):
        argv = ['', "a'b", 'a b', '$(touch /tmp/unsafe)', '; echo no', '--flag']
        p = plan('run-program', argv=argv)
        s, shell = session()
        result = invoke(s, p)
        self.assertEqual(shell.executed, [[GUEST, *argv]])
        self.assertEqual(result['body'], 'hello program\n')
        self.assertEqual(len(shell.commands), 1)
        self.assertIn('test "$(sha256sum', shell.commands[0])
        self.assertIn('test ! -L '+GUEST, shell.commands[0])
        self.assertEqual(s.status.health, 'ok')

    def test_publication_shell_semantics_on_local_fixtures_only(self):
        # Exercise real shell/ln no-replace semantics, never execute the ELF.
        # Substitute only the validated destination prefix into disposable workdir.
        for collision in (None, 'file', 'symlink', 'directory'):
            with self.subTest(collision=collision), tempfile.TemporaryDirectory(dir=c.ROOT/'workdir') as directory:
                parent = Path(directory)/'program87'
                target = parent/'hello'
                for cmd, expected in c._program_upload_commands(elf(), plan()['sha256'], GUEST):
                    if 'chmod 500 ' in cmd and collision:
                        if collision == 'file': target.write_bytes(b'keep')
                        elif collision == 'symlink': target.symlink_to(parent/'absent')
                        else: target.mkdir()
                    local = cmd.replace('/tmp/program87', str(parent))
                    result = subprocess.run(['/bin/sh', '-c', local], capture_output=True, timeout=3)
                    if 'chmod 500 ' in cmd and collision:
                        self.assertNotEqual(result.returncode, 0)
                        if collision == 'file': self.assertEqual(target.read_bytes(), b'keep')
                        elif collision == 'symlink': self.assertTrue(target.is_symlink())
                        else: self.assertEqual(list(target.iterdir()), [])
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        if isinstance(expected, int): self.assertEqual(int(result.stdout), expected)
                        else: self.assertEqual(result.stdout, expected)
                if not collision:
                    self.assertEqual(target.read_bytes(), elf())
                    self.assertEqual(target.stat().st_mode & 0o777, 0o500)
                    self.assertFalse((parent/'.program.part').exists())
        # Atomic primitive independently refuses destinations even without the
        # preceding test -e guard (including directories and dangling symlinks).
        with tempfile.TemporaryDirectory(dir=c.ROOT/'workdir') as directory:
            p = Path(directory)
            (p/'source').write_bytes(b'new')
            (p/'file').write_bytes(b'old')
            (p/'link').symlink_to(p/'missing')
            (p/'dir').mkdir()
            for name in ('file', 'link', 'dir'):
                result = subprocess.run(['ln', '-T', str(p/'source'), str(p/name)], capture_output=True, timeout=3)
                self.assertNotEqual(result.returncode, 0)
            self.assertEqual((p/'file').read_bytes(), b'old')
            self.assertTrue((p/'link').is_symlink())
            self.assertEqual(list((p/'dir').iterdir()), [])

    def test_local_rejections_no_io(self):
        for data in (b'', elf(32769), bytes(336)):
            s, shell = session()
            before = len(shell.writes)
            with self.assertRaises(ValueError):
                s.upload_program(data, hashlib.sha256(data).hexdigest(), GUEST, confirmation='no')
            self.assertEqual(before, len(shell.writes))
        for guest in ('/etc/a/b', '/tmp/../file', '/tmp/a/b/c', '/tmp/.hidden/x', '/tmp/a/x;pwd',
                      '/tmp/a/'+25*'x', '/tmp/a/.program.part', '/tmp//file'):
            with self.assertRaises(ValueError):
                c.program_plan('upload-program', elf(), plan()['sha256'], guest)
        for argv, budget in ((['x']*17, 30), (['x'*129], 30), (['\n'], 30), ([], float('nan')),
                             ([], 61), ([], 0.1)):
            with self.assertRaises(ValueError):
                plan('run-program', argv=argv, budget=budget)
        s, shell = session()
        with self.assertRaises(ValueError):
            s.upload_program(elf(), plan()['sha256'], GUEST, confirmation='wrong')
        self.assertEqual(shell.commands, [])

    def test_actual_sequence_costed_before_io(self):
        real = c._program_upload_commands
        with patch.object(c, '_program_upload_commands', side_effect=lambda *a: real(*a)+[(':', b'')]):
            with self.assertRaisesRegex(ValueError, 'count/line'):
                plan(data=elf(32768))
        with patch.object(c, '_program_upload_commands', return_value=[('x'*750, b'')]):
            self.assertLess(plan()['max_line_bytes']*c.CHAR_DELAY, 30)
        with patch.object(c, '_program_upload_commands', return_value=[('x'*1100, b'')]):
            with self.assertRaisesRegex(ValueError, 'count/line'):
                plan()

    def test_changed_confirmation_inputs_and_unknown_close_no_io(self):
        s, shell = session()
        p = plan('run-program')
        for guest, argv, budget in ((GUEST, ['changed'], 30), ('/tmp/other/hello', [], 30), (GUEST, [], 40)):
            count, reads, events = len(shell.writes), shell.reads, s.ev.getvalue()
            with self.assertRaises(ValueError):
                s.run_program(elf(), p['sha256'], guest, argv, budget=budget, confirmation=p['confirmation'])
            self.assertEqual((len(shell.writes), shell.reads, s.ev.getvalue()), (count, reads, events))
        invoke(s, plan())
        controller = ui.Controller(port='FAKE')
        controller.session = s
        with patch.object(shell, 'close', side_effect=OSError('uncertain direct close')):
            with self.assertRaises(c.ConsoleError): controller.disconnect()
        self.assertIs(controller.session, s)
        self.assertEqual(s.status.connection, 'close-unknown')
        count = len(shell.writes)
        with patch.object(controller, 'opener') as opener:
            with self.assertRaises(c.ConsoleError): controller.submit('connect')
            with self.assertRaises(c.ConsoleError): invoke(s, plan('run-program'))
            opener.assert_not_called()
        self.assertEqual(count, len(shell.writes))

    def test_program_extra_elf_constraints_do_not_relax_helper(self):
        for field, value in ((60, 0xfffff080), (60, 0x80), (72, 0x200000)):
            data = bytearray(elf())
            struct.pack_into('<I', data, field, value)
            with self.assertRaises(ValueError):
                plan(data=bytes(data))
        for field, value in ((36, 1), (16, 3)):
            data = bytearray(elf())
            struct.pack_into('<I' if field == 36 else '<H', data, field, value)
            digest = hashlib.sha256(data).hexdigest()
            with self.assertRaises(ValueError): c.validate_helper_elf(bytes(data), digest)
            with self.assertRaises(ValueError): c.validate_program_elf(bytes(data), digest)

    def test_upload_failures_latch_no_later_write(self):
        for failure in ('capability', 'ln-capability', 'existing', 'symlink', 'tmp-symlink',
                        'corrupt', 'truncated', 'interrupted', 'publish-existing',
                        'publish-symlink', 'publish-directory'):
            with self.subTest(failure=failure):
                s, shell = session(failure)
                with self.assertRaises(c.ConsoleError): invoke(s, plan())
                self.assertIsNone(shell.installed)
                count = len(shell.writes)
                with self.assertRaises(c.ConsoleError): invoke(s, plan())
                with self.assertRaises(c.ConsoleError): s.exec('pwd')
                self.assertEqual(len(shell.writes), count)
                self.assertEqual(s.status.health, 'faulted')

    def test_run_identity_nonzero_and_uncertain_prompt(self):
        for failure in ('run-identity', 'run-symlink', 'run-missing', 'run-nonzero', 'prompt'):
            s, shell = session(failure)
            if failure == 'prompt': shell.prompt = b'wrong> '
            with self.assertRaises(c.ConsoleError): invoke(s, plan('run-program'))
            before = len(shell.writes)
            with self.assertRaises(c.ConsoleError): invoke(s, plan('run-program'))
            self.assertEqual(before, len(shell.writes))
            if failure != 'prompt': self.assertEqual(shell.executed, [])

    def test_cancel_partial_late_busy_and_whole_deadline(self):
        for failure in ('cancel', 'partial', 'late', 'whole'):
            for operation in c.PROGRAM_OPS:
                with self.subTest(failure=failure, operation=operation):
                    s, shell = session()
                    original = shell.write
                    if failure == 'partial': shell.write = lambda data: 0
                    elif failure == 'cancel':
                        def write(data):
                            answer = original(data)
                            s.cancel()
                            return answer
                        shell.write = write
                    elif failure == 'late':
                        shell.hook = lambda _: setattr(shell.clock, 'now', shell.clock.now+61)
                    else:
                        original_command = s._command
                        def command(*args):
                            answer = original_command(*args)
                            shell.clock.now += 2701
                            return answer
                        s._command = command
                    with self.assertRaises(c.ConsoleError): invoke(s, plan(operation))
                    count = len(shell.writes)
                    with self.assertRaises(c.ConsoleError): s.exec('pwd')
                    self.assertEqual(len(shell.writes), count)
        s, shell = session()
        def busy(_):
            with self.assertRaises(c.Busy): s.exec('pwd')
        shell.hook = busy
        invoke(s, plan())

    def test_unknown_mode_and_delayed_echo_race_zero_extra_io(self):
        for operation in c.PROGRAM_OPS:
            s, shell = session()
            s.status.mode = 'unknown'
            before = len(shell.writes)
            with self.assertRaises(c.WrongMode): invoke(s, plan(operation))
            self.assertEqual(before, len(shell.writes))
            s, shell = session()
            shell.latency = 100
            entered, release = threading.Event(), threading.Event()
            original = s._operation
            errors = []
            def paused(fn):
                if threading.current_thread() is worker:
                    entered.set()
                    if not release.wait(2): raise AssertionError('barrier')
                return original(fn)
            def run():
                try: invoke(s, plan(operation))
                except Exception as exc: errors.append(exc)
            worker = threading.Thread(target=run)
            with patch.object(s, '_operation', side_effect=paused):
                worker.start()
                try:
                    self.assertTrue(entered.wait(2))
                    s.input(b'x')
                    count, reads = len(shell.writes), shell.reads
                finally:
                    release.set(); worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual((len(shell.writes), shell.reads), (count, reads))
            self.assertIsInstance(errors[0], c.WrongMode)
            self.assertNotIn(b'program-start', s.ev.getvalue())

    def test_cli_plan_validation_and_dispatch(self):
        with tempfile.TemporaryDirectory(dir=c.ROOT/'workdir') as directory:
            source = Path(directory)/'program.elf'
            source.write_bytes(elf())
            for operation in c.PROGRAM_OPS:
                arguments = [str(source), plan()['sha256'], GUEST]
                output = io.StringIO()
                with contextlib.redirect_stdout(output), patch.object(c, 'open_port') as opener:
                    self.assertEqual(c.main(['--plan', operation, *arguments], opener=opener), 0)
                    opener.assert_not_called()
                p = json.loads(output.getvalue())
                shell = ProgramShell(Clock(), prompt=b'# ')
                original = c.Session
                def factory(transport, **kw):
                    return original(transport, clock=shell.clock, sleep=shell.clock.sleep, **kw)
                with patch.object(c, 'Session', side_effect=factory), contextlib.redirect_stdout(io.StringIO()):
                    rc = c.main(['--mode', 'linux', '--port', 'FAKE', '--listen', '0', '--output',
                                 directory+'/'+operation, '--confirm', p['confirmation'], operation, *arguments], opener=lambda _: shell)
                self.assertEqual(rc, 0)
                self.assertEqual(shell.closed, 1)
                self.assertTrue((Path(directory)/operation/'program-plan.json').is_file())
            with contextlib.redirect_stdout(io.StringIO()), patch.object(c, 'open_port') as opener:
                self.assertEqual(c.main(['upload-program', *arguments], opener=opener), 2)
                source.write_bytes(elf(32769))
                self.assertEqual(c.main(['--plan', 'upload-program', *arguments], opener=opener), 2)
                opener.assert_not_called()

    def test_tui_plan_confirmation_and_shared_dispatch(self):
        with tempfile.TemporaryDirectory(dir=c.ROOT/'workdir') as directory:
            source = Path(directory)/'program.elf'
            source.write_bytes(elf())
            controller = ui.Controller()
            for operation in c.PROGRAM_OPS:
                line = f'/{operation} {source} {plan()["sha256"]} {GUEST}'
                controller.command(line)
                p = controller.pending_program[1]
                with patch.object(controller, 'submit') as submit:
                    controller.command('/confirm '+p['confirmation'])
                    submit.assert_called_once()
                    op, pending = submit.call_args.args
                s, shell = session()
                controller.session, controller.session_output = s, Path(directory)
                controller._work(op, pending)
                _, result, error, _ = controller.messages.get_nowait()
                self.assertIsNone(error)
                self.assertEqual(result['op'], operation)
                controller.command(line)
                controller.command('/status')
                with self.assertRaises(ValueError): controller.command('/confirm '+p['confirmation'])
                controller.command(line)
                with self.assertRaises(ValueError): controller.command('/confirm wrong')


if __name__ == '__main__':
    unittest.main()
