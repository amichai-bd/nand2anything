"""Disconnected UI tests; injected builders never compile or access a device."""
import curses
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools.n2l_workbench_ui import Workbench


class UITests(unittest.TestCase):
    def setUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='test103-ui-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'hello.c').write_text('int main(void) { return 0; }\n')
        self.calls = []

        def plan(source, manifest, output):
            self.calls.append(('plan', source, manifest, output))
            return SimpleNamespace(output=output, argv=('fixture-compiler', 'long '*100, str(source)),
                                   source_sha256=host.digest(source.read_bytes()),
                                   sdk=SimpleNamespace(identity='0'*64))

        def build(plan, *, cancel):
            self.calls.append(('build', plan))
            return {'artifact': str(plan.output/'hello')}

        self.ui = Workbench(self.root, self.root/'sdk.json', planner=plan, builder=build)
        self.addCleanup(self.ui.close)

    def finish(self):
        deadline = time.monotonic()+2
        while self.ui.busy and time.monotonic() < deadline:
            self.ui.poll()
            time.sleep(.001)
        self.assertFalse(self.ui.busy)

    def select(self):
        self.ui.action('cycle')
        self.finish()
        self.ui.action('enter')
        self.assertEqual(self.ui.tab, 'Build')

    def test_explicit_plan_then_one_shot_build(self):
        self.assertFalse(self.ui.loaded)
        self.select()
        self.assertEqual(self.calls, [])
        self.ui.action('build')
        self.assertIn('valid plan', self.ui.message)
        self.assertEqual(self.calls, [])
        self.ui.action('plan')
        self.finish()
        self.assertEqual([x[0] for x in self.calls], ['plan'])
        self.assertFalse(self.calls[0][3].exists())
        self.ui.action('build')
        self.finish()
        self.assertIsNotNone(self.ui.result)
        self.assertIsNone(self.ui.plan)
        self.ui.action('build')
        self.assertEqual([x[0] for x in self.calls], ['plan', 'build'])
        self.ui.action('plan')
        self.finish()
        self.assertNotEqual(self.calls[0][3], self.calls[-1][3])

    def test_browser_page_navigation_and_failed_selection(self):
        for i in range(105):
            (self.root/f'a{i:03}.c').touch()
        self.ui.action('cycle')
        self.finish()
        self.assertEqual(len(self.ui.entries), 100)
        self.ui.action('next')
        self.finish()
        self.assertEqual((self.ui.offset, len(self.ui.entries)), (100, 6))
        self.ui.action('previous')
        self.finish()
        self.ui.action('enter')
        self.ui.action('plan')
        self.finish()
        self.ui.action('cycle')
        self.ui.action('cycle')
        (self.root/'a000.c').unlink()
        self.ui.action('enter')
        self.assertIsNone(self.ui.browser.selected)
        self.assertIsNone(self.ui.plan)
        self.assertIn('ERROR', self.ui.message)

    def test_missing_sdk_and_plan_failure_stay_ineligible(self):
        self.select()
        self.ui.manifest = None
        self.ui.action('plan')
        self.assertEqual(self.calls, [])
        self.assertIn('--sdk-manifest', self.ui.message)
        self.ui.manifest = self.root/'absent.json'
        self.ui.planner = host.plan_build
        self.ui.action('plan')
        self.finish()
        self.assertIn('ERROR', self.ui.message)
        self.assertIsNone(self.ui.plan)

    def test_cancel_discards_late_success_without_replaying(self):
        self.select()
        self.ui.action('plan')
        self.finish()
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def build(plan, *, cancel):
            started.set()
            if not release.wait(2):
                raise RuntimeError('test release timeout')
            return {'artifact': 'discard-this-cancelled-success'}

        self.ui.builder = build
        self.ui.action('build')
        self.assertTrue(started.wait(1))
        self.ui.action('plan')  # busy commands are not queued
        self.ui.action('cycle')
        self.assertFalse(self.ui.cancelled.is_set())
        self.ui.action('cancel')
        release.set()
        self.finish()
        self.assertIsNone(self.ui.result)
        self.assertIsNone(self.ui.plan)
        self.assertEqual([x[0] for x in self.calls], ['plan'])

    def test_render_escapes_controls_and_scrolls_full_argv(self):
        self.select()
        self.ui.action('plan')
        self.finish()
        self.ui.message = 'bad\x1b[2J\nmessage'
        seen = []
        for _ in range(150):
            rows = self.ui.lines(12, 40)
            seen.extend(rows)
            self.ui.action('down')
        self.assertTrue(any('\\x1b' in row for row in seen))
        self.assertFalse(any('\x1b' in row for row in seen))
        self.assertTrue(any('hello.c' in row for row in seen))

    def test_failed_build_retains_escaped_diagnostics_and_no_old_artifact(self):
        self.select()
        self.ui.action('plan')
        self.finish()
        self.ui.result = {'artifact': 'old-artifact'}

        def failed(plan, *, cancel):
            # Fixture output remains in this test's owned temporary directory.
            plan.output.mkdir()
            (plan.output/'diagnostics.log').write_bytes(b'bad source\x1b[2J\nerror')
            raise host.WorkbenchError('compiler exited 1')

        self.ui.plan.output = self.root/'failed-job'
        self.ui.builder = failed
        self.ui.action('build')
        self.finish()
        self.assertIsNone(self.ui.result)
        self.assertIsNone(self.ui.plan)
        self.assertIn('compiler exited 1', self.ui.message)
        rendered = '\n'.join(self.ui.lines(100, 120))
        self.assertIn('\\x1b', rendered)
        self.assertNotIn('\x1b', rendered)
        self.assertNotIn('old-artifact', rendered)

    def test_local_key_routing_preserves_terminal_keys(self):
        for key in ('\t', '\x03', '\x11', 'p', curses.KEY_F1):
            self.assertFalse(self.ui.key(key, curses))
        self.assertTrue(self.ui.key('\x1c', curses))
        self.finish()
        for key in ('\t', '\x11', 'x', curses.KEY_F1):
            self.assertTrue(self.ui.key(key, curses))


if __name__ == '__main__':
    unittest.main()
