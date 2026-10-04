import curses
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/launchers'))
import catalog
import guided
import launch
import menu


class FakeUI:
    """Scripted answers; an exhausted script keeps pressing Enter (the shown default)."""
    def __init__(self, choices=(), texts=()):
        self.choices, self.texts = iter(choices), iter(texts)
        self.seen = []  # (title, options, help, default) of every choice screen

    def choose(self, title, options, multiple=False, help=None, default=0):
        self.seen.append((title, list(options), list(help or []), default))
        value = next(self.choices, options[:1] if multiple else options[default])
        assert all(v in options for v in value) if multiple else value in options, (value, options)
        return value

    def text(self, title, default='', optional=False, help=None):
        return next(self.texts, default)

    def review(self, command):
        self.reviewed = command

    def begin(self, total=None):
        self.total, self.notes, self.steps = total, [], 0

    def next_step(self):
        self.steps += 1

    def retarget(self, total):
        self.total = total

    def note(self, label, value):
        self.notes = [(k, v) for k, v in self.notes if k != label] + [(label, value)]


class FakeScreen:
    def __init__(self, keys):
        self.keys = iter(keys)
        self.lines = []          # every drawn text, in order (all frames)
        self.frames = []         # (row, text, attr) of the last frame

    def keypad(self, value): pass
    def erase(self): self.frames = []
    def refresh(self): pass
    def getmaxyx(self): return 24, 100
    def addnstr(self, row, column, text, maximum, attr=0):
        self.lines.append(text[:maximum]); self.frames.append((row, text[:maximum], attr))
    def get_wch(self): return next(self.keys)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix='launcher-test-', dir=ROOT / 'workdir')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'workdir').mkdir()

    def test_navigation_and_real_escape_character(self):
        self.assertEqual(menu.selection_key(curses.KEY_DOWN, 0, 3, set()), (1, set(), False))
        self.assertEqual(menu.selection_key(curses.KEY_UP, 0, 3, set()), (2, set(), False))
        self.assertEqual(menu.selection_key(' ', 1, 3, set(), True), (1, {1}, False))
        self.assertEqual(menu.selection_key(' ', 1, 3, {1}, True), (1, set(), False))
        self.assertEqual(menu.selection_key('\n', 1, 3, set()), (1, set(), True))
        for key in (27, '\x1b'):
            with self.assertRaises(menu.Cancelled): menu.selection_key(key, 0, 1, set())

    @patch('menu.curses.curs_set')
    def test_actual_menu_loop_and_text_cancel(self, _):
        screen = FakeScreen([curses.KEY_DOWN, ' ', curses.KEY_DOWN, ' ', '\n'])
        self.assertEqual(menu.Menu(screen).choose('Projects', ['a', 'b', 'c'], True), ['b', 'c'])
        screen = FakeScreen(['x', '\x15', 'a', 'b', '\x7f', '\n'])
        self.assertEqual(menu.Menu(screen).text('Path'), 'a')
        with self.assertRaises(menu.Cancelled): menu.Menu(FakeScreen(['\x1b'])).text('Path')

    @patch('menu.curses.curs_set')
    def test_explanations_wrap_instead_of_clipping(self, _):
        class Narrow(FakeScreen):
            def getmaxyx(self): return 24, 80
        screen = Narrow(['\n'])
        long = 'The DE10-Lite path on WSL: a Windows python.exe with pyserial owns COMn through a private adapter. Nothing is opened or probed now.'
        self.assertEqual(menu.Menu(screen).choose('T', ['a', 'b'], help=[long, 'short'], default=1), 'b')
        rows = [line for line in screen.lines if line.startswith('      ')]
        self.assertGreaterEqual(len(rows), 3)                                   # the long explanation wrapped
        self.assertTrue(all(len(line) <= 79 for line in screen.lines))
        self.assertIn('Nothing is opened or probed now.', ' '.join(r.strip() for r in rows))   # tail survives
        screen = Narrow(['\n'])
        self.assertEqual(menu.Menu(screen).text('P', 'x', help=[long]), 'x')
        self.assertIn('probed now.', ' '.join(screen.lines))

    @patch('menu.curses.curs_set')
    def test_wizard_frame_shows_step_choices_cursor_and_required_feedback(self, _):
        screen = FakeScreen(['\n'])
        ui = menu.Menu(screen)
        ui.begin(3); ui.next_step(); ui.note('Transport', 'Start disconnected')
        self.assertEqual(ui.choose('Which?', ['a', 'b'], help=['about a', 'about b'], default=1), 'b')
        texts = [t for _, t, _ in screen.frames]
        self.assertTrue(texts[0].startswith('Step 1 of 3 — Which?'))
        self.assertIn('Your choices so far:', texts); self.assertIn('   Transport: Start disconnected', texts)
        cursor = [(t, a) for _, t, a in screen.frames if '▶' in t]
        self.assertEqual(len(cursor), 1); self.assertIn('b', cursor[0][0])
        self.assertEqual(cursor[0][1], curses.A_REVERSE | curses.A_BOLD)      # highlighted, not just a marker
        self.assertEqual([a for _, t, a in screen.frames if t.startswith('Step')], [curses.A_BOLD])
        self.assertTrue(any('Enter selects' in t for t in texts))            # footer keys
        # Required field: empty Enter shows the reason and stays; typing clears it; Enter then accepts.
        screen = FakeScreen(['\n', 'x', '\n'])
        ui = menu.Menu(screen); ui.begin(3); ui.next_step(); ui.next_step()   # question 2 of the wizard
        self.assertEqual(ui.text('Path'), 'x')
        joined = '\n'.join(screen.lines)
        self.assertIn('(required)', joined); self.assertIn('✗ a value is required', joined)
        last = [t for _, t, _ in screen.frames]
        self.assertFalse(any('✗' in t for t in last))                          # error cleared once typed
        self.assertTrue(any(t.startswith('Step 2 of 3 — Path') for t in last))
        screen = FakeScreen(['\n'])
        self.assertEqual(menu.Menu(screen).text('Opt', optional=True), '')
        self.assertIn('optional — Enter with an empty field skips it', '\n'.join(screen.lines))

    def test_settings_roundtrip_and_stale_paths(self):
        launch.save_settings({'host_directory': str(self.root)}, self.root)
        self.assertEqual(launch.read_settings(self.root)['host_directory'], str(self.root))
        self.assertEqual((self.root / launch.SETTINGS).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError): launch.checked_path('absent', 'directory', self.root)
        with self.assertRaises(ValueError): launch.checked_path('/tmp/outside', 'output', self.root)
        (self.root / launch.SETTINGS).write_text('{broken')
        with self.assertRaises(ValueError): launch.read_settings(self.root)

    def test_settings_schema_accepts_the_console_keys_including_doctor_harness(self):
        data = {'console_input': 'persistent-v1', 'doctor_harness': 'claude', 'boot_dir': '', 'board': 'de2_115'}
        launch.save_settings(data, self.root)
        self.assertEqual(launch.read_settings(self.root), data)
        launch.save_settings({'doctor_harness': 'codex', 'doctor': 'unknown key'}, self.root)
        with self.assertRaises(ValueError): launch.read_settings(self.root)

    def test_settings_symlink_and_schema_fail_closed(self):
        other = self.root / 'other'
        other.mkdir()
        (self.root / 'workdir/launchers').symlink_to(other, target_is_directory=True)
        for action in (lambda: launch.read_settings(self.root), lambda: launch.save_settings({}, self.root)):
            with self.assertRaises(ValueError): action()

    def test_console_no_argument_dispatches_interactive_without_curses_setup(self):
        with patch('launch.sys.stdin.isatty', return_value=True), patch('launch.sys.stdout.isatty', return_value=True), \
             patch('launch.dispatch') as dispatch:
            for name in ('n2l_app', 'n2l_tui'):
                self.assertEqual(launch.main(name, []), 0)
                dispatch.assert_called_with('n2l_app', ['--interactive'])   # the app shows its own setup form
        self.assertFalse((self.root / launch.SETTINGS).exists())

    def test_confirmation_cancel_cannot_dispatch(self):
        with patch('launch.input_path', return_value=str(self.root / 'workdir/out')):
            with self.assertRaises(menu.Cancelled):
                guided.prepare('n2d_image', FakeUI(['build', 'Cancel']), self.root)

    def test_inventory_sources_and_executable_entrypoints(self):
        for name, (script, _) in catalog.TOOLS.items():
            self.assertTrue((ROOT / script).is_file(), name)
            self.assertTrue(os.access(ROOT / 'bin' / name, os.X_OK), name)
        self.assertTrue(os.access(ROOT / 'bin/dashboard', os.X_OK))

    def test_explicit_arguments_and_cwd_unchanged(self):
        args = ['--host-directory', 'a directory', '--plan']
        before = Path.cwd()
        with patch('launch.os.execv') as execute:
            launch.dispatch('n2l_tui', args)
        self.assertEqual(execute.call_args.args[1][-3:], args)
        self.assertEqual(Path.cwd(), before)

    def test_non_tty_refuses_without_dispatch(self):
        with patch('launch.sys.stdin.isatty', return_value=False), patch('launch.dispatch') as execute:
            self.assertEqual(launch.main('n2l_tui', []), 2)
        execute.assert_not_called()

    def test_foreign_cwd_and_space_checkout(self):
        copied = self.root / 'linked checkout with spaces'
        shutil.copytree(ROOT / 'bin', copied / 'bin')
        shutil.copytree(ROOT / 'tools/launchers', copied / 'tools/launchers', ignore=shutil.ignore_patterns('__pycache__'))
        result = subprocess.run([str(copied / 'bin/tools'), '--list'], cwd=self.root,
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('n2l_tui', result.stdout)
        result = subprocess.run([str(copied / 'bin/n2l_tui'), '--plan'], cwd=self.root,
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn('implementation unavailable', result.stderr)
        script = copied / catalog.TOOLS['n2l_app'][0]   # n2l_tui is an alias of n2l_app
        script.parent.mkdir(parents=True)
        script.write_text('import json, os, sys\nprint(json.dumps([__file__, os.getcwd(), sys.argv[1:]]))\n')
        args = ['--host-directory', 'another path with spaces', '--plan']
        result = subprocess.run([str(copied / 'bin/n2l_tui'), *args], cwd=self.root,
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual_script, actual_cwd, actual_args = json.loads(result.stdout)
        self.assertEqual(actual_script, str(script))
        self.assertEqual(actual_cwd, str(self.root))
        self.assertEqual(actual_args, args)

    def test_curses_failure_and_catalog_alias(self):
        with patch('launch.sys.stdin.isatty', return_value=True), patch('launch.sys.stdout.isatty', return_value=True), \
             patch('curses.wrapper', side_effect=curses.error), patch('launch.dispatch') as dispatch:
            self.assertEqual(launch.main('tools', []), 2)          # the catalog menu still needs curses
            dispatch.assert_not_called()
        with patch('launch.dispatch') as dispatch:
            self.assertEqual(launch.main('tools', ['dashboard', '--help']), 0)
        dispatch.assert_called_once_with('dashbord', ['--help'])

    def test_actual_script_help_foreign_cwd(self):
        for name in ('n2l_tui', 'dashbord', 'dashboard', 'build'):
            result = subprocess.run([str(ROOT / 'bin' / name), '--help'], cwd=self.root,
                                    text=True, capture_output=True, timeout=5)
            self.assertEqual(result.returncode, 0, (name, result.stderr))
            self.assertIn('usage:', result.stdout)


if __name__ == '__main__':
    unittest.main()
