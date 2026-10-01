"""Physical launch UX uses fake adapters only; no device or binding file reads."""
import asyncio
import copy
import threading
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from textual.app import App
from textual.widgets import Button, DataTable, Input, Static

from gates_ui import GatesView
from physical_ui import PhysicalActions, PhysicalPreview
from run_ui import CampaignRuns


class Backend:
    def __init__(self):
        self.calls = []
        self.actions = [dict(id='board:program', name='Program FPGA', owner='shared', available=True,
                             reason='', effects=['Replace FPGA image', 'Lose volatile files'], safe_cancel='finish-active'),
                        dict(id='board:flash', name='Program flash', owner='shared', available=False,
                             reason='Unsupported action; no approved adapter', effects=['Replace flash'], safe_cancel='unavailable')]
        self.plan = dict(kind='physical', root='/fixture', revision='a' * 40, dirty=False,
                         approval_note='Approval binds this exact device and image.',
                         effects=['Replace FPGA image', 'Lose volatile files'],
                         jobs=[dict(id='board:program', argv=['fake-programmer', 'image.sof'], timeout=30)],
                         physical_plan=dict(device={'device': 'fake-board', 'cable': 'fake-cable', 'chain': '1'},
                             resources=['jtag:fake'], ownership={'jtag:fake': 'free'},
                             images={'image.sof': '1' * 64}, tools={'fake-programmer': '2' * 64}, inputs={},
                             actions=[dict(id='board:program', argv=['native-programmer', 'image.sof'], timeout=30,
                                           safe_cancel='finish-active', effects=['Replace FPGA image'])]))

    def physical_actions(self):
        self.calls.append(('list',))
        return copy.deepcopy(self.actions)

    def physical_preview(self, action, binding):
        self.calls.append(('preview', action, binding))
        return copy.deepcopy(self.plan)

    def physical_submit(self, preview, *, request_id):
        self.calls.append(('physical_submit', copy.deepcopy(preview), request_id))
        return 'physical-campaign'

    def submit(self, *args, **kwargs):
        raise AssertionError('physical approval must never use automated submit')

    def list_campaigns(self):
        return [dict(id='physical-campaign', status='INTERRUPTED', result='UNKNOWN')]

    def detail(self, identity):
        return dict(id=identity, status='INTERRUPTED', result='UNKNOWN', total=1, completed=0,
                    jobs=[], recording_error='Manual recovery required; device ownership unresolved')


class Shell(App):
    CSS_PATH = 'dashboard.tcss'

    def __init__(self, *, demo=False):
        super().__init__()
        self.options = SimpleNamespace(root=Path('/fixture'), demo=demo)

    def compose(self):
        yield GatesView()


class PhysicalUI(unittest.IsolatedAsyncioTestCase):
    async def open_actions(self, app, pilot, backend):
        with patch('run_client.client', return_value=backend):
            await pilot.click('#gate-physical')
            await pilot.pause()
        self.assertIsInstance(app.screen, PhysicalActions)
        return app.screen

    async def test_open_select_unavailable_and_back_are_passive_at_80x24(self):
        backend, app = Backend(), Shell()
        async with app.run_test(size=(80, 24)) as pilot:
            gates = app.query_one(GatesView)
            gates.checked = {'automated:fixture'}
            screen = await self.open_actions(app, pilot, backend)
            self.assertEqual(backend.calls, [('list',)])
            self.assertEqual(gates.checked, {'automated:fixture'})
            table = screen.query_one('#physical-actions', DataTable)
            self.assertEqual(table.row_count, 2)
            screen.query_one('#physical-binding', Input).value = '/fixture/binding.json'
            table.move_cursor(row=1)
            table.focus()
            await pilot.press('enter')
            await pilot.pause()
            self.assertTrue(screen.query_one('#physical-preview', Button).disabled)
            self.assertIn('Unsupported action', str(screen.query_one('#physical-details', Static).render()))
            for selector in ('#physical-preview', '#physical-back', '#physical-binding'):
                region = screen.query_one(selector).region
                self.assertTrue(region.intersection(screen.region))
                self.assertLessEqual(region.bottom, 24)
            await pilot.click('#physical-preview')
            await pilot.click('#physical-back')
            self.assertNotIsInstance(app.screen, PhysicalActions)
            self.assertEqual(backend.calls, [('list',)])

    async def test_preview_requires_explicit_physical_approval_and_reuses_runs(self):
        backend, app = Backend(), Shell()
        async with app.run_test(size=(80, 24)) as pilot:
            screen = await self.open_actions(app, pilot, backend)
            screen.query_one('#physical-binding', Input).value = '/fixture/binding.json'
            await pilot.pause()
            await pilot.click('#physical-preview')
            await pilot.pause()
            self.assertIsInstance(app.screen, PhysicalPreview)
            self.assertEqual(backend.calls, [('list',), ('preview', 'board:program', '/fixture/binding.json')])
            self.assertEqual(str(app.screen.query_one('#campaign-start', Button).label), 'Approve physical actions')
            content = '\n'.join(str(widget.render()) for widget in app.screen.query(Static))
            for expected in ('Lose volatile files', 'fake-board', '1' * 64, 'finish-active', 'Approval binds', 'native-programmer'):
                self.assertIn(expected, content)
            await pilot.click('#campaign-back')
            self.assertIs(app.screen, screen)
            self.assertEqual(len(backend.calls), 2)
            await pilot.click('#physical-preview')
            await pilot.pause()
            await pilot.click('#campaign-start')
            await pilot.pause()
            submitted = [call for call in backend.calls if call[0] == 'physical_submit']
            self.assertEqual(len(submitted), 1)
            self.assertEqual(submitted[0][1], backend.plan)
            self.assertTrue(submitted[0][2])
            self.assertIsInstance(app.screen, CampaignRuns)
            self.assertEqual(app.screen.selected_campaign, 'physical-campaign')
            await app.screen.refresh_runs()
            self.assertIn('Manual recovery required', str(app.screen.query_one('#campaign-message', Static).render()))

    async def test_demo_never_queries_backend(self):
        backend, app = Backend(), Shell(demo=True)
        async with app.run_test(size=(80, 24)) as pilot:
            self.assertTrue(app.query_one('#gate-physical', Button).disabled)
            with patch('run_client.client', return_value=backend) as client:
                await pilot.click('#gate-physical')
                await pilot.pause()
                client.assert_not_called()
            self.assertNotIsInstance(app.screen, PhysicalActions)
            self.assertEqual(backend.calls, [])

    async def test_binding_change_discards_late_preview(self):
        backend, app = Backend(), Shell()
        entered, release = threading.Event(), threading.Event()
        def delayed(action, path):
            entered.set()
            release.wait(2)
            return backend.plan
        async with app.run_test(size=(80, 24)) as pilot:
            screen = await self.open_actions(app, pilot, backend)
            screen.query_one('#physical-binding', Input).value = '/fixture/binding.json'
            await pilot.pause()
            backend.physical_preview = delayed
            event = SimpleNamespace(stop=lambda: None, button=SimpleNamespace(id='physical-preview'))
            task = asyncio.create_task(screen.on_button_pressed(event))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 1))
                screen.query_one('#physical-binding', Input).value = '/fixture/other.json'
                await pilot.pause()
                release.set()
                await task
                self.assertIs(app.screen, screen)
                self.assertFalse(screen.busy)
            finally:
                release.set()
                await task

    async def test_busy_preview_error_is_visible_without_submission(self):
        backend, app = Backend(), Shell()
        async with app.run_test(size=(80, 24)) as pilot:
            screen = await self.open_actions(app, pilot, backend)
            screen.query_one('#physical-binding', Input).value = '/fixture/binding.json'
            await pilot.pause()
            with patch.object(backend, 'physical_preview', side_effect=ValueError('UART busy; known owner: console')):
                await pilot.click('#physical-preview')
                await pilot.pause()
            self.assertIn('UART busy', str(screen.query_one('#physical-message', Static).render()))
            self.assertFalse(any(call[0] == 'physical_submit' for call in backend.calls))


if __name__ == '__main__':
    unittest.main()
