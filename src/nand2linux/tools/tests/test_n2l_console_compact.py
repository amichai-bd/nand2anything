"""Headless geometry and action-parity checks for the compact human console."""
import importlib.util
import inspect
from html import unescape
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree
from unittest.mock import patch
from types import SimpleNamespace

from src.nand2linux.tools import n2l_console_app as ui
from src.nand2linux.tools import n2l_console_pipeline as pipeline
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools.n2l_workbench_preview import Preview
from src.nand2linux.tools.n2l_console_tui import Controller
from src.nand2linux.tools.n2l_workbench_ui import Workbench


def rendered_button_row(app):
    """Read the actual top button row, including clipped or blank button faces."""
    root = ElementTree.fromstring(app.export_screenshot())
    return ''.join(node.text or '' for node in root.iter()
                   if node.tag.rsplit('}', 1)[-1] == 'text'
                   and round(float(node.attrib.get('y', 0)), 1) == 44.4).replace('\xa0', ' ')


@unittest.skipUnless(importlib.util.find_spec('textual'), 'Textual not installed')
class CompactTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='compact-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        history = patch.object(pipeline, 'history_path', return_value=self.root / 'history.json')
        history.start(); self.addCleanup(history.stop)
        self.controller = Controller(port='FAKE-COMPACT', output=str(self.root / 'out'))
        self.workbench = Workbench(self.root)
        self.app = ui.build_app(self.controller, self.workbench)

    async def asyncTearDown(self):
        self.workbench.close()

    async def test_activity_window_scroll_and_visible_dismissal(self):
        for width, height in ((110, 25), (48, 24)):
            with self.subTest(width=width):
                app = ui.build_app(self.controller, self.workbench)
                async with app.run_test(size=(width, height)) as pilot:
                    app.control.owner = 'cli-activity-test'
                    for index in range(200):
                        app.control.emit('state', source='system', action=f'literal [red] entry {index}')
                    prior = app.screen
                    owner = app.control.owner
                    with patch.object(self.controller, 'command') as command, \
                         patch.object(self.workbench, 'remote_command') as files:
                        for close in ('q', 'escape', 'button'):
                            app.show_activity(); await pilot.pause(0.1)
                            window = app.screen.query_one('#activity-window')
                            button = app.screen.query_one('#activity-close')
                            hint = app.screen.query_one('#activity-hint')
                            self.assertGreater(window.region.x, 0)
                            self.assertGreater(window.region.y, 0)
                            self.assertLessEqual(window.region.right, width)
                            self.assertLessEqual(window.region.bottom, height)
                            self.assertEqual(button.region.height, 3)
                            self.assertLessEqual(button.region.bottom, window.content_region.bottom)
                            self.assertIn('Q or Esc', str(hint.renderable))
                            self.assertFalse(app.screen.query_one('#activity-body').markup)
                            scroll = app.screen.query_one('#activity-scroll')
                            scroll.scroll_end(animate=False)
                            await pilot.pause(0.1)
                            self.assertGreater(scroll.scroll_y, 0)
                            self.assertGreaterEqual(hint.region.y, scroll.region.bottom)
                            await pilot.press('1')
                            self.assertIsNot(app.screen, prior)
                            if close == 'button':
                                await pilot.click('#activity-close')
                            else:
                                await pilot.press(close)
                            await pilot.pause(0.1)
                            self.assertIs(app.screen, prior)
                            self.assertEqual(app.control.owner, owner)
                        command.assert_not_called()
                        files.assert_not_called()

    async def test_other_popup_exits_stay_visible_with_long_content(self):
        for width, height in ((110, 25), (48, 24)):
            with self.subTest(width=width):
                app = ui.build_app(self.controller, self.workbench)
                async with app.run_test(size=(width, height)) as pilot:
                    app._timer.pause()
                    def visible_exit(selector):
                        button = app.screen.query_one(selector)
                        self.assertEqual(button.region.height, 3)
                        self.assertGreaterEqual(button.region.x, 0)
                        self.assertLessEqual(button.region.right, width)
                        self.assertGreaterEqual(button.region.y, 0)
                        self.assertLessEqual(button.region.bottom, height)
                        return button
                    app.action_help(); await pilot.pause(0.1)
                    visible_exit('#help-close')
                    scroll = app.screen.query_one('#help-scroll')
                    scroll.scroll_end(animate=False); await pilot.pause(0.1)
                    self.assertGreater(scroll.scroll_y, 0)
                    await pilot.press('q')
                    for group in ('uart', 'vga'):
                        app.open_group(group); await pilot.pause(0.1)
                        button = visible_exit('#group-close')
                        self.assertLessEqual(button.region.bottom, app.screen.query_one('#group-menu').content_region.bottom)
                        self.assertGreater(app.screen.query_one('#group-scroll').max_scroll_y, 0)
                        await pilot.press('q')
                    app.action_settings(); await pilot.pause(0.1)
                    visible_exit('#setup-cancel')
                    field = app.screen.query_one('#setup-port')
                    field.focus(); field.value = ''
                    await pilot.press('q'); await pilot.pause(0.1)
                    self.assertEqual(field.value, 'q')
                    visible_exit('#setup-cancel')
                    await pilot.press('escape')
                    app.open_stage('fpga'); await pilot.pause(0.1)
                    app.screen._timer.pause()
                    app.screen.query_one('#stage-detail').update('long detail\n' * 100)
                    await pilot.pause(0.1)
                    visible_exit('#stage-close')
                    self.assertGreater(app.screen.query_one('#stage-scroll').max_scroll_y, 0)
                    await pilot.press('q')
                    # Nested dialog classes are extracted only to supply pathological
                    # long review content without starting any device operation.
                    classes = inspect.getclosurevars(type(app).push_screen).nonlocals
                    confirmed = []
                    cases = (
                        classes['ConfirmScreen']('Review', 'long path\n' * 100, lambda: confirmed.append(True)),
                        classes['ManifestConfirmScreen']('Delete paths?', ['path/' + str(i) for i in range(100)], lambda: confirmed.append(True)),
                        classes['ConflictScreen']([{'source': 'a', 'target': 'a', 'kind': 'file'}] * 20, lambda: confirmed.append(True)),
                    )
                    for modal in cases:
                        app.push_screen(modal); await pilot.pause(0.1)
                        visible_exit('#confirm-no')
                        if type(modal).__name__ == 'ConflictScreen':
                            name = modal.query_one('#collision-name-0')
                            name.focus(); await pilot.press('q')
                            self.assertEqual(name.value, 'q')
                            visible_exit('#confirm-no')
                        await pilot.press('escape'); await pilot.pause(0.1)
                        self.assertIs(app.screen, app.base)
                    self.assertEqual(confirmed, [])
                    data = ('preview line\n' * 100).encode()
                    self.workbench.preview = Preview('local.txt', data=data, size=len(data))
                    app._tick(); await pilot.pause(0.1)
                    visible_exit('#preview-close')
                    self.assertIn('Q or Esc', str(app.screen.query_one('.modal-exit-hint').renderable))
                    before = self.workbench.preview.top
                    await pilot.press('pagedown'); await pilot.pause(0.1)
                    self.assertGreater(self.workbench.preview.top, before)
                    await pilot.click('#preview-close'); await pilot.pause(0.1)
                    self.assertIsNone(self.workbench.preview)
                    self.assertIs(app.screen, app.base)

    async def test_three_row_tabs_render_and_navigate_without_device_actions(self):
        for width, height in ((110, 25), (80, 24), (48, 24)):
            with self.subTest(width=width):
                app = ui.build_app(self.controller, self.workbench)
                async with app.run_test(size=(width, height)) as pilot:
                    bar = app.query_one('#tabs Tabs')
                    await pilot.pause(0.1)
                    self.assertEqual(bar.region.height, 3)
                    root = ElementTree.fromstring(app.export_screenshot())
                    labels = {node.text.strip() for node in root.iter()
                              if node.tag.rsplit('}', 1)[-1] == 'text' and node.text}
                    for name in ('Terminal', 'Files', 'Build', 'VGA'):
                        self.assertIn(name, labels)
                    with patch.object(self.controller, 'command') as command, \
                         patch.object(self.workbench, 'remote_command') as files:
                        for name in ('terminal', 'linux', 'build', 'vga'):
                            tab = app.query_one('#--content-tab-' + name)
                            self.assertEqual(tab.region.height, 3)
                            self.assertLessEqual(tab.region.right, width)
                            await pilot.click('#--content-tab-' + name)
                            await pilot.pause(0.1)
                            self.assertEqual(app.query_one('#tabs').active, name)
                            self.assertTrue(tab.has_class('-active'))
                            inactive = next(t for t in app.query('#tabs Tab') if t is not tab)
                            self.assertNotEqual(tab.styles.background, inactive.styles.background)
                        for key, name in (('1', 'terminal'), ('2', 'linux'), ('3', 'vga'), ('4', 'build')):
                            await pilot.press(key); await pilot.pause(0.1)
                            self.assertEqual(app.query_one('#tabs').active, name)
                        bar.focus()
                        await pilot.press('left'); await pilot.pause(0.1)
                        self.assertEqual(app.query_one('#tabs').active, 'linux')
                        # Selecting a pane intentionally focuses its primary control.
                        bar.focus()
                        await pilot.press('right'); await pilot.pause(0.1)
                        self.assertEqual(app.query_one('#tabs').active, 'build')
                        command.assert_not_called(); files.assert_not_called()
                    self.assertEqual(app.query_one('#status-line').region.height, 1)
                    app.action_tab('vga')
                    # Tab activation/focus and the resulting layout are separate messages.
                    # Bound the wait for both, instead of assuming one frame settles them.
                    for _ in range(20):
                        await pilot.pause(0.05)
                        if (app.query_one('#tabs').active == 'vga' and
                                app.query_one('#mirror').region.height == 32):
                            break
                    self.assertEqual(app.query_one('#tabs').active, 'vga')
                    self.assertTrue(app.query_one('#--content-tab-vga').has_class('-active'))
                    self.assertEqual(app.query_one('#mirror').region.height, 32)

    async def test_three_shared_rows_and_responsive_reachability(self):
        for width in (120, 80, 48):
            with self.subTest(width=width):
                app = ui.build_app(self.controller, self.workbench)
                async with app.run_test(size=(width, 24)) as pilot:
                    await pilot.pause(0.1)
                    self.assertEqual([app.query_one('#' + key).region.y for key in
                                      ('groups', 'status-line', 'tabs')], [0, 3, 4])
                    self.assertEqual([app.query_one('#' + key).region.height for key in
                                      ('groups', 'status-line', 'command', 'context-footer')], [3, 1, 1, 1])
                    self.assertGreaterEqual(app.query_one('#transcript').region.height, 14)
                    self.assertEqual(app.query_one('#command').region.y, 22)
                    self.assertEqual(app.query_one('#context-footer').region.y, 23)
                    self.assertEqual(app.query_one('#compat-header').region.height, 0)
                    for key in ('control', 'left', 'right'):
                        button = app.query_one('#group-' + key)
                        self.assertTrue(button.display)
                        self.assertLessEqual(button.region.x + button.region.width, width)
                    self.assertIn('TUI', str(app.query_one('#group-control').label))
                    self.assertEqual([key for key in ui.GROUP_NAV if app.query_one('#group-' + key).display],
                                     list(ui.GROUP_NAV[:{120: 7, 80: 4, 48: 1}[width]]))
                    self.assertTrue(all('\n' not in str(button.label) for button in app.query('#groups Button')))
                    self.assertNotIn('fact', str(app.query_one('#group-fpga').label).lower())
                    app.action_tab('vga'); await pilot.pause(0.3)
                    self.assertEqual(app.query_one('#vga-head').region.height, 3)
                    self.assertEqual(app.query_one('#mirror').region.width, 82)
                    self.assertEqual(app.query_one('#mirror').region.height, 32)
                    self.assertEqual(app.query_one('#vga-scroll').region.y, 10)
                    self.assertFalse(app.query_one('#command').display)

    async def test_bordered_arrows_and_long_labels_render_at_live_and_narrow_widths(self):
        for width in (110, 80, 48):
            with self.subTest(width=width):
                app = ui.build_app(self.controller, self.workbench)
                async with app.run_test(size=(width, 24)) as pilot:
                    app._timer.pause()
                    app.control.owner = 'cli-render-check'
                    app.paint(); await pilot.pause(0.1)
                    row = rendered_button_row(app)
                    self.assertIn('<', row, row)  # disabled endpoint remains legible
                    self.assertIn('>', row, row)
                    self.assertIn('CONTROL:CLI', row, row)
                    while not app.query_one('#group-settings').display:
                        await pilot.click('#group-right'); await pilot.pause(0.1)
                    self.assertIn('SETTINGS', rendered_button_row(app))
                    while not app.query_one('#group-right').disabled:
                        await pilot.click('#group-right'); await pilot.pause(0.1)
                    row = rendered_button_row(app)
                    self.assertIn('<', row, row)  # enabled left arrow
                    self.assertIn('>', row, row)  # disabled right arrow
                    self.assertIn('CONTROL:CLI', row, row)

    async def test_groups_only_inspect_and_keep_all_ten_facts_with_inline_reasons(self):
        app = self.app
        async with app.run_test(size=(80, 24)) as pilot:
            app._timer.pause()
            with patch.object(self.controller, 'command') as command, \
                 patch.object(self.workbench, 'remote_command') as files, \
                 patch.object(app, 'run_doctor') as doctor:
                seen = set()
                for group, keys in ui.GROUP_STAGES.items():
                    while not app.query_one('#group-' + group).display:
                        await pilot.click('#group-right'); await pilot.pause(0.1)
                    await pilot.click('#group-' + group)
                    self.assertEqual(type(app.screen).__name__, 'GroupScreen')
                    for key in keys:
                        seen.add(key)
                        status = app.screen.query_one('#menu-stage-' + key)
                        action = app.screen.query_one('#menu-action-' + key)
                        self.assertIn(ui.pipeline.LABELS[key], str(status.label))
                        if action.disabled:
                            self.assertIn('·', str(action.label), 'disabled reason must be visible without hover')
                    await pilot.press('tab')
                    await pilot.press('escape')
                    self.assertIs(app.screen, app.base)
                self.assertEqual(seen, set(pipeline.ORDER))
                command.assert_not_called(); files.assert_not_called(); doctor.assert_not_called()
            self.assertTrue(any(e['kind'] == 'interaction' and e['data'].get('interaction') == 'group-fpga'
                                for e in app.control.events))

    async def test_arrows_control_vga_detail_and_existing_action_routing(self):
        app = self.app
        async with app.run_test(size=(48, 24)) as pilot:
            app._timer.pause()
            self.assertTrue(app.query_one('#group-left').disabled)
            self.assertFalse(app.query_one('#group-right').disabled)
            for _ in range(4):
                await pilot.click('#group-right')
                await pilot.pause(0.1)
            self.assertEqual(app._group_offset, 4)
            await pilot.click('#group-build')
            self.assertEqual(app.screen.group, 'build')
            await pilot.press('escape')
            await pilot.click('#group-control')
            self.assertIn('TUI', str(app.screen.query_one('#group-title').renderable))
            self.assertIn('last activity', str(app.screen.query_one('#group-control-info').renderable))
            await pilot.press('escape')
            await pilot.click('#group-left'); await pilot.pause(0.1)
            app.action_tab('vga'); await pilot.pause(0.1)
            self.assertIn('keyboard off', str(app.query_one('#vga-summary').renderable))
            await pilot.click('#group-vga')
            self.assertIn('no mirror running', str(app.screen.query_one('#group-vga-detail').renderable))
            self.assertTrue(app.screen.query_one('#menu-extra-2').disabled)
            self.assertIn('Start the mirror', str(app.screen.query_one('#menu-extra-2').label))
            await pilot.press('escape')
            with patch.object(self.controller, 'command', return_value=True) as command:
                for _ in range(2):
                    await pilot.click('#group-left')
                    await pilot.pause(0.1)
                await pilot.click('#group-uart')
                await pilot.click('#menu-extra-0')  # existing Connect & sync handler
                command.assert_called_once_with('/connect')

    async def test_vga_keyboard_popup_and_button_leave_without_reentering(self):
        app = self.app
        async with app.run_test(size=(100, 40)) as pilot:
            app._timer.pause()
            self.controller.model.status.connection = 'connected'
            self.controller.model.status.mode = 'live'
            self.controller.live_controls = SimpleNamespace(active=True, exit=SimpleNamespace(is_set=lambda: False), put=lambda data: None)
            app.action_tab('vga'); await pilot.pause(0.1)
            self.assertFalse(app.query_one('#vga-keyboard').disabled)
            await pilot.click('#group-vga')
            self.assertFalse(app.screen.query_one('#menu-extra-2').disabled)
            await pilot.click('#menu-extra-2')
            await pilot.pause(0.2)
            self.assertIs(app.screen, app.base)
            self.assertTrue(app.keyboard)
            self.assertEqual(app.focused.id, 'mirror')
            await pilot.click('#vga-keyboard')
            await pilot.pause(0.2)
            self.assertFalse(app.keyboard)

    async def test_fault_is_visible_at_eighty_columns_and_arrow_marks_hidden_group(self):
        app = self.app
        async with app.run_test(size=(80, 24)) as pilot:
            app._timer.pause()
            self.controller.model.status.fault = 'serial lease uncertain: writes stopped'
            app.paint()
            await pilot.pause(0.1)
            self.assertIn('serial lease uncertain', unescape(app.export_screenshot()).replace('\xa0', ' '))
            self.assertIn('bad', app.query_one('#group-uart').classes)
            self.assertEqual('✘ UART', str(app.query_one('#group-uart').label))
            await pilot.resize_terminal(48, 24)
            await pilot.pause(0.1)
            self.controller.model.status.fault = 'Linux shell unavailable: sync needed'
            app.paint()
            await pilot.pause(0.1)
            self.assertIn('bad', app.query_one('#group-right').classes)

    async def test_nested_stage_action_reflects_cli_takeover(self):
        app = self.app
        async with app.run_test(size=(100, 40)) as pilot:
            app._timer.pause()
            await pilot.click('#group-uart')
            await pilot.click('#menu-stage-uart')
            self.assertEqual(type(app.screen).__name__, 'StageScreen')
            action = app.screen.query_one('#stage-action')
            self.assertFalse(action.disabled)
            app.control.take('attached-cli')
            app.screen.repaint()
            self.assertTrue(action.disabled)
            self.assertIn('Take control first', str(action.label))

    async def test_queued_paint_timer_skips_stopped_app_before_screen_prune(self):
        app = self.app
        async with app.run_test(size=(80, 24)):
            app._timer.pause()
            with patch.object(app, 'paint_control_availability') as repaint:
                with patch.object(app, '_running', False):
                    app.tick()
                repaint.assert_not_called()

    async def test_arrow_keyboard_navigation_reaches_every_button_without_device_action(self):
        app = self.app
        async with app.run_test(size=(48, 24)) as pilot:
            app._timer.pause()
            seen = set()
            with patch.object(self.controller, 'command') as command, \
                 patch.object(self.workbench, 'remote_command') as files, \
                 patch.object(app, 'run_doctor') as doctor:
                for offset in range(len(ui.GROUP_NAV)):
                    seen.update(key for key in ui.GROUP_NAV if app.query_one('#group-' + key).display)
                    if app.query_one('#group-right').disabled:
                        break
                    app.query_one('#group-right').focus()
                    await pilot.press('enter')
                    await pilot.pause(0.15)
                    self.assertEqual(app._group_offset, offset + 1)
                self.assertEqual(seen, set(ui.GROUP_NAV))
                self.assertTrue(app.query_one('#group-right').disabled)
                self.assertFalse(app.query_one('#group-left').disabled)
                self.assertTrue(any(e['kind'] == 'interaction' and e['data'].get('interaction') == 'group-right'
                                    for e in app.control.events))
                await pilot.click('#group-left'); await pilot.pause(0.1)
                await pilot.click('#group-left'); await pilot.pause(0.1)
                await pilot.click('#group-left'); await pilot.pause(0.1)
                await pilot.click('#group-doctor')
                await pilot.pause(0.1)
                self.assertEqual(app.screen.group, 'doctor')
                self.assertEqual(str(app.screen.query_one('#menu-extra-0').label), 'Run AI Doctor')
                self.assertEqual(str(app.screen.query_one('#menu-extra-1').label), 'Run Script Doctor')
                await pilot.press('escape')
                command.assert_not_called(); files.assert_not_called(); doctor.assert_not_called()
            await pilot.resize_terminal(120, 40)
            await pilot.pause(0.2)
            self.assertEqual(app._group_offset, 2)
            self.assertFalse(app.query_one('#group-left').disabled)
            self.assertTrue(app.query_one('#group-right').disabled)
            app.query_one('#group-quit').focus()
            await pilot.resize_terminal(48, 24)
            await pilot.pause(0.2)
            self.assertEqual(app.focused.id, 'group-right')

    async def test_action_buttons_are_three_rows_across_tabs_and_popups(self):
        app = self.app
        async with app.run_test(size=(120, 40)) as pilot:
            app._timer.pause()
            for tab, selector in (('terminal', '#groups Button'), ('linux', '#files-panes Button, #files-copy-actions Button'),
                                  ('build', '#build Button'), ('vga', '#vga-head Button')):
                app.action_tab(tab)
                await pilot.pause(0.2)
                visible = [b for b in app.query(selector) if b.display and b.region.height]
                self.assertTrue(visible, tab)
                self.assertTrue(all(b.region.height == 3 for b in visible), tab)
            await pilot.click('#group-vga')
            self.assertTrue(all(b.region.height == 3 for b in app.screen.query('Button') if b.display))
            await pilot.press('escape')
            await pilot.press('f1'); await pilot.pause(0.1)
            self.assertEqual(app.screen.query_one('#help-close').region.height, 3)
            await pilot.press('escape')
            await pilot.press('f9'); await pilot.pause(0.1)
            self.assertTrue(all(b.region.height == 3 for b in app.screen.query('#setup Button') if b.display))
            await pilot.press('escape')
            app.action_tab('linux')
            await pilot.resize_terminal(80, 24)
            await pilot.pause(0.3)
            self.assertGreaterEqual(app.query_one('#files-table').region.height, 3)
            self.assertGreater(app.query_one('#linux').max_scroll_y, 0)
            await pilot.resize_terminal(48, 24)
            await pilot.pause(0.3)
            self.assertGreaterEqual(app.query_one('#files-table').region.height, 3)
            # Exercise navigation layout independently of the fixture's busy host gate.
            app.query_one('#host-refresh').disabled = False
            app.query_one('#host-refresh').focus()
            await pilot.pause(0.1)
            self.assertEqual(app.focused.id, 'host-refresh')
            self.assertGreater(app.query_one('#host-pane .buttons').scroll_x, 0)
