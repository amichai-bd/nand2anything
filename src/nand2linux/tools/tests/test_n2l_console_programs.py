"""Catalog/source boundaries and combined Build; no device or compiler required."""
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

from src.nand2linux.tools import n2l_console_programs as programs
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools.n2l_workbench_ui import Workbench


class ProgramTests(unittest.TestCase):
    def setUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='catalog-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'custom.c'
        self.source.write_text('int main(void){return 0;}\n')
        self.calls = []
        def plan(source, manifest, output):
            data = host.source_bytes(source)
            self.calls.append(('plan', data))
            return host.BuildPlan(source, host.digest(data), SimpleNamespace(identity='fixture-sdk'),
                                  output, ('fixture-compiler', str(source)), data)
        def build(plan, *, cancel):
            self.calls.append(('build', plan.snapshot))
            return {'artifact': str(plan.output / 'hello'), 'sha256': 'a' * 64, 'bytes': 24, 'status': 'validated'}
        self.wb = Workbench(self.root, self.root / 'sdk.json', planner=plan, builder=build)
        self.addCleanup(self.wb.close)

    def finish(self):
        deadline = time.monotonic() + 3
        while self.wb.busy and time.monotonic() < deadline:
            self.wb.poll()
            time.sleep(.001)
        self.assertFalse(self.wb.busy)

    def test_catalog_metadata_and_real_nested_checkout_source(self):
        entries = programs.catalog()
        self.assertEqual([p['name'] for p in entries], ['Aquarium', 'Donut', 'Matrix', 'Snake', 'Tetris', 'CPU benchmark'])
        for entry in entries:
            self.assertIn(b'main(', host.source_bytes(entry['path']))
        donut = entries[1]
        self.assertEqual(donut['arguments'], '30 1000')
        # Owner decision (local-N2L-SNAKE-ARGS-01): Snake applies keys on its next tick, so 0.2 s ticks;
        # 1500 frames keep the five-minute game (the frame count is a hard limit).
        snake, tetris = entries[3], entries[4]
        self.assertEqual(snake['arguments'], '1500 200 1')
        self.assertIn('every 0.2 s', snake['description'])
        self.assertNotIn('slow', snake['description'])
        self.assertIn('0.2 s ticks.', snake['controls'])
        self.assertNotIn('One second', snake['controls'])
        self.assertEqual(tetris['arguments'], '300 1000 1')
        self.assertIn('One second ticks.', tetris['controls'])
        self.assertIn(b'main(', host.source_bytes(donut['path']))
        browser = programs.SourceBrowser(Path(donut['path']).parent)
        browser.page(0)
        self.assertIn('donut.c', [e.name for e in browser.entries])

    def test_deep_custom_browser_no_follow_paging_and_files_independence(self):
        directory = self.root.joinpath(*('deep' for _ in range(12)))
        directory.mkdir(parents=True)
        for i in range(102):
            (directory / f'{i:03}.c').write_text('int main(void){return 0;}')
        browser = self.wb.source_browser
        browser.navigate(directory)
        self.assertEqual((len(browser.entries), browser.total), (100, 102))
        browser.page(100)
        self.assertEqual(len(browser.entries), 2)
        self.wb.select_source(directory / '101.c')
        self.assertEqual(self.wb.browser.directory, self.root)
        self.assertEqual(self.wb.selected_source, directory / '101.c')
        link = self.root / 'link'
        link.symlink_to(directory, target_is_directory=True)
        for path in (link, directory / '101.c'):
            with self.assertRaises((OSError, ValueError)):
                browser.navigate(path)
        self.assertEqual(browser.directory, directory)
        with self.assertRaises((OSError, ValueError)):
            host.source_bytes(link / '101.c')
        (self.root / 'link.c').symlink_to(self.source)
        os.mkfifo(self.root / 'fifo.c')
        previous = self.wb.selected_source, self.wb.source_revision
        for path in (self.root / 'link.c', self.root / 'fifo.c'):
            with self.assertRaises((OSError, ValueError)):
                self.wb.select_source(path)
            self.assertEqual((self.wb.selected_source, self.wb.source_revision), previous)
            self.assertIsNone(self.wb.result)
        huge = self.root / 'huge.c'
        with huge.open('wb') as stream:
            stream.truncate(host.SOURCE_LIMIT + 1)
        with self.assertRaisesRegex(ValueError, 'size limit'):
            host.source_bytes(huge)

    def test_combined_build_replans_same_path_and_invalidates_prior_result(self):
        self.wb.select_source(self.source)
        self.wb.prepare_selected()
        self.finish()
        first_output = self.wb.job_output
        self.assertEqual([c[0] for c in self.calls], ['plan', 'build'])
        self.source.write_text('int main(void){return 2;}')
        self.wb.prepare_selected()
        self.assertIsNone(self.wb.result)
        self.finish()
        self.assertEqual(self.calls[-1][1], self.source.read_bytes())
        self.assertNotEqual(first_output, self.wb.job_output)
        self.assertEqual(self.wb.result['source_sha256'], host.digest(self.source.read_bytes()))
        self.wb.select_source(self.source)
        self.assertIsNone(self.wb.result)
        self.assertIsNone(self.wb.plan)

    def test_combined_plan_inspection_is_detached_and_legacy_plan_consumes_once(self):
        self.wb.select_source(self.source)
        self.wb.prepare_selected()
        self.finish()
        summary = self.wb.last_build_plan
        self.assertIsNone(self.wb.plan)
        self.assertEqual(summary['source'], str(self.source))
        self.assertEqual(summary['source_sha256'], host.digest(self.source.read_bytes()))
        self.assertEqual(summary['output'], str(self.wb.job_output))
        summary['argv'].append('changed by inspector')
        self.assertNotIn('changed by inspector', self.wb.last_build_plan['argv'])
        self.wb.prepare_selected(compile=False)
        self.finish()
        self.assertIsNotNone(self.wb.plan)
        self.wb.tab = 'Build'
        self.wb.action('build')
        self.finish()
        self.assertIsNone(self.wb.plan)
        self.assertIsNotNone(self.wb.last_build_plan)
        count = len(self.calls)
        self.wb.action('build')
        self.assertEqual(len(self.calls), count)
        self.wb.select_source(self.source)
        self.assertIsNone(self.wb.last_build_plan)

    def test_plan_failure_and_cancellation_have_no_stale_success(self):
        self.wb.select_source(self.source)
        self.wb.result = {'artifact': 'old'}
        def broken(*args):
            raise ValueError('SDK invalid fixture')
        self.wb.planner = broken
        self.wb.prepare_selected()
        self.finish()
        self.assertIsNone(self.wb.result)
        self.assertIn('SDK invalid', self.wb.build_message)
        waiting = threading.Event()
        def delayed(*args):
            waiting.set()
            self.wb.cancelled.wait(2)
            return SimpleNamespace(source_sha256='0' * 64)
        self.wb.planner = delayed
        self.wb.prepare_selected()
        self.assertTrue(waiting.wait(2))
        self.wb.action('cancel')
        self.finish()
        self.assertIn('cancelled', self.wb.build_message)
        self.assertEqual(self.calls, [])
        self.assertIsNone(self.wb.result)
