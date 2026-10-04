"""Offline TUI/session/stdio adapter checks. No native process or serial port."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c
from src.nand2linux.tools import n2l_console_tui as ui
from src.nand2linux.tools.tests.native_fakes import with_fake_comm
from src.nand2linux.tools.tests.test_n2l_console import session, Clock, Shell, PROMPT, GRID, WORD_FILE, PrivateGuestOwnership


class SessionLifecycleTests(PrivateGuestOwnership):
    def test_readtext_cli_and_validation_before_open(self):
        (c.ROOT / 'workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir') as directory:
            sh = Shell(Clock(), prompt=b'# ')
            sh.execute = lambda cmd: (b'', b'0') if cmd == ':' else (c.TEXT_BEGIN + WORD_FILE + c.TEXT_END, b'0')
            original = c.Session
            def factory(transport, **kw):
                return original(transport, clock=sh.clock, sleep=sh.clock.sleep, **kw)
            output = io.StringIO()
            args = ['--port', 'COM7', '--output', directory + '/read', '--json', '--listen', '0', '--mode', 'linux']
            with patch.object(c, 'Session', side_effect=factory), contextlib.redirect_stdout(output):
                self.assertEqual(c.main(args + ['readtext', '/tmp/n2l87/vga_text_read'], opener=lambda _: sh), 0)
            self.assertEqual(json.loads(output.getvalue())['grid_hex'], GRID.hex())
            self.assertEqual(sh.closed, 1)
            for operation in (['exec', 'bad\x03line'], ['retrieve', '/tmp/../etc/passwd'], ['listen', 'nan']):
                with patch.object(c, 'open_port') as opener, contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as result:
                        c.main(args + operation, opener=opener)
                    self.assertEqual(result.exception.code, 2)
                    opener.assert_not_called()

    def test_parse_error_latches_fault_and_raw_input_invalidates_mode(self):
        s, sh = session(); s.sync_linux()
        sh.execute = lambda cmd: (b'\x1b[2J', b'0')
        with self.assertRaises(c.ConsoleError): s.exec('pwd')
        self.assertEqual(s.status.health, 'faulted')
        count = len(sh.writes)
        with self.assertRaises(c.ConsoleError): s.input(b'x')
        self.assertEqual(len(sh.writes), count)
        s, sh = session(); s.sync_linux(); s.input(b'x')
        self.assertEqual(s.status.mode, 'unknown')
        with self.assertRaises(c.WrongMode): s.exec('pwd')

    def test_cancel_between_bytes_and_busy_status(self):
        s, sh = session(); s.sync_linux()
        original = sh.write
        def write(data):
            self.assertEqual(s.status.health, 'busy')
            result = original(data)
            s.cancel()
            return result
        sh.write = write
        count = len(sh.writes)
        with self.assertRaisesRegex(c.ConsoleError, 'cancelled'): s.exec('pwd')
        self.assertEqual(len(sh.writes), count + 1)
        self.assertEqual(s.status.health, 'faulted')
        with self.assertRaises(c.ConsoleError): s.sync_linux()
        s.disconnect(); s.disconnect()
        self.assertEqual(sh.closed, 1)

    def test_concurrent_close_waits_for_owner_and_refuses_second_writer(self):
        s, sh = session(); s.sync_linux()
        entered, release = threading.Event(), threading.Event()
        original = sh.write
        def write(data):
            entered.set()
            if not release.wait(60): raise AssertionError('test barrier timeout')
            return original(data)
        sh.write = write
        errors = []
        def run():
            try: s.exec('pwd')
            except c.ConsoleError as exc: errors.append(str(exc))
        worker = threading.Thread(target=run); worker.start()
        self.assertTrue(entered.wait(30))
        with self.assertRaises(c.Busy): s.input(b'x')
        count = len(sh.writes)
        closer = threading.Thread(target=s.disconnect); closer.start()
        self.assertTrue(s._cancel.wait(30)); self.assertEqual(sh.closed, 0)
        release.set(); worker.join(30); closer.join(30)
        self.assertFalse(worker.is_alive() or closer.is_alive())
        self.assertEqual(len(sh.writes), count + 1)
        self.assertEqual(sh.closed, 1); self.assertTrue(errors)

    def test_empty_late_read_fault_and_validation_without_io(self):
        s, sh = session()
        for budget in (0, -1, 61, float('nan')):
            with self.assertRaises(ValueError): s.sync_linux(budget)
        for line in ('', 'x\ny', 'x\x03y', 'é', 'x' * 2049):
            with self.assertRaises(ValueError): s.exec(line)
        self.assertEqual(sh.writes, [])
        sh.read_hook = lambda _: setattr(sh.clock, 'now', sh.clock.now + c.PASSIVE_POLL_SECONDS + 0.001)
        with self.assertRaises(c.ConsoleError): s.listen(0.1)
        self.assertEqual(s.status.health, 'faulted')

    def test_live_text_frame_and_corruption_never_replaces_valid_grid(self):
        s, sh = session(); s.sync_linux()
        sh.execute = lambda cmd: (c.TEXT_BEGIN + WORD_FILE + c.TEXT_END, b'0')
        result = s.readtext('/tmp/n2l87/vga_text_read')
        self.assertEqual(bytes.fromhex(result['grid_hex']), GRID)
        self.assertIn('sequential reads', result['provenance'])
        self.assertEqual(result['sha256'], hashlib.sha256(GRID).hexdigest())
        model = ui.Model(); model.apply_text(result)
        saved = list(model.rows)
        sh.execute = lambda cmd: (c.TEXT_BEGIN + WORD_FILE[:-11] + c.TEXT_END, b'0')
        with self.assertRaises(c.ConsoleError): s.readtext('/tmp/n2l87/vga_text_read')
        self.assertEqual(model.rows, saved)
        for path in ('/tmp/../vga_text_read', '/tmp/x/vga_text_read;reboot', '/usr/bin/vga-dump'):
            with self.assertRaises(ValueError): s.readtext(path)


class CloseFailureTests(PrivateGuestOwnership):
    def test_session_close_failure_is_sticky_and_never_retries_transport(self):
        s, sh = session()
        with patch.object(sh, 'close', side_effect=OSError('release not confirmed')) as close:
            for _ in range(2):
                with self.assertRaisesRegex(c.ConsoleError, 'serial ownership unresolved'):
                    s.disconnect()
            close.assert_called_once_with()
        self.assertIs(s.t, sh)
        self.assertEqual((s.status.connection, s.status.health), ('close-unknown', 'faulted'))
        with self.assertRaises(c.ConsoleError):
            s.sync_linux()
        self.assertEqual(sh.writes, [])
        log = [json.loads(line) for line in s.ev.getvalue().splitlines()]
        self.assertEqual([e['outcome'] for e in log if e['kind'] == 'close'], ['close-unknown'])

    def test_controller_retains_failed_direct_owner_and_refuses_reconnect(self):
        (c.ROOT / 'workdir').mkdir(exist_ok=True)
        sh = Shell(Clock())
        def factory(transport, **kw):
            return c.Session(transport, clock=sh.clock, sleep=sh.clock.sleep, **kw)
        with tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir') as directory, \
                patch.object(c, 'open_port', return_value=sh) as opener, \
                patch.object(sh, 'close', side_effect=OSError('handle may still be open')) as close:
            ctl = ui.Controller(port='COM7', output=directory, opener=opener, session_factory=factory)
            ctl.command('/connect')
            ctl.thread.join(timeout=1)
            self.assertFalse(ctl.thread.is_alive())
            ctl.poll()
            original_session = ctl.session
            for _ in range(2):
                with self.assertRaisesRegex(c.ConsoleError, 'serial ownership unresolved'):
                    ctl.disconnect()
                ctl.poll()
                with self.assertRaisesRegex(c.ConsoleError, 'reconnect refused'):
                    ctl.command('/connect')
            self.assertIs(ctl.session, original_session)
            self.assertIs(ctl.session.t, sh)
            self.assertTrue(ctl.closing)
            self.assertFalse(ctl.busy)
            self.assertEqual(ctl.model.status.connection, 'close-unknown')
            self.assertIn('handle may still be open', ctl.model.status.fault)
            self.assertTrue(original_session.rx.closed)
            self.assertEqual(sh.writes, [])
            opener.assert_called_once_with('COM7')
            close.assert_called_once_with()


class TuiTests(PrivateGuestOwnership):
    def setUp(self):
        super().setUp()
        (c.ROOT / 'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir')
        self.addCleanup(self.temp.cleanup)
        self.shells = []
        def opener(port):
            sh = Shell(Clock())
            original = sh.execute
            sh.execute = lambda cmd: ((c.TEXT_BEGIN + WORD_FILE + c.TEXT_END, b'0')
                                      if 'vga_text_read' in cmd else original(cmd))
            self.shells.append(sh)
            return sh
        def factory(sh, **kw):
            return c.Session(sh, clock=sh.clock, sleep=sh.clock.sleep, **kw)
        self.ctl = ui.Controller(port='COM7', output=self.temp.name, prompt=PROMPT.decode(),
                                 helper='/tmp/n2l87/vga_text_read', opener=opener, session_factory=factory)
        self.addCleanup(self.ctl.disconnect)

    def finish(self):
        if self.ctl.thread:
            self.ctl.thread.join(2)
            self.assertFalse(self.ctl.thread.is_alive())
        self.ctl.poll()

    def test_finished_worker_status_is_mirrored_when_collected(self):
        """A fault the worker sets after the tick's status snapshot but before the tick
        collects it is mirrored together with the finished result, not one tick later."""
        self.ctl.command('/connect'); self.finish()
        session = self.ctl.session
        self.assertEqual(self.ctl.model.status.health, 'ok')
        class EndsBetweenSnapshotAndCollection:
            def is_alive(self):
                session.status.health = 'faulted'   # the worker's last act, after the snapshot
                return False
            def join(self, timeout=None):
                pass
        self.ctl.messages.put(('exec', None, 'injected worker failure', b''))
        self.ctl.thread = EndsBetweenSnapshotAndCollection()
        self.ctl.poll()
        self.assertEqual(self.ctl.results['exec']['error'], 'injected worker failure')
        self.assertIsNone(self.ctl.thread)
        self.assertEqual(self.ctl.model.status.health, 'faulted')

    def test_bridge_probe_and_bridge_mode_plumbing(self):
        """/bridge-probe records presence; /bridge runs the Session's bridge mode with the live controls and
        its grid/text/ready/exited publications drive the model like the relay's."""
        from types import SimpleNamespace
        self.ctl.command('/connect'); self.finish()
        self.ctl.command('/sync'); self.finish()
        self.assertIsNone(self.ctl.bridge_present)
        with patch.object(c.Session, 'bridge_probe', return_value=None):
            self.ctl.command('/bridge-probe'); self.finish()
        self.assertIs(self.ctl.bridge_present, False)
        with patch.object(c.Session, 'bridge_probe', return_value=SimpleNamespace(data=0x0001, ok=True)):
            self.ctl.command('/bridge-probe'); self.finish()
        self.assertIs(self.ctl.bridge_present, True)
        seen = {}
        def fake_bridge(session, *, controls, publish):
            seen['controls'] = controls
            publish('ready', {'token': 'deadbeef', 'version': 1, 'mode': 0})
            publish('grid', b'# bridge frame'.ljust(2400, b' '))
            publish('text', 'shell said \xa5')
            controls.active = True
            controls.put(b'ls\r')
            seen['keys'] = controls.take(64)
            controls.active = False
            publish('exited', 'bridge released; 1 frames, 9 scancodes')
            return {'frames': 1, 'scancodes': 9, 'packets': 40}
        with patch.object(c.Session, 'bridge', fake_bridge):
            self.ctl.command('/bridge'); self.finish()
        self.assertIsNotNone(self.ctl.live_controls)
        self.assertIs(seen['controls'], self.ctl.live_controls)
        self.assertEqual(seen['keys'], b'ls\r')
        self.assertEqual(self.ctl.model.rows[0][:14], '# bridge frame')
        self.assertEqual(self.ctl.model.sample_state, 'stale: bridge released')
        log = '\n'.join(self.ctl.model.log)
        self.assertIn('BRIDGE mirror live (token deadbeef)', log)
        self.assertIn('UART shell said', log)
        self.assertIn('bridge: complete', log)
        self.assertFalse(self.ctl.live_blocked)

    def test_dropped_frames_never_set_the_unresolved_guest_state(self):
        """Readout CRC/framing loss through the real Session and Controller
        drops frames without a fault, so /bridge never latches live_blocked ('guest state unresolved')."""
        from .test_n2l_bridge_readout_loss import FAULTS, LossyLink, fast
        from src.nand2linux.tools import n2l_hostbridge_client as hb
        fast(self)
        for case in ('link loss', 'protocol violation'):
            with self.subTest(case=case):
                self.ctl.disconnect()
                self.ctl.live_blocked = False
                self.ctl.command('/connect'); self.finish()
                self.ctl.command('/sync'); self.finish()
                sh = self.shells[-1]
                if case == 'link loss':
                    link = LossyLink({1: FAULTS['session-2 drop run'], 2: FAULTS['lost DONE'],
                                      3: FAULTS['payload bit flip'], 4: FAULTS['header CRC flip']})
                else:
                    # Control: a CRC-valid wrong identity is not link loss and still quarantines.
                    link = LossyLink({1: lambda w: w[:8] + bytes([w[8] ^ 1]) + w[9:14] +
                                      hb.crc16(w[:8] + bytes([w[8] ^ 1]) + w[9:14]).to_bytes(2, 'big') + w[16:]})
                original = link._execute
                def execute(packet, link=link, original=original):
                    original(packet)
                    if packet[2] == hb.CMD['FRAME'] and len(link.images) >= 7:
                        self.ctl.live_controls.exit.set()
                link._execute = execute
                sh.write_bridge, sh.read_binary = link.write_bridge, link.read_binary
                self.ctl.command('/bridge'); self.finish()
                result = self.ctl.results['bridge']
                if case == 'link loss':
                    self.assertIsNone(result['error'])
                    self.assertEqual(result['result']['frames_dropped'], 4)
                    self.assertEqual(self.ctl.model.frames_dropped, 4)
                    self.assertFalse(self.ctl.live_blocked)
                    self.assertIsNone(self.ctl.model.status.fault)
                    self.assertNotEqual(self.ctl.model.status.health, 'quarantined')
                    self.assertNotIn('guest state unresolved', '\n'.join(self.ctl.model.log))
                    self.assertTrue(ui.bridge_actions(self.ctl)['disconnect'][0])
                    self.ctl.command('/sync'); self.finish()          # not refused as unresolved
                    self.assertIsNone(self.ctl.results['sync']['error'])
                else:
                    self.assertIn('identity', result['error'])
                    self.assertTrue(self.ctl.live_blocked)
                    self.assertIn('guest state unresolved', '\n'.join(self.ctl.model.log))

    def test_dropped_readout_keeps_last_grid_live_and_counts(self):
        self.ctl.command('/connect'); self.finish()
        self.ctl._publish_bridge('grid', b'good'.ljust(2400, b' '))
        self.ctl.poll()
        state, frames = self.ctl.model.sample_state, self.ctl.model.frame_updates
        for count in (1, 2, 3):
            self.ctl._publish_bridge('frame-dropped', count)
        self.ctl.poll()
        self.assertEqual(self.ctl.model.frames_dropped, 3)
        self.assertTrue(self.ctl.model.rows[0].startswith('good'))
        self.assertEqual((self.ctl.model.sample_state, self.ctl.model.frame_updates), (state, frames))
        self.assertNotIn('stale', self.ctl.model.sample_state)

    def test_bridge_latest_complete_slot_and_delivery_timing_preserve_stale_order(self):
        self.ctl.command('/connect'); self.finish()
        self.ctl.command('/sync'); self.finish()
        previous_frames = self.ctl.model.frame_updates
        with patch.object(self.ctl.session, 'event') as event:
            for frame in range(1, 101):
                self.ctl._publish_bridge('frame-timing', dict(frame=frame, frame_identity=frame+20,
                                         request_started_at=1.0, received_at=1.1))
                self.ctl._publish_bridge('grid', str(frame).encode().ljust(2400, b' '))
            self.assertEqual(self.ctl.progress.qsize(), 1, 'only one marker, no100-frame backlog')
            with self.assertRaises(ValueError):
                self.ctl._publish_bridge('grid', b'partial')
            self.ctl._publish_bridge('stale', 'later frame failed')
            self.ctl.poll()
            self.assertTrue(self.ctl.model.rows[0].startswith('100'))
            self.assertEqual(self.ctl.model.frame_updates, previous_frames + 1)
            self.assertEqual(self.ctl.model.frame_timing['frame'], 100)
            self.assertEqual(self.ctl.model.sample_state, 'stale: later frame failed')
            calls = [call for call in event.call_args_list if call.args[0] == 'bridge-frame-ui-delivery']
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].kwargs['frame_identity'], 120)
        # A slot from an older operation cannot replace the new owner's view.
        self.ctl._publish_bridge('grid', b'old'.ljust(2400, b' '))
        self.ctl.operation_id += 1
        self.ctl.poll()
        self.assertTrue(self.ctl.model.rows[0].startswith('100'))

    def test_connect_sync_shell_disconnect_reconnect_no_replay(self):
        self.assertEqual(self.shells, [])
        self.ctl.command('/connect'); self.finish()
        self.assertEqual(self.shells[0].writes, [])
        self.assertEqual(self.ctl.model.status.mode, 'unknown')
        self.ctl.command('/sync'); self.finish()
        self.ctl.command('pwd'); self.finish()
        self.assertIn(b'/\r\n', (self.ctl.session_output / 'rx.raw').read_bytes())
        self.assertEqual(self.ctl.model.rows, c.rows_grid(GRID))
        self.assertIn('/', self.ctl.model.output)
        self.ctl.command('/disconnect')
        self.assertEqual(self.shells[0].closed, 1)
        self.ctl.command('/connect'); self.finish()
        self.assertEqual(self.shells[1].writes, [])
        self.assertEqual(self.ctl.model.status.mode, 'unknown')

    def test_close_during_connect_no_hidden_owner(self):
        entered, release = threading.Event(), threading.Event()
        original = self.ctl.opener
        def opener(port):
            entered.set()
            if not release.wait(60): raise AssertionError('barrier timeout')
            return original(port)
        self.ctl.opener = opener
        self.ctl.submit('connect'); self.assertTrue(entered.wait(30))
        with self.assertRaises(c.Busy): self.ctl.submit('exec', 'pwd')
        self.ctl.cancel(); release.set(); self.ctl.disconnect()
        self.assertEqual(self.shells[0].closed, 1)
        self.assertEqual(self.shells[0].writes, [])
        self.assertFalse(self.ctl.busy)

    def test_output_survives_failed_automatic_sample(self):
        self.ctl.command('/connect'); self.finish()
        self.ctl.command('/sync'); self.finish()
        previous = self.ctl.model.rows[:]
        self.shells[0].execute = lambda cmd: ((b'broken', b'0') if 'vga_text_read' in cmd
                                             else (b'/tmp/n2a-proof\n', b'0'))
        self.ctl.command('pwd'); self.finish()
        self.assertIn('/tmp/n2a-proof', self.ctl.model.output)
        self.assertEqual(self.ctl.model.rows, previous)
        self.assertIn('stale', self.ctl.model.sample_state)
        self.assertTrue(any('VGA sample failed' in row for row in self.ctl.model.log))

    def test_sampling_serialized_output_published_and_busy_refused(self):
        self.ctl.command('/connect'); self.finish()
        self.ctl.command('/sync'); self.finish()
        entered, release = threading.Event(), threading.Event()
        original = self.ctl.session.readtext
        def sample(*args, **kw):
            entered.set()
            if not release.wait(60): raise AssertionError('barrier timeout')
            return original(*args, **kw)
        self.ctl.session.readtext = sample
        self.ctl.command('pwd')
        try:
            self.assertTrue(entered.wait(30))
            self.ctl.poll()
            self.assertIn('/', self.ctl.model.output)
            self.assertIn('sampling', self.ctl.model.sample_state)
            with self.assertRaises(c.Busy): self.ctl.command('pwd')
        finally:
            release.set()
        self.finish()
        self.assertEqual(self.ctl.model.output.count('$ pwd'), 1)

    def test_bounded_refresh_and_bad_frame_retains_previous_sample(self):
        self.ctl.command('/connect'); self.finish()
        self.ctl.command('/sync'); self.finish()
        sh = self.shells[0]
        sh.execute = lambda cmd: (c.TEXT_BEGIN + WORD_FILE + c.TEXT_END, b'0')
        self.ctl.command('/refresh 2'); self.finish()
        self.assertEqual(self.ctl.refresh_left, 1)
        self.assertEqual(self.ctl.model.rows, c.rows_grid(GRID))
        self.assertIn('live text-memory', self.ctl.model.text_provenance)
        sh.execute = lambda cmd: (b'bad frame', b'0')
        self.ctl.refresh_at = 0; self.ctl.poll(); self.finish()
        self.assertEqual(self.ctl.refresh_left, 0)
        self.assertEqual(self.ctl.model.rows, c.rows_grid(GRID))
        for count in ('0', '31', 'nan'):
            with self.assertRaises(ValueError): self.ctl.command('/refresh ' + count)

    def test_visible_escapes_and_plan_is_offline_and_interactive_delegates_to_textual(self):
        self.assertNotIn('\x1b', ui.visible('\x1b[2J'))
        with patch.dict('sys.modules', {'serial': None}), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ui.main(['--plan']), 0)
        self.assertIn('textual', json.loads(out.getvalue())['ui'])
        from src.nand2linux.tools import n2l_console_app
        with patch.object(n2l_console_app, 'main', return_value=0) as app_main:
            self.assertEqual(ui.main(['--interactive', '--port', 'COM9']), 0)   # n2l_tui compatibility: the Textual app
        self.assertEqual(app_main.call_args.args[0], ['--interactive', '--port', 'COM9'])

class MonitorTuiTests(PrivateGuestOwnership):
    """`/monitor` through the Controller: the plan is shown, `/confirm` runs the one loader transaction
    (load, G, report) in the owner worker on a fake wire with a canned report, every report line reaches the
    log as it lands, the result is kept for the app, and the session is left in mode monitor where Linux
    operations refuse without touching the wire."""
    def test_monitor_op_publishes_lines_records_result_and_leaves_monitor_mode(self):
        from src.nand2linux.tools import n2l_console_loader as loader
        from src.nand2linux.tools.tests import test_loader_monitor as mon
        from src.nand2linux.tools.tests.test_n2l_console_loader import Transport
        (c.ROOT / 'workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir') as directory:
            image, build_digest = mon.monitor_image()
            path = Path(directory) / 'profile.json'
            path.write_text(json.dumps(mon.monitor_profile_value(hashlib.sha256(image).hexdigest())))
            n = loader.n2l1
            profile = n.load_profile(path, approved_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            img = n.prepare_image([n.Segment('monitor', mon.FIRMWARE, image, hashlib.sha256(image).hexdigest())], profile=profile)
            prepared = loader.Prepared(img, '{}', profile)
            transports = []
            def opener(port):
                t = Transport(Clock()); t.peer = mon.MonitorPeer(t.clock, mon.canned_report(build_digest[:8]))
                t.peer.baud = mon.MONITOR_BAUD                                   # one rate: ROM, host and banner
                transports.append(t); return t
            def factory(t, **kw):
                return c.Session(t, clock=t.clock, sleep=lambda s: setattr(t.clock, 'now', t.clock.now + s), **kw)
            ctl = ui.Controller(port='COM7', output=directory + '/out', prompt=PROMPT.decode(), opener=opener, session_factory=factory)
            self.addCleanup(ctl.disconnect)
            def finish():
                ctl.thread.join(2); self.assertFalse(ctl.thread.is_alive()); ctl.poll()
            ctl.command('/connect'); finish()
            plan = loader.plan(prepared, 'monitor', 500000, PROMPT.decode())
            with patch.object(loader, 'read_plan', return_value=(prepared, plan)) as read_plan:
                ctl.command('/monitor P S B M 500000 LOADER_READY')
            read_plan.assert_called_once_with('monitor', ['P', 'S', 'B', 'M', '500000', 'LOADER_READY'], PROMPT.decode())
            self.assertIsNone(ctl.thread)                                        # nothing runs before /confirm
            self.assertIn('/confirm ' + plan['confirmation'], ctl.model.log)
            self.assertEqual(transports[0].peer.commands, [])
            ctl.command('/confirm ' + plan['confirmation']); finish()
            t, log = transports[0], ctl.model.log
            self.assertEqual([row[0] for row in t.peer.commands], list('PWRG'))   # one rate: no B before the one G
            self.assertEqual(bytes(t.peer.uart_in), b'!')                        # the uart check's echo byte, once
            self.assertIn(f'MONITOR MONITOR 1 {build_digest[:8]}', log)
            self.assertIn('MONITOR uart PASS key=1', log); self.assertIn('MONITOR SUMMARY pass=9 fail=0', log)
            self.assertTrue(any(line.startswith('MONITOR REPORT ') for line in log))
            self.assertTrue(any(line.startswith(f'monitor: complete — monitor 9/9 PASS {build_digest[:8]}') for line in log), log[-3:])
            self.assertEqual(ctl.model.status.mode, 'monitor')
            result = ctl.results['monitor']['result']
            self.assertEqual((result['mode'], result['report']['ok'], result['summary']), ('monitor', True, f'9/9 PASS {build_digest[:8]}'))
            self.assertIsNone(ctl.results['monitor']['error'])
            # Linux operations refuse in monitor mode without a byte on the wire
            tx = bytes(t.peer.tx) + bytes(t.peer.uart_in)
            ctl.command('/sync'); finish()
            self.assertTrue(any('boot ROM is gone' in line for line in ctl.model.log))
            self.assertEqual(bytes(t.peer.tx) + bytes(t.peer.uart_in), tx); self.assertEqual(t.shell.writes, [])

    def test_help_lists_the_monitor_command(self):
        ctl = ui.Controller()
        ctl.command('/help')
        self.assertTrue(any(line.startswith('/monitor PROFILE SHA BINDING MONITOR_BIN BAUD LOADER_READY') for line in ctl.model.log))


class BridgeTests(PrivateGuestOwnership):
    """F2-F5 permissions shared by every UI: quarantine opens read-only first, listening never
    clears it, an unresolved native owner blocks everything ."""
    def test_quarantine_toolbar_read_only_open_then_listen_and_close(self):
        from types import SimpleNamespace
        ctl=ui.Controller();calls=[]
        ctl.command=calls.append;ctl.model.status.health='quarantined'
        actions=ui.bridge_actions(ctl)
        self.assertFalse(actions['connect'][0]);self.assertTrue(actions['recover'][0])
        self.assertIn('read-only',actions['connect'][1])
        ui.bridge_action(ctl,'connect');self.assertEqual(calls,[])
        ui.bridge_action(ctl,'recover');self.assertEqual(calls,['/connect-passive'])
        ctl.session=SimpleNamespace(passive_only=True);ctl.model.status.connection='connected'
        ui.bridge_action(ctl,'recover');self.assertEqual(calls[-1],'/listen 0.5')
        self.assertTrue(ui.bridge_actions(ctl)['disconnect'][0])
        ctl.model.status.health='faulted'
        self.assertFalse(ui.bridge_actions(ctl)['recover'][0])
        self.assertTrue(ui.bridge_actions(ctl)['disconnect'][0])
        ctl.model.status.connection='close-unknown'
        self.assertFalse(any(ui.bridge_actions(ctl)[a][0] for a in ('connect','disconnect','recover')))
        self.assertTrue(ui.bridge_actions(ctl)['restart'][0])
        ui.bridge_action(ctl,'restart');self.assertIn('UI view restarted',ctl.model.log[-1])

    def test_closed_fault_status_still_uses_persistent_guest_guard(self):
        ctl=ui.Controller();ctl.model.status.connection='closed';ctl.model.status.health='faulted'
        with patch.object(ui.core,'guest_connect_check',side_effect=ui.core.ConsoleError('retained')):
            actions=ui.bridge_actions(ctl)
        self.assertFalse(actions['connect'][0]);self.assertTrue(actions['recover'][0])
        self.assertIn('read-only',actions['connect'][1])


class ConnectedLiveTests(PrivateGuestOwnership):
    """CLI `live`: the UI is proven before the relay is started, and a refused disconnect is never
    reported as a clean exit."""
    def session(self):
        from types import SimpleNamespace
        return SimpleNamespace(status=SimpleNamespace(port='COM9', health='ok', fault=None, as_dict=lambda: {'mode': 'linux'}),
                               writes=[])

    def test_missing_textual_or_ui_failure_never_touches_the_guest(self):
        import importlib.util
        from src.nand2linux.tools import n2l_console_app
        s = self.session()
        with patch.object(importlib.util, 'find_spec', return_value=None), patch.object(ui.Controller, 'submit') as submit:
            with self.assertRaises(c.ConsoleError) as err:
                ui.connected_live(s, b'elf', {'guest': '/tmp/x'})
        self.assertIn('Textual', str(err.exception)); submit.assert_not_called()
        with patch.object(importlib.util, 'find_spec', return_value=object()), \
             patch.object(n2l_console_app, 'build_app', side_effect=ValueError('Console app needs Textual')), \
             patch.object(ui.Controller, 'submit') as submit:
            with self.assertRaises(ValueError):
                ui.connected_live(s, b'elf', {'guest': '/tmp/x'})
        submit.assert_not_called()                      # the relay was never launched on the guest

    def test_relay_starts_only_after_the_app_exists_and_refusals_propagate(self):
        import importlib.util
        from types import SimpleNamespace
        from src.nand2linux.tools import n2l_console_app
        s = self.session(); order = []
        app = SimpleNamespace(run=lambda: order.append('run'))
        textual = patch.object(importlib.util, 'find_spec', return_value=object()); textual.start(); self.addCleanup(textual.stop)
        with patch.object(n2l_console_app, 'build_app', side_effect=lambda ctl, wb: (order.append('build'), app)[1]), \
             patch.object(ui.Controller, 'submit', side_effect=lambda op, arg=None: order.append(('submit', op))), \
             patch.object(n2l_console_app, 'shutdown', side_effect=lambda ctl, wb: order.append('shutdown') or None):
            self.assertEqual(ui.connected_live(s, b'elf', {'guest': '/tmp/x'}), {'live': 'exited', 'status_after': {'mode': 'linux'}})
        self.assertEqual(order, ['build', ('submit', 'live'), 'run', 'shutdown'])
        with patch.object(n2l_console_app, 'build_app', return_value=app), patch.object(ui.Controller, 'submit'), \
             patch.object(n2l_console_app, 'shutdown', return_value='worker has not stopped; reconnect refused'):
            with self.assertRaises(c.ConsoleError) as err:
                ui.connected_live(s, b'elf', {'guest': '/tmp/x'})
        self.assertIn('worker has not stopped', str(err.exception))
        s.status.health = 'faulted'; s.status.fault = 'relay faulted'
        with patch.object(n2l_console_app, 'build_app', return_value=app), patch.object(ui.Controller, 'submit'), \
             patch.object(n2l_console_app, 'shutdown', return_value=None):
            with self.assertRaises(c.ConsoleError) as err:
                ui.connected_live(s, b'elf', {'guest': '/tmp/x'})
        self.assertEqual(str(err.exception), 'relay faulted')


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir')
        self.addCleanup(self.temp.cleanup)
        root = patch.object(c, 'ROOT', Path(self.temp.name))
        root.start(); self.addCleanup(root.stop)

    def test_initial_baud_reaches_native_owner_before_open(self):
        for baud in (500000, 115200, 2000000):
            stub = f"""import types
class Fake:
    def __init__(self, **kw):
        assert kw['baudrate'] == {baud}
        self.baudrate = kw['baudrate']
    def open(self): assert self.baudrate == {baud}
    _port_handle = 7
    def close(self): pass
serial = types.SimpleNamespace(Serial=Fake)
"""
            real_popen = subprocess.Popen
            def launch(argv, **kw):
                code = with_fake_comm(argv[4]).replace('import serial\n', stub).replace(
                    'owner = identity()', "owner = f'{os.getpid()}:1234:{sys.argv[2]}'.encode()")
                return real_popen([sys.executable, '-I', '-u', '-c', code, *argv[5:]], **kw)
            with patch.object(c.subprocess, 'Popen', side_effect=launch):
                adapter = c.WindowsSerial(sys.executable, 'COM7', baud=baud)
                self.assertEqual(adapter.baudrate, baud)
                adapter.close()
                self.assertEqual(adapter.process.returncode, 0)
        with patch.object(c.subprocess, 'Popen') as launch:
            with self.assertRaises(ValueError): c.WindowsSerial(sys.executable, 'COM7', baud=9600)
            launch.assert_not_called()

    def test_embedded_adapter_ack_reads_and_single_close_using_linux_fake(self):
        # Execute the exact adapter loop in Linux with an injected in-memory serial class.
        # Never launch Windows or import/access a real serial driver.
        stub = '''import types
class Fake:
    def __init__(self, **kw): pass
    def open(self): pass
    _port_handle = 7
    def read(self, n): return b'\\x00\\xffA'[:n]
    def write(self, data): return len(data)
    def close(self): pass
serial = types.SimpleNamespace(Serial=Fake)
'''
        real_popen = subprocess.Popen
        def launch(argv, **kw):
            self.assertEqual(argv[1:4], ['-I', '-u', '-c'])
            code = with_fake_comm(argv[4]).replace('import serial\n', stub).replace(
                'owner = identity()', "owner = f'{os.getpid()}:1234:{sys.argv[2]}'.encode()")
            return real_popen([sys.executable, '-I', '-u', '-c', code, *argv[5:]], **kw)
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            adapter = c.WindowsSerial(sys.executable, 'COM7')
            self.assertEqual(adapter.write(b'x'), 1)
            self.assertEqual(adapter.read(256), b'\x00\xffA')
            self.assertTrue(adapter.record.exists())
            with self.assertRaisesRegex(c.ConsoleError, 'ownership unresolved'):
                c.WindowsSerial(sys.executable, 'COM7')
            with self.assertRaises(ValueError): adapter.write(b'xx')
            adapter.close(); adapter.close()
            self.assertEqual(adapter.process.returncode, 0)
            self.assertFalse(adapter.record.exists())
            with self.assertRaises(c.ConsoleError): adapter.write(b'x')

    def test_native_read_phase_markers_preserve_all_binary_values(self):
        import time
        stub = '''import types
class Fake:
    def __init__(self, **kw): pass
    def open(self): pass
    _port_handle = 7
    def read(self, n): return bytes(range(256))[:n]
    def write(self, data): return len(data)
    def close(self): pass
serial = types.SimpleNamespace(Serial=Fake)
'''
        real_popen = subprocess.Popen
        def launch(argv, **kw):
            code = with_fake_comm(argv[4]).replace('import serial\n', stub).replace(
                'owner = identity()', "owner = f'{os.getpid()}:1234:{sys.argv[2]}'.encode()")
            return real_popen([sys.executable, '-I', '-u', '-c', code, *argv[5:]], **kw)
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            adapter = c.WindowsSerial(sys.executable, 'COM7')
            try:
                self.assertEqual(adapter.read_binary(256, deadline=time.monotonic()+1), bytes(range(256)))
                self.assertFalse(adapter.closed)
            finally:
                adapter.close()

    def test_native_read_admission_and_reply_share_two_second_cap(self):
        from types import SimpleNamespace
        for admission_at, read_at_time, expected, phase in (
                (1.4, 1.6, b'xyz', ''),
                (2.01, 2.01, None, 'native-admission'),
                (.2, 2.01, None, 'native-read')):
            with self.subTest(admission_at=admission_at, read_at=read_at_time):
                now = SimpleNamespace(value=0.0)
                stdin = SimpleNamespace(fileno=lambda: 11)
                stdout = SimpleNamespace(fileno=lambda: 12)
                adapter = c.WindowsSerial.__new__(c.WindowsSerial)
                adapter.closed = adapter.wire_fault = False
                adapter.process = SimpleNamespace(stdin=stdin, stdout=stdout)
                unknown = []
                adapter._unknown = lambda reason: unknown.append(reason)
                chunks = iter((b'R', b'D', b'\0\3', b'xyz'))
                read_at = iter((admission_at, read_at_time, 1.7, 1.8))
                def ready(readers, writers, errors, seconds):
                    if writers:
                        now.value = .1
                        return [], writers, []
                    now.value = next(read_at)
                    return readers, [], []
                with patch.object(c.time, 'monotonic', side_effect=lambda: now.value), \
                     patch.object(c.select, 'select', side_effect=ready), \
                     patch.object(c.os, 'write', side_effect=lambda fd, data: len(data)), \
                     patch.object(c.os, 'read', side_effect=lambda fd, count: next(chunks)):
                    if expected is None:
                        with self.assertRaisesRegex(c.ConsoleError, f'late {phase} marker'):
                            adapter.read_binary(256, deadline=2)
                        self.assertEqual(len(unknown), 1)  # one unknown, no retry
                    else:
                        self.assertEqual(adapter.read_binary(256, deadline=2), expected)
                        self.assertEqual(unknown, [])

    def test_native_read_phase_timeout_and_mismatch_never_reuse_owner(self):
        import time
        real_popen = subprocess.Popen
        for mode, phase in (('before-admission', 'native-admission'),
                            ('in-native-read', 'native-read'),
                            ('after-native-read', 'read-reply-header'),
                            ('during-reply-body', 'read-reply-body'),
                            ('bad-admission', 'invalid native-admission')):
            with self.subTest(mode=mode):
                stub = '''import types
class Fake:
    def __init__(self, **kw): pass
    def open(self): pass
    _port_handle = 7
    def read(self, n):
        if MODE == 'in-native-read': time.sleep(.15)
        return b'payload'[:n]
    def write(self, data): return len(data)
    def close(self): pass
serial = types.SimpleNamespace(Serial=Fake)
MODE = ''' + repr(mode) + '\n'
                def launch(argv, **kw):
                    code = with_fake_comm(argv[4]).replace('import serial\n', stub).replace(
                        'owner = identity()', "owner = f'{os.getpid()}:1234:{sys.argv[2]}'.encode()")
                    if mode == 'before-admission':
                        code = code.replace("if op == b'R':\n", "if op == b'R':\n            time.sleep(.15)\n")
                    elif mode == 'after-native-read':
                        code = code.replace("w.write(b'D'); w.flush()", "w.write(b'D'); w.flush(); time.sleep(.15)")
                    elif mode == 'during-reply-body':
                        code = code.replace('        reply(data)\n',
                            "        w.write(len(data).to_bytes(2, 'big')); w.flush(); "
                            "time.sleep(.15); w.write(data); w.flush()\n")
                    elif mode == 'bad-admission':
                        code = code.replace("w.write(b'R'); w.flush()", "w.write(b'X'); w.flush()")
                    return real_popen([sys.executable, '-I', '-u', '-c', code, *argv[5:]], **kw)
                with patch.object(c.subprocess, 'Popen', side_effect=launch):
                    adapter = c.WindowsSerial(sys.executable, 'COM7')
                    with self.assertRaisesRegex(c.ConsoleError, phase):
                        adapter.read_binary(256, deadline=time.monotonic()+.05)
                    self.assertTrue(adapter.closed)
                    self.assertTrue(adapter.record.exists())
                    with self.assertRaisesRegex(c.ConsoleError, 'ownership unresolved'):
                        c.WindowsSerial(sys.executable, 'COM7')
                adapter.record.unlink()  # test-only exact record after the fake child exited

    def test_expired_native_read_does_not_consume_buffered_marker(self):
        import time
        from types import SimpleNamespace
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        os.write(write_fd, b'R')
        adapter = c.WindowsSerial.__new__(c.WindowsSerial)
        adapter.process = SimpleNamespace(stdout=SimpleNamespace(fileno=lambda: read_fd))
        with self.assertRaisesRegex(c.ConsoleError, 'stdout_ready_at_deadline=1'):
            adapter._receive(1, time.monotonic()-1, phase='native-admission')
        self.assertEqual(os.read(read_fd, 1), b'R')

    def test_native_read_trace_separates_pipe_select_and_read_without_payload(self):
        from types import SimpleNamespace
        now = SimpleNamespace(value=0.0)
        adapter = c.WindowsSerial.__new__(c.WindowsSerial)
        adapter.closed = adapter.wire_fault = False
        adapter.process = SimpleNamespace(stdin=SimpleNamespace(fileno=lambda: 10),
                                          stdout=SimpleNamespace(fileno=lambda: 11))
        adapter._unknown = lambda reason: None
        replies = iter((b'R', b'D', b'\x00\x03', b'xyz'))
        read_at = iter((.3, .7, .9, 1.1))
        def ready(readers, writers, errors, seconds):
            now.value += .1 if writers else .2
            return readers, writers, []
        def read(fd, count):
            now.value = next(read_at)
            return next(replies)
        with patch.object(c.time, 'monotonic', side_effect=lambda: now.value), \
             patch.object(c.WindowsSerial, '_read_stamp', side_effect=lambda: (int(now.value * 1e9), 0, 0)), \
             patch.object(c.select, 'select', side_effect=ready), \
             patch.object(c.os, 'write', side_effect=lambda fd, data: len(data)), \
             patch.object(c.os, 'read', side_effect=read):
            self.assertEqual(adapter.read_binary(256, deadline=2), b'xyz')
        trace = adapter.last_read_trace
        self.assertEqual((trace['request'], trace['thread_id']), ('R/256', threading.get_ident()))
        self.assertEqual(trace['write_select_start'][0], 0)
        self.assertEqual(trace['write_select_end'][0], 100_000_000)
        self.assertEqual(trace['phases']['native-admission']['select_end'][0], 300_000_000)
        self.assertEqual(trace['phases']['native-admission']['read_end'][0], 300_000_000)
        self.assertEqual(trace['phases']['native-read']['select_end'][0], 500_000_000)
        self.assertEqual(trace['phases']['native-read']['read_end'][0], 700_000_000)
        self.assertEqual(trace['phases']['read-reply-body']['bytes'], 3)
        self.assertNotIn('xyz', repr(trace))

    def test_late_native_marker_trace_keeps_fault_and_no_retry(self):
        from types import SimpleNamespace
        now = SimpleNamespace(value=0.0)
        adapter = c.WindowsSerial.__new__(c.WindowsSerial)
        adapter.closed = adapter.wire_fault = False
        adapter.process = SimpleNamespace(stdin=SimpleNamespace(fileno=lambda: 10),
                                          stdout=SimpleNamespace(fileno=lambda: 11))
        faults = []
        adapter._unknown = faults.append
        replies = iter((b'R', b'D'))
        def ready(readers, writers, errors, seconds):
            now.value = .1 if writers else (.4 if now.value < .4 else 2.1)
            return readers, writers, []
        with patch.object(c.time, 'monotonic', side_effect=lambda: now.value), \
             patch.object(c.WindowsSerial, '_read_stamp', side_effect=lambda: (int(now.value * 1e9), 0, 0)), \
             patch.object(c.select, 'select', side_effect=ready), \
             patch.object(c.os, 'write', side_effect=lambda fd, data: len(data)), \
             patch.object(c.os, 'read', side_effect=lambda fd, count: next(replies)):
            with self.assertRaisesRegex(c.ConsoleError, 'late native-read marker'):
                adapter.read_binary(256, deadline=2)
        self.assertEqual(len(faults), 1)
        trace = adapter.last_read_trace
        self.assertEqual(trace['phases']['native-read']['select_end'][0], 2_100_000_000)
        self.assertEqual(trace['phases']['native-read']['reads'], 1)
        self.assertEqual(trace['error'], 'ConsoleError')
        self.assertEqual(trace['fault_at'][0], 2_100_000_000)

    def test_complete_late_native_reply_reaches_pump_for_raw_retention(self):
        import time
        from types import SimpleNamespace
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        os.write(write_fd, b'\x00\x03\x00\xffA')
        adapter = c.WindowsSerial.__new__(c.WindowsSerial)
        adapter.process = SimpleNamespace(stdout=SimpleNamespace(fileno=lambda: read_fd))
        original_read = os.read
        reads = 0
        def delayed_read(fd, count):
            nonlocal reads
            reads += 1
            if reads == 2:
                time.sleep(.03)
            return original_read(fd, count)
        deadline = time.monotonic()+.01
        with patch.object(c.os, 'read', side_effect=delayed_read):
            self.assertEqual(adapter._packet(deadline, phase='read-reply'), b'\x00\xffA')
        self.assertGreaterEqual(time.monotonic(), deadline)

    def test_bridge_bulk_native_write_and_paced_relay_write_remain_distinct(self):
        import time
        from src.nand2linux.tools import n2l_hostbridge_client as hb
        stub = """import types
class Fake:
    def __init__(self, **kw): self.calls=[]; self.write_timeout=0.1
    def open(self): pass
    _port_handle = 7
    def read(self,n):
        value=b''.join(n.to_bytes(2, 'big') for n in self.calls); self.calls=[]; return value
    def write(self,data): self.calls.append(len(data)); return len(data)
    def close(self): pass
serial=types.SimpleNamespace(Serial=Fake)
"""
        real_popen = subprocess.Popen
        def launch(argv, **kw):
            code = with_fake_comm(argv[4]).replace('import serial\n', stub).replace(
                'owner = identity()', "owner = f'{os.getpid()}:1234:{sys.argv[2]}'.encode()")
            return real_popen([sys.executable, '-I', '-u', '-c', code, *argv[5:]], **kw)
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            adapter = c.WindowsSerial(sys.executable, 'COM7')
            try:
                packet = hb.ping(1, 123)
                self.assertEqual(adapter.write_bridge(packet, deadline=time.monotonic()+1), 16)
                self.assertEqual(adapter.read_binary(256, deadline=time.monotonic()+1), b'\x00\x10')
                self.assertEqual(adapter.write_binary(b'abc', deadline=time.monotonic()+1), 3)
                self.assertEqual(adapter.read_binary(256, deadline=time.monotonic()+1), b'\x00\x01\x00\x01\x00\x01')
                payload = hb.burst_payload(bytes(range(256)))
                self.assertEqual(adapter.write_bridge(payload, deadline=time.monotonic()+1), 258)
                self.assertEqual(adapter.read_binary(512, deadline=time.monotonic()+1), b'\x01\x02')
                with self.assertRaises(ValueError): adapter.write_bridge(b'short', deadline=time.monotonic()+1)
                # A full byte count with late native completion is still unsafe.
                with patch.object(adapter, '_loader_exchange', return_value=b'\x00\x10\x01'):
                    with self.assertRaisesRegex(c.ConsoleError, 'short or late'):
                        adapter.write_bridge(packet, deadline=time.monotonic()+1)
                self.assertTrue(adapter.wire_fault)
            finally:
                adapter.close()

    def test_adapter_eof_is_not_success(self):
        real_popen = subprocess.Popen
        def launch(argv, **kw):
            return real_popen([sys.executable, '-I', '-u', '-c', 'pass'], **kw)
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            with self.assertRaisesRegex(c.ConsoleError, 'closed'):
                c.WindowsSerial(sys.executable, 'COM7')
            with self.assertRaisesRegex(c.ConsoleError, 'ownership unresolved'):
                c.WindowsSerial(sys.executable, 'COM7')

    def test_close_timeout_keeps_native_identity_and_blocks_next_invocation(self):
        real_popen = subprocess.Popen
        children = []
        def launch(argv, **kw):
            # A proxy exiting is explicitly NOT evidence of serial close in the child.
            code = ("import sys; ident=b'OPEN 3456:abc:' + sys.argv[1].encode() + b' com queues=65536/4096'; "
                    "sys.stdout.buffer.write(len(ident).to_bytes(2,'big')+ident); "
                    "sys.stdout.buffer.flush(); sys.stdin.buffer.read(1)")
            proc = real_popen([sys.executable, '-I', '-u', '-c', code, argv[6]], **kw)
            children.append(proc)
            return proc
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            adapter = c.WindowsSerial(sys.executable, 'COM7')
            with patch.object(adapter, '_packet', side_effect=c.ConsoleError('close timeout')):
                with self.assertRaisesRegex(c.ConsoleError, 'native ownership unknown'):
                    adapter.close()
            self.assertTrue(adapter.record.exists())
            self.assertIn('3456:abc:', adapter.record.read_text())
            with self.assertRaisesRegex(c.ConsoleError, 'ownership unresolved'):
                c.WindowsSerial(sys.executable, 'COM7')
            self.assertEqual(len(children), 1)
            self.assertEqual(children[0].wait(timeout=1), 0)

    def test_wrong_close_identity_never_releases_record(self):
        real_popen = subprocess.Popen
        def launch(argv, **kw):
            code = ("import sys; w=sys.stdout.buffer; "
                    "ident=b'OPEN 123:abc:' + sys.argv[1].encode() + b' com queues=65536/4096'; "
                    "w.write(len(ident).to_bytes(2,'big')+ident); w.flush(); "
                    "sys.stdin.buffer.read(1); "
                    "reply=b'CLOSED 456:abc:wrong'; "
                    "w.write(len(reply).to_bytes(2,'big')+reply); w.flush()")
            return real_popen([sys.executable, '-I', '-u', '-c', code, argv[6]], **kw)
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            adapter = c.WindowsSerial(sys.executable, 'COM7')
            with self.assertRaisesRegex(c.ConsoleError, 'ownership unknown'):
                adapter.close()
            self.assertTrue(adapter.record.exists())

    def test_acknowledgement_without_proxy_exit_remains_unknown(self):
        real_popen = subprocess.Popen
        def launch(argv, **kw):
            code = ("import sys; w=sys.stdout.buffer; ident=b'123:abc:' + sys.argv[1].encode(); "
                    "reply=b'OPEN '+ident+b' com queues=65536/4096'; w.write(len(reply).to_bytes(2,'big')+reply); w.flush(); "
                    "sys.stdin.buffer.read(1); reply=b'CLOSED '+ident; "
                    "w.write(len(reply).to_bytes(2,'big')+reply); w.flush()")
            return real_popen([sys.executable, '-I', '-u', '-c', code, argv[6]], **kw)
        with patch.object(c.subprocess, 'Popen', side_effect=launch):
            adapter = c.WindowsSerial(sys.executable, 'COM7')
            with patch.object(adapter.process, 'wait', side_effect=subprocess.TimeoutExpired('proxy', 2)), \
                    patch.object(adapter.process, 'kill') as kill:
                with self.assertRaisesRegex(c.ConsoleError, 'ownership unknown'):
                    adapter.close()
                kill.assert_not_called()
            adapter.process.wait(timeout=1)  # the Linux test child actually exited; never an orphan
            self.assertTrue(adapter.record.exists())

    def test_ownership_record_is_shared_across_worktrees(self):
        repository = c.ROOT
        gitdir = repository / '.git' / 'worktrees' / 'peer'
        gitdir.mkdir(parents=True)
        (gitdir / 'commondir').write_text('../..')
        worktree = repository / 'worktrees' / 'peer'
        worktree.mkdir(parents=True)
        (worktree / '.git').write_text('gitdir: ' + str(gitdir))
        with patch.object(c, 'ROOT', worktree):
            self.assertEqual(c.ownership_directory(), repository / 'workdir' / 'n2l-console-owners')


if __name__ == '__main__':
    unittest.main()
