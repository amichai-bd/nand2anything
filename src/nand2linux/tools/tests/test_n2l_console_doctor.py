"""Console Doctor: bundle content and redaction on fake states, the prompt, the exact herdr argv lists for
both harnesses, and `launch` against a recording fake `run` (success, a failing step). Nothing here spawns
a process, touches a port or writes outside a private temporary directory below workdir/."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from src.nand2linux.tools import n2l_console_doctor as doctor   # noqa: E402
from src.nand2linux.tools import n2l_console_pipeline as pipeline   # noqa: E402


def fake_controller(root, *, connection='connected', mode='linux', health='ok', fault=None, port='COM7', with_session=True):
    status = SimpleNamespace(connection=connection, mode=mode, health=health, fault=fault, port=port, baud=115200)
    model = SimpleNamespace(status=status, log=[f'line {i}' for i in range(80)], output=['$ ls', 'a', 'b'],
                            sample_state='stale: disconnected', sample_time='never', frame_updates=3)
    session = None
    if with_session:
        out = root / 'session-0000'
        out.mkdir(parents=True, exist_ok=True)
        session = SimpleNamespace(rx=SimpleNamespace(name=str(out / 'rx.raw')), tx=SimpleNamespace(name=str(out / 'tx.raw')),
                                  ev=SimpleNamespace(name=str(out / 'events.jsonl')), passive_only=False)
    return SimpleNamespace(model=model, session=session, busy=False, live_blocked=False, console_input='persistent-v1',
                           live_controls=None, bridge_present=False, prompt_noise=True,
                           bridge_info={'version': 1, 'token': 'deadbeef'}, port=port, output=str(root), session_output=root / 'session-0000')


def fake_git(argv, **kw):
    text = {'--abbrev-ref': 'console-doctor\n', '--show-toplevel': '/repo\n', '--porcelain': '', 'HEAD': 'abc123\n'}
    key = next((k for k in text if k in argv), None)   # the branch query also names HEAD; its flag is checked first
    return SimpleNamespace(returncode=0, stdout=text.get(key, ''), stderr='')


class BundleTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'workdir', prefix='test-doctor-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.owners = self.root / 'owners'
        self.owners.mkdir()
        self.history = pipeline.History(self.root / 'pipeline.json')
        self.history.record('fpga', 0.4, True, 'USB-Blaster: 10M50DA (0x031050DD)', cable='USB-Blaster')
        self.history.record('programmed', 38.0, True, 'n2l_de10_lite.sof programmed')

    def records(self, port='COM7'):
        from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
        guard = GuestQuarantine(self.owners, port)
        guard.path.write_text(json.dumps({'schema': 1, 'port': port, 'operation': 'workbench-v2', 'owner': 'd94e7c23',
                                          'native_identity': '1234:5:abc', 'native_token': 'ff' * 16, 'attempt': '00' * 16,
                                          'evidence': {'rx': '/x/rx.raw'}}))
        (self.owners / f'{port}.json').write_text(json.dumps({'port': port, 'token': 'aa' * 16, 'native_pid_start_token': '1:2:t', 'state': 'open'}))
        return guard.path

    def bundle(self, controller, settings=None):
        settings = settings or {'port': 'COM7', 'sdk_manifest': '', 'boot_dir': '', 'console_input': 'persistent-v1',
                                'doctor_harness': 'codex', 'api_token': 'nope'}
        return doctor.bundle(controller, SimpleNamespace(manifest=None, remote=None, message='m'), settings, self.root,
                             history=self.history, sof={'path': '/w/n2l_de10_lite.sof', 'name': 'n2l_de10_lite.sof', 'mtime': 1_799_999_000,
                                  'stale': True, 'detail': 'STALE: 1 of 3'},
                             owners_dir=self.owners, run=fake_git, now=1_800_000_000)

    def test_bundle_carries_every_chip_status_evidence_records_and_redacts_tokens(self):
        guard_path = self.records()
        data = self.bundle(fake_controller(self.root, health='faulted', fault='live lease uncertain: writes stopped'))
        self.assertEqual(data['schema'], doctor.SCHEMA)
        self.assertEqual([c['key'] for c in data['chips']], list(pipeline.ORDER))
        self.assertTrue(all({'key', 'state', 'label', 'detail', 'source', 'action'} <= set(c) for c in data['chips']))
        self.assertEqual((data['status']['connection'], data['status']['health'], data['status']['fault']),
                         ('connected', 'faulted', 'live lease uncertain: writes stopped'))
        self.assertEqual((data['bridge']['present'], data['bridge']['prompt_noise'], data['bridge']['info']),
                         (False, True, {'version': 1, 'token': doctor.REDACTED}))
        self.assertEqual(data['evidence']['events'], str(self.root / 'session-0000/events.jsonl'))
        guard = data['records']['guest_guard']
        self.assertEqual((guard['path'], guard['exists']), (str(guard_path), True))
        self.assertEqual((guard['content']['native_token'], guard['content']['native_identity'], guard['content']['operation']),
                         (doctor.REDACTED, doctor.REDACTED, 'workbench-v2'))
        native = data['records']['native_owner']['content']
        self.assertEqual((native['token'], native['native_pid_start_token'], native['state']), (doctor.REDACTED, doctor.REDACTED, 'open'))
        self.assertEqual(data['settings']['api_token'], doctor.REDACTED)
        self.assertEqual(data['settings']['doctor_harness'], 'codex')
        self.assertEqual(data['repo']['branch'], 'console-doctor')
        self.assertEqual(data['quartus']['sof']['detail'], 'STALE: 1 of 3')
        self.assertEqual(data['quartus']['last']['programmed']['detail'], 'n2l_de10_lite.sof programmed')
        self.assertEqual({e['step'] for e in data['history']}, {'fpga', 'programmed'})
        self.assertEqual(len(data['transcript']), doctor.TRANSCRIPT_LINES)
        self.assertEqual(data['transcript'][-1], 'line 79')
        text = json.dumps(data)
        for secret in ('deadbeef', 'ff' * 16, 'aa' * 16, '1234:5:abc', '1:2:t'):
            self.assertNotIn(secret, text)

    def test_bundle_without_a_session_or_records_names_missing_records_and_derives_paths(self):
        data = self.bundle(fake_controller(self.root, connection='disconnected', mode='unknown', with_session=False))
        self.assertEqual(data['records']['guest_guard']['exists'], False)
        self.assertEqual(data['records']['native_owner']['exists'], False)
        self.assertEqual(data['evidence']['rx'], str(self.root / 'session-0000/rx.raw'))
        self.assertEqual(data['status']['passive_only'], False)

    def test_write_bundle_and_summary_list_every_chip_fault_records_settings_and_paths(self):
        self.records()
        data = self.bundle(fake_controller(self.root, health='faulted', fault='boom'))
        paths = doctor.write_bundle(data, self.root, stamp='20260923-120000')
        self.assertEqual(paths['dir'], str(self.root / 'workdir/console/doctor/20260923-120000'))
        loaded = json.loads(Path(paths['bundle']).read_text())
        self.assertEqual(loaded['schema'], 1)
        text = Path(paths['summary']).read_text()
        for c in data['chips']:
            self.assertIn(f"{c['key']} — {c['detail']}", text)
        self.assertTrue(any(line[:1] in '✔✘?…' and ' fpga — ' in line for line in text.splitlines()))
        self.assertIn('fault: boom', text)
        self.assertIn('guest_guard: PRESENT', text)
        self.assertIn('doctor_harness: codex', text)
        self.assertIn(f"events: {self.root / 'session-0000/events.jsonl'}", text)
        self.assertNotIn('ff' * 16, text)
        with self.assertRaises(FileExistsError):
            doctor.write_bundle(data, self.root, stamp='20260923-120000')   # a stamp is never overwritten


class LazyRunnerTests(unittest.TestCase):
    def test_a_patch_of_subprocess_run_reaches_every_default_runner(self):
        """`run=None` is bound at call time (not as a default argument), so patching subprocess.run keeps
        repo_facts, workspace_id and launch from spawning anything."""
        from unittest.mock import patch
        calls = []
        def fake(argv, **kw):
            calls.append(argv); return SimpleNamespace(returncode=0, stdout='', stderr='')
        with patch.object(doctor.subprocess, 'run', fake):
            facts = doctor.repo_facts('/r')
            with self.assertRaises(ValueError):
                doctor.workspace_id()
            with self.assertRaises(ValueError):
                doctor.launch(doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'P'))
        self.assertEqual((facts['head'], facts['dirty']), ('unknown', False))
        self.assertEqual([c[:2] for c in calls][:5], [['git', '-C']] * 4 + [['herdr', 'workspace']])


class PromptAndPlanTests(unittest.TestCase):
    def test_prompt_names_bundle_skill_and_the_authority_rule_verbatim(self):
        text = doctor.prompt('/r/workdir/console/doctor/S/bundle.json', '/r/.agents/skills/console-doctor/SKILL.md')
        self.assertIn('/r/workdir/console/doctor/S/bundle.json', text)
        self.assertIn('/r/.agents/skills/console-doctor/SKILL.md', text)
        self.assertIn(doctor.AUTHORITY_RULE, text)
        self.assertIn('numbered multiple-choice question', doctor.AUTHORITY_RULE)
        self.assertIn('Never assume a default', doctor.AUTHORITY_RULE)

    def test_launch_plan_matches_the_herdr_orchestration_launch_lines(self):
        codex = doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'PROMPT')
        self.assertEqual(codex[0], ['herdr', 'tab', 'create', '--workspace', 'w4', '--cwd', '/r', '--label', 'doctor-20260923-120000'])
        self.assertEqual(codex[1], ['herdr', 'pane', 'list', '--workspace', 'w4'])
        self.assertEqual(codex[2], ['herdr', 'agent', 'start', 'doctor-20260923-120000', '--kind', 'codex', '--pane', '<pane>', '--timeout', '30000', '--', '--yolo'])
        self.assertEqual(codex[3], ['herdr', 'agent', 'prompt', 'doctor-20260923-120000', 'PROMPT'])
        claude = doctor.launch_plan('w4', '/r', '20260923-120000', 'claude', 'PROMPT')
        self.assertEqual(claude[2], ['herdr', 'agent', 'start', 'doctor-20260923-120000', '--kind', 'claude', '--pane', '<pane>', '--timeout', '30000',
                                     '--', '--model', 'claude-fable-5-1', '--permission-mode', 'auto'])
        self.assertNotIn('--yolo', claude[2])
        with self.assertRaisesRegex(ValueError, 'doctor_harness'):
            doctor.launch_plan('w4', '/r', '20260923-120000', 'gemini')
        skill = (ROOT / '.agents/skills/herdr-orchestration/SKILL.md').read_text()
        self.assertIn('--kind codex --pane <pane-id> --timeout 30000 -- --yolo', skill)
        self.assertIn('--kind claude --pane <pane-id> --timeout 30000 -- --model claude-fable-5-1 --permission-mode auto', skill)
        manual = doctor.manual_command(codex)
        self.assertIn('herdr tab create --workspace w4 --cwd /r --label doctor-20260923-120000', manual)
        self.assertIn('--pane <pane> --timeout 30000 -- --yolo', manual)
        self.assertNotIn('PROMPT', manual)

    def test_workspace_id_prefers_the_focused_workspace_with_the_label(self):
        reply = {'result': {'workspaces': [{'label': 'nand2anything', 'workspace_id': 'w5', 'focused': False},
                                           {'label': 'nand2anything', 'workspace_id': 'w4', 'focused': True},
                                           {'label': 'other', 'workspace_id': 'w1', 'focused': False}]}}
        calls = []
        def run(argv, **kw):
            calls.append(argv); return SimpleNamespace(returncode=0, stdout=json.dumps(reply), stderr='')
        self.assertEqual(doctor.workspace_id(run=run), 'w4')
        self.assertEqual(calls, [['herdr', 'workspace', 'list']])
        with self.assertRaisesRegex(ValueError, 'no Herdr workspace labelled'):
            doctor.workspace_id(run=run, label='missing')
        with self.assertRaisesRegex(ValueError, 'exited 3'):
            doctor.workspace_id(run=lambda *a, **k: SimpleNamespace(returncode=3, stdout='', stderr='no server'))
        def missing(*a, **k):
            raise OSError('herdr not found')
        with self.assertRaisesRegex(ValueError, 'herdr not found'):
            doctor.workspace_id(run=missing)


class FakeClock:
    """`sleep` advances `now`; the launch's bounded wait never sleeps for real."""

    def __init__(self):
        self.now, self.slept = 0.0, []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def __call__(self):
        return self.now


class LaunchTests(unittest.TestCase):
    PANE_INFO = {'shell': {'result': {'process_info': {'foreground_processes': [{'pid': 7, 'name': 'bash'}]}}},
                 'busy': {'result': {'process_info': {'foreground_processes': [{'pid': 8, 'name': 'starship'}]}}}}

    def fake_run(self, fail_at=None, tab_id_in_reply=True, pane_states=('shell',), start_busy=0, close_fails=False):
        """herdr stand-in. `pane_states` are the successive process-info answers (the last one repeats);
        `start_busy` agent starts answer agent_pane_busy before one succeeds."""
        calls, states, busy = [], list(pane_states), [start_busy]
        panes_before = {'result': {'panes': [{'pane_id': 'w4:p1', 'tab_id': 'w4:t1', 'cwd': '/r'}]}}
        panes_after = {'result': {'panes': [{'pane_id': 'w4:p1', 'tab_id': 'w4:t1', 'cwd': '/r'},
                                            {'pane_id': 'w4:p9', 'tab_id': 'w4:t9', 'cwd': '/r'}]}}
        def run(argv, **kw):
            calls.append(list(argv))
            self.assertTrue(kw.get('capture_output') and kw.get('text'))
            if fail_at is not None and argv[:3] == fail_at:
                return SimpleNamespace(returncode=1, stdout='', stderr='pane not at a shell prompt')
            if argv[:3] == ['herdr', 'pane', 'list']:
                return SimpleNamespace(returncode=0, stdout=json.dumps(panes_before if len(calls) == 1 else panes_after), stderr='')
            if argv[:3] == ['herdr', 'tab', 'create']:
                body = {'result': {'tab': {'tab_id': 'w4:t9', 'label': argv[-1]}}} if tab_id_in_reply else {'result': {}}
                return SimpleNamespace(returncode=0, stdout=json.dumps(body), stderr='')
            if argv[:3] == ['herdr', 'pane', 'process-info']:
                state = states.pop(0) if len(states) > 1 else states[0]
                return SimpleNamespace(returncode=0, stdout=json.dumps(self.PANE_INFO[state]), stderr='')
            if argv[:3] == ['herdr', 'agent', 'start'] and busy[0]:
                busy[0] -= 1
                return SimpleNamespace(returncode=1, stdout='', stderr='agent_pane_busy: target pane w4:p9 is not an available shell')
            if argv[:3] == ['herdr', 'tab', 'close'] and close_fails:
                return SimpleNamespace(returncode=1, stdout='', stderr='tab_not_found')
            return SimpleNamespace(returncode=0, stdout='{"result":{}}', stderr='')
        return run, calls

    @staticmethod
    def steps(calls):
        return [c[:3] for c in calls]

    def test_launch_runs_the_plan_in_order_and_fills_in_the_new_pane(self):
        run, calls = self.fake_run()
        plan = doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'PROMPT')
        result = doctor.launch(plan, run=run)
        self.assertEqual(result, {'tab_id': 'w4:t9', 'pane_id': 'w4:p9', 'agent': 'doctor-20260923-120000', 'label': 'doctor-20260923-120000'})
        self.assertEqual([c[:3] for c in calls], [['herdr', 'pane', 'list'], ['herdr', 'tab', 'create'], ['herdr', 'pane', 'list'],
                                                  ['herdr', 'pane', 'process-info'], ['herdr', 'agent', 'start'], ['herdr', 'agent', 'prompt']])
        self.assertEqual(calls[3], ['herdr', 'pane', 'process-info', '--pane', 'w4:p9'])
        self.assertEqual(calls[4], ['herdr', 'agent', 'start', 'doctor-20260923-120000', '--kind', 'codex', '--pane', 'w4:p9', '--timeout', '30000', '--', '--yolo'])
        self.assertEqual(calls[5], ['herdr', 'agent', 'prompt', 'doctor-20260923-120000', 'PROMPT'])
        self.assertEqual(plan[2][7], '<pane>')   # the plan itself is not mutated

    def test_launch_finds_the_pane_by_cwd_when_the_create_reply_carries_no_tab_id(self):
        run, calls = self.fake_run(tab_id_in_reply=False)
        result = doctor.launch(doctor.launch_plan('w4', '/r', '20260923-120000', 'claude', 'P'), run=run)
        self.assertEqual((result['pane_id'], result['tab_id']), ('w4:p9', 'w4:t9'))
        self.assertEqual(calls[4][-4:], ['--model', 'claude-fable-5-1', '--permission-mode', 'auto'])

    def test_a_pane_busy_once_then_ready_is_waited_for_and_the_agent_starts(self):
        """The observed failure: right after `tab create` the pane still runs its shell startup, and `agent start`
        answers agent_pane_busy. The launch polls process-info until the foreground is a shell and retries a busy
        start, both within one bounded wait; no tab is closed."""
        clock = FakeClock()
        run, calls = self.fake_run(pane_states=('busy', 'shell'), start_busy=1)
        result = doctor.launch(doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'P'), run=run,
                               sleep=clock.sleep, clock=clock)
        self.assertEqual(result['pane_id'], 'w4:p9')
        self.assertEqual([c[:3] for c in calls][3:], [['herdr', 'pane', 'process-info'], ['herdr', 'pane', 'process-info'],
                                                      ['herdr', 'agent', 'start'], ['herdr', 'agent', 'start'],
                                                      ['herdr', 'agent', 'prompt']])
        self.assertNotIn(['herdr', 'tab', 'close'], [c[:3] for c in calls])
        self.assertEqual(clock.slept, [doctor.PANE_POLL_SECONDS] * 2)

    def test_a_pane_that_never_becomes_ready_closes_the_created_tab_with_one_line(self):
        clock = FakeClock()
        run, calls = self.fake_run(pane_states=('busy',))
        plan = doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'P')
        with self.assertRaises(doctor.LaunchError) as caught:
            doctor.launch(plan, run=run, sleep=clock.sleep, clock=clock)
        text = str(caught.exception)
        self.assertNotIn('\n', text)
        self.assertIn(f'pane w4:p9 is not an available shell after {doctor.PANE_READY_SECONDS:g} s', text)
        self.assertIn('tab w4:t9 (label doctor-20260923-120000) closed', text)
        self.assertEqual(calls[-1], ['herdr', 'tab', 'close', 'w4:t9'])
        self.assertNotIn(['herdr', 'agent', 'start'], [c[:3] for c in calls])
        self.assertLessEqual(clock.now, doctor.PANE_READY_SECONDS + doctor.PANE_POLL_SECONDS)   # bounded
        self.assertEqual((caught.exception.tab_id, caught.exception.pane_id), (None, None))      # nothing left to reuse
        self.assertIn('herdr tab create --workspace w4', doctor.manual_command(plan, caught.exception.pane_id))
        # A pane that stays agent_pane_busy past the same deadline also ends with the tab closed.
        clock = FakeClock()
        run, calls = self.fake_run(start_busy=10**6)
        with self.assertRaisesRegex(doctor.LaunchError, 'agent_pane_busy.*; tab w4:t9 .* closed'):
            doctor.launch(plan, run=run, sleep=clock.sleep, clock=clock)
        self.assertEqual(calls[-1], ['herdr', 'tab', 'close', 'w4:t9'])

    def test_a_failed_close_names_the_tab_and_pane_for_reuse(self):
        run, calls = self.fake_run(fail_at=['herdr', 'agent', 'prompt'], close_fails=True)
        with self.assertRaises(doctor.LaunchError) as caught:
            doctor.launch(doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'P'), run=run)
        self.assertIn('herdr tab close exited 1: tab_not_found: tab w4:t9 pane w4:p9 (label doctor-20260923-120000) '
                      'already exist — reuse or close them', str(caught.exception))
        self.assertEqual((caught.exception.tab_id, caught.exception.pane_id), ('w4:t9', 'w4:p9'))

    def test_agent_name_follows_the_herdr_rule(self):
        """herdr's invalid_agent_name rule: a lowercase letter first, then lowercase letters, digits, '-' or '_',
        1-32 characters. The stamp is UTC YYYYMMDD-HHMMSS, so the name never carries the uppercase T/Z that
        broke the first manual run; the suffixed same-second stamp still fits."""
        self.assertEqual(doctor.AGENT_NAME_RE.pattern, r'^[a-z][a-z0-9_-]{0,31}$')
        stamp = doctor.stamp_now(1_800_000_000)
        self.assertRegex(stamp, r'^\d{8}-\d{6}$')
        self.assertEqual(doctor.agent_name(stamp), 'doctor-' + stamp)
        self.assertEqual(doctor.agent_name(stamp + '-3'), 'doctor-' + stamp + '-3')
        for bad in ('20260923T044807Z', 'x' * 30, 'a b', 'Ab', 'é'):
            with self.assertRaisesRegex(ValueError, 'herdr rule'):
                doctor.agent_name(bad)
        with self.assertRaisesRegex(ValueError, 'herdr rule'):
            doctor.launch_plan('w4', '/r', '20260923T044807Z', 'codex', 'P')

    def test_launch_stops_at_the_first_failing_step_with_one_line(self):
        run, calls = self.fake_run(fail_at=['herdr', 'agent', 'start'])
        clock = FakeClock()
        plan = doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'P')
        with self.assertRaises(doctor.LaunchError) as caught:
            doctor.launch(plan, run=run, sleep=clock.sleep, clock=clock)
        text = str(caught.exception)
        self.assertIn('herdr agent start exited 1: pane not at a shell prompt; tab w4:t9 (label doctor-20260923-120000) closed', text)
        self.assertEqual(self.steps(calls)[4:], [['herdr', 'agent', 'start'], ['herdr', 'tab', 'close']])   # no retry, no prompt
        self.assertEqual((caught.exception.tab_id, caught.exception.pane_id), (None, None))
        # Only when the close itself fails does the error name the tab and pane, and the manual line reuses the pane.
        run, calls = self.fake_run(fail_at=['herdr', 'agent', 'start'], close_fails=True)
        with self.assertRaises(doctor.LaunchError) as caught:
            doctor.launch(plan, run=run, sleep=clock.sleep, clock=clock)
        text = str(caught.exception)
        self.assertIn('herdr tab close exited 1: tab_not_found: tab w4:t9 pane w4:p9 (label doctor-20260923-120000) already exist', text)
        self.assertEqual((caught.exception.tab_id, caught.exception.pane_id), ('w4:t9', 'w4:p9'))
        manual = doctor.manual_command(plan, caught.exception.pane_id)
        self.assertNotIn('tab create', manual)   # the tab exists: only the start and prompt remain, with the real pane
        self.assertIn('herdr agent start doctor-20260923-120000 --kind codex --pane w4:p9 --timeout 30000 -- --yolo', manual)
        run, calls = self.fake_run(fail_at=['herdr', 'tab', 'create'])
        with self.assertRaises(doctor.LaunchError) as caught:
            doctor.launch(plan, run=run)
        self.assertEqual((caught.exception.tab_id, caught.exception.pane_id), (None, None))
        self.assertNotIn(['herdr', 'tab', 'close'], self.steps(calls))    # nothing was created, nothing to close
        def absent(argv, **kw):
            raise FileNotFoundError('herdr')
        with self.assertRaisesRegex(ValueError, 'herdr pane list failed'):
            doctor.launch(doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'P'), run=absent)
        def timeout(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 120)
        with self.assertRaisesRegex(ValueError, 'timed out'):
            doctor.launch(doctor.launch_plan('w4', '/r', '20260923-120000', 'codex', 'P'), run=timeout)


def ownership(status, record=None, check=None, guards=()):
    """The probe result the Script Doctor's ownership stage reads: `bin/n2l_doctor`'s own classify() over facts
    in which this TUI (instance `me`) is the one running console."""
    from src.nand2linux.tools import n2l_console_doctor_cli as cli
    facts = {'instances': [{'instance': 'me', 'pid': 1, 'checkout': '/r'}], 'discover_error': None, 'tui_error': None,
             'tui': {'instance': 'me', 'pid': 1, 'checkout': '/r', 'status': dict(status), 'busy': False, 'control': {},
                     'pipeline': [], 'files_child': None, 'view': None, 'memory_block': [], 'active_jobs': []},
             'native_owners': [record] if record else [], 'guest_guards': list(guards),
             'windows': {record['port']: check} if record else {}, 'events': None}
    return {'findings': cli.classify(facts), 'facts': facts}


def healthy():
    status = {'connection': 'connected', 'mode': 'bridge', 'health': 'ok', 'fault': None, 'port': 'COM7', 'baud': 2000000}
    return {'status': status, 'busy': False, 'live_blocked': False, 'passive_only': False, 'prompt_noise': False,
            'bridge_present': True, 'bridge_info': {'version': 1}, 'screen_live': True,
            'fpga': {'ok': True, 'detail': 'USB-Blaster [1-1]: 10M50DA', 'when': 50},
            'programmed': {'ok': True, 'detail': 'n2l_de10_lite.sof programmed', 'when': 200},
            'sof': {'path': '/w/n2l_de10_lite.sof', 'name': 'n2l_de10_lite.sof', 'mtime': 100, 'stale': False, 'detail': 'fresh'},
            'boot_stale': False, 'monitor_ready': False, 'ownership': None, 'payload': None}


class FakeIO:
    """Run's io over a mutable fake state: each succeeded action applies its `effects` entry to the state."""

    def __init__(self, facts, effects=None, outcomes=None):
        self.facts, self.effects, self.outcomes = facts, effects or {}, outcomes or {}
        self.started, self.asked, self.cancelled = [], [], []

    def observe(self):
        return json.loads(json.dumps(self.facts))

    def start(self, name, args):
        self.started.append(name)
        return {'name': name, 'args': args}

    def poll(self, handle):
        state = self.outcomes.get(handle['name'], 'succeeded')
        if state == 'succeeded' and handle['name'] in self.effects:
            self.effects[handle['name']](self.facts)
        return state, '' if state == 'succeeded' else 'job ' + state

    def cancel(self, handle):
        self.cancelled.append(handle['name'])

    def ask(self, question):
        self.asked.append(question['action'])


def probe_ok(f):
    f['ownership'] = ownership(f['status'])


def drive(run, io, answers=(), limit=200):
    answers, given = list(answers), []
    for _ in range(limit):
        if run.done:
            break
        if run.phase == 'asking':
            choice = answers.pop(0)
            given.append((run.question['action'], choice))
            run.answer(choice, io)
        else:
            run.step(io)
    assert run.done, 'the run did not finish'
    return given


class ScriptDoctorTests(unittest.TestCase):
    def setUp(self):
        from src.nand2linux.tools import n2l_console_script_doctor as sd
        self.sd = sd

    def results(self, run):
        return {st['key']: st['result'] for st in run.stages}

    def assertNoBoardWithoutYes(self, io, given):
        board = [a for a in io.started if self.sd.ACTIONS[a][0] == 'board']
        self.assertEqual(board, [a for a, choice in given if choice == 'yes'])

    def test_healthy_console_passes_every_stage_without_a_question(self):
        io = FakeIO(healthy(), {'probe-ownership': probe_ok})
        run = self.sd.Run()
        drive(run, io)
        self.assertEqual([st['key'] for st in run.stages], ['ownership', 'fpga', 'sof', 'programmed', 'uart', 'linux', 'shell', 'vga'])
        self.assertEqual(set(self.results(run).values()), {'pass'})
        self.assertEqual((io.started, io.asked), (['probe-ownership'], []))
        self.assertEqual(run.outcome, {'result': 'healthy', 'stage': None})

    def test_stale_sof_asks_synth_yes_runs_it_and_stop_leaves_later_stages_pending(self):
        facts = healthy()
        facts['sof']['stale'], facts['sof']['detail'] = True, 'STALE: 1 of 3 recorded sources changed'
        facts['status']['mode'], facts['screen_live'] = 'linux', False
        def synth(f):
            f['sof'].update(stale=False, detail='fresh', mtime=300)
        def disconnect(f):
            f['status'].update(connection='disconnected', mode='unknown')
        io = FakeIO(facts, {'probe-ownership': probe_ok, 'synth': synth, 'disconnect': disconnect})
        run = self.sd.Run()
        given = drive(run, io, ['yes', 'stop'])
        self.assertEqual(given, [('synth', 'yes'), ('program', 'stop')])
        self.assertEqual(io.started, ['probe-ownership', 'synth', 'disconnect'])   # a new SOF is not on the board yet
        self.assertEqual(self.results(run), {'ownership': 'pass', 'fpga': 'pass', 'sof': 'fixed', 'programmed': 'skipped',
                                             'uart': 'pending', 'linux': 'pending', 'shell': 'pending', 'vga': 'pending'})
        self.assertEqual(run.outcome, {'result': 'stopped', 'stage': 'programmed'})
        self.assertNoBoardWithoutYes(io, given)

    def test_stale_sof_skip_records_skipped_and_the_run_continues(self):
        facts = healthy()
        facts['sof']['stale'] = True
        io = FakeIO(facts, {'probe-ownership': probe_ok})
        run = self.sd.Run()
        given = drive(run, io, ['skip'])
        self.assertEqual(given, [('synth', 'skip')])
        self.assertNotIn('synth', io.started)
        self.assertEqual(self.results(run)['sof'], 'skipped')
        self.assertEqual({k: v for k, v in self.results(run).items() if k != 'sof'}, dict.fromkeys(
            ['ownership', 'fpga', 'programmed', 'uart', 'linux', 'shell', 'vga'], 'pass'))
        self.assertEqual(run.outcome['result'], 'incomplete')

    def test_not_programmed_asks_program_then_connects_raw_and_asks_the_linux_load(self):
        facts = healthy()
        facts.update(programmed=None, bridge_present=None, screen_live=False)
        facts['status'].update(connection='disconnected', mode='unknown')
        effects = {
            'probe-ownership': probe_ok,
            'program': lambda f: f.update(programmed={'ok': True, 'detail': 'programmed', 'when': 400}),
            'connect-raw': lambda f: f['status'].update(connection='connected', mode='unknown'),
            'probe-payload': lambda f: f.update(payload={'arguments': 'FW S K S D S LOADER_READY', 'dir': '/p'}),
            'dma-load': lambda f: f['status'].update(mode='linux'),
            'bridge-probe': lambda f: f.update(bridge_present=True),
            'screen': lambda f: (f['status'].update(mode='bridge'), f.update(screen_live=True)),
        }
        io = FakeIO(facts, effects)
        run = self.sd.Run()
        given = drive(run, io, ['yes', 'yes'])
        self.assertEqual(given, [('program', 'yes'), ('dma-load', 'yes')])
        self.assertEqual(io.started, ['probe-ownership', 'program', 'connect-raw', 'probe-payload', 'dma-load', 'bridge-probe', 'screen'])
        self.assertEqual(self.results(run), {'ownership': 'pass', 'fpga': 'pass', 'sof': 'pass', 'programmed': 'fixed',
                                             'uart': 'fixed', 'linux': 'fixed', 'shell': 'fixed', 'vga': 'fixed'})
        dma = run.stages[5]['steps'][-1]
        self.assertEqual((dma['action'], dma['args'], dma['answer']), ('dma-load', {'arguments': 'FW S K S D S LOADER_READY'}, 'yes'))
        self.assertEqual(run.outcome['result'], 'healthy')
        self.assertNoBoardWithoutYes(io, given)

    def test_faulted_with_a_proven_stale_native_record_releases_it_then_connects(self):
        def faulted():
            return {'connection': 'disconnected', 'mode': 'unknown', 'health': 'ok', 'port': 'COM7', 'baud': 2000000,
                    'fault': 'native ownership unknown: close not acknowledged; reconnect blocked by COM7.json'}
        status = faulted()
        record = {'path': '/o/COM7.json', 'exists': True, 'port': 'COM7', 'state': 'native ownership unknown: close not acknowledged',
                  'pid': 4242, 'start': 'abc', 'sha256': '0' * 64}
        facts = healthy()
        facts.update(status=status, bridge_present=None, screen_live=False)
        def probe(f):
            f['ownership'] = ownership(f['status'], record, {'pid_gone': True, 'device_free': True})
        def released(f):
            f['ownership'] = ownership(f['status'])           # the record is gone; the TUI's fault text remains
        def connect(f):
            f['status'].update(connection='connected', mode='linux', health='ok', fault=None)
        effects = {'probe-ownership': probe, 'release-native': released, 'connect': connect,
                   'bridge-probe': lambda f: f.update(bridge_present=True),
                   'screen': lambda f: (f['status'].update(mode='bridge'), f.update(screen_live=True))}
        io = FakeIO(facts, effects)
        run = self.sd.Run()
        given = drive(run, io)
        self.assertEqual(given, [])                                  # all software: no question
        self.assertEqual(io.started[:3], ['probe-ownership', 'release-native', 'connect'])
        self.assertEqual(run.stages[0]['steps'][1]['args'], {'port': 'COM7'})
        self.assertEqual(self.results(run)['ownership'], 'fixed')
        self.assertEqual(self.results(run)['uart'], 'fixed')
        self.assertEqual(run.outcome['result'], 'healthy')
        # Without the PID-gone and device-free proof nothing is moved: the stage fails and the run stops.
        io = FakeIO(dict(healthy(), status=faulted()), {'probe-ownership': lambda f: f.update(
            ownership=ownership(f['status'], record, {'pid_gone': True, 'device_free': None}))})
        run = self.sd.Run()
        drive(run, io)
        self.assertEqual(io.started, ['probe-ownership'])
        self.assertEqual(self.results(run)['ownership'], 'failed')
        self.assertIn('release unproven', run.stages[0]['observed'])
        self.assertEqual(set(st['result'] for st in run.stages[1:]), {'pending'})

    def test_a_guest_guard_record_fails_ownership_and_nothing_runs(self):
        guard = {'path': '/o/guest-COM7.json', 'exists': True, 'content': {'port': 'COM7', 'operation': 'live'}}
        facts = healthy()
        io = FakeIO(facts, {'probe-ownership': lambda f: f.update(ownership=ownership(f['status'], guards=[guard]))})
        run = self.sd.Run()
        drive(run, io)
        self.assertEqual((io.started, self.results(run)['ownership']), (['probe-ownership'], 'failed'))
        self.assertIn('owner-only procedure', run.stages[0]['observed'])
        self.assertEqual(run.outcome, {'result': 'failed', 'stage': 'ownership'})

    def test_linux_not_booted_asks_the_load_and_skip_ends_the_run(self):
        facts = healthy()
        facts['status'].update(mode='loader')
        facts.update(screen_live=False, payload={'arguments': 'FW S K S D S LOADER_READY', 'dir': '/p'})
        io = FakeIO(facts, {'probe-ownership': probe_ok})
        run = self.sd.Run()
        given = drive(run, io, ['skip'])
        self.assertEqual(given, [('dma-load', 'skip')])
        self.assertNotIn('dma-load', io.started)
        self.assertEqual([self.results(run)[k] for k in ('linux', 'shell', 'vga')], ['skipped', 'pending', 'pending'])
        self.assertEqual(run.outcome, {'result': 'incomplete', 'stage': 'linux'})
        # No production payload: the monitor is offered instead; without it the stage fails with the reason.
        facts['payload'] = {'error': 'firmware: /p/fw_jump.bin is not a regular file', 'dir': '/p'}
        facts['monitor_ready'] = True
        io = FakeIO(facts, {'probe-ownership': probe_ok})
        run = self.sd.Run()
        self.assertEqual(drive(run, io, ['stop']), [('monitor', 'stop')])
        facts['monitor_ready'] = False
        run = self.sd.Run()
        drive(run, FakeIO(facts, {'probe-ownership': probe_ok}))
        self.assertIn('no production payload: firmware', run.stages[5]['observed'])
        self.assertEqual(self.results(run)['linux'], 'failed')

    def test_an_open_question_runs_nothing_until_answered(self):
        facts = healthy()
        facts['sof']['stale'] = True
        io = FakeIO(facts, {'probe-ownership': probe_ok})
        run = self.sd.Run()
        for _ in range(50):
            run.step(io)
        self.assertEqual((run.phase, io.asked, io.started), ('asking', ['synth'], ['probe-ownership']))
        with self.assertRaises(ValueError):
            run.answer('maybe', io)
        self.assertEqual(io.started, ['probe-ownership'])

    def test_a_repeated_repair_or_a_failed_job_fails_the_stage_without_retry(self):
        facts = healthy()
        facts['status'].update(connection='disconnected', mode='unknown')
        io = FakeIO(facts, {'probe-ownership': probe_ok})          # Connect & sync "succeeds" but nothing connects
        run = self.sd.Run()
        drive(run, io)
        self.assertEqual(io.started.count('connect'), 1)
        self.assertEqual(self.results(run)['uart'], 'failed')
        self.assertIn('still after: Connect & sync', run.stages[4]['observed'])
        io = FakeIO(facts, {'probe-ownership': probe_ok}, outcomes={'connect': 'failed'})
        run = self.sd.Run()
        drive(run, io)
        self.assertEqual((io.started.count('connect'), self.results(run)['uart']), (1, 'failed'))
        self.assertIn('Connect & sync: failed: job failed', run.stages[4]['observed'])

    def test_stop_while_acting_cancels_the_job_through_io(self):
        facts = healthy()
        facts['sof']['stale'] = True
        io = FakeIO(facts, {'probe-ownership': probe_ok}, outcomes={'synth': 'running'})
        run = self.sd.Run()
        for _ in range(20):
            if run.phase == 'asking':
                run.answer('yes', io)
            run.step(io)
        self.assertEqual(run.phase, 'acting')
        run.stop(io)
        self.assertEqual(io.cancelled, ['synth'])
        io.outcomes['synth'] = 'cancelled'
        run.step(io)
        self.assertTrue(run.done)
        self.assertEqual(run.outcome, {'result': 'stopped', 'stage': 'sof'})

    def test_busy_console_waits_then_fails_after_the_bound(self):
        facts = healthy()
        facts['status'].update(connection='disconnected', mode='unknown')
        facts['busy'] = True
        clock = FakeClock()
        io = FakeIO(facts, {'probe-ownership': probe_ok})
        run = self.sd.Run(clock=clock, wait_seconds=60)
        for _ in range(10):
            run.step(io)
        self.assertFalse(run.done)
        clock.now = 61
        for _ in range(3):
            run.step(io)
        self.assertEqual(self.results(run)['uart'], 'failed')
        self.assertNotIn('connect', io.started)

    def test_script_bundle_lists_every_stage_and_redacts(self):
        facts = healthy()
        facts['sof']['stale'] = True
        io = FakeIO(facts, {'probe-ownership': probe_ok})
        run = self.sd.Run()
        drive(run, io, ['skip'])
        data = self.sd.report(run, repo={'branch': 'b', 'head': 'f' * 40, 'worktree': '/r'}, status=facts['status'],
                              chips=[], settings={'port': 'COM7', 'api_token': 'secret'}, now=1_800_000_000)
        with tempfile.TemporaryDirectory() as tmp:
            paths = self.sd.write(data, tmp)
            self.assertEqual(Path(paths['dir']).parent, Path(tmp) / 'workdir/console/doctor')
            saved = json.loads(Path(paths['script']).read_text())
            text = Path(paths['summary']).read_text()
        self.assertEqual((saved['schema'], saved['kind']), (1, 'script-doctor'))
        self.assertEqual([st['key'] for st in saved['stages']], [k for k, _ in self.sd.STAGES])
        sof = saved['stages'][2]
        self.assertEqual((sof['result'], sof['steps'][0]['action'], sof['steps'][0]['answer'], sof['steps'][0]['outcome']),
                         ('skipped', 'synth', 'skip', 'skipped'))
        self.assertTrue(all({'observed', 'result', 'steps'} <= set(st) for st in saved['stages']))
        self.assertEqual(saved['settings']['api_token'], doctor.REDACTED)
        self.assertNotIn('secret', text + json.dumps(saved))
        self.assertIn('– 3. SOF fresh — skipped', text)
        self.assertIn('synth (board, answer skip): skipped', text)


if __name__ == '__main__':
    unittest.main()
