"""Validate guided argv with each real parser, aborting BEFORE its tool action."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog
import guided
import launch
import menu
from test_launchers import FakeUI, ROOT


# This child intercepts parsing, validates using the real parser, and raises a
# BaseException sentinel before any main function can continue into an action.
# No compiler, SDK verification, network or physical operation is invoked.
PARSER_ONLY = '''
import argparse, json, pathlib, runpy, sys
class Parsed(BaseException): pass
original = argparse.ArgumentParser.parse_args
def stop(self, *args, **kwargs):
    result = original(self, *args, **kwargs)
    raise Parsed()
argparse.ArgumentParser.parse_args = stop
script, argv = sys.argv[1], json.loads(sys.argv[2])
sys.path.insert(0, str(pathlib.Path(script).parent))
sys.argv = [script, *argv]
try:
    runpy.run_path(script, run_name='__main__')
except Parsed:
    print('VALIDATED_BEFORE_ACTION')
else:
    raise SystemExit('No argument parser intercepted')
'''


class Recipes(unittest.TestCase):
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)

    def test_every_public_recipe_against_actual_parser(self):
        cases = {
            'dashbord': [()],
            'n2d_control': [()],
            'build': [('list',), ('plan', 'build_fixture', 'test'), ('test', 'build_fixture', 'Execute this exact command'), ('compile', 'build_fixture', 'Execute this exact command')],
            'rtl_style': [('inventory',), ('check', ['common', 'nand2linux'])],
            'rtl_diagram': [('list',), ('plan',), ('check',), ('build', 'nand2tetris', ['hack-smoke'], 'Execute this exact command'), ('publish', 'nand2tetris', 'Execute this exact command')],
            'n2l_console': [('Offline capabilities plan',), ('Decode saved word file',)],
            'n2l_doctor': [('diagnose',), ('recover', 'Execute this exact command'), ('agent', 'Execute this exact command')],
            'n2l_workbench': [('browse',), ('plan',), ('build', 'Execute this exact command')],
            'n2l_linux': [('plan',), ('prepare-inputs', 'Execute this exact command'), ('import-cache', 'opensbi', 'Execute this exact command'), ('build', 'buildroot', 'Offline build (prepared inputs required)', 'Execute this exact command')],
            'n2l_vendor': [('verify',), ('stage', 'Execute this exact command')],
            'n2l_boot': [()],
            'n2l_quartus': [('plan',), ('stage', 'Execute this exact command'), ('verify',)],
            'n2d_uart': [(op,) for op in ('ping', 'caps', 'peek', 'load', 'reset-pc', 'poke', 'input', 'halt', 'resume')],
            'n2d_play': [()],
            'n2d_capture': [()],
            'n2d_frame_decode': [('plan', 'Finish frames'), ('decode', 'Finish frames', 'Execute this exact command')],
            'n2d_image': [('plan',), ('build', 'Execute this exact command')],
            'n2d_doom': [('prepare', 'Execute this exact command'), ('build', 'Execute this exact command')],
            'n2d_quartus': [('plan',), ('compile', 'Execute this exact command')],
            'n2m_cpu_sw': [('plan', 'Finish sources'), ('assemble', 'Finish sources', 'Execute this exact command')],
        }
        # The console has no recipe (its own Textual form); its dispatch is covered below.
        self.assertEqual(set(cases), set(catalog.TOOLS) - {'n2l_app'})
        for name, choices_list in cases.items():
            for choices in choices_list:
                with self.subTest(name=name, choices=choices):
                    with patch('launch.input_path', return_value=str(ROOT / 'workdir/guided-parser-only')):
                        argv = guided.prepare(name, FakeUI(choices, ['1'] * 10), ROOT)
                    child = subprocess.run([sys.executable, '-B', '-c', PARSER_ONLY,
                                            str(ROOT / catalog.TOOLS[name][0]), json.dumps(argv)],
                                           cwd=ROOT, capture_output=True, text=True, timeout=5)
                    self.assertEqual(child.returncode, 0, child.stderr)
                    self.assertIn('VALIDATED_BEFORE_ACTION', child.stdout)

    def test_guided_doom_build_runs_past_n2d_doom_argument_checks(self):
        """Parse-only validation stops before n2d_doom's post-parse variant
        rules; run its real main with the build actions mocked instead."""
        sys.path.insert(0, str(ROOT))
        from src.nand2doom.tools import n2d_doom
        for op in ('prepare', 'build'):
            with self.subTest(op=op):
                with patch('launch.input_path', return_value=str(ROOT / 'workdir/guided-doom')):
                    argv = guided.prepare('n2d_doom', FakeUI((op, 'Execute this exact command'),
                                                             ['1'] * 10), ROOT)
                with patch.object(n2d_doom, 'build', return_value={}) as build, \
                     patch.object(n2d_doom, 'prepare', return_value={}) as prepare, \
                     patch('builtins.print'):
                    self.assertEqual(n2d_doom.main(argv), 0)
                if op == 'build':
                    build.assert_called_once()
                    self.assertEqual(build.call_args.args[3], 'production')
                else:
                    prepare.assert_called_once()

    def test_console_setup_dispatch_and_actual_parsers(self):
        """The console has no launcher recipe: with or without the catalog menu it starts --interactive and
        shows its own setup form; the argv is validated against the real parser."""
        for name in ('n2l_tui', 'n2l_app'):
            for via_catalog in (False, True):
                if via_catalog and name == 'n2l_tui':
                    continue                            # the tools menu lists n2l_app only
                with self.subTest(name=name, via_catalog=via_catalog):
                    choices = [f'{name}: {catalog.TOOLS[name][1]}'] if via_catalog else []
                    ui = FakeUI(choices)
                    with patch('launch.sys.stdin.isatty', return_value=True), \
                         patch('launch.sys.stdout.isatty', return_value=True), \
                         patch('launch.read_settings', return_value={}), \
                         patch('menu.Menu', return_value=ui), \
                         patch('curses.wrapper', side_effect=lambda setup: setup(None)), \
                         patch('launch.dispatch') as dispatch, \
                         patch('launch.save_settings') as save:
                        self.assertEqual(launch.main('tools' if via_catalog else name, []), 0)
                    dispatch.assert_called_once()
                    selected, argv = dispatch.call_args.args
                    self.assertEqual((selected, argv), ('n2l_app', ['--interactive']))
                    save.assert_not_called()
                    child = subprocess.run([sys.executable, '-B', '-c', PARSER_ONLY,
                                            str(ROOT / catalog.TOOLS['n2l_app'][0]), json.dumps(argv)],
                                           cwd=ROOT, capture_output=True, text=True, timeout=5)
                    self.assertEqual(child.returncode, 0, child.stderr)
                    self.assertIn('VALIDATED_BEFORE_ACTION', child.stdout)

    def test_console_setup_cancel_never_dispatches(self):
        class CancelUI(FakeUI):
            def choose(self, title, options, multiple=False, help=None, default=0):
                raise menu.Cancelled()

        with patch('launch.sys.stdin.isatty', return_value=True), \
             patch('launch.sys.stdout.isatty', return_value=True), \
             patch('launch.read_settings', return_value={}), \
             patch('menu.Menu', return_value=CancelUI()), \
             patch('curses.wrapper', side_effect=lambda setup: setup(None)), \
             patch('launch.dispatch') as dispatch, \
             patch('launch.save_settings') as save:
            self.assertEqual(launch.main('tools', []), 130)     # Escape in the catalog menu
        dispatch.assert_not_called()
        save.assert_not_called()

    def test_plan_safety_and_relative_frame_output(self):
        with patch('launch.input_path', return_value=str(ROOT / 'workdir/fresh')):
            for name in ('n2d_capture', 'n2d_uart'):
                argv = guided.prepare(name, FakeUI(), ROOT)
                self.assertIn('--plan', argv)
                self.assertNotIn('--execute', argv)
                self.assertNotIn('--port', argv)
            argv = guided.prepare('n2d_play', FakeUI(texts=['/dev/ttyUSB0']), ROOT)
            self.assertEqual(argv, ['--plan', '--port', '/dev/ttyUSB0'])
            argv = guided.prepare('n2d_frame_decode', FakeUI(texts=['100']), ROOT)
            self.assertEqual(argv[argv.index('--output') + 1], 'workdir/fresh')

    def test_canonical_linux_recipes_run_read_only_against_the_real_tools(self):
        """Beyond parse-only: the guided plan commands succeed on the canonical CLIs and never
        carry a retired selector; the tools' own explicit refusal is exercised, not assumed."""
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as tmp:
            fresh = str(Path(tmp) / 'fresh')
            with patch('launch.input_path', return_value=fresh):
                linux = guided.prepare('n2l_linux', FakeUI(['plan']), ROOT)
                boot = guided.prepare('n2l_boot', FakeUI(), ROOT)
                vendor = guided.prepare('n2l_vendor', FakeUI(['stage', 'Execute this exact command']), ROOT)
                quartus = guided.prepare('n2l_quartus', FakeUI(['verify'], ['0' * 64]), ROOT)
            for argv in (linux, boot, vendor, quartus):
                self.assertNotIn('--profile', argv)
                self.assertNotIn('assemble', argv)
                self.assertNotIn('--check-warnings', argv)
                self.assertNotIn('--build', argv)
            def run(name, argv):
                return subprocess.run([sys.executable, '-B', str(ROOT / catalog.TOOLS[name][0]), *argv],
                                      cwd=ROOT, capture_output=True, text=True, timeout=30)
            plan = run('n2l_linux', linux)
            self.assertEqual(plan.returncode, 0, plan.stderr)
            self.assertIn('external_inputs_sha256', json.loads(plan.stdout))
            self.assertFalse(Path(fresh).exists(), 'plan must not create output')
            rom = run('n2l_boot', boot)
            self.assertEqual(rom.returncode, 0, rom.stderr)
            self.assertEqual(json.loads(rom.stdout)['status'], 'PLAN_ONLY')
            self.assertFalse(Path(fresh).exists(), 'boot plan must not create output')
            for name, argv in (('n2l_linux', linux), ('n2l_vendor', vendor)):
                refused = run(name, [*argv, '--profile', 'cached'])
                self.assertEqual(refused.returncode, 1, name)
                self.assertIn('not supported', refused.stderr, name)
            self.assertEqual(quartus[0], '--verify')
            self.assertEqual(quartus[quartus.index('--expected-manifest-sha256') + 1], '0' * 64)


if __name__ == '__main__':
    unittest.main()
