"""Real attached CLI subprocesses against the mounted Textual app and fake UART.

The production Controller/Session execute on deterministic Shell transport;
there is no serial/native/board connection anywhere in this campaign.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console_app as ui
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_console_control as protocol
from src.nand2linux.tools.n2l_console_tui import Controller
from src.nand2linux.tools.n2l_workbench_ui import Workbench
from src.nand2linux.tools.tests.test_n2l_console import Shell, Clock

# These tests run real CLI subprocesses against the mounted app, so wall time per
# step depends on host load. Wait for observable state, never for elapsed time.
# The bounds below only stop a hung test; they are not the behavior under test.
WAIT_SECONDS = 30       # an expected UI/job state must appear within this
BARRIER_SECONDS = 60    # a worker-thread barrier released by the test itself
CLI_SECONDS = 90        # above the CLI's own 60 s `job --wait` bound


class AttachedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        (ui.SCRIPT_ROOT / 'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ui.SCRIPT_ROOT / 'workdir', prefix='attached-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Short socket path regardless of worktree or TMPDIR length: AF_UNIX
        # bounds the socket path, so the runtime is pinned under /tmp.
        self.runtime = tempfile.TemporaryDirectory(prefix='n2l-control-', dir='/tmp')
        self.addCleanup(self.runtime.cleanup)
        self.environment = patch.dict(os.environ, {'N2L_CONSOLE_RUNTIME': self.runtime.name})
        self.environment.start(); self.addCleanup(self.environment.stop)
        self.history = patch.object(ui.pipeline, 'history_path', return_value=self.root / 'history.json')
        self.history.start(); self.addCleanup(self.history.stop)
        self.shell = Shell(Clock(), prompt=b'# ')
        from src.nand2linux.tools.tests.test_n2l_build_run import shell_preparation
        self.run_inbox = self.root / 'run-inbox'; self.run_inbox.mkdir()
        self.run_bytes = b'fixture executable bytes'
        self.run_digest = hashlib.sha256(self.run_bytes).hexdigest()
        for name in ('demo.elf', 'snake.elf'):
            (self.run_inbox / name).write_bytes(self.run_bytes)
        self.shell.execute = shell_preparation(self.shell, self.run_inbox)

        self.opened = []
        def opener(port):
            self.opened.append(port)
            return self.shell
        def factory(transport, **kwargs):
            return core.Session(transport, clock=self.shell.clock, sleep=self.shell.clock.sleep, **kwargs)
        self.controller = Controller(port='FAKE-LCC', output=str(self.root / 'session'), opener=opener, session_factory=factory)
        self.workbench = Workbench(self.root)
        self.app = ui.build_app(self.controller, self.workbench)
        self.session_file = self.root / 'client.json'

    async def cli(self, *arguments, session=None, ok=True):
        process = await asyncio.create_subprocess_exec(sys.executable, '-m', 'src.nand2linux.tools.n2l_console_cli',
            '--session-file', str(session or self.session_file), *arguments,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await asyncio.wait_for(process.communicate(), CLI_SECONDS)
        self.assertFalse(stderr, stderr.decode())
        value = json.loads(stdout)
        self.assertEqual(value['ok'], ok, value)
        self.assertEqual(process.returncode, 0 if ok else 1)
        return value

    async def test_over_long_runtime_is_refused_before_binding_and_reported(self):
        runtime = self.root / ('r' * 72)
        socket_bytes = len(os.fsencode(runtime)) + protocol.SOCKET_NAME_BYTES
        self.assertGreater(socket_bytes, protocol.SOCKET_PATH_LIMIT)
        with patch.dict(os.environ, {'N2L_CONSOLE_RUNTIME': str(runtime)}):
            control = protocol.LocalControl(None, self.root)
            with self.assertRaisesRegex(protocol.ControlError, f'{socket_bytes} bytes; AF_UNIX allows at most 107') as raised:
                await control.start()
            self.assertEqual(raised.exception.code, 'unsafe_path')
            self.assertFalse(runtime.exists())
            self.assertFalse((self.root / 'workdir' / 'console-control').exists())
            # The mounted app reports that refusal, not a secondary unmount error.
            with self.assertRaisesRegex(protocol.ControlError, 'AF_UNIX'):
                async with self.app.run_test(size=(120, 40)):
                    pass

    async def settle(self, pilot, condition, message='condition not reached'):
        """Wait until `condition()` holds, bounded only against a hung test."""
        deadline = time.monotonic() + WAIT_SECONDS
        while not condition():
            if time.monotonic() >= deadline:
                self.fail(message)
            await (pilot.pause(0.02) if pilot is not None else asyncio.sleep(0.02))

    async def run_job(self, response, **kwargs):
        """Wait for an action's job to leave its active states; return the job."""
        return (await self.cli('job', response['result']['job'], '--wait', **kwargs))['result']

    async def test_mailbox_not_ready_cli_job_fails_without_quarantine_or_bridge(self):
        from src.nand2linux.tools import n2l_mailbox_session as service
        execute = self.shell.execute
        def unavailable(command):
            return (b'', b'0') if command == service.READY_COMMAND else execute(command)
        with patch.object(self.shell, 'execute', side_effect=unavailable), \
             patch.object(self.app, 'current_settings', return_value={'files_backend': 'mailbox'}), \
             patch.object(service, 'BridgeMemory') as bridge:
            async with self.app.run_test(size=(120, 40)):
                await self.cli('take-control')
                connected = await self.cli('action', 'console.connect')
                await self.cli('job', connected['result']['job'], '--wait')
                synced = await self.cli('action', 'console.sync')
                await self.cli('job', synced['result']['job'], '--wait')
                started = await self.cli('action', 'files.start')
                done = (await self.cli('job', started['result']['job'], '--wait'))['result']
                self.assertEqual(done['state'], 'failed', done)
                self.assertEqual(done['error']['code'], 'operation_failed')
                session = self.controller.session
                self.assertEqual((session.status.mode, session.status.health), ('linux', 'ok'))
                self.assertFalse(session.guest_guard.exists())
                self.assertFalse(self.controller.live_blocked)
                bridge.assert_not_called()
                self.assertIsNone(self.app._files_mode)

    async def test_build_run_cli_confirmation_sends_exact_uart_line_only_after_approval(self):
        from src.nand2linux.tools.n2l_build_run import command, preparation
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            connected = await self.cli('action', 'console.connect')
            await self.cli('job', connected['result']['job'], '--wait')
            synced = await self.cli('action', 'console.sync')
            await self.cli('job', synced['result']['job'], '--wait')
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': 24, 'sha256': self.run_digest,
                'direction': 'to-fpga', 'artifact': str(self.root / 'demo.elf')}
            before = len(self.shell.writes)
            request = await self.cli('action', 'build.run', json.dumps({'arguments': "one 'two words'"}))
            token = request['result']['confirmations'][0]['token']
            self.assertEqual(len(self.shell.writes), before)
            confirmed = await self.cli('confirm', token)
            done = (await self.cli('job', confirmed['result']['job'], '--wait'))['result']
            line, payload = command('/tmp/n2l-inbox/demo.elf', self.run_digest, "one 'two words'")
            self.assertEqual(done['state'], 'succeeded', (done, self.controller.results, self.controller.model.status.as_dict()))
            self.assertEqual(done['result']['status'], 'command sent')
            self.assertEqual(done['result']['command'], line)
            self.assertEqual(done['result']['program_exit'], 'not observed')
            written = b''.join(self.shell.writes[before:])
            self.assertTrue(written.endswith(payload))
            self.assertEqual(self.shell.lines[-1], b"/tmp/n2l-inbox/demo.elf one 'two words'")
            (check, _), = preparation('/tmp/n2l-inbox/demo.elf', self.run_digest)
            self.assertEqual([line.split(b"; printf '\\n", 1)[0] for line in self.shell.lines[-3:-1]],
                             [b':', check.encode()], 'sync, one check command, then the run line')
            self.assertEqual(written.count(payload), 1)
            self.assertEqual(written.count(b'_sync:'), 1)
            self.assertEqual(self.controller.model.status.mode, 'unknown')
            offered = await self.cli('action', 'build.run', '{"arguments":""}')
            await self.cli('action', 'app.reject-confirmation', json.dumps({'token': offered['result']['confirmations'][0]['token']}))
            self.assertEqual(b''.join(self.shell.writes[before:]), written)

    async def test_build_run_without_image_helper_types_the_inline_check_once(self):
        from src.nand2linux.tools.n2l_build_run import command, preparation
        from src.nand2linux.tools.tests.test_n2l_build_run import shell_preparation
        self.shell.execute = shell_preparation(Shell(self.shell.clock, prompt=b'# '), self.run_inbox, helper=False)
        async with self.app.run_test(size=(120, 40)):
            await self.cli('take-control')
            for action in ('console.connect', 'console.sync'):
                offered = await self.cli('action', action)
                await self.cli('job', offered['result']['job'], '--wait')
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': 24, 'sha256': self.run_digest,
                'direction': 'to-fpga', 'artifact': str(self.root / 'demo.elf')}
            offered = await self.cli('action', 'build.run', '{"arguments":""}')
            confirmed = await self.cli('confirm', offered['result']['confirmations'][0]['token'])
            done = (await self.cli('job', confirmed['result']['job'], '--wait'))['result']
            self.assertEqual(done['state'], 'succeeded', done)
            (helper, _), = preparation('/tmp/n2l-inbox/demo.elf', self.run_digest)
            (inline, _), = preparation('/tmp/n2l-inbox/demo.elf', self.run_digest, inline=True)
            self.assertEqual([line.split(b"; printf '\\n", 1)[0] for line in self.shell.lines[-4:]],
                             [b':', helper.encode(), inline.encode(), command('/tmp/n2l-inbox/demo.elf', self.run_digest, '')[0].encode()])
            self.assertEqual((self.run_inbox / 'demo.elf').stat().st_mode & 0o777, 0o700)

    async def check_run_preparation_refusal(self, failure):
        from src.nand2linux.tools.n2l_build_run import preparation
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            for action in ('console.connect', 'console.sync'):
                offered = await self.cli('action', action)
                await self.cli('job', offered['result']['job'], '--wait')
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': len(self.run_bytes),
                'sha256': self.run_digest, 'source_revision': self.workbench.source_revision}
            steps = preparation('/tmp/n2l-inbox/demo.elf', self.run_digest)
            execute = self.shell.execute
            seen = []
            entered, release = threading.Event(), threading.Event()
            def refuse(command):
                seen.append(command)
                if command == steps[-1][0]:
                    if failure == 'cancel':
                        entered.set()
                        if not release.wait(BARRIER_SECONDS): raise RuntimeError('test preparation gate timeout')
                    if failure == 'chmod':
                        return (self.run_digest + '  -\r\nN2LRUN:chmod\r\n').encode(), b'0'
                    if failure == 'selection': self.workbench.source_revision += 1
                    if failure == 'controls':
                        from src.nand2linux.tools.n2l_live_session import Controls
                        self.controller.live_controls = Controls()
                return execute(command)
            self.shell.execute = refuse
            if failure == 'hash': (self.run_inbox / 'demo.elf').write_bytes(b'changed guest bytes')
            offered = await self.cli('action', 'build.run', '{"arguments":""}')
            accepted = await self.cli('confirm', offered['result']['confirmations'][0]['token'])
            if failure == 'cancel':
                try:
                    await self.settle(pilot, entered.is_set, 'last checked preparation step did not start')
                    self.assertEqual(self.app._guided['stage'], 'preparing program')
                    await self.cli('action', 'app.cancel-job', json.dumps({'job': accepted['result']['job']}))
                finally:
                    release.set()
            job = (await self.cli('job', accepted['result']['job'], '--wait'))['result']
            if failure == 'cancel': self.assertEqual(job['state'], 'cancelled', job)
            self.assertNotEqual(job['state'], 'succeeded', job)
            self.assertNotEqual((job['result'] or {}).get('status'), 'command sent')
            self.assertEqual(seen, [':', steps[0][0]], 'one check command, no launch')
            if failure in ('hash', 'chmod'):
                self.assertIn({'hash': 'SHA-256 differs', 'chmod': 'chmod 0700'}[failure], job['error']['message'])
            self.assertNotIn(b'/tmp/n2l-inbox/demo.elf', self.shell.lines)
            self.assertIsNone(self.app._keyboard_run)
            self.assertIsNone(self.app._guided)
            if failure == 'hash':
                self.assertNotEqual((self.run_inbox / 'demo.elf').stat().st_mode & 0o777, 0o700)
            if failure == 'controls': self.controller.live_controls = None

    async def test_run_changed_guest_hash_stops_before_chmod_and_launch(self):
        await self.check_run_preparation_refusal('hash')

    async def test_run_failed_chmod_stops_launch(self):
        await self.check_run_preparation_refusal('chmod')

    async def test_run_selection_changed_during_preparation_stops_launch(self):
        await self.check_run_preparation_refusal('selection')

    async def test_run_controls_changed_during_preparation_stops_launch(self):
        await self.check_run_preparation_refusal('controls')

    async def test_run_cancel_during_last_preparation_step_stops_launch(self):
        await self.check_run_preparation_refusal('cancel')

    async def test_cli_transcript_pages_reach_recent_output_and_reject_bad_bounds(self):
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            self.controller.model.output[:] = [f'line {i}' for i in range(200)]
            self.controller.model.log[:] = [f'message {i}' for i in range(200)]
            first = (await self.cli('action', 'view.transcript', '{}'))['result']['value']
            self.assertEqual(first['messages']['entries'], [f'message {i}' for i in range(100, 132)])
            for kind, prefix in (('lines', 'line'), ('messages', 'message')):
                entries = []; offset = 0
                while offset < 100:
                    args = json.dumps({'kind': kind, 'offset': offset, 'limit': 64})
                    page = (await self.cli('action', 'view.transcript-page', args))['result']['value']
                    entries.extend(page['entries']); offset = page['next']
                    self.assertEqual(page['total'], 100)
                self.assertEqual(entries, [f'{prefix} {i}' for i in range(100, 200)])
            for kind, offset, limit in (('raw', 0, 32), ('lines', -1, 32), ('lines', 0, 65)):
                result = await self.cli('action', 'view.transcript-page',
                                        json.dumps({'kind': kind, 'offset': offset, 'limit': limit}), ok=False)
                self.assertEqual(result['error']['code'], 'invalid_arguments')
            self.assertEqual(self.opened, [])

    async def test_build_run_short_uart_write_is_unresolved_and_never_replayed(self):
        async with self.app.run_test(size=(120, 40)):
            await self.cli('take-control')
            connected = await self.cli('action', 'console.connect')
            await self.cli('job', connected['result']['job'], '--wait')
            synced = await self.cli('action', 'console.sync')
            await self.cli('job', synced['result']['job'], '--wait')
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': 24, 'sha256': self.run_digest,
                'direction': 'to-fpga', 'artifact': str(self.root / 'demo.elf')}
            offer = await self.cli('action', 'build.run', '{"arguments":""}')
            before = len(self.shell.writes)
            accepted = bytearray()
            def partial(data):
                if len(accepted) == 10:
                    return 0
                accepted.extend(data)
                return 1
            original_input = self.controller.session.input
            def partial_input(*args, **kwargs):
                self.shell.write = partial
                return original_input(*args, **kwargs)
            self.controller.session.input = partial_input
            confirmed = await self.cli('confirm', offer['result']['confirmations'][0]['token'])
            done = (await self.cli('job', confirmed['result']['job'], '--wait'))['result']
            self.assertEqual(done['state'], 'unresolved')
            self.assertNotEqual((done['result'] or {}).get('status'), 'command sent')
            self.assertEqual(self.controller.session.status.health, 'faulted')
            self.assertEqual(self.controller.model.status.health, 'faulted')
            self.assertEqual(b''.join(self.shell.writes[before:]).count(b'_sync:'), 1)
            self.assertEqual(len(accepted), 10)

    async def test_build_run_refuses_files_unknown_and_busy_shell_without_input(self):
        async with self.app.run_test(size=(120, 40)):
            await self.cli('take-control')
            connected = await self.cli('action', 'console.connect')
            await self.cli('job', connected['result']['job'], '--wait')
            synced = await self.cli('action', 'console.sync')
            await self.cli('job', synced['result']['job'], '--wait')
            self.app._timer.pause()
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': 24, 'sha256': self.run_digest}
            before = len(self.shell.writes)
            self.app._files_mode = {'stage': 'active'}
            self.assertEqual((await self.cli('action', 'build.run', '{"arguments":""}', ok=False))['error']['code'], 'unavailable')
            self.app._files_mode = None
            self.controller.model.status.mode = 'unknown'
            offered = await self.cli('action', 'build.run', '{"arguments":""}')
            await self.cli('action', 'app.reject-confirmation', json.dumps({'token': offered['result']['confirmations'][0]['token']}))
            self.controller.model.status.mode = 'linux'
            self.controller.model.status.health = 'busy'
            self.assertEqual((await self.cli('action', 'build.run', '{"arguments":""}', ok=False))['error']['code'], 'unavailable')
            self.assertEqual(len(self.shell.writes), before)

    async def test_build_run_button_uses_same_confirmation_and_exact_input(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            connected = await self.cli('action', 'console.connect')
            await self.cli('job', connected['result']['job'], '--wait')
            synced = await self.cli('action', 'console.sync')
            await self.cli('job', synced['result']['job'], '--wait')
            self.app.control.take('tui')
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': 24, 'sha256': self.run_digest,
                'direction': 'to-fpga', 'artifact': str(self.root / 'demo.elf')}
            self.app.action_tab('build')
            self.app.q('#build-arguments').value = 'arg'
            # This fixture injects a receipt outside the application workflow.
            # Project it before clicking; elapsed time alone is not UI readiness.
            self.app.refresh_build()
            button = self.app.q('#build-run')
            # A tick can re-project Build and move Run between hit test and click,
            # so hold the tick from readiness until the click lands.
            self.app._timer.pause()
            def hittable():
                region = button.region
                if not (self.app.q('#tabs').active == 'build' and not button.disabled
                        and region.width > 0 and region.height > 0
                        and 0 <= region.x < region.right <= self.app.size.width
                        and 0 <= region.y < region.bottom <= self.app.size.height):
                    return None
                offset = (region.width // 2, region.height // 2)
                hit = self.app.get_widget_at(region.x + offset[0], region.y + offset[1])[0] is button
                return (tuple(region), offset) if hit else None
            # Build's browser can put Run below the fold. Focus Run (focusing a
            # button scrolls its row) and scroll it into view, then click only
            # once its hit-tested region is unchanged across a pause with no new
            # scroll requested: a scroll still pending when MouseDown is
            # processed would move Run before the Click event lands.
            button.focus()
            button.scroll_visible(animate=False, force=True)
            previous = current = None
            stable = False
            deadline = time.monotonic() + WAIT_SECONDS
            while time.monotonic() < deadline:
                await pilot.pause(0.05)
                current = hittable()
                if current is not None and current == previous:
                    stable = True    # two consecutive hit-tested geometries match
                    break
                if current is None:
                    button.scroll_visible(animate=False, force=True)
                previous = current
            self.assertTrue(stable, f'Run is not stably laid out/hittable: {button.region}, disabled={button.disabled}')
            offset = current[1]
            before = len(self.shell.writes)
            self.assertTrue(await pilot.click('#build-run', offset=offset))
            await pilot.pause()
            self.app._timer.resume()
            pending = self.app.control.confirmations('tui')
            self.assertEqual(len(pending), 1)
            self.assertIn('/tmp/n2l-inbox/demo.elf arg', pending[0]['description'])
            self.assertEqual(len(self.shell.writes), before)
            job = self.app.control.pending[pending[0]['token']]['_job']
            await pilot.click('#confirm-yes')
            await self.settle(pilot, lambda: self.app.control.jobs[job]['state'] in ('succeeded', 'failed', 'unresolved'),
                              f'Run job still active: {self.app.control.jobs[job]}')
            self.assertEqual(self.app.control.jobs[job]['state'], 'succeeded', self.app.control.jobs[job])
            self.assertTrue(b''.join(self.shell.writes[before:]).endswith(b'arg\n'))

    async def test_cli_guest_delete_confirmation_invalidates_copied_run(self):
        from src.nand2linux.tools.tests.test_n2l_workbench_remote import Mailbox
        from src.nand2linux.tools import n2l_workbench_wire as f, n2l_workbench_child_wire as cw
        mail = Mailbox(f, cw)
        mail.file_ready = mail.file_delete = True
        async with self.app.run_test(size=(120, 40)):
            self.app._timer.pause()
            await self.cli('take-control')
            self.workbench.attach_remote(mail, f, cw)
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': 4, 'sha256': 'e' * 64}
            with patch.object(self.workbench, 'remote_command') as send:
                offered = await self.cli('action', 'files.command.delete-guest',
                                         '{"arguments":"/tmp/n2l-inbox/demo.elf"}')
                self.assertIsNotNone(self.app._build_copy_receipt)
                self.assertEqual(send.call_count, 0)
                await self.cli('confirm', offered['result']['confirmations'][0]['token'])
                send.assert_called_once_with('delete-guest /tmp/n2l-inbox/demo.elf')
                self.assertIsNone(self.app._build_copy_receipt)

    async def test_subprocess_discover_ownership_connect_sync_job_and_restart(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            found = await self.cli('discover')
            self.assertEqual(len(found['result']), 1)
            state = await self.cli('state')
            self.assertEqual(state['result']['control']['mode'], 'tui')
            rejected = await self.cli('action', 'console.connect', ok=False)
            self.assertEqual(rejected['error']['code'], 'not_owner')
            self.assertEqual(self.opened, [])
            await self.cli('take-control')
            response = await self.cli('action', 'console.connect')
            job = response['result']['job']
            self.assertIsInstance(job, str)
            done = await self.cli('job', job, '--wait')
            self.assertEqual(done['result']['state'], 'succeeded')
            events = [e for e in self.app.control.events if e['job'] == job]
            self.assertEqual({e['data']['state'] for e in events}, {'running', 'succeeded'})
            self.assertTrue(all(e['source'] == 'cli' and e['caller'] == done['result']['controller'] for e in events))
            self.assertNotEqual(done['result']['controller'], 'TUI')
            action_events = [e for e in self.app.control.events if e['action'] == 'console.connect']
            self.assertTrue(all(e['source'] == 'cli' and e['caller'] == done['result']['controller'] for e in action_events))
            from datetime import datetime
            datetime.fromisoformat(self.app.control.control_state('tui')['last_activity'])
            await self.run_job(await self.cli('action', 'console.sync'))
            state = await self.cli('state')
            self.assertEqual(state['result']['status']['mode'], 'linux')
            self.assertEqual(self.opened, ['FAKE-LCC'])
            self.assertEqual(stat.S_IMODE(self.session_file.stat().st_mode), 0o600)
            self.app.control.take('tui')
            rejected = await self.cli('action', 'console.command.exec', '{"arguments":"pwd"}', ok=False)
            self.assertEqual(rejected['error']['code'], 'stale_generation')
            await self.cli('action', 'view.tab', '{"pane":"linux"}')
            await pilot.pause()
            self.assertEqual(self.app.q('#tabs').active, 'linux')
            self.app._build_copy_receipt = {'session': self.controller.session,
                'path': '/tmp/n2l-inbox/demo.elf', 'bytes': 24, 'sha256': 'd' * 64}
            first_instance = self.app.control.instance
        self.controller.disconnect()
        replacement = ui.build_app(Controller(), Workbench(self.root))
        async with replacement.run_test(size=(120, 40)):
            self.assertNotEqual(first_instance, replacement.control.instance)
            self.assertEqual(replacement.control.owner, 'tui')
            self.assertIsNone(replacement._build_copy_receipt)
            await self.cli('state', ok=False)  # never retarget old saved session
            self.assertEqual(self.opened, ['FAKE-LCC'])

    async def test_subprocess_files_state_and_exclusive_selection_without_board_io(self):
        (self.root / 'host.txt').write_bytes(b'host')
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            await self.cli('take-control')
            await self.cli('action', 'view.tab', '{"pane":"linux"}')
            def loaded():
                self.workbench.poll()
                return self.workbench.loaded
            await self.settle(pilot, loaded, 'workbench listing not loaded')
            host_index = next(i for i, entry in enumerate(self.workbench.entries) if entry.name == 'host.txt')
            await self.cli('action', 'files.select-item', json.dumps({'side': 'host', 'index': host_index}))
            state = (await self.cli('state'))['result']['files']
            self.assertEqual(state['checked']['host'], ['host.txt'])
            self.assertEqual(state['active_source'], 'host')
            self.assertEqual(state['destinations']['fpga'], '/tmp/n2l-inbox')
            self.assertEqual(self.opened, [])
            self.assertIsNone(self.controller.session)

    async def test_return_waits_for_matching_release_and_shell_sync(self):
        await self.check_return_handback()

    async def test_return_release_failure_is_unresolved(self):
        await self.check_return_handback(release_error=True)

    async def test_return_shell_failure_preserves_release(self):
        await self.check_return_handback(sync_error=True)

    async def check_return_handback(self, release_error=False, sync_error=False):
        import threading
        from src.nand2linux.tools.n2l_live_session import Controls
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            connected = await self.cli('action', 'console.connect')
            await self.cli('job', connected['result']['job'], '--wait')
            c = self.controller
            controls = c.live_controls = Controls()
            c.bridge_info = {'token': '12345678'}
            def bridge(**kwargs):
                c.session.status.mode = 'bridge'
                c.session.status.health = 'ok'
                entered.set()
                if not release.wait(BARRIER_SECONDS):
                    raise RuntimeError('test release timeout')
                if release_error:
                    raise core.ConsoleError('release test failure')
                c.session.status.mode = 'linux'
                return {'released': True, 'token': '12345678'}
            c.session.bridge = bridge
            if sync_error:
                def failed_sync():
                    c.session.status.health = 'faulted'
                    raise core.ConsoleError('shell readiness test failure')
                c.session.sync_linux = failed_sync
            c.submit('bridge')
            self.assertTrue(await asyncio.to_thread(entered.wait, WAIT_SECONDS))
            await self.settle(pilot, lambda: c.model.status.mode == 'bridge', 'bridge mode not observed')
            response = await self.cli('action', 'console.return')
            job = response['result']['job']
            await self.cli('confirm', response['result']['confirmations'][0]['token'])
            self.assertTrue(controls.exit.is_set())
            await pilot.pause(0.1)
            self.assertEqual((await self.cli('job', job))['result']['state'], 'running')
            # A different worker receipt cannot finish this return.
            self.app.control.tracker.lifecycle('console', 'finished', c.operation_id + 10, 'bridge', {'released': True}, None)
            self.assertEqual((await self.cli('job', job))['result']['state'], 'running')
            self.app.control.take('tui')
            release.set()
            done = await self.cli('job', job, '--wait')
            self.assertEqual(done['result']['state'], 'unresolved' if release_error or sync_error else 'succeeded')
            if not release_error:
                self.assertTrue(done['result']['result']['bridge_released'])
                self.assertIn('sync', c.results)
            else:
                self.assertNotIn('sync', c.results)
            c.session.status.mode = c.model.status.mode = 'linux'
            self.assertTrue(all(e['caller'] == done['result']['controller'] for e in self.app.control.events if e['job'] == job))
        self.controller.disconnect()

    async def test_finish_files_receipt_survives_bridge_resume(self):
        import threading
        import time
        from src.nand2linux.tools.n2l_live_session import Controls
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            connected = await self.cli('action', 'console.connect')
            await self.cli('job', connected['result']['job'], '--wait')
            c = self.controller
            controls = c.live_controls = Controls()
            def workbench(*args, **kwargs):
                c.session.status.mode = 'live'
                c.session.status.health = 'ok'
                entered.set()
                if not release.wait(BARRIER_SECONDS):
                    raise RuntimeError('test release timeout')
                c.session.status.mode = 'linux'
                return {}  # The real workbench returns only after END + livesync.
            c.session.workbench = workbench
            c.submit('workbench', (b'', dict(sha256='', guest='', confirmation='', console_input='legacy')))
            self.assertTrue(await asyncio.to_thread(entered.wait, WAIT_SECONDS))
            await self.settle(pilot, lambda: c.model.status.mode == 'live', 'live mode not observed')
            self.app._files_mode = dict(stage='active', session=c.session, resume=True,
                                       relay_controls=controls, started=time.monotonic(), _control_job='previous-files-start')
            resumed = []
            submit = self.app.submit_command
            def resume(command):
                if command == '/bridge':
                    resumed.append(command)
                    c.live_controls = Controls()
                    c.model.status.mode = 'bridge'
                    c.model.status.health = 'busy'
                else:
                    return submit(command)
            self.app.submit_command = resume
            response = await self.cli('action', 'files.finish')
            job = response['result']['job']
            await self.cli('confirm', response['result']['confirmations'][0]['token'])
            await pilot.pause(0.1)
            self.assertEqual((await self.cli('job', job))['result']['state'], 'running')
            release.set()
            done = await self.cli('job', job, '--wait')
            self.assertEqual(done['result']['state'], 'succeeded')
            self.assertEqual(resumed, ['/bridge'])
            self.assertIsNone(self.app._files_mode)
            self.assertIsNot(c.live_controls, controls)
            c.model.status.mode = c.session.status.mode = 'linux'
        self.controller.disconnect()

    async def test_discovery_tolerates_delayed_live_loop_response(self):
        # Deterministic scheduling delay beyond a 200 ms probe:
        # the actual mounted server and actual CLI must still find this run.
        connection = self.app.control.connection
        async def delayed_connection(reader, writer):
            await asyncio.sleep(0.35)
            await connection(reader, writer)
        self.app.control.connection = delayed_connection
        async with self.app.run_test(size=(120, 40)):
            found = await self.cli('discover')
            self.assertEqual([v['instance'] for v in found['result']], [self.app.control.instance])
            response = await self.cli('take-control')
            self.assertEqual(response['result']['mode'], 'cli')
            self.assertEqual(self.opened, [])

    async def test_direct_control_buttons_have_interaction_audit(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            for bid in ('menu-extra-0', 'menu-extra-1', 'menu-extra-2'):
                await pilot.click('#group-control')
                before = self.app.control.sequence
                await pilot.click('#' + bid)
                await pilot.pause()
                events = [e for e in self.app.control.events if e['seq'] > before]
                clicks = [e for e in events if e['kind'] == 'interaction']
                self.assertTrue(any(e['data'].get('interaction') == bid and e['caller'] == 'TUI' and e['source'] == 'tui' for e in clicks))
                if bid == 'menu-extra-2':
                    self.assertEqual(type(self.app.screen).__name__, 'ActivityScreen')
                    await pilot.press('escape')
            self.assertEqual(self.app.control.owner, 'tui')

    async def test_discovery_timeout_is_not_absent_or_single_instance(self):
        async with self.app.run_test(size=(120, 40)):
            # A timed-out private endpoint may still be live. Do not silently
            # select another instance or misreport that there are none.
            with patch.object(protocol, 'rpc', side_effect=TimeoutError):
                with self.assertRaises(protocol.ControlError) as caught:
                    protocol.discover()
            self.assertEqual(caught.exception.code, 'timeout')

    async def test_dedup_confirmation_takeover_and_redaction(self):
        async with self.app.run_test(size=(120, 40)):
            await self.cli('state')
            await self.cli('take-control')
            credentials = json.loads(self.session_file.read_text())
            count = []
            # Exercise the production confirmation mechanism with a bounded
            # deterministic effect; GUI callback captured before takeover.
            actor = credentials['session']
            token = self.app.control.add_confirmation(actor, 'files.delete', {}, lambda: count.append(1), 'delete preview')
            response = await self.cli('confirm', token)
            self.assertEqual(count, [1])
            label = self.app.control.label(actor)
            self.assertTrue(all(e['caller'] == label for e in self.app.control.events if e['kind'] in ('takeover-attempt', 'takeover', 'confirm-attempt', 'confirmed')))
            await self.cli('confirm', token, ok=False)
            stale = self.app.control.add_confirmation(actor, 'files.delete', {}, lambda: count.append(2), 'delete preview')
            self.app.control.take('tui')
            await self.cli('confirm', stale, ok=False)
            self.assertEqual(count, [1])
            for invalid in ({'session': []}, {'id': []}):
                malformed = dict(v=1, id=999, op='state', instance=credentials['instance'], session=actor)
                malformed.update(invalid)
                reply = await asyncio.to_thread(protocol.rpc, self.app.control.path, malformed)
                self.assertFalse(reply['ok'])
                self.assertIn(reply['error']['code'], ('invalid_request', 'invalid_arguments'))
                self.assertIsNone(self.app.control.request_id)
            # Raw retries test identical cached payload and conflicting/expired IDs.
            req = {'v': 1, 'id': 1000, 'op': 'take-control', 'instance': credentials['instance'], 'session': actor, 'mode': 'cli'}
            first = await asyncio.to_thread(protocol.rpc, self.app.control.path, req)
            again = await asyncio.to_thread(protocol.rpc, self.app.control.path, req)
            self.assertEqual(first['result'], again['result'])
            changed = await asyncio.to_thread(protocol.rpc, self.app.control.path, dict(req, mode='tui'))
            self.assertEqual(changed['error']['code'], 'request_conflict')
            text = self.app.control.log_path.read_text()
            self.assertNotIn(actor, text)
            self.assertNotIn(token, text)
            self.assertNotIn(stale, text)

    async def test_multiple_instances_explicit_attach_and_shell_lifetime(self):
        other = ui.build_app(Controller(), Workbench(self.root))
        async with self.app.run_test(size=(120, 40)):
            async with other.run_test(size=(120, 40)):
                found = await self.cli('discover')
                self.assertEqual(len(found['result']), 2)
                await self.cli('attach', ok=False)
                await self.cli('--instance', self.app.control.instance, 'attach')
                await self.cli('state')
                process = await asyncio.create_subprocess_exec(sys.executable, '-m', 'src.nand2linux.tools.n2l_console_cli',
                    '--session-file', str(self.session_file), 'shell', stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                stdout, stderr = await asyncio.wait_for(process.communicate(b'state\nexit\n'), CLI_SECONDS)
                self.assertEqual(process.returncode, 0, stderr)
                self.assertEqual(len(stdout.splitlines()), 2)
                self.assertTrue(self.app.is_running)
                self.assertEqual(self.opened, [])

    async def test_registry_button_parity_and_backend_predicates(self):
        from src.nand2linux.tools.n2l_console_actions import BUTTONS
        async with self.app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            for bid, name in BUTTONS.items():
                self.assertIn(name, self.app.control.actions)
                self.assertEqual(not self.app.q('#' + bid).disabled, self.app.control.available(name, 'tui')[0], bid)
            # Widget tampering cannot authorize an unavailable backend action.
            self.app.q('#action-sync').disabled = False
            with self.assertRaises(protocol.ControlError):
                self.app.control.invoke('console.sync', {})
            self.assertEqual(self.opened, [])
            capabilities = await self.cli('capabilities')
            self.assertEqual(set(capabilities['result']), set(self.app.control.actions))
            # Every mutating action has an actual owner gate, including actions
            # currently unavailable for another domain reason.
            attachment = self.app.control.request({'v': 1, 'id': 1, 'op': 'attach', 'instance': self.app.control.instance})
            for name, action in self.app.control.actions.items():
                if action.mutate:
                    args = {key: kind() for key, kind in action.fields.items()}
                    with self.assertRaises(protocol.ControlError) as refused:
                        self.app.control.invoke(name, args, attachment['session'])
                    self.assertEqual(refused.exception.code, 'not_owner', name)
            # Literal buttons cannot be added without an attached equivalent.
            import ast
            tree = ast.parse(Path(ui.__file__).read_text())
            ids = {kw.value.value for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Name) and node.func.id == 'Button'
                   for kw in node.keywords if kw.arg == 'id' and isinstance(kw.value, ast.Constant)}
            direct = {'confirm-yes': 'app.confirm', 'confirm-no': 'app.reject-confirmation',
                     'help-close': 'view.close', 'activity-close': 'view.close',
                     'preview-close': 'view.preview-close', 'setup-connect': 'settings.save',
                     'setup-save': 'settings.save', 'setup-cancel': 'view.close',
                     'stage-action': 'pipeline.inspect', 'stage-close': 'view.close',
                     'control-take': 'app.release-control', 'control-follow': 'view.follow',
                     'control-activity': 'view.activity', 'group-close': 'view.close',
                     'vga-keyboard': 'input.enter',
                     'build-up': 'build.browse-up', 'build-prev': 'build.browse-page',
                     'build-next': 'build.browse-page', 'script-close': 'view.close'}
            presentation_only = {'group-control', 'group-left', 'group-right', 'vga-detail'}
            # The owner answers Script Doctor board questions in the TUI only (DOCTOR.md "Script Doctor"):
            # an attached equivalent would let a CLI approve a board action.
            owner_dialog_only = {'doctor-yes', 'doctor-skip', 'doctor-stop', 'script-stop'}
            self.assertLessEqual(ids, set(BUTTONS) | set(direct) | presentation_only | owner_dialog_only)
            # Parameterized navigation and direct/modal controls still name
            # actual shared registry actions; they are not presentation-only.
            for action in direct.values():
                self.assertIn(action, self.app.control.actions)
            # Group and popup action names are finite and resolve through the same registry.
            self.assertEqual(set(ui.GROUP_STAGES), {'fpga', 'uart', 'linux', 'vga', 'build'})
            self.assertEqual({key for values in ui.GROUP_STAGES.values() for key in values}, set(ui.pipeline.ORDER))
            for entries in ui.GROUP_EXTRA.values():
                for _, name in entries:
                    if name == 'control.take':
                        self.assertTrue(callable(self.app.control.take))
                        continue
                    actual = 'view.tab' if name == 'view.tab:build' else name
                    self.assertIn(actual, self.app.control.actions)


    async def test_running_job_survives_takeover_and_new_owner_cancels(self):
        import threading
        entered, release = threading.Event(), threading.Event()
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            await self.run_job(await self.cli('action', 'console.connect'))
            await self.run_job(await self.cli('action', 'console.sync'))
            execute = self.shell.execute
            def blocked(command):
                if command == 'slow-test-secret':
                    entered.set()
                    if not release.wait(BARRIER_SECONDS):
                        raise AssertionError('test barrier timeout')
                return execute(command)
            self.shell.execute = blocked
            result = await self.cli('action', 'console.command.exec', '{"arguments":"slow-test-secret"}')
            job = result['result']['job']
            self.assertTrue(await asyncio.to_thread(entered.wait, WAIT_SECONDS))
            second = self.root / 'second.json'
            await self.cli('take-control', session=second)
            self.assertEqual((await self.cli('job', job, session=second))['result']['state'], 'running')
            await self.cli('action', 'console.command.exec', '{"arguments":"pwd"}', session=second, ok=False)
            await self.cli('action', 'app.cancel-job', json.dumps({'job': job}), session=second)
            self.assertEqual((await self.cli('job', job, session=second))['result']['state'], 'cancelling')
            release.set()
            done = await self.cli('job', job, '--wait', session=second)
            self.assertEqual(done['result']['state'], 'cancelled')
            self.assertTrue(all(e['caller'] == done['result']['controller'] for e in self.app.control.events if e['job'] == job))
            self.assertEqual(self.opened, ['FAKE-LCC'])
            self.assertNotIn('slow-test-secret', self.app.control.log_path.read_text())
        release.set()
        self.controller.disconnect()

    async def test_real_send_preview_invalidated_by_file_change_and_takeover(self):
        from src.nand2linux.tools.tests.test_n2l_console_app import Controls
        from src.nand2linux.tools import n2l_workbench_wire as f, n2l_workbench_child_wire as cw
        (self.root / 'payload.txt').write_text('original')
        controls = Controls()
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            await self.run_job(await self.cli('action', 'console.connect'))
            await self.run_job(await self.cli('action', 'console.sync'))
            self.workbench.attach_remote(controls, f, cw)
            await self.cli('action', 'host.refresh')
            await self.settle(pilot, lambda: any(e.name == 'payload.txt' for e in self.workbench.entries),
                              'payload.txt not listed')
            index = next(i for i, e in enumerate(self.workbench.entries) if e.name == 'payload.txt')
            await self.cli('action', 'view.select', json.dumps({'area': 'host', 'index': index}))
            response = await self.cli('action', 'host.send')
            pending = response['result']['confirmations']
            self.assertEqual(len(pending), 1)
            self.assertEqual(type(self.app.screen).__name__, 'Screen')  # no agent-only modal
            self.assertEqual(controls.submitted, [])
            (self.root / 'payload.txt').write_text('changed')
            await self.cli('confirm', pending[0]['token'], ok=False)
            self.assertEqual(controls.submitted, [])
            # Drop failed workflow via its normal poll and retry a fresh preview.
            await self.settle(pilot, lambda: self.app._send is None, 'failed send workflow not dropped')
            response = await self.cli('action', 'host.send')
            stale = response['result']['confirmations'][0]['token']
            self.app.control.take('tui')
            await self.cli('confirm', stale, ok=False)
            self.assertEqual(controls.submitted, [])
        self.controller.disconnect()

    async def test_subprocess_file_publication_and_child_receipts_drive_jobs(self):
        from src.nand2linux.tools.tests.test_n2l_workbench_remote import Mailbox, RemoteTests
        from src.nand2linux.tools import n2l_workbench_wire as f, n2l_workbench_child_wire as cw
        payload = b'bounded data'
        (self.root / 'payload.txt').write_bytes(payload)
        mail = Mailbox(f, cw)
        mail.file_ready, mail.file_delete = True, True
        driver = RemoteTests('test_upload_explicit_reserve_run_and_true_exit')
        driver.f, driver.c, driver.mail = f, cw, mail
        driver.fgen = driver.cgen = driver.state = driver.publications = 0
        driver.bytes, driver.descriptor = bytearray(), bytearray()
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            self.workbench.attach_remote(mail, f, cw)
            driver.remote = self.workbench.remote
            await self.cli('action', 'host.refresh')
            await self.settle(pilot, lambda: any(e.name == 'payload.txt' for e in self.workbench.entries),
                              'payload.txt not listed')
            index = next(i for i, entry in enumerate(self.workbench.entries) if entry.name == 'payload.txt')
            await self.cli('action', 'view.select', json.dumps({'area': 'host', 'index': index}))
            await self.cli('action', 'host.select-data')
            started = await self.cli('action', 'files.command.upload-data', '{"arguments":"/host/payload 0600"}')
            job = started['result']['job']
            self.assertEqual((await self.cli('job', job))['result']['state'], 'running')
            driver.finish_upload()
            await pilot.pause(0.1)
            uploaded = (await self.cli('job', job, '--wait'))['result']
            self.assertEqual(uploaded['state'], 'succeeded')
            self.assertEqual(uploaded['result']['sha256'], hashlib.sha256(payload).hexdigest())
            self.assertEqual(bytes(driver.bytes), payload)
            self.assertEqual(driver.publications, 1)
            listed = await self.cli('action', 'files.command.list', '{"arguments":"/host"}')
            while mail.file[1].operation != f.Operation.NEXT:
                driver.step_file()
            driver.step_file(state=7, sequence=0, offset=0)
            await pilot.pause(0.1)
            listing = (await self.cli('job', listed['result']['job'], '--wait'))['result']
            self.assertEqual(listing['state'], 'succeeded')
            self.assertEqual(listing['result'], {'status': '0 entries in /host'})
            self.assertIsNone(listing['progress']['total'])
            self.assertIsNone(listing['progress']['current'])
            destination = self.root / 'roundtrip.txt'
            reading = await self.cli('action', 'files.command.download', json.dumps({
                'arguments': f'/host/payload {destination}'}))
            while mail.file[1].operation != f.Operation.NEXT:
                driver.step_file()
            driver.step_file(state=5, sequence=0, offset=0, count=len(payload), data=payload)
            driver.step_file(state=7, sequence=1, offset=len(payload), count=0,
                             data=hashlib.sha256(payload).digest())
            await pilot.pause(0.1)
            downloaded = (await self.cli('job', reading['result']['job'], '--wait'))['result']
            self.assertEqual(downloaded['state'], 'succeeded')
            self.assertEqual(downloaded['result']['path'], str(destination))
            self.assertEqual(downloaded['result']['sha256'], hashlib.sha256(payload).hexdigest())
            self.assertEqual(destination.read_bytes(), payload)
            reserved = await self.cli('action', 'files.command.reserve', json.dumps({'arguments': json.dumps({'argv': ['/tmp/hello'], 'cwd': '/tmp'})}))
            while mail.child:
                driver.step_child()
            self.assertEqual((await self.run_job(reserved))['state'], 'succeeded')
            planned = await self.cli('action', 'files.command.run')
            self.assertIsNone(mail.child)
            confirmation = planned['result']['confirmations'][0]['token']
            running = await self.cli('confirm', confirmation)
            driver.step_child()
            await pilot.pause(0.1)
            child_job = running['result']['job']
            self.assertEqual((await self.cli('job', child_job))['result']['state'], 'running')
            # Only the actual asynchronous, acknowledged child exit completes it.
            driver.cgen += 1
            driver.remote.complete('child', cw.Event(driver.cgen, cw.Operation.RUN, cw.State.EXITED, code=0))
            await pilot.pause(0.1)
            self.assertEqual((await self.cli('job', child_job, '--wait'))['result']['state'], 'succeeded')
            self.assertEqual(self.opened, [])

    async def test_protocol_bounds_evicted_request_ids_and_attachment_capacity(self):
        async with self.app.run_test(size=(120, 40)):
            await self.cli('state')
            credentials = json.loads(self.session_file.read_text())
            base = {'v': 1, 'op': 'state', 'instance': credentials['instance'], 'session': credentials['session']}
            for number in range(100, 230):
                self.app.control.request(dict(base, id=number))
            with self.assertRaisesRegex(protocol.ControlError, 'outcome'):
                self.app.control.request(dict(base, id=100))
            with self.assertRaises(protocol.ControlError):
                self.app.control.request(dict(base, id=300, unexpected='field'))
            with self.assertRaises(protocol.ControlError):
                self.app.control.request(dict(base, id=True))
            for _ in range(protocol.MAX_SESSIONS - len(self.app.control.sessions)):
                self.app.control.request({'v': 1, 'id': 1, 'op': 'attach', 'instance': self.app.control.instance})
            with self.assertRaisesRegex(protocol.ControlError, 'limit'):
                self.app.control.request({'v': 1, 'id': 1, 'op': 'attach', 'instance': self.app.control.instance})
            reader, writer = await asyncio.open_unix_connection(str(self.app.control.path))
            writer.write(b'x' * (protocol.FRAME_LIMIT + 1) + b'\n')
            await writer.drain()
            reply = json.loads(await reader.readline())
            self.assertEqual(reply['error']['code'], 'too_large')
            writer.close(); await writer.wait_closed()
            self.assertEqual(self.opened, [])

    async def test_cli_sync_failure_keeps_bridge_release_evidence(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            self.app._timer.pause()
            state = {'stage': 'syncing', 'session': self.controller.session, 'bridge_released': True,
                     'started': 0, 'resume': True}
            self.app._files_mode = state
            self.controller.model.status.health = 'faulted'
            self.controller.results['sync'] = {'result': None, 'error': 'no shell prompt', 'at': 1}
            self.app.advance_files_mode()
            self.assertEqual(state['stage'], 'blocked; shell sync unproven')
            self.assertTrue(state['bridge_released'])
            self.assertIsNone(self.app._screen)
            self.assertEqual(self.opened, [])

    async def test_idle_follow_and_explicit_follow(self):
        async with self.app.run_test(size=(120, 40)) as pilot:
            await self.cli('take-control')
            self.app.control.last_human = __import__('time').monotonic()
            await self.cli('action', 'host.refresh')
            self.assertEqual(self.app.q('#tabs').active, 'terminal')
            await self.cli('action', 'view.follow', '{"mode":"on"}')
            await pilot.pause()
            self.assertEqual(self.app.q('#tabs').active, 'linux')
            self.app.control.take('tui')
            await self.cli('action', 'view.tab', '{"pane":"terminal"}')
            self.assertEqual(self.app.q('#tabs').active, 'terminal')

    async def test_malformed_gap_rotation_and_log_failure(self):
        async with self.app.run_test(size=(120, 40)):
            reader, writer = await asyncio.open_unix_connection(str(self.app.control.path))
            writer.write(b'{malformed}\n'); await writer.drain()
            response = json.loads(await reader.readline())
            self.assertFalse(response['ok'])
            writer.close(); await writer.wait_closed()
            with patch.object(protocol, 'LOG_LIMIT', 1000):
                for _ in range(1100):
                    self.app.control.emit('state', mode='unknown')
            self.assertLessEqual(len(list(self.app.control.log_path.parent.glob('actions.jsonl*'))), 4)
            await self.cli('state')
            gap = await self.cli('events')
            self.assertTrue(gap['result']['gap'])
            self.assertEqual(len(gap['result']['events']), 128)
            await self.cli('take-control')
            with patch.object(protocol.os, 'open', side_effect=OSError('disk full')):
                with self.assertRaisesRegex(protocol.ControlError, 'intent'):
                    self.app.control.invoke('console.connect', {}, self.app.control.owner)
            self.assertEqual(self.opened, [])


if __name__ == '__main__':
    unittest.main()
