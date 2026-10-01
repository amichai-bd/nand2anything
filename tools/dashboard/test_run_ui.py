"""Dashboard run controls: passive browsing, explicit start and isolated output."""
import copy
import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from textual.app import App
from textual.widgets import Button, DataTable, Input, RichLog, Select, Static

from gates_ui import GatesView
from run_client import clean_output
from run_ui import CampaignRuns, RunPreview
from catalog import row


class Backend:
    def __init__(self):
        self.calls = []
        self.plan = dict(root='/repo', revision='a'*40, dirty=True, selection={'entry_ids': ['one']},
                         cost={'unknown_entries': 1}, jobs=[dict(id='one', argv=['python3', '-m', 'unittest'],
                         timeout=10, workers=2, heavy=False, dependencies=[], stages=['test'], missing_prerequisites=[])])
        self.data = dict(id='campaign1', status='RUNNING', result=None, completed=0, total=2,
                         active=2, failures=0, elapsed=3, jobs=[dict(id=name, status='RUNNING', stage='test',
                         elapsed=2, stages=[dict(name='test', status='RUNNING', elapsed=2)]) for name in ('one', 'two')])

    def preview(self, **selection):
        self.calls.append(('preview', selection))
        return copy.deepcopy(self.plan)

    def submit(self, preview, *, request_id):
        self.calls.append(('submit', request_id))
        return 'campaign1'

    def list_campaigns(self):
        return [self.data]

    def detail(self, identity):
        return copy.deepcopy(self.data)

    def log(self, campaign, job, offset, limit, state=None):
        if offset == 0:
            assert state is None, 'new selections must reset sanitizer state'
        else:
            assert state == dict(mode='text', utf8=''), 'poll must return sanitizer state'
        text = ('output for ' + job + '\n') if offset == 0 else ''
        return dict(available=True, text=text, next_offset=offset + len(text),
                    state=dict(mode='text', utf8=''))

    def control(self, identity, action):
        self.calls.append(('control', identity, action))

    def retry_preview(self, identity):
        self.calls.append(('retry_preview', identity))
        return self.plan

    def refresh(self, identity):
        return self.plan

    def reapprove(self, identity, plan):
        self.calls.append(('reapprove', identity))


class Shell(App):
    CSS_PATH = 'dashboard.tcss'
    def __init__(self):
        super().__init__()
        self.options = SimpleNamespace(root=Path('/repo'), demo=False)
    def compose(self):
        yield GatesView()


class RunUI(unittest.IsolatedAsyncioTestCase):
    async def test_all_areas_regression_expands_before_preview(self):
        backend, app = Backend(), Shell()
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.query_one('#gate-area', Select).value = 'all'
            app.query_one('#gate-level', Select).value = 'level0'
            with patch('run_client.client', return_value=backend):
                await pilot.click('#gate-run-regression')
                await pilot.pause()
            self.assertIsInstance(app.screen, RunPreview)
            self.assertEqual(backend.calls, [('preview', dict(
                areas=['tetris', 'mario', 'doom', 'linux', 'fabric', 'common', 'infra'],
                levels=['level0']))])

    async def test_late_review_preview_cannot_cross_selected_campaign(self):
        backend, app = Backend(), Shell()
        entered, release = threading.Event(), threading.Event()
        def delayed_preview(campaign):
            self.assertEqual(campaign, 'campaign1')
            entered.set()
            release.wait(2)
            return backend.plan
        async with app.run_test(size=(120, 40)) as pilot:
            screen = CampaignRuns(backend, 'campaign1')
            app.push_screen(screen)
            await pilot.pause()
            backend.refresh = delayed_preview
            event = SimpleNamespace(stop=lambda: None,
                                    button=SimpleNamespace(id='campaign-reapprove'))
            task = asyncio.create_task(screen.on_button_pressed(event))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                screen.selected_campaign = 'campaign2'
                screen.selection_generation += 1
                release.set()
                await task
                self.assertIs(app.screen, screen)
                self.assertFalse(screen.controlling)
            finally:
                release.set()
                await task

    async def test_late_log_response_cannot_cross_selected_job(self):
        backend, app = Backend(), Shell()
        entered, release = threading.Event(), threading.Event()
        def delayed_log(campaign, job, offset, limit, state=None):
            entered.set()
            release.wait(2)
            return dict(text='OLD JOB OUTPUT', next_offset=77, available=True,
                        state=dict(mode='osc', utf8=''))
        async with app.run_test(size=(120, 40)) as pilot:
            screen = CampaignRuns(backend, 'campaign1')
            app.push_screen(screen)
            await pilot.pause()
            backend.log = delayed_log
            screen.selected_job = 'one'
            task = asyncio.create_task(screen.refresh_runs())
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                screen.selected_job = 'two'
                screen.selection_generation += 1
                release.set()
                await task
                self.assertEqual(screen.log_text, '')
                self.assertEqual(screen.log_offset, 0)
                self.assertIsNone(screen.log_state)
            finally:
                release.set()
                await task

    async def test_preview_back_is_passive_start_is_explicit(self):
        backend, app = Backend(), Shell()
        async with app.run_test(size=(80, 24)) as pilot:
            screen = RunPreview(backend, backend.plan)
            app.push_screen(screen)
            await pilot.pause()
            self.assertFalse(backend.calls)
            self.assertTrue(screen.query_one('#campaign-start', Button).region.intersection(screen.region))
            await pilot.click('#campaign-back')
            self.assertFalse(backend.calls)
            app.push_screen(RunPreview(backend, backend.plan))
            await pilot.pause()
            await pilot.click('#campaign-start')
            await pilot.pause()
            self.assertEqual([c[0] for c in backend.calls], ['submit'])

    async def test_selection_survives_filter_and_only_previews(self):
        backend, app = Backend(), Shell()
        with patch('run_client.client', return_value=backend):
            async with app.run_test(size=(120, 40)) as pilot:
                view = app.query_one(GatesView)
                entries = [row('one', 'one', 'tools/one.py'), row('two', 'two', 'tools/two.py')]
                for entry in entries:
                    entry['runnable'] = True
                view.update_snapshot(dict(rows=entries, notes=[]))
                table = view.query_one(DataTable)
                table.focus()
                await pilot.press('space')
                self.assertEqual(view.checked, {'one'})
                view.query_one(Input).value = 'two'
                await pilot.pause()
                self.assertEqual(view.checked, {'one'})
                await pilot.click('#gate-run-checked')
                await pilot.pause()
                self.assertIsInstance(app.screen, RunPreview)
                self.assertEqual(backend.calls, [('preview', {'entry_ids': ['one']})])
                await pilot.click('#campaign-back')
                await pilot.click('#gate-clear')
                self.assertFalse(view.checked)

    async def test_overview_logs_stages_pause_maximize_and_cancel(self):
        backend, app = Backend(), Shell()
        async with app.run_test(size=(80, 24)) as pilot:
            screen = CampaignRuns(backend, 'campaign1')
            app.push_screen(screen)
            await pilot.pause()
            await screen.refresh_runs()
            table = screen.query_one('#campaign-jobs', DataTable)
            self.assertEqual(table.row_count, 2)
            self.assertGreater(table.size.height, 0)
            table.move_cursor(row=1)
            await screen.refresh_runs()
            self.assertEqual(table.cursor_row, 1, 'polling must not reset keyboard navigation')
            table.move_cursor(row=0)
            table.focus()
            await pilot.press('enter')
            await screen.refresh_runs()
            self.assertIn('output for one', screen.log_text)
            self.assertEqual(screen.log_state, dict(mode='text', utf8=''))
            await screen.refresh_runs()
            screen.action_expand_job()
            self.assertEqual(table.row_count, 3)
            table.move_cursor(row=2)
            await pilot.press('enter')
            await screen.refresh_runs()
            self.assertIn('output for two', screen.log_text)
            self.assertNotIn('output for one', screen.log_text)
            retained = screen.log_text
            with patch.object(app, 'copy_to_clipboard') as clipboard:
                await pilot.click('#campaign-copy')
                clipboard.assert_called_once_with(retained)
            search = screen.query_one('#campaign-log-search', Input)
            log = screen.query_one('#campaign-log', RichLog)
            with patch.object(log, 'write') as write:
                search.value = 'no matching output'
                await pilot.pause()
                self.assertEqual(write.call_args.args[0].plain, '')
                self.assertEqual(screen.log_text, retained)
                search.value = 'TWO'
                await pilot.pause()
                self.assertIn('output for two', write.call_args.args[0].plain)
                self.assertEqual(screen.log_text, retained)
            search.value = ''
            await pilot.click('#campaign-follow')
            self.assertFalse(screen.follow)
            await pilot.click('#campaign-maximize')
            await pilot.pause()
            self.assertFalse(table.display)
            # Textual ignores clicks during its button active effect. Wait for
            # that state, not an arbitrary delay after each layout change.
            async with asyncio.timeout(2):
                while screen.query_one('#campaign-maximize', Button).has_class('-active'):
                    await pilot.pause(.01)
            await pilot.click('#campaign-maximize')
            await pilot.pause()
            self.assertTrue(table.display)
            await pilot.click('#campaign-drain')
            await pilot.click('#campaign-cancel')
            self.assertEqual([c[-1] for c in backend.calls], ['stop_after', 'cancel'])
            await pilot.resize_terminal(120, 40)
            self.assertGreater(table.size.height, 0)
            self.assertTrue(screen.query_one('#campaign-cancel', Button).region.intersection(screen.region))
            await pilot.press('escape')
            self.assertEqual(len(backend.calls), 2, 'closing never cancels')

    async def test_retry_opens_preview_without_launch(self):
        backend, app = Backend(), Shell()
        backend.data.update(status='COMPLETED', result='INCOMPLETE')
        async with app.run_test(size=(120, 40)) as pilot:
            screen = CampaignRuns(backend, 'campaign1')
            app.push_screen(screen)
            await pilot.pause()
            await screen.refresh_runs()
            screen.selected_job = 'one'
            await screen.refresh_runs()
            self.assertIn('output for one', screen.log_text)
            await pilot.click('#campaign-retry')
            await pilot.pause()
            self.assertIsInstance(app.screen, RunPreview)
            self.assertEqual(backend.calls, [('retry_preview', 'campaign1')])
            # Keep the poll paused so the assertion observes the launch reset,
            # not a later successful backend refresh hiding stale detail.
            screen.polling = True
            with patch.object(backend, 'submit', return_value='campaign2'):
                await pilot.click('#campaign-start')
                await pilot.pause()
            self.assertIs(app.screen, screen)
            self.assertEqual(screen.selected_campaign, 'campaign2')
            self.assertEqual(screen.log_text, '')
            self.assertEqual(screen.log_offset, 0)
            self.assertIsNone(screen.log_state)
            self.assertIsNone(screen.detail)
            self.assertEqual(screen.query_one('#campaign-jobs', DataTable).row_count, 0)
            self.assertEqual(screen.query_one('#campaign-log', RichLog).lines, [])
            self.assertNotIn('one', str(screen.query_one('#campaign-log-label', Static).render()))


class LogSafety(unittest.TestCase):
    def test_terminal_controls_are_not_executed(self):
        value = '\x1b]52;c;bad\x07\x1b[31mhello\x00\r\n[bold]literal[/bold]'
        self.assertEqual(clean_output(value), 'hello\n[bold]literal[/bold]')
