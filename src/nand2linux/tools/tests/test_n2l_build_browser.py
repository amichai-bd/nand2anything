"""MB-04: durable browser publication, external identities and shared progress."""
import asyncio
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from . import test_n2l_saved_builds as saved
from . import test_n2l_console_control as attached
from .. import n2l_workbench as host
from ..n2l_console_control import activity_text


class PublicationTests(unittest.TestCase):
    setUp = saved.SavedTests.setUp
    repin = saved.SavedTests.repin
    save = saved.SavedTests.save

    def test_every_version_collision_and_old_source_independence(self):
        store, identifier, result = self.save()
        first = store.publish(result)
        self.assertEqual(first.name, 'hello-source---never--' + result['sha256'][:8] + '.elf')
        self.assertEqual(store.publish(result), first)
        _, _, other = self.save('b' * 32)
        second = store.publish(other)
        self.assertEqual(first, second, 'identical bytes from another build reuse the exact publication')
        original = first.read_bytes()
        first.chmod(0o600)
        first.write_bytes(b'unrelated collision')
        collision = store.publish(result)
        self.assertEqual(collision.name, first.stem + '-1.elf')
        self.assertEqual(first.read_bytes(), b'unrelated collision')
        self.assertEqual(collision.read_bytes(), original)
        self.source.write_text('unrelated edit')
        store.populate_ready(threading.Event())
        self.assertEqual(store.executable(collision)['sha256'], result['sha256'])
        self.assertTrue(Path(result['artifact']).exists())
        self.assertFalse(any(p.name.startswith('.publish') for p in store.ready.iterdir()))

    def test_external_requires_profile_and_exact_safe_read(self):
        store, _, result = self.save()
        path = self.root / 'outside.elf'
        path.write_bytes(saved.elf())
        self.assertEqual(store.executable(path)['sha256'], result['sha256'])
        for data in (b'not ELF', saved.elf('rv64i2p1'), saved.elf('rv32i2p1_m2p0_a2p1_c2p0')):
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                store.executable(path)
        path.unlink()
        path.symlink_to(result['artifact'])
        with self.assertRaises(OSError):
            store.executable(path)

    def test_activity_command_order_and_chronological_cursor_unchanged(self):
        events = []
        for seq, caller, action, kind, job in (
                (1, 'TUI', 'build.build', 'attempt', None),
                (2, 'TUI', 'build.build', 'job', 'old'),
                (3, 'CLI-1', 'build.select-file', 'attempt', None),
                (4, 'CLI-1', 'build.select-file', 'accepted', None),
                (5, 'TUI', 'build.build', 'job', 'old')):
            events.append(dict(seq=seq, caller=caller, action=action, kind=kind, job=job,
                               data={'state': 'succeeded'} if seq == 5 else {}, at='same timestamp'))
        text = activity_text(events)
        self.assertLess(text.index('3 CLI'), text.index('1 TUI'))
        self.assertLess(text.index('1 TUI'), text.index('5 TUI'))
        self.assertIn('succeeded', text)
        self.assertEqual([e['seq'] for e in events], [1, 2, 3, 4, 5])
        self.assertLessEqual(len(activity_text(events, 80)), 80)

    def test_repeated_activity_clicks_keep_their_own_details(self):
        events = [dict(seq=i, caller='TUI', action='build.sources', kind=kind,
                       request_id=None, job=None, data={})
                  for i, kind in enumerate(('interaction', 'attempt', 'accepted') * 2, 1)]
        rendered = activity_text(events)
        self.assertEqual([int(line.split()[0]) for line in rendered.splitlines()],
                         [4, 5, 6, 1, 2, 3])
        # Equal timestamps and interleaved CLI requests still use request identity.
        events = [dict(seq=i, caller='CLI-1', action='build.sources', kind=kind,
                       request_id=request, job=None, data={})
                  for i, kind, request in ((1, 'attempt', 'one'), (2, 'attempt', 'two'),
                                           (3, 'accepted', 'one'), (4, 'accepted', 'two'))]
        self.assertEqual([int(line.split()[0]) for line in activity_text(events).splitlines()],
                         [2, 4, 1, 3])


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = attached.AttachedTests.asyncSetUp
    cli = attached.AttachedTests.cli

    async def settle(self):
        for _ in range(400):
            self.app.control.tracker.tick()
            if not self.workbench.saved_pending:
                return
            await asyncio.sleep(.01)
        self.fail('validation timed out')

    async def test_external_selection_and_changed_bytes_refuse_run_and_copy(self):
        path = self.root / 'external'
        path.write_bytes(saved.elf())
        async with self.app.run_test(size=(80, 24)):
            import json
            await self.cli('take-control')
            response = await self.cli('action', 'build.select-file', json.dumps({'path': str(path)}))
            result = await self.cli('job', response['result']['job'], '--wait')
            self.assertEqual(result['result']['state'], 'succeeded')
            self.app._timer.pause()
            self.assertEqual(self.app.build_info()['selected'], str(path))
            self.assertIsNone(self.workbench.selected_source)
            self.assertFalse(self.app.control.available('build.build', 'tui')[0])
            original = self.workbench.result
            # SDK/source provenance is deliberately absent, yet exact-byte checking remains.
            self.workbench.manifest = None
            resumed = []
            self.app.saved_boundary(lambda: resumed.append(True))
            await self.settle()
            self.assertEqual(resumed, [True])
            for action in ('copy', 'run', 'confirm'):
                path.write_bytes(saved.elf())
                self.app.select_build_executable(path)
                await self.settle()
                self.app._build_copy_receipt = dict(sha256=original['sha256'])
                data = bytearray(saved.elf()); data[128] ^= 1
                path.write_bytes(data)  # still structurally valid, different exact bytes
                if action == 'copy': self.app.start_build_copy()
                elif action == 'run': self.app.offer_build_run('')
                else: self.app.confirm_build_run({})
                await self.settle()
                self.assertIsNone(self.workbench.result)
                self.assertIsNone(self.app._build_copy_receipt)
                self.assertIsNone(self.app._copy)
            self.assertEqual(self.opened, [])

    async def test_real_fixture_builds_publish_select_and_report_progress(self):
        fixture = saved.SavedTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        from ..n2l_saved_builds import SavedBuilds
        self.workbench.saved_store = SavedBuilds(fixture.root / 'host-builds')
        self.workbench.manifest = fixture.manifest
        async with self.app.run_test(size=(110, 25)) as pilot:
            self.app._timer.pause()
            outputs = []
            for _ in range(2):
                self.app.select_build_source(fixture.source)
                request = self.app.control.invoke('build.build', {})
                job = self.app.control.jobs[request['job']]
                self.app.control.tracker.tick()
                self.assertIsNone(job['progress']['total'])
                self.app.refresh_build()
                self.assertTrue(self.app.q('#build-action-progress').display)
                self.assertFalse(self.app.q('#build-action-progress').show_percentage)
                for attempt in range(400):
                    self.workbench.poll(); self.app.control.tracker.tick()
                    if not self.workbench.busy: break
                    await asyncio.sleep(.01)
                self.assertEqual(job['state'], 'succeeded', job)
                self.app.refresh_build()
                self.assertEqual(self.workbench.build_view, 'ready')
                path = self.workbench.selected_file
                outputs.append(path)
                table = self.app.q('#build-browser')
                self.assertEqual(table.get_row_at(table.cursor_row)[0], path.name)
                self.assertEqual(self.app.build_info()['progress'], job['progress'])
            self.assertEqual(*outputs, 'an identical rebuild reuses its short digest-named publication')
            self.assertTrue(all(p.is_file() for p in outputs))
            self.assertEqual(self.opened, [])

    async def test_cancel_after_publication_keeps_source_browser_and_rows_atomic(self):
        fixture = saved.SavedTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        from ..n2l_saved_builds import SavedBuilds
        wb = self.workbench
        wb.saved_store = SavedBuilds(fixture.root / 'host-builds')
        wb.manifest = fixture.manifest
        published, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        actual = wb.saved_store.publish
        def publish(result):
            path = actual(result)
            published.set()
            if not release.wait(5):
                raise ValueError('test publication gate timed out')
            return path
        async with self.app.run_test(size=(80, 24)):
            self.app._timer.pause()
            self.app.select_build_source(fixture.source)
            before = wb.source_browser.state()
            table = self.app.q('#build-browser')
            rows = [table.get_row_at(i) for i in range(table.row_count)]
            with patch.object(wb.saved_store, 'publish', publish):
                request = self.app.control.invoke('build.build', {})
                self.assertTrue(await asyncio.to_thread(published.wait, 3))
                self.app.control.invoke('build.cancel', {})
                release.set()
                for _ in range(400):
                    wb.poll(); self.app.control.tracker.tick()
                    if not wb.busy: break
                    await asyncio.sleep(.01)
            self.app.refresh_build()
            self.assertEqual(self.app.control.jobs[request['job']]['state'], 'cancelled')
            self.assertEqual(wb.source_browser.state(), before)
            self.assertEqual([table.get_row_at(i) for i in range(table.row_count)], rows)
            self.assertEqual(wb.selected_source, fixture.source)
            self.assertIsNone(wb.result)
            self.assertIsNone(wb.selected_executable)
            self.assertEqual(wb.build_view, 'sources')
            self.assertEqual(len(list(wb.saved_store.ready.glob('*.elf'))), 1)
            self.assertEqual(self.opened, [])

    async def test_shared_progress_measured_copy_unknown_pipeline_failure_cancel(self):
        from .test_n2l_files_workspace_ui import Controls
        from .. import n2l_workbench_wire as wire, n2l_workbench_child_wire as child_wire
        async with self.app.run_test(size=(80, 24)):
            self.app._timer.pause()
            tracker = self.app.control.tracker
            key = tracker.reserve('build.copy-to-fpga', 'tui')
            job = self.app.control.jobs[key]
            job['_started'] = True
            job['_workflows'].add('_copy')
            self.app._copy = dict(origin='build', stage='upload-wait',
                                  files=[dict(relative='hello', size=512)], index=0)
            self.workbench.attach_remote(Controls(), wire, child_wire)
            self.workbench.remote.transfer = dict(verb='Uploading', total=512, sent=128, acknowledged=128)
            tracker.update_progress(job)
            self.assertEqual((job['progress']['current'], job['progress']['total']), (128, 512))
            self.workbench.remote = None
            self.app._copy = None
            job['_workflows'].clear()
            job['_handles']['step'] = object()
            tracker.update_progress(job)
            self.assertIsNone(job['progress']['total'])
            self.assertIn('Pipeline', job['progress']['message'])
            for state in ('failed', 'cancelled', 'succeeded'):
                tracker.finish(job, state)
                self.assertEqual(job['progress']['state'], state)
                self.assertEqual(self.app.build_info()['progress'], job['progress'])
