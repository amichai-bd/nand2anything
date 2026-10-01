"""Event-controlled refresh tests: fake data only, no network or devices."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest.mock import patch

from app import Dashboard, Details
from dashboard import parser
from refresh_state import TabRefresh, duration
from textual.widgets import Button, DataTable, Input, Static


NOW = datetime(2026, 9, 22, 12, tzinfo=timezone.utc)


class Timing(unittest.TestCase):
    def test_never_elapsed_failed_and_clock_rollback(self):
        state = TabRefresh(7, NOW)
        self.assertIn('NEVER REFRESHED', state.describe(100, NOW, 7))
        state.started = 10
        self.assertIn('REFRESHING 01:01:01', state.describe(3671, NOW, 7))
        state.started, state.success, state.last_duration = None, NOW, 3662
        state.errors = {'source': 'offline'}
        text = state.describe(4000, NOW - timedelta(days=1), 30)
        self.assertIn('STALE / FAILED', text)
        self.assertIn('last 01:01:02', text)
        self.assertIn('age 00:00:00', text)
        self.assertIn('STALE 7d window (selected 30d)', text)
        self.assertEqual(duration(360000), '100:00:00')


class RefreshUI(unittest.IsolatedAsyncioTestCase):
    def app(self):
        return Dashboard(parser().parse_args(['--demo', '--refresh', '0']))

    async def test_active_button_r_and_uppercase_all_independent_snapshots(self):
        app = self.app()
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            self.assertTrue(all(s.success and s.generation == 1 for s in app.tabs.values()))
            original = {name: (s.sources, s.success, s.generation) for name, s in app.tabs.items()}
            app.action_tab('issues')
            await pilot.pause()
            await pilot.click('#tab-refresh')
            await app.workers.wait_for_complete()
            self.assertEqual(app.tabs['issues'].generation, 2)
            for name in app.tabs.keys() - {'issues'}:
                self.assertIs(app.tabs[name].sources, original[name][0])
                self.assertEqual(app.tabs[name].success, original[name][1])
            app.set_focus(None)
            await pilot.press('r')
            await app.workers.wait_for_complete()
            self.assertEqual(app.tabs['issues'].generation, 3)
            await pilot.press('R')
            await app.workers.wait_for_complete()
            self.assertEqual(app.tabs['issues'].generation, 4)
            self.assertTrue(all(s.generation == 2 for n, s in app.tabs.items() if n != 'issues'))
            self.assertGreaterEqual(app.query_one('#table-issues', DataTable).size.height - 1, 6)
            status = app.query_one('#status', Static)
            self.assertIn('Last success:', str(status.renderable))
            self.assertLessEqual(status.region.right, 80)
            output = Path('workdir/dashboard')
            output.mkdir(parents=True, exist_ok=True)
            (output / 'refresh-issues-80x24.svg').write_text(app.export_screenshot())
            await pilot.resize_terminal(120, 40)
            await pilot.pause()
            (output / 'refresh-issues-120x40.svg').write_text(app.export_screenshot())

    async def test_blocked_tab_elapsed_duplicates_other_tab_and_failure_retention(self):
        app = self.app()
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            source = app.source
            started, finish = asyncio.Event(), asyncio.Event()
            clock = [100.0]
            app.monotonic = lambda: clock[0]
            app.wall_clock = lambda: NOW
            before = app.tabs['issues'].sources, app.tabs['issues'].success
            calls = []
            async def blocked(name, *args):
                calls.append(name)
                if name == 'github':
                    started.set()
                    await finish.wait()
                    raise ValueError('fixture offline')
                return await source(name, *args)
            with patch.object(app, 'source', side_effect=blocked):
                app.action_tab('issues')
                app.action_refresh()
                await started.wait()
                clock[0] = 165
                app.render_refresh_status()
                self.assertIn('REFRESHING 00:01:05', str(app.query_one('#status', Static).renderable))
                self.assertTrue(app.query_one('#tab-refresh', Button).disabled)
                app.action_refresh()
                app.refresh_all()
                await pilot.pause()
                self.assertEqual(calls.count('github'), 3)  # one each Issues, PRs, Overview
                self.assertEqual(app.tabs['worktrees'].generation, 2)
                self.assertIsNotNone(app.tabs['issues'].started)
                finish.set()
                await app.workers.wait_for_complete()
            state = app.tabs['issues']
            self.assertIs(state.sources, before[0])
            self.assertEqual(state.success, before[1])
            self.assertEqual(state.last_duration, 65)
            self.assertIsNone(state.started)
            self.assertIn('STALE / FAILED', str(app.query_one('#status', Static).renderable))

    async def test_shared_github_does_not_replace_unrequested_pr_filter_or_detail(self):
        app = self.app()
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            pr = app.tabs['prs']
            before = pr.sources, pr.success
            changed = deepcopy(app.tabs['issues'].sources['github'])
            changed['prs'][0]['title'] = 'SHOULD NOT APPEAR'
            changed['issues'][0]['title'] = 'new issue snapshot'
            app.options.demo = False
            app.action_tab('issues')
            with patch('app.collect_github', return_value=changed) as collect:
                app.action_refresh()
                await app.workers.wait_for_complete()
                self.assertEqual(collect.call_count, 1)
            self.assertIs(pr.sources, before[0])
            self.assertEqual(pr.success, before[1])
            app.action_tab('prs')
            old = pr.sources['github']['prs'][0]
            app.query_one('#filter-prs', Input).value = str(old['number'])
            await pilot.pause()
            table = app.query_one('#table-prs', DataTable)
            table.focus()
            await pilot.press('enter')
            self.assertIsInstance(app.screen, Details)
            self.assertEqual(app.screen.row['title'], old['title'])

    async def test_overview_atomic_failure_and_window_capture(self):
        app = self.app()
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            before = app.tabs['overview'].sources, app.tabs['overview'].success
            started, finish = asyncio.Event(), asyncio.Event()
            source = app.source
            async def blocked(name, *args):
                if name == 'github':
                    started.set()
                    await finish.wait()
                    raise ValueError('GitHub offline')
                return await source(name, *args)
            with patch.object(app, 'source', side_effect=blocked):
                app.action_refresh()
                await started.wait()
                app.action_window()
                self.assertEqual(app.days, 30)
                finish.set()
                await app.workers.wait_for_complete()
            self.assertIs(app.tabs['overview'].sources, before[0])
            self.assertEqual(set(app.tabs['overview'].errors), {'github'})
            self.assertEqual(app.tabs['overview'].success, before[1])
            self.assertEqual(app.tabs['overview'].days, 7)
            self.assertIn('STALE 7d window', str(app.query_one('#status', Static).renderable))
            app.action_refresh()
            await app.workers.wait_for_complete()
            self.assertEqual(app.tabs['overview'].days, 30)
            self.assertEqual(app.tabs['issues'].days, 7)

    async def test_initial_failure_has_no_partial_overview_and_can_retry(self):
        app = self.app()
        source = app.source
        started, finish = asyncio.Event(), asyncio.Event()

        async def fail(name, *args):
            if name == 'github':
                started.set()
                await finish.wait()
                raise ValueError('initial offline')
            return await source(name, *args)

        with patch.object(app, 'source', side_effect=fail):
            async with app.run_test() as pilot:
                await asyncio.wait_for(started.wait(), 2)
                state = app.tabs['overview']
                app.render_data('overview')
                try:
                    card = str(app.query_one('#card-issues', Static).renderable)
                    self.assertIn('Loading…', card)
                    self.assertNotIn('unavailable', card)
                    self.assertEqual(state.sources, {})
                    self.assertFalse(state.updated)
                finally:
                    finish.set()
                await app.workers.wait_for_complete()
                self.assertEqual(state.sources, {})
                self.assertFalse(state.updated)
                self.assertIsNone(state.success)
                self.assertIsNone(state.started)
                self.assertIn('never', str(app.query_one('#status', Static).renderable))
                card = str(app.query_one('#card-issues', Static).renderable)
                self.assertIn('GitHub unavailable', card)
                self.assertNotIn('Loading', card)
                self.assertNotIn('Loading', str(app.query_one('#card-files', Static).renderable))
                self.assertIsNotNone(app.tabs['files'].success)
                with patch.object(app, 'source', side_effect=source):
                    app.action_refresh()
                    await app.workers.wait_for_complete()
                self.assertIsNotNone(state.success)
                self.assertFalse(state.errors)
                self.assertIn('open', str(app.query_one('#card-issues', Static).renderable))

    async def test_shared_transport_coalesces_only_subscribers_and_cancel_clears_busy(self):
        import threading
        app = self.app()
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            app.options.demo = False
            started, finish = threading.Event(), threading.Event()
            original = app.tabs['overview'].sources
            payload = deepcopy(original['github'])
            def delayed(*args):
                started.set()
                if not finish.wait(5):
                    raise AssertionError('fixture not released')
                return payload
            with patch('app.collect_github', side_effect=delayed) as collect:
                try:
                    app.refresh_tab('issues')
                    app.refresh_tab('prs')
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    await pilot.pause()
                    self.assertEqual(collect.call_count, 1)
                    # Cancelling one presentation subscriber must not cancel its peer.
                    worker = next(w for w in app.workers if "'issues'" in w.description)
                    worker.cancel()
                    await pilot.pause()
                    self.assertIsNone(app.tabs['issues'].started)
                    self.assertIn('cancelled', app.tabs['issues'].errors['refresh'])
                    finish.set()
                    await app.workers.wait_for_complete()
                    self.assertIsNone(app.tabs['prs'].started)
                    self.assertFalse(app.tabs['prs'].errors)
                    self.assertIs(app.tabs['overview'].sources, original)
                    self.assertIsNot(app.tabs['prs'].sources['github'], payload)
                finally:
                    finish.set()

    async def test_click_gates_refreshes_while_unrelated_tab_waits(self):
        app = self.app()
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            app.options.demo = False
            source = app.source
            started, finish = asyncio.Event(), asyncio.Event()
            gates_started, gates_finish = asyncio.Event(), asyncio.Event()
            updated = deepcopy(app.tabs['gates'].sources['gates'])
            uart = next(r for r in updated['rows'] if r['name'] == 'UART directed')
            uart['observations'].append(dict(uart['observations'][0], result='FAIL',
                                            run_id='local-9', source='local'))
            updated['local'] = 2

            async def blocked(name, *args):
                if name == 'github':
                    started.set()
                    await finish.wait()
                    raise ValueError('offline')
                if name == 'gates':
                    gates_started.set()
                    await gates_finish.wait()
                return await source(name, *args)

            with patch.object(app, 'source', side_effect=blocked), patch(
                    'app.collect_catalog', return_value=updated) as catalog:
                try:
                    app.refresh_tab('issues')
                    await asyncio.wait_for(started.wait(), 2)
                    await pilot.click('#--content-tab-gates')
                    self.assertIsNotNone(app.tabs['gates'].started)
                    await asyncio.wait_for(gates_started.wait(), 2)
                    worker = app._tab_workers['gates']
                    # Re-entry while this tab is collecting must not start a duplicate.
                    await pilot.press('1', '7')
                    self.assertIs(app._tab_workers['gates'], worker)
                    gates_finish.set()
                    await worker.wait()
                    self.assertEqual(catalog.call_count, 1)
                    self.assertEqual(app.tabs['gates'].generation, 2)
                    self.assertIsNotNone(app.tabs['issues'].started)
                    table = app.query_one('#table-gates', DataTable)
                    rows = {str(table.get_row_at(i)[0]): table.get_row_at(i) for i in range(table.row_count)}
                    self.assertEqual(rows['UART directed'][2], 'FAIL (local)')
                    self.assertIn('2 local run records', str(app.query_one('#gates-status', Static).renderable))
                finally:
                    gates_finish.set()
                    finish.set()
                await app.workers.wait_for_complete()

    async def test_cancel_before_worker_starts_does_not_leave_tab_busy(self):
        app = self.app()
        async with app.run_test() as pilot:
            await app.workers.wait_for_complete()
            app.refresh_tab('issues')
            app._tab_workers['issues'].cancel()
            await pilot.pause()
            app.render_refresh_status()
            self.assertIsNone(app.tabs['issues'].started)
            self.assertIn('cancelled', app.tabs['issues'].errors['refresh'])
            app.refresh_tab('issues')
            await app.workers.wait_for_complete()
            self.assertFalse(app.tabs['issues'].errors)
