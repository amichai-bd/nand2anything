"""Mounted TUI and real attached CLI share confirmed Run/bridge admission; fake hardware only."""
import time
import unittest

from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools.tests import test_n2l_console_control as attached
from src.nand2linux.tools.tests.test_n2l_bridge_session import FakeBridgeTransport, image_text


class RunBridgeUiTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = attached.AttachedTests.asyncSetUp
    cli = attached.AttachedTests.cli

    async def prepare(self, *, keyboard=True):
        if keyboard:
            from unittest.mock import patch
            from src.nand2linux.tools import n2l_jtag_keyboard as jtag
            from .test_n2l_jtag_keyboard import Device
            self.keyboard_peer = Device()
            self.controller.jtag_settings = dict(jtag_cable='USB-Blaster [TEST]', jtag_device='test')
            transport = patch.object(jtag, 'open_transport', return_value=self.keyboard_peer)
            transport.start(); self.addCleanup(transport.stop)
        await self.cli('take-control')
        for action in ('console.connect', 'console.sync'):
            request = await self.cli('action', action)
            await self.cli('job', request['result']['job'], '--wait')
        peer = self.peer = FakeBridgeTransport(image_text('snake frame'))
        self.shell.write_bridge = peer.write_bridge
        def read(count, *, deadline):
            time.sleep(.001)  # bound fake frame/log rate while the attached CLI runs
            return peer.read_binary(count, deadline=deadline)
        self.shell.read_binary = read
        request = await self.cli('action', 'console.command.bridge-probe', '{}')
        await self.cli('job', request['result']['job'], '--wait')
        self.source = self.root / 'snake.c'
        self.source.write_text('int main(void){return 0;}')
        self.workbench.select_source(self.source)
        self.workbench.result = {'source': str(self.source), 'source_sha256': host.digest(self.source.read_bytes())}
        self.app._build_copy_receipt = {'session': self.controller.session,
            'path': '/tmp/n2l-inbox/snake.elf', 'bytes': 24, 'sha256': self.run_digest,
            'source_revision': self.workbench.source_revision}

    async def run_cli(self):
        request = await self.cli('action', 'build.run', '{"arguments":"20"}')
        confirm = await self.cli('confirm', request['result']['confirmations'][0]['token'])
        result = (await self.cli('job', confirm['result']['job'], '--wait'))['result']
        self.assertEqual(result['state'], 'succeeded', result)
        self.assertEqual(result['result']['status'], 'command sent')
        self.assertEqual(result['result']['program_exit'], 'not observed')
        return result

    async def wait_bridge(self, pilot):
        for _ in range(100):
            if self.controller.model.frame_updates and (not hasattr(self, 'keyboard_peer') or self.controller.live_controls.active):
                return
            await pilot.pause(.02)
        self.fail('bridge did not produce a bounded first frame')

    async def stop_bridge(self, pilot):
        if self.controller.live_controls is not None:
            self.controller.live_controls.exit.set()
        for _ in range(100):
            if not self.controller.busy:
                return
            await pilot.pause(.02)
        self.fail('bridge worker did not finish')

    async def test_unconfigured_jtag_keeps_cli_vga_and_refuses_input(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare(keyboard=False)
            await self.cli('action', 'console.command.bridge')
            await self.wait_bridge(pilot)
            try:
                for name, arguments in (('input.enter', '{}'), ('input.send', '{"hex":"61"}')):
                    result = await self.cli('action', name, arguments, ok=False)
                    self.assertIn('JTAG', str(result))
                self.assertGreater(self.controller.model.frame_updates, 0)
                self.assertFalse(self.controller.live_controls.active)
                self.assertNotIn(0x20, [p[2] for p in self.peer.requests])
            finally:
                await self.stop_bridge(pilot)

    async def test_stream_frame_delivery_widget_and_refresh_have_distinct_events(self):
        from unittest.mock import patch
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare()
            session = self.controller.session
            events = []
            with patch.object(session, 'event', side_effect=lambda kind, **fields: events.append((kind, fields))):
                now = time.monotonic()
                self.controller._publish_bridge('frame-timing', dict(frame=1, frame_identity=123,
                                                request_started_at=now-.1, received_at=now-.01))
                self.controller._publish_bridge('grid', image_text('complete streamed frame'))
                for _ in range(20):
                    if any(k == 'bridge-frame-ui-refresh' for k, _ in events):
                        break
                    await pilot.pause(.02)
                kinds = [k for k, _ in events]
                self.assertEqual(kinds.count('bridge-frame-ui-delivery'), 1)
                self.assertEqual(kinds.count('bridge-frame-widget-updated'), 1)
                self.assertEqual(kinds.count('bridge-frame-ui-refresh'), 1)
                delivery, widget, refresh = [next(v for k, v in events if k == name) for name in
                                             ('bridge-frame-ui-delivery', 'bridge-frame-widget-updated', 'bridge-frame-ui-refresh')]
                self.assertLessEqual(delivery['delivered_at'], widget['updated_at'])
                self.assertLessEqual(widget['updated_at'], refresh['refreshed_at'])
                self.assertEqual(self.controller.model.rows[0][:23], 'complete streamed frame')

    async def test_cli_run_screen_keys_and_return_no_shell_write_or_false_exit(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare()
            delivered = await self.run_cli()
            count = len(self.shell.writes)
            self.assertTrue(self.app.can_start_screen())
            self.assertTrue(self.app.control.available('console.command.bridge', self.app.control.owner)[0])
            try:
                await self.cli('action', 'console.screen')
                await self.wait_bridge(pilot)
                self.assertFalse(self.app.can_start_files(), 'foreground bridge must not launch Files/shell')
                first = self.controller.model.frame_updates
                self.peer.image = image_text('snake moved')
                self.controller.live_controls.put(b'q')
                for _ in range(100):
                    if self.keyboard_peer.injected and self.controller.model.frame_updates > first:
                        break
                    await pilot.pause(.02)
                self.assertTrue(self.keyboard_peer.injected)
                self.assertFalse(self.peer.injected)
                self.assertNotIn(0x20, [p[2] for p in self.peer.requests])
                self.assertGreater(self.controller.model.frame_updates, first)
                request = await self.cli('action', 'console.return')
                self.assertIn('foreground program may keep running', request['result']['confirmations'][0]['description'])
                await self.cli('confirm', request['result']['confirmations'][0]['token'])
                returned = (await self.cli('job', request['result']['job'], '--wait'))['result']
                self.assertEqual(returned['state'], 'succeeded', returned)
                self.assertEqual(returned['result'], {'bridge_released': True, 'shell_mode': 'unknown', 'program_exit': 'not observed'})
                self.assertEqual(self.controller.model.status.mode, 'unknown')
                self.assertEqual(len(self.shell.writes), count, 'Return sends no shell command or Run replay')
                self.assertFalse(self.controller.live_blocked)
                original = (await self.cli('job', delivered['id']))['result'] if 'id' in delivered else delivered
                self.assertEqual(original['result']['status'], 'command sent')
            finally:
                await self.stop_bridge(pilot)

    async def test_tui_confirmation_uses_same_foreground_eligibility(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare()
            self.app.control.take('tui')
            before = len(self.shell.writes)
            request = self.app.control.invoke('build.run', {'arguments': '20'})
            job = self.app.control.jobs[request['job']]
            self.assertEqual(len(self.shell.writes), before)
            await pilot.pause()
            await pilot.click('#confirm-yes')
            for _ in range(100):
                # Input completion precedes guided completion by a tick. Wait
                # for the admitted job, not only the transport's idle state.
                if (self.app._keyboard_run is None and self.app._guided is None and
                        not self.controller.busy and
                        job['state'] in ('succeeded', 'failed', 'cancelled', 'unresolved')):
                    break
                await pilot.pause(.02)
            else:
                self.fail(f'bounded Run completion wait expired: {self.app.control.job_view(job)}')
            self.assertEqual(job['state'], 'succeeded', job)
            self.assertEqual(job['result']['status'], 'command sent')
            self.assertEqual(job['result']['command'], '/tmp/n2l-inbox/snake.elf 20')
            self.assertEqual(job['result']['bytes'], len(b'/tmp/n2l-inbox/snake.elf 20\n'))
            self.assertEqual(job['result']['program_exit'], 'not observed')
            self.assertTrue(self.app.can_start_screen())
            count = len(self.shell.writes)
            try:
                self.app.control.invoke('console.screen', {})
                await self.wait_bridge(pilot)
                self.app.control.invoke('console.return', {})
                await pilot.pause()
                await pilot.click('#confirm-yes')
                await self.stop_bridge(pilot)
                self.assertEqual(self.controller.model.status.mode, 'unknown')
                self.assertEqual(len(self.shell.writes), count)
            finally:
                await self.stop_bridge(pilot)

    async def test_source_edit_and_selection_after_delivery_preserve_observation(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare()
            await self.run_cli()
            before = len(self.shell.writes)
            self.source.write_text('host source changed; guest executable already delivered')
            other = self.root / 'other.c'
            other.write_text('int main(void){return 1;}')
            self.app.select_build_source(other)
            self.assertTrue(self.app.can_start_screen())
            try:
                await self.cli('action', 'console.command.bridge', '{}')
                await self.wait_bridge(pilot)
                self.assertEqual(len(self.shell.writes), before)
                self.assertFalse(self.app.can_start_files())
            finally:
                await self.stop_bridge(pilot)

    async def test_cli_to_tui_handoff_before_start_preserves_delivered_run(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.prepare()
            await self.run_cli()
            before = len(self.shell.writes)
            await self.cli('action', 'app.release-control')
            self.assertTrue(self.app.can_start_screen())
            self.assertTrue(self.app.control.available('console.command.bridge', 'tui')[0])
            # The previous CLI owner still cannot operate without a fresh takeover.
            refused = await self.cli('action', 'console.screen', ok=False)
            self.assertFalse(refused['ok'])
            try:
                self.app.control.invoke('console.screen', {})
                await self.wait_bridge(pilot)
                self.app.control.invoke('input.enter', {})
                self.app.control.invoke('input.send', {'hex': '71'})
                for _ in range(100):
                    if self.keyboard_peer.injected:
                        break
                    await pilot.pause(.02)
                self.assertTrue(self.keyboard_peer.injected, 'human retains mirror keyboard after handoff')
                self.assertEqual(len(self.shell.writes), before)
            finally:
                await self.stop_bridge(pilot)

    async def test_stale_transport_proof_refuses_without_fault_and_new_session_has_no_receipt(self):
        async with self.app.run_test(size=(120, 40)):
            await self.prepare()
            await self.run_cli()
            session = self.controller.session
            before = len(self.peer.requests)
            self.shell.native_identity = 'replacement-native-owner'
            self.assertFalse(session.can_bridge())
            self.assertFalse(self.app.can_start_screen())
            with self.assertRaises(core.WrongMode):
                session.bridge(controls=None, publish=lambda *args: None)
            self.assertEqual(len(self.peer.requests), before)
            self.assertFalse(self.controller.live_blocked)
            self.assertEqual(session.status.health, 'ok')
            new = core.Session(self.shell, rx=session.rx, tx=session.tx, events=session.ev,
                               guest_directory=self.root / 'private-guards')
            self.assertFalse(new.can_bridge())
            self.assertIsNone(new._foreground_run)
            self.assertIsNone(new._bridge_presence)

    async def test_files_rechecks_unknown_release_before_any_sync(self):
        from unittest.mock import patch
        from src.nand2linux.tools.n2l_live_session import Controls
        async with self.app.run_test(size=(120, 40)):
            await self.prepare()
            self.app._timer.pause()
            c = self.controller
            controls = c.live_controls = Controls()
            c.model.status.mode = 'bridge'
            c.session.bridge_shell_safe = True
            controls.active = True
            controls.put(b'q')
            self.assertFalse(self.app.can_start_files(), 'queued input precludes an idle-shell handoff')
            controls.take(256)
            self.assertTrue(self.app.can_start_files())
            self.app._files_mode = {'stage': 'pausing', 'session': c.session,
                'bridge_controls': controls, 'token': '12345678', 'started': time.monotonic() - 1}
            c.results['bridge'] = {'error': None, 'result': {'released': True, 'token': '12345678'}, 'at': time.monotonic()}
            c.model.status.mode = 'unknown'  # input won the race before release
            with patch.object(c, 'submit') as submit:
                self.app.advance_files_mode()
                submit.assert_not_called()
            self.assertEqual(self.app._files_mode['stage'], 'blocked; foreground may still be running')
            self.assertFalse(c.live_blocked)

    async def test_admitted_cli_job_reports_prewire_race_as_failed_not_unresolved(self):
        async with self.app.run_test(size=(120, 40)):
            await self.prepare()
            await self.run_cli()
            session = self.controller.session
            original = session.bridge
            def changed_before_lock(**kwargs):
                self.shell.baudrate = 9600
                return original(**kwargs)
            session.bridge = changed_before_lock
            before = len(self.peer.requests)
            request = await self.cli('action', 'console.command.bridge', '{}')
            job = (await self.cli('job', request['result']['job'], '--wait'))['result']
            self.assertEqual(job['state'], 'failed', job)
            self.assertEqual(job['error']['code'], 'operation_failed')
            self.assertEqual(len(self.peer.requests), before)
            self.assertEqual(session.status.health, 'ok')
            self.assertFalse(self.controller.live_blocked)
