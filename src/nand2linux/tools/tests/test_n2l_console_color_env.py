"""Color policy at the console launcher boundary; no device or Textual needed."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest
from unittest import mock

from src.nand2linux.tools import n2l_console_app as app


class Tty:
    def isatty(self):
        return True


class ColorEnvironmentTest(unittest.TestCase):
    def interactive(self, *, fail=False):
        observed = []

        def make_app(*_args, **_kwargs):
            observed.append(('construct', os.environ.get('NO_COLOR')))
            return mock.Mock(run=lambda: run())

        def run():
            observed.append(('run', os.environ.get('NO_COLOR')))
            if fail:
                raise RuntimeError('synthetic UI failure')

        with (mock.patch.object(app, 'dependency_fallback'),
              mock.patch.object(app, 'make', return_value=(object(), object())),
              mock.patch.object(app, 'build_app', side_effect=make_app),
              mock.patch.object(app, 'shutdown', return_value=None) as shutdown,
              mock.patch.object(sys, 'stdin', Tty()),
              mock.patch.object(sys, 'stdout', Tty())):
            if fail:
                with self.assertRaisesRegex(RuntimeError, 'synthetic UI failure'):
                    app.main(['--interactive', '--port', 'COM7'])
            else:
                self.assertEqual(app.main(['--interactive', '--port', 'COM7']), 0)
            shutdown.assert_called_once()
        self.assertEqual(observed, [('construct', None), ('run', None)])

    def test_interactive_clears_inherited_no_color_then_restores(self):
        with mock.patch.dict(os.environ, {'NO_COLOR': '1'}):
            self.interactive()
            self.assertEqual(os.environ['NO_COLOR'], '1')

    def test_interactive_restores_after_failure(self):
        with mock.patch.dict(os.environ, {'NO_COLOR': '1'}):
            self.interactive(fail=True)
            self.assertEqual(os.environ['NO_COLOR'], '1')

    def test_interactive_preserves_absence(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('NO_COLOR', None)
            self.interactive()
            self.assertNotIn('NO_COLOR', os.environ)

    def test_plan_keeps_cli_environment_and_plain_json(self):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {'NO_COLOR': '1'}), contextlib.redirect_stdout(output):
            self.assertEqual(app.main(['--plan']), 0)
            self.assertEqual(os.environ['NO_COLOR'], '1')
        self.assertEqual(json.loads(output.getvalue())['mode'], 'PLAN_ONLY_NO_DEVICE')

    @unittest.skipUnless(importlib.util.find_spec('textual'), 'Textual is not installed')
    def test_actual_textual_app_is_not_monochrome(self):
        from src.nand2linux.tools.n2l_console_tui import Controller
        from src.nand2linux.tools.n2l_workbench_ui import Workbench
        from src.nand2linux.tools.n2l_console_setup import dropbox

        constructed = []
        real_build = app.build_app

        def make_app(*args, **kwargs):
            ui = real_build(*args, **kwargs)
            constructed.append(ui.no_color)
            ui.run = lambda: None
            return ui

        with (mock.patch.dict(os.environ, {'NO_COLOR': '1'}),
              mock.patch.object(app, 'dependency_fallback'),
              mock.patch.object(app, 'make', return_value=(Controller(), Workbench(dropbox()))),
              mock.patch.object(app, 'build_app', side_effect=make_app),
              mock.patch.object(app, 'shutdown', return_value=None),
              mock.patch.object(sys, 'stdin', Tty()),
              mock.patch.object(sys, 'stdout', Tty())):
            self.assertEqual(app.main(['--interactive', '--port', 'COM7']), 0)
            self.assertEqual(os.environ['NO_COLOR'], '1')
        self.assertEqual(constructed, [False])


if __name__ == '__main__':
    unittest.main()
