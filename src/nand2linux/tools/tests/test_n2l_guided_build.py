"""Guided TUI/attached CLI with real native file workers and modeled bridge/UART.

All guest paths map to a private issue-workdir directory; no device is opened.
"""
import asyncio
import os
import sys
import json
import time
import threading
import unittest
from pathlib import Path
from unittest.mock import PropertyMock, patch

from src.nand2linux.tools.tests import test_n2l_console_control as attached
from src.nand2linux.tools.tests import test_n2l_mailbox_native as native_fixture
from src.nand2linux.tools.tests.test_n2l_mailbox_host import Memory
from src.nand2linux.tools.tests.test_n2l_bridge_session import FakeBridgeTransport, image_text
from src.nand2linux.tools import n2l_console as core, n2l_digest as digests, n2l_workbench as host
from src.nand2linux.tools import n2l_files_workspace as workspace, n2l_build_run as run
from src.nand2linux.tools import n2l_bridge_session as bridge, n2l_hostbridge_client as hb
from src.nand2linux.tools.n2l_workbench_remote import RemoteOperations
from src.nand2linux.tools.n2l_console_control import ControlError


class Target(native_fixture.PacketBridge):
    def __init__(self, memory):
        super().__init__(memory)
        # Match PacketBridge's advertised BULK capability for the VGA window.
        self.vga = FakeBridgeTransport(image_text('GAME OVER     # '), bulk=True)

    def write_bridge(self, packet, *, deadline):
        address = int.from_bytes(packet[4:8], 'little')
        if packet[2] == 0x20 or (
                packet[2] == hb.CMD['READ_BURST'] and bridge.WINDOW_BASE <= address < bridge.WINDOW_BASE + 4096):
            self.vga.token = self.token
            return self.vga.write_bridge(packet, deadline=deadline)
        return super().write_bridge(packet, deadline=deadline)

    def read_binary(self, count, *, deadline):
        time.sleep(.001)
        if self.vga.rx:
            return self.vga.read_binary(count, deadline=deadline)
        return super().read_binary(count, deadline=deadline)


class GuidedTests(unittest.IsolatedAsyncioTestCase):
    async def cli(self, *args, ok=True):
        process = await asyncio.create_subprocess_exec(sys.executable, '-m',
            'src.nand2linux.tools.n2l_console_cli', '--session-file', str(self.session_file),
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(process.communicate(), 30)
        except BaseException:
            process.kill()
            await process.communicate()
            raise
        self.assertFalse(err, err)
        result = json.loads(out)
        self.assertEqual(result['ok'], ok, result)
        return result

    @classmethod
    def setUpClass(cls):
        native_fixture.NativeMailboxTests.setUpClass()

    async def asyncSetUp(self):
        await attached.AttachedTests.asyncSetUp(self)
        self.inbox = self.root / 'inbox'; self.inbox.mkdir()
        self.native = native_fixture.Native(native_fixture.NativeMailboxTests.binary)
        self.addCleanup(self.native.close)
        memory = Memory(); memory.reply = self.native.request
        self.target = Target(memory)
        self.shell = self.target.shell
        from src.nand2linux.tools.tests.test_n2l_build_run import shell_preparation
        self.plain_execute = self.shell.execute
        self.shell.execute = shell_preparation(self.shell, self.inbox, guest_inbox=str(self.inbox))
        self.controller.opener = lambda _: self.target
        for p in (patch.object(core, 'ownership_directory', return_value=self.root / 'guards'),
                  patch.object(workspace, 'FPGA_INBOX', str(self.inbox)),
                  patch.object(run, 'FPGA_INBOX', str(self.inbox)),
                  patch.object(RemoteOperations, '_offered_wire', side_effect=lambda p: p),
                  patch.object(self.app, 'current_settings', return_value={'files_backend': 'mailbox'})):
            p.start(); self.addCleanup(p.stop)
        from .test_n2l_jtag_keyboard import Device
        from src.nand2linux.tools import n2l_jtag_keyboard as jtag
        self.controller.jtag_settings = dict(jtag_cable='test', jtag_device='test')
        keyboard_patch = patch.object(jtag, 'open_transport', side_effect=lambda _: Device())
        keyboard_patch.start(); self.addCleanup(keyboard_patch.stop)
        self.artifact = self.root / 'small.elf'
        self.artifact.write_bytes(b'fixture executable bytes')
        self.workbench.result = dict(status='validated', artifact=str(self.artifact),
            bytes=self.artifact.stat().st_size, sha256=host.digest(self.artifact.read_bytes()))

    async def prepare(self, pilot, *, keys=True):
        await self.cli('take-control')
        for action in ('console.connect', 'console.sync', 'console.command.bridge-probe'):
            request = await self.cli('action', action)
            result = (await self.cli('job', request['result']['job'], '--wait'))['result']
            self.assertEqual(result['state'], 'succeeded', result)
        await self.cli('action', 'console.command.bridge')
        await self.until(pilot, lambda: self.controller.model.frame_updates > 0)
        if keys:
            await self.until(pilot, lambda: self.controller.live_controls.active)
            self.controller.live_controls.put(b'q')
            await self.until(pilot, lambda: not self.controller.session.bridge_shell_safe)
        self.assertEqual(self.controller.model.status.mode, 'bridge')

    async def until(self, pilot, predicate):
        for _ in range(200):
            if predicate(): return
            await pilot.pause(.02)
        self.fail('bounded workflow wait expired: ' + repr(self.controller.results))

    async def finish(self, pilot):
        if self.controller.live_controls:
            self.controller.live_controls.exit.set()
        await self.until(pilot, lambda: not self.controller.busy)

    async def copy(self):
        offer = (await self.cli('action', 'build.copy-to-fpga'))['result']
        self.assertEqual(len(offer['confirmations']), 1)
        approved = (await self.cli('confirm', offer['confirmations'][0]['token']))['result']
        return (await self.cli('job', approved['job'], '--wait'))['result']

    async def test_fresh_copy_run_then_explicit_screen_without_probe_or_replay(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            for action in ('console.connect', 'console.sync'):
                request = await self.cli('action', action)
                done = (await self.cli('job', request['result']['job'], '--wait'))['result']
                self.assertEqual(done['state'], 'succeeded', done)
            session = self.controller.session
            self.assertIsNone(session._bridge_presence)
            self.assertIsNone(self.controller.bridge_present)
            copied = await self.copy()
            self.assertEqual(copied['state'], 'succeeded', copied)
            self.assertEqual(self.controller.model.frame_updates, 0, 'VGA stays stopped')
            self.assertEqual((self.inbox / self.artifact.name).read_bytes(), self.artifact.read_bytes())
            self.assertEqual(session._bridge_presence, session._bridge_provenance())
            self.assertTrue(self.controller.bridge_present)
            self.assertIsNone(session._foreground_run, 'Files does not authorize a Run')
            self.assertFalse(session.guest_guard.exists())
            offered = (await self.cli('action', 'build.run', '{"arguments":"12 0"}'))['result']
            before = b''.join(self.shell.writes)
            approved = (await self.cli('confirm', offered['confirmations'][0]['token']))['result']
            done = (await self.cli('job', approved['job'], '--wait'))['result']
            self.assertEqual(done['state'], 'succeeded', done)
            self.assertEqual(done['result']['program_exit'], 'not observed')
            payload = (done['result']['command'] + '\n').encode()
            self.assertEqual(b''.join(self.shell.writes)[len(before):].count(payload), 1)
            self.assertEqual(session.status.mode, 'unknown')
            self.assertTrue(session.foreground_bridge_ready())
            written = b''.join(self.shell.writes)
            packet_count = len(self.target.requests)
            try:
                await self.cli('action', 'console.screen')
                await self.until(pilot, lambda: self.controller.model.frame_updates > 0)
                await self.finish(pilot)
                self.assertTrue(self.controller.results['bridge']['result']['released'])
                self.assertEqual(session.status.mode, 'unknown')
                self.assertTrue(session.foreground_bridge_ready())
                self.assertEqual(b''.join(self.shell.writes), written, 'no shell write or Run replay')
                pings = [p for p in self.target.requests[packet_count:] if p[2] == hb.CMD['PING']]
                self.assertEqual(len(pings), 2, 'exactly claim and release, no presence probe')
                self.assertNotEqual(int.from_bytes(pings[0][8:12], 'little'), 0)
                self.assertNotEqual(int.from_bytes(pings[1][4:8], 'little'), 0)
            finally:
                await self.finish(pilot)

    async def test_copy_then_run_from_unknown_foreground_restore_and_exact_once(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                self.assertFalse(self.app.can_start_files())
                copied = await self.copy()
                self.assertEqual(copied['state'], 'succeeded', (copied, self.app.last_error))
                self.assertTrue(copied['result']['vga_restored'])
                self.assertEqual((self.inbox / self.artifact.name).read_bytes(), self.artifact.read_bytes())
                self.assertIsNone(self.app._files_mode)
                self.assertIsNone(self.workbench.remote)
                self.assertFalse(self.controller.session.guest_guard.exists())
                offer = (await self.cli('action', 'build.run', '{"arguments":"one \'two words\'"}'))['result']
                before = b''.join(self.shell.writes)
                self.assertIn('check Linux shell', offer['confirmations'][0]['description'])
                approved = (await self.cli('confirm', offer['confirmations'][0]['token']))['result']
                done = (await self.cli('job', approved['job'], '--wait'))['result']
                self.assertEqual(done['state'], 'succeeded', done)
                self.assertTrue(done['result']['vga_restored'])
                payload = (done['result']['command'] + '\n').encode()
                written = b''.join(self.shell.writes)[len(before):]
                self.assertEqual(written.count(payload), 1)
                self.assertEqual(written.count(b'_sync:'), 1)
                self.assertEqual(done['result']['program_exit'], 'not observed')
                self.assertFalse(self.controller.session.bridge_shell_safe)
            finally:
                await self.finish(pilot)

    async def test_tui_decline_and_stale_file_have_zero_writes_or_pause(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                self.app.control.take('tui')
                before = list(self.shell.writes)
                controls = self.controller.live_controls
                offered = self.app.control.invoke('build.copy-to-fpga', {})
                await pilot.pause()
                self.assertIn(self.workbench.result['sha256'], offered['confirmations'][0]['description'])
                self.app.control.reject(offered['confirmations'][0]['token'], 'tui')
                await pilot.pause()
                self.assertFalse(controls.exit.is_set())
                self.assertEqual(self.shell.writes, before)
                offered = self.app.control.invoke('build.copy-to-fpga', {})
                self.artifact.write_bytes(b'changed bytes')
                with self.assertRaises(ControlError):
                    self.app.control.confirm(offered['confirmations'][0]['token'], 'tui')
                self.assertFalse(controls.exit.is_set())
                self.assertEqual(self.shell.writes, before)
            finally:
                await self.finish(pilot)

    async def test_busy_guest_sync_failure_never_copies_or_interrupts(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            before = b''.join(self.shell.writes)
            with patch.object(self.controller.session, 'sync_linux', side_effect=core.ConsoleError('foreground consumed shell check')):
                done = await self.copy()
            self.assertNotEqual(done['state'], 'succeeded')
            self.assertFalse((self.inbox / self.artifact.name).exists())
            self.assertIsNone(self.app._copy)
            self.assertNotIn(b'\x03', b''.join(self.shell.writes)[len(before):])
            self.assertIsNone(self.app._guided)
            self.assertFalse(self.controller.busy)

    async def test_no_fresh_frame_fails_restore_and_retains_copy(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            original = self.controller.session.bridge
            def no_frames(*, controls, publish):
                return original(controls=controls,
                    publish=lambda kind, value: publish(kind, value) if kind != 'grid' else None)
            with patch.object(self.controller.session, 'bridge', side_effect=no_frames):
                done = await self.copy()
            self.assertEqual(done['state'], 'unresolved', done)
            self.assertEqual(done['result']['files_copied'], 1)
            self.assertFalse(done['result']['vga_restored'])
            self.assertEqual(done['result']['phase'], 'restoring VGA')
            self.assertFalse(self.controller.busy)
            self.assertEqual(self.target.token, 0)

    async def test_takeover_after_run_approval_keeps_exact_delivery(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                (self.inbox / self.artifact.name).write_bytes(self.artifact.read_bytes())
                self.app._build_copy_receipt = dict(session=self.controller.session,
                    path=str(self.inbox / 'small.elf'), sha256=host.digest(self.artifact.read_bytes()), bytes=24,
                    source_revision=self.workbench.source_revision)
                offer = (await self.cli('action', 'build.run', '{"arguments":"20"}'))['result']
                self.app._timer.pause()
                approved = (await self.cli('confirm', offer['confirmations'][0]['token']))['result']
                self.assertEqual(self.app._guided['stage'], 'pausing VGA')
                before = b''.join(self.shell.writes)
                self.app.control.take('tui')
                self.app._timer.resume()
                await self.until(pilot, lambda: self.app.control.jobs[approved['job']]['state'] in
                                 ('succeeded', 'failed', 'cancelled', 'unresolved'))
                done = self.app.control.jobs[approved['job']]
                self.assertEqual(done['state'], 'succeeded', done)
                payload = (done['result']['command'] + '\n').encode()
                self.assertEqual(b''.join(self.shell.writes)[len(before):].count(payload), 1)
                self.assertTrue(done['result']['vga_restored'])
            finally:
                await self.finish(pilot)

    async def test_new_owner_can_cancel_approved_preparation_without_shell_input(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            (self.inbox / self.artifact.name).write_bytes(self.artifact.read_bytes())
            self.app._build_copy_receipt = dict(session=self.controller.session,
                path=str(self.inbox / 'small.elf'), sha256=host.digest(self.artifact.read_bytes()), bytes=24,
                source_revision=self.workbench.source_revision)
            offer = (await self.cli('action', 'build.run', '{"arguments":""}'))['result']
            self.app._timer.pause()
            approved = (await self.cli('confirm', offer['confirmations'][0]['token']))['result']
            before = list(self.shell.writes)
            self.app.control.take('tui')
            self.app.control.invoke('app.cancel-job', {'job': approved['job']})
            self.app._timer.resume()
            await self.until(pilot, lambda: self.app.control.jobs[approved['job']]['state'] == 'cancelled')
            self.assertEqual(self.shell.writes, before)
            self.assertIsNone(self.app._guided)
            self.assertFalse(self.controller.busy)

    async def test_build_cancel_consumes_file_ack_then_closes_its_worker(self):
        self.artifact.write_bytes(b'x' * 8192)
        self.workbench.result.update(bytes=8192, sha256=host.digest(self.artifact.read_bytes()))
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            self.app.control.take('tui')
            self.app._timer.pause()
            offered = self.app.control.invoke('build.copy-to-fpga', {})
            self.app.control.confirm(offered['confirmations'][0]['token'], 'tui')
            try:
                for _ in range(400):
                    self.app.tick()
                    if self.app._copy and self.app._copy['stage'] == 'upload-wait':
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(self.app._copy['stage'], 'upload-wait')
                self.assertTrue(self.workbench.remote.file_open)
                self.assertTrue(self.app.control.available('build.cancel', 'tui')[0])
                self.app.control.invoke('build.cancel', {})
                self.app.tick()
                self.assertEqual(self.app._copy['stage'], 'cancelling')
                for _ in range(400):
                    self.app.tick()
                    if self.app.control.jobs[offered['job']]['state'] in ('cancelled', 'unresolved', 'failed'):
                        break
                    await asyncio.sleep(.01)
                job = self.app.control.jobs[offered['job']]
                self.assertEqual(job['state'], 'cancelled', job)
                self.assertIsNone(self.app._copy)
                self.assertIsNone(self.app._files_mode)
                self.assertFalse(self.controller.busy)
                self.assertFalse(self.controller.session.guest_guard.exists())
            finally:
                if self.controller.live_controls:
                    self.controller.live_controls.exit.set()
                self.app._timer.resume()
                await self.finish(pilot)

    async def test_build_cancel_during_restore_releases_bridge_and_preserves_copy(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            original = self.controller.session.bridge
            def no_frames(*, controls, publish):
                return original(controls=controls,
                    publish=lambda kind, value: publish(kind, value) if kind != 'grid' else None)
            with patch.object(self.controller.session, 'bridge', side_effect=no_frames):
                offer = (await self.cli('action', 'build.copy-to-fpga'))['result']
                await self.cli('confirm', offer['confirmations'][0]['token'])
                await self.until(pilot, lambda: self.app._guided and self.app._guided['stage'] == 'restoring VGA')
                await self.cli('action', 'build.cancel')
                done = (await self.cli('job', offer['job'], '--wait'))['result']
            self.assertEqual(done['state'], 'cancelled', done)
            self.assertEqual(done['result']['files_copied'], 1)
            self.assertFalse(done['result']['vga_restored'])
            self.assertFalse(self.controller.busy)
            self.assertEqual(self.target.token, 0)

    async def test_takeover_during_approved_executable_validation_continues(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                self.workbench.selected_executable = self.artifact
                (self.inbox / self.artifact.name).write_bytes(self.artifact.read_bytes())
                self.app._build_copy_receipt = dict(session=self.controller.session,
                    path=str(self.inbox / 'small.elf'), sha256=host.digest(self.artifact.read_bytes()), bytes=24,
                    source_revision=self.workbench.source_revision)
                result = dict(self.workbench.result)
                entered, release = threading.Event(), threading.Event()
                def validate(path):
                    entered.set()
                    if not release.wait(4):
                        raise ValueError('test validation gate timed out')
                    return result
                with patch.object(self.workbench.saved_store, 'executable', return_value=result):
                    offer = (await self.cli('action', 'build.run', '{"arguments":"20"}'))['result']
                    await self.until(pilot, lambda: bool(self.app.control.pending))
                pending = self.app.control.confirmations(self.app.control.owner)[0]
                with patch.object(self.workbench.saved_store, 'executable', side_effect=validate):
                    approved = (await self.cli('confirm', pending['token']))['result']
                    await self.until(pilot, entered.is_set)
                    self.assertTrue(self.workbench.saved_pending)
                    self.app.control.take('tui')
                    for name in ('console.disconnect', 'console.command.disconnect', 'pipeline.disconnect'):
                        self.assertFalse(self.app.control.available(name, 'tui')[0])
                    release.set()
                    await self.until(pilot, lambda: self.app.control.jobs[approved['job']]['state'] in
                                     ('succeeded', 'failed', 'cancelled', 'unresolved'))
                job = self.app.control.jobs[approved['job']]
                self.assertEqual(job['state'], 'succeeded', job)
                self.assertEqual(job['result']['status'], 'command sent')
            finally:
                await self.finish(pilot)

    async def test_wrong_release_token_prevents_shell_check(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            self.app.control.take('tui')
            self.app._timer.pause()
            offer = self.app.control.invoke('build.copy-to-fpga', {})
            before = list(self.shell.writes)
            self.app.control.confirm(offer['confirmations'][0]['token'], 'tui')
            for _ in range(200):
                self.controller.poll()
                if not self.controller.busy:
                    break
                await asyncio.sleep(.01)
            self.controller.results['bridge']['result']['token'] = 'wrong-token'
            self.app.tick()
            job = self.app.control.jobs[offer['job']]
            self.assertEqual(job['state'], 'unresolved', job)
            self.assertEqual(self.shell.writes, before)
            self.assertIsNone(self.workbench.remote)
            self.assertFalse((self.inbox / self.artifact.name).exists())

    async def test_stale_frame_refuses_restore_success_and_preserves_copy(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            original = self.controller.session.bridge
            def stale_frames(*, controls, publish):
                def event(kind, value):
                    publish(kind, value)
                    if kind == 'grid':
                        publish('stale', 'frame read refused')
                return original(controls=controls, publish=event)
            with patch.object(self.controller.session, 'bridge', side_effect=stale_frames):
                done = await self.copy()
            self.assertEqual(done['state'], 'unresolved', done)
            self.assertEqual(done['result']['files_copied'], 1)
            self.assertFalse(done['result']['vga_restored'])
            self.assertFalse(self.controller.busy)

    async def test_close_failure_retains_published_copy_and_quarantine(self):
        from src.nand2linux.tools import n2l_mailbox_transport as transport
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            with patch.object(transport.Mailbox, 'close', side_effect=core.ConsoleError('CLOSE uncertain')):
                done = await self.copy()
            self.assertEqual(done['state'], 'unresolved', done)
            self.assertEqual(done['result']['files_copied'], 1)
            self.assertEqual(self.app._build_copy_receipt['sha256'], self.workbench.result['sha256'])
            self.assertTrue(self.controller.live_blocked)
            self.assertTrue(self.controller.session.guest_guard.exists())
            self.assertFalse(self.controller.busy)

    async def test_run_closes_active_files_and_cancel_refuses_after_delivery_starts(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot, keys=False)
            try:
                (self.inbox / self.artifact.name).write_bytes(self.artifact.read_bytes())
                self.app._build_copy_receipt = dict(session=self.controller.session,
                    path=str(self.inbox / 'small.elf'), sha256=host.digest(self.artifact.read_bytes()), bytes=24,
                    source_revision=self.workbench.source_revision)
                await self.cli('action', 'files.start')
                await self.until(pilot, lambda: self.app._files_mode and self.app._files_mode['stage'] == 'active')
                offer = (await self.cli('action', 'build.run', '{"arguments":""}'))['result']
                description = offer['confirmations'][0]['description']
                self.assertIn('Finish file browsing → check Linux shell → Run → restore VGA', description)
                entered, release = threading.Event(), threading.Event()
                original = self.controller.session.input
                def held_input(*args, **kwargs):
                    entered.set()
                    if not release.wait(4):
                        raise core.ConsoleError('test input gate timeout')
                    return original(*args, **kwargs)
                with patch.object(self.controller.session, 'input', side_effect=held_input):
                    approved = (await self.cli('confirm', offer['confirmations'][0]['token']))['result']
                    await self.until(pilot, entered.is_set)
                    self.assertIsNone(self.app._files_mode)
                    self.assertFalse(self.controller.session.guest_guard.exists())
                    from src.nand2linux.tools.n2l_console_actions import availability
                    enabled, reason = availability(self.app.control, 'build.cancel')
                    self.assertFalse(enabled)
                    self.assertIn('delivery has started', reason)
                    refused = await self.cli('action', 'app.cancel-job', json.dumps({'job': approved['job']}), ok=False)
                    self.assertEqual(refused['error']['code'], 'unavailable')
                    release.set()
                    done = (await self.cli('job', approved['job'], '--wait'))['result']
                self.assertEqual(done['state'], 'succeeded', done)
                self.assertEqual(done['result']['status'], 'command sent')
                self.assertTrue(done['result']['vga_restored'])
            finally:
                await self.finish(pilot)

    async def test_collision_remains_separate_and_reject_closes_files(self):
        (self.inbox / self.artifact.name).write_bytes(b'existing')
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            offered = (await self.cli('action', 'build.copy-to-fpga'))['result']
            await self.cli('confirm', offered['confirmations'][0]['token'])
            await self.until(pilot, lambda: self.app._copy and self.app._copy['stage'] == 'await-review')
            self.assertEqual((self.inbox / self.artifact.name).read_bytes(), b'existing')
            collision = self.app.control.confirmations(self.app.control.owner)
            self.assertEqual(len(collision), 1)
            self.assertTrue(self.app.control.available('files.copy-options', self.app.control.owner)[0])
            await self.cli('action', 'app.reject-confirmation', json.dumps({'token': collision[0]['token']}))
            job = (await self.cli('job', offered['job'], '--wait'))['result']
            self.assertEqual(job['state'], 'cancelled', job)
            self.assertEqual((self.inbox / self.artifact.name).read_bytes(), b'existing')
            self.assertIsNone(self.app._copy)
            self.assertIsNone(self.app._files_mode)
            self.assertFalse(self.controller.busy)
            self.assertFalse(self.controller.session.guest_guard.exists())

    async def test_cancel_initial_validation_keeps_preexisting_mirror_running(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                self.workbench.selected_executable = self.artifact
                result = dict(self.workbench.result)
                with patch.object(self.workbench.saved_store, 'executable', return_value=result):
                    await self.cli('action', 'build.copy-to-fpga')
                    await self.until(pilot, lambda: bool(self.app.control.pending))
                pending = self.app.control.confirmations(self.app.control.owner)[0]
                entered, release = threading.Event(), threading.Event()
                def validate(path):
                    entered.set()
                    if not release.wait(4):
                        raise ValueError('test validation gate timed out')
                    return result
                controls, before = self.controller.live_controls, list(self.shell.writes)
                with patch.object(self.workbench.saved_store, 'executable', side_effect=validate):
                    approved = (await self.cli('confirm', pending['token']))['result']
                    await self.until(pilot, entered.is_set)
                    await self.cli('action', 'build.cancel')
                    release.set()
                    done = (await self.cli('job', approved['job'], '--wait'))['result']
                self.assertEqual(done['state'], 'cancelled', done)
                self.assertEqual(self.shell.writes, before)
                self.assertTrue(self.controller.busy)
                self.assertIs(self.controller.live_controls, controls)
                self.assertFalse(controls.exit.is_set())
                self.assertIsNone(self.app._guided)
            finally:
                await self.finish(pilot)

    async def test_identical_inbox_file_is_already_present_without_files_or_transfer(self):
        existing = self.inbox / self.artifact.name
        existing.write_bytes(self.artifact.read_bytes())
        identity = existing.stat()
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                # No Files interval in this Session yet: no v4 proof, so the legacy check.
                self.assertIsNone(self.controller.session.mailbox_version())
                done = await self.copy()
                self.assertEqual(done['state'], 'succeeded', done)
                self.assertEqual((done['result']['files_copied'], done['result']['copied']['already_present']), (0, True))
                self.assertTrue(done['result']['vga_restored'])
                self.assertNotIn('mailbox-files', self.controller.results, 'no Files preflight or mailbox')
                self.assertEqual((existing.stat().st_ino, existing.stat().st_mtime_ns), (identity.st_ino, identity.st_mtime_ns))
                self.assertIn('Already present', self.app.workspace.progress)
                self.assertTrue(self.app.build_run_ready())
                self.assertEqual(self.app._build_copy_receipt['verified_by'], 'guest-sha256')
                typed = b''.join(self.shell.writes)
                self.assertEqual((typed.count(b'n2l-hostd'), typed.count(b'sha256sum')), (0, 1),
                                 'unproven guest: one typed legacy check, no hostd or binary probe')
            finally:
                await self.finish(pilot)

    async def older_proof_types_only_the_legacy_check(self, version):
        """A v2/v3 proof never selects `n2l-hostd --check`: that daemon would start as a second one."""
        existing = self.inbox / self.artifact.name
        existing.write_bytes(self.artifact.read_bytes())
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                self.controller.session.record_mailbox_version(version)
                self.assertEqual(self.controller.session.mailbox_version(), version)
                done = await self.copy()
                self.assertEqual(done['state'], 'succeeded', done)
                self.assertTrue(done['result']['copied']['already_present'])
                self.assertEqual(self.app._build_copy_receipt['verified_by'], 'guest-sha256')
                typed = b''.join(self.shell.writes)
                self.assertEqual((typed.count(b'n2l-hostd'), typed.count(b'sha256sum')), (0, 1))
                # Not vacuous: the proof survived the Copy's VGA stop and shell check.
                self.assertEqual(self.controller.session.mailbox_version(), version)
            finally:
                await self.finish(pilot)

    async def test_a_v3_proof_types_only_the_legacy_check(self):
        await self.older_proof_types_only_the_legacy_check(3)

    async def test_a_v2_proof_types_only_the_legacy_check(self):
        await self.older_proof_types_only_the_legacy_check(2)

    async def test_session_proof_of_a_v4_guest_types_one_hostd_check_and_no_digest(self):
        existing = self.inbox / self.artifact.name
        existing.write_bytes(self.artifact.read_bytes())
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                session = self.controller.session
                session.record_mailbox_version(4)  # as a checked v4 Files close records it
                self.assertEqual(session.mailbox_version(), 4)
                done = await self.copy()
                self.assertEqual(done['state'], 'succeeded', done)
                self.assertTrue(done['result']['copied']['already_present'])
                receipt = self.app._build_copy_receipt
                self.assertEqual((receipt['verified_by'], receipt['check']),
                                 ('guest-xxh32', {'alg': 'xxh32', 'value': digests.value('xxh32', existing.read_bytes())}))
                self.assertEqual(receipt['sha256'], host.digest(existing.read_bytes()))
                typed = b''.join(self.shell.writes)
                self.assertEqual((typed.count(b'n2l-hostd --check'), typed.count(b'sha256sum'), typed.count(b'grep')),
                                 (1, 0, 0), 'one short hostd check; no typed digest or binary probe')
                self.assertIn(b'</dev/null', typed)
                self.assertEqual(session.mailbox_version(), 4, 'the proof survives the Copy flow')
            finally:
                await self.finish(pilot)

    async def test_same_size_stale_inbox_file_gets_the_collision_review_not_already_present(self):
        stale = bytes(b ^ 1 for b in self.artifact.read_bytes())
        (self.inbox / self.artifact.name).write_bytes(stale)
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            try:
                offered = (await self.cli('action', 'build.copy-to-fpga'))['result']
                await self.cli('confirm', offered['confirmations'][0]['token'])
                await self.until(pilot, lambda: self.app._copy and self.app._copy['stage'] == 'await-review')
                self.assertEqual([c['kind'] for c in self.app._copy['conflicts']], ['file'])
                self.assertIsNone(self.app._build_copy_receipt)
                self.assertNotIn('already_present', self.app.control.jobs[offered['job']]['result'] or {})
                self.assertFalse(any('Already present' in line for line in self.controller.model.log))
                (collision,) = self.app.control.confirmations(self.app.control.owner)
                await self.cli('action', 'app.reject-confirmation', json.dumps({'token': collision['token']}))
                job = (await self.cli('job', offered['job'], '--wait'))['result']
                self.assertEqual(job['state'], 'cancelled', job)
                self.assertEqual((self.inbox / self.artifact.name).read_bytes(), stale)
            finally:
                await self.finish(pilot)

    async def linux_copy(self):
        """Connect and sync (VGA stopped), then one Build Copy with its receipt identity."""
        await self.cli('take-control')
        for action in ('console.connect', 'console.sync'):
            request = await self.cli('action', action)
            self.assertEqual((await self.cli('job', request['result']['job'], '--wait'))['result']['state'], 'succeeded')
        copied = await self.copy()
        self.assertEqual(copied['state'], 'succeeded', copied)
        return self.app._build_copy_receipt

    async def run_job(self):
        before = b''.join(self.shell.writes)
        offer = (await self.cli('action', 'build.run', '{"arguments":"7"}'))['result']
        approved = (await self.cli('confirm', offer['confirmations'][0]['token']))['result']
        done = (await self.cli('job', approved['job'], '--wait'))['result']
        return done, b''.join(self.shell.writes)[len(before):]

    async def test_run_directly_after_copy_reuses_the_receipt_without_sync_or_digest(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            try:
                receipt = await self.linux_copy()
                self.assertEqual(receipt['identity'], (os.stat(receipt['path']).st_ino, '-rw-------', receipt['bytes']))
                done, written = await self.run_job()
                self.assertEqual((done['state'], done['result']['check']), ('succeeded', 'receipt'), done)
                self.assertNotIn(b'_sync:', written)
                self.assertNotIn(receipt['sha256'].encode(), written)
                self.assertEqual(written.count((done['result']['command'] + '\n').encode()), 1)
                self.assertEqual(os.stat(receipt['path']).st_mode & 0o777, 0o700)
                # The Run itself breaks continuity: a second Run takes the full check.
                done, written = await self.run_job()
                self.assertEqual((done['state'], done['result']['check']), ('succeeded', 'full'), done)
                self.assertIn(receipt['sha256'].encode(), written)
            finally:
                await self.finish(pilot)

    async def test_each_continuity_break_forces_the_full_check(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            try:
                receipt = await self.linux_copy()
                session = self.controller.session
                self.assertTrue(self.app.run_receipt_current(receipt))
                for name, broken in (('no Copy identity', dict(receipt, identity=None)),
                                     ('reconnect (other Session)', dict(receipt, session=object())),
                                     ('guest operation since', dict(receipt, operations=receipt['operations'] - 1))):
                    with self.subTest(name):
                        self.assertFalse(self.app.run_receipt_current(broken))
                for name, attribute, value in (('Run output pending', '_run_output', True),
                                               ('mode not linux', 'mode', 'unknown'),
                                               ('not healthy', 'health', 'faulted')):
                    with self.subTest(name):
                        owner = session if attribute == '_run_output' else session.status
                        saved = getattr(owner, attribute)
                        setattr(owner, attribute, value)
                        try:
                            self.assertFalse(self.app.run_receipt_current(receipt))
                        finally:
                            setattr(owner, attribute, saved)
                with self.subTest('controller busy'), patch.object(type(self.controller), 'busy',
                                                                   new_callable=PropertyMock, return_value=True):
                    self.assertFalse(self.app.run_receipt_current(receipt))
                with self.subTest('Files interval'):
                    self.app._files_mode = {'stage': 'active'}
                    try:
                        self.assertFalse(self.app.run_receipt_current(receipt))
                    finally:
                        self.app._files_mode = None
                self.assertTrue(self.app.run_receipt_current(receipt))
                # A real intervening guest command, then the Run it forces to the full check.
                request = await self.cli('action', 'console.sync')
                await self.cli('job', request['result']['job'], '--wait')
                done, written = await self.run_job()
                self.assertEqual((done['state'], done['result']['check']), ('succeeded', 'full'), done)
                self.assertEqual(written.count(b'_sync:'), 1)
            finally:
                await self.finish(pilot)

    async def test_copy_from_the_bridge_restores_vga_so_the_next_run_takes_the_full_check(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            try:
                await self.prepare(pilot, keys=False)
                copied = await self.copy()
                self.assertEqual((copied['state'], copied['result']['vga_restored']), ('succeeded', True), copied)
                receipt = self.app._build_copy_receipt
                self.assertGreater(self.controller.session.guest_operations, receipt['operations'],
                                   'the VGA restore is a counted guest operation after the receipt')
                done, written = await self.run_job()
                self.assertEqual((done['state'], done['result']['check']), ('succeeded', 'full'), done)
                self.assertEqual(written.count(b'_sync:'), 1)
                self.assertIn(receipt['sha256'].encode(), written)
            finally:
                await self.finish(pilot)

    async def test_a_failed_copy_after_the_receipt_forces_the_full_check(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            try:
                receipt = await self.linux_copy()
                original = self.controller.session.sync_linux
                def touched_then_failed(*args, **kwargs):
                    original(*args, **kwargs)
                    raise core.ConsoleError('foreground consumed shell check')
                with patch.object(self.controller.session, 'sync_linux', side_effect=touched_then_failed):
                    self.assertNotEqual((await self.copy())['state'], 'succeeded')
                self.assertIs(self.app._build_copy_receipt, receipt)
                self.assertFalse(self.app.run_receipt_current(receipt), 'the failed Copy touched the guest')
                done, _ = await self.run_job()
                self.assertEqual((done['state'], done['result']['check']), ('succeeded', 'full'), done)
            finally:
                await self.finish(pilot)

    async def test_changed_inbox_identity_stops_the_receipt_run_before_launch(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            try:
                receipt = await self.linux_copy()
                path = Path(receipt['path'])
                data = path.read_bytes()
                path.rename(path.with_name('moved')); path.write_bytes(data); path.chmod(0o600)
                done, written = await self.run_job()
                self.assertNotEqual(done['state'], 'succeeded', done)
                self.assertIn('inode, mode and size', done['error']['message'])
                self.assertNotIn((run.command(receipt['path'], receipt['sha256'], '7')[0] + '\n').encode(), written)
            finally:
                await self.finish(pilot)

    async def test_build_cancel_while_awaiting_collision_closes_files(self):
        (self.inbox / self.artifact.name).write_bytes(b'existing')
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot)
            offered = (await self.cli('action', 'build.copy-to-fpga'))['result']
            self.assertIn('copy → finish file browsing → restore VGA', offered['confirmations'][0]['description'])
            await self.cli('confirm', offered['confirmations'][0]['token'])
            await self.until(pilot, lambda: self.app.control.jobs[offered['job']]['state'] == 'awaiting_confirmation')
            self.assertEqual(self.app._copy['stage'], 'await-review')
            self.assertTrue(self.app.control.available('build.cancel', self.app.control.owner)[0])
            await self.cli('action', 'build.cancel')
            job = (await self.cli('job', offered['job'], '--wait'))['result']
            self.assertEqual(job['state'], 'cancelled', job)
            self.assertEqual((self.inbox / self.artifact.name).read_bytes(), b'existing')
            self.assertFalse(self.app.control.pending)
            self.assertIsNone(self.app._copy)
            self.assertIsNone(self.app._files_mode)
            self.assertFalse(self.controller.busy)
            self.assertFalse(self.controller.session.guest_guard.exists())

    async def test_checked_shell_run_does_not_depend_on_selected_files_backend(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot, keys=False)
            await self.finish(pilot)
            (self.inbox / self.artifact.name).write_bytes(self.artifact.read_bytes())
            self.app._build_copy_receipt = dict(session=self.controller.session,
                path=str(self.inbox / 'small.elf'), sha256=host.digest(self.artifact.read_bytes()), bytes=24,
                source_revision=self.workbench.source_revision)
            with patch.object(self.app, 'current_settings_cached', return_value={'files_backend': 'relay'}), \
                 patch.object(self.app, 'current_settings', return_value={'files_backend': 'relay'}):
                self.assertFalse(self.app.control.available('build.copy-to-fpga', self.app.control.owner)[0])
                self.assertTrue(self.app.control.available('build.run', self.app.control.owner)[0])
                offer = (await self.cli('action', 'build.run', '{"arguments":"20"}'))['result']
                self.assertIn('VGA stays stopped', offer['confirmations'][0]['description'])
                before = list(self.shell.writes)
                approved = (await self.cli('confirm', offer['confirmations'][0]['token']))['result']
                job = (await self.cli('job', approved['job'], '--wait'))['result']
            self.assertEqual(job['state'], 'succeeded', job)
            payload = (job['result']['command'] + '\n').encode()
            self.assertEqual(b''.join(self.shell.writes[len(before):]).count(payload), 1)
            self.assertFalse(self.controller.busy)
            self.assertIsNone(self.app._files_mode)

    def fake_build(self, *, fail=False):
        """Select a real C file; the injected builder returns the fixture artifact."""
        from types import SimpleNamespace
        source = self.root / 'demo.c'
        source.write_text('int main(void) { return 0; }\n')
        self.workbench.select_source(source)
        self.workbench.manifest = self.root / 'sdk.json'
        self.workbench.planner = lambda src, manifest, output: SimpleNamespace(
            summary=lambda: {'source': str(src)}, source_sha256=host.digest(source.read_bytes()))
        def builder(plan, *, cancel):
            if fail:
                raise host.WorkbenchError('compiler failed')
            data = self.artifact.read_bytes()
            return dict(status='validated', artifact=str(self.artifact), bytes=len(data), sha256=host.digest(data))
        self.workbench.builder = builder

    async def flow(self, pilot, arguments='7'):
        self.app.control.take('tui')
        offered = self.app.control.invoke('build.build-copy-run', {'arguments': arguments})
        (pending,) = offered['confirmations']
        for effect in ('Build ', 'Copy the new ELF', 'one check command', 'Stops at the first failed phase',
                       'VGA stays stopped until Run restores it', 'VGA is restored only after Run'):
            self.assertIn(effect, pending['description'])
        self.app.control.confirm(pending['token'], 'tui')
        job = self.app.control.jobs[offered['job']]
        await self.until(pilot, lambda: job['state'] in ('succeeded', 'failed', 'cancelled', 'unresolved'))
        return job

    async def test_build_copy_run_chains_the_three_steps_under_one_confirmation(self):
        self.fake_build()
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot, keys=False)
            try:
                before = b''.join(self.shell.writes)
                job = await self.flow(pilot)
                self.assertEqual(job['state'], 'succeeded', job)
                self.assertEqual(job['result']['phases'], {'build': 'succeeded', 'copy': 'succeeded', 'run': 'succeeded'})
                # VGA stays stopped between Copy and Run, so Run reuses the receipt and restores VGA once.
                self.assertEqual((job['result']['check'], job['result']['vga_restored']), ('receipt', True), job)
                self.assertEqual(b''.join(self.shell.writes)[len(before):].count(b'_sync:'), 1, 'only Copy syncs')
                self.assertEqual((self.inbox / self.artifact.name).read_bytes(), self.artifact.read_bytes())
                receipt = self.app._build_copy_receipt
                self.assertEqual(receipt['sha256'], host.digest(self.artifact.read_bytes()))
                line, payload = run.command(receipt['path'], receipt['sha256'], '7')
                self.assertEqual(job['result']['command'], line)
                self.assertEqual(b''.join(self.shell.writes)[len(before):].count(payload), 1)
                self.assertIsNone(self.app._flow)
                self.assertTrue(self.app.control.available('build.build', 'tui')[0], 'individual steps stay usable')
            finally:
                await self.finish(pilot)

    async def test_build_copy_run_reports_an_identical_inbox_copy_as_already_present(self):
        self.fake_build()
        (self.inbox / self.artifact.name).write_bytes(self.artifact.read_bytes())
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot, keys=False)
            try:
                job = await self.flow(pilot)
                self.assertEqual(job['state'], 'succeeded', job)
                self.assertEqual(job['result']['phases'], {'build': 'succeeded', 'copy': 'already present', 'run': 'succeeded'})
                self.assertTrue(job['result']['copied']['already_present'])
                self.assertEqual(job['result']['check'], 'receipt', 'the present check binds the identity too')
                self.assertIn('Copy already present', self.app.flow_summary())
                self.assertNotIn('mailbox-files', self.controller.results)
            finally:
                await self.finish(pilot)

    async def check_flow_stops(self, phase):
        self.fake_build(fail=phase == 'build')
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot, keys=False)
            try:
                before = b''.join(self.shell.writes)
                with patch.object(self.controller.session, 'sync_linux',
                                  side_effect=core.ConsoleError('foreground consumed shell check')):
                    job = await self.flow(pilot)
                self.assertNotEqual(job['state'], 'succeeded', job)
                expected = ({'build': 'failed', 'copy': 'pending', 'run': 'pending'} if phase == 'build' else
                            {'build': 'succeeded', 'copy': 'failed', 'run': 'pending'})
                self.assertEqual(job['result']['phases'], expected)
                self.assertFalse((self.inbox / self.artifact.name).exists())
                self.assertIsNone(self.app._build_copy_receipt)
                self.assertNotIn(self.artifact.name.encode(), b''.join(self.shell.writes)[len(before):])
                self.assertIsNone(self.app._flow)
                self.assertIsNone(self.app._guided)
                # Each stopped phase leaves what its own button would.
                self.assertEqual(self.workbench.result is None, phase == 'build')
                self.assertEqual(self.app.control.available('build.copy-to-fpga', 'tui')[0], phase == 'copy')
            finally:
                await self.finish(pilot)

    async def test_build_copy_run_stops_when_build_fails(self):
        await self.check_flow_stops('build')

    async def test_build_copy_run_stops_when_copy_fails(self):
        await self.check_flow_stops('copy')

    async def test_copy_receipt_survives_restore_failure(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(pilot, keys=False)
            with patch.object(self.controller.session, 'bridge', side_effect=core.WrongMode('restore refused')):
                done = await self.copy()
            self.assertNotEqual(done['state'], 'succeeded', done)
            self.assertEqual(done['result']['files_copied'], 1)
            self.assertEqual(done['result']['copied']['sha256'], self.workbench.result['sha256'])
            self.assertFalse(done['result']['vga_restored'])
            self.assertEqual(self.app._build_copy_receipt['sha256'], self.workbench.result['sha256'])
            self.assertFalse(self.controller.busy)
