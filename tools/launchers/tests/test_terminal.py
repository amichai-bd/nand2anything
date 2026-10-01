"""Real PTY no-flag entry/cancellation, without ports or downstream actions."""
import fcntl
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import termios
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]


def _has_venv():
    """The app re-executes itself into workdir/dashboard/venv of the checkout or its common git dir."""
    roots = [ROOT]
    try:
        common = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                         text=True, timeout=5).strip()
        roots.append(Path(common).parent)
    except (OSError, subprocess.SubprocessError):
        pass
    return any((root / 'workdir/dashboard/venv/bin/python').is_file() for root in roots)


HAS_VENV = _has_venv()


class Terminal(unittest.TestCase):
    def run_terminal(self, name, dialogue, timeout=8):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 130, 0, 0))
        process = subprocess.Popen([str(ROOT / 'bin' / name)], stdin=slave, stdout=slave,
                                   stderr=slave, cwd=ROOT / 'workdir',
                                   env=dict(os.environ, TERM='xterm-256color'), start_new_session=True)
        os.close(slave)
        data = bytearray()
        deadline = time.monotonic() + timeout
        cursor = 0
        try:
            for expected, reply in dialogue:
                while expected not in data[cursor:]:
                    self.assertLess(time.monotonic(), deadline, bytes(data[-1000:]))
                    self.assertIsNone(process.poll(), bytes(data[-1000:]))
                    if select.select([master], [], [], .1)[0]:
                        data.extend(os.read(master, 65536))
                cursor = len(data)
                os.write(master, reply)
            while process.poll() is None:
                self.assertLess(time.monotonic(), deadline, bytes(data[-1000:]))
                if select.select([master], [], [], .1)[0]:
                    try:
                        data.extend(os.read(master, 65536))
                    except OSError:
                        break
            code = process.wait(timeout=2)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=2)
            os.close(master)
            base = ROOT / 'workdir/launchers/readback'
            base.mkdir(parents=True, exist_ok=True)
            out = Path(tempfile.mkdtemp(prefix=name + '-', dir=base))
            (out / 'terminal.ansi').write_bytes(data)
        return code, bytes(data)

    def test_catalog_escape_no_dispatch(self):
        code, text = self.run_terminal('tools', [(b'Repository tools', b'\x1b')])
        self.assertEqual(code, 130, text)
        self.assertNotIn(b'Traceback', text)

    @unittest.skipUnless(HAS_VENV, 'Textual lives in workdir/dashboard/venv (checkout or common git dir)')
    def test_no_flags_tui_opens_disconnected(self):
        # n2l_tui is an alias of the Textual app; the guided setup is the same.
        # bin/n2l_tui starts the Textual app, whose first screen is the prefilled setup form;
        # Esc (Quit) on that screen ends the app cleanly without connecting or saving anything.
        code, text = self.run_terminal('n2l_tui', [
            (b'CONNECT TO THE BOARD', b'\x1b'),
        ], timeout=20)
        self.assertEqual(code, 0, text[-1000:])
        self.assertIn(b'connect', text.lower())
        self.assertNotIn(b'Traceback', text)


if __name__ == '__main__':
    unittest.main()
