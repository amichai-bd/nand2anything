"""Standalone Doctor (`bin/n2l_doctor`): classification of every known fault, recover gating (confirmation, --yes,
--board), the verified native release that moves and never deletes, quarantine never touched, --json, and the agent
bundle/plan. Every outside effect is a fake: console discovery and the attached CLI, the Windows check and git.
Nothing opens a port, spawns a process or writes outside a private temporary directory below workdir/."""
import hashlib
import io
import itertools
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from src.nand2linux.tools import n2l_console_doctor_cli as cli   # noqa: E402
from src.nand2linux.tools import n2l_console_dma as dma   # noqa: E402

INSTANCE = {'instance': 'abc123', 'pid': 42, 'checkout': None, 'started_at': 1.0, 'mode': 'tui', 'socket': '/x.sock'}
UNKNOWN = 'native ownership unknown: Windows serial adapter late native-admission marker; reconnect blocked by COM7.json'
FREE = {'serial': 'FTATQ14WA', 'latency_ms': 1, 'pid': {'running': False, 'open_error': 87},
        'device': {'free': True, 'serial': 'FTATQ14W'}, 'errors': []}


def fake_git(argv, **kw):
    return SimpleNamespace(returncode=0, stdout='main\n' if '--abbrev-ref' in argv else '', stderr='')


class FakeClient:
    """The attached CLI: state, capabilities, actions with jobs and confirmations; status follows the actions."""

    def __init__(self, status, *, pipeline=(), caps=None, outcomes=None, confirm_for=None, files_child=None):
        self.status = {'connection': 'connected', 'mode': 'linux', 'health': 'ok', 'fault': '', 'port': 'COM7', 'baud': 2000000, **status}
        self.pipeline, self.caps = list(pipeline), caps or {}
        self.outcomes, self.confirm_for = outcomes or {}, confirm_for or {}
        self.files_child, self.calls, self.jobs, self.count = files_child, [], {}, itertools.count(1)
        self.messages, self.sample_state, self.is_owner, self.refuse = [], 'live', False, {}
        self.busy, self.job_views = False, []

    def call(self, op, **fields):
        self.calls.append((op, fields))
        if op == 'state':
            return {'ok': True, 'result': {'status': dict(self.status), 'busy': self.busy, 'pipeline': self.pipeline,
                                           'jobs': list(self.job_views),
                                           'files': {'child': self.files_child}, 'confirmations': [],
                                           'control': {'is_owner': self.is_owner}}}
        if op == 'action' and fields['name'] == 'view.transcript-page':
            args = fields['args']
            entries = self.messages[args['offset']:args['offset'] + args['limit']]
            return {'ok': True, 'result': {'value': {'entries': entries, 'offset': args['offset'],
                                                     'next': args['offset'] + len(entries), 'total': len(self.messages)}}}
        if op == 'action' and fields['name'] == 'view.vga':
            return {'ok': True, 'result': {'value': {'rows': [], 'sample_state': self.sample_state}}}
        if op == 'action' and fields['name'] in self.refuse:
            return {'ok': False, 'error': {'code': 'unavailable', 'message': self.refuse[fields['name']]}}
        if op == 'capabilities':
            return {'ok': True, 'result': self.caps}
        if op == 'job':
            return {'ok': True, 'result': {'state': self.jobs[fields['job']], 'error': None}}
        if op in ('take-control', 'confirm'):
            return {'ok': True, 'result': {}}
        name = fields['name']
        if name in ('app.release-control', 'app.reject-confirmation', 'app.quit'):
            return {'ok': True, 'result': {}}
        job = f'job-{next(self.count)}'
        self.jobs[job] = self.outcomes.get(name, 'succeeded')
        if self.jobs[job] == 'succeeded':
            if name == 'console.disconnect':
                self.status.update(connection='disconnected')
            elif name == 'console.command.connect':
                self.status.update(connection='connected', mode='unknown', health='ok', fault='')
            elif name == 'console.sync':
                self.status.update(mode='linux')
        return {'ok': True, 'result': {'value': None, 'job': job, 'confirmations': self.confirm_for.get(name, [])}}

    def actions(self):
        """Actions that act; the Inspect reads (view.*) are not listed."""
        return [f['name'] for op, f in self.calls if op == 'action' and not f['name'].startswith('view.')]


class Base(unittest.TestCase):
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=ROOT / 'workdir', prefix='test-doctor-cli-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.owners = self.root / 'workdir/n2l-console-owners'
        self.owners.mkdir(parents=True)
        self.instances, self.client = [], None
        self.windows_calls, self.windows_reply, self.windows_starts = [], dict(FREE), []
        quiet = patch('sys.stderr', io.StringIO())      # recover --json narrates on stderr
        quiet.start()
        self.addCleanup(quiet.stop)

    def windows(self, port, pid, probe, start=None):
        self.windows_calls.append((port, pid, probe))
        self.windows_starts.append(start)
        if isinstance(self.windows_reply, Exception):
            raise self.windows_reply
        return json.loads(json.dumps(self.windows_reply))

    def env(self, **kw):
        clock = itertools.count()
        return cli.Env(self.root, owners_dir=self.owners, settings={'port': 'COM7', 'windows_python': '/x/python.exe'},
                       discover=lambda: list(self.instances), client=lambda _i: self.client, windows=self.windows,
                       run=fake_git, sleep=lambda _s: None, clock=lambda: next(clock), **kw)

    def tui(self, **status):
        self.instances = [dict(INSTANCE)]
        self.client = FakeClient(status)
        return self.client

    def record(self, state=UNKNOWN):
        path = self.owners / 'COM7.json'
        path.write_text(json.dumps({'port': 'COM7', 'token': 'ab' * 16,
                                    'native_pid_start_token': '7264:1dd4ff901063b62:' + 'ab' * 16, 'state': state}))
        return path

    def guard(self):
        from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
        path = GuestQuarantine(self.owners, 'COM7').path
        path.write_text(json.dumps({'schema': 1, 'port': 'COM7', 'operation': 'workbench-v2', 'native_token': 'ff' * 16}))
        return path

    def events(self, *events, name='app-1'):
        session = self.root / f'workdir/console/{name}/session-0000'
        session.mkdir(parents=True)
        (session / 'events.jsonl').write_text(''.join(json.dumps(e) + '\n' for e in events))
        return session / 'events.jsonl'

    def findings(self):
        facts, _ = cli.gather(self.env())
        return facts, cli.classify(facts)

    def by(self, findings, check):
        return next(f for f in findings if f['check'] == check)


class ClassifyTests(Base):
    def assertPlan(self, fault, plan, kind):
        self.tui(connection='closed', health='faulted', fault=fault, mode='unknown')
        finding = self.by(self.findings()[1], 'tui-state')
        self.assertEqual((finding['status'], finding['plan'], finding['kind']), ('fault', plan, kind))

    def test_vga_payload_crc_is_a_tui_restart(self):
        self.assertPlan('frame decode failed: payload CRC mismatch; no frame published', 'tui-restart', 'guest-unresolved-memory')

    # The bridge VGA readout faults that remain faults under the loss-tolerant readout (a lost or corrupt frame
    # is a drop). Each is raised inside the bridge operation, which latches the TUI's in-memory block.
    VGA_READOUT_FAULTS = (
        'frame auxiliary response missing; state uncertain; no replay',
        'frame auxiliary sequence/deadline mismatch; no replay',
        'frame cancellation unproven',
        'frame terminated: BUSY; no frame published',
        'frame terminated: MEMORY_ERROR; no frame published',
        'frame identity/address/order mismatch; no frame published',
        'frame deadline expired; no frame published',
        'unexpected frame response sequence; no frame published',
        'frame chunk count mismatch; no frame published',
        'rejected cancellation without complete matching DONE; state uncertain',
        'bridge readout resync failed: terminal unproven; state uncertain',
        'bridge VGA readout lost 20 consecutive frames; link unusable',
    )

    def test_vga_readout_fault_texts_exist_in_the_bridge_source(self):
        source = ''.join((Path(__file__).parents[1] / name).read_text()
                         for name in ('n2l_bridge_stream.py', 'n2l_bridge_session.py'))
        for fault in self.VGA_READOUT_FAULTS:
            with self.subTest(fault=fault):
                core = fault.replace('BUSY', '{').replace('MEMORY_ERROR', '{').replace('20', '{').split('{')[0]
                self.assertIn(core, source)

    def test_vga_readout_faults_are_a_tui_restart(self):
        for fault in self.VGA_READOUT_FAULTS:
            with self.subTest(fault=fault):
                self.assertEqual(cli.fault_kind(fault), ('vga-readout', 'tui-restart'))
                self.assertPlan(fault, 'tui-restart', 'guest-unresolved-memory')
        # The hunt bound surfaces through the splitter as a decode failure: still a TUI restart.
        self.assertEqual(cli.fault_kind('frame decode failed: bridge readout resync failed: no valid header within '
                                        '16384 bytes; no frame published'), ('vga-frame-crc', 'tui-restart'))

    def test_vga_readout_fault_without_a_console_names_the_start(self):
        for n, fault in enumerate(('frame cancellation unproven', 'bridge VGA readout lost 20 consecutive frames; link unusable')):
            with self.subTest(fault=fault):
                self.events({'t': 1 + n, 'kind': 'fault', 'reason': fault}, name=f'app-{n + 1}')
                finding = self.by(self.findings()[1], 'events')
                self.assertEqual((finding['status'], finding['plan'], finding['kind']), ('fault', 'start-tui', 'vga-readout'))

    def test_sync_timeout_and_status_prompt_mismatch_are_interrupt_reconnect_sync(self):
        for fault in ('status/prompt mismatch (nonzero status or wrong prompt)',
                      "deadline waiting for b'# '; 3 bytes retained; target state unknown",
                      'echo mismatch against exact 80-column reconstruction; state unknown'):
            with self.subTest(fault=fault):
                self.assertPlan(fault, 'interrupt-reconnect-sync', 'sync-mismatch')

    def test_loader_failed_or_dma_fault_is_board_reload(self):
        for fault in ('post-DMA strict Linux synchronization failed', 'boot DMA identity mismatch; reset/reidentify',
                      'Linux sync forbidden while loader owns the UART', 'loader FAILED'):
            with self.subTest(fault=fault):
                self.assertPlan(fault, 'board-reload', 'not-linux')

    def test_loader_mode_is_board_reload(self):
        self.tui(mode='loader')
        finding = self.by(self.findings()[1], 'tui-state')
        self.assertEqual((finding['plan'], finding['authority']), ('board-reload', 'board'))

    def test_unclassified_fault_recommends_the_agent(self):
        self.assertPlan('something new', 'agent', 'unclassified')

    def test_failed_is_not_a_reload_unless_it_is_a_known_loader_text(self):
        for fault in ('UART qualification guest RX acknowledgement failed', 'warm reset capability/status check failed',
                      'helper SHA256 mismatch'):
            with self.subTest(fault=fault):
                self.assertPlan(fault, 'agent', 'unclassified')
        for fault in ('post-G strict Linux synchronization failed', 'monitor halted: trap', 'short/late DMA native write; no replay'):
            with self.subTest(fault=fault):
                self.assertPlan(fault, 'board-reload', 'not-linux')

    def test_program_running_is_wait_or_interrupt(self):
        self.tui()
        self.client.pipeline = [{'key': 'program', 'state': 'running', 'label': 'Program', 'detail': 'program running on Linux'}]
        finding = self.by(self.findings()[1], 'program')
        self.assertEqual((finding['plan'], finding['kind']), ('interrupt-sync', 'program-running'))
        self.assertIn('Wait', finding['recovery'])

    def test_healthy_console_is_ok_and_exit_zero(self):
        self.tui()
        facts, findings = self.findings()
        self.assertEqual({f['status'] for f in findings}, {'ok'})
        self.assertIsNone(cli.primary(findings))
        out = io.StringIO()
        self.assertEqual(cli.main(['diagnose'], env=self.env(), out=out), 0)

    def test_disconnected_is_connect_sync(self):
        self.tui(connection='disconnected', mode='unknown')
        self.assertEqual(self.by(self.findings()[1], 'tui-state')['plan'], 'connect-sync')

    def test_unknown_native_owner_is_verified_release_with_windows_proof(self):
        self.record()
        facts, findings = self.findings()
        finding = self.by(findings, 'native-owner COM7')
        self.assertEqual((finding['status'], finding['plan']), ('fault', 'native-release'))
        self.assertIn('PID 7264 gone: True, device free: True', finding['observed'])
        self.assertEqual(self.windows_calls, [('COM7', 7264, True)])    # device probe: no console runs

    def test_open_record_without_console_is_unknown_and_with_console_is_held(self):
        self.record('open')
        finding = self.by(self.findings()[1], 'native-owner COM7')
        self.assertEqual(finding['plan'], 'native-release')
        self.assertIn('exited without close', finding['observed'])
        self.windows_calls.clear()
        self.tui()
        finding = self.by(self.findings()[1], 'native-owner COM7')
        self.assertEqual((finding['status'], finding['plan']), ('ok', 'none'))
        self.assertEqual(self.windows_calls, [('COM7', None, False)])    # held: latency read only, no PID/device probe

    def test_live_console_never_gets_a_device_probe(self):
        self.record()
        self.tui(connection='close-unknown', health='ok')
        self.findings()
        self.assertEqual(self.windows_calls, [('COM7', 7264, False)])

    def test_pid_gone_needs_positive_evidence(self):
        record = {'pid': 7264, 'start': '1dd4ff901063b62'}
        self.assertTrue(cli.pid_gone(record, {'pid': {'running': None, 'open_error': 87}}))    # no such PID
        self.assertFalse(cli.pid_gone(record, {'pid': {'running': None, 'open_error': 5}}))    # access denied
        self.assertFalse(cli.pid_gone(record, {'pid': {'running': False}}))                   # no evidence named
        self.assertFalse(cli.pid_gone(record, {'pid': {'running': True, 'start': '01dd4ff901063b62'}}))
        self.assertFalse(cli.pid_gone(record, {'pid': {'running': None, 'exit_code': None, 'start': None}}))  # reads failed
        self.assertTrue(cli.pid_gone(record, {'pid': {'running': False, 'exit_code': 0, 'start': '1dd4ff901063b62'}}))  # exited
        self.assertFalse(cli.pid_gone(record, {'pid': {'running': True, 'exit_code': 259, 'start': '1dd4ff901063b62'}}))
        self.assertFalse(cli.pid_gone(record, {'pid': {'running': None, 'exit_code': None, 'start': '1dd4ff901063b62'}}))
        self.assertTrue(cli.pid_gone(record, {'pid': {'running': True, 'start': '1aaa'}}))     # PID reused
        self.assertFalse(cli.pid_gone({'pid': 7264, 'start': None}, {'pid': {'running': True, 'start': '1aaa'}}))
        self.assertFalse(cli.pid_gone({'pid': None, 'start': None}, {'pid': {'open_error': 87}}))
        self.assertFalse(cli.pid_gone(record, {}))

    def test_guest_guard_is_owner_only_quarantine(self):
        self.guard()
        finding = self.by(self.findings()[1], 'guest-guard')
        self.assertEqual((finding['plan'], finding['authority']), ('quarantine-procedure', 'owner-only'))
        self.assertIn('released-<name>.moved', finding['recovery'])

    def test_latency_timer_is_reported(self):
        self.windows_reply = dict(FREE, latency_ms=16)
        self.tui()
        finding = self.by(self.findings()[1], 'latency COM7')
        self.assertEqual((finding['status'], finding['plan'], finding['observed']),
                         ('info', 'latency', 'FTDI FTATQ14WA LatencyTimer 16 ms'))

    def test_windows_check_unavailable_is_named_and_never_proof(self):
        self.record()
        self.windows_reply = ValueError('no native Windows python')
        finding = self.by(self.findings()[1], 'native-owner COM7')
        self.assertIn('not checked: no native Windows python', finding['observed'])

    def test_last_event_fault_without_tui_is_classified(self):
        self.events({'t': 1, 'kind': 'fault', 'reason': 'frame decode failed: payload CRC mismatch'})
        facts, findings = self.findings()
        finding = self.by(findings, 'events')
        self.assertEqual((finding['status'], finding['plan'], finding['kind']), ('fault', 'start-tui', 'vga-frame-crc'))
        self.assertEqual(self.by(findings, 'tui')['plan'], 'start-tui')

    def test_newest_session_and_cleared_fault(self):
        old = self.events({'t': 1, 'kind': 'fault', 'reason': 'status/prompt mismatch'}, name='app-old')
        os.utime(old, (1, 1))
        self.events({'t': 1, 'kind': 'fault', 'reason': 'status/prompt mismatch'}, {'t': 2, 'kind': 'mode', 'mode': 'linux'})
        finding = self.by(self.findings()[1], 'events')
        self.assertEqual(finding['status'], 'ok')
        self.assertIn('app-1', finding['observed'])

    def test_json_report_is_redacted_and_complete(self):
        self.record()
        self.guard()
        out = io.StringIO()
        self.assertEqual(cli.main(['diagnose', '--json'], env=self.env(), out=out), 1)
        data = json.loads(out.getvalue())
        self.assertEqual(data['schema'], 1)
        self.assertEqual(data['recommended']['plan'], 'quarantine-procedure')
        self.assertEqual({f['check'] for f in data['findings']} >= {'tui', 'native-owner COM7', 'guest-guard'}, True)
        self.assertNotIn('ab' * 16, out.getvalue())
        self.assertNotIn('ff' * 16, out.getvalue())


class RecoverTests(Base):
    def recover(self, plan, *, answers=None, yes=False, board=False, payload_dir=None, record=None):
        env = self.env()
        facts, client = cli.gather(env)
        asked = []

        def ask(text, is_board):
            asked.append((text, is_board))
            return True if answers is None else answers(text, is_board)
        worker = cli.Recover(env, client, facts, yes=yes, board=board, payload_dir=payload_dir, ask=ask, say=lambda _t: None)
        return worker, asked, (lambda: worker.run(plan, record))

    def test_connect_sync_runs_each_confirmed_step_and_releases_control(self):
        self.tui(connection='disconnected', mode='unknown')
        worker, asked, run = self.recover('connect-sync')
        run()
        self.assertEqual(self.client.actions(), ['console.command.connect', 'console.sync', 'app.release-control'])
        self.assertEqual([op for op, _ in self.client.calls if op == 'take-control'], ['take-control'])
        self.assertEqual(len(asked), 3)                                # control + two steps
        self.assertEqual({level for _, level in asked}, {'software'})

    def test_declined_step_stops_before_it(self):
        self.tui(connection='closed', health='faulted', fault='status/prompt mismatch', mode='unknown')
        worker, asked, run = self.recover('interrupt-reconnect-sync', answers=lambda text, _b: 'console.sync' not in text)
        with self.assertRaisesRegex(cli.DoctorError, 'declined'):
            run()
        self.assertEqual(self.client.actions(), ['console.command.connect', 'console.command.listen', 'app.release-control'])

    def test_declined_control_runs_nothing(self):
        self.tui(connection='closed', health='faulted', fault='status/prompt mismatch')
        worker, asked, run = self.recover('interrupt-reconnect-sync', answers=lambda *_: False)
        with self.assertRaises(cli.DoctorError):
            run()
        self.assertEqual(self.client.actions(), [])
        self.assertNotIn('take-control', [op for op, _ in self.client.calls])

    def test_default_ask_refuses_without_terminal_and_yes_skips_only_software(self):
        worker = cli.Recover(self.env(), None, {}, yes=True, say=lambda _t: None)
        self.assertTrue(worker._ask('step', 'software'))
        with patch('sys.stdin', io.StringIO('yes\n')):
            self.assertFalse(worker._ask('step', 'board'))            # not a terminal: board never passes on --yes
            self.assertFalse(worker._ask('step', 'tui'))              # nor quitting/relaunching the owner's TUI
        worker = cli.Recover(self.env(), None, {}, yes=False, say=lambda _t: None)
        with patch('sys.stdin', io.StringIO('y\n')):
            self.assertFalse(worker._ask('step', 'software'))
        worker = cli.Recover(self.env(), None, {}, yes=False, restart_tui=True, say=lambda _t: None)
        with patch('sys.stdin', io.StringIO('')):
            self.assertTrue(worker._ask('step', 'tui'))               # the separate explicit flag
            self.assertFalse(worker._ask('step', 'software'))
            self.assertFalse(worker._ask('step', 'board'))

    def test_terminal_answers_need_a_typed_yes_for_tui_and_board(self):
        worker = cli.Recover(self.env(), None, {}, say=lambda _t: None)
        for level, answer, expected in (('software', 'y', True), ('tui', 'y', False), ('tui', 'yes', True),
                                        ('board', 'y', False), ('board', 'yes', True)):
            with self.subTest(level=level, answer=answer), patch('sys.stdin') as stdin, \
                    patch('builtins.input', return_value=answer):
                stdin.isatty.return_value = True
                self.assertEqual(worker._ask('step', level), expected)

    def test_failed_job_stops_without_retry(self):
        self.tui(connection='disconnected', mode='unknown')
        self.client.outcomes = {'console.command.connect': 'failed'}
        worker, asked, run = self.recover('connect-sync')
        with self.assertRaisesRegex(cli.DoctorError, 'no retry'):
            run()
        self.assertEqual(self.client.actions(), ['console.command.connect', 'app.release-control'])

    def test_tui_confirmation_is_asked_and_rejection_stops(self):
        self.tui(connection='disconnected', mode='unknown')
        self.client.confirm_for = {'console.command.connect': [{'token': 't1', 'effect': 'open COM7'}]}
        worker, asked, run = self.recover('connect-sync', answers=lambda text, _b: 'TUI confirmation' not in text)
        with self.assertRaisesRegex(cli.DoctorError, 'rejected'):
            run()
        self.assertIn(('action', {'name': 'app.reject-confirmation', 'args': {'token': 't1'}}), self.client.calls)
        self.assertNotIn('console.sync', self.client.actions())
        self.assertNotIn('confirm', [op for op, _ in self.client.calls])

    def test_interrupt_path_follows_what_the_console_admits(self):
        cases = (({'input.send': {'available': True}}, {}, ['input.enter', 'input.send', 'input.leave']),
                 ({}, {}, ['console.command.key']),
                 ({}, {'mode': 'unknown'}, []))
        for caps, status, expected in cases:
            with self.subTest(expected=expected):
                self.tui(**status)
                self.client.caps = caps
                worker, _, _ = self.recover('interrupt-sync')
                worker.interrupt()
                self.assertEqual(self.client.actions(), expected)
                if 'input.send' in expected:
                    self.assertIn(('action', {'name': 'input.send', 'args': {'hex': '03'}}), self.client.calls)

    def test_board_plan_needs_board_flag_and_runs_nothing(self):
        self.tui(mode='loader')
        worker, asked, run = self.recover('board-reload', yes=True)
        with self.assertRaisesRegex(cli.DoctorError, '--board'):
            run()
        self.assertEqual(self.client.actions(), [])
        self.assertEqual(asked, [])

    def test_board_plan_needs_payloads_matching_the_production_profile(self):
        self.tui(mode='loader')
        worker, asked, run = self.recover('board-reload', board=True)
        with self.assertRaisesRegex(cli.DoctorError, '--payload-dir'):
            run()
        for corrupt, how in (('kernel', 'longer'), ('dtb', 'same size, other bytes')):
            with self.subTest(how=how):
                payload = self.payloads(corrupt=corrupt, same_size=how.startswith('same'))
                worker, asked, run = self.recover('board-reload', board=True, payload_dir=payload)
                with patch.object(dma, 'production_profile', return_value=(self.profile, 'p' * 64)):
                    with self.assertRaisesRegex(cli.DoctorError, f'{corrupt}.*differs from production profile'):
                        run()
                self.assertEqual(self.client.actions(), [])

    def payloads(self, corrupt=None, same_size=False):
        directory = self.root / 'payload'
        directory.mkdir(exist_ok=True)
        self.profile = {'id': 'n2l-dma-2m-only-20260928', 'payloads': {}}
        for role, name in cli.PAYLOAD_NAMES.items():
            data = role.encode() * 8
            stored = data if role != corrupt else (data[::-1] if same_size else data + b'x')
            (directory / name).write_bytes(stored)
            self.profile['payloads'][role] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        return directory

    def test_board_reload_confirms_every_board_step_even_with_yes(self):
        self.tui(mode='loader', connection='connected')
        self.client.confirm_for = {'pipeline.program': [{'token': 'p1', 'sof': 'n2l_de10_lite.sof'}],
                                   'console.command.dma-load': [{'token': 'd1', 'digest': 'abc'}]}
        payload = self.payloads()
        worker, asked, run = self.recover('board-reload', yes=True, board=True, payload_dir=payload)
        with patch.object(dma, 'production_profile', return_value=(self.profile, 'p' * 64)):
            run()
        self.assertEqual(self.client.actions(), ['console.disconnect', 'pipeline.program', 'console.command.connect',
                                                 'console.command.dma-load', 'console.sync', 'app.release-control'])
        board = [text for text, level in asked if level == 'board']
        self.assertEqual(len(board), 4)                                # two steps + their two TUI confirmations
        self.assertTrue(any('pipeline.program' in t for t in board) and any('dma-load' in t for t in board))
        load = next(f for op, f in self.client.calls if op == 'action' and f['name'] == 'console.command.dma-load')
        words = load['args']['arguments'].split()
        self.assertEqual(words[-1], 'LOADER_READY')
        self.assertEqual(words[1::2][:3], [self.profile['payloads'][r]['sha256'] for r in ('firmware', 'kernel', 'dtb')])
        self.assertEqual([f['token'] for op, f in self.client.calls if op == 'confirm'], ['p1', 'd1'])

    def test_board_step_declined_even_with_yes_stops_before_program(self):
        self.tui(mode='loader')
        payload = self.payloads()
        worker, asked, run = self.recover('board-reload', yes=True, board=True, payload_dir=payload,
                                          answers=lambda _t, level: level != 'board')
        with patch.object(dma, 'production_profile', return_value=(self.profile, 'p' * 64)):
            with self.assertRaisesRegex(cli.DoctorError, 'declined'):
                run()
        self.assertNotIn('pipeline.program', self.client.actions())

    def no_delete(self):
        """Any delete during recover fails the test."""
        def refuse(*_a, **_k):
            raise AssertionError('recover deleted a file')
        return [patch.object(Path, 'unlink', refuse), patch.object(os, 'unlink', refuse), patch.object(os, 'remove', refuse),
                patch.object(shutil, 'rmtree', refuse), patch.object(Path, 'rmdir', refuse)]

    def run_guarded(self, run):
        patches = self.no_delete()
        for p in patches:
            p.start()
        try:
            return run()
        finally:
            for p in patches:
                p.stop()

    def test_native_release_moves_the_record_with_resolution_and_never_deletes(self):
        path = self.record()
        guard = self.guard()
        original, guard_bytes, guard_stat = path.read_bytes(), guard.read_bytes(), guard.stat()
        facts, _ = cli.gather(self.env())
        record = facts['native_owners'][0]
        worker, asked, run = self.recover('native-release', record=record)
        target = self.run_guarded(run)
        self.assertFalse(path.exists())
        moved = target / 'COM7.json'
        self.assertEqual(moved.read_bytes(), original)
        self.assertEqual(target.parent.parent, self.root / 'workdir/console/doctor')
        resolution = json.loads((target / 'RESOLUTION.json').read_text())
        self.assertEqual(resolution['sha256'], hashlib.sha256(original).hexdigest())
        self.assertEqual(resolution['verification']['pid'], 7264)
        self.assertNotIn('ab' * 16, (target / 'RESOLUTION.json').read_text())
        self.assertEqual((guard.read_bytes(), guard.stat().st_mtime_ns), (guard_bytes, guard_stat.st_mtime_ns))

    def test_native_release_refused_without_full_proof(self):
        for reply, why in ((dict(FREE, pid={'running': True, 'exit_code': 259, 'start': '1dd4ff901063b62'}), 'PID gone False'),
                           (dict(FREE, device={'free': False, 'attempts': [{'serial': 'FTATQ14W', 'status': 3}]}), 'device free False'),
                           (ValueError('no native Windows python'), 'no native Windows python')):
            with self.subTest(why=why):
                path = self.record()
                self.windows_reply = reply
                facts, _ = cli.gather(self.env())
                worker, asked, run = self.recover('native-release', record=facts['native_owners'][0])
                with self.assertRaisesRegex(cli.DoctorError, why):
                    self.run_guarded(run)
                self.assertTrue(path.exists())
                self.assertEqual(asked, [])
                self.assertFalse((self.root / 'workdir/console/doctor').exists())

    def test_native_release_refused_when_record_changed_after_proof(self):
        path = self.record()
        facts, _ = cli.gather(self.env())
        worker, asked, run = self.recover('native-release', record=facts['native_owners'][0],
                                          answers=lambda *_: path.write_text('{"state": "changed"}') or True)
        with self.assertRaisesRegex(cli.DoctorError, 'changed since it was verified'):
            self.run_guarded(run)
        self.assertEqual(path.read_text(), '{"state": "changed"}')

    def test_native_release_with_a_running_console_quits_it_first(self):
        path = self.record()
        self.tui(connection='close-unknown')
        env = self.env()
        facts, client = cli.gather(env)
        self.assertEqual(self.windows_calls[-1], ('COM7', 7264, False))
        quit_calls = []

        def call(op, **fields):
            if op == 'action' and fields['name'] == 'app.quit':
                quit_calls.append(op)
                self.instances.clear()            # the app exits; discovery proves it
                raise OSError('socket closed')
            return FakeClient.call(self.client, op, **fields)
        self.client.call = call
        worker = cli.Recover(env, client, facts, ask=lambda *_: True, say=lambda _t: None)
        target = self.run_guarded(lambda: worker.run('native-release', facts['native_owners'][0]))
        self.assertEqual(quit_calls, ['action'])
        self.assertEqual(self.windows_calls[-1], ('COM7', 7264, True))   # fresh device proof after the quit
        self.assertTrue((target / 'COM7.json').is_file())
        self.assertFalse(path.exists())

    def test_native_release_refused_when_the_console_does_not_exit(self):
        path = self.record()
        self.tui(connection='close-unknown')
        env = self.env()
        facts, client = cli.gather(env)
        worker = cli.Recover(env, client, facts, ask=lambda *_: True, say=lambda _t: None)
        with self.assertRaisesRegex(cli.DoctorError, 'did not exit'):
            self.run_guarded(lambda: worker.run('native-release', facts['native_owners'][0]))
        self.assertIn('app.quit', self.client.actions())
        self.assertTrue(path.exists())
        self.assertFalse((self.root / 'workdir/console/doctor').exists())

    def test_quarantine_blocks_recover_and_is_never_touched(self):
        guard = self.guard()
        self.record()
        self.tui(connection='disconnected', health='quarantined')
        before = (guard.read_bytes(), guard.stat().st_mtime_ns)
        out = io.StringIO()
        with patch('sys.stdin', io.StringIO('')):
            code = self.run_guarded(lambda: cli.main(['recover', '--yes', '--board', '--json'], env=self.env(), out=out))
        self.assertEqual(code, 1)
        data = json.loads(out.getvalue())
        self.assertEqual(data['plan'], 'quarantine-procedure')
        self.assertTrue(data['error'].startswith('guest quarantine: no automatic recovery. Owner-only procedure'))
        self.assertEqual(self.client.actions(), [])
        self.assertTrue((self.owners / 'COM7.json').exists())
        self.assertEqual((guard.read_bytes(), guard.stat().st_mtime_ns), before)

    def test_recover_json_reports_steps(self):
        self.tui(connection='disconnected', mode='unknown')
        out = io.StringIO()
        self.assertEqual(cli.main(['recover', '--json'], env=self.env(), ask=lambda *_: True, out=out), 0)
        data = json.loads(out.getvalue())
        self.assertEqual((data['plan'], data['ok']), ('connect-sync', True))
        self.assertEqual([s['step'] for s in data['steps']], ['console.command.connect', 'console.sync'])

    def test_recover_without_tui_names_the_start(self):
        self.events({'t': 1, 'kind': 'fault', 'reason': 'frame decode failed: payload CRC mismatch'})
        out = io.StringIO()
        self.assertEqual(cli.main(['recover', '--json'], env=self.env(), ask=lambda *_: True, out=out), 1)
        self.assertIn('start bin/n2l_app', json.loads(out.getvalue())['error'])


TUI_ARGV = ['/repo/workdir/dashboard/venv/bin/python', '-B', '-m', 'src.nand2linux.tools.n2l_console_app', '--interactive',
            '--port', 'COM7', '--serial-backend', 'd2xx', '--output', '/repo/workdir/console/owner-d2xx-115243',
            '--jtag-cable', 'USB-Blaster [USB-0]']
UNRESOLVED = ('ERROR frame decode failed: payload CRC mismatch; no frame published; guest state unresolved, '
              'no reconnect/sync; retain events and live owner')


class MemoryBlockTests(Base):
    """The TUI's in-memory guest block (no guest-*.json): detected read-only, recovered by a TUI restart only."""

    def blocked(self, **status):
        client = self.tui(**{'connection': 'closed', 'health': 'faulted', 'mode': 'unknown',
                             'fault': 'frame decode failed: payload CRC mismatch; no frame published', **status})
        return client

    def state_finding(self):
        return self.by(self.findings()[1], 'tui-state')

    def test_marker_on_a_late_transcript_page_is_found_without_a_fault(self):
        self.blocked(connection='disconnected', health='ok', fault='')
        self.client.messages = [f'line {i}' for i in range(80)] + ['Guest state unresolved; read-only observation only'] + ['x'] * 19
        finding = self.state_finding()
        self.assertEqual((finding['plan'], finding['kind']), ('tui-restart', 'guest-unresolved-memory'))
        self.assertIn('transcript: Guest state unresolved; read-only observation only', finding['observed'])
        self.assertIn(('action', {'name': 'view.transcript-page', 'args': {'kind': 'messages', 'offset': 64, 'limit': 64}}),
                      self.client.calls)
        self.assertNotIn('take-control', [op for op, _ in self.client.calls])     # diagnose never takes control

    def test_vga_sample_state_marker(self):
        self.blocked(connection='disconnected', health='ok', fault='')
        self.client.sample_state = 'stale; guest quarantine possible'
        self.assertEqual(self.state_finding()['plan'], 'tui-restart')

    def test_owner_capabilities_refusing_connect_is_evidence_but_not_for_a_non_owner(self):
        self.blocked(connection='disconnected', health='ok', fault='')
        self.client.caps = {'console.connect': {'available': False, 'reason': {'code': 'unavailable'}}}
        self.assertEqual(self.state_finding()['plan'], 'connect-sync')           # non-owner: capabilities not asked
        self.assertNotIn('capabilities', [op for op, _ in self.client.calls])
        self.client.is_owner = True
        finding = self.state_finding()
        self.assertEqual(finding['plan'], 'tui-restart')
        self.assertIn('capabilities: console.connect unavailable', finding['observed'])

    def test_vga_fault_alone_implies_the_block(self):
        self.blocked()
        self.client.messages = ['older lines only']
        self.assertEqual(self.state_finding()['plan'], 'tui-restart')

    def test_guard_on_disk_is_owner_only_not_a_restart(self):
        self.blocked()
        self.client.messages = [UNRESOLVED]
        self.guard()
        facts, findings = self.findings()
        self.assertNotEqual(self.by(findings, 'tui-state')['plan'], 'tui-restart')
        self.assertEqual(cli.primary(findings)['plan'], 'quarantine-procedure')

    def test_live_session_with_the_block_is_never_a_restart(self):
        self.blocked(connection='connected', mode='bridge', health='ok', fault='')
        self.client.messages = [UNRESOLVED]
        finding = self.state_finding()
        self.assertEqual((finding['plan'], finding['kind']), ('agent', 'guest-unresolved-live'))
        self.assertIn('graceful STOP', finding['observed'])

    def test_refused_connect_names_the_restart(self):
        self.tui(connection='disconnected', mode='unknown')
        self.client.refuse = {'console.command.connect': 'Guest state unresolved; read-only observation only'}
        worker, asked, run = RecoverTests.recover(self, 'connect-sync')
        with self.assertRaisesRegex(cli.DoctorError, 'plan tui-restart'):
            run()

    def herdr_run(self, *, pane_shell=True, new_instance=True):
        """Fake herdr: pane p1 runs the TUI (pid 42) until app.quit, then a shell; `pane run` starts a new instance."""
        self.herdr_calls = []

        def run(argv, **kw):
            self.herdr_calls.append(argv)
            if argv[1:3] == ['pane', 'list']:
                result = {'panes': [{'pane_id': 'p0'}, {'pane_id': 'p1'}]}
            elif argv[1:3] == ['pane', 'process-info']:
                if argv[-1] == 'p0':
                    result = {'process_info': {'foreground_processes': [{'pid': 7, 'name': 'bash', 'argv': ['/bin/bash']}]}}
                elif self.instances and self.instances[0]['instance'] == 'abc123':
                    result = {'process_info': {'foreground_processes': [{'pid': 42, 'name': 'python', 'argv': TUI_ARGV,
                                                                         'cwd': '/repo'}]}}
                else:
                    name = 'bash' if pane_shell else 'vim'
                    result = {'process_info': {'foreground_processes': [{'pid': 9, 'name': name, 'argv': [name]}]}}
            elif argv[1:3] == ['pane', 'run']:
                if new_instance:
                    self.instances[:] = [dict(INSTANCE, instance='new456', pid=43)]
                result = {}
            else:
                return fake_git(argv)
            return SimpleNamespace(returncode=0, stdout=json.dumps({'result': result}), stderr='')
        return run

    def restart_env(self, process=None, **herdr):
        self.blocked()
        self.client.messages = [UNRESOLVED]
        env = self.env(process=lambda _pid: process)
        env.run = self.herdr_run(**herdr)
        real = self.client.call

        def call(op, **fields):
            if op == 'action' and fields['name'] == 'app.quit':
                self.instances[:] = [i for i in self.instances if i['instance'] != 'abc123']
            return real(op, **fields)
        self.client.call = call
        return env

    def pane_runs(self):
        return [a for a in self.herdr_calls if a[1:3] == ['pane', 'run']]

    def test_yes_without_a_terminal_never_quits_or_types_into_the_pane(self):
        env = self.restart_env()
        out = io.StringIO()
        with patch('sys.stdin', io.StringIO('')):
            self.assertEqual(cli.main(['recover', '--yes', '--json'], env=env, out=out), 1)
        data = json.loads(out.getvalue())
        self.assertEqual(data['plan'], 'tui-restart')
        self.assertIn('declined', data['error'])
        self.assertNotIn('app.quit', self.client.actions())
        self.assertEqual(self.pane_runs(), [])
        self.assertEqual(self.instances[0]['instance'], 'abc123')

    def test_yes_never_skips_the_relaunch_prompt_after_a_confirmed_quit(self):
        env = self.restart_env()
        facts, client = cli.gather(env)
        worker = cli.Recover(env, client, facts, yes=True, say=lambda _t: None)
        answers = iter(['yes', 'no'])                                # typed: quit yes, relaunch no
        with patch('sys.stdin') as stdin, patch('builtins.input', lambda _p: next(answers)):
            stdin.isatty.return_value = True
            with self.assertRaisesRegex(cli.DoctorError, 'declined: step: relaunch'):
                worker.run('tui-restart')
        self.assertIn('app.quit', self.client.actions())
        self.assertEqual(self.pane_runs(), [])

    def test_restart_tui_flag_is_the_explicit_non_interactive_consent(self):
        env = self.restart_env()
        out = io.StringIO()
        with patch('sys.stdin', io.StringIO('')):
            self.assertEqual(cli.main(['recover', '--yes', '--restart-tui', '--json'], env=env, out=out), 0)
        self.assertEqual(json.loads(out.getvalue())['outcome']['relaunch'], 'running')
        self.assertEqual(len(self.pane_runs()), 1)

    def test_restart_refused_while_the_console_is_busy_or_runs_a_job(self):
        for busy, jobs in ((True, []), (False, [{'job': 'j9', 'action': 'console.connect', 'state': 'running'}])):
            with self.subTest(busy=busy, jobs=jobs):
                env = self.restart_env()
                facts, client = cli.gather(env)
                self.client.busy, self.client.job_views = busy, jobs
                worker = cli.Recover(env, client, facts, restart_tui=True, ask=lambda *_: True, say=lambda _t: None)
                with self.assertRaisesRegex(cli.DoctorError, 'TUI restart refused'):
                    worker.run('tui-restart')
                self.assertEqual(self.client.actions(), [])

    def restart(self, *, answers=None, process=None, **herdr):
        env = self.restart_env(process, **herdr)
        facts, client = cli.gather(env)
        self.assertEqual(cli.primary(cli.classify(facts))['plan'], 'tui-restart')
        asked = []
        worker = cli.Recover(env, client, facts, ask=lambda t, b: asked.append(t) or (answers(t) if answers else True),
                             say=lambda _t: None)
        return worker, asked

    def test_restart_quits_and_relaunches_in_the_tui_pane_with_a_fresh_output(self):
        worker, asked = self.restart()
        outcome = worker.run('tui-restart')
        self.assertEqual((outcome['relaunch'], outcome['pane'], outcome['instance']), ('running', 'p1', 'new456'))
        runs = [a for a in self.herdr_calls if a[1:3] == ['pane', 'run']]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0][:4], ['herdr', 'pane', 'run', 'p1'])
        command = runs[0][4]
        self.assertTrue(command.startswith('cd /repo && /repo/workdir/dashboard/venv/bin/python -B -m src.nand2linux.tools.n2l_console_app'))
        self.assertNotIn('--serial-backend', command)      # removed with D2XX; an older TUI still relaunches
        self.assertIn("'USB-Blaster [USB-0]'", command)
        self.assertRegex(command, r'--output /repo/workdir/console/owner-d2xx-115243-restart-\d{8}-\d{6} ')
        self.assertEqual(self.client.actions(), ['app.quit'])        # no Connect, no Sync, no Disconnect
        self.assertTrue(any('app.quit' in t for t in asked) and any('relaunch' in t for t in asked))

    def test_restart_without_a_pane_prints_the_command(self):
        worker, asked = self.restart(process={'argv': TUI_ARGV, 'cwd': '/repo'})
        worker.tui_pane = lambda _pid: None
        outcome = worker.run('tui-restart')
        self.assertEqual(outcome['relaunch'], 'manual')
        self.assertIn('owner-d2xx-115243-restart-', outcome['command'])
        self.assertFalse([a for a in self.herdr_calls if a[1:3] == ['pane', 'run']])

    def test_restart_never_types_into_a_pane_that_is_not_at_a_shell(self):
        worker, asked = self.restart(pane_shell=False)
        outcome = worker.run('tui-restart')
        self.assertEqual(outcome['relaunch'], 'manual')
        self.assertFalse([a for a in self.herdr_calls if a[1:3] == ['pane', 'run']])

    def test_declined_quit_quits_nothing_and_releases_control(self):
        worker, asked = self.restart(answers=lambda t: 'app.quit' not in t)
        with self.assertRaisesRegex(cli.DoctorError, 'declined'):
            worker.run('tui-restart')
        self.assertEqual(self.client.actions(), ['app.release-control'])

    def test_declined_relaunch_leaves_the_tui_quit(self):
        worker, asked = self.restart(answers=lambda t: 'relaunch' not in t)
        with self.assertRaisesRegex(cli.DoctorError, 'declined'):
            worker.run('tui-restart')
        self.assertFalse([a for a in self.herdr_calls if a[1:3] == ['pane', 'run']])

    def test_tui_that_does_not_exit_is_not_relaunched(self):
        worker, asked = self.restart()
        worker.client.call = FakeClient.call.__get__(self.client)       # app.quit no longer ends the instance
        with self.assertRaisesRegex(cli.DoctorError, 'did not exit'):
            worker.run('tui-restart')
        self.assertFalse([a for a in self.herdr_calls if a[1:3] == ['pane', 'run']])

    def test_restart_refused_with_a_guard_on_disk_or_a_live_session(self):
        worker, asked = self.restart()
        worker.facts['guest_guards'] = [{'path': 'guest-x.json'}]
        with self.assertRaisesRegex(cli.DoctorError, 'owner-only'):
            worker.run('tui-restart')
        worker, asked = self.restart()
        self.client.status.update(connection='connected', mode='live')
        with self.assertRaisesRegex(cli.DoctorError, 'graceful STOP'):
            worker.run('tui-restart')
        self.assertEqual(self.client.actions(), [])

    def test_relaunch_command_forms(self):
        existing = self.root / 'out-restart-x'
        stamp = '20260930-120000'
        (self.root / f'out-restart-{stamp}').mkdir()
        with patch.object(cli.doctor, 'stamp_now', return_value=stamp):
            fresh = cli.relaunch_command({'argv': ['app', f'--output={self.root}/out'], 'cwd': '/c d'}, self.root)
        self.assertEqual(fresh, f"cd '/c d' && app --output={self.root}/out-restart-{stamp}-1")
        self.assertEqual(cli.relaunch_command(None, Path('/repo')), '/repo/bin/n2l_tui')
        self.assertFalse(existing.exists())


class NativeGateTests(Base):
    """Native release never quits a console that is connecting or working, and needs a provable record."""

    def record_starting(self):
        path = self.owners / 'COM7.json'
        path.write_text(json.dumps({'port': 'COM7', 'token': 'ab' * 16, 'state': 'starting; ownership unknown'}))
        return path

    def test_connect_in_progress_is_transient_and_quits_nothing(self):
        self.record_starting()
        self.tui(connection='disconnected', mode='unknown')
        self.client.busy = True
        facts, findings = self.findings()
        finding = self.by(findings, 'native-owner COM7')
        self.assertEqual((finding['status'], finding['plan'], finding['kind']), ('info', 'none', 'native-transient'))
        self.assertNotEqual((cli.primary(findings) or {}).get('plan'), 'native-release')
        with patch('sys.stdin', io.StringIO('')):
            cli.main(['recover', '--yes', '--restart-tui', '--json'], env=self.env(), out=io.StringIO())
        self.assertNotIn('app.quit', self.client.actions())

    def test_native_release_is_planned_only_when_the_tui_agrees(self):
        cases = (  # record, console state (None: no console), expected plan of the native-owner finding
            ('starting', None, 'native-manual'),
            ('starting', {'connection': 'connected', 'mode': 'unknown'}, 'none'),
            ('starting', {'connection': 'disconnected'}, 'native-manual'),
            ('starting', {'connection': 'close-unknown'}, 'native-manual'),
            ('pid', None, 'native-release'),
            ('pid', {'connection': 'connected', 'mode': 'linux'}, 'none'),
            ('pid', {'connection': 'disconnected'}, 'native-release'),
            ('pid', {'connection': 'close-unknown'}, 'native-release'),
            ('pid', 'unattached', 'none'),
        )
        for kind, console, plan in cases:
            with self.subTest(record=kind, console=console):
                self.record_starting() if kind == 'starting' else self.record()
                self.instances, self.client = [], None
                if console == 'unattached':
                    self.instances = [dict(INSTANCE), dict(INSTANCE, instance='other')]   # ambiguous: no state read
                elif console:
                    self.tui(**console)
                findings = self.findings()[1]
                self.assertEqual(self.by(findings, 'native-owner COM7')['plan'], plan)
                self.assertNotEqual(kind == 'starting' and (cli.primary(findings) or {}).get('plan'), 'native-release')

    def test_record_without_a_pid_token_is_owner_only_and_never_quits(self):
        self.record_starting()
        self.tui(connection='close-unknown')
        facts, findings = self.findings()
        self.assertEqual(self.by(findings, 'native-owner COM7')['plan'], 'native-manual')
        self.assertEqual(cli.primary(findings)['plan'], 'native-manual')
        worker = cli.Recover(self.env(), self.client, facts, restart_tui=True, ask=lambda *_: True, say=lambda _t: None)
        with self.assertRaisesRegex(cli.DoctorError, 'no native PID'):
            worker.run('native-release', facts['native_owners'][0])
        self.assertEqual(self.client.actions(), [])
        self.assertNotIn('take-control', [op for op, _ in self.client.calls])

    def test_native_release_needs_an_idle_disconnected_console(self):
        cases = (({'connection': 'connected', 'mode': 'linux'}, False, [], 'connection connected'),
                 ({'connection': 'close-unknown'}, True, [], 'busy True'),
                 ({'connection': 'disconnected'}, False, [{'job': 'j1', 'action': 'console.connect', 'state': 'running'}],
                  "running jobs \\['console.connect'\\]"))
        for status, busy, jobs, why in cases:
            with self.subTest(why=why):
                path = self.record()
                self.tui(**status)
                facts, _ = cli.gather(self.env())
                self.client.busy, self.client.job_views = busy, jobs
                worker = cli.Recover(self.env(), self.client, facts, restart_tui=True, ask=lambda *_: True,
                                     say=lambda _t: None)
                with self.assertRaisesRegex(cli.DoctorError, 'native release refused.*' + why):
                    worker.run('native-release', facts['native_owners'][0])
                self.assertEqual(self.client.actions(), [])
                self.assertTrue(path.exists())

    def test_native_release_quit_is_never_implied_by_yes(self):
        path = self.record()
        self.tui(connection='close-unknown')
        out = io.StringIO()
        with patch('sys.stdin', io.StringIO('')):
            self.assertEqual(cli.main(['recover', '--yes', '--json'], env=self.env(), out=out), 1)
        self.assertEqual(json.loads(out.getvalue())['plan'], 'native-release')
        self.assertNotIn('app.quit', self.client.actions())
        self.assertEqual(self.client.actions(), ['app.release-control'])   # control taken, then handed back
        self.assertTrue(path.exists())

    def test_release_native_refuses_a_running_console_in_facts_or_at_the_move(self):
        path = self.record()
        facts, _ = cli.gather(self.env())
        record = facts['native_owners'][0]
        worker = cli.Recover(self.env(), None, dict(facts, instances=[dict(INSTANCE)]), ask=lambda *_: True,
                             say=lambda _t: None)
        with self.assertRaisesRegex(cli.DoctorError, 'still running'):
            worker.release_native(record)
        worker = cli.Recover(self.env(), None, facts, ask=lambda *_: self.instances.append(dict(INSTANCE)) or True,
                             say=lambda _t: None)
        with self.assertRaisesRegex(cli.DoctorError, 'started since the check'):
            worker.release_native(record)
        self.assertTrue(path.exists())
        self.assertFalse((self.root / 'workdir/console/doctor').exists())

    def test_recorded_start_reaches_the_windows_check(self):
        self.record()
        self.findings()
        self.assertEqual(self.windows_starts, ['1dd4ff901063b62'])


class WindowsCheckTests(unittest.TestCase):
    """The embedded Windows script, run here under fake kernel32 / ftd2xx / winreg: positive evidence only, and the
    D2XX device probe only after the PID is proven gone."""

    def run_check(self, *, handle=0, error=87, exit_ok=True, code=259, times_ok=True, start=0x1dd4ff901063b62,
                  recorded='1dd4ff901063b62', probe='device'):
        import contextlib
        import ctypes
        import types
        opened = []

        class Fn:
            def __init__(self, f):
                self.f, self.restype = f, None

            def __call__(self, *args):
                return self.f(*args)

        def exit_code(_h, ref):
            ref._obj.value = code
            return int(exit_ok)

        def times(_h, created, *_rest):
            created._obj.dwHighDateTime, created._obj.dwLowDateTime = start >> 32, start & 0xffffffff
            return int(times_ok)
        k32 = SimpleNamespace(OpenProcess=Fn(lambda *_: handle), GetExitCodeProcess=exit_code, GetProcessTimes=times,
                              CloseHandle=lambda _h: 1)
        d2xx = SimpleNamespace(FT_OpenEx=lambda serial, _flag, _ref: opened.append(serial.value.decode()) or 0,
                               FT_Close=lambda _h: 0)

        class Key:
            def __init__(self, path):
                self.path = path

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False
        winreg = types.ModuleType('winreg')
        winreg.HKEY_LOCAL_MACHINE = 0
        winreg.OpenKey = lambda root, path: Key(path)
        names = ['VID_0403+PID_6001+FTATQ14WA']
        winreg.EnumKey = lambda _root, i: names[i] if i < len(names) else (_ for _ in ()).throw(OSError('end'))
        winreg.QueryValueEx = lambda _key, name: {'PortName': ('COM7', 1), 'LatencyTimer': (1, 4)}[name]
        out = io.StringIO()
        with patch.dict(sys.modules, {'winreg': winreg}), \
                patch.object(ctypes, 'WinDLL', lambda name, **_: k32 if name == 'kernel32' else d2xx, create=True), \
                patch.object(ctypes, 'get_last_error', lambda: error, create=True), \
                patch.object(sys, 'argv', ['-c', 'COM7', '7264', probe, recorded]), contextlib.redirect_stdout(out):
            exec(compile(cli._WINDOWS_CHECK, '<windows-check>', 'exec'), {'__name__': '__main__'})
        return json.loads(out.getvalue()), opened

    def test_no_such_pid_is_gone_and_only_then_the_device_is_probed(self):
        result, opened = self.run_check(error=87)
        self.assertTrue(result['pid_gone_native'])
        self.assertEqual((result['device'], opened), ({'free': True, 'serial': 'FTATQ14W'}, ['FTATQ14W']))
        self.assertTrue(cli.pid_gone({'pid': 7264, 'start': '1dd4ff901063b62'}, result))

    def test_access_denied_proves_nothing_and_skips_the_probe(self):
        result, opened = self.run_check(error=5)
        self.assertEqual((result['pid'], result['pid_gone_native'], opened),
                         ({'running': None, 'open_error': 5}, False, []))
        self.assertFalse(cli.pid_gone({'pid': 7264, 'start': '1dd4ff901063b62'}, result))

    def test_running_same_process_is_not_gone(self):
        result, opened = self.run_check(handle=5)
        self.assertEqual((result['pid']['running'], result['pid_gone_native'], opened), (True, False, []))

    def test_reused_pid_is_gone(self):
        result, opened = self.run_check(handle=5, start=0x1aaa)
        self.assertTrue(result['pid_gone_native'])
        self.assertEqual(opened, ['FTATQ14W'])
        self.assertTrue(cli.pid_gone({'pid': 7264, 'start': '1dd4ff901063b62'}, result))

    def test_exited_process_with_a_readable_exit_code_is_gone(self):
        result, opened = self.run_check(handle=5, code=0)
        self.assertEqual((result['pid']['running'], result['pid']['exit_code'], result['pid_gone_native']), (False, 0, True))
        self.assertEqual(opened, ['FTATQ14W'])
        self.assertTrue(cli.pid_gone({'pid': 7264, 'start': '1dd4ff901063b62'}, result))

    def test_failed_exit_read_with_the_same_start_is_unknown(self):
        result, opened = self.run_check(handle=5, exit_ok=False, code=0)
        self.assertEqual((result['pid']['exit_code'], result['pid_gone_native'], opened), (None, False, []))
        self.assertFalse(cli.pid_gone({'pid': 7264, 'start': '1dd4ff901063b62'}, result))

    def test_failed_reads_are_unknown(self):
        result, opened = self.run_check(handle=5, exit_ok=False, times_ok=False, start=0x1aaa)
        self.assertEqual(result['pid'], {'running': None, 'exit_code': None, 'start': None})
        self.assertEqual((result['pid_gone_native'], opened), (False, []))
        self.assertFalse(cli.pid_gone({'pid': 7264, 'start': '1dd4ff901063b62'}, result))

    def test_latency_only_without_a_pid(self):
        result, opened = self.run_check(probe='none')
        self.assertEqual((result['latency_ms'], result['serial'], opened), (1, 'FTATQ14WA', []))


class WriteFreeTests(Base):
    def files(self):
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob('*'))

    def test_diagnose_writes_nothing_and_save_writes_the_report(self):
        self.tui(connection='closed', health='faulted', fault='frame decode failed: payload CRC mismatch')
        self.record()
        before = self.files()
        cli.main(['diagnose'], env=self.env(), out=io.StringIO())
        cli.main(['diagnose', '--json'], env=self.env(), out=io.StringIO())
        self.assertEqual(self.files(), before)
        cli.main(['diagnose', '--save'], env=self.env(), out=io.StringIO())
        saved = [f for f in self.files() if f not in before]
        self.assertEqual(sorted(Path(f).name for f in saved if '.' in Path(f).name), ['SUMMARY.txt', 'diagnose.json'])
        data = json.loads(next(self.root.glob('workdir/console/doctor/*/diagnose.json')).read_text())
        self.assertEqual(data['recommended']['plan'], 'native-release')

    def test_memory_client_keeps_the_attachment_in_memory(self):
        from src.nand2linux.tools import n2l_console_cli, n2l_console_control
        requests = []

        def rpc(socket, request, timeout=5):
            requests.append((socket, dict(request)))
            if request['op'] == 'attach':
                return {'ok': True, 'result': {'session': 's' * 64, 'instance': 'abc123', 'generation': 1, 'next_id': 1}}
            return {'ok': True, 'result': {'generation': 2} if request['op'] == 'take-control' else {}}

        def no_file(*_a, **_k):
            raise AssertionError('the Doctor wrote a session file')
        with patch.object(n2l_console_control, 'rpc', rpc), \
                patch.object(n2l_console_control, 'discover', lambda: [dict(INSTANCE)]), \
                patch.object(n2l_console_cli, 'save_session', no_file):
            client = cli.Env._client('abc123')
            self.assertIsInstance(client, cli.MemoryClient)
            client.call('state')
            client.call('take-control', mode='cli')
            client.call('state')
        ops = [(r['op'], r.get('id'), r.get('session'), r.get('generation')) for _, r in requests]
        self.assertEqual(ops, [('attach', 1, None, None), ('state', 1, 's' * 64, 1), ('take-control', 2, 's' * 64, 1),
                               ('state', 3, 's' * 64, 2)])
        self.assertTrue(all(s == '/x.sock' and 'socket' not in r and 'next_id' not in r for s, r in requests))


class AgentTests(Base):
    def test_dry_run_writes_a_file_bundle_and_the_herdr_plan(self):
        self.record()
        out = io.StringIO()
        self.assertEqual(cli.main(['agent', 'claude', '--dry-run', '--json'], env=self.env(), out=out), 0)
        result = json.loads(out.getvalue())
        bundle = json.loads(Path(result['bundle']).read_text())
        self.assertEqual((bundle['schema'], bundle['source'], bundle['status']['connection']),
                         (1, 'bin/n2l_doctor agent', 'no console running'))
        self.assertEqual(bundle['doctor_cli']['recommended']['plan'], 'native-release')
        self.assertNotIn('ab' * 16, Path(result['bundle']).read_text())
        self.assertTrue(Path(result['summary']).is_file())
        start = result['plan'][2]
        self.assertEqual(start[:3], ['herdr', 'agent', 'start'])
        self.assertIn('claude-fable-5-1', start)
        self.assertIn('bin/n2l_doctor', result['plan'][3][4])

    def test_launch_runs_the_shared_plan_with_the_fake_run(self):
        self.tui()
        calls = []
        panes = iter([{'result': {'panes': []}}, {'result': {'panes': [{'pane_id': 'p1', 'tab_id': 't1', 'cwd': str(self.root)}]}}])

        def run(argv, **kw):
            calls.append(argv)
            if argv[:2] == ['git', '-C']:
                return fake_git(argv)
            if argv[1:3] == ['workspace', 'list']:
                return SimpleNamespace(returncode=0, stdout=json.dumps({'result': {'workspaces': [{'label': 'nand2anything', 'workspace_id': 'w1'}]}}), stderr='')
            if argv[1:3] == ['pane', 'list']:
                return SimpleNamespace(returncode=0, stdout=json.dumps(next(panes)), stderr='')
            if argv[1:3] == ['pane', 'process-info']:
                info = {'result': {'process_info': {'foreground_processes': [{'pid': 9, 'name': 'bash'}]}}}
                return SimpleNamespace(returncode=0, stdout=json.dumps(info), stderr='')
            return SimpleNamespace(returncode=0, stdout=json.dumps({'result': {'tab_id': 't1'}}), stderr='')
        env = self.env()
        env.run = run
        out = io.StringIO()
        self.assertEqual(cli.main(['agent'], env=env, out=out), 0)
        herdr = [c[1:3] for c in calls if c[0] == 'herdr']
        self.assertEqual(herdr, [['workspace', 'list'], ['pane', 'list'], ['tab', 'create'], ['pane', 'list'],
                                 ['pane', 'process-info'], ['agent', 'start'], ['agent', 'prompt']])
        self.assertIn('--yolo', next(c for c in calls if c[1:3] == ['agent', 'start']))
        self.assertIn('agent doctor-', out.getvalue())


if __name__ == '__main__':
    unittest.main()
