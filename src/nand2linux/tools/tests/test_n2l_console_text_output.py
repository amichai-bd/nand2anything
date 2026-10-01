"""Fixed text-output profiles on fake transport only; no UART/native actions."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c, n2l_console_tui as ui
from src.nand2linux.tools.tests.test_n2l_console import Clock, Shell, PROMPT, GRID, WORD_FILE, session

HELPER = '/tmp/n2l87-87ca0201/vga_text_read'
GUARDED = 'test -c /dev/ttyS0 && test -w /dev/ttyS0 && ' + HELPER + ' > /dev/ttyS0'
FRAME = c.TEXT_BEGIN + WORD_FILE + c.TEXT_END


class TextOutputTests(unittest.TestCase):
    def test_default_and_uart_profile_use_same_frame_parser(self):
        for profile, command in (('stdout', HELPER), ('uart-ttyS0', GUARDED)):
            with self.subTest(profile=profile):
                s, sh = session(); s.sync_linux()
                seen = []
                def execute(cmd):
                    seen.append(cmd)
                    return FRAME, b'0'
                sh.execute = execute
                result = s.readtext(HELPER, text_output=profile)
                self.assertEqual(seen, [command])
                self.assertEqual(result['text_output'], profile)
                self.assertEqual(result['grid_hex'], GRID.hex())
                self.assertEqual(s.status.health, 'ok')

    def test_unknown_profile_before_transport_io(self):
        s, sh = session()
        for value in ('ttyS0', '/dev/ttyS0', 'uart-ttyS1', 'uart-ttyS0;reboot', None):
            with self.assertRaises(ValueError):
                s.readtext(HELPER, text_output=value)
            with self.assertRaises(ValueError):
                ui.Controller(text_output=value, opener=lambda _: self.fail('opened'))
        self.assertEqual((sh.writes, sh.reads), ([], 0))
        for main in (c.main, ui.main):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
                main(['--text-output', '/dev/ttyS0', '--plan'])
            self.assertEqual(err.exception.code, 2)

    def test_bad_node_and_helper_nonzero_fail_closed(self):
        for character, writable, helper_status in ((False, True, b'0'), (True, False, b'0'), (True, True, b'1')):
            with self.subTest(character=character, writable=writable, status=helper_status):
                s, sh = session(); s.sync_linux()
                helper_calls = []
                def execute(cmd):
                    self.assertEqual(cmd, GUARDED)
                    # Model the shell's two && prerequisites, not a new reader.
                    if not character or not writable:
                        return b'', b'1'
                    helper_calls.append(cmd)
                    return b'helper error\r\n', helper_status
                sh.execute = execute
                with self.assertRaises(c.ConsoleError):
                    s.readtext(HELPER, text_output='uart-ttyS0')
                self.assertEqual(len(helper_calls), int(character and writable))
                self.assertEqual(s.status.health, 'faulted')
                count = len(sh.writes)
                with self.assertRaises(c.ConsoleError):
                    s.readtext(HELPER, text_output='uart-ttyS0')
                self.assertEqual(len(sh.writes), count)

    def test_payload_overtaking_echo_faults_without_retry(self):
        s, sh = session(); s.sync_linux()
        sh.execute = lambda cmd: (FRAME, b'0')
        original = sh.write
        first = True
        def write(data):
            nonlocal first
            if first:
                first = False
                sh.emit(c.TEXT_BEGIN, delay=0)  # direct payload races ahead of PTY echo
            return original(data)
        sh.write = write
        with self.assertRaisesRegex(c.ConsoleError, 'echo mismatch'):
            s.readtext(HELPER, text_output='uart-ttyS0')
        count = len(sh.writes)
        with self.assertRaises(c.ConsoleError):
            s.exec('pwd')
        self.assertEqual(len(sh.writes), count)

    def test_bad_frames_never_replace_previous_grid(self):
        for body in (c.TEXT_BEGIN + WORD_FILE[:-11] + c.TEXT_END,
                     WORD_FILE + c.TEXT_BEGIN + c.TEXT_END, FRAME[:-1]):
            s, sh = session(); s.sync_linux()
            sh.execute = lambda cmd: (FRAME, b'0')
            model = ui.Model(); model.apply_text(s.readtext(HELPER, text_output='uart-ttyS0'))
            saved = list(model.rows)
            sh.execute = lambda cmd: (body, b'0')
            with self.assertRaises(c.ConsoleError):
                model.apply_text(s.readtext(HELPER, text_output='uart-ttyS0'))
            self.assertEqual(model.rows, saved)
            # Preserve existing contract: a complete successful shell exchange
            # with invalid frame rejects the sample; it does not invent wire uncertainty.
            self.assertEqual(s.status.health, 'ok')

    def test_cli_dispatch(self):
        with tempfile.TemporaryDirectory(dir=c.ROOT/'workdir') as tmp:
            sh = Shell(Clock(), prompt=PROMPT)
            seen = []
            def execute(cmd):
                seen.append(cmd)
                return (b'', b'0') if cmd == ':' else (FRAME, b'0')
            sh.execute = execute
            original = c.Session
            def factory(*args, **kwargs):
                return original(*args, **kwargs, clock=sh.clock, sleep=sh.clock.sleep)
            args = ['--port', 'FAKE', '--output', str(Path(tmp)/'run'), '--prompt', PROMPT.decode(),
                    '--mode', 'linux', '--listen', '0', '--json', '--text-output', 'uart-ttyS0', 'readtext', HELPER]
            out = io.StringIO()
            with patch.object(c, 'Session', side_effect=factory), contextlib.redirect_stdout(out):
                self.assertEqual(c.main(args, opener=lambda _: sh), 0)
            self.assertEqual(seen, [':', GUARDED])
            self.assertEqual(json.loads(out.getvalue())['text_output'], 'uart-ttyS0')
            self.assertEqual(sh.closed, 1)

    def test_tui_dispatch_and_refresh_stop_on_bad_frame(self):
        with tempfile.TemporaryDirectory(dir=c.ROOT/'workdir') as tmp:
            sh = Shell(Clock(), prompt=PROMPT)
            seen = []
            def execute(cmd):
                seen.append(cmd)
                return (b'', b'0') if cmd == ':' else (FRAME, b'0')
            sh.execute = execute
            def factory(*args, **kwargs):
                return c.Session(*args, **kwargs, clock=sh.clock, sleep=sh.clock.sleep)
            ctl = ui.Controller(port='FAKE', output=tmp, prompt=PROMPT.decode(), helper=HELPER,
                                text_output='uart-ttyS0', opener=lambda _: sh, session_factory=factory)
            def finish():
                if ctl.thread:
                    ctl.thread.join(2)
                    self.assertFalse(ctl.thread.is_alive())
                ctl.poll()
            try:
                ctl.command('/connect'); finish()
                ctl.command('/sync'); finish()
                ctl.command('/refresh 2'); finish()
                self.assertEqual(seen, [':', GUARDED, GUARDED])
                self.assertEqual(ctl.model.rows, c.rows_grid(GRID))
                self.assertIn('frame via ttyS0', ctl.model.text_provenance)
                sh.execute = lambda cmd: (b'incomplete', b'0')
                ctl.refresh_at = 0; ctl.poll(); finish()
                self.assertEqual(ctl.refresh_left, 0)
                self.assertEqual(ctl.model.rows, c.rows_grid(GRID))
            finally:
                ctl.disconnect()
        from src.nand2linux.tools import n2l_console_app
        with patch.object(n2l_console_app, 'main', return_value=0) as app_main:
            self.assertEqual(ui.main(['--interactive', '--text-output', 'uart-ttyS0']), 0)
        self.assertEqual(app_main.call_args.args[0], ['--interactive', '--text-output', 'uart-ttyS0'])


if __name__ == '__main__':
    unittest.main()
