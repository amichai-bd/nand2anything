"""Shared Build actions, real CLI, full-width browser and local popup navigation."""
import asyncio
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools.tests import test_n2l_console_control as attached


class ProgramUiTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = attached.AttachedTests.asyncSetUp
    cli = attached.AttachedTests.cli
    # Reuse the mounted-app/CLI fixture without inheriting its entire campaign.
    async def test_browser_layout_navigation_preview_at_desktop_and_narrow_sizes(self):
        from textual.widgets import Button, DataTable, Input
        from src.nand2linux.tools.n2l_console_programs import PROJECT
        demos = PROJECT / 'sw/demos'
        custom = self.root / 'custom.c'
        custom.write_text('int main(void){return 0;}')
        (self.root / 'nested').mkdir()
        async with self.app.run_test(size=(110, 40)) as pilot:
            self.assertEqual(self.workbench.source_browser.directory, demos)
            for size in ((110, 40), (48, 24)):
                with self.subTest(size=size):
                    await pilot.resize_terminal(*size)
                    self.app.action_tab('build')
                    self.app.control.invoke('build.browse-path', {'path': str(demos)})
                    await pilot.pause()
                    table = self.app.q('#build-browser', DataTable)
                    pane = self.app.q('#build')
                    self.assertGreaterEqual(table.region.height, 10)
                    self.assertEqual(table.region.width, self.app.q('#build-card').region.width)
                    self.assertGreaterEqual(table.region.width, size[0] - 6)
                    self.assertLess(self.app.q('#build-directory').region.y, table.region.y)
                    self.assertGreaterEqual(self.app.q('#build-card').region.y, table.region.bottom)
                    self.assertEqual(str(self.app.q('#build-directory').renderable), str(demos))
                    # Enter on the actual demo file attaches its metadata and defaults.
                    row = next(i for i,e in enumerate(self.workbench.source_browser.entries) if e.name == 'donut.c')
                    table.move_cursor(row=row)
                    table.focus()
                    await pilot.press('enter')
                    await pilot.pause()
                    self.assertEqual(self.workbench.program['id'], 'donut')
                    self.assertEqual(self.app.q('#build-arguments', Input).value, '30 1000')
                    self.assertIn('Donut', str(self.app.q('#build-card').renderable))
                    # Every visible Build button keeps its three-row target and can be
                    # exposed in full by the pane's scroll, including disabled actions.
                    for button in pane.query(Button):
                        if button.id in ('build-plan', 'build-select-source'):
                            continue
                        self.assertEqual(button.region.height, 3, button.id)
                        self.assertLess(button.region.width, size[0] // 2 + 2, button.id)
                        pane.scroll_to_widget(button, animate=False, force=True)
                        await pilot.pause()
                        self.assertGreaterEqual(button.region.y, pane.content_region.y, button.id)
                        self.assertLessEqual(button.region.bottom, pane.content_region.bottom, button.id)
                        self.assertLessEqual(button.region.right, pane.content_region.right, button.id)
                    for key in ('q', 'escape'):
                        self.app.control.invoke('build.preview', {})
                        await pilot.pause()
                        self.assertLessEqual(self.app.screen.query_one('#preview-close').region.bottom, size[1])
                        await pilot.press(key)
                        self.assertIs(self.app.screen, self.app.base)
                    self.app.control.invoke('build.browse', {})
                    await pilot.pause()
                    field = self.app.q('#build-path', Input)
                    field.value = ''
                    await pilot.press('q')
                    self.assertEqual(field.value, 'q')
                    self.assertIs(self.app.screen, self.app.base)
                    field.value = str(self.root)
                    await pilot.press('enter')
                    await pilot.pause()
                    self.assertFalse(field.display)
                    self.assertEqual(self.workbench.source_browser.directory, self.root)
                    # Same row handler navigates directories, Up returns, then custom selection.
                    row = next(i for i,e in enumerate(self.workbench.source_browser.entries) if e.name == 'nested')
                    table.move_cursor(row=row)
                    table.focus()
                    await pilot.press('enter')
                    self.assertEqual(self.workbench.source_browser.directory, self.root / 'nested')
                    up = self.app.q('#build-up')
                    pane.scroll_to_widget(up, animate=False, force=True)
                    await pilot.pause()
                    await pilot.click('#build-up')
                    await pilot.pause()
                    self.assertEqual(self.workbench.source_browser.directory, self.root)
                    row = next(i for i,e in enumerate(self.workbench.source_browser.entries) if e.name == 'custom.c')
                    table.move_cursor(row=row)
                    table.focus()
                    await pilot.press('enter')
                    self.assertEqual(self.workbench.selected_source, custom)
                    self.assertEqual(self.workbench.program['description'], 'Custom C source')
                    self.assertEqual(self.app.q('#build-arguments', Input).value, '')
                    self.assertEqual(self.workbench.browser.directory, self.root)
            # Extra terminal height goes to the browser rather than stretched controls.
            await pilot.resize_terminal(110, 60)
            await pilot.pause()
            self.assertGreater(self.app.q('#build-browser').region.height, 10)
            self.assertEqual(self.opened, [])

    async def test_cli_browser_selection_reveals_page_and_preserves_files(self):
        from textual.widgets import DataTable, Input
        directory = self.root / 'many'
        directory.mkdir()
        for i in range(102):
            (directory / f'{i:03}.c').write_text('int main(void){return 0;}')
        async with self.app.run_test(size=(110, 40)) as pilot:
            await self.cli('take-control')
            await self.cli('action', 'view.follow', '{"mode":"on"}')
            self.app.workspace.toggle('host', 'unrelated.txt')
            await self.cli('action', 'build.select-file', json.dumps({'path': str(directory / '101.c')}))
            await pilot.pause()
            state = (await self.cli('action', 'build.browse-state'))['result']['value']
            table = self.app.q('#build-browser', DataTable)
            self.assertEqual(state['directory'], str(directory))
            self.assertEqual(state['offset'], 100)
            self.assertEqual(table.row_count, 2)
            self.assertEqual(table.get_row_at(table.cursor_row)[0], '101.c')
            self.assertEqual(str(self.app.q('#build-directory').renderable), str(directory))
            self.assertEqual(self.app.workspace.selected(), ('unrelated.txt',))
            self.assertEqual(self.workbench.browser.directory, self.root)
            await self.cli('action', 'build.browse-page', '{"offset":0}')
            self.assertEqual(table.row_count, 100)
            await self.cli('action', 'build.select-program', '{"id":"donut"}')
            await pilot.pause()
            self.assertEqual(table.get_row_at(table.cursor_row)[0], 'donut.c')
            self.assertEqual(self.app.q('#build-arguments', Input).value, '30 1000')
            # A custom namesake never inherits catalog identity or arguments.
            namesake = directory / 'donut.c'
            namesake.write_text('int main(void){return 0;}')
            await self.cli('action', 'build.select-file', json.dumps({'path': str(namesake)}))
            self.assertNotIn('id', self.workbench.program)
            self.assertEqual(self.app.q('#build-arguments', Input).value, '')
            self.assertEqual(self.opened, [])

    async def test_browser_refuses_unsupported_and_symlink_rows_without_replacing_build(self):
        from textual.widgets import DataTable
        source = self.root / 'custom.c'
        source.write_text('int main(void){return 0;}')
        (self.root / 'link.c').symlink_to(source)
        (self.root / 'notes.txt').write_text('not C')
        async with self.app.run_test(size=(110, 40)) as pilot:
            self.app.action_tab('build')
            table = self.app.q('#build-browser', DataTable)
            for name in ('link.c', 'notes.txt'):
                self.app.select_build_source(source)
                self.workbench.result = {'artifact': 'old'}
                self.app._build_copy_receipt = {'path': '/tmp/n2l-inbox/old', 'session': None}
                revision = self.workbench.source_revision
                row = next(i for i,e in enumerate(self.workbench.source_browser.entries) if e.name == name)
                table.move_cursor(row=row)
                table.focus()
                await pilot.press('enter')
                self.assertEqual(self.workbench.selected_source, source)
                self.assertEqual(self.workbench.result, {'artifact': 'old'})
                self.assertEqual(self.app._build_copy_receipt['path'], '/tmp/n2l-inbox/old')
                self.assertEqual(self.workbench.source_revision, revision)
                self.assertIn('ERROR', str(self.app.q('#build-browser-status').renderable))
            self.assertEqual(self.opened, [])

    async def test_select_action_keeps_previous_source_and_receipt_if_parent_exceeds_bound(self):
        directory = self.root / 'oversized'
        directory.mkdir()
        for i in range(4097):
            (directory / f'{i:04}.c').touch()
        invalid = self.root / 'invalid.c'
        invalid.symlink_to(directory / '0000.c')
        async with self.app.run_test(size=(110, 40)):
            await self.cli('take-control')
            await self.cli('action', 'build.select-program', '{"id":"donut"}')
            self.workbench.result = {'artifact': 'previous'}
            self.app._build_copy_receipt = {'path': '/tmp/n2l-inbox/previous', 'session': None}
            before = self.app.build_info()
            browser_before = self.workbench.source_browser.state()
            args_before = self.app.q('#build-arguments').value
            for target in (directory / '0000.c', invalid):
                result = await self.cli('action', 'build.select-file',
                    json.dumps({'path': str(target)}), ok=False)
                self.assertEqual(result['error']['code'], 'rejected')
                after = self.app.build_info()
                for field in ('selected', 'program', 'revision', 'plan', 'artifact', 'output', 'copied'):
                    self.assertEqual(after[field], before[field], field)
                self.assertEqual(self.workbench.source_browser.state(), browser_before)
                self.assertEqual(self.app.q('#build-arguments').value, args_before)
                self.assertIn('donut.c', str(self.app.q('#build-card').renderable))
            self.assertEqual(self.opened, [])

    async def test_browser_navigation_audits_actual_widget_identity(self):
        directory = self.root / 'paged'
        directory.mkdir()
        for i in range(101):
            (directory / f'{i:03}.c').touch()
        async with self.app.run_test(size=(110, 40)) as pilot:
            self.app.action_tab('build')
            self.app.control.invoke('build.browse-path', {'path': str(directory)})
            await pilot.pause()
            for bid, action in (('build-next', 'build.browse-page'),
                                ('build-prev', 'build.browse-page'),
                                ('build-up', 'build.browse-up'),
                                ('build-path', 'build.browse-path'),
                                ('build-browser', 'build.select-file')):
                if bid == 'build-path':
                    self.app.control.invoke('build.browse', {})
                    self.app.q('#build-path').value = str(directory)
                    await pilot.pause()
                widget = self.app.q('#' + bid)
                widget.scroll_visible(animate=False, force=True)
                await pilot.pause()
                sequence = self.app.control.sequence
                if bid in ('build-path', 'build-browser'):
                    widget.focus()
                    await pilot.press('enter')
                else:
                    self.assertTrue(await pilot.click('#' + bid))
                await pilot.pause()
                events = [e for e in self.app.control.events if e['seq'] > sequence]
                clicks = [e for e in events if e['kind'] == 'interaction'
                          and e['data'].get('interaction') == bid]
                self.assertEqual(len(clicks), 1, (bid, events))
                self.assertEqual(clicks[0]['source'], 'tui')
                self.assertEqual(clicks[0]['caller'], 'TUI')
                self.assertEqual(clicks[0]['action'], action)
                attempts = [e for e in events if e['kind'] == 'attempt' and e.get('action') == action]
                self.assertEqual(len(attempts), 1)
                self.assertLess(clicks[0]['seq'], attempts[0]['seq'])
            self.assertEqual(self.workbench.source_browser.directory, directory)
            self.assertEqual(self.opened, [])

    async def test_cli_combined_job_follow_independence_and_source_invalidation(self):
        from types import SimpleNamespace
        source = self.root / 'custom.c'
        source.write_text('int main(void){return 0;}')
        calls = []
        def planner(source, manifest, output):
            data = host.source_bytes(source)
            calls.append(('plan', data))
            return host.BuildPlan(source, host.digest(data), SimpleNamespace(identity='fixture-sdk'),
                                  output, ('fixture-compiler', str(source)), data)
        def builder(plan, *, cancel):
            calls.append(('build', plan.snapshot))
            return dict(status='validated', artifact=str(plan.output / 'hello'), bytes=24, sha256='a' * 64)
        self.workbench.manifest = self.root / 'sdk.json'
        self.workbench.planner, self.workbench.builder = planner, builder
        async with self.app.run_test(size=(110, 25)):
            await self.cli('take-control')
            await self.cli('action', 'view.follow', '{"mode":"on"}')
            catalog = (await self.cli('action', 'build.catalog'))['result']['value']
            self.assertEqual(len(catalog), 6)
            await self.cli('action', 'build.select-program', '{"id":"donut"}')
            self.assertEqual(self.app.q('#tabs').active, 'build')
            await self.cli('action', 'build.browse-path', json.dumps({'path': str(self.root)}))
            listing = (await self.cli('action', 'build.browse-state'))['result']['value']
            self.assertIn('custom.c', [e['name'] for e in listing['entries']])
            await self.cli('action', 'build.select-file', json.dumps({'path': str(source)}))
            self.assertEqual(self.workbench.browser.directory, self.root)
            source.write_text('int main(void){return 7;}')
            request = await self.cli('action', 'build.build')
            job = (await self.cli('job', request['result']['job'], '--wait'))['result']
            self.assertEqual(job['state'], 'succeeded', job)
            self.assertEqual([c[0] for c in calls], ['plan', 'build'])
            self.assertEqual(calls[-1][1], source.read_bytes())
            info = (await self.cli('action', 'build.inspect'))['result']['value']
            self.assertEqual(info['selected'], str(source))
            self.assertIsNone(self.workbench.plan)
            self.assertEqual(info['plan']['source_sha256'], host.digest(source.read_bytes()))
            self.assertEqual(info['plan']['output'], str(self.workbench.job_output))
            await self.cli('action', 'build.details')
            self.assertEqual(json.loads(self.workbench.preview.data)['plan'], info['plan'])
            await self.cli('action', 'view.preview-close')
            self.assertEqual(info['artifact']['source_sha256'], host.digest(source.read_bytes()))
            self.app._build_copy_receipt = {'path': '/tmp/n2l-inbox/hello', 'sha256': 'a' * 64}
            inputs = self.app.control.confirmation_inputs()
            source.write_text('int main(void){return 9;}')
            with self.assertRaisesRegex(ValueError, 'Rebuild'):
                self.app.start_build_copy()
            self.assertIsNone(self.workbench.result)
            self.assertIsNone(self.app._build_copy_receipt)
            self.assertNotEqual(inputs, self.app.control.confirmation_inputs())
            self.assertEqual(self.opened, [])

    async def test_closing_details_during_build_does_not_cancel_compiler(self):
        import threading
        source = self.root / 'custom.c'
        source.write_text('int main(void){return 0;}')
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.workbench.manifest = self.root / 'sdk.json'
        from types import SimpleNamespace
        def plan(source, manifest, output):
            gate.wait(2)
            return host.BuildPlan(source, host.digest(host.source_bytes(source)), SimpleNamespace(identity='fixture-sdk'),
                                  output, ('fixture-compiler',), host.source_bytes(source))
        self.workbench.planner = plan
        self.workbench.builder = lambda plan, cancel: {'artifact': str(plan.output / 'hello')}
        async with self.app.run_test(size=(80, 24)) as pilot:
            self.app.select_build_source(source)
            self.workbench.prepare_selected()
            self.app.preview_build(details=True)
            await pilot.pause()
            self.app.close_preview()
            self.assertFalse(self.workbench.cancelled.is_set())
            gate.set()
            while self.workbench.busy:
                self.workbench.poll()
                await asyncio.sleep(.01)
            self.assertIsNotNone(self.workbench.result)

    async def test_source_changed_before_run_or_confirmation_queues_no_bytes(self):
        source = self.root / 'custom.c'
        source.write_text('int main(void){return 0;}')
        async with self.app.run_test(size=(80, 24)):
            self.app.select_build_source(source)
            original = source.read_bytes()
            for operation in ('offer', 'confirm', 'copy-confirm'):
                source.write_bytes(original)
                self.workbench.result = dict(source=str(source), source_sha256=host.digest(original))
                self.app._build_copy_receipt = {'source_revision': self.workbench.source_revision}
                source.write_text('changed')
                if operation == 'copy-confirm':
                    with patch.object(self.app, '_copy_fail') as fail:
                        self.app.confirm_copy_review({'origin': 'build'}, None)
                        self.assertIn('Rebuild', fail.call_args.args[0])
                else:
                    with self.assertRaisesRegex(ValueError, 'Rebuild'):
                        if operation == 'offer': self.app.offer_build_run('')
                        else: self.app.confirm_build_run({})
                self.assertIsNone(self.workbench.result)
                self.assertIsNone(self.app._build_copy_receipt)
            self.assertEqual(self.opened, [])
