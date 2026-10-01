"""Textual pilot checks for the visible two-pane Files workspace."""
import importlib.util
import os
import stat
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.nand2linux.tools import n2l_console_app as ui
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools.n2l_console_tui import Controller
from src.nand2linux.tools.n2l_workbench_ui import Workbench
from src.nand2linux.tools import n2l_workbench_wire as wire
from src.nand2linux.tools import n2l_workbench_child_wire as child_wire
from src.nand2linux.tools.n2l_files_store import HostPublicationUncertain
from src.nand2linux.tools.n2l_console_control import ControlError


# The guest-digest fields a mailbox v4 remote receipt carries beside the host SHA-256.
V4_CHECK = {'check': {'alg': 'xxh32', 'value': '0badcafe'}, 'verified_by': 'guest-xxh32'}


class Controls:
    file_ready = child_ready = file_delete = True
    file_window = 1
    def __init__(self):
        self.sent = []
    def submit_file(self, job, request):
        self.sent.append(('file', job, request))
    def submit_child(self, job, request):
        self.sent.append(('child', job, request))


@unittest.skipUnless(importlib.util.find_spec('textual'), 'Textual not installed')
class FilesWorkspaceUiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='files-workspace-ui-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'one.txt').write_bytes(b'one')
        (self.root / 'two.txt').write_bytes(b'two')
        self.history = patch.object(ui.pipeline, 'history_path', return_value=self.root / 'history.json')
        self.history.start()
        self.addCleanup(self.history.stop)
        self.controller = Controller(port='FAKE-FILES', output=str(self.root / 'output'))
        self.workbench = Workbench(self.root)
        self.app = ui.build_app(self.controller, self.workbench)

    async def test_short_files_view_keeps_rows_copy_controls_and_progress_reachable(self):
        async with self.app.run_test(size=(134, 36)) as pilot:
            self.app._timer.pause()
            self.app.action_tab('linux')
            for _ in range(30):
                self.workbench.poll()
                if self.workbench.loaded:
                    break
                await pilot.pause(0.02)
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.workbench.remote.entries = [b'guest.txt', b'second.txt']
            self.workbench.remote.listed_path = '/'
            self.app.paint()
            for width, height in ((134, 36), (120, 40), (160, 50)):
                with self.subTest(size=(width, height)):
                    await pilot.resize_terminal(width, height)
                    await pilot.pause()
                    tabs = self.app.q('#tabs').region
                    for selector in ('#host-table', '#files-table'):
                        table = self.app.q(selector)
                        self.assertGreaterEqual(table.region.height, 3, selector)
                        self.assertTrue(table.parent.content_region.contains_region(table.region), selector)
                        x, y = table.region.x + 2, table.region.y + 1
                        self.assertIs(self.app.screen.get_widget_at(x, y)[0], table)
                        await pilot.click(selector, offset=(2, 1))
                        side = 'host' if selector == '#host-table' else 'fpga'
                        self.assertTrue(self.app.workspace.checked[side])
                        self.assertFalse(self.app.workspace.checked['fpga' if side == 'host' else 'host'])
                    for selector in ('#files-copy-to-host', '#files-copy-to-fpga', '#files-up',
                                     '#copy-results', '#progress'):
                        widget = self.app.q(selector)
                        self.assertTrue(tabs.contains_region(widget.region), selector)
                        x = widget.region.x + widget.region.width // 2
                        y = widget.region.y + widget.region.height // 2
                        hit = self.app.screen.get_widget_at(x, y)[0]
                        self.assertTrue(hit is widget or widget in hit.ancestors, selector)
                    self.assertFalse(self.app.q('#command').display)
                    self.assertFalse(self.app.q('#actions').display)
                    self.assertTrue(self.app.q('#groups').display)
                    self.assertEqual(self.app.q('#status-line').region.height, 1)
            self.app.action_tab('terminal')
            await pilot.pause()
            self.assertTrue(self.app.q('#command').display)
            self.assertTrue(self.app.q('#groups').display)
            self.assertEqual(self.app.q('#context-footer').region.y, self.app.size.height - 1)
            self.assertFalse(self.app.q('#actions').display)

    async def test_copy_progress_shared_by_files_build_and_cli_during_readback(self):
        async with self.app.run_test(size=(110, 30)):
            self.app._timer.pause()
            self.workbench.attach_remote(Controls(), wire, child_wire)
            remote = self.workbench.remote
            remote.file_open = True
            state = dict(stage='upload-wait', side='host', session=self.controller.session,
                         files=[dict(relative='demo', size=33632)], index=0, receipts=[])
            self.app._copy = state
            job = dict(action='build.copy-to-fpga', state='running', _handles={},
                       _workflows={'_copy'}, progress=None)
            self.app.control.jobs['progress-test'] = job
            remote.clock = lambda: 0
            remote._progress(33632, 0, 0, 'Uploading')
            remote.clock = lambda: 2
            remote._progress(33632, 20000, 16816, 'Uploading')
            self.app.advance_copy()
            self.app.control.tracker.update_progress(job)
            self.app.refresh_files()
            self.app.refresh_build()
            message = job['progress']['message']
            self.assertIn('50%', message)
            self.assertIn('8408 B/s', message)
            self.assertIn('ETA 2.0s', message)
            self.assertEqual(str(self.app.q('#file-status').renderable), message)
            self.assertIn(message, str(self.app.q('#build-progress').renderable))
            self.assertEqual(self.app.control.snapshot('test')['files']['copy']['progress']['message'], message)
            self.assertEqual(self.app.q('#progress').progress, 16816)
            self.assertEqual(self.app.q('#build-action-progress').progress, 16816)
            # Staging telemetry can advance before the first guest ACK.
            remote.transfer = None
            remote._progress(33632, 0, 0, 'Uploading', staged=0, observed_at=3)
            remote._progress(33632, 0, 0, 'Uploading', staged=16816, observed_at=5)
            remote.clock = lambda: 5
            self.app.advance_copy()
            self.app.control.tracker.update_progress(job)
            self.app.refresh_files()
            self.app.refresh_build()
            message = job['progress']['message']
            self.assertIn('Sending 1/1: 50%', message)
            self.assertIn('B sent', message)
            self.assertNotIn('guest ack', message)
            self.assertNotIn('staged', message)
            self.assertIn('send ETA 2.0s', message)
            self.assertEqual(job['progress']['basis'], 'staged')
            self.assertEqual(job['progress']['payload']['current'], 0)
            self.assertEqual(str(self.app.q('#file-status').renderable), message)
            self.assertIn(message, str(self.app.q('#build-progress').renderable))
            self.assertEqual(self.app.control.snapshot('test')['files']['copy']['progress']['message'], message)
            # Staged upload completed, then backend starts a fresh readback at zero.
            state['stage'] = 'replace-verify-read-wait'
            remote.transfer = None
            remote._progress(33632, 0, 0, 'Downloading')
            self.app.advance_copy()
            self.app.control.tracker.update_progress(job)
            self.app.refresh_files()
            self.app.refresh_build()
            message = job['progress']['message']
            self.assertEqual(message, 'Verifying 1/1: 33632/33632 B transferred')
            self.assertEqual(str(self.app.q('#file-status').renderable), message)
            self.assertIn(message, str(self.app.q('#build-progress').renderable))
            self.assertIsNone(self.app.q('#progress').total)
            self.assertIsNone(self.app.q('#build-action-progress').total)
            self.assertEqual(job['progress']['payload']['current'], 33632)
            self.assertEqual(job['state'], 'running')
            self.app._copy = None
            self.app.control.jobs.clear()

    async def test_files_preparation_status_does_not_suggest_interrupting_upload(self):
        async with self.app.run_test(size=(134, 36)) as pilot:
            self.app._timer.pause()
            self.app._screen = {'stage': 'uploading'}
            self.app.refresh_files()
            self.assertIn('uploading helper', str(self.app.q('#file-status').renderable))
            self.app._screen = None
            self.app._files_mode = {'stage': 'syncing'}
            self.app.refresh_files()
            self.assertIn('syncing', str(self.app.q('#file-status').renderable))

    async def test_files_selected_under_setup_has_compact_layout_after_close(self):
        self.app = ui.build_app(self.controller, self.workbench, show_setup=True)
        async with self.app.run_test(size=(134, 36)) as pilot:
            self.app._timer.pause()
            self.assertIsNot(self.app.screen, self.app.base)
            # Match CLI preparation while the first-run dialog still covers
            # the base screen, including Build returning to Files.
            for pane in ('files', 'build', 'files'):
                self.app.control.invoke('view.tab', {'pane': pane})
                await pilot.pause()
            self.app.control.invoke('view.close', {})
            self.app.control.invoke('view.tab', {'pane': 'files'})
            await pilot.pause()
            self.assertIs(self.app.screen, self.app.base)
            self.assertFalse(self.app.q('#actions').display)
            self.assertFalse(self.app.q('#command').display)
            for selector in ('#host-table', '#files-table'):
                table = self.app.q(selector)
                self.assertGreaterEqual(table.region.height, 3)
                self.assertTrue(table.parent.content_region.contains_region(table.region))
            self.assertTrue(self.app.q('#tabs').region.contains_region(self.app.q('#progress').region))

            # Human dismissal uses the same lifecycle; VGA must also regain
            # its compact layout when navigation happened beneath Help.
            self.app.action_tab('terminal')
            self.app.action_help()
            await pilot.pause()
            self.app.control.invoke('view.tab', {'pane': 'vga'})
            await pilot.pause()
            await pilot.press('escape')
            await pilot.pause()
            self.assertIs(self.app.screen, self.app.base)
            self.assertFalse(self.app.q('#actions').display)
            self.assertFalse(self.app.q('#command').display)

    async def test_files_command_shortcuts_reveal_input_without_leaving_service(self):
        async with self.app.run_test(size=(134, 36)) as pilot:
            self.app._timer.pause()
            for key, prefix in (('slash', '/'), ('colon', ':')):
                self.app.action_tab('linux')
                self.app._files_mode = {'stage': 'active', 'session': self.controller.session}
                self.app._leave_files_pending = False
                await pilot.pause()
                await pilot.press(key)
                await pilot.pause()
                box = self.app.q('#command')
                self.assertTrue(box.display)
                self.assertIs(self.app.focused, box)
                self.assertEqual(box.value, prefix)
                self.assertEqual(self.app.q('#tabs').active, 'linux')
                self.assertFalse(self.app._leave_files_pending)
                self.assertEqual(self.app._files_mode['stage'], 'active')
                self.assertTrue(self.app.screen.region.contains_region(box.region))
                for selector in ('#host-table', '#files-table'):
                    table = self.app.q(selector)
                    self.assertGreaterEqual(table.region.height, 3)
                    self.assertTrue(table.parent.content_region.contains_region(table.region))
                self.assertTrue(self.app.q('#tabs').region.contains_region(self.app.q('#progress').region))
                with patch.object(self.app, 'submit_command') as submit:
                    await pilot.press('s', 't', 'a', 't', 'u', 's', 'enter')
                    submit.assert_called_once_with(prefix + 'status')
                self.app._files_mode = None
                self.app.action_tab('terminal')
                self.app.action_tab('linux')
                await pilot.pause()
                self.assertFalse(box.display)

    async def test_files_two_panes_are_visible_and_tab_entry_is_offline(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            self.app.action_tab('linux')
            for _ in range(20):
                self.workbench.poll()
                if self.workbench.loaded:
                    break
                await pilot.pause(0.02)
            self.app.paint()
            self.assertEqual(self.app.q('#tabs').active, 'linux')
            self.assertTrue(self.app.q('#host-pane').display)
            self.assertTrue(self.app.q('#fpga-pane').display)
            self.assertFalse(self.app.q('#legacy-files').display)
            self.assertIsNone(self.controller.session)
            self.assertIsNone(self.workbench.remote)
            self.assertEqual(self.app.workspace.checked, {'host': set(), 'fpga': set()})
            one = next(i for i, e in enumerate(self.workbench.entries) if e.name == 'one.txt')
            two = next(i for i, e in enumerate(self.workbench.entries) if e.name == 'two.txt')
            self.app.select_item('host', one)
            self.app.select_item('host', two)
            self.assertEqual(self.app.workspace.selected(), ('one.txt', 'two.txt'))
            self.app.paint(); self.app.paint_control_availability()
            self.assertTrue(self.app.q('#files-copy-to-fpga').disabled,
                            'disconnected copy must not look available')
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': self.controller.session}
            self.workbench.remote.entries = [b'guest.txt']
            self.workbench.remote.listed_path = '/'
            self.app.paint()
            self.app.select_item('fpga', 0)
            self.assertEqual(self.app.workspace.checked['host'], set())
            self.assertEqual(self.app.workspace.selected(), ('guest.txt',))
            self.app.paint(); self.app.paint_control_availability()
            self.assertFalse(self.app.q('#files-copy-to-host').disabled)
            self.assertTrue(self.app.q('#files-copy-to-fpga').disabled)
            self.app.action_tab('build')
            self.assertEqual(self.app.q('#tabs').active, 'build')

    async def test_files_keys_cannot_reach_hidden_send_or_compile_actions(self):
        (self.root / 'program.c').write_text('int main(void){return 0;}\n')
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            self.app.action_tab('linux')
            for _ in range(30):
                self.workbench.poll()
                if self.workbench.loaded:
                    break
                await pilot.pause(0.02)
            self.app.q('#host-table').focus()
            self.workbench.manifest = self.root / 'sdk.json'
            with patch.object(self.app, 'host_send', side_effect=AssertionError('hidden Send reached')), \
                 patch.object(self.app, 'host_compile', side_effect=AssertionError('hidden Compile reached')):
                await pilot.press('s'); await pilot.press('e')
            self.assertIsNone(self.app._send)
            self.assertIsNone(self.workbench.remote)

    async def test_collision_modal_requires_each_choice_and_applies_rename(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.app.workspace.toggle('host', 'one.txt')
            state = {'side': 'host', 'session': marker, 'stage': 'host-preflight-wait',
                     'files': [{'relative': 'one.txt', 'target': 'one.txt', 'size': 3,
                                'sha256': host.digest(b'one'), 'expected': None}],
                     'selected': ('one.txt',), 'root_existing': {'one.txt'},
                     'conflicts': [{'source': 'one.txt', 'target': 'one.txt', 'kind': 'file',
                                    'identity': (1, 2, 3, 0o100600)}],
                     'index': 0, 'receipts': [], 'source': str(self.root)}
            self.app._copy = state
            self.app._copy_review(state)
            await pilot.pause()
            screen = self.app.screen
            self.assertIn('ConflictScreen', type(screen).__name__)
            self.assertIsNotNone(screen.query_one('#collision-0-rename'))
            self.assertIsNone(screen.query_one('#collision-0').pressed_button)
            screen.query_one('#confirm-yes').press()
            await pilot.pause()
            self.assertIs(self.app.screen, screen)
            self.assertEqual(state['stage'], 'await-review')
            screen.query_one('#collision-0-rename').value = True
            screen.query_one('#collision-name-0').value = 'renamed.txt'
            screen.query_one('#confirm-yes').press()
            await pilot.pause()
            self.assertEqual(state['files'][0]['target'], 'renamed.txt')
            self.assertEqual(state['stage'], 'upload-start')

    def exact_copy_state(self):
        marker = SimpleNamespace()
        self.controller.session = marker
        self.app._files_mode = {'stage': 'active', 'session': marker}
        self.workbench.remote = None  # fresh disconnected service for each subcase
        self.workbench.attach_remote(Controls(), wire, child_wire)
        self.app.workspace.navigate('host', str(self.root))
        self.app.workspace.toggle('host', 'one.txt')
        state = dict(side='host', session=marker, stage='await-files',
                     files=[dict(relative='one.txt', target='one.txt', size=3,
                                 sha256=host.digest(b'one'), expected=None)],
                     selected=('one.txt',), directories=[], index=0, receipts=[],
                     source=str(self.root), remote=None, snapshot_paths=[])
        self.app._copy = state
        return state, self.workbench.remote

    async def test_single_copy_selects_stat_but_multi_file_and_folder_keep_list(self):
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            for kind in ('single', 'multi', 'folder'):
                state, remote = self.exact_copy_state()
                remote.entries = [b'unrelated'] * 256
                remote.listed_truncated = True
                if kind == 'multi':
                    state['selected'] += ('two.txt',)
                    state['files'].append(dict(state['files'][0], relative='two.txt'))
                elif kind == 'folder':
                    state['directories'] = ['folder']
                self.app.advance_copy()
                request = remote.controls.sent[-1][2]
                self.assertEqual(wire.Begin.parse(request.data).kind, 4 if kind == 'single' else 3)
                if kind == 'single':
                    remote.file_open = False; remote.file_pending = remote.file_steps = None
                    remote.stat_result = ui.StatAbsent('/tmp/n2l-inbox/one.txt')
                    self.app.advance_copy()
                    self.assertEqual(state['stage'], 'upload-start')

    async def test_single_existing_file_hashes_before_review_and_rename_checks_exact_name(self):
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            state, remote = self.exact_copy_state()
            self.app.advance_copy()
            remote.file_open = False; remote.file_pending = remote.file_steps = None
            path = '/tmp/n2l-inbox/one.txt'
            remote.stat_result = dict(path=path, mode=0o100600, size=3, device=1, inode=2)
            self.app.advance_copy(); self.app.advance_copy()
            self.assertEqual(state['stage'], 'host-conflict-hash-wait')
            self.assertEqual(wire.Begin.parse(remote.controls.sent[-1][2].data).kind, 2)
            remote.file_open = False; remote.file_pending = remote.file_steps = None
            remote.download = dict(guest_path=path, path=str(state['review_temp']), bytes=3,
                                   sha256=host.digest(b'old'))
            self.app.advance_copy()
            self.assertEqual(state['conflicts'][0]['identity'], (1, 2, 3, 0o100600, host.digest(b'old')))
            state['stage'] = 'await-review'
            self.app.confirm_copy_review(state, SimpleNamespace(decisions={'one.txt': ('rename', 'renamed.txt')}))
            self.assertEqual(state['stage'], 'host-rename-inspect-wait')
            self.assertEqual(wire.Begin.parse(remote.controls.sent[-1][2].data).kind, 4)
            remote.file_open = False; remote.file_pending = remote.file_steps = None
            remote.stat_result = dict(path='/tmp/n2l-inbox/renamed.txt', mode=0o100600,
                                      size=3, device=1, inode=9)
            self.app.advance_copy()
            self.assertIsNone(self.app._copy)
            self.assertIn('renamed target already exists', self.app.workspace.progress)

    async def test_single_refuses_special_stale_result_remote_change_and_cancel(self):
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            for case in ('directory', 'fifo', 'stale', 'remote', 'cancel'):
                state, remote = self.exact_copy_state()
                self.app.advance_copy()
                remote.file_open = False; remote.file_pending = remote.file_steps = None
                path = '/tmp/n2l-inbox/one.txt'
                remote.stat_result = ui.StatAbsent(path)
                if case in ('directory', 'fifo'):
                    remote.stat_result = dict(path=path, mode=0o40700 if case == 'directory' else 0o10600)
                elif case == 'stale': remote.stat_result = ui.StatAbsent(path+'wrong')
                elif case == 'remote':
                    self.workbench.remote = None
                    self.workbench.attach_remote(Controls(), wire, child_wire)
                else: state['stage'] = 'cancelling'
                self.app.advance_copy()
                self.assertIsNone(self.app._copy, case)
                self.assertEqual(len(remote.controls.sent), 1, case)

    async def test_cli_conflict_choices_use_same_pending_copy(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.app.workspace.toggle('host', 'one.txt')
            state = {'side': 'host', 'session': marker, 'stage': 'host-preflight-wait',
                     'files': [{'relative': 'one.txt', 'target': 'one.txt', 'size': 3,
                                'sha256': host.digest(b'one'), 'expected': None}],
                     'selected': ('one.txt',), 'root_existing': {'one.txt'},
                     'conflicts': [{'source': 'one.txt', 'target': 'one.txt', 'kind': 'file',
                                    'identity': (1, 2, 3, 0o100600)}],
                     'index': 0, 'receipts': [], 'source': str(self.root)}
            self.app._copy = state
            attached = self.app.control.process({'v': 1, 'op': 'attach',
                                                 'instance': self.app.control.instance})
            actor = attached['session']
            self.app.control.take(actor)
            with self.app.control.context(actor, 'files.copy-to-fpga'):
                self.app._copy_review(state)
            self.assertEqual(self.app.q('#tabs').active, 'terminal')
            token = next(iter(self.app.control.pending))
            chosen = self.app.control.invoke('files.copy-options',
                {'decisions': {'one.txt': {'choice': 'rename', 'name': 'cli.txt'}}}, actor)
            self.assertEqual(chosen['value']['choices'], 1)
            self.app.control.confirm(token, actor)
            self.assertEqual(state['files'][0]['target'], 'cli.txt')
            self.assertEqual(state['stage'], 'upload-start')

    async def test_cancelled_conflict_review_clears_copy_without_writing(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.app.workspace.toggle('host', 'one.txt')
            state = {'side': 'host', 'session': marker, 'stage': 'await-review',
                     'files': [{'relative': 'one.txt', 'target': 'one.txt', 'size': 3,
                                'sha256': host.digest(b'one'), 'expected': None}],
                     'selected': ('one.txt',), 'conflicts': [{'source': 'one.txt', 'target': 'one.txt',
                     'kind': 'file', 'identity': (1, 2, 3, stat.S_IFREG | 0o600)}],
                     'index': 0, 'receipts': [], 'source': str(self.root)}
            self.app._copy = state
            self.app._copy_review(state)
            await pilot.pause()
            self.app.screen.query_one('#confirm-no').press()
            await pilot.pause()
            self.assertIsNone(self.app._copy)
            self.assertFalse(self.app.control.pending)
            self.assertIn('cancelled', self.app.workspace.progress)

    async def test_cli_copy_fault_invalidates_only_its_collision_review(self):
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            controls = Controls()
            self.workbench.attach_remote(controls, wire, child_wire)
            attached = self.app.control.process({'v': 1, 'op': 'attach',
                                                 'instance': self.app.control.instance})
            actor = attached['session']
            self.app.control.take(actor)
            tracker = self.app.control.tracker
            key = tracker.reserve('build.copy-to-fpga', actor)
            state = {'side': 'host', 'session': marker, 'stage': 'host-preflight-wait',
                     'files': [{'relative': 'one.txt', 'target': 'one.txt', 'size': 3,
                                'sha256': host.digest(b'one'), 'expected': None}],
                     'conflicts': [{'source': 'one.txt', 'target': 'one.txt', 'kind': 'file',
                                    'identity': (1, 2, 3, stat.S_IFREG | 0o600)}],
                     'index': 0, 'receipts': [], 'source': str(self.root),
                     'remote': self.workbench.remote}
            self.app._copy = state
            tracker.current = key
            with self.app.control.context(actor, 'build.copy-to-fpga'):
                self.app._copy_review(state)
                tracker.capture(key)
            tracker.current = None
            token = next(token for token, pending in self.app.control.pending.items()
                         if pending['_job'] == key)
            other = self.app.control.add_confirmation(actor, 'files.delete', {},
                                                       lambda: None, 'unrelated preview')
            tracker.tick()
            self.assertEqual(self.app.control.jobs[key]['state'], 'awaiting_confirmation')
            self.workbench.remote = None  # Files service ends before approval.
            self.app.advance_copy()
            tracker.tick()
            job = self.app.control.jobs[key]
            self.assertIsNone(self.app._copy)
            self.assertNotIn(token, self.app.control.pending)
            self.assertIn(other, self.app.control.pending)
            self.assertEqual(job['state'], 'failed')
            self.assertIsNotNone(job['ended_at'])
            self.assertEqual(job['error'], {'code': 'operation_failed', 'message': 'Files service ended'})
            self.assertEqual(job['result']['files_copied'], 0)
            self.assertFalse(controls.sent)
            with self.assertRaisesRegex(ControlError, 'confirmation no longer belongs'):
                self.app.control.confirm(token, actor)
            audit = [event for event in self.app.control.events
                     if event['kind'] == 'confirmation-invalidated']
            self.assertEqual([(event['source'], event['caller'], event['job']) for event in audit],
                             [('system', 'system', key)])

    async def test_tui_copy_fault_dismisses_mounted_collision_review(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            tracker = self.app.control.tracker
            key = tracker.reserve('files.copy-to-fpga', 'tui')
            state = {'side': 'host', 'session': self.controller.session, 'stage': 'host-preflight-wait',
                     'files': [{'relative': 'one.txt', 'target': 'one.txt', 'size': 3,
                                'sha256': host.digest(b'one'), 'expected': None}],
                     'conflicts': [{'source': 'one.txt', 'target': 'one.txt', 'kind': 'file',
                                    'identity': (1, 2, 3, stat.S_IFREG | 0o600)}],
                     'index': 0, 'receipts': [], 'source': str(self.root)}
            self.app._copy = state
            tracker.current = key
            with self.app.control.context('tui', 'files.copy-to-fpga'):
                self.app._copy_review(state)
                tracker.capture(key)
            tracker.current = None
            await pilot.pause()
            self.assertEqual(type(self.app.screen).__name__, 'ConflictScreen')
            token = next(iter(self.app.control.pending))
            self.app.advance_copy()  # The mounted review loses its Files service.
            tracker.tick()
            await pilot.pause()
            self.assertNotEqual(type(self.app.screen).__name__, 'ConflictScreen')
            self.assertNotIn(token, self.app.control.pending)
            self.assertEqual(self.app.control.jobs[key]['state'], 'failed')

    async def test_host_to_fpga_copy_uses_verified_inbox_receipt(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            for _ in range(20):
                self.workbench.refresh() if not self.workbench.loaded and not self.workbench.busy else None
                self.workbench.poll()
                if self.workbench.loaded: break
                await pilot.pause(0.02)
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app.workspace.toggle('host', 'one.txt')
            self.app.start_copy('host')
            self.app.advance_copy()  # inspect only the exact Inbox destination
            remote = self.workbench.remote
            self.assertEqual(self.app._copy['stage'], 'host-exact-inspect-wait')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = ui.StatAbsent('/tmp/n2l-inbox/one.txt')
            self.app.advance_copy()
            self.app.advance_copy(); self.app.advance_copy()  # finish preflight, upload one checked file
            self.assertEqual(self.app._copy['stage'], 'upload-wait')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.uploaded = {'path': '/tmp/n2l-inbox/one.txt', 'sha256': host.digest(b'one'), 'bytes': 3, **V4_CHECK}
            self.app.advance_copy(); self.app.advance_copy()
            self.assertIsNone(self.app._copy)
            self.assertEqual(self.app.workspace.receipts[-1],
                             {'path': '/tmp/n2l-inbox/one.txt', 'bytes': 3, 'sha256': host.digest(b'one'),
                              'direction': 'to-fpga', **V4_CHECK})
            self.assertIn('3 verified bytes', self.app.workspace.progress)

    async def test_build_copy_reuses_inbox_engine_and_only_matching_receipt_enables_run(self):
        artifact = self.root / 'demo.elf'
        artifact.write_bytes(b'validated-elf')
        digest = host.digest(artifact.read_bytes())
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker, 'backend': 'mailbox', 'resume': False}
            self.controller.model.status.connection = 'connected'
            self.controller.model.status.mode = 'files'
            self.controller.model.status.health = 'ok'
            self.workbench.result = {'status': 'validated', 'artifact': str(artifact),
                                     'bytes': artifact.stat().st_size, 'sha256': digest}
            offered = self.app.control.invoke('build.copy-to-fpga', {})
            self.assertIsNone(self.app._copy, 'Copy waits for the guided confirmation')
            self.app.control.confirm(offered['confirmations'][0]['token'], 'tui')
            self.assertEqual(self.app._copy['origin'], 'build')
            tracker = self.app.control.tracker
            key = offered['job']
            self.app._copy['_control_job'] = key
            tracker.current = key
            tracker.lifecycle('console', 'started', 123, 'workbench', None, None)
            tracker.current = None
            self.assertEqual(self.app._copy['source'], str(self.root))
            self.assertIsNone(self.app._build_copy_receipt)
            self.app.advance_copy()  # inspect fixed Inbox destination
            remote = self.workbench.remote
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = ui.StatAbsent('/tmp/n2l-inbox/demo.elf')
            self.app.advance_copy()
            self.app.advance_copy(); self.app.advance_copy()
            self.assertEqual(self.app._copy['stage'], 'upload-wait')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.uploaded = {'path': '/tmp/n2l-inbox/demo.elf', 'sha256': digest,
                               'bytes': artifact.stat().st_size}
            self.app.advance_copy()
            self.assertEqual(self.app._copy['stage'], 'publish-identity-wait', 'one hostd stat binds the receipt')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = {'path': '/tmp/n2l-inbox/demo.elf', 'size': artifact.stat().st_size,
                                  'mode': 0o100600, 'device': 1, 'inode': 77}
            self.app.advance_copy(); self.app.advance_copy()
            self.assertIsNone(self.app._copy)
            self.assertEqual(self.app._build_copy_receipt['identity'], (77, '-rw-------', artifact.stat().st_size))
            self.assertEqual(self.app._build_copy_receipt['path'], '/tmp/n2l-inbox/demo.elf')
            self.assertEqual(self.app._build_copy_receipt['sha256'], digest)
            expected = dict(self.app.control.jobs[key]['result'])
            self.assertEqual(expected['bytes'], artifact.stat().st_size)
            tracker.lifecycle('console', 'finished', 123, 'workbench',
                              {'bytes': 126708, 'sha256': 'a' * 64}, None)
            tracker.tick()
            self.assertEqual(self.app.control.jobs[key]['result'], expected)
            self.assertNotEqual(self.app.control.jobs[key]['state'], 'succeeded', 'guided close is still required')
            self.assertFalse(self.app.build_run_ready(), 'Files must finish and checked Linux shell must return')
            artifact.write_bytes(b'changed-after-build')
            with self.assertRaisesRegex(ValueError, 'changed since validation'):
                self.app.start_build_copy()
            self.assertIsNone(self.app._copy)

    async def test_empty_host_folder_uses_checked_guest_directory_receipt(self):
        (self.root / 'empty').mkdir()
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app.workspace.toggle('host', 'empty')
            self.app.start_copy('host')
            remote = self.workbench.remote
            self.app.advance_copy()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.listed_path = '/tmp/n2l-inbox'; remote.entries = []
            self.app.advance_copy(); self.app.advance_copy(); self.app.advance_copy()
            self.assertEqual(self.app._copy['stage'], 'mkdir-wait')
            self.assertEqual(self.app._copy['pending_path'], '/tmp/n2l-inbox/empty')
            pending = self.app._copy['pending_job']
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.directory_result = {'path': '/tmp/n2l-inbox/empty', 'removed': False, 'job': pending}
            self.app.advance_copy(); self.app.advance_copy(); self.app.advance_copy()
            self.assertIsNone(self.app._copy)
            self.assertIn('Copied 0 file(s)', self.app.workspace.progress)

    async def test_over_limit_folder_is_refused_before_any_guest_request(self):
        (self.root / 'folder' / 'sub').mkdir(parents=True)
        (self.root / 'folder' / 'sub' / 'big').write_bytes(bytes(300 * 1024))
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app.workspace.toggle('host', 'folder')
            for limit, refused in ((None, True), (1024 * 1024, False)):
                with self.subTest(limit=limit):
                    controls = Controls()
                    if limit is not None:
                        controls.file_limit = limit  # a v3 session's negotiated limit
                    self.workbench.remote = None  # fresh disconnected service for each subcase
                    self.workbench.attach_remote(controls, wire, child_wire)
                    self.app.start_copy('host')
                    self.app.advance_copy()
                    if refused:
                        # v2/relay: no Inbox browse, review read or mkdir was submitted.
                        self.assertEqual(controls.sent, [])
                        self.assertIsNone(self.app._copy)
                        self.assertIn('active 256 KiB Files limit', self.app.workspace.progress)
                    else:
                        self.assertEqual(self.app._copy['stage'], 'host-preflight-wait')
                        self.assertEqual(len(controls.sent), 1)
                    self.app._copy = None

    async def test_nested_existing_file_is_reviewed_before_folder_copy(self):
        (self.root / 'folder' / 'sub').mkdir(parents=True)
        (self.root / 'folder' / 'sub' / 'x').write_bytes(b'x')
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app.workspace.toggle('host', 'folder')
            self.app.start_copy('host')
            remote = self.workbench.remote
            self.app.advance_copy()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.listed_path = '/tmp/n2l-inbox'; remote.entries = [b'folder']
            self.app.advance_copy(); self.app.advance_copy()
            for relative, entries in [('folder', [b'sub']), ('folder/sub', [b'x'])]:
                remote.file_open = False; remote.file_steps = remote.file_pending = None
                remote.stat_result = {'path': '/tmp/n2l-inbox/' + relative, 'size': 0,
                                      'mode': stat.S_IFDIR | 0o700, 'device': 1, 'inode': len(relative)}
                self.app.advance_copy()
                remote.file_open = False; remote.file_steps = remote.file_pending = None
                remote.listed_path = '/tmp/n2l-inbox/' + relative; remote.entries = entries
                self.app.advance_copy(); self.app.advance_copy()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = {'path': '/tmp/n2l-inbox/folder/sub/x', 'size': 1,
                                  'mode': stat.S_IFREG | 0o600, 'device': 1, 'inode': 99}
            self.app.advance_copy(); self.app.advance_copy()
            temporary = self.app._copy['review_temp']
            temporary.write_bytes(b'x')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.download = {'guest_path': '/tmp/n2l-inbox/folder/sub/x', 'path': str(temporary),
                               'bytes': 1, 'sha256': host.digest(b'x')}
            self.app.advance_copy(); self.app.advance_copy()
            await pilot.pause()
            self.assertEqual([entry['source'] for entry in self.app._copy['conflicts']], ['folder/sub/x'])
            self.assertEqual(self.app._copy['stage'], 'await-review')
            self.assertIn('folder/sub/x', self.app.screen.detail)
            self.app.screen.query_one('#collision-0-rename').value = True
            self.app.screen.query_one('#collision-name-0').value = 'renamed'
            self.app.screen.query_one('#confirm-yes').press()
            await pilot.pause()
            self.assertEqual(self.app._copy['files'][0]['target'], 'folder/sub/renamed')
            self.assertEqual(self.app._copy['stage'], 'mkdir-start')

    async def test_fpga_to_host_copy_installs_only_after_matching_download(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app._files_rows = ['guest.txt']
            self.workbench.remote.listed_path = '/'
            self.app.workspace.toggle('fpga', 'guest.txt')
            self.app.start_copy('fpga')
            remote = self.workbench.remote
            self.app.advance_copy()  # inspect selected source
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = {'path': '/guest.txt', 'size': 4, 'mode': stat.S_IFREG | 0o600,
                                  'device': 1, 'inode': 2}
            self.app.advance_copy(); self.app.advance_copy(); self.app.advance_copy()
            self.assertEqual(self.app._copy['stage'], 'guest-snapshot-wait')
            temporary = self.app._copy['pending_temp']
            temporary.write_bytes(b'data')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.download = {'guest_path': '/guest.txt', 'path': str(temporary),
                               'bytes': 4, 'sha256': host.digest(b'data'), **V4_CHECK}
            for _ in range(7):
                self.app.advance_copy()
            self.assertEqual((self.root / 'guest.txt').read_bytes(), b'data')
            receipt = self.app.workspace.receipts[-1]
            self.assertEqual((receipt['direction'], receipt['sha256']), ('to-host', host.digest(b'data')))
            self.assertEqual({k: receipt[k] for k in V4_CHECK}, V4_CHECK)

    async def test_changed_frozen_fpga_snapshot_never_installs(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app.workspace.toggle('fpga', 'guest.txt')
            self.workbench.remote.listed_path = '/'
            self.app.start_copy('fpga')
            remote = self.workbench.remote
            self.app.advance_copy()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = {'path': '/guest.txt', 'size': 4, 'mode': stat.S_IFREG | 0o600,
                                  'device': 1, 'inode': 2}
            for _ in range(3):
                self.app.advance_copy()
            temporary = self.app._copy['pending_temp']
            temporary.write_bytes(b'data')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.download = {'guest_path': '/guest.txt', 'path': str(temporary),
                               'bytes': 4, 'sha256': host.digest(b'data')}
            self.app.advance_copy()
            temporary.write_bytes(b'evil')
            for _ in range(6):
                self.app.advance_copy()
            self.assertIsNone(self.app._copy)
            self.assertFalse((self.root / 'guest.txt').exists())
            self.assertIn('frozen FPGA snapshot changed', self.app.workspace.progress)

    async def test_empty_fpga_folder_is_created_in_dropbox(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app.workspace.toggle('fpga', 'empty')
            self.workbench.remote.listed_path = '/'
            self.app.start_copy('fpga')
            remote = self.workbench.remote
            self.app.advance_copy()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = {'path': '/empty', 'size': 0, 'mode': stat.S_IFDIR | 0o700,
                                  'device': 1, 'inode': 2}
            self.app.advance_copy()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.listed_path = '/empty'; remote.listed_truncated = False; remote.entries = []
            for _ in range(6):
                self.app.advance_copy()
            self.assertIsNone(self.app._copy)
            self.assertTrue((self.root / 'empty').is_dir())

    async def _copy_guest_folder_into_host(self, payloads, *, change_after=None,
                                           cleanup_fault_at=None):
        """Drive the actual Files folder manifest/snapshot/install states with a fake guest."""
        marker = SimpleNamespace()
        self.controller.session = marker
        self.workbench.attach_remote(Controls(), wire, child_wire)
        self.app._files_mode = {'stage': 'active', 'session': marker}
        self.app._files_rows = ['folder']
        remote = self.workbench.remote
        remote.listed_path = '/'
        self.app.workspace.toggle('fpga', 'folder')
        self.app.start_copy('fpga')
        key = self.app.control.tracker.reserve('files.copy-to-host', 'tui')
        self.app._copy['_control_job'] = key
        listings = {'/folder': [b'nested'],
                    '/folder/nested': [name.encode() for name in payloads]}
        changed = False
        for _ in range(100):
            state = self.app._copy
            if state is None:
                break
            stage = state['stage']
            remote.file_open = False
            remote.file_steps = remote.file_pending = None
            if stage == 'inspect-wait':
                _, path = state['inspecting']
                data = payloads.get(path.rsplit('/', 1)[-1])
                remote.stat_result = {'path': path, 'size': len(data) if data is not None else 0,
                                      'mode': (stat.S_IFREG | 0o600) if data is not None else (stat.S_IFDIR | 0o700),
                                      'device': 1, 'inode': 10}
            elif stage == 'guest-list-wait':
                _, path = state['inspecting']
                remote.listed_path = path
                remote.listed_truncated = False
                remote.entries = listings[path]
            elif stage == 'guest-snapshot-wait':
                item = state['files'][state['index']]
                data = payloads[item['relative'].rsplit('/', 1)[-1]]
                state['pending_temp'].write_bytes(data)
                remote.download = {'guest_path': item['path'], 'path': str(state['pending_temp']),
                                   'bytes': len(data), 'sha256': host.digest(data)}
            elif stage == 'download-start' and change_after is not None and state['index'] == change_after and not changed:
                changed = True
                folder = self.root / 'folder' / 'nested'
                (folder / 'external').write_bytes(b'external')
                reviewed = state['host_dir_identity']['folder/nested']
                os.utime(folder, ns=(reviewed[3] + 1_000_000_000, reviewed[3] + 1_000_000_000))
            if stage == 'download-start' and state['index'] == cleanup_fault_at:
                snapshot = state['files'][state['index']]['snapshot_path']
                real_unlink = Path.unlink
                faulted = False
                def fail_one_cleanup(path, *args, **kwargs):
                    nonlocal faulted
                    if path == snapshot and not faulted:
                        faulted = True
                        raise OSError('injected snapshot cleanup failure')
                    return real_unlink(path, *args, **kwargs)
                with patch.object(Path, 'unlink', new=fail_one_cleanup):
                    self.app.advance_copy()
            else:
                self.app.advance_copy()
        else:
            self.fail('reverse folder Copy did not reach a terminal state')
        return self.app.control.jobs[key]

    async def test_reverse_folder_copy_merges_nested_files_and_tracks_own_changes(self):
        (self.root / 'folder').mkdir()
        (self.root / 'folder' / 'keep').write_bytes(b'keep')
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            job = await self._copy_guest_folder_into_host({'a': b'aaa', 'b': b'bbbb'})
            self.assertIsNone(job['error'])
            self.assertEqual(job['result']['files_copied'], 2)
            self.assertEqual(job['result']['bytes'], 7)
            self.assertEqual((self.root / 'folder' / 'nested' / 'a').read_bytes(), b'aaa')
            self.assertEqual((self.root / 'folder' / 'nested' / 'b').read_bytes(), b'bbbb')
            self.assertEqual((self.root / 'folder' / 'keep').read_bytes(), b'keep')
            self.assertEqual([r['path'] for r in self.app.workspace.receipts[-2:]],
                             ['folder/nested/a', 'folder/nested/b'])

    async def test_reverse_folder_failure_retains_only_completed_file_receipts(self):
        (self.root / 'folder').mkdir()
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            job = await self._copy_guest_folder_into_host({'a': b'aaa', 'b': b'bbbb', 'c': b'ccccc'},
                                                          change_after=2)
            self.assertEqual(job['result']['files_copied'], 2)
            self.assertEqual(job['result']['bytes'], 7)
            self.assertEqual(job['error']['code'], 'operation_failed')
            self.assertIn('destination folder changed', self.app.workspace.progress)
            self.assertEqual([r['path'] for r in self.app.workspace.receipts[-2:]],
                             ['folder/nested/a', 'folder/nested/b'])
            self.assertFalse((self.root / 'folder' / 'nested' / 'c').exists())
            self.assertTrue((self.root / 'folder' / 'nested' / 'external').exists())

    async def test_reverse_folder_cleanup_failure_keeps_published_receipt(self):
        (self.root / 'folder').mkdir()
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            job = await self._copy_guest_folder_into_host({'a': b'aaa', 'b': b'bbbb'},
                                                           cleanup_fault_at=0)
            self.assertEqual(job['error']['code'], 'operation_failed')
            self.assertIn('injected snapshot cleanup failure', job['error']['message'])
            self.assertEqual(job['result']['files_copied'], 1)
            self.assertEqual(job['result']['bytes'], 3)
            self.assertEqual([r['path'] for r in self.app.workspace.receipts[-1:]],
                             ['folder/nested/a'])
            self.assertEqual((self.root / 'folder' / 'nested' / 'a').read_bytes(), b'aaa')
            self.assertFalse((self.root / 'folder' / 'nested' / 'b').exists())

    async def test_checked_host_preview_uses_bounded_workbench_viewer(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            self.app.action_tab('linux')
            for _ in range(30):
                self.workbench.poll()
                if self.workbench.loaded:
                    break
                await pilot.pause(0.02)
            self.app.workspace.toggle('host', 'one.txt')
            self.app.preview_checked()
            self.assertIsNotNone(self.workbench.preview)
            for _ in range(30):
                self.workbench.poll()
                if not self.workbench.busy:
                    break
                await pilot.pause(0.02)
            self.assertIn('one', '\n'.join(self.workbench.preview.lines(10, 80)))

    async def test_checked_fpga_preview_needs_matching_read_receipt(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app.workspace.toggle('fpga', 'guest.txt')
            self.workbench.remote.listed_path = '/'
            self.app.preview_checked()
            state = self.app._preview_guest
            self.assertEqual(state['path'], '/guest.txt')
            self.assertIsNone(self.workbench.preview)
            remote = self.workbench.remote
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = {'path': '/guest.txt', 'size': 4, 'mode': stat.S_IFREG | 0o600,
                                  'device': 1, 'inode': 2}
            self.app.advance_guest_preview()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.download = {'guest_path': '/wrong', 'path': str(state['temporary']),
                               'bytes': 4, 'sha256': host.digest(b'data')}
            self.app.advance_guest_preview()
            self.assertIsNone(self.workbench.preview)
            self.assertIn('did not verify', self.app.last_error)

    async def test_exact_host_folder_delete_requires_confirmation(self):
        (self.root / 'folder').mkdir()
        (self.root / 'folder' / 'x').write_bytes(b'x')
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            for _ in range(20):
                self.workbench.refresh() if not self.workbench.loaded and not self.workbench.busy else None
                self.workbench.poll()
                if self.workbench.loaded: break
                await pilot.pause(0.02)
            self.app.workspace.toggle('host', 'folder')
            self.app.delete_checked()
            await pilot.pause()
            self.assertTrue((self.root / 'folder' / 'x').exists())
            self.assertIn('folder/x', self.app.screen.detail)
            self.app.screen.query_one('#confirm-yes').press()
            await pilot.pause()
            self.assertFalse((self.root / 'folder').exists())

    async def test_exact_fpga_delete_rechecks_and_requires_receipt(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            self.app._build_copy_receipt = {'session': marker, 'path': '/tmp/n2l-inbox/demo.elf',
                                            'bytes': 4, 'sha256': 'a' * 64}
            self.app.workspace.toggle('fpga', 'guest.txt')
            self.workbench.remote.listed_path = '/'
            remote = self.workbench.remote
            info = {'path': '/guest.txt', 'size': 4, 'mode': stat.S_IFREG | 0o600,
                    'device': 1, 'inode': 2}
            self.app.delete_checked()
            self.app.advance_delete()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = info
            self.app.advance_delete(); self.app.advance_delete()
            await pilot.pause()
            self.assertIn('/guest.txt', self.app.screen.detail)
            self.app.screen.query_one('#confirm-yes').press()
            await pilot.pause()
            self.assertIsNotNone(self.app._build_copy_receipt)
            self.app.advance_delete()
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = info
            self.app.advance_delete()
            self.assertEqual(self.app._delete['stage'], 'delete-wait')
            self.assertIsNone(self.app._build_copy_receipt)
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.deleted = {'path': '/guest.txt', 'job': self.app._delete['pending_job']}
            self.app.advance_delete(); self.app.advance_delete(); self.app.advance_delete()
            self.assertIsNone(self.app._delete)
            self.assertIn('Deleted 1', self.app.workspace.progress)

    async def test_legacy_guest_delete_admission_invalidates_copied_run(self):
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            self.app._build_copy_receipt = {'session': object(), 'path': '/tmp/n2l-inbox/demo.elf',
                                            'bytes': 4, 'sha256': 'b' * 64}
            with patch.object(self.workbench, 'remote_command') as send:
                self.app.guest_command('delete-guest /tmp/n2l-inbox/demo.elf')
                send.assert_called_once_with('delete-guest /tmp/n2l-inbox/demo.elf')
            self.assertIsNone(self.app._build_copy_receipt)

    async def test_typed_fpga_path_invalidates_checked_listing(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            remote = self.workbench.remote
            remote.listed_path = '/'
            remote.entries = [b'same']
            self.app.refresh_files()
            self.app.select_item('fpga', 0)
            self.assertEqual(self.app.workspace.selected(), ('same',))
            self.app.q('#fs-path').value = '/etc'
            await pilot.pause()
            self.assertEqual(self.app.workspace.selected(), ())
            self.assertEqual(self.app._files_rows, [])
            self.app.start_copy('fpga')
            self.assertIsNone(self.app._copy)

    async def test_fpga_preview_refuses_special_file_before_read(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._files_mode = {'stage': 'active', 'session': marker}
            remote = self.workbench.remote
            remote.listed_path = '/'
            self.app.workspace.toggle('fpga', 'tty')
            self.app.preview_checked()
            self.assertEqual(self.app._preview_guest['stage'], 'inspect')
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = {'path': '/tty', 'size': 0, 'mode': stat.S_IFCHR | 0o600,
                                  'device': 1, 'inode': 2}
            self.app.advance_guest_preview()
            self.assertIsNone(self.app._preview_guest)
            self.assertIn('regular FPGA file', self.app.last_error)
            self.assertIsNone(remote.download)

    async def test_cancel_during_replace_waits_for_child_outcome(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            key = self.app.control.tracker.reserve('files.copy-to-fpga', 'tui')
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            remote = self.workbench.remote
            state = {'session': marker, 'stage': 'replace-run-wait', 'side': 'host',
                     'receipts': [], 'files': [], 'snapshot_paths': [],
                     'pending_path': '/tmp/n2l-inbox/one.txt',
                     'pending_stage': '/tmp/n2l-inbox/.n2l-stage-test',
                     '_control_job': key}
            self.app._copy = state
            remote.child_state = child_wire.State.RUNNING
            self.app.cancel_copy()
            self.assertIs(self.app._copy, state)
            self.assertEqual(state['stage'], 'cancel-child')
            self.app.advance_copy()
            self.assertTrue(state['child_cancel_sent'])
            self.assertIs(self.app._copy, state)
            self.assertEqual(remote.child_pending.operation, child_wire.Operation.CLEANUP)
            remote.child_steps = remote.child_pending = None
            remote.child_state = None
            remote.child_status = 'EXIT status 1'
            self.app.control.tracker.current = key
            self.app.advance_copy()
            self.app.control.tracker.current = None
            self.assertIsNone(self.app._copy)
            self.assertIn('uncertain', self.app.workspace.progress)
            self.assertEqual(self.app.control.jobs[key]['error']['code'], 'unresolved')
            self.assertEqual(self.app._guest_uncertain['path'], '/tmp/n2l-inbox/one.txt')
            self.app.start_copy('host')
            self.assertIn('outcome uncertain', self.app.last_error)

    async def test_fpga_file_to_host_folder_requires_collision_review(self):
        (self.root / 'guest.txt').mkdir()
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            state = {'session': marker, 'side': 'fpga', 'stage': 'guest-preflight',
                     'files': [{'relative': 'guest.txt', 'size': 3,
                                'sha256': host.digest(b'abc')}],
                     'directories': [], 'receipts': [], 'snapshot_paths': [],
                     'selected': ('guest.txt',), 'source': '/', 'index': 0}
            self.app._copy = state
            self.app.advance_copy()
            await pilot.pause()
            self.assertEqual(state['stage'], 'await-review')
            self.assertEqual(state['conflicts'][0]['kind'], 'folder')
            self.assertIn('ConflictScreen', type(self.app.screen).__name__)
            self.assertFalse((self.root / 'guest.txt').is_file())

    async def test_large_host_target_allows_rename_or_skip_review(self):
        (self.root / 'guest.txt').write_bytes(b'x' * (256 * 1024 + 1))
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.app._copy = {'session': marker, 'side': 'fpga', 'stage': 'guest-preflight',
                              'files': [{'relative': 'guest.txt', 'size': 3,
                                         'sha256': host.digest(b'abc')}],
                              'directories': [], 'receipts': [], 'snapshot_paths': [],
                              'selected': ('guest.txt',), 'source': '/', 'index': 0}
            self.app.advance_copy()
            await pilot.pause()
            self.assertEqual(self.app._copy['stage'], 'await-review')
            self.assertEqual(self.app._copy['conflicts'][0]['kind'], 'large file')
            self.assertEqual(len(list(self.app.screen.query('#collision-0-replace'))), 0)

    async def test_v3_session_reviews_host_target_up_to_its_limit_for_replace(self):
        (self.root / 'guest.txt').write_bytes(b'x' * (256 * 1024 + 1))
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            controls = Controls()
            controls.file_limit = 1024 * 1024  # a v3 session's negotiated limit
            self.workbench.attach_remote(controls, wire, child_wire)
            self.app._copy = {'session': marker, 'side': 'fpga', 'stage': 'guest-preflight',
                              'files': [{'relative': 'guest.txt', 'size': 3,
                                         'sha256': host.digest(b'abc')}],
                              'directories': [], 'receipts': [], 'snapshot_paths': [],
                              'selected': ('guest.txt',), 'source': '/', 'index': 0}
            self.app.advance_copy()
            await pilot.pause()
            self.assertEqual(self.app._copy['stage'], 'await-review')
            self.assertEqual(self.app._copy['conflicts'][0]['kind'], 'file')
            self.assertEqual(len(list(self.app.screen.query('#collision-0-replace'))), 1)

    async def test_large_fpga_target_allows_rename_or_skip_review(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            remote = self.workbench.remote
            self.app._copy = {'session': marker, 'side': 'host',
                              'stage': 'host-conflict-inspect-wait',
                              'files': [{'relative': 'one.txt', 'target': 'one.txt',
                                         'size': 3, 'sha256': host.digest(b'one')}],
                              'directories': [], 'receipts': [], 'snapshot_paths': [],
                              'selected': ('one.txt',), 'source': str(self.root),
                              'index': 0, 'inspecting': 'one.txt',
                              'conflicts': [], 'conflict_queue': []}
            remote.stat_result = {'path': '/tmp/n2l-inbox/one.txt',
                                  'size': 256 * 1024 + 1, 'mode': stat.S_IFREG | 0o600,
                                  'device': 1, 'inode': 2}
            self.app.advance_copy()
            self.app.advance_copy()
            await pilot.pause()
            self.assertEqual(self.app._copy['stage'], 'await-review')
            self.assertEqual(self.app._copy['conflicts'][0]['kind'], 'large file')
            self.assertEqual(len(list(self.app.screen.query('#collision-0-replace'))), 0)

    async def test_host_publication_uncertainty_is_unresolved_and_blocks_reuse(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            key = self.app.control.tracker.reserve('files.copy-to-host', 'tui')
            self.app._copy = {'side': 'fpga', 'receipts': [], 'files': [],
                              'snapshot_paths': [], '_control_job': key}
            self.app.control.tracker.current = key
            self.app._copy_fail(HostPublicationUncertain('directory fsync failed'))
            self.app.control.tracker.current = None
            self.assertEqual(self.app.control.jobs[key]['error']['code'], 'unresolved')
            self.assertTrue(self.app._host_uncertain)
            self.app.start_copy('host')
            self.assertIn('outcome uncertain', self.app.last_error)

    async def test_replace_after_child_success_needs_verified_readback(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            key = self.app.control.tracker.reserve('files.copy-to-fpga', 'tui')
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            remote = self.workbench.remote
            self.app._copy = {'session': marker, 'side': 'host',
                              'stage': 'replace-verify-stat-wait',
                              'pending_path': '/tmp/n2l-inbox/one.txt',
                              'pending_stage': '/tmp/n2l-inbox/.n2l-stage-test',
                              'files': [{'relative': 'one.txt', 'size': 3}],
                              'index': 0, 'receipts': [], 'snapshot_paths': [],
                              '_control_job': key}
            remote.stat_result = {'path': '/tmp/n2l-inbox/one.txt',
                                  'mode': stat.S_IFREG | 0o600, 'size': 4}
            self.app.control.tracker.current = key
            self.app.advance_copy()
            self.app.control.tracker.current = None
            self.assertIsNone(self.app._copy)
            self.assertEqual(self.app.control.jobs[key]['error']['code'], 'unresolved')
            self.assertEqual(self.app._guest_uncertain['path'], '/tmp/n2l-inbox/one.txt')

    async def test_verified_replace_readback_receipt_carries_the_guest_digest(self):
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            marker = SimpleNamespace()
            self.controller.session = marker
            self.workbench.attach_remote(Controls(), wire, child_wire)
            remote = self.workbench.remote
            readback = self.root / 'readback'
            readback.write_bytes(b'one')
            state = {'session': marker, 'side': 'host', 'stage': 'replace-verify-read-wait',
                     'pending_path': '/tmp/n2l-inbox/one.txt', 'pending_stage': '/tmp/n2l-inbox/.n2l-stage-test',
                     'files': [{'relative': 'one.txt', 'size': 3, 'sha256': host.digest(b'one')}],
                     'index': 0, 'receipts': [], 'snapshot_paths': [], 'verify_temp': readback,
                     'replace_identity': (7, '-rw-------', 3)}
            self.app._copy = state
            remote.file_open = False
            remote.download = {'guest_path': '/tmp/n2l-inbox/one.txt', 'path': str(readback), 'bytes': 3,
                               'sha256': host.digest(b'one'), **V4_CHECK}
            self.app.advance_copy()
            self.assertEqual(state['receipts'], [{'path': '/tmp/n2l-inbox/one.txt', 'bytes': 3,
                                                  'sha256': host.digest(b'one'), 'direction': 'to-fpga',
                                                  'replaced': True, 'identity': (7, '-rw-------', 3), **V4_CHECK}])
            self.assertFalse(readback.exists())
            self.app._copy = None

    async def test_oversize_host_delete_keeps_tui_responsive(self):
        with (self.root / 'huge').open('wb') as stream:
            stream.truncate(1 << 30)
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            self.app.workspace.toggle('host', 'huge')
            self.app.delete_checked()
            await pilot.pause()
            self.assertIn('4 MiB review bound', self.app.last_error)
            self.assertEqual(self.app.workspace.selected(), ('huge',))
