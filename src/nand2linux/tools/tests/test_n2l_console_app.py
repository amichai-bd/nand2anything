"""Textual console app: layout at several sizes, clickable tabs/buttons, gating and Files actions.

Runs headless through Textual's pilot; skipped when Textual is not importable (the plan mode
and the classic curses TUI never need it).
"""
import asyncio
import importlib.util
import json
import sys
import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path

from src.nand2linux.tools import n2l_console_app as app_module
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_workbench_child_wire as cw
from src.nand2linux.tools import n2l_workbench_wire as f
from src.nand2linux.tools.n2l_console_tui import Controller
from src.nand2linux.tools.n2l_workbench_ui import Workbench

HAS_TEXTUAL = importlib.util.find_spec('textual') is not None


class Controls:
    """Mailbox stand-in that records submissions and never transports."""
    def __init__(self):
        self.file_ready = True
        self.file_busy = False
        self.file_window = 3
        self.file_delete = True
        self.submitted = []

    def submit_file(self, job, item):
        self.submitted.append(('file', job, item))
        self.file_busy = True

    def submit_child(self, reservation, item):
        self.submitted.append(('child', reservation, item))


async def click(pilot, app, selector):
    """Press a section button the way a click does; sections below the fold are scrolled off the 40-row pilot screen."""
    app.query_one(selector).press()
    await pilot.pause()


async def until(pilot, ready, what, observe=None, timeout=30.0):
    """Pause until `ready()` is truthy and return it; fail naming `what` (and `observe()`) after `timeout` s.
    A fixed pause only fits an absence ("nothing was sent"); every expected state is waited for. The
    bound only stops a hung test: a full run under host load can take far longer than isolation."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not (value := ready()):
        if loop.time() > deadline:
            seen = f'; observed {observe()!r}' if observe else ''
            raise AssertionError(f'timed out after {timeout:g} s waiting for {what}{seen}')
        await pilot.pause(0.02)
    return value


def screen_name(app):
    """The top screen's class name once it has mounted: a just-pushed dialog has no content until its on_mount."""
    screen = app.screen
    return type(screen).__name__ if screen.is_mounted else 'mounting ' + type(screen).__name__


async def tap(pilot, app, selector):
    """Click `selector` once it is laid out, on screen and uncovered; a freshly pushed dialog is not yet."""
    from textual.errors import NoWidget
    def clickable():
        found = app.screen.query(selector)
        if not found:
            return False
        widget, region = found.first(), found.first().region
        if not region or region.offset not in app.screen.region:
            return False
        try:
            hit = app.get_widget_at(*region.offset)[0]
        except NoWidget:
            return False
        return hit is widget or widget in hit.ancestors
    await until(pilot, clickable, f'{selector} to be clickable', lambda: screen_name(app))
    await pilot.click(selector)


async def released(pilot, button):
    """A Textual Button ignores Enter and clicks while its `-active` click effect (a 0.2 s timer) lasts."""
    await until(pilot, lambda: not button.has_class('-active'), f'#{button.id} to be pressable again')


async def tab_shown(pilot, app, pane):
    """Wait for `pane` to be the active tab, then for the layout that follows it."""
    tabs = app.base.query_one('#tabs')
    await until(pilot, lambda: tabs.active == pane, f'the {pane} tab', lambda: tabs.active)
    await pilot.pause()


async def drained(pilot, controller):
    """Wait for a tick to take every queued worker event; the same tick paints the result."""
    await until(pilot, controller.progress.empty, 'a tick to take the queued worker events')
    await pilot.pause()


def status_text(app):
    """The status row's boxes as one line (hidden boxes excluded)."""
    return '  |  '.join(str(w.renderable) for w in app.query('#status .pill') if w.display)


def run(coro):
    return asyncio.run(coro)


def script_doctor_lines(controller):
    return [line for line in controller.model.log if line.startswith('Script Doctor')]


@unittest.skipUnless(HAS_TEXTUAL, 'textual not installed; run with workdir/dashboard/venv')
class ConsoleAppTests(unittest.TestCase):
    # Current Files/Build presentation and copy behavior: test_n2l_files_workspace_ui.py.
    def setUp(self):
        host.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='test130-app-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Every app built by a test remembers durations in a private file, never the repository's.
        from unittest.mock import patch as _patch
        history = _patch.object(app_module.pipeline, 'history_path', return_value=self.root / 'pipeline.json')
        history.start(); self.addCleanup(history.stop)
        (self.root/'hello.c').write_text('int main(void){return 0;}\n')
        (self.root/'note.txt').write_bytes(b'data\n')

    def compose(self):
        controller = Controller(port='COM9', output=str(self.root/'out'))
        workbench = Workbench(self.root)
        return controller, workbench, app_module.build_app(controller, workbench)

    def test_copy_estimate_is_partitioned_by_selected_and_active_files_backend(self):
        from unittest.mock import patch
        c, wb, app = self.compose()
        settings = {'files_backend': 'relay'}
        with patch.object(app, 'current_settings', return_value=settings):
            relay_key = app.copy_calibration_key()
            wb.copy_estimates.completed(relay_key, 1024, 10)
            self.assertIn('10.0', wb.copy_estimates.estimate(app.copy_calibration_key(), 1024))
            settings['files_backend'] = 'mailbox'
            self.assertIn('unavailable', wb.copy_estimates.estimate(app.copy_calibration_key(), 1024))
            wb.copy_estimates.completed(app.copy_calibration_key(), 1024, 4)
            self.assertIn('4.0', wb.copy_estimates.estimate(app.copy_calibration_key(), 1024))
            app._files_mode = {'backend': 'relay', 'stage': 'active'}
            self.assertEqual(app.copy_calibration_key(), relay_key)
            self.assertIn('10.0', wb.copy_estimates.estimate(app.copy_calibration_key(), 1024))
            app._files_mode = None
            self.assertIn('4.0', wb.copy_estimates.estimate(app.copy_calibration_key(), 1024))

    def test_mailbox_files_needs_no_sdk_and_exposes_no_interactive_child(self):
        import time
        from unittest.mock import patch
        from src.nand2linux.tools.n2l_mailbox_session import MailboxControls
        async def scenario():
            c, wb, app = self.compose()
            commands, operations = [], []
            async with app.run_test(size=(120, 40)):
                app._timer.pause()
                c.session = SimpleNamespace(passive_only=False)
                c.model.status.connection, c.model.status.mode, c.model.status.health = 'connected', 'linux', 'ok'
                with patch.object(app, 'current_settings', return_value={'sdk_manifest': '', 'files_backend': 'mailbox'}), \
                     patch.object(app, 'submit_command', side_effect=commands.append), \
                     patch.object(c, 'submit', side_effect=operations.append), \
                     patch.object(app, 'start_relay_build') as relay:
                    app.start_files_mode()
                    self.assertEqual(commands, ['/sync'])
                    c.results['sync'] = {'error': None, 'result': {}, 'at': time.monotonic()}
                    app.advance_files_mode()
                    self.assertEqual(operations, ['mailbox-files'])
                    relay.assert_not_called()
                    self.assertIsInstance(c.live_controls, MailboxControls)
                    c.thread = object(); c.model.status.mode = 'files'
                    c.live_controls.file_ready = c.live_controls.child_ready = True
                    app.advance_files_mode()
                    self.assertEqual(app._files_mode['stage'], 'active')
                    self.assertTrue(app.live_session())
                    self.assertFalse(app.live_routing())
                    from src.nand2linux.tools.n2l_console_actions import availability
                    self.assertFalse(availability(app.control, 'files.command.reserve')[0])
                    with self.assertRaisesRegex(ValueError, 'relay backend'):
                        wb.remote_command('reserve {"argv":["/bin/sh"],"cwd":"/"}')
                    state = app._files_mode
                    app.confirm_finish_files(state)
                    self.assertTrue(c.live_controls.exit.is_set())
                    c.thread = None; c.model.status.mode = 'linux'
                    c.results['mailbox-files'] = {'error': None, 'result': {'closed': True, 'released': True}, 'at': time.monotonic()}
                    app.advance_files_mode()
                    self.assertIsNone(app._files_mode)
                    self.assertIsNone(wb.remote)
                    relay.assert_not_called()
                c.session = None; c.live_controls = None
        run(scenario())

    def test_files_interval_requires_release_sync_ready_and_clean_handback(self):
        import time
        from unittest.mock import patch
        from src.nand2linux.tools.n2l_live_session import Controls as BridgeControls
        from src.nand2linux.tools.n2l_workbench_session import WorkbenchControls
        async def scenario():
            c, wb, app = self.compose()
            commands, builds = [], []
            async with app.run_test(size=(120, 40)) as pilot:
                app._timer.pause()
                c.session = SimpleNamespace(passive_only=False, bridge_shell_safe=True)
                c.model.status.connection, c.model.status.mode, c.model.status.health = 'connected', 'bridge', 'ok'
                old = BridgeControls(); old.active = True; c.live_controls = old
                c.bridge_info = {'token': '11223344'}
                c.pending_program = ('stale', {})
                with patch.object(app, 'current_settings', return_value={'sdk_manifest': 'verified-sdk', 'console_input': 'persistent-v1', 'files_backend': 'relay'}), \
                     patch.object(app, 'submit_command', side_effect=commands.append), \
                     patch.object(app, 'start_relay_build', side_effect=builds.append):
                    app.start_files_mode()
                    self.assertTrue(old.exit.is_set()); self.assertIsNone(c.pending_program)
                    self.assertFalse(app.live_routing()); self.assertEqual(commands, [])
                    old.active = False; c.model.status.mode = 'linux'
                    c.results['bridge'] = {'error': None, 'result': {'released': True, 'token': '11223344'}, 'at': time.monotonic()}
                    app.advance_files_mode(); self.assertEqual(commands, ['/sync']); self.assertEqual(builds, [])
                    c.results['sync'] = {'error': None, 'result': {'mode': 'linux'}, 'at': time.monotonic()}
                    app.advance_files_mode(); self.assertEqual(builds, ['verified-sdk'])
                    controls = WorkbenchControls(); c.live_controls = controls
                    wb.attach_remote(controls, f, cw)
                    c.model.status.mode = 'live'; c.thread = object()
                    app.advance_files_mode(); self.assertEqual(app._files_mode['stage'], 'launching')
                    controls.file_ready = True; controls.child_ready = True
                    app.advance_files_mode(); self.assertEqual(app._files_mode['stage'], 'active')
                    self.assertFalse(app.live_routing(), 'Files never implicitly starts a child')
                    controls.active = True  # matched explicit child RUNNING event
                    self.assertTrue(app.live_routing(), 'explicitly running relay child keeps keyboard capability')
                    app.live_put(b'x'); self.assertEqual(controls.take(1), b'x')
                    wb.remote.file_open = True
                    app.finish_files_mode(); self.assertIn('Finish or cancel', app.last_error)
                    self.assertFalse(controls.exit.is_set())
                    wb.remote.file_open = False
                    state = app._files_mode
                    app.confirm_finish_files(state); self.assertTrue(controls.exit.is_set())
                    self.assertFalse(app.live_routing())
                    controls.close_files(); c.thread = None; c.model.status.mode = 'linux'
                    c.results['workbench'] = {'error': None, 'result': {}, 'at': time.monotonic()}
                    app.advance_files_mode()
                    self.assertEqual(commands, ['/sync', '/bridge'])
                    self.assertIsNone(wb.remote); self.assertIsNone(app._files_mode)
        run(scenario())

    def test_files_reconnect_invalidates_every_stage_and_old_confirmation(self):
        import time
        from unittest.mock import patch
        from src.nand2linux.tools.n2l_workbench_session import WorkbenchControls
        async def scenario():
            c, wb, app = self.compose()
            commands = []
            async with app.run_test(size=(120, 40)) as pilot:
                app._timer.pause()
                with patch.object(app, 'submit_command', side_effect=commands.append), patch.object(c, 'command', side_effect=commands.append):
                    for stage in ('pausing', 'syncing', 'launching', 'active', 'returning', 'blocked; handback unproven'):
                        old = SimpleNamespace(passive_only=False)
                        controls = WorkbenchControls(); controls.file_ready = True
                        c.live_controls = controls; wb.attach_remote(controls, f, cw)
                        state = {'stage': stage, 'session': old, 'resume': True, 'token': '11223344',
                                 'started': 0, 'bridge_controls': controls, 'relay_controls': controls}
                        app._files_mode = state
                        app._screen = {'stage': 'build', 'session': old, 'result': {'artifact': 'stale'}}
                        app._send = {'stage': 'confirm', 'session': old, 'remote': wb.remote}
                        c.pending_program = ('stale', {})
                        c.results['bridge'] = {'error': None, 'result': {'released': True, 'token': '11223344'}, 'at': time.monotonic()}
                        c.session = SimpleNamespace(passive_only=False)
                        c.model.status.connection, c.model.status.mode, c.model.status.health = 'connected', 'linux', 'ok'
                        app.advance_files_mode(); app.advance_screen(); app.confirm_finish_files(state)
                        self.assertEqual(commands, [], stage)
                        self.assertIsNone(app._files_mode); self.assertIsNone(app._screen); self.assertIsNone(app._send)
                        self.assertIsNone(c.pending_program); self.assertIsNone(wb.remote); self.assertFalse(controls.file_ready)
                        self.assertTrue(app.can_start_files(), 'a checked new Session permits a fresh explicit workflow')
                    app._screen = {'stage': 'plan', 'session': old, 'digest': 'stale'}
                    app.confirm_screen(); self.assertEqual(commands, []); self.assertIsNone(app._screen)
        run(scenario())

    def test_files_refuses_wrong_claim_stale_result_and_failed_handback(self):
        import time
        from unittest.mock import patch
        from src.nand2linux.tools.n2l_workbench_session import WorkbenchControls
        async def scenario():
            c, wb, app = self.compose(); commands = []
            async with app.run_test(size=(120, 40)) as pilot:
                app._timer.pause(); c.session = SimpleNamespace(passive_only=False)
                c.model.status.connection, c.model.status.mode, c.model.status.health = 'connected', 'linux', 'ok'
                controls = WorkbenchControls(); c.live_controls = controls
                with patch.object(app, 'submit_command', side_effect=commands.append):
                    for token, at, error in [('oldclaim', time.monotonic(), None), ('11223344', 0, None), ('11223344', time.monotonic(), 'lost response')]:
                        app._files_mode = {'stage': 'pausing', 'session': c.session, 'resume': True,
                                           'token': '11223344', 'started': 1, 'bridge_controls': controls}
                        c.results['bridge'] = {'error': error, 'result': {'released': True, 'token': token}, 'at': at}
                        app.advance_files_mode(); self.assertIn('blocked', app._files_mode['stage'])
                        self.assertEqual(commands, [])
                    app._files_mode = {'stage': 'returning', 'session': c.session, 'resume': True,
                                       'started': 1, 'relay_controls': controls}
                    c.results['workbench'] = {'error': 'END missing', 'result': None, 'at': time.monotonic()}
                    app.advance_files_mode(); self.assertIn('blocked', app._files_mode['stage']); self.assertEqual(commands, [])
        run(scenario())

    def test_late_relay_build_and_expired_confirmation_cannot_act_on_new_session(self):
        import threading
        from unittest.mock import patch
        from src.nand2linux.tools.n2l_workbench_session import WorkbenchControls
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        def build(manifest, log):
            started.set()
            if not release.wait(60):            # released by the test; the bound only stops a hang
                raise AssertionError('bounded test build wait')
            finished.set()
            return {'artifact': 'old-result'}
        async def scenario():
            c, wb, app = self.compose(); commands = []
            async with app.run_test(size=(120, 40)) as pilot:
                app._timer.pause()
                c.session = SimpleNamespace(passive_only=False); old_session = c.session
                with patch.object(app_module.relay, 'build', side_effect=build), patch.object(c, 'command', side_effect=commands.append):
                    app.start_relay_build('verified-sdk')
                    old_screen = app._screen
                    await until(pilot, started.is_set, 'the relay build worker to start')
                    self.assertTrue(started.is_set())
                    c.session = SimpleNamespace(passive_only=False)
                    app.advance_screen()
                    self.assertIsNone(app._screen); self.assertEqual(commands, [])
                    new_screen = {'stage': 'plan', 'session': c.session, 'digest': 'new-confirmation'}
                    app._screen = new_screen
                    release.set()
                    await until(pilot, finished.is_set, 'the released relay build to finish')
                    self.assertTrue(finished.is_set()); self.assertNotIn('result', new_screen)
                    app.confirm_screen(old_screen); self.assertEqual(commands, []); self.assertIs(app._screen, new_screen)
                    controls = WorkbenchControls(); controls.file_ready = True
                    wb.attach_remote(controls, f, cw)
                    old_send = {'stage': 'confirm', 'session': old_session, 'remote': wb.remote}
                    app._send = old_send
                    app.confirm_send(); self.assertIsNone(app._send); self.assertEqual(commands, [])
                    with patch.object(app, 'files', side_effect=commands.append):
                        app.confirmed_files('run', wb.remote, old_session)
                        app.confirmed_files('rm /host/a', wb.remote, old_session)
                    self.assertEqual(commands, [])
        try:
            run(scenario())
        finally:
            release.set()

    def test_plan_and_smoke_are_headless(self):
        value = app_module.plan()
        self.assertEqual(value['ui'], 'textual')
        self.assertIn('Delete', value['confirmations'])
        result = run(app_module.smoke((100, 40)))
        self.assertEqual(result['mode'], 'SMOKE_TEST_NO_DEVICE')
        self.assertIn('[DISCONNECTED]', result['masthead'])
        self.assertEqual(result['final_tab'], 'terminal')

    def test_renders_at_wide_medium_and_small_sizes(self):
        async def scenario(size):
            controller, workbench, app = self.compose()
            async with app.run_test(size=size) as pilot:
                await pilot.pause()
                masthead = str(app.query_one('#masthead').renderable)
                status = status_text(app)
                mirror = app.query_one('#mirror')
                vga = str(mirror.border_title) + '\n' + str(mirror.renderable)
                buttons = {b.id: b.disabled for b in app.query('#actions Button')}
                labels = {b.id: (str(b.label), b.tooltip) for b in app.query('#actions Button')}
                groups = app.query_one('#groups').region
                status_row = app.query_one('#status-line').region
                tabs = app.query_one('#tabs').region
                command = app.query_one('#command').region
                footer = app.query_one('#context-footer').region
                reachable = ([groups.y, status_row.y, tabs.y] == [0, 3, 4] and
                             groups.height == 3 and status_row.height == command.height == footer.height == 1 and
                             command.y == size[1] - 2 and footer.y == size[1] - 1 and
                             all(b.region.x + b.region.width <= size[0] for b in app.query('#groups Button') if b.display))
            return masthead, status, vga, buttons, labels, reachable
        for size in ((268, 45), (100, 42), (80, 24)):
            with self.subTest(size=size):
                masthead, status, vga, buttons, labels, reachable = run(scenario(size))
                self.assertIn('[DISCONNECTED] COM9 @ 2000000', masthead)
                self.assertIn('[OK] UNKNOWN', masthead)
                self.assertIn('RX  0 B', status)
                self.assertIn('LAST VGA / STALE', vga)
                self.assertIn('(no text read yet)', vga)
                self.assertFalse(buttons['action-connect'])   # explicit Connect offered, never automatic
                self.assertTrue(buttons['action-disconnect'])  # nothing to disconnect yet
                self.assertTrue(buttons['action-sync'])        # no open session to probe
                self.assertFalse(buttons['action-quit'])
                self.assertEqual(labels['action-disconnect'][0], 'Disconnect')      # short label; the reason is the tooltip
                self.assertIn('Use Return for a live relay', labels['action-disconnect'][1])
                self.assertIsNone(labels['action-connect'][1])                       # enabled: no tooltip
                self.assertTrue(reachable)                                          # arrows and pinned Control remain in the viewport





    def test_start_screen_probes_the_bridge_then_prefers_it(self):
        """Start screen on a synced prompt first asks the bridge (/bridge-probe); a present bridge means /bridge
        (no relay build, no confirm), an absent one falls through to the relay build path."""
        from unittest.mock import patch
        import threading
        gate = threading.Event()
        def slow_build(manifest, log):
            gate.wait(60); return {'status': 'validated', 'bytes': 1, 'sha256': 'ab' * 32, 'artifact': '/tmp/x', 'guest': '/tmp/x', 'seconds': 0.1}
        async def scenario():
            controller, workbench, app = self.compose()
            sent = []
            app.submit_command = lambda text: sent.append(text)
            controller.model.status.connection, controller.model.status.mode, controller.model.status.health = 'connected', 'linux', 'ok'
            with patch.object(app_module.relay, 'build', slow_build):     # the build stage stays observable
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    app.start_screen(); await pilot.pause()
                    probed = list(sent); stage = app._screen['stage'] if app._screen else None
                    controller.bridge_present = True
                    app.advance_screen(); await pilot.pause()
                    bridged = list(sent); after = app._screen
                    controller.bridge_present = False
                    app.start_screen(); await pilot.pause()
                    relay_stage = app._screen and app._screen['stage']
                    gate.set()
                    return probed, stage, bridged, after, relay_stage, list(sent)
        probed, stage, bridged, after, relay_stage, final = run(scenario())
        self.assertEqual((probed, stage), (['/bridge-probe'], 'probe'))
        self.assertEqual((bridged, after), (['/bridge-probe', '/bridge'], None))
        self.assertEqual(relay_stage, 'build')                 # absent bridge: the relay build starts
        self.assertEqual(final, ['/bridge-probe', '/bridge'])  # no second probe on the same connection

    def test_start_screen_clears_the_ping_noise_and_resyncs_before_the_relay_path(self):
        """A PING nobody answered reaches the Linux shell as 16 bytes of noise (probe contract). Before the
        relay presence check the app aborts that line (Ctrl-C = /key 03), drains the echo (/listen) and proves
        the prompt again (/sync); only a clean sync starts the relay build — a fault or a still-noisy prompt stops."""
        from unittest.mock import patch
        import threading, types
        gate = threading.Event()
        self.addCleanup(gate.set)
        builds = []
        def slow_build(manifest, log):
            builds.append(manifest)
            gate.wait(60); return {'status': 'validated', 'bytes': 1, 'sha256': 'ab' * 32, 'artifact': '/tmp/x', 'guest': '/tmp/x', 'seconds': 0.1}
        async def scenario():
            controller, workbench, app = self.compose()
            sent = []
            app.submit_command = lambda text: sent.append(text)
            s = controller.model.status
            s.connection, s.mode, s.health = 'connected', 'linux', 'ok'
            controller.bridge_present, controller.prompt_noise = False, True     # probed on this connection: no bridge
            with patch.object(app_module.relay, 'build', slow_build):
                async with app.run_test(size=(120, 40)) as pilot:
                    app._timer.pause()  # Only explicit advances drive these modeled receipts.
                    await pilot.pause()
                    app.start_screen(); await pilot.pause()
                    stage0 = app._screen['stage']
                    before = list(sent)
                    controller.thread = types.SimpleNamespace(is_alive=lambda: True)   # an operation still runs: nothing more is sent
                    app.advance_screen(); await pilot.pause(); busy_sent = list(sent)[len(before):]; busy_stage = app._screen['stage']
                    controller.thread = None
                    for _ in range(4):                       # Three ordered steps, then refusal.
                        app.advance_screen(); await pilot.pause()   # the flag never cleared (no real sync ran): refuse after the steps
                    refused = (list(sent), app._screen, list(controller.model.log))
                    # A clean sync (the controller clears the flag) lets the build start
                    sent.clear(); app.start_screen(); await pilot.pause()
                    controller.prompt_noise = False; s.mode, s.health = 'linux', 'ok'
                    for _ in range(4):
                        app.advance_screen(); await pilot.pause()
                    built = (list(sent), app._screen and app._screen['stage'])
                    # A faulted sync stops the flow with an error
                    build_state = app._screen
                    gate.set()
                    await until(pilot, lambda: 'result' in build_state or 'error' in build_state, 'the relay build worker to finish')
                    self.assertIn('result', build_state, 'relay build worker did not finish')
                    self.assertIs(app._screen, build_state)
                    self.assertEqual(app._screen['stage'], 'build')
                    app._screen = None
                    sent.clear(); controller.prompt_noise = True; app.start_screen()
                    s.health = 'faulted'  # Inject before the next workflow advance.
                    app.advance_screen(); await pilot.pause()
                    faulted = (list(sent), app._screen, list(controller.model.log))
                    gate.set()
                    return stage0, busy_sent, busy_stage, refused, built, faulted
        stage0, busy_sent, busy_stage, refused, built, faulted = run(scenario())
        steps = ['/key 03', '/listen 0.5', '/sync']
        self.assertEqual(stage0, 'resync')
        self.assertEqual((busy_sent, busy_stage), ([], 'resync'))
        self.assertEqual((refused[0], refused[1]), (steps, None)); self.assertTrue(any('not synced after the bridge probe' in line for line in refused[2]))
        self.assertEqual(built, (steps, 'build'))
        self.assertIsNone(faulted[1]); self.assertNotIn('/sync', faulted[0][:1])   # stopped before the build; first step at most
        self.assertTrue(any('could not be re-synced' in line for line in faulted[2]), faulted)
        self.assertEqual(faulted[0], [], 'faulted sync must stop before another command')
        self.assertEqual(len(builds), 1, 'refused/faulted cases must not build the relay')



    def test_workbench_list_router_unquotes_a_path_with_a_space(self):
        controller, workbench, app = self.compose()
        browsed = []
        workbench.attach_remote(Controls(), f, cw)
        workbench.remote.browse = lambda path: browsed.append(path)
        workbench.remote_command("list '/tmp/my dir'")
        workbench.remote_command('list')
        with self.assertRaises(ValueError):
            workbench.remote_command('list /a /b')
        self.assertEqual(browsed, ['/tmp/my dir', '/host'])

    def test_progress_bar_shows_acknowledged_bytes_only(self):
        async def scenario():
            controller, workbench, app = self.compose()
            workbench.attach_remote(Controls(), f, cw)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.press('4'); await pilot.pause()
                workbench.remote.transfer = dict(verb='Uploading', total=1000, started=0.0, sent=900, acknowledged=250)
                workbench.remote.file_status = 'Uploading 250/1000 bytes acknowledged by guest; 900 sent'
                bar = app.query_one('#progress')
                file_status = lambda: str(app.query_one('#file-status').renderable)
                await until(pilot, lambda: 'Uploading' in file_status(), 'a tick to paint the transfer', lambda: (file_status(), bar.total, bar.progress))
                return bar.total, bar.progress, str(app.query_one('#file-status').renderable)
        total, progress, status = run(scenario())
        self.assertEqual((total, progress), (1000, 250))
        self.assertIn('250/1000', status)

    def test_transcript_follows_the_bounded_log_past_its_100_line_cap(self):
        async def scenario():
            controller, workbench, app = self.compose()
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                shown_last = lambda: (getattr(app, '_shown_log', None) or [None])[-1]
                for i in range(100):
                    controller.model.log.append(f'line-{i:03d}')
                await until(pilot, lambda: shown_last() == 'line-099', 'a tick to show line-099', shown_last)
                first = list(app._shown_log)
                for i in range(100, 103):  # Controller.poll trims to the last 100 on every tick
                    controller.model.log.append(f'line-{i:03d}')
                await until(pilot, lambda: shown_last() == 'line-102', 'a tick to show line-102', shown_last)
                pane = app.query_one('#transcript')
                return first, list(app._shown_log), len(pane.lines), list(controller.model.log)
        first, shown, rendered, log = run(scenario())
        self.assertEqual(first[-1], 'line-099')
        self.assertEqual(len(log), 100)
        self.assertEqual(log[-1], 'line-102')
        self.assertEqual(shown, log)          # pane content tracks the rotated log
        self.assertEqual(rendered, 100)       # repainted from scratch, not appended past the cap

    def test_sync_button_issues_slash_sync_only_on_an_open_idle_session(self):
        async def scenario():
            controller, workbench, app = self.compose()
            issued = []
            controller.command = lambda line: issued.append(line) or True
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                sync = app.query_one('#action-sync')
                disabled_before = sync.disabled
                controller.model.status.connection = 'connected'
                await until(pilot, lambda: not sync.disabled, 'a tick to offer Sync on the connected session')
                enabled = sync.disabled
                sync.press(); await pilot.pause()
                negatives = {}
                for name, change in (('live', dict(mode='live', health='busy')), ('quarantined', dict(health='quarantined')),
                                     ('faulted', dict(health='faulted')), ('busy', dict(health='busy'))):
                    s = controller.model.status
                    saved = dict(mode=s.mode, health=s.health)
                    for k, v in change.items(): setattr(s, k, v)
                    await until(pilot, lambda: sync.disabled, f'a tick to withdraw Sync while {name}')
                    negatives[name] = sync.disabled
                    for k, v in saved.items(): setattr(s, k, v)
                    await until(pilot, lambda: not sync.disabled, f'a tick to offer Sync again after {name}')
                controller.live_blocked = True
                await until(pilot, lambda: sync.disabled, 'a tick to withdraw Sync while live_blocked')
                negatives['live_blocked'] = sync.disabled
                controller.live_blocked = False
                await until(pilot, lambda: not sync.disabled, 'a tick to re-enable Sync before the shortcut')
                await pilot.press('ctrl+s'); await pilot.pause()
                return disabled_before, enabled, issued, negatives
        disabled_before, enabled, issued, negatives = run(scenario())
        self.assertTrue(disabled_before)
        self.assertFalse(enabled)
        self.assertTrue(all(negatives.values()), negatives)  # never offered in live/quarantined/faulted/busy/live_blocked
        self.assertEqual(issued, ['/sync', '/sync'])  # button, then Ctrl-S on the idle connected session

    def test_slash_and_colon_focus_the_command_box_from_anywhere(self):
        async def scenario():
            controller, workbench, app = self.compose()
            sent = []
            workbench.attach_remote(Controls(), f, cw)
            workbench.remote_command = lambda text: sent.append(text)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                await pilot.press('4'); await pilot.pause()          # Files tab; focus is not in the box
                await pilot.press('colon'); await pilot.pause()
                focused = app.focused.id, app.query_one('#command').value
                for ch in 'list /host': await pilot.press(ch if ch != ' ' else 'space')
                await pilot.press('enter'); await pilot.pause()
                await pilot.press('slash'); await pilot.pause()
                started = app.query_one('#command').value
                return focused, sent, started
        focused, sent, started = run(scenario())
        self.assertEqual(focused, ('command', ':'))
        self.assertEqual(sent, ['list /host'])
        self.assertEqual(started, '/')

    def connected_with_session(self, controller, workbench, controls=None):
        """A synced Linux prompt with a workbench session whose mailbox records instead of transporting."""
        controller.model.status.connection, controller.model.status.mode = 'connected', 'live'
        controls = controls or Controls()
        workbench.attach_remote(controls, f, cw)
        return controls



    def test_send_completion_logs_the_guest_path_refreshes_and_highlights_the_files_listing(self):
        async def scenario():
            controller, workbench, app = self.compose()
            sent = []
            self.connected_with_session(controller, workbench)
            original = workbench.remote_command
            def command(text):
                sent.append(text)
                if text.startswith('list'):
                    workbench.remote.entries = [b'.', b'..', b'hello', b'note.txt']
                    workbench.remote.listed_path = '/host'
            workbench.remote_command = command
            async with app.run_test(size=(120, 40)) as pilot:
                await until(pilot, lambda: app._mounted_ok, 'the app to mount')
                app._send = {'session': controller.session, 'remote': workbench.remote, 'stage': 'uploading', 'kind': 'data', 'label': 'Send as is note.txt', 'source': 'note.txt',
                             'name': 'note.txt', 'guest': '/host/note.txt', 'bytes': 5, 'sha256': 'ab' * 32}
                workbench.remote.uploaded = {'path': '/host/note.txt', 'sha256': 'ab' * 32, 'bytes': 5, 'mode': 0o600, 'kind': 'data'}
                await until(pilot, lambda: app._send is None and app._highlight is None,
                            'the completed send to refresh and highlight the listing', lambda: (app._send and app._send['stage'], app._highlight))
                table = app.query_one('#files-table')
                return sent, controller.model.log[-1], app.query_one('#fs-path').value, table.cursor_row, app._send, app._highlight
        sent, log, path, row, state, highlight = run(scenario())
        self.assertEqual(sent, ['list /host'])
        self.assertEqual(log, 'Sent note.txt -> /host/note.txt (5 B, sha256 abababababababab…)')
        self.assertEqual((path, row, state, highlight), ('/host', 3, None, None))

    def test_drop_box_is_the_settings_default_shown_read_only_and_the_cli_override_remains(self):
        from unittest.mock import patch
        repo = Path(app_module.SCRIPT_ROOT)
        box = repo / app_module.setup.DROPBOX
        self.assertEqual(app_module.setup.DROPBOX, 'src/nand2linux/sw/dropbox')
        for name in ('README.md', 'hello.c', 'hello.txt'):
            self.assertTrue((box / name).is_file(), name)
        self.assertIn('puts(', (box / 'hello.c').read_text()); self.assertIn('return 0;', (box / 'hello.c').read_text())
        self.assertIn('Copy to FPGA', (box / 'README.md').read_text()); self.assertIn('Copy to Host', (box / 'README.md').read_text())
        fake_root = self.root / 'fake-root'
        box_dir = fake_root / 'src/nand2linux/sw/dropbox'
        box_dir.mkdir(parents=True); (fake_root / 'workdir').mkdir()
        foreign = self.root / 'hostdemo'; foreign.mkdir(); (foreign / 'data.txt').write_text('x')   # an existing legacy directory
        with patch.object(app_module.setup, 'ROOT', fake_root):
            # A legacy settings file that names a foreign, existing host_directory (the owner's real file does).
            app_module.setup._launcher().save_settings({'transport': 'Start disconnected', 'host_directory': str(foreign)}, fake_root)
            loaded = app_module.setup.load()['host_directory']
            validated = app_module.setup.validate(dict(app_module.setup.DEFAULTS, transport='Start disconnected', host_directory=str(foreign)))
            app_module.setup.save(dict(validated, host_directory=str(foreign)))
            persisted = app_module.setup._launcher().read_settings(fake_root)
            args = SimpleNamespace(interactive=True, port=None, output=None, prompt='# ', nonce='a5c0de00', helper=None,
                                   text_output='stdout', windows_python=None, host_directory=None, sdk_manifest=None)
            _, default_wb = app_module.make(args)                                       # load() is real: the file is read
            _, override_wb = app_module.make(SimpleNamespace(**dict(vars(args), host_directory=str(self.root))))
            _, missing_wb = app_module.make(SimpleNamespace(**dict(vars(args), host_directory=str(self.root / 'absent'))))
        self.assertEqual(loaded, str(box_dir))                                           # the saved value never wins
        self.assertEqual(validated['host_directory'], str(box_dir))                      # nor a value smuggled through the form
        self.assertNotIn('host_directory', persisted)                                    # and the legacy key is dropped on save
        self.assertEqual(persisted['transport'], 'Start disconnected')
        self.assertEqual(str(default_wb.browser.directory), str(box_dir))                # the TUI lists the drop box
        self.assertEqual(str(override_wb.browser.directory), str(self.root))            # the CLI override remains
        self.assertEqual(str(missing_wb.browser.directory), str(box_dir))                # a missing override is not used blindly
        self.assertIn('--host-directory', app_module.setup.HINTS['host_directory'])
        async def scenario():
            controller = Controller(port=None, output=None)
            settings_root = self.root / 'settings-root'; (settings_root / 'workdir').mkdir(parents=True)
            with patch.object(app_module.setup, 'ROOT', settings_root):
                app = app_module.build_app(controller, Workbench(self.root), show_setup=True)
                async with app.run_test(size=(130, 50)) as pilot:
                    await until(pilot, lambda: screen_name(app) == 'SetupScreen', 'the first-run setup form', lambda: screen_name(app))
                    field = app.screen.query_one('#setup-host_directory')
                    collapsible = next(n for n in field.ancestors if type(n).__name__ == 'Collapsible')
                    before = str(app.workbench.browser.directory)
                    app.settings_done(dict(app_module.setup.DEFAULTS, transport='Start disconnected', host_directory=str(foreign)), False, True)
                    await pilot.pause(0.2)                                          # an absence: Save with a foreign directory leaves the listing
                    return field.disabled, str(field.value), str(collapsible.title), before, str(app.workbench.browser.directory)
        disabled, value, title, before, after = run(scenario())
        self.assertTrue(disabled)
        self.assertEqual(value, str(self.root / 'settings-root'))       # a root without a drop box falls back to the root itself
        self.assertIn('drop box', title)
        self.assertEqual((before, after), (str(self.root), str(self.root)))
        plan = app_module.plan()
        self.assertIn('Host drop box left', plan['keys']['Files'])
        self.assertIn('Collision decisions', plan['confirmations'])




    def test_ctrl_right_bracket_requests_the_live_exit_only_in_live_mode(self):
        async def scenario():
            controller, workbench, app = self.compose()
            import threading
            controller.live_controls = type('C', (), {'exit': threading.Event(), 'active': True})()
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                await pilot.press('ctrl+right_square_bracket'); await pilot.pause()
                idle = controller.live_controls.exit.is_set()
                controller.model.status.mode = 'live'
                await pilot.press('ctrl+right_square_bracket'); await pilot.pause()
                return idle, controller.live_controls.exit.is_set(), controller.model.log[-1]
        idle, live, log = run(scenario())
        self.assertFalse(idle)
        self.assertTrue(live)
        self.assertIn('Live exit requested', log)

    def test_shutdown_closes_the_local_worker_before_the_uart_owner(self):
        calls = []
        class W:
            def close(self): calls.append('workbench')
        class C:
            def disconnect(self): calls.append('controller')
        self.assertIsNone(app_module.shutdown(C(), W()))
        self.assertEqual(calls, ['workbench', 'controller'])
        class Failing(C):
            def disconnect(self):
                calls.append('controller'); raise app_module.core.ConsoleError('worker has not stopped')
        calls.clear()
        self.assertIn('worker has not stopped', app_module.shutdown(Failing(), W()))
        self.assertEqual(calls, ['workbench', 'controller'])
        class Stuck(W):
            def close(self):
                calls.append('workbench'); raise app_module.host.WorkbenchError('HOST worker has not stopped')
        calls.clear()
        report = app_module.shutdown(Failing(), Stuck())          # a stuck HOST worker never skips the UART owner
        self.assertEqual(calls, ['workbench', 'controller'])
        self.assertIn('HOST worker has not stopped', report)
        self.assertIn('worker has not stopped', report.split(';')[1])

    def test_help_overlay_is_local_and_holds_every_key_back(self):
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller, active=False)      # no Linux program yet: F1 is the host's
            async with app.run_test(size=(120, 44)) as pilot:
                shown = lambda: screen_name(app)
                base = lambda: app.screen is app.base
                await until(pilot, lambda: app._mounted_ok, 'the app to mount')
                await pilot.press('f1'); await until(pilot, lambda: shown() == 'HelpScreen', 'F1 to open Help', shown)
                by_key = type(app.screen).__name__, 'Ctrl-Q or Quit ends the app' in str(app.screen.query_one('#help-body').renderable)
                await pilot.press('4'); await pilot.press('slash'); await pilot.pause(0.2)   # an absence: nothing to wait for
                held = app.q('#tabs').active, app.q('#command').value, list(controls.sent)   # base screen under the modal
                await pilot.press('escape'); await until(pilot, base, 'Escape to close Help', shown)
                closed = type(app.screen).__name__
                await pilot.press('question_mark'); await until(pilot, lambda: shown() == 'HelpScreen', '? to open Help', shown)
                by_mark = type(app.screen).__name__
                await pilot.press('q'); await until(pilot, base, 'q to close Help', shown)
                await tap(pilot, app, '#group-right')                               # Help is just offscreen at 120 columns
                await tap(pilot, app, '#group-help'); await until(pilot, lambda: app.screen.query('#menu-extra-0'), 'the Help group menu', shown)
                await tap(pilot, app, '#menu-extra-0')                              # Help through its review button
                await until(pilot, lambda: shown() == 'HelpScreen', 'the review button to open Help', shown)
                by_button = type(app.screen).__name__
                await pilot.press('f1'); await until(pilot, base, 'F1 to close Help', shown)   # F1 also closes; never stacks a second modal
                after_f1 = type(app.screen).__name__
                command = lambda: app.query_one('#command').value
                await pilot.press('slash'); await until(pilot, lambda: command() == '/', '/ to start a command', command)
                await pilot.press('question_mark')                              # inside the command box ? is text
                await until(pilot, lambda: command() == '/?', '? typed into the command box', lambda: (shown(), command()))
                in_box = type(app.screen).__name__, app.query_one('#command').value
                app.query_one('#command').value = ''
                await pilot.press('escape'); await pilot.press('tab')
                await until(pilot, lambda: app.focused is not app.query_one('#command'), 'focus to leave the command box')
                controller.model.status.connection = 'connected'
                controller.model.status.mode = 'live'; controls.active = True  # the child runs
                await until(pilot, lambda: not app.q('#vga-return').disabled, 'a tick to show the live session')
                await pilot.press('3')                                          # VGA tab, keyboard mode
                await until(pilot, lambda: app.q('#tabs').active == 'vga' and app.focused is app.q('#mirror'),
                            '3 to show the VGA tab with the mirror focused', lambda: (app.q('#tabs').active, getattr(app.focused, 'id', None)))
                await pilot.press('k'); await until(pilot, lambda: app.keyboard, 'K to enter keyboard mode', lambda: app.last_error)
                await pilot.press('question_mark'); await pilot.press('f1')     # ? and F1 go to Linux
                await until(pilot, lambda: len(controls.sent) >= 2, '? and F1 to reach Linux', lambda: (shown(), controls.sent, app.keyboard))
                live = type(app.screen).__name__, list(controls.sent), app.keyboard
                await pilot.press('ctrl+right_square_bracket')                  # leave keyboard mode: F1 is the host's again
                await until(pilot, lambda: not app.keyboard, 'Ctrl-] to leave keyboard mode')
                await pilot.press('f1'); await until(pilot, lambda: shown() == 'HelpScreen', 'F1 to open Help again', shown)
                await pilot.press('e'); await pilot.press('ctrl+c'); await pilot.pause(0.2)   # an absence: nothing to wait for
                under_help_live = list(controls.sent), controller.model.status.mode, type(app.screen).__name__
                await pilot.press('enter'); await until(pilot, base, 'Enter to close Help', shown)
                return by_key, held, closed, by_mark, by_button, after_f1, in_box, live, under_help_live, type(app.screen).__name__
        by_key, held, closed, by_mark, by_button, after_f1, in_box, live, under_help_live, final = run(scenario())
        self.assertEqual(by_key, ('HelpScreen', True))
        self.assertEqual(held, ('terminal', '', []))            # 4 and / under the modal changed nothing
        self.assertEqual(closed, 'Screen')
        self.assertEqual(by_mark, 'HelpScreen')
        self.assertEqual(by_button, 'HelpScreen')
        self.assertEqual(after_f1, 'Screen')
        self.assertEqual(in_box, ('Screen', '/?'))
        self.assertEqual(live, ('Screen', [b'?', b'\x1b[[A'], True))
        self.assertEqual(under_help_live, ([b'?', b'\x1b[[A'], 'live', 'HelpScreen'))  # e/Ctrl-C under Help: nothing sent or cancelled
        self.assertEqual(final, 'Screen')

    def test_files_listing_clears_when_the_remote_detaches(self):
        async def scenario():
            controller, workbench, app = self.compose()
            workbench.attach_remote(Controls(), f, cw)
            workbench.remote.entries = [b'.', b'..', b'hello']
            workbench.remote.listed_path = '/'
            async with app.run_test(size=(120, 40)) as pilot:
                table = app.query_one('#files-table')
                await pilot.press('4'); await until(pilot, lambda: table.row_count, 'a tick to list the remote entries')
                rows = table.row_count
                workbench.remote = None
                await until(pilot, lambda: not table.row_count, 'a tick to clear the detached listing', lambda: table.row_count)
                await pilot.pause()
                return rows, table.row_count, {b.id: b.disabled for b in app.query('#sect-fs Button, #sect-drop Button')}
        rows, after, gated = run(scenario())
        self.assertEqual((rows, after), (3, 0))
        self.assertTrue(all(gated.values()))

    def test_live_bytes_match_the_curses_live_key_contract(self):
        cases = {('a', 'a'): b'a', ('space', ' '): b' ', ('enter', None): b'\r', ('backspace', None): b'\x7f',
                 ('tab', None): b'\t', ('escape', None): b'\x1b', ('up', None): b'\x1b[A', ('down', None): b'\x1b[B',
                 ('right', None): b'\x1b[C', ('left', None): b'\x1b[D', ('home', None): b'\x1b[1~', ('end', None): b'\x1b[4~',
                 ('pageup', None): b'\x1b[5~', ('pagedown', None): b'\x1b[6~', ('insert', None): b'\x1b[2~',
                 ('delete', None): b'\x1b[3~', ('ctrl+c', None): b'\x03', ('ctrl+d', None): b'\x04', ('ctrl+z', None): b'\x1a',
                 ('f1', None): b'\x1b[[A', ('f6', None): b'\x1b[17~', ('f12', None): b'\x1b[24~', ('4', '4'): b'4',
                 ('slash', '/'): b'/', ('colon', ':'): b':', ('é', 'é'): 'é'.encode()}
        for (key, ch), expected in cases.items():
            self.assertEqual(app_module.live_bytes(key, ch), expected, key)
        # Keyboard mode forwards F2-F5 and F10 to the guest; Ctrl-] alone stays with the host.
        self.assertEqual([app_module.live_bytes(k) for k in ('f2', 'f3', 'f4', 'f5', 'f10')],
                         [b'\x1b[[B', b'\x1b[[C', b'\x1b[[D', b'\x1b[[E', b'\x1b[21~'])
        self.assertIsNone(app_module.live_bytes('ctrl+right_square_bracket'))
        for unsupported in ('shift+pageup', 'shift+left', 'ctrl+shift+a'):
            self.assertIsNone(app_module.live_bytes(unsupported))  # no TERM=linux sequence: nothing transmitted

    def _live_controls(self, controller, active=True):
        import threading
        from src.nand2linux.tools.n2l_live_session import Controls
        class LiveControls(Controls):
            def __init__(self):
                super().__init__()
                self.active = active; self.sent = []
            def put(self, data):
                if not self.active or self.exit.is_set(): raise ValueError('live input is not ready')
                self.sent.append(data)
        controller.live_controls = LiveControls()
        return controller.live_controls

    async def _mirror_live(self, pilot, controller, mode='live', token=None):
        """A running mirror with a Linux program: the fake owner is active; frames arrive as live-grid."""
        controller.model.status.connection = 'connected'
        controller.model.status.mode = mode
        if token:
            controller.bridge_info = {'token': token}
        controller.progress.put(('live-grid', b'# hello'.ljust(2400)))
        await drained(pilot, controller)

    def test_tabs_one_two_three_switch_and_the_vga_tab_hides_the_operator_chrome(self):
        """1 / 2 / 3 and the tab clicks select Terminal, Linux FS and VGA; the VGA tab keeps the chip strip,
        status row and tab bar (status and navigation always visible). Files and VGA hide the generic
        action row and command box; the mirror pane scrolls when the rest does not fit; the Terminal
        tab's button jumps to the mirror and the VGA tab's button back."""
        async def scenario():
            controller, workbench, app = self.compose()
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                seen = {}
                for key, pane in (('3', 'vga'), ('2', 'linux'), ('1', 'terminal')):
                    await pilot.press(key); await tab_shown(pilot, app, pane)
                    seen[key] = (app.query_one('#tabs').active, app.has_class('vga-shown'), app.query_one('#groups').display,
                                 app.query_one('#context-footer').display, app.query_one('#command').display, app.query_one('#status-line').region.height)
                await tap(pilot, app, '#tabs Tab#--content-tab-vga'); await tab_shown(pilot, app, 'vga')
                clicked = app.query_one('#tabs').active, workbench.tab
                regions = {sel: app.query_one(sel).region for sel in ('#vga-head', '#vga-scroll', '#mirror', '#context-footer')}
                await tap(pilot, app, '#tabs Tab#--content-tab-terminal'); await tab_shown(pilot, app, 'terminal')   # the tab bar is the way back (no jump buttons)
                back = app.query_one('#tabs').active
                jump_buttons = len(app.query('#terminal-vga')) + len(app.query('#vga-terminal'))
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                return seen, clicked, regions, back, app.query_one('#tabs').active, jump_buttons
        seen, clicked, regions, back, jumped, jump_buttons = run(scenario())
        self.assertEqual(jump_buttons, 0)                                                            # owner 2026-09-23: the tab bar suffices
        self.assertEqual(seen['3'], ('vga', True, True, True, False, 1))
        self.assertEqual(seen['2'], ('linux', False, True, True, False, 1))
        self.assertEqual(seen['1'], ('terminal', False, True, True, True, 1))
        self.assertEqual(clicked, ('vga', 'Terminal'))
        self.assertEqual((regions['#mirror'].width, regions['#mirror'].height), (82, 32))          # 1:1 cells plus the border
        self.assertGreaterEqual(regions['#vga-scroll'].height, 24)                                   # most of the mirror at 120x40; the pane scrolls the rest
        self.assertGreaterEqual(regions['#vga-scroll'].width, 82)
        self.assertEqual(regions['#context-footer'].y, 39)                                                    # nothing pushed off screen
        self.assertEqual((back, jumped), ('terminal', 'vga'))

    def test_entering_the_vga_tab_focuses_the_mirror_so_enter_reaches_no_hidden_chip(self):
        """Focus that was on a strip chip must not survive under the hidden chrome: on the VGA tab it moves to the
        mirror (focus alone is not keyboard mode), so Enter opens no chip dialog; the chip gets focus back on tab 1."""
        async def scenario():
            controller, workbench, app = self.compose()
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                app.query_one('#group-fpga').focus(); await pilot.pause()
                before = app.focused.id
                await pilot.press('3'); await pilot.pause()
                focused, keyboard = app.focused.id, app.keyboard
                await pilot.press('enter'); await pilot.pause()
                modal = app.screen is not app.base
                return before, focused, keyboard, modal
        before, focused, keyboard, modal = run(scenario())
        self.assertEqual((before, focused, keyboard, modal), ('group-fpga', 'mirror', False, False))

    def test_status_row_is_boxes_with_fault_and_error_only_when_present_on_every_tab(self):
        """The single shared status row follows the three-row action bar on every tab."""
        async def scenario():
            controller, workbench, app = self.compose()
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause()
                quiet = str(app.query_one('#status-line').renderable)
                height = app.query_one('#status-line').region.height
                controller.model.status.health = 'faulted'; controller.model.status.fault = 'live lease uncertain: writes stopped'
                app.note_error('REVIEW-PROBE')
                line = lambda: str(app.query_one('#status-line').renderable)
                await until(pilot, lambda: line().startswith('✗ live lease uncertain'), 'a tick to paint the fault', line)
                fault = str(app.query_one('#status-line').renderable), 'error' in app.query_one('#status-line').classes
                seen = {}
                for key, pane in (('2', 'linux'), ('3', 'vga'), ('1', 'terminal')):
                    await pilot.press(key); await tab_shown(pilot, app, pane)
                    seen[key] = (app.query_one('#status-line').region.y, app.query_one('#status-line').region.height,
                                 str(app.query_one('#status-line').renderable).startswith('✗ live lease uncertain'))
                return quiet, height, fault, seen
        quiet, height, fault, seen = run(scenario())
        self.assertIn('RX', quiet); self.assertIn('TX', quiet)
        self.assertEqual(height, 1)
        self.assertTrue(fault[0].startswith('✗ live lease uncertain'))
        self.assertTrue(fault[1])
        self.assertEqual(seen, {k: (3, 1, True) for k in ('1', '2', '3')})

    def test_vga_tab_without_a_mirror_names_the_path_and_the_prerequisites(self):
        async def scenario():
            controller, workbench, app = self.compose()
            async with app.run_test(size=(120, 46)) as pilot:   # 46 rows: full mirror beside strip + status
                await pilot.pause()
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                status = lambda: str(app.query_one('#vga-status').renderable)
                disconnected = str(app.query_one('#vga-status').renderable), app.query_one('#vga-start').disabled, app.query_one('#vga-return').disabled
                mirror = app.query_one('#mirror')
                grid = str(mirror.border_title), str(mirror.renderable)
                controller.model.status.connection = 'connected'; controller.model.status.mode = 'unknown'
                await until(pilot, lambda: 'needs: a connected board' not in status(), 'a tick to paint the connected board', status)
                unsynced = str(app.query_one('#vga-status').renderable)
                controller.model.status.mode = 'linux'; controller.bridge_present = True
                await until(pilot, lambda: 'path bridge' in status(), 'a tick to paint the probed bridge', status)
                ready = str(app.query_one('#vga-status').renderable), app.query_one('#vga-start').disabled
                controller.bridge_present = False
                await until(pilot, lambda: 'path relay' in status(), 'a tick to paint the relay path', status)
                relay = str(app.query_one('#vga-status').renderable)
                await pilot.press('1'); await tab_shown(pilot, app, 'terminal')
                pill = str(app.query_one('#vga-pill').renderable), set(app.query_one('#vga-pill').classes)
                return disconnected, grid, unsynced, ready, relay, pill, list(controller.model.log)
        disconnected, grid, unsynced, ready, relay, pill, log = run(scenario())
        self.assertIn('no mirror running', disconnected[0]); self.assertIn('path unknown (Start probes PING first)', disconnected[0])
        self.assertIn('needs: a connected board', disconnected[0])
        self.assertEqual(disconnected[1:], (True, True))                     # Start gated, nothing to Return from
        self.assertEqual(grid[0], 'LAST VGA / STALE'); self.assertIn('(no text read yet)', grid[1])
        self.assertEqual(len(grid[1].split('\n')), 30)                        # all 30 rows, 1:1
        self.assertIn('needs: a synced Linux prompt', unsynced)
        self.assertIn('path bridge (PING answered: no relay)', ready[0]); self.assertIn('ready: press Start (F6)', ready[0])
        self.assertFalse(ready[1])
        self.assertIn('path relay (no bridge: relay build + launch)', relay)
        self.assertIn('not mirrored', pill[0]); self.assertIn('off', pill[1])
        self.assertFalse(any('bridge' in line.lower() and 'probe' in line.lower() for line in log))   # entering the tab touched nothing

    def test_vga_status_line_shows_path_age_fps_frames_keyboard_token_and_ping(self):
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller)
            async with app.run_test(size=(120, 46)) as pilot:
                await pilot.pause()
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await self._mirror_live(pilot, controller, mode='bridge', token='cafe0001')
                from unittest.mock import patch
                from src.nand2linux.tools import n2l_console_tui as tui_module
                from src.nand2linux.tools.tests.test_n2l_console import Clock
                import time
                clock = Clock()
                clock.now = time.monotonic() - 1.0
                timing = SimpleNamespace(monotonic=clock, strftime=time.strftime)
                # Measure five frames over an exact 0.95s window. Patch only
                # these modules' clock references during synchronous sampling;
                # Textual's event loop and later real keyboard clicks stay real.
                app._frames.clear()
                with patch.object(app_module, 'time', timing), patch.object(tui_module, 'time', timing):
                    app.refresh_mirror(controller.model, True)
                    controller.progress.put(('live-ping', clock()))
                    for _ in range(5):
                        clock.sleep(0.15)
                        controller.progress.put(('live-grid', b'# frame'.ljust(2400)))
                        controller.poll()
                        app.refresh_mirror(controller.model, True)
                    clock.sleep(0.2)
                    app.refresh_mirror(controller.model, True)
                    status = str(app.query_one('#vga-status').renderable)
                mirror = app.query_one('#mirror')
                title = str(mirror.border_title), set(mirror.classes)
                await pilot.press('k'); await until(pilot, lambda: app.keyboard, 'K to enter keyboard mode', lambda: app.last_error)
                for key in ('l', 's', 'enter'):
                    await pilot.press(key)
                vga_status = lambda: str(app.query_one('#vga-status').renderable)
                await until(pilot, lambda: '3 scancode source bytes sent' in vga_status(), 'a tick to count the typed bytes',
                            lambda: (controls.sent, vga_status()))
                typed = str(app.query_one('#vga-status').renderable)
                controller.progress.put(('live-frame-dropped', 1))   # a readout drop keeps keyboard mode
                await drained(pilot, controller)
                kept = app.keyboard, str(app.query_one('#mirror').border_title)
                await pilot.press('x'); await until(pilot, lambda: len(controls.sent) == 4, 'x to reach the FPGA', lambda: controls.sent)
                await pilot.press('ctrl+right_square_bracket')                  # leave the mode: 1 is a tab key again
                await until(pilot, lambda: not app.keyboard, 'Ctrl-] to leave keyboard mode')
                await pilot.press('1'); await tab_shown(pilot, app, 'terminal')
                pill = str(app.query_one('#vga-pill').renderable), set(app.query_one('#vga-pill').classes)
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                controller.progress.put(('live-frame-dropped', 2))
                await drained(pilot, controller)
                dropped = str(app.query_one('#vga-status').renderable), str(app.query_one('#mirror').border_title)
                await pilot.press('1'); await tab_shown(pilot, app, 'terminal')
                controller.progress.put(('live-stale', 'bridge response timeout (attempt 1)'))
                await drained(pilot, controller)
                stale = str(app.query_one('#vga-pill').renderable), set(app.query_one('#vga-pill').classes)
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                return (status, title, typed, pill, stale, str(app.query_one('#mirror').border_title), list(controls.sent),
                        dropped, kept)
        status, title, typed, pill, stale, stale_title, sent, dropped, kept = run(scenario())
        self.assertTrue(kept[0]); self.assertTrue(kept[1].startswith('KEYBOARD → FPGA'))
        self.assertIn('frames this session, 2 dropped', dropped[0].split('\n')[0])
        self.assertEqual(dropped[1], 'ACTUAL VGA TEXT')   # a dropped readout keeps the last frame live
        self.assertNotIn('dropped', status.split('\n')[0])
        line1, line2, line3 = status.split('\n')
        self.assertIn('path bridge', line1); self.assertIn('LIVE, last frame', line1); self.assertIn('s ago', line1)
        fps = float(line1.split('·')[2].split('fps')[0])
        self.assertGreater(fps, 2.0); self.assertEqual(fps, 5.3)
        self.assertIn('6 frames this session', line1)
        self.assertIn('keyboard off (0 scancode source bytes sent)', line2); self.assertIn('token cafe0001', line2)
        self.assertLess(float(line2.split('PING ')[1].split(' s ago')[0]), 3.0)      # seconds since the bridge's last PING
        self.assertIn('full 82×32 mirror shown', line3)
        self.assertEqual(title[0], 'ACTUAL VGA TEXT'); self.assertNotIn('stale', title[1])
        self.assertIn('keyboard ON → FPGA, 3 scancode source bytes sent', typed)
        self.assertEqual(sent, [b'l', b's', b'\r', b'x'])     # 'x' typed after the drop still reaches the FPGA
        self.assertIn('VGA ●  bridge  ·  LIVE', pill[0]); self.assertIn('fps', pill[0]); self.assertIn('keyboard off', pill[0]); self.assertIn('live', pill[1])
        self.assertIn('STALE', stale[0]); self.assertIn('stale', stale[1])
        self.assertEqual(stale_title, 'LAST VGA / STALE')

    def test_keyboard_mode_enters_by_click_or_k_and_routes_every_key_until_ctrl_right_bracket(self):
        """Inside keyboard mode every key class — letters, tab digits, F-keys, Ctrl-C, Esc, Tab, arrows,
        Ctrl-Q/S — lands in Controls.put and nothing else in the app changes; Ctrl-] is the only way out."""
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await self._mirror_live(pilot, controller)
                before = app.keyboard, app.query_one('#vga-banner').display, str(app.query_one('#context-footer').renderable)
                await tap(pilot, app, '#mirror'); await until(pilot, lambda: app.keyboard, 'a mirror click to enter keyboard mode', lambda: app.last_error)
                by_click = app.keyboard, app.focused.id, app.query_one('#vga-banner').display, str(app.query_one('#context-footer').renderable), \
                    str(app.query_one('#mirror').border_title), 'keyboard' in app.query_one('#mirror').classes
                for key in ('q', '1', '2', '3', '4', 'f6', 'f2', 'f10', 'ctrl+c', 'escape', 'tab', 'up', 'down', 'left', 'right',
                            'k', 'slash', 'colon', 'ctrl+q', 'ctrl+s', 'f1', 'question_mark', 'enter', 'shift+pageup'):
                    await pilot.press(key)
                await until(pilot, lambda: 'unsupported host key shift+pageup' in app.last_error, 'the last key to be handled',
                            lambda: (controls.sent, app.last_error))
                routed = list(controls.sent)
                unchanged = (app.query_one('#tabs').active, type(app.screen).__name__, app.query_one('#command').value, app.is_running,
                             app.keyboard, controls.exit.is_set(), app._screen, 'unsupported host key shift+pageup' in app.last_error)
                await pilot.press('ctrl+right_square_bracket'); await until(pilot, lambda: not app.keyboard, 'Ctrl-] to leave keyboard mode')
                left = app.keyboard, controls.exit.is_set(), app.query_one('#vga-banner').display, str(app.query_one('#context-footer').renderable), \
                    str(app.query_one('#mirror').border_title), 'keyboard' in app.query_one('#mirror').classes
                await pilot.press('q'); await pilot.pause(0.2)                 # an absence: outside the mode q is nothing, not Linux
                after = list(controls.sent)
                await pilot.press('k'); await until(pilot, lambda: app.keyboard, 'K to enter keyboard mode again', lambda: app.last_error)
                by_key = app.keyboard
                await pilot.press('ctrl+right_square_bracket'); await until(pilot, lambda: not app.keyboard, 'Ctrl-] to leave keyboard mode')
                return before, by_click, routed, unchanged, left, after, by_key, controller.model.log[-1]
        before, by_click, routed, unchanged, left, after, by_key, log = run(scenario())
        self.assertEqual(before, (False, False, 'VGA: K/click mirror keyboard  F6 Start  Ctrl-] Return  1/2/4 tabs  F1 Help'))
        self.assertEqual(by_click, (True, 'mirror', True, 'KEYBOARD → FPGA: all keys go to Linux · Ctrl-] leaves', 'KEYBOARD → FPGA  ·  Ctrl-] leaves', True))
        self.assertEqual(routed, [b'q', b'1', b'2', b'3', b'4', b'\x1b[17~', b'\x1b[[B', b'\x1b[21~', b'\x03', b'\x1b', b'\t',
                                  b'\x1b[A', b'\x1b[B', b'\x1b[D', b'\x1b[C', b'k', b'/', b':', b'\x11', b'\x13', b'\x1b[[A', b'?', b'\r'])
        self.assertEqual(unchanged, ('vga', 'Screen', '', True, True, False, None, True))   # no tab, modal, command, quit, STOP or Start
        self.assertEqual(left, (False, False, False, 'VGA: K/click mirror keyboard  F6 Start  Ctrl-] Return  1/2/4 tabs  F1 Help', 'ACTUAL VGA TEXT', False))       # Ctrl-] left the mode, mirror untouched
        self.assertEqual(after, routed)                                                     # nothing reaches Linux outside the mode
        self.assertTrue(by_key)
        self.assertIn('Keyboard mode left', log)

    def test_keyboard_mode_leaves_on_a_tab_switch_while_the_mirror_keeps_running(self):
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                keyboard_on = lambda what: until(pilot, lambda: app.keyboard, what, lambda: app.last_error)
                keyboard_off = lambda what: until(pilot, lambda: not app.keyboard, what)
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await self._mirror_live(pilot, controller)
                await pilot.press('k'); await keyboard_on('K to enter keyboard mode')
                await pilot.press('1'); await until(pilot, lambda: controls.sent, '1 to reach Linux')   # the digit is a Linux key now
                digit = app.query_one('#tabs').active, app.keyboard, list(controls.sent)
                await tap(pilot, app, '#tabs Tab#--content-tab-terminal')                           # a mouse tab switch leaves the mode
                await tab_shown(pilot, app, 'terminal'); await keyboard_off('the tab click to leave keyboard mode')
                switched = app.query_one('#tabs').active, app.keyboard, controls.exit.is_set(), controller.model.status.mode
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await pilot.press('k'); await keyboard_on('K to enter keyboard mode again')
                await tap(pilot, app, '#tabs Tab#--content-tab-terminal')                           # a tab click again (no jump button exists)
                await tab_shown(pilot, app, 'terminal'); await keyboard_off('the second tab click to leave keyboard mode')
                by_button = app.query_one('#tabs').active, app.keyboard
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await pilot.press('k'); await keyboard_on('K to enter keyboard mode a third time')
                controls.active = False                                                        # the Linux program ended
                vga_status = lambda: str(app.query_one('#vga-status').renderable)
                await until(pilot, lambda: not app.keyboard and 'keyboard: no Linux program running' in vga_status(),
                            'a tick to end keyboard mode with the program', lambda: (app.keyboard, vga_status()))
                ended = app.keyboard, 'keyboard: no Linux program running' in str(app.query_one('#vga-status').renderable)
                await pilot.press('k')
                await until(pilot, lambda: 'needs a running mirror' in app.last_error, 'K to be refused', lambda: (app.keyboard, app.last_error))
                refused = app.keyboard, app.last_error
                return digit, switched, by_button, ended, refused
        digit, switched, by_button, ended, refused = run(scenario())
        self.assertEqual(digit, ('vga', True, [b'1']))
        self.assertEqual(switched, ('terminal', False, False, 'live'))
        self.assertEqual(by_button, ('terminal', False))
        self.assertEqual(ended, (False, True))
        self.assertEqual(refused[0], False); self.assertIn('needs a running mirror with a Linux program', refused[1])

    def test_ctrl_c_outside_keyboard_mode_never_reaches_linux_nor_cancels_a_live_owner(self):
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller)
            cancelled = []
            controller.cancel = lambda: cancelled.append(True)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                await self._mirror_live(pilot, controller)
                await pilot.press('ctrl+c')                                      # Terminal tab, live: nowhere to go
                await until(pilot, lambda: 'only in keyboard mode' in app.last_error, 'Ctrl-C to be refused', lambda: app.last_error)
                on_terminal = list(controls.sent), list(cancelled), 'only in keyboard mode' in app.last_error
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await pilot.press('ctrl+c'); await pilot.pause(0.2)              # an absence: VGA tab, mode off: still nothing
                off = list(controls.sent), list(cancelled)
                await pilot.press('k'); await until(pilot, lambda: app.keyboard, 'K to enter keyboard mode', lambda: app.last_error)
                await pilot.press('ctrl+c'); await until(pilot, lambda: controls.sent, 'Ctrl-C to reach Linux')   # keyboard mode: the guest's interrupt
                on = list(controls.sent), list(cancelled), app.is_running
                await pilot.press('ctrl+right_square_bracket'); await until(pilot, lambda: not app.keyboard, 'Ctrl-] to leave keyboard mode')
                controller.model.status.mode = 'linux'; controls.active = False
                await until(pilot, lambda: app.q('#vga-return').disabled, 'a tick to withdraw the live session')
                await pilot.press('ctrl+c'); await until(pilot, lambda: cancelled, 'Ctrl-C to cancel the host operation')   # not live
                return on_terminal, off, on, list(cancelled), app.is_running
        on_terminal, off, on, cancelled, running = run(scenario())
        self.assertEqual(on_terminal, ([], [], True))
        self.assertEqual(off, ([], []))
        self.assertEqual(on, ([b'\x03'], [], True))
        self.assertEqual(cancelled, [True])
        self.assertTrue(running)                                                # Ctrl-C never quits

    def test_keyboard_mode_is_refused_without_a_mirror_an_idle_child_or_on_a_passive_session(self):
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller, active=False)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                error = lambda: app.last_error
                vga_status = lambda: str(app.query_one('#vga-status').renderable)
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await pilot.press('k'); await until(pilot, lambda: 'press Start first' in error(), 'K to be refused without a mirror', error)
                await tap(pilot, app, '#mirror'); await pilot.pause(0.2)          # an absence: the click refuses the same way
                not_live = app.keyboard, list(controls.sent), app.last_error
                controller.model.status.connection = 'connected'
                controller.model.status.mode = 'live'          # relay live, child IDLE (controls.active False)
                await until(pilot, lambda: ':reserve' in vga_status(), 'a tick to paint the idle relay', vga_status)
                await pilot.press('k')
                await until(pilot, lambda: 'running mirror with a Linux program' in error(), 'K to be refused with an idle child', error)
                idle_child = (app.keyboard, list(controls.sent), app.last_error, str(app.query_one('#vga-status').renderable),
                              app.query_one('#vga-return').disabled, app.query_one('#action-return').disabled)
                controller.session = type('S', (), {'passive_only': True, 'status': controller.model.status,
                                                    'rx': type('F', (), {'closed': True})(), 'tx': type('F', (), {'closed': True})()})()
                controls.active = True
                await until(pilot, lambda: app.q('#vga-return').disabled, 'a tick to withdraw Return on the passive session')
                await pilot.press('k'); await pilot.pause(0.2)                 # an absence: nothing enters or is typed
                passive = app.keyboard, list(controls.sent), app.query_one('#vga-return').disabled
                controller.session = None
                return not_live, idle_child, passive
        not_live, idle_child, passive = run(scenario())
        self.assertEqual(not_live[:2], (False, [])); self.assertIn('press Start first', not_live[2])
        self.assertEqual(idle_child[:2], (False, [])); self.assertIn('running mirror with a Linux program', idle_child[2])
        self.assertIn(':reserve', idle_child[3])              # the status says how to start a program
        self.assertEqual(idle_child[4:], (False, False))      # Return (both buttons) still ends the live relay
        self.assertEqual(passive, (False, [], True))          # a passive session never types into the guest

    def test_bridge_keyboard_refusal_names_the_jtag_reason_without_uart_fallback(self):
        from src.nand2linux.tools.n2l_console_actions import availability
        reason = 'JTAG input unavailable: configure exact cable/device in Settings; no UART fallback'
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller, active=False)
            controls.input_reason = reason
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await self._mirror_live(pilot, controller, mode='bridge')
                vga_status = lambda: str(app.query_one('#vga-status').renderable)
                await pilot.press('k')
                await until(pilot, lambda: reason in app.last_error and reason in vga_status(), 'K to be refused with the JTAG reason',
                            lambda: (app.last_error, vga_status()))
                refused = (app.keyboard, list(controls.sent), app.last_error,
                           str(app.query_one('#vga-status').renderable), app.is_running)
                app.last_error = ''
                await tap(pilot, app, '#mirror')
                await until(pilot, lambda: reason in app.last_error, 'the click to be refused with the JTAG reason', lambda: app.last_error)
                clicked = app.keyboard, list(controls.sent), app.last_error, app.is_running
                controls.input_reason = ''
                return refused, clicked, availability(app.control, 'input.enter'), availability(app.control, 'input.send')
        refused, clicked, enter, send = run(scenario())
        self.assertEqual(refused[:2], (False, []))
        self.assertIn(reason, refused[2]); self.assertIn(reason, refused[3]); self.assertTrue(refused[4])
        self.assertEqual(clicked[:2], (False, [])); self.assertIn(reason, clicked[2]); self.assertTrue(clicked[3])
        self.assertEqual(enter, (False, 'JTAG input is not active'))
        self.assertEqual(send, (False, 'JTAG input is not active'))

    def test_vga_tab_scrolls_with_a_size_hint_on_a_small_terminal_and_is_full_at_120x46(self):
        async def scenario(size):
            controller, workbench, app = self.compose()
            async with app.run_test(size=size) as pilot:
                await pilot.pause()
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                line3 = lambda: (str(app.query_one('#vga-status').renderable).split('\n') + ['', '', ''])[2]
                await until(pilot, lambda: 'mirror shown' in line3() or 'enlarge to' in line3(), 'a tick to paint the size hint', line3)
                scroller = app.query_one('#vga-scroll')
                hint = str(app.query_one('#vga-status').renderable).split('\n')[2]
                return scroller.max_scroll_y > 0, scroller.max_scroll_x > 0, hint, app.query_one('#mirror').region.height
        small = run(scenario((96, 28)))
        self.assertTrue(small[0])                                         # the pane scrolls vertically
        self.assertIn('terminal 96×28: enlarge to 82×32 for the full screen', small[2])
        self.assertEqual(small[3], 32)                                    # never cut: still 1:1
        medium = run(scenario((120, 40)))                                 # three-row actions leave the pane one row short
        self.assertTrue(medium[0]); self.assertIn('terminal 120×40: enlarge to 82×32 for the full screen', medium[2])
        self.assertEqual(medium[3], 32)
        full = run(scenario((120, 46)))
        self.assertEqual((full[0], full[1]), (False, False))
        self.assertIn('full 82×32 mirror shown', full[2])
        self.assertIn('Ctrl-] leaves keyboard mode, Ctrl-] again stops the mirror', full[2])

    def test_vga_status_block_shows_pending_errors_and_faults_next_to_the_mirror(self):
        """The status row stays visible on the VGA tab; in addition a refusal, an unsupported key or a fault
        raised there takes the block's third line in red, next to the mirror, until it clears."""
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller, active=False)       # no mirror yet
            async with app.run_test(size=(120, 46)) as pilot:                 # 46 rows: the full mirror fits beside strip + status
                await pilot.pause()
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                line3 = lambda: (str(app.query_one('#vga-status').renderable).split('\n') + ['', '', ''])[2]
                shown = app.query_one('#status').display
                app.dispatch('vga-start')                                               # refused: disconnected
                await until(pilot, lambda: line3().startswith('✗ Start screen'), 'the refusal on the third line', line3)
                refused = str(app.query_one('#vga-status').renderable).split('\n')[2], set(app.query_one('#vga-status').classes)
                app.note_error('REVIEW-PROBE'); await until(pilot, lambda: 'REVIEW-PROBE' in line3(), 'the noted error', line3)
                noted = str(app.query_one('#vga-status').renderable).split('\n')[2]
                controls.active = True
                await self._mirror_live(pilot, controller)
                await pilot.press('k'); await until(pilot, lambda: app.keyboard, 'K to enter keyboard mode', lambda: app.last_error)
                await pilot.press('shift+pageup')                                       # no sequence: reported here
                await until(pilot, lambda: 'unsupported host key' in line3(), 'the unsupported key report', line3)
                unsupported = str(app.query_one('#vga-status').renderable).split('\n')[2]
                await pilot.press('a')                                                  # a forwarded key clears it
                await until(pilot, lambda: controls.sent and not line3().startswith('✗'), 'a forwarded key to clear the report', line3)
                cleared = str(app.query_one('#vga-status').renderable).split('\n')[2], set(app.query_one('#vga-status').classes)
                controller.model.status.health = 'faulted'; controller.model.status.fault = 'live lease uncertain'
                await until(pilot, lambda: line3().startswith('✗ FAULT'), 'a tick to paint the fault', line3)
                faulted = str(app.query_one('#vga-status').renderable).split('\n')[2], set(app.query_one('#vga-status').classes)
                return shown, refused, noted, unsupported, cleared, faulted, list(controls.sent)
        shown, refused, noted, unsupported, cleared, faulted, sent = run(scenario())
        self.assertTrue(shown)                                            # status row visible on the VGA tab too
        self.assertTrue(refused[0].startswith('✗ Start screen: connect and sync first')); self.assertIn('error', refused[1])
        self.assertEqual(noted, '✗ REVIEW-PROBE')
        self.assertEqual(unsupported, '✗ unsupported host key shift+pageup; nothing transmitted')
        self.assertTrue(cleared[0].startswith('full 82×32 mirror shown')); self.assertNotIn('error', cleared[1]); self.assertIn('live', cleared[1])
        self.assertEqual(faulted, ('✗ FAULT live lease uncertain', faulted[1])); self.assertIn('error', faulted[1])
        self.assertEqual(sent, [b'a'])

    def test_vga_start_is_gated_on_a_synced_linux_prompt_and_return_stops_the_mirror(self):
        async def scenario():
            controller, workbench, app = self.compose()
            issued = []
            app.submit_command = lambda text: issued.append(text)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                shown = lambda: screen_name(app)
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                app.dispatch('vga-start')                                            # disconnected: disabled, and refused in plain words by key
                await until(pilot, lambda: 'connect and sync first' in app.last_error, 'Start to be refused', lambda: app.last_error)
                refused = app.query_one('#vga-start').disabled, list(issued), app.last_error
                controller.model.status.connection, controller.model.status.mode, controller.model.status.health = 'connected', 'linux', 'ok'
                await until(pilot, lambda: not app.query_one('#vga-start').disabled, 'a tick to offer Start on the synced prompt')
                enabled = app.query_one('#vga-start').disabled
                await tap(pilot, app, '#vga-start'); await until(pilot, lambda: issued, 'Start to probe the bridge')   # = the Screen chip action: probe first
                started = list(issued), app._screen and app._screen['stage'], 'screen' in app._timing
                app._screen = None
                controls = self._live_controls(controller)
                await self._mirror_live(pilot, controller)
                ret = app.query_one('#vga-return').disabled, app.query_one('#vga-start').disabled
                await tap(pilot, app, '#vga-return'); await until(pilot, lambda: shown() == 'ConfirmScreen', 'Return to ask first', shown)
                modal = type(app.screen).__name__
                await tap(pilot, app, '#confirm-no'); await until(pilot, lambda: app.screen is app.base, 'No to close the question', shown)
                kept = controls.exit.is_set()
                await released(pilot, app.query_one('#vga-return'))
                await tap(pilot, app, '#vga-return'); await until(pilot, lambda: shown() == 'ConfirmScreen', 'Return to ask again', shown)
                await tap(pilot, app, '#confirm-yes'); await until(pilot, controls.exit.is_set, 'Yes to request the live exit')
                return refused, enabled, started, ret, modal, kept, controls.exit.is_set(), controller.model.log[-1]
        refused, enabled, started, ret, modal, kept, stopped, log = run(scenario())
        self.assertTrue(refused[0]); self.assertEqual(refused[1], []); self.assertIn('connect and sync first', refused[2])
        self.assertFalse(enabled)
        self.assertEqual(started, (['/bridge-probe'], 'probe', True))
        self.assertEqual(ret, (False, True))                              # mirror running: Return offered, Start not
        self.assertEqual(modal, 'ConfirmScreen')
        self.assertFalse(kept)
        self.assertTrue(stopped)
        self.assertIn('Live exit requested', log)

    def test_masthead_health_labels_live_ok_only_while_connected_and_live(self):
        """LIVE/OK is a display label for a busy live
        session; the Session health itself is never rewritten, and a fault always shows FAULTED."""
        async def scenario():
            controller, workbench, app = self.compose()
            s = controller.model.status
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                seen = []
                masthead = lambda: str(app.query_one('#masthead').renderable)
                for connection, mode, health, painted in (('connected', 'live', 'busy', '[LIVE/OK]'), ('disconnected', 'live', 'busy', '[DISCONNECTED]'),
                                                          ('connected', 'linux', 'busy', 'LINUX'), ('connected', 'live', 'faulted', '[FAULTED]')):
                    s.connection, s.mode, s.health = connection, mode, health
                    await until(pilot, lambda: painted in masthead(), f'a tick to paint {connection}/{mode}/{health}', masthead)
                    seen.append((str(app.query_one('#masthead').renderable), s.health, set(app.query_one('#status').classes)))
                return seen
        seen = run(scenario())
        self.assertIn('[LIVE/OK] LIVE', seen[0][0]); self.assertEqual(seen[0][1], 'busy')   # label only
        self.assertNotIn('LIVE/OK', seen[1][0])                                              # not connected
        self.assertIn('[BUSY] LINUX', seen[2][0])                                            # not live
        self.assertIn('[FAULTED] LIVE', seen[3][0]); self.assertIn('faulted', seen[3][2])   # fault stays red

    def test_setup_form_first_screen_connect_and_sync_and_settings(self):
        """No --port: the first screen is the prefilled setup form. A bad answer stays with the reason;
        Connect & sync records the settings like the CLI flags, issues /connect once and, once the
        connection has landed and the worker is idle, exactly one /sync; F9 reopens it as Settings
        and Save persists without connecting."""
        from unittest.mock import patch
        async def scenario():
            controller = Controller(port=None, output=None)
            workbench = Workbench(self.root)
            issued = []
            def command(line):                       # a connect starts the worker (busy) until it lands
                issued.append(line)
                if line == '/connect':
                    controller.thread = SimpleNamespace(is_alive=lambda: True, join=lambda *a, **k: None)
                return True
            controller.command = command
            settings_root = self.root / 'settings-root'; (settings_root / 'workdir').mkdir(parents=True)
            with patch.object(app_module.setup, 'ROOT', settings_root), \
                 patch.object(app_module.setup, 'guess_windows_python', return_value=sys.executable):
                app = app_module.build_app(controller, workbench, show_setup=True)
                async with app.run_test(size=(130, 50)) as pilot:
                    shown = lambda: screen_name(app)
                    focused = lambda: getattr(app.focused, 'id', None)
                    await until(pilot, lambda: shown() == 'SetupScreen', 'the first-run setup form', shown)
                    first = type(app.screen).__name__, str(app.screen.query_one('#setup-windows_python').value)
                    hints = [str(s.renderable) for s in app.screen.query('#setup .hint')]
                    app.screen.query_one('#setup-port').value = ''
                    error = lambda: str(app.screen.query_one('#setup-error').renderable) if shown() == 'SetupScreen' else shown()
                    await tap(pilot, app, '#setup-connect'); await until(pilot, lambda: 'port:' in error(), 'the form to name the bad port', error)
                    bad = type(app.screen).__name__, str(app.screen.query_one('#setup-error').renderable)
                    app.screen.query_one('#setup-port').value = 'COM9'
                    app.screen.query_one('#setup-host_directory').value = str(self.root)
                    app.screen.query_one('#setup-port').focus(); await until(pilot, lambda: focused() == 'setup-port', 'the port field focus', focused)
                    await pilot.press('enter')                                         # Enter in a field: keep text, go to the button
                    await until(pilot, lambda: focused() == 'setup-connect', 'Enter to move to Connect', focused)
                    kept = str(app.screen.query_one('#setup-port').value), app.focused.id
                    await released(pilot, app.screen.query_one('#setup-connect'))
                    await pilot.press('enter')                                         # second Enter = Connect & sync
                    await until(pilot, lambda: shown() == 'Screen' and issued, 'Connect & sync to close the form and connect', lambda: (shown(), issued))
                    after = (type(app.screen).__name__, controller.port, controller.model.status.port,
                             controller.windows_python, bool(controller.output), issued[:], app._sync_pending)
                    saved = app_module.setup.load()
                    await pilot.pause(0.3)                                             # an absence: no sync while the worker runs
                    still = issued[:], app._sync_pending                              # worker still running: no sync yet
                    controller.model.status.connection = 'connected'; controller.thread = None   # landed
                    await until(pilot, lambda: '/sync' in issued, 'a tick to chain the sync', lambda: issued)
                    chained = issued[:], app._sync_pending
                    await pilot.pause(0.3)                                             # an absence: the sync is never repeated
                    once = issued[:]
                    await pilot.press('f9'); await until(pilot, lambda: shown() == 'SetupScreen', 'F9 to open Settings', shown)
                    settings = type(app.screen).__name__, str(app.screen.query_one('#setup-port').value), str(app.screen.query_one('.setup-title').renderable)
                    app.screen.query_one('#setup-port').value = 'COM10'
                    await tap(pilot, app, '#setup-save'); await until(pilot, lambda: shown() == 'Screen', 'Save to close Settings', shown)
                    saved2 = app_module.setup.load()['port'], type(app.screen).__name__, issued[:], controller.port
                    return first, hints, bad, kept, after, saved, still, chained, once, settings, saved2
        first, hints, bad, kept, after, saved, still, chained, once, settings, saved2 = run(scenario())
        self.assertEqual(kept, ('COM9', 'setup-connect'))
        self.assertEqual(still, (['/connect'], True))
        self.assertEqual(first, ('SetupScreen', sys.executable))            # python.exe prefilled by existence check
        self.assertTrue(hints and all(len(h) <= 110 for h in hints))         # one short hint line per field
        self.assertEqual(bad[0], 'SetupScreen'); self.assertIn('port:', bad[1])
        self.assertEqual(after[:5], ('Screen', 'COM9', 'COM9', sys.executable, True))
        self.assertEqual(after[5], ['/connect']); self.assertTrue(after[6])
        # the disabled host_directory field was set to self.root above: ignored, the fixed default is what load() reports
        self.assertEqual((saved['port'], saved['windows_python'], saved['host_directory']), ('COM9', sys.executable, str(self.root / 'settings-root')))
        self.assertEqual(chained, (['/connect', '/sync'], False))            # exactly one sync after the connect landed
        self.assertEqual(once, ['/connect', '/sync'])                        # never repeated
        self.assertEqual(settings, ('SetupScreen', 'COM9', 'SETTINGS'))
        self.assertEqual(saved2, ('COM10', 'Screen', ['/connect', '/sync'], 'COM10'))   # Save persists, no connect

    def test_setup_form_quit_and_cancel_paths(self):
        from unittest.mock import patch
        async def scenario():
            controller = Controller(port=None, output=None)
            workbench = Workbench(self.root)
            settings_root = self.root / 'settings-root'; (settings_root / 'workdir').mkdir(parents=True)
            with patch.object(app_module.setup, 'ROOT', settings_root):
                app = app_module.build_app(controller, workbench, show_setup=True)
                async with app.run_test(size=(130, 50)) as pilot:
                    shown = lambda: screen_name(app)
                    form = lambda what: until(pilot, lambda: shown() == 'SetupScreen', what, shown)
                    closed = lambda what: until(pilot, lambda: shown() == 'Screen', what, shown)
                    transport_hint = lambda: str(app.screen.query_one('#setup-transport-hint').renderable)
                    await form('the first-run setup form')
                    app.screen.query('#setup-transport RadioButton')[2].value = True    # Start disconnected
                    await until(pilot, lambda: 'Connect asks later' in transport_hint(), 'the hint to follow the radio', transport_hint)
                    hint = str(app.screen.query_one('#setup-transport-hint').renderable)
                    await tap(pilot, app, '#setup-save'); await closed('Save to open disconnected')   # Open disconnected
                    opened = type(app.screen).__name__, controller.port, app_module.setup.load()['transport'], hint
                    await pilot.press('f2'); await form('F2 without a port to reopen the form')   # no port yet: the form again
                    reopened = type(app.screen).__name__
                    await pilot.press('escape'); await closed('Escape to cancel the form')        # cancel: app keeps running
                    cancelled = app.is_running, type(app.screen).__name__
                    await pilot.press('f9'); await form('F9 to open Settings')                    # Settings, then Esc: still running
                    await pilot.press('escape'); await closed('Escape to close Settings')
                    settings_esc = app.is_running, type(app.screen).__name__
                    issued = []
                    controller.command = lambda line: issued.append(line) or True     # a connect that is refused/never runs
                    await pilot.press('f2'); await form('F2 to reopen the form')
                    before = transport_hint()
                    app.screen.query('#setup-transport RadioButton')[1].value = True   # Direct serial
                    await until(pilot, lambda: transport_hint() != before, 'the hint to follow Direct serial', transport_hint)
                    app.screen.query_one('#setup-port').value = '/dev/ttyUSB0'
                    app.screen.query_one('#setup-host_directory').value = str(self.root)
                    await tap(pilot, app, '#setup-connect'); await until(pilot, lambda: issued, 'Connect to issue /connect', shown)
                    await until(pilot, lambda: not app._sync_pending, 'the sync to be dropped without a worker')
                    refused = issued[:], app._sync_pending                              # no worker started: sync dropped
                    controller.model.status.connection = 'connected'
                    await pilot.pause(0.3)                                              # an absence: no sync follows
                    later = issued[:]                                                   # no sync attached to a later connect
                    controller.model.status.connection = 'disconnected'; controller.port = None
                    await pilot.press('slash'); await pilot.pause()
                    for ch in 'connect-passive': await pilot.press(ch)
                    await pilot.press('enter'); await form('/connect-passive to open the form')
                    passive_button = str(app.screen.query_one('#setup-connect').label)
                    await tap(pilot, app, '#setup-connect'); await until(pilot, lambda: len(issued) == 2, 'Connect read-only to issue', lambda: issued)
                    await until(pilot, lambda: not app._sync_pending, 'no sync to be armed for a read-only connect')
                    passive = issued[:], app._sync_pending
                    return opened, reopened, cancelled, settings_esc, refused, later, passive_button, passive
        opened, reopened, cancelled, settings_esc, refused, later, passive_button, passive = run(scenario())
        self.assertEqual(cancelled, (True, 'Screen'))
        self.assertEqual(settings_esc, (True, 'Screen'))
        self.assertEqual(refused, (['/connect'], False))
        self.assertEqual(later, ['/connect'])
        self.assertEqual(passive_button, 'Connect read-only')
        self.assertEqual(passive, (['/connect', '/connect-passive'], False))
        self.assertEqual(opened[:3], ('Screen', None, 'Start disconnected'))   # saved, nothing configured
        self.assertIn('Connect asks later', opened[3])                         # hint follows the radio choice
        self.assertEqual(reopened, 'SetupScreen')
        async def quit_first():
            controller = Controller(port=None, output=None)
            settings_root = self.root / 'settings-root-2'; (settings_root / 'workdir').mkdir(parents=True)
            with patch.object(app_module.setup, 'ROOT', settings_root):
                app = app_module.build_app(controller, Workbench(self.root), show_setup=True)
                async with app.run_test(size=(130, 50)) as pilot:
                    await until(pilot, lambda: screen_name(app) == 'SetupScreen', 'the first-run setup form', lambda: screen_name(app))
                    await tap(pilot, app, '#setup-cancel')                                  # Quit on the first screen
                    await until(pilot, lambda: not app.is_running, 'Quit to stop the app')
                    return app.is_running
        self.assertFalse(run(quit_first()))

    def test_start_screen_builds_checks_the_guest_and_launches_after_one_confirm(self):
        """Synced Linux prompt -> Screen: relay build (patched), checked presence command, /workbench plan,
        one confirm -> /confirm DIGEST; a missing relay offers the upload with its estimate instead; the
        status row says what to do in plain words before that."""
        from unittest.mock import patch
        fake = {'status': 'validated', 'bytes': 122420, 'sha256': 'ab' * 32, 'artifact': '/tmp/relay.elf',
                'guest': '/tmp/n2lwb06/relay', 'seconds': 0.9}
        async def scenario(present):
            controller = Controller(port='COM9', output=str(self.root / ('out-' + str(present))))
            workbench = Workbench(self.root)
            issued = []
            def command(line):
                issued.append(line)
                if line.startswith('echo N2LCHK'):
                    tag = line.split(';')[0].split()[1]
                    controller.model.command_output(line, (tag + '\n' + (fake['sha256'] + '  /tmp/n2lwb06/relay' if present else 'N2L_RELAY_MISSING') + '\n' + tag + 'END\n').encode())
                elif line.startswith('/workbench') or line.startswith('/upload-workbench'):
                    controller.pending_program = (b'elf', {'confirmation': 'd1' * 32, 'op': 'workbench'})
                elif line.startswith('/confirm') and not present:
                    controller.thread = SimpleNamespace(is_alive=lambda: True, join=lambda *a, **k: None)  # upload worker runs
                return True
            controller.command = command
            controller.bridge_present = False          # this build has no hardware bridge: the relay path
            controller.model.output.extend(f'old line {i}' for i in range(2000))   # transcript already at its cap
            settings_root = self.root / f'settings-{present}'; (settings_root / 'workdir').mkdir(parents=True)
            with patch.object(app_module.setup, 'ROOT', settings_root), patch.object(app_module.relay, 'build', return_value=dict(fake)), \
                 patch.object(app_module.setup, 'default_manifest', return_value=None, create=True):
                app = app_module.build_app(controller, workbench)
                async with app.run_test(size=(130, 44)) as pilot:
                    shown = lambda: screen_name(app)
                    await until(pilot, lambda: 'press Start screen' in status_text(app), 'the first tick to paint the status row', lambda: status_text(app))
                    before = status_text(app), app.query_one('#action-screen').disabled
                    controller.model.status.connection = 'connected'; controller.model.status.mode = 'linux'
                    controller.prompt, controller.helper = '# ', None
                    await until(pilot, lambda: not app.query_one('#action-screen').disabled, 'a tick to offer Screen on the synced prompt')
                    enabled = app.query_one('#action-screen').disabled
                    app.settings_done(dict(app_module.setup.DEFAULTS, transport='Direct serial (/dev/tty...)', port='COM9',
                                           host_directory=str(self.root), sdk_manifest=str(self.root / 'note.txt')), False)
                    await tap(pilot, app, '#group-vga'); await until(pilot, lambda: app.screen.query('#menu-action-screen'), 'the VGA group menu', shown)
                    await tap(pilot, app, '#menu-action-screen')
                    await until(pilot, lambda: shown() == 'ConfirmScreen', 'the relay check to ask one confirmation', lambda: (shown(), issued, app._screen))
                    modal = type(app.screen).__name__, (str(app.screen.query_one('#confirm Static').renderable) if type(app.screen).__name__ == 'ConfirmScreen' else '')
                    detail = str(app.screen.query('#confirm Static')[1].renderable) if type(app.screen).__name__ == 'ConfirmScreen' else ''
                    await tap(pilot, app, '#confirm-yes')
                    await until(pilot, lambda: app._screen and app._screen.get('stage') in ('launching', 'uploading'),
                                'Yes to launch or upload the relay', lambda: (issued, app._screen and app._screen.get('stage')))
                    stage = app._screen and app._screen.get('stage')
                    quit_refused = None
                    if present:
                        controller.model.status.mode = 'live'; controller.live_controls = SimpleNamespace(active=True, exit=None, put=lambda d: None)
                        masthead = lambda: str(app.query_one('#masthead').renderable)
                        await until(pilot, lambda: 'LIVE' in masthead(), 'a tick to paint the live session', masthead)
                        await pilot.press('ctrl+q')                                                 # not in keyboard mode: a host key
                        await until(pilot, lambda: 'Quit refused' in app.last_error or not app.is_running, 'Ctrl-Q to be refused', lambda: app.last_error)

                        quit_refused = app.is_running, 'Quit refused' in app.last_error
                        controller.live_controls = None; controller.model.status.mode = 'linux'
                    return before, enabled, issued[:], modal, detail, stage, quit_refused
        before, enabled, issued, modal, detail, stage, quit_refused = run(scenario(True))
        self.assertEqual(quit_refused, (True, True))                                       # Ctrl-Q while live: refused, still running
        self.assertIn('press Start screen', before[0]); self.assertTrue(before[1])          # disconnected: disabled, plain hint
        self.assertFalse(enabled)                                                           # synced Linux prompt: enabled
        self.assertTrue(issued[0].startswith('echo N2LCHK') and 'test -f /tmp/n2lwb06/relay && sha256sum' in issued[0])   # tagged presence command first
        self.assertEqual(issued[1], f"/workbench /tmp/relay.elf {'ab' * 32} /tmp/n2lwb06/relay")
        self.assertEqual(modal[0], 'ConfirmScreen'); self.assertIn('Start the Linux screen?', modal[1]); self.assertIn(('d1' * 32)[:16], detail)
        self.assertEqual(issued[2], '/confirm ' + 'd1' * 32); self.assertEqual(stage, 'launching')
        before, enabled, issued, modal, detail, stage, _ = run(scenario(False))
        self.assertEqual(modal[0], 'ConfirmScreen'); self.assertIn('no relay', modal[1]); self.assertIn('25 minutes', detail)
        self.assertEqual(issued[1], f"/upload-workbench /tmp/relay.elf {'ab' * 32} /tmp/n2lwb06/relay")   # upload only after the explicit yes
        self.assertEqual(issued[2], '/confirm ' + 'd1' * 32); self.assertEqual(stage, 'uploading')

    def test_pipeline_strip_chips_follow_state_and_open_one_action(self):
        """The eight chips render on every tab, follow the session state, and a chip's detail modal offers
        exactly one action that routes to the existing path (Connect & sync arms the sync chain)."""
        from unittest.mock import patch
        async def scenario():
            controller = Controller(port='COM9', output=str(self.root / 'out'))
            workbench = Workbench(self.root)
            issued = []
            def command(line):                       # a connect keeps the worker busy until it lands
                issued.append(line)
                if line == '/connect':
                    controller.thread = SimpleNamespace(is_alive=lambda: True, join=lambda *a, **k: None)
                return True
            controller.command = command
            settings_root = self.root / 'settings'; (settings_root / 'workdir').mkdir(parents=True)
            with patch.object(app_module.setup, 'ROOT', settings_root):
                app = app_module.build_app(controller, workbench)
                async with app.run_test(size=(130, 44)) as pilot:
                    shown = lambda: screen_name(app)
                    chip = lambda key: str(app.base.query_one(f'#chip-{key}').label)
                    await until(pilot, lambda: getattr(app, 'chips', None), 'the first tick to evaluate the chips')
                    labels = {b.id: str(b.label) for b in app.query('#strip Button')}
                    await pilot.press('4'); await tab_shown(pilot, app, 'build')
                    on_files = app.query_one('#groups').display
                    await tap(pilot, app, '#group-uart'); await until(pilot, lambda: app.screen.query('#menu-stage-uart'), 'the UART group menu', shown)
                    await tap(pilot, app, '#menu-stage-uart'); await until(pilot, lambda: shown() == 'StageScreen', 'the UART chip dialog', shown)
                    modal = type(app.screen).__name__, str(app.screen.query_one('#stage-action').label), str(app.screen.query_one('#stage-estimate').renderable)
                    await tap(pilot, app, '#stage-action'); await until(pilot, lambda: issued, 'Connect & sync to connect', shown)
                    after = issued[:], app._sync_pending, 'connect' in app._timing
                    controller.model.status.connection = 'connected'; controller.model.status.mode = 'linux'; controller.thread = None
                    await until(pilot, lambda: '/sync' in issued and chip('uart') == '✔ UART' and app.history.last('connect'),
                                'a tick to chain the sync and repaint the strip', lambda: (issued, chip('uart')))
                    synced = {b.id: str(b.label) for b in app.query('#strip Button')}, [l for l in issued]
                    recorded = app.history.last('connect')
                    controller.model.status.mode = 'live'; controller.model.status.health = 'busy'
                    await until(pilot, lambda: chip('screen') == '✔ Screen', 'a tick to paint the live screen chip', lambda: chip('screen'))
                    live = {b.id: str(b.label) for b in app.query('#strip Button')}
                    return labels, on_files, modal, after, synced, recorded, live
        labels, on_files, modal, after, synced, recorded, live = run(scenario())
        self.assertEqual(list(labels), [f'chip-{k}' for k in app_module.pipeline.ORDER])
        self.assertEqual((labels['chip-uart'], labels['chip-sdk'][0]), ('? UART', '✔' if __import__('src.nand2linux.tools.n2l_console_sdk', fromlist=['x']).default_manifest() else '✘'))
        self.assertTrue(on_files)                                                    # visible on every tab
        self.assertEqual(modal[:2], ('StageScreen', 'Connect & sync')); self.assertIn('estimate ~20 s', modal[2])
        self.assertEqual((after[0], after[1], after[2]), (['/connect'], True, True))
        self.assertEqual((synced[0]['chip-uart'], synced[0]['chip-linux'], synced[0]['chip-screen']), ('✔ UART', '✔ Linux', '✘ Screen'))
        self.assertEqual(synced[1], ['/connect', '/sync'])                          # the chained sync followed
        self.assertTrue(recorded and recorded['ok'])                                 # duration remembered for the estimate
        self.assertEqual((live['chip-screen'], live['chip-linux']), ('✔ Screen', '✔ Linux'))

    def test_monitor_chip_gating_build_confirm_and_history(self):
        """Monitor chip: F12 opens its dialog; disconnected or with Linux loaded it has no action; connected
        in mode unknown its one action needs the loader settings, then builds the monitor (patched), derives the
        profile, issues the exact `/monitor` plan, asks one confirmation and issues `/confirm DIGEST`; the landed
        result is remembered for the estimate and the chip; mode monitor disables Sync and tells that the boot ROM
        is gone. Cancelling the confirmation drops the plan."""
        import time
        from unittest.mock import patch
        fake_build = {'bytes': 11004, 'build_digest': 'ac54112d' + 'f' * 56, 'sha256': 'cc' * 32,
                      'artifacts': {'bin': str(self.root / 'monitor.bin')}}
        async def scenario(confirm):
            controller = Controller(port='COM9', output=str(self.root / f'out-{confirm}'))
            workbench = Workbench(self.root)
            issued = []
            def command(line):
                issued.append(line)
                if line.startswith('/monitor'):
                    controller.pending_program = (object(), {'confirmation': 'e2' * 32, 'op': 'monitor', 'payload_set': 'monitor'})
                elif line.startswith('/confirm'):
                    controller.thread = SimpleNamespace(is_alive=lambda: True, join=lambda *a, **k: None)   # the owner worker runs
                return True
            controller.command = command
            settings_root = self.root / f'settings-monitor-{confirm}'; (settings_root / 'workdir').mkdir(parents=True)
            profile = self.root / 'linux-profile.json'; profile.write_text('{}')
            binding = self.root / 'binding'; binding.mkdir(exist_ok=True)
            with patch.object(app_module.setup, 'ROOT', settings_root), \
                 patch.object(app_module.monitor_build, 'cached_build', return_value=fake_build) as build, \
                 patch.object(app_module.monitor_build, 'profile_for', return_value={'id': 'aa76-monitor'}) as derive, \
                 patch.object(app_module.monitor_build, 'write_profile', return_value='ab' * 32) as write:
                app = app_module.build_app(controller, workbench)
                async with app.run_test(size=(130, 44)) as pilot:
                    shown = lambda: screen_name(app)
                    base = lambda: app.screen is app.base
                    chip = lambda key: str(app.base.query_one(f'#chip-{key}').label)
                    error = lambda: app.last_error
                    await until(pilot, lambda: getattr(app, 'chips', None), 'the first tick to evaluate the chips')
                    labels = {b.id: str(b.label) for b in app.query('#strip Button')}
                    await pilot.press('f12'); await until(pilot, lambda: shown() == 'StageScreen', 'F12 to open the Monitor dialog', shown)
                    offline = (type(app.screen).__name__, str(app.screen.query_one('#stage-title').renderable),
                               app.screen.query_one('#stage-action').disabled)
                    await pilot.press('escape'); await until(pilot, base, 'Escape to close the dialog', shown)
                    controller.model.status.connection = 'connected'; controller.model.status.mode = 'linux'
                    await until(pilot, lambda: chip('linux') == '✔ Linux', 'a tick to paint the Linux prompt', lambda: chip('linux'))
                    app.pipeline_action('monitor')
                    await until(pilot, lambda: 'runs before Linux' in error(), 'the Monitor action to be refused on Linux', error)
                    linux_refusal = app.last_error, {b.id: str(b.label) for b in app.query('#strip Button')}['chip-monitor']
                    controller.model.status.mode = 'unknown'
                    await until(pilot, lambda: chip('linux') != '✔ Linux', 'a tick to paint the unknown mode', lambda: chip('linux'))
                    await pilot.press('f12'); await until(pilot, lambda: shown() == 'StageScreen', 'F12 to reopen the Monitor dialog', shown)
                    ready = (str(app.screen.query_one('#stage-action').label), app.screen.query_one('#stage-action').disabled,
                             str(app.screen.query_one('#stage-estimate').renderable))
                    await tap(pilot, app, '#stage-action')                                  # no loader settings yet
                    await until(pilot, lambda: 'Settings' in error(), 'the action to ask for the loader settings', error)
                    unconfigured = app.last_error, issued[:]
                    app.settings_done(dict(app_module.setup.DEFAULTS, transport='Direct serial (/dev/tty...)', port='COM9',
                                           host_directory=str(self.root), loader_profile=str(profile),
                                           loader_profile_sha256='a' * 64, loader_binding=str(binding)), False)
                    app.pipeline_action('monitor')
                    await until(pilot, lambda: shown() == 'ConfirmScreen', 'the monitor plan to ask one confirmation', lambda: (shown(), issued, error()))
                    is_modal = type(app.screen).__name__ == 'ConfirmScreen'
                    modal = (type(app.screen).__name__, str(app.screen.query_one('#confirm Static').renderable) if is_modal else '',
                             str(app.screen.query('#confirm Static')[1].renderable) if is_modal else '')
                    strip_running = {c['key']: f"{c['glyph']} {c['label']}" for c in app.chips}['chip-monitor'.split('-')[1]]
                    if not confirm:
                        await tap(pilot, app, '#confirm-no')
                        await until(pilot, lambda: base() and app._monitor is None, 'Cancel to drop the monitor plan', lambda: (shown(), app._monitor))
                        return labels, offline, linux_refusal, ready, unconfigured, issued[:], modal, strip_running, (app._monitor, controller.pending_program, app.controller.model.log[-1])
                    await tap(pilot, app, '#confirm-yes'); await until(pilot, lambda: len(issued) >= 2, 'Yes to issue /confirm', lambda: issued)
                    stage = app._monitor and app._monitor['stage']
                    controller.thread = None; controller.model.status.mode = 'monitor'         # the transaction landed
                    controller.results['monitor'] = {'result': {'mode': 'monitor', 'seconds': 7.5, 'summary': '9/9 PASS ac54112d',
                                                                'report': {'ok': True, 'echo': True, 'digest8': 'ac54112d', 'failed': []}},
                                                     'error': None, 'at': time.monotonic()}
                    await until(pilot, lambda: app._monitor is None and chip('monitor') == '✔ Monitor',
                                'a tick to record the landed monitor', lambda: (app._monitor, chip('monitor')))
                    after = ({b.id: str(b.label) for b in app.query('#strip Button')}, app.history.last('monitor'),
                             app.query_one('#action-sync').disabled, app._monitor, {c['key']: c for c in app.chips})
                    return (labels, offline, linux_refusal, ready, unconfigured, issued[:], modal, strip_running, stage, after,
                            build.call_args, derive.call_args, write.call_args)
        labels, offline, linux_refusal, ready, unconfigured, issued, modal, strip_running, stage, after, build, derive, write = run(scenario(True))
        self.assertEqual(labels['chip-monitor'], '? Monitor')
        self.assertEqual(list(labels).index('chip-monitor'), list(labels).index('chip-uart') + 1)
        self.assertEqual(offline, ('StageScreen', '? Monitor — UNKNOWN', True))                    # disconnected: no action
        self.assertIn('runs before Linux', linux_refusal[0]); self.assertEqual(linux_refusal[1], '? Monitor')
        self.assertEqual(ready[:2], ('Run monitor', False)); self.assertIn('estimate ~30 s', ready[2])
        self.assertIn('Settings', unconfigured[0]); self.assertEqual(unconfigured[1], [])           # nothing issued unconfigured
        self.assertEqual(build.args[0], app_module.pipeline.history_path().parent / 'monitor')
        self.assertEqual((derive.args, derive.kwargs), ((str(self.root / 'linux-profile.json'), str(self.root / 'monitor.bin')), {'approved_sha256': 'a' * 64}))
        mb = app_module.monitor_build
        profile_name = f"profile-{mb.sha256(mb.profile_bytes({'id': 'aa76-monitor'}))[:16]}.json"   # named by its own digest
        self.assertEqual(write.args[1], self.root / profile_name)
        self.assertEqual(issued[0], f"/monitor {self.root / profile_name} {'ab' * 32} {self.root / 'binding'} {self.root / 'monitor.bin'} 2000000 LOADER_READY")
        self.assertEqual(modal[0], 'ConfirmScreen'); self.assertIn('Run the bring-up monitor?', modal[1])
        self.assertIn('ac54112d', modal[2]); self.assertIn(('e2' * 32)[:16], modal[2]); self.assertIn('boot ROM is gone', modal[2])
        self.assertEqual(strip_running, '… Monitor')
        self.assertEqual((issued[1], stage), ('/confirm ' + 'e2' * 32, 'running'))
        strip, recorded, sync_disabled, state, chips = after
        self.assertEqual((strip['chip-monitor'], strip['chip-linux'], strip['chip-programmed']), ('✔ Monitor', '? Linux', '✔ Programmed'))
        self.assertEqual((recorded['ok'], recorded['seconds'], recorded['detail'], recorded['digest']), (True, 7.5, '9/9 PASS ac54112d', 'ac54112d'))
        self.assertEqual(app_module.pipeline.History(app_module.pipeline.history_path()).estimate('monitor'), 7.5)
        self.assertTrue(sync_disabled); self.assertIsNone(state)
        self.assertIn('boot ROM again', chips['linux']['detail']); self.assertIn('monitor report answered', chips['programmed']['detail'])
        self.assertIsNone(chips['monitor']['action'])
        *_, issued, modal, strip_running, cancelled = run(scenario(False))
        self.assertEqual(modal[0], 'ConfirmScreen'); self.assertTrue(issued[0].startswith('/monitor '))
        self.assertEqual(len(issued), 1)                                                            # no /confirm after Cancel
        self.assertEqual(cancelled[:2], (None, None)); self.assertIn('Monitor cancelled', cancelled[2])

    def test_synthesize_on_a_stale_boot_dir_names_the_inputs_and_rebuilds_once(self):
        """SOF chip / F8 with a configured boot ROM directory built before its declared inputs changed: the chip
        turns bad and names the stale inputs, its action reads "Rebuild boot dir and synthesize", the dialog
        names them again with a primary rebuild action and a secondary Close; Close does nothing; confirming
        rebuilds exactly one stamped sibling with the boot builder (patched), moves the boot_dir setting to it
        in the private settings file and synthesizes (patched) from the new directory; the old directory is
        kept. A fresh directory synthesizes as before without a dialog. The repository's own settings file is
        never written."""
        from unittest.mock import patch
        q = app_module.quartus
        real_settings = app_module.setup.CHECKOUT / 'workdir/launchers/n2l_tui.json'
        before = (real_settings.exists(), real_settings.stat().st_mtime_ns if real_settings.exists() else None)
        header = app_module.setup.CHECKOUT / 'src/nand2linux/sw/include/n2l/memory_map.h'
        current = q.sha256(header)
        boots = self.root / 'boot'; boots.mkdir()
        def boot_dir(name, digest):
            d = boots / name; d.mkdir(); (d / 'boot_loader.bin').write_bytes(b'rom')
            (d / 'manifest.json').write_text(json.dumps({'protocol': 'N2L1', 'outputs': {},
                                                          'inputs': {'src/nand2linux/sw/include/n2l/memory_map.h': digest}}))
            return d
        stale_dir, fresh_dir = boot_dir('boot166-01', '0' * 64), boot_dir('boot170-01', current)
        synth_calls, built = [], []
        def fake_build(out, *, step, checkout=None, log=None):
            built.append(Path(out)); boot_dir(Path(out).name, current); step.note('fake build'); return Path(out)
        def fake_synth(step, *, boot_dir='', quartus_bin=None, **kw):
            synth_calls.append(boot_dir)
            return {'sof': str(self.root / 'n2l_de10_lite.sof'), 'seconds': 1.5, 'warnings': 3}
        async def settle(app, pilot):
            await until(pilot, lambda: app.step is None, 'the background step to finish', lambda: app.step)
        async def scenario():
            controller = Controller(port='COM9', output=str(self.root / 'out'))
            workbench = Workbench(self.root)
            settings_root = self.root / 'settings-stale'; (settings_root / 'workdir').mkdir(parents=True)
            no_sof = {'path': None, 'stale': None, 'detail': 'no n2l_de10_lite.sof found below workdir/ — Synthesize'}
            with patch.object(app_module.setup, 'ROOT', settings_root), patch.object(q, 'build_boot_dir', side_effect=fake_build), \
                 patch.object(q, 'synthesize', side_effect=fake_synth), patch.object(q, 'sof_status', return_value=no_sof):
                app = app_module.build_app(controller, workbench)
                async with app.run_test(size=(130, 44)) as pilot:
                    shown = lambda: screen_name(app)
                    await until(pilot, lambda: app._mounted_ok, 'the app to mount')
                    def configure(directory):
                        app.settings_done(dict(app_module.setup.DEFAULTS, transport='Direct serial (/dev/tty...)', port='COM9',
                                               host_directory=str(self.root), boot_dir=str(directory), board='de10_lite'), False)
                        app._settings_cache = (0.0, {}); app._sof_checked = 0.0          # drop the 2 s / 5 s caches
                    boot_name = lambda: (app._boot or {}).get('name')
                    configure(stale_dir)
                    await until(pilot, lambda: boot_name() == stale_dir.name, 'a tick to scan the stale boot dir', boot_name)
                    strip = {b.id: str(b.label) for b in app.query('#strip Button')}['chip-sof']
                    await pilot.press('f8'); await until(pilot, lambda: shown() == 'StageScreen', 'F8 to open the SOF dialog', shown)
                    dialog = (type(app.screen).__name__, str(app.screen.query_one('#stage-detail').renderable),
                              str(app.screen.query_one('#stage-action').label))
                    await tap(pilot, app, '#stage-action'); await until(pilot, lambda: shown() == 'ConfirmScreen', 'the rebuild confirmation', shown)
                    statics = app.screen.query('#confirm Static')
                    confirm = (type(app.screen).__name__, str(statics[0].renderable), str(statics[1].renderable),
                               str(app.screen.query_one('#confirm-yes').label), str(app.screen.query_one('#confirm-no').label))
                    await tap(pilot, app, '#confirm-no'); await until(pilot, lambda: app.screen is app.base, 'Close to dismiss the dialog', shown)
                    await pilot.pause(0.3)                                           # an absence: nothing built or synthesized
                    closed = (type(app.screen).__name__, app.step, synth_calls[:], built[:])
                    await pilot.press('f8'); await until(pilot, lambda: shown() == 'StageScreen', 'F8 to reopen the SOF dialog', shown)
                    await tap(pilot, app, '#stage-action'); await until(pilot, lambda: shown() == 'ConfirmScreen', 'the rebuild confirmation', shown)
                    await tap(pilot, app, '#confirm-yes'); await until(pilot, lambda: built, 'the confirmed rebuild to start', lambda: (shown(), app.step))
                    await settle(app, pilot)
                    # A tick that reads the settings file while the step rewrites it caches {} for 2 s; the 5 s rescan repairs it.
                    await until(pilot, lambda: boot_name() == built[0].name, 'the finished step to rescan the new boot dir',
                                lambda: app._boot)
                    saved = json.loads((settings_root / 'workdir/launchers/n2l_tui.json').read_text())
                    recorded, after_boot, after_screen = app.history.last('sof'), dict(app._boot or {}), type(app.screen).__name__
                    configure(fresh_dir)
                    await until(pilot, lambda: boot_name() == fresh_dir.name, 'a tick to scan the fresh boot dir', boot_name)
                    fresh_label = {c['key']: c['action_label'] for c in app.chips}['sof']
                    app.pipeline_action('synth'); await pilot.pause(0.3)             # an absence: no dialog opens
                    fresh_screen = type(app.screen).__name__
                    await settle(app, pilot)
                    return strip, dialog, confirm, closed, saved, recorded, after_boot, after_screen, fresh_label, fresh_screen
        strip, dialog, confirm, closed, saved, recorded, after_boot, after_screen, fresh_label, fresh_screen = run(scenario())
        self.assertEqual(strip, '✘ SOF')
        self.assertEqual((dialog[0], dialog[2]), ('StageScreen', 'Rebuild boot dir and synthesize'))
        self.assertIn(f'boot inputs stale: memory_map.h ({"0" * 12} → {current[:12]}) — boot166-01 was built before they changed', dialog[1])
        self.assertEqual((confirm[0], confirm[3], confirm[4]), ('ConfirmScreen', 'Rebuild boot dir and synthesize', 'Close'))
        self.assertIn('stale', confirm[1]); self.assertIn('memory_map.h', confirm[2]); self.assertIn('keeps boot166-01 untouched', confirm[2])
        self.assertEqual(closed, ('Screen', None, [], []))                                   # Close: nothing built, nothing synthesized
        self.assertEqual(len(built), 1)
        new = built[0]
        self.assertEqual(new.parent, boots); self.assertTrue(new.name.startswith('boot20') and new.name.endswith('-01'))
        self.assertTrue((new / 'boot_loader.bin').is_file() and (stale_dir / 'manifest.json').is_file())
        self.assertEqual(synth_calls, [str(new), str(fresh_dir)])                              # synthesized from the new dir, then the fresh one
        self.assertEqual(saved['boot_dir'], str(new))                                            # the setting moved through the settings writer
        self.assertTrue(recorded and recorded['ok']); self.assertIn('n2l_de10_lite.sof built in 1.5 s', recorded['detail'])
        self.assertEqual((after_boot.get('name'), after_boot.get('stale'), after_screen), (new.name, [], 'Screen'))
        self.assertEqual((fresh_label, fresh_screen), ('Synthesize', 'Screen'))              # fresh: no dialog, plain Synthesize
        after = (real_settings.exists(), real_settings.stat().st_mtime_ns if real_settings.exists() else None)
        self.assertEqual(after, before)

    def test_return_to_shell_needs_confirmation_and_paste_is_bounded(self):
        async def scenario():
            controller, workbench, app = self.compose()
            controls = self._live_controls(controller)
            async with app.run_test(size=(120, 44)) as pilot:
                await pilot.pause()
                controller.model.status.connection = 'connected'
                controller.model.status.mode = 'live'
                await until(pilot, lambda: not app.q('#vga-return').disabled, 'a tick to show the live session')
                Paste = __import__('textual.events', fromlist=['Paste']).Paste
                app.query_one('#mirror').post_message(Paste('ls\n'))
                await pilot.pause(0.2)                                         # an absence: the paste goes nowhere
                outside = list(controls.sent)                                  # not in keyboard mode: a paste goes nowhere
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                await pilot.press('k'); await until(pilot, lambda: app.keyboard, 'K to enter keyboard mode', lambda: app.last_error)
                app.query_one('#mirror').post_message(Paste('ls\n'))
                await until(pilot, lambda: controls.sent, 'the paste to reach Linux')
                pasted = list(controls.sent)
                app.query_one('#mirror').post_message(Paste('x' * (app_module.PASTE_LIMIT + 1)))
                await until(pilot, lambda: 'exceeds' in app.last_error, 'the oversized paste to be refused', lambda: app.last_error)
                after_big = list(controls.sent), app.last_error
                await pilot.press('ctrl+right_square_bracket'); await until(pilot, lambda: not app.keyboard, 'Ctrl-] to leave keyboard mode')
                enabled = not app.query_one('#action-return').disabled and not app.query_one('#vga-return').disabled
                app.query_one('#action-return').press(); await pilot.pause()
                modal = type(app.screen).__name__
                await tap(pilot, app, '#confirm-no'); await pilot.pause()
                cancelled = controls.exit.is_set()
                app.query_one('#action-return').press(); await pilot.pause()
                await tap(pilot, app, '#confirm-yes'); await pilot.pause()
                return outside, pasted, after_big, enabled, modal, cancelled, controls.exit.is_set()
        outside, pasted, after_big, enabled, modal, cancelled, confirmed = run(scenario())
        self.assertEqual(outside, [])
        self.assertEqual(pasted, [b'ls\n'])
        self.assertEqual(after_big[0], [b'ls\n'])
        self.assertIn('exceeds the 2048-byte bound', after_big[1])
        self.assertTrue(enabled)
        self.assertEqual(modal, 'ConfirmScreen')
        self.assertFalse(cancelled)
        self.assertTrue(confirmed)

    def test_terminal_tab_gives_the_log_the_rows_and_the_vga_pane_scrolls_on_a_small_terminal(self):
        async def scenario(size):
            controller, workbench, app = self.compose()
            async with app.run_test(size=size) as pilot:
                await pilot.pause()
                log = app.query_one('#transcript').region
                pill = app.query_one('#vga-pill').region
                await pilot.press('3'); await tab_shown(pilot, app, 'vga')
                scroller = app.query_one('#vga-scroll')
                return log, pill, scroller.max_scroll_y > 0, str(app.query_one('#mirror').renderable).count('\n')
        log, pill, scrollable, vga_rows = run(scenario((90, 24)))
        self.assertGreaterEqual(log.height, 1)   # a 24-row terminal still shows the log below the pill
        self.assertEqual(log.width, 88)          # full width: nothing sits beside it any more
        self.assertTrue(scrollable)              # the 30-row grid never gets cut silently; the VGA pane scrolls
        self.assertEqual(vga_rows, 29)           # all 30 rows are still rendered (the title sits on the border)
        log, pill, scrollable, vga_rows = run(scenario((120, 40)))
        self.assertGreaterEqual(log.height, 16)  # the rows the 32-row mirror row used to take now belong to the log
        self.assertEqual(pill.height, 0)         # old pill is compatibility-only; VGA has its own one-line controls

    def test_command_input_routes_slash_and_colon_and_reports_errors(self):
        async def scenario():
            controller, workbench, app = self.compose()
            sent = []
            workbench.attach_remote(Controls(), f, cw)
            workbench.remote_command = lambda text: sent.append(text)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                box = app.query_one('#command')
                box.focus(); await pilot.pause()
                box.value = ':list /host'; await pilot.press('enter'); await pilot.pause()
                box.value = '/nonsense'; await pilot.press('enter'); await pilot.pause()
                return sent, app.last_error, list(controller.model.log)
        sent, error, log = run(scenario())
        self.assertEqual(sent, ['list /host'])
        self.assertIn('unknown command', error)
        self.assertTrue(any(line.startswith('ERROR unknown command') for line in log))

    def test_doctor_button_key_and_command_write_a_bundle_and_launch_the_crewmate_without_a_device(self):
        """Doctor (button, Ctrl-D, /doctor) is enabled in every state — here disconnected and then faulted — writes
        bundle.json + SUMMARY.md below the app checkout's workdir/console/doctor/<stamp>/, and hands the composed
        herdr plan to `launch` (mocked: no subprocess). The transcript names the bundle, tab, pane and agent; a
        failed launch is one ERROR line naming the manual command, and the bundle stays on disk."""
        from unittest.mock import patch
        launched, owners = [], self.root / 'owners'
        owners.mkdir()
        def fake_launch(plan, run=None):
            launched.append(plan)
            if len(launched) == 3:
                raise ValueError('herdr agent start exited 1: pane not at a shell prompt')
            return {'tab_id': 'w4:t9', 'pane_id': 'w4:p9', 'agent': plan[2][3], 'label': plan[2][3]}
        async def scenario():
            controller, workbench, app = self.compose()
            facts = {'root': str(self.root), 'head': 'fakehead', 'branch': 'fake-branch', 'worktree': str(self.root), 'dirty': False}
            spawned = []
            def no_spawn(*argv, **kw):                     # the guard: nothing in this test may start a process
                spawned.append(argv); raise AssertionError('no real subprocess')
            with patch.object(app_module, 'SCRIPT_ROOT', self.root), patch.object(app_module.doctor, 'launch', fake_launch), \
                 patch.object(app_module.doctor, 'workspace_id', lambda run=None: 'w4'), \
                 patch.object(app_module.doctor, 'repo_facts', lambda root, run=None: dict(facts)), \
                 patch.object(app_module.doctor.core, 'ownership_directory', lambda: owners), \
                 patch.object(app_module.doctor.subprocess, 'run', no_spawn):
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    disabled = app.query_one('#action-doctor').disabled
                    reports = lambda: [l for l in controller.model.log if l.startswith(('Doctor: tab', 'ERROR Doctor'))]
                    handled = lambda n: until(pilot, lambda: len(launched) == n and len(reports()) == n,
                                              f'Doctor launch {n} to be reported', lambda: (len(launched), reports()))
                    app.query_one('#action-doctor').press(); await handled(1)
                    controller.model.status.health, controller.model.status.fault = 'faulted', 'live lease uncertain: writes stopped'
                    line = lambda: str(app.query_one('#status-line').renderable)
                    await until(pilot, lambda: line().startswith('✗'), 'a tick to paint the fault', line)
                    disabled_faulted = app.query_one('#action-doctor').disabled
                    await pilot.press('ctrl+d'); await handled(2)
                    app.submit_command('/doctor'); await handled(3)
                    return disabled, disabled_faulted, list(controller.model.log), spawned
        disabled, disabled_faulted, log, spawned = run(scenario())
        self.assertEqual(spawned, [])                    # the subprocess guard held: no git, no herdr
        self.assertEqual((disabled, disabled_faulted), (False, False))
        self.assertEqual(len(launched), 3)
        bundles = sorted((self.root / 'workdir/console/doctor').glob('*/bundle.json'))
        self.assertEqual(len(bundles), 3)
        for plan, bundle in zip(launched, bundles):
            create, panes, start, prompt = plan
            self.assertEqual(create, ['herdr', 'tab', 'create', '--workspace', 'w4', '--cwd', str(self.root), '--label', 'doctor-' + bundle.parent.name])
            self.assertEqual(start[:7] + start[-4:], ['herdr', 'agent', 'start', 'doctor-' + bundle.parent.name, '--kind', 'codex', '--pane',
                                                      '--timeout', '30000', '--', '--yolo'])
            self.assertIn(str(bundle), prompt[4])
            self.assertIn(str(self.root / app_module.doctor.SKILL_PATH), prompt[4])
            self.assertIn(app_module.doctor.AUTHORITY_RULE, prompt[4])
            self.assertTrue((bundle.parent / 'SUMMARY.md').is_file())
        data = json.loads(bundles[-1].read_text())
        self.assertEqual((data['status']['health'], data['status']['fault']), ('faulted', 'live lease uncertain: writes stopped'))
        self.assertEqual([c['key'] for c in data['chips']], list(app_module.pipeline.ORDER))
        self.assertEqual(data['records']['guest_guard']['exists'], False)
        self.assertEqual((data['repo']['head'], data['repo']['branch']), ('fakehead', 'fake-branch'))
        bundle_lines = [l for l in log if l.startswith('Doctor: bundle ')]
        launch_lines = [l for l in log if l.startswith('Doctor: tab w4:t9 pane w4:p9 agent doctor-')]
        errors = [l for l in log if l.startswith('ERROR Doctor: crewmate not launched')]
        self.assertEqual((len(bundle_lines), len(launch_lines), len(errors)), (3, 2, 1))
        self.assertIn('pane not at a shell prompt); run manually: herdr tab create --workspace w4', errors[0])
        self.assertTrue(all(str(b) in ''.join(bundle_lines) for b in bundles))

    def test_script_doctor_asks_before_board_actions_and_runs_them_only_after_yes(self):
        """Run Script Doctor (Doctor group) and `/doctor script` walk the stages in order inside the TUI. The FPGA
        detection is a probe and runs at once; Synthesize and Program wait for the Yes / Skip / Stop dialog.
        First run: Skip the re-synth, Stop at Program — neither Quartus fake is called and the later stages stay
        pending. Second run: Yes to both — each runs once through its existing action (Program's own confirmation
        is the Yes), then the automatic Connect fails on the fake port and the run stops there. Each run writes
        script.json + SUMMARY.md. Nothing spawns a process or opens a port."""
        from unittest.mock import patch
        from src.nand2linux.tools import n2l_console_doctor_cli as cli
        owners = self.root / 'workdir/n2l-console-owners'
        owners.mkdir(parents=True)
        sof = {'path': str(self.root / 'n2l_de10_lite.sof'), 'name': 'n2l_de10_lite.sof', 'mtime': 1.0, 'sha256': 'ab' * 32,
               'stale': True, 'detail': 'STALE: 1 of 3 recorded sources changed'}
        calls = []
        def synthesize(step, boot_dir='', quartus_bin='', **board):
            calls.append('synth'); sof.update(stale=False, detail='fresh', mtime=2.0)
            return {'sof': sof['path'], 'seconds': 1, 'warnings': 0}
        def program(step, sof=None, cable=None, quartus_bin=None, distro=None, **board):
            calls.append(('program', cable)); return {'seconds': 1, 'sof_sha256': 'ab' * 32}
        def no_port(port):
            raise OSError('no device in tests')
        def no_spawn(*argv, **kw):
            raise AssertionError('no real subprocess')
        facts = {'root': str(self.root), 'head': 'fakehead', 'branch': 'fake-branch', 'worktree': str(self.root), 'dirty': False}
        q = app_module.quartus
        async def scenario():
            controller, workbench, app = self.compose()
            controller.opener = no_port
            with patch.object(app_module, 'SCRIPT_ROOT', self.root), \
                 patch.object(app_module.doctor, 'repo_facts', lambda root, run=None: dict(facts)), \
                 patch.object(cli.core, 'ownership_directory', lambda: owners), \
                 patch.object(cli.Env, '_discover', staticmethod(lambda: [])), \
                 patch.object(cli.Env, '_windows', lambda self, *a, **k: {}), \
                 patch.object(q, 'sof_status', lambda *a, **k: dict(sof)), \
                 patch.object(q, 'boot_dir_status', lambda *a, **k: {'path': '', 'stale': False, 'detail': ''}), \
                 patch.object(q, 'detect_fpga', lambda *a, **k: {'cable': 'USB-Blaster [1-1]', 'device': '10M50DA', 'idcode': '0x031050DD'}), \
                 patch.object(q, 'synthesize', synthesize), patch.object(q, 'program', program), \
                 patch('subprocess.run', no_spawn):
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    def question():
                        s = app.screen
                        return s.question['action'] if type(s).__name__ == 'DoctorQuestionScreen' and s.is_mounted else None
                    async def answer(action, button):
                        await until(pilot, lambda: question() == action, f'the {action} question', lambda: screen_name(app))
                        await tap(pilot, app, '#doctor-' + button)
                    async def written():
                        reported = lambda: app._script['paths'] and any(app._script['paths']['script'] in line
                                                                        for line in script_doctor_lines(controller))
                        await until(pilot, reported, 'the script bundle and its transcript line',
                                    lambda: script_doctor_lines(controller))
                        return dict(app._script['paths'])
                    app.open_group('doctor')
                    await until(pilot, lambda: app.screen.query('#menu-extra-1'), 'the Doctor group menu', lambda: screen_name(app))
                    await tap(pilot, app, '#menu-extra-1')
                    await answer('synth', 'skip')
                    await answer('program', 'stop')
                    first = await written()
                    first_calls = list(calls)
                    while app.screen is not app.base:
                        app.pop_screen(); await pilot.pause()
                    app.submit_command('/doctor script')
                    await answer('synth', 'yes')
                    await answer('program', 'yes')
                    second = await written()
                    return first, first_calls, second, list(calls), list(controller.model.log)
        first, first_calls, second, all_calls, log = run(scenario())
        self.assertEqual(first_calls, [])                               # Skip and Stop ran nothing on the board
        data = json.loads(Path(first['script']).read_text())
        self.assertEqual([(s['key'], s['result']) for s in data['stages']],
                         [('ownership', 'pass'), ('fpga', 'pass'), ('sof', 'skipped'), ('programmed', 'skipped'),
                          ('uart', 'pending'), ('linux', 'pending'), ('shell', 'pending'), ('vga', 'pending')])
        self.assertEqual(data['outcome'], {'result': 'stopped', 'stage': 'programmed'})
        self.assertEqual([e['action'] for e in data['stages'][1]['steps']], ['detect'])   # a probe: no question
        self.assertEqual([(e['action'], e['answer']) for e in data['stages'][2]['steps']], [('synth', 'skip')])
        self.assertTrue((Path(first['dir']) / 'SUMMARY.md').is_file())
        self.assertEqual(all_calls, ['synth', ('program', 'USB-Blaster [1-1]')])   # each exactly once, after its Yes
        data = json.loads(Path(second['script']).read_text())
        results = {s['key']: s['result'] for s in data['stages']}
        self.assertEqual([results[k] for k in ('sof', 'programmed', 'uart', 'linux')], ['fixed', 'fixed', 'failed', 'pending'])
        self.assertEqual([e['action'] for e in data['stages'][4]['steps']], ['connect-raw'])
        self.assertNotEqual(first['dir'], second['dir'])
        self.assertIn('Script Doctor: – 3. SOF fresh — skipped', '\n'.join(log))
        self.assertTrue(any(l.startswith('Script Doctor: stopped: failed at UART connected') for l in log))


if __name__ == '__main__':
    unittest.main()
