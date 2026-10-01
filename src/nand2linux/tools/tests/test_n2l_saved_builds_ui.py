"""Headless saved Sources/Ready UI and attached finite actions; no live device."""
import asyncio
import threading
import time
import unittest
from unittest.mock import patch
from . import test_n2l_console_control as attached
from . import test_n2l_saved_builds as fixtures
from .. import n2l_workbench as host
from ..n2l_workbench_remote import StatAbsent
from ..n2l_workbench_ui import Workbench


class SavedUITests(unittest.IsolatedAsyncioTestCase):
    cli = attached.AttachedTests.cli

    async def asyncSetUp(self):
        await attached.AttachedTests.asyncSetUp(self)
        fixture = fixtures.SavedTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.store, self.identifier, self.result = fixture.save()
        self.workbench.saved_store = self.store
        self.workbench.manifest = fixture.manifest

    async def wait_saved(self):
        for _ in range(400):
            self.app.control.tracker.tick()
            if not self.workbench.saved_pending:
                return
            await asyncio.sleep(.01)
        self.fail('background validation did not finish')

    def active_mailbox(self):
        """Model an existing healthy Files worker, including its checked handback."""
        from types import SimpleNamespace
        from .test_n2l_files_workspace_ui import Controls
        from .. import n2l_workbench_wire as wire, n2l_workbench_child_wire as child_wire
        c = self.controller
        c.model.status.connection = 'connected'
        c.model.status.mode = 'files'
        c.model.status.health = 'ok'
        c.session = SimpleNamespace(status=c.model.status)
        controls = Controls()
        controls.exit, controls.active = threading.Event(), True
        c.live_controls = controls
        c.thread = object()  # Existing worker remains busy until its receipt below.
        c.operation_id = 101
        self.addCleanup(setattr, c, 'thread', None)
        self.addCleanup(setattr, c, 'session', None)
        self.workbench.attach_remote(controls, wire, child_wire)
        self.app._files_mode = dict(stage='active', session=c.session, backend='mailbox',
                                   resume=False, relay_controls=controls, started=time.monotonic())
        return controls

    async def approve_copy(self, request, actor='tui'):
        await self.wait_saved()
        self.assertIsNone(self.app._copy, 'validation alone does not authorize Copy')
        tokens = [token for token, plan in self.app.control.pending.items()
                  if plan.get('_job') == request['job']]
        self.assertEqual(len(tokens), 1)
        self.app.control.confirm(tokens[0], actor)
        await self.wait_saved()
        self.assertEqual(self.app._copy['_control_job'], request['job'])

    def finish_guided_files(self, key):
        """Consume modeled worker completion through real close/job checks."""
        c, tracker = self.controller, self.app.control.tracker
        job = self.app.control.jobs[key]
        for _ in range(5):
            self.app.advance_guided()
            self.app.advance_copy()
            tracker.tick()
            if self.app._files_mode['stage'] == 'returning':
                break
        self.assertEqual(self.app._files_mode['stage'], 'returning')
        self.assertTrue(c.live_controls.exit.is_set())
        self.assertNotIn(job['state'], ('succeeded', 'failed', 'cancelled', 'unresolved'),
                         'checked Files closure is still outstanding')
        c.thread = None
        c.model.status.mode = 'linux'
        c.results['mailbox-files'] = dict(result={'released': True}, error=None, at=time.monotonic())
        c.lifecycle('finished', c.operation_id, 'mailbox-files', {'released': True}, None)
        self.app.advance_files_mode()
        tracker.tick()
        self.app.advance_guided()
        tracker.tick()
        self.assertIsNone(self.app._files_mode)
        self.assertIsNone(self.app._guided)

    async def test_build_focus_and_visible_shortcuts_without_hidden_footer(self):
        from textual.widgets import Footer
        async with self.app.run_test(size=(110, 25)) as pilot:
            self.app._timer.pause()
            self.app.action_tab('build')
            await pilot.pause()
            self.assertEqual(self.app.focused.id, 'build-browser')
            self.assertEqual(len(self.app.query(Footer)), 0)
            shortcuts = self.app.q('#context-footer')
            self.assertTrue(shortcuts.display)
            self.assertIn('Build:', str(shortcuts.renderable))

            self.workbench.build_view = 'ready'
            self.app.focus_primary('build')
            await pilot.pause()
            self.assertEqual(self.app.focused.id, 'build-browser')

            self.workbench.saved_pending = True
            self.app.focus_primary('build')
            await pilot.pause()
            self.assertEqual(self.app.focused.id, 'build-sources')

            self.app.control.take('CLI-1')
            for _ in range(10):
                self.app.screen.refresh_bindings()
            await pilot.pause()
            self.assertEqual(len(self.app.query(Footer)), 0)
            self.assertEqual(self.app.focused.id, 'build-sources')

    async def test_ready_empty_label_and_copy_progress_replace_finished_validation(self):
        from .test_n2l_files_workspace_ui import Controls
        from .. import n2l_workbench_wire as wire, n2l_workbench_child_wire as child_wire
        async with self.app.run_test(size=(110, 25)):
            self.app._timer.pause()
            self.workbench.build_view = 'ready'
            self.app.refresh_build()
            self.assertIn('Select a C source or executable', str(self.app.q('#build-card').renderable))
            self.workbench.saved_pending = True
            self.workbench.build_message = 'Validation pending…'
            self.app.refresh_build()
            self.assertIn('Validation pending…', str(self.app.q('#build-progress').renderable))
            self.workbench.saved_pending = False
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.workbench.remote.file_status = 'Uploading 128/512 bytes acknowledged by guest'
            self.workbench.result = self.result
            self.app._copy = {'origin': 'build', 'stage': 'upload-wait',
                              'files': [{'relative': 'hello', 'size': 512}], 'index': 0}
            self.workbench.remote.transfer = dict(verb='Uploading', total=512,
                                                   sent=128, acknowledged=128)
            self.app.workspace.progress = 'Copying 1/1: hello → FPGA Inbox'
            self.app.refresh_build()
            shown = str(self.app.q('#build-progress').renderable)
            self.assertIn('Copying 1/1', shown)
            self.assertIn('25% · 128/512 B', shown)
            self.assertNotIn('Uploading', shown)
            self.assertNotIn('estimate', shown.lower())
            self.assertNotIn('Validation pending', shown)

    async def test_successful_saved_validation_clears_pending_message(self):
        async with self.app.run_test(size=(110, 25)):
            self.app._timer.pause()
            self.app.saved_job('saved-validation', lambda cancelled: True, lambda value: None)
            await self.wait_saved()
            self.assertEqual(self.workbench.build_message, 'Validation complete.')

    async def test_restart_selection_views_and_refusal_preserves_previous(self):
        from textual.widgets import Button, DataTable
        async with self.app.run_test(size=(110, 25)) as pilot:
            self.app.action_tab('build')
            self.app.control.invoke('build.ready', {})
            await self.wait_saved()
            await pilot.pause()
            table = self.app.q('#build-browser', DataTable)
            self.assertEqual(table.row_count, 1)
            for size in ((110, 25), (48, 24)):
                await pilot.resize_terminal(*size)
                await pilot.pause()
                self.assertGreaterEqual(table.region.width, size[0] - 6)
                self.assertGreaterEqual(table.region.height, 10)
                self.assertGreaterEqual(self.app.q('#build-card').region.y, table.region.bottom)
                for name in ('build-ready', 'build-sources'):
                    self.assertEqual(self.app.q('#' + name, Button).region.height, 3)
            table.focus()
            await pilot.press('enter')
            await self.wait_saved()
            self.assertEqual(self.workbench.result['sha256'], self.result['sha256'])
            self.assertEqual(self.workbench.selected_file.parent, self.store.ready)
            self.assertIsNone(self.app._build_copy_receipt)
            self.assertIsNone(self.workbench.saved_id)
            selected_result = self.workbench.result
            self.assertIn('unavailable', self.app.build_info()['copy_estimate'])
            self.app._build_copy_receipt = {'path': 'prior', 'session': None}
            previous_revision = self.workbench.source_revision
            self.app.control.invoke('build.select-saved', {'id': 'b'*32})
            await self.wait_saved()
            self.assertEqual(self.workbench.result, selected_result)
            self.assertEqual(self.workbench.source_revision, previous_revision)
            self.assertEqual(self.app._build_copy_receipt['path'], 'prior')
            self.app.control.invoke('build.sources', {})
            await pilot.pause()
            self.assertTrue(self.app.q('#build-browser').display)
            self.assertTrue(table.display)
            restarted = Workbench(self.root, self.fixture.manifest)
            restarted.saved_store = self.store
            self.assertIsNone(restarted.result)
            self.assertIsNone(restarted.saved_id)
            self.assertEqual(await asyncio.to_thread(self.store.validate, self.identifier, restarted.manifest), self.result)
            self.assertEqual(self.opened, [])

    async def test_cli_jobs_off_thread_cancel_and_stale_precopy(self):
        async with self.app.run_test(size=(110, 25)) as pilot:
            await self.cli('take-control')
            refreshed = await self.cli('action', 'build.saved-refresh')
            job = (await self.cli('job', refreshed['result']['job'], '--wait'))['result']
            self.assertEqual(job['state'], 'succeeded')
            rows = (await self.cli('action', 'build.saved-list', '{"offset":0,"limit":10}'))['result']['value']
            self.assertEqual(rows['entries'][0]['bytes'], self.result['bytes'])
            gate, entered = threading.Event(), threading.Event()
            self.addCleanup(gate.set)
            actual = host.verify_sdk
            main_thread = threading.get_ident()
            def verify(manifest):
                self.assertNotEqual(threading.get_ident(), main_thread)
                entered.set()
                gate.wait(5)
                return actual(manifest)
            with patch.object(host, 'verify_sdk', verify):
                selected = await self.cli('action', 'build.select-saved', '{"id":"' + self.identifier + '"}')
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                self.assertTrue(self.workbench.saved_pending)
                self.assertFalse(self.app.control.available('build.copy-to-fpga', self.app.control.owner)[0])
                # A pending SDK hash cannot prevent state inspection or tab switching.
                state = await self.cli('state')
                self.assertTrue(state['result']['build']['validation_pending'])
                await pilot.press('1')
                gate.set()
                job = (await self.cli('job', selected['result']['job'], '--wait'))['result']
                self.assertEqual(job['state'], 'succeeded')
            self.assertEqual(self.workbench.result, self.result)
            self.fixture.source.write_text('changed after selection')
            # No transport needed: pre-Copy rejects before existing Files entry.
            self.app.start_build_copy()
            await self.wait_saved()
            self.assertIsNone(self.app._copy)
            self.assertIn('Rebuild needed', self.workbench.build_message)
            self.assertEqual(self.opened, [])

    async def test_cancelled_and_stale_selection_preserve_previous_result(self):
        async with self.app.run_test(size=(110, 25)):
            await self.cli('take-control')
            request = await self.cli('action', 'build.select-saved', '{"id":"' + self.identifier + '"}')
            await self.cli('job', request['result']['job'], '--wait')
            previous = self.workbench.result
            store, stale_id, stale = self.fixture.save('b' * 32)
            (store.root / stale_id / 'hello.c').write_bytes(b'stale snapshot')
            request = await self.cli('action', 'build.select-saved', '{"id":"' + stale_id + '"}')
            job = (await self.cli('job', request['result']['job'], '--wait'))['result']
            self.assertEqual(job['state'], 'failed')
            self.assertIs(self.workbench.result, previous)
            gate, entered = threading.Event(), threading.Event()
            self.addCleanup(gate.set)
            actual = self.store.validate
            def blocked(*args, **kwargs):
                entered.set(); gate.wait(5)
                return actual(*args, **kwargs)
            with patch.object(self.store, 'validate', blocked):
                request = await self.cli('action', 'build.select-saved', '{"id":"' + self.identifier + '"}')
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                await self.cli('action', 'app.cancel-job', '{"job":"' + request['result']['job'] + '"}')
                gate.set()
                job = (await self.cli('job', request['result']['job'], '--wait'))['result']
                self.assertEqual(job['state'], 'cancelled')
            self.assertIs(self.workbench.result, previous)
            self.assertEqual(self.opened, [])

    async def test_saved_copy_continues_same_job_and_calibrates_only_verified_completion(self):
        async with self.app.run_test(size=(110, 25)):
            self.app._timer.pause()
            self.app.control.invoke('build.select-saved', {'id': self.identifier})
            await self.wait_saved()
            controls = self.active_mailbox()
            with patch.object(self.workbench, 'builder', side_effect=AssertionError('must not compile')):
                request = self.app.control.invoke('build.copy-to-fpga', {})
                self.assertTrue(self.workbench.saved_pending)
                self.assertEqual(controls.sent, [])
                await self.approve_copy(request)
                self.assertEqual(self.app._copy['origin'], 'build')
                self.assertEqual(self.app._copy['_control_job'], request['job'])
                self.app.refresh_build()
                shown = str(self.app.q('#build-progress').renderable)
                self.assertIn('Preparing 1/1 · Measuring', shown)
                self.assertNotIn('Validation pending', shown)
                self.app.advance_copy()
                self.assertEqual(self.app._copy['stage'], 'host-exact-inspect-wait')
                remote = self.workbench.remote
                remote.file_open = False; remote.file_steps = remote.file_pending = None
                remote.stat_result = StatAbsent('/tmp/n2l-inbox/hello')
                for _ in range(3): self.app.advance_copy()
                await self.wait_saved()
                self.assertEqual(self.app._copy['stage'], 'upload-wait')
                self.assertEqual(self.workbench.copy_estimates.samples, [])
                # Deterministic payload acknowledgement timestamps. Setup and
                # approval durations are deliberately absent from this interval.
                size = self.result['bytes']
                remote.transfer = dict(verb='Uploading', total=size, acknowledged=size, sent=size,
                                       first_ack_at=100, first_ack_bytes=10,
                                       last_ack_at=110, last_ack_bytes=size)
                remote.file_open = False; remote.file_steps = remote.file_pending = None
                remote.uploaded = dict(path='/tmp/n2l-inbox/hello', sha256=self.result['sha256'], bytes=size)
                self.app.advance_copy()
                self.assertEqual(self.workbench.copy_estimates.samples, [])
                self.answer_publish_identity(remote, size)
                self.app.advance_copy(); self.app.advance_copy()
                self.app.control.tracker.tick()
                self.assertIsNone(self.app._copy)
                self.assertFalse(self.app.build_run_ready(), 'Files closure is still required')
                self.assertEqual(self.workbench.copy_estimates.samples[0][1:], (size - 10, 10))
                self.finish_guided_files(request['job'])
                self.assertEqual(self.app.control.jobs[request['job']]['state'], 'succeeded')
                self.assertIn('transfer only', self.app.build_info()['copy_estimate'])
                self.assertTrue(self.app.build_run_ready())
                self.assertEqual(self.app._build_copy_receipt['sha256'], self.result['sha256'])
                self.assertEqual(self.app._build_copy_receipt['bytes'], size)
            self.controller.session = None
            self.assertEqual(self.opened, [])

    def answer_publish_identity(self, remote, size):
        """Build Copy's one hostd stat after publication, as the native worker would answer it."""
        self.assertEqual(self.app._copy['stage'], 'publish-identity-wait')
        remote.file_open = False; remote.file_steps = remote.file_pending = None
        remote.stat_result = {'path': '/tmp/n2l-inbox/hello', 'size': size, 'mode': 0o100444, 'device': 1, 'inode': 77}

    async def upload_handoff_case(self, change):
        from .test_n2l_files_workspace_ui import Controls
        from .. import n2l_workbench_wire as wire, n2l_workbench_child_wire as child_wire
        async with self.app.run_test(size=(110, 25)):
            self.app._timer.pause()
            self.app.control.invoke('build.select-saved', {'id': self.identifier})
            await self.wait_saved()
            controls = self.active_mailbox()
            self.app.control.take('cli-origin')
            request = self.app.control.invoke('build.copy-to-fpga', {}, actor='cli-origin')
            await self.approve_copy(request, 'cli-origin')
            self.app.advance_copy()
            self.assertEqual(self.app._copy['stage'], 'host-exact-inspect-wait')
            remote = self.workbench.remote
            remote.file_open = False; remote.file_steps = remote.file_pending = None
            remote.stat_result = StatAbsent('/tmp/n2l-inbox/hello')
            self.app.control.tracker.tick()  # consume completed STAT before the next file job
            self.app.advance_copy()  # proven absence goes straight to upload, before validation
            self.assertEqual(self.app._copy['stage'], 'upload-start')
            captured = [dict(item) for item in self.app._copy['files']]
            gate, entered = threading.Event(), threading.Event()
            self.addCleanup(gate.set)
            original = self.store.validate
            calls = []
            def blocked(*args, **kwargs):
                calls.append(args)
                entered.set(); gate.wait(5)
                return original(*args, **kwargs)
            with patch.object(self.store, 'validate', blocked):
                self.app.advance_copy()
                self.assertTrue(await asyncio.to_thread(entered.wait, 3))
                self.app.control.take('tui')  # Real control handoff, not generation injection.
                sent = len(controls.sent)
                replacement = None
                if change == 'remote':
                    self.workbench.remote = None
                    replacement = Controls()
                    self.workbench.attach_remote(replacement, wire, child_wire)
                elif change == 'cancel':
                    self.app.control.invoke('app.cancel-job', {'job': request['job']})
                gate.set()
                await self.wait_saved()
                job = self.app.control.jobs[request['job']]
                if change == 'continue':
                    self.assertEqual(self.app._copy['stage'], 'upload-wait')
                    self.assertEqual(self.app._copy['files'], captured)
                    self.assertIs(self.app._copy['remote'], remote)
                    self.assertEqual(self.app.control.owner, 'tui')
                    self.assertIsNone(job['error'])
                    self.assertEqual(len(controls.sent), sent + 1)
                    remote.file_open = False; remote.file_steps = remote.file_pending = None
                    remote.uploaded = dict(path='/tmp/n2l-inbox/hello', sha256=self.result['sha256'], bytes=self.result['bytes'])
                    self.app.advance_copy()
                    self.answer_publish_identity(remote, self.result['bytes'])
                    self.app.advance_copy(); self.app.advance_copy()
                    self.app.control.tracker.tick()
                    self.finish_guided_files(request['job'])
                    self.assertEqual(job['state'], 'succeeded')
                    self.assertIsNone(job['error'])
                    self.assertEqual(job['result']['files_copied'], 1)
                else:
                    # Repeated ticks cannot resurrect a stopped copy or validate
                    # again against the replacement Remote in this same Session.
                    for _ in range(3):
                        self.app.advance_copy(); self.app.control.tracker.tick()
                    self.assertIsNone(self.app._copy)
                    self.finish_guided_files(request['job'])
                    self.assertEqual(job['state'], 'cancelled' if change == 'cancel' else 'failed')
                    self.assertEqual(len(controls.sent), sent)
                    if replacement is not None:
                        self.assertEqual(replacement.sent, [])
                    self.assertEqual(self.workbench.copy_estimates.samples, [])
                self.assertEqual(len(calls), 1, 'validation silently restarted')
                events = [e for e in self.app.control.events if e['kind'] == 'job' and
                          e.get('job') == request['job'] and
                          e['data'].get('state') in ('succeeded', 'failed', 'cancelled', 'unresolved')]
                self.assertEqual(len(events), 1, events)
            self.controller.session = None
            self.assertEqual(self.opened, [])

    async def test_authorized_upload_survives_handoff_with_one_successful_job(self):
        await self.upload_handoff_case('continue')

    async def test_remote_change_during_upload_validation_stops_without_retry(self):
        await self.upload_handoff_case('remote')

    async def test_new_owner_can_cancel_pending_upload_validation(self):
        await self.upload_handoff_case('cancel')


if __name__ == '__main__': unittest.main()
