"""Script Doctor: a deterministic, in-TUI walk of the bring-up pipeline, with no AI.

The console app (Doctor group → Run Script Doctor, `/doctor script`) creates one `Run` and calls `Run.step(io)` on
every tick. Eight stages are checked in dependency order; each check is a pure function of an observation dict,
so tests drive the whole run with fake states. A failing check names one repair. Probes and software repairs run
at once; every board action first goes to `io.ask` (a Yes / Skip / Stop dialog) and runs only after Yes. An action
is never repeated within a stage: when the same repair is named again the stage fails. The first failed stage ends
the run with the later stages pending. `AppIO` connects a Run to the app: actions go through the app's control
actions and job tracker, the serial ownership rule is the one `bin/n2l_doctor` applies (its `gather`/`classify`),
and `report`/`write` record `script.json` + `SUMMARY.md` beside the AI Doctor's bundles.
"""
from __future__ import annotations
import json
import threading
import time
from pathlib import Path

from src.nand2linux.tools import n2l_console_doctor as doctor
from src.nand2linux.tools import n2l_console_doctor_cli as cli

SCHEMA = 1
STAGES = (('ownership', 'Serial ownership'), ('fpga', 'FPGA (USB-Blaster)'), ('sof', 'SOF fresh'),
          ('programmed', 'Programmed'), ('uart', 'UART connected'), ('linux', 'Linux booted'),
          ('shell', 'Synced shell and bridge'), ('vga', 'VGA mirror'))
RESULTS = ('pending', 'running', 'pass', 'fixed', 'skipped', 'failed')
ANSWERS = ('yes', 'skip', 'stop')
# A skipped board action here leaves nothing for the later stages to check.
REQUIRED = ('linux',)
# authority: `probe` reads only, `software` runs on the Doctor's own authority, `board` is asked first.
ACTIONS = {
    'probe-ownership': ('probe', 'Read the owner records and the Windows PID/device check'),
    'probe-payload': ('probe', 'Check the production Linux payload against console_dma.json'),
    'release-native': ('software', 'Move the proven-stale native owner record to workdir/console/doctor/<stamp>/retired-native-owner/'),
    'detect': ('probe', 'Detect the USB-Blaster (jtagconfig, ~2 s)'),
    'synth': ('board', 'Re-synthesize the SOF (Quartus; DE10-Lite minutes, DE2-115 ~45-60 min)'),
    'disconnect': ('software', 'Disconnect the UART before programming'),
    'program': ('board', 'Program the SOF over the USB-Blaster (~40 s); this resets the CPU, so Linux is loaded again afterwards'),
    'connect': ('software', 'Connect & sync'),
    'connect-raw': ('software', 'Connect without a sync (the board was just programmed: the boot ROM loader waits)'),
    'reconnect': ('software', 'Disconnect, then Connect & sync'),
    'interrupt-sync': ('software', 'Ctrl-C, Listen 0.5 s, Sync (clears the noise of an unanswered PING)'),
    'sync': ('software', 'Sync'),
    'dma-load': ('board', 'Load and boot Linux over N2DMA at 2 Mbaud (~3 min), then sync its prompt'),
    'monitor': ('board', 'Run the bring-up monitor through the boot ROM (~30 s); Linux then needs the boot ROM again'),
    'bridge-probe': ('software', 'Probe the hardware bridge (one PING)'),
    'screen': ('software', 'Start the VGA mirror through the hardware bridge'),
    'relay': ('board', 'Start the VGA mirror through the relay (build and upload over UART, up to ~25 min)'),
}
RUNNING_MODES = ('linux', 'live', 'bridge', 'files')
WAIT_SECONDS = 60.0
GLYPH = {'pending': '·', 'running': '…', 'pass': '✔', 'fixed': '✔', 'skipped': '–', 'failed': '✘'}


def ok(observed):
    return {'kind': 'pass', 'observed': observed}


def fail(observed):
    return {'kind': 'fail', 'observed': observed}


def wait(observed):
    return {'kind': 'wait', 'observed': observed}


def repair(observed, action, **args):
    return {'kind': 'repair', 'observed': observed, 'action': action, 'args': args}


def design_running(f):
    s = f['status']
    return s['connection'] == 'connected' and s['mode'] in RUNNING_MODES


# ---- stage checks (pure functions of the observation `f` and the run so far) ----------------------------------

def check_ownership(f, run):
    found = f.get('ownership')
    if found is None:
        return repair('owner records not read yet', 'probe-ownership')
    if found.get('error'):
        return fail(f"owner records could not be checked: {found['error']}")
    findings, facts = found['findings'], found['facts']
    for x in findings:
        if x['plan'] == 'quarantine-procedure':
            return fail(f"{x['observed']}: owner-only procedure, nothing automatic ({doctor.SKILL_PATH})")
    for x in findings:
        if x['check'].startswith('native-owner') and x['status'] == 'fault':
            port = x['check'].split(' ', 1)[1]
            check = facts['windows'].get(port) or {}
            if x['plan'] == 'native-release' and check.get('pid_gone') and check.get('device_free'):
                return repair(x['observed'], 'release-native', port=port)
            return fail(f"{x['observed']}: release unproven here; bin/n2l_doctor recover")
    if f['status']['connection'] == 'close-unknown':
        return fail('native close unresolved and held by this TUI: only a new TUI clears it (bin/n2l_doctor recover)')
    for x in findings:
        if x['check'] == 'tui-state' and x['kind'] == 'guest-unresolved-live':
            return fail(f"{x['observed']}; Run AI Doctor")
        if x['check'] == 'tui-state' and x['kind'] == 'guest-unresolved-memory':
            return fail(f"{x['observed']}: only a new TUI clears it (bin/n2l_doctor recover, plan tui-restart)")
    owners = [x['observed'] for x in findings if x['check'].startswith('native-owner')]
    return ok('no guest guard record; ' + ('; '.join(owners) or 'no native owner record'))


def check_fpga(f, run):
    last = f.get('fpga')
    if last and last['ok']:
        return ok(f"{last['detail']} (last detection)")
    if design_running(f) and not run.did('synth'):
        return ok('the design is running (Linux prompt answered); cable not re-detected')
    return repair((last or {}).get('detail') or 'no cable detection yet', 'detect')


def check_sof(f, run):
    sof = f.get('sof') or {}
    if not sof.get('path'):
        return repair(sof.get('detail') or 'no SOF found', 'synth')
    text = f"{sof.get('name') or Path(sof['path']).name}: {sof.get('detail', '')}"
    if sof.get('stale') or f.get('boot_stale'):
        return repair(text + ('; the boot ROM directory is stale (rebuilt first)' if f.get('boot_stale') else ''), 'synth')
    return ok(text)


def check_programmed(f, run):
    s, last, sof = f['status'], f.get('programmed'), f.get('sof') or {}
    if run.did('program'):
        return ok(f"{(last or {}).get('detail') or 'programmed'} (this run)")
    fresh = run.did('synth')
    if design_running(f) and not fresh:
        return ok('design running: the Linux prompt answered')
    if last and last['ok'] and not fresh and (last.get('when') or 0) >= (sof.get('mtime') or 0):
        return ok(f"{last['detail']} (last programming)")
    why = 'a new SOF was synthesized' if fresh else (last or {}).get('detail') or 'no programming result yet'
    if s['connection'] == 'connected':
        if s['mode'] in ('live', 'bridge', 'files'):
            return fail(why + '; return to the shell first (the mirror ends only with its graceful STOP)')
        return repair(why + '; programming needs the UART closed', 'disconnect')
    return repair(why, 'program')


def check_uart(f, run):
    s = f['status']
    if s['connection'] == 'connected':
        if f.get('passive_only'):
            return repair('connected read-only (passive)', 'reconnect')
        if f.get('prompt_noise'):
            return repair('an unanswered PING dirtied the prompt', 'interrupt-sync')
        return ok(f"{s['port']} @ {s.get('baud')} connected")
    if s['connection'] == 'close-unknown':
        return fail('native close unresolved: no reopen (bin/n2l_doctor recover)')
    if f.get('busy'):
        return wait('the console is busy')
    if not s.get('port'):
        return fail('no port configured: Settings')
    return repair(f"{s['port']} configured, not connected", 'connect-raw' if run.did('program') else 'connect')


def load_linux(f, observed):
    payload = f.get('payload')
    if payload is None:
        return repair(observed, 'probe-payload')
    if payload.get('arguments'):
        return repair(f"{observed}; production payload in {payload['dir']}", 'dma-load', arguments=payload['arguments'])
    if f.get('monitor_ready'):
        return repair(f"{observed}; no production payload ({payload['error']})", 'monitor')
    return fail(f"{observed}; no production payload: {payload['error']}")


def check_linux(f, run):
    s = f['status']
    if s['connection'] != 'connected':
        return fail('UART not connected')
    if f.get('busy'):
        return wait('the console is busy')
    if s['mode'] in RUNNING_MODES and s['health'] in ('ok', 'busy'):
        return ok('Linux prompt answered' + (f" ({s['mode']})" if s['mode'] != 'linux' else ''))
    if s['mode'] == 'monitor':
        return fail('the bring-up monitor owns the board; program the SOF again for the boot ROM, then rerun')
    if s['health'] == 'faulted':
        kind, plan = cli.fault_kind(s['fault'])
        if kind == 'not-linux':
            return load_linux(f, f"not Linux: {s['fault']}")
        if kind == 'sync-mismatch':
            return repair(s['fault'], 'reconnect')
        return fail(f"{s['fault']}: {cli.PLANS[plan][1]}; Run AI Doctor")
    if str(s['mode']).startswith('loader'):
        return load_linux(f, 'the boot ROM loader answers: Linux is not running')
    if run.did('program'):
        return load_linux(f, 'the board was just programmed: the boot ROM loader waits for Linux')
    if s['mode'] in ('unknown', 'boot-pending'):
        return repair(f"mode {s['mode']}: prompt not verified", 'sync')
    return fail(f"mode {s['mode']}, health {s['health']}")


def bridge_text(f):
    if f.get('bridge_present'):
        return f"bridge v{(f.get('bridge_info') or {}).get('version', '?')} present"
    return 'no bridge in this bitstream: relay path'


def check_shell(f, run):
    s = f['status']
    if not design_running(f):
        return fail('no synced Linux prompt')
    if f.get('prompt_noise'):
        return repair('an unanswered PING dirtied the prompt', 'interrupt-sync')
    if s['mode'] == 'linux' and f.get('bridge_present') is None:
        return repair('Linux prompt synced; bridge not probed on this connection', 'bridge-probe')
    return ok(f"Linux prompt synced ({s['mode']}); {bridge_text(f)}")


def check_vga(f, run):
    s = f['status']
    if f.get('screen_live'):
        return ok(f"VGA mirrored live ({s['mode']})")
    if s['mode'] == 'files':
        return fail('VGA paused for Files: finish Files first')
    if s['connection'] == 'connected' and s['mode'] == 'linux' and s['health'] == 'ok':
        if f.get('bridge_present'):
            return repair('screen not mirrored', 'screen')
        return repair('screen not mirrored; ' + bridge_text(f), 'relay')
    return fail(f"no mirror: mode {s['mode']}, health {s['health']}")


CHECKS = {'ownership': check_ownership, 'fpga': check_fpga, 'sof': check_sof, 'programmed': check_programmed,
          'uart': check_uart, 'linux': check_linux, 'shell': check_shell, 'vga': check_vga}


# ---- the run ----------------------------------------------------------------------------------------------------

class Run:
    """One Script Doctor pass. `io` provides observe(), start(action, args) -> handle, poll(handle) ->
    (state, detail), cancel(handle) and ask(question); `step` never blocks."""

    def __init__(self, *, clock=time.monotonic, wait_seconds=WAIT_SECONDS):
        self.stages = [{'key': k, 'title': t, 'result': 'pending', 'observed': '', 'steps': []} for k, t in STAGES]
        self.index, self.phase, self.question, self.outcome = 0, 'check', None, None
        self.clock, self.wait_seconds, self.waiting_since, self.stopping = clock, wait_seconds, None, False

    @property
    def done(self):
        return self.phase == 'done'

    @property
    def stage(self):
        return self.stages[self.index]

    def did(self, action):
        """True once `action` succeeded anywhere in this run."""
        return any(e['action'] == action and e['outcome'] == 'succeeded' for st in self.stages for e in st['steps'])

    def step(self, io):
        if self.phase in ('done', 'asking'):
            return
        if self.phase == 'acting':
            return self._poll(io)
        stage = self.stage
        stage['result'] = 'running'
        decision = CHECKS[stage['key']](io.observe(), self)
        stage['observed'] = decision['observed']
        if decision['kind'] == 'wait':
            now = self.clock()
            if self.waiting_since is None:
                self.waiting_since = now
            elif now - self.waiting_since > self.wait_seconds:
                stage['observed'] += f' (still after {self.wait_seconds:g} s)'
                self._finish('failed')
            return
        self.waiting_since = None
        if decision['kind'] == 'pass':
            repaired = any(e['outcome'] == 'succeeded' and e['authority'] != 'probe' for e in stage['steps'])
            return self._finish('fixed' if repaired else 'pass')
        if decision['kind'] == 'fail':
            return self._finish('failed')
        name = decision['action']
        authority, label = ACTIONS[name]
        if any(e['action'] == name for e in stage['steps']):
            stage['observed'] += f' — still after: {label}'
            return self._finish('failed')
        entry = {'action': name, 'authority': authority, 'label': label, 'args': decision['args'],
                 'observed': decision['observed'], 'answer': None, 'outcome': 'pending', 'detail': ''}
        stage['steps'].append(entry)
        if authority == 'board':
            self.phase = 'asking'
            self.question = {'stage': stage['title'], 'observed': decision['observed'], 'action': name, 'label': label}
            io.ask(self.question)
        else:
            self._start(io, entry)

    def answer(self, choice, io):
        """The owner's reply to the open question: `yes` runs the action, `skip` records the stage skipped (a
        REQUIRED stage then ends the run), `stop` ends the run with the later stages pending."""
        if self.phase != 'asking' or choice not in ANSWERS:
            raise ValueError(f'no open question for {choice!r}')
        entry, self.question = self.stage['steps'][-1], None
        entry['answer'] = choice
        if choice == 'yes':
            return self._start(io, entry)
        entry['outcome'] = 'skipped' if choice == 'skip' else 'stopped'
        if choice == 'stop':
            self.stage['observed'] += ' — stopped by the owner'
        self._finish('skipped', stop=choice == 'stop' or self.stage['key'] in REQUIRED)

    def stop(self, io):
        """The checklist's Stop: answers an open question with stop, cancels a running action through the app's
        cancel path (the run ends when it does), or ends the run before the next check."""
        if self.phase == 'asking':
            return self.answer('stop', io)
        if self.phase == 'acting':
            self.stopping = True
            return io.cancel(self.stage['steps'][-1]['handle'])
        if self.phase == 'check':
            self.stage['observed'] += ' — stopped by the owner'
            self._finish('skipped', stop=True)

    def _start(self, io, entry):
        try:
            entry['handle'] = io.start(entry['action'], entry['args'])
        except (ValueError, OSError) as exc:
            entry['outcome'], entry['detail'] = 'failed', str(exc)[:300]
            self.stage['observed'] += f" — {entry['label']}: {entry['detail']}"
            return self._finish('failed')
        entry['outcome'], self.phase = 'running', 'acting'

    def _poll(self, io):
        entry = self.stage['steps'][-1]
        state, detail = io.poll(entry['handle'])
        if state == 'running':
            return
        entry['outcome'], entry['detail'] = state, str(detail or '')[:300]
        self.phase = 'check'
        if self.stopping:
            self.stage['observed'] += f" — stopped by the owner during {entry['action']}"
            return self._finish('skipped', stop=True)
        if state != 'succeeded':
            self.stage['observed'] += f" — {entry['label']}: {state}{': ' + entry['detail'] if entry['detail'] else ''}"
            self._finish('failed')

    def _finish(self, result, stop=None):
        self.stage['result'] = result
        stop = result == 'failed' if stop is None else stop
        if stop or self.index == len(self.stages) - 1:
            self.phase, self.question = 'done', None
            self.outcome = self._outcome()
        else:
            self.index += 1
            self.phase = 'check'

    def _outcome(self):
        stage = self.stage
        if any(e['outcome'] == 'stopped' for e in stage['steps']) or 'stopped by the owner' in stage['observed']:
            return {'result': 'stopped', 'stage': stage['key']}
        if stage['result'] == 'failed':
            return {'result': 'failed', 'stage': stage['key']}
        if any(st['result'] == 'pending' for st in self.stages):
            return {'result': 'incomplete', 'stage': stage['key']}
        healthy = all(st['result'] in ('pass', 'fixed') for st in self.stages)
        return {'result': 'healthy' if healthy else 'incomplete', 'stage': None if healthy else stage['key']}


def checklist(run):
    """One line per stage: glyph, number, title, result and observation."""
    return [f"{GLYPH[st['result']]} {n}. {st['title']} — {st['result']}" + (f": {st['observed']}" if st['observed'] else '')
            for n, st in enumerate(run.stages, 1)]


def outcome_text(outcome):
    if not outcome:
        return 'running'
    names = dict(STAGES)
    where = f" at {names[outcome['stage']]}" if outcome.get('stage') else ''
    return {'healthy': 'healthy: every stage passed', 'failed': 'stopped: failed' + where,
            'stopped': 'stopped by the owner' + where, 'incomplete': 'incomplete: skipped' + where}[outcome['result']]


# ---- bundle -----------------------------------------------------------------------------------------------------

def report(run, *, repo, status, chips, settings, now=None):
    """script.json (schema 1): every stage with its observation, actions, answers and outcome; redacted."""
    now = time.time() if now is None else now
    stages = [{**{k: v for k, v in st.items() if k != 'steps'},
               'steps': [{k: v for k, v in e.items() if k != 'handle'} for e in st['steps']]} for st in run.stages]
    return doctor.redacted({'schema': SCHEMA, 'kind': 'script-doctor',
                            'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now)),
                            'outcome': run.outcome, 'outcome_text': outcome_text(run.outcome), 'repo': repo,
                            'stages': stages, 'status': status, 'chips': doctor.chip_rows(chips),
                            'settings': dict(settings)})


def summary(data):
    lines = [f"# Console Script Doctor {data['timestamp']}", '', f"Outcome: {data['outcome_text']}", '',
             f"repo {data['repo'].get('branch')} @ {str(data['repo'].get('head'))[:12]} ({data['repo'].get('worktree')})",
             '', '## Checklist', '']
    for n, st in enumerate(data['stages'], 1):
        lines.append(f"{GLYPH[st['result']]} {n}. {st['title']} — {st['result']}: {st['observed']}")
        for e in st['steps']:
            answer = f", answer {e['answer']}" if e['answer'] else ''
            lines.append(f"    - {e['action']} ({e['authority']}{answer}): {e['outcome']}" + (f" — {e['detail']}" if e['detail'] else ''))
    s = data['status']
    lines += ['', '## Status', '', f"connection {s.get('connection')}, mode {s.get('mode')}, health {s.get('health')}, "
              f"port {s.get('port')}", f"fault: {s.get('fault') or 'none'}", '', '## Pipeline', '',
              *(f"{c['state']} {c['key']} — {c['detail']}" for c in data['chips'])]
    if data['outcome'] and data['outcome']['result'] != 'healthy':
        lines += ['', 'Next: Run AI Doctor (Doctor group) reads this directory and the session evidence.']
    return '\n'.join(lines) + '\n'


def write(data, checkout, stamp=None):
    """script.json + SUMMARY.md in a new workdir/console/doctor/<stamp>/ (never overwritten); returns the paths."""
    directory, stamp = doctor.bundle_directory(checkout, stamp)
    script, text = directory / 'script.json', directory / 'SUMMARY.md'
    script.write_text(json.dumps(data, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    text.write_text(summary(data), encoding='utf-8')
    return {'dir': str(directory), 'script': str(script), 'summary': str(text), 'stamp': stamp}


# ---- the app adapter --------------------------------------------------------------------------------------------

# The app's own control actions behind each repair, in order; every one is an existing TUI action.
STEPS = {
    'detect': (('pipeline.detect', {}),),
    'synth': (('pipeline.synth', {}),),
    'disconnect': (('console.disconnect', {}),),
    'program': (('pipeline.program', {}),),
    'connect': (('pipeline.connect', {}),),
    'connect-raw': (('console.connect', {}),),
    'reconnect': (('console.disconnect', {}), ('pipeline.connect', {})),
    'interrupt-sync': (('console.command.key', {'arguments': '03'}), ('console.command.listen', {'arguments': '0.5'}),
                       ('console.sync', {})),
    'sync': (('console.sync', {}),),
    'dma-load': (('console.command.dma-load', None),),
    'monitor': (('pipeline.monitor', {}),),
    'bridge-probe': (('console.command.bridge-probe', {}),),
    'screen': (('pipeline.screen', {}),),
    'relay': (('pipeline.screen', {}),),
}
PAYLOAD_DIR = 'workdir/console/linux-payload'   # below the main repository: fw_jump.bin, Image, nand2linux_2m.dtb
TERMINAL = ('succeeded', 'failed', 'cancelled', 'unresolved')


class CannedClient:
    """The `bin/n2l_doctor` client protocol answered from a snapshot this TUI took on its UI thread, so the
    classifier reads this TUI's own state without a socket round trip into its own event loop."""

    def __init__(self, state, messages, sample_state):
        self.state, self.messages, self.sample_state = state, list(messages), sample_state

    def call(self, op, **fields):
        if op == 'state':
            return {'ok': True, 'result': self.state}
        if op == 'action' and fields.get('name') == 'view.transcript-page':
            n = len(self.messages)
            return {'ok': True, 'result': {'value': {'entries': self.messages, 'next': n, 'total': n}}}
        if op == 'action' and fields.get('name') == 'view.vga':
            return {'ok': True, 'result': {'value': {'sample_state': self.sample_state}}}
        return {'ok': False, 'error': {'code': 'unsupported', 'message': op}}


class AppIO:
    """`Run`'s io for the Textual app: observation from the app's live objects, repairs through its control
    actions (each a tracked job, cancelled through app.cancel-job), probes and the record move on worker
    threads, questions as the app's Yes / Skip / Stop dialog."""

    def __init__(self, app, ask, *, repo_root=None, discover=None, windows=None):
        self.app, self.ask = app, ask
        self.repo_root = Path(repo_root) if repo_root else cli.repository_root()
        self.discover, self.windows = discover, windows
        self.cache = {}

    # observation
    def quiet(self):
        c = self.app.controller
        return c.session is None and not c.busy and not c.closing and c.model.status.connection in ('disconnected', 'closed')

    def observe(self):
        a = self.app
        c, s = a.controller, a.controller.model.status
        sof = a._sof or {}
        settings = a.current_settings_cached()
        return {'status': {'connection': s.connection, 'mode': s.mode, 'health': s.health, 'fault': s.fault,
                           'port': s.port or c.port, 'baud': s.baud},
                'busy': bool(c.busy or c.closing), 'live_blocked': bool(c.live_blocked),
                'passive_only': bool(getattr(c.session, 'passive_only', False)), 'prompt_noise': bool(c.prompt_noise),
                'bridge_present': c.bridge_present, 'bridge_info': {'version': (c.bridge_info or {}).get('version')},
                'screen_live': bool(a.live_session() and 'stale' not in str(c.model.sample_state)),
                'fpga': a.history.last('fpga'), 'programmed': a.history.last('programmed'),
                'sof': {k: sof.get(k) for k in ('path', 'name', 'mtime', 'stale', 'detail')},
                'boot_stale': bool((a._boot or {}).get('stale')),
                'monitor_ready': bool(a.can_run_monitor() and all(settings.get(k) for k in ('loader_profile', 'loader_profile_sha256', 'loader_binding'))),
                'ownership': self.cache.get('ownership'), 'payload': self.cache.get('payload')}

    # actions
    def start(self, name, args):
        if name == 'probe-ownership':
            return self.thread(name, self.ownership_probe())
        if name == 'probe-payload':
            return self.thread(name, self.payload_probe)
        if name == 'release-native':
            return self.thread(name, self.release(args['port']))
        steps = [(action, {'arguments': args['arguments']} if fields is None else dict(fields)) for action, fields in STEPS[name]]
        if name == 'dma-load' and self.app.controller.model.status.health == 'faulted':
            # A sync that met the loader faulted the session; a fresh connection carries the plan (as bin/n2l_doctor does).
            steps = [('console.disconnect', {}), ('console.connect', {})] + steps
        handle = {'name': name, 'steps': steps, 'job': None, 'board': ACTIONS[name][0] == 'board'}
        self.advance(handle)
        return handle

    def thread(self, name, work):
        handle = {'name': name, 'result': None, 'error': None}
        def body():
            try:
                handle['result'] = work()
            except Exception as exc:          # reported through poll, never raised into the worker
                handle['error'] = str(exc) or type(exc).__name__
        handle['thread'] = threading.Thread(target=body, name='n2l-script-doctor-' + name, daemon=True)
        handle['thread'].start()
        return handle

    def advance(self, handle):
        """Invoke the next control action of `handle`; ValueError (a ControlError) when the app refuses it."""
        action, fields = handle['steps'].pop(0)
        self.app.last_error = ''
        reply = self.app.control.invoke(action, fields, 'tui')
        handle['job'] = reply.get('job')
        if handle['job'] is None and self.app.last_error:
            raise ValueError(self.app.last_error)

    def poll(self, handle):
        if 'thread' in handle:
            if handle['thread'].is_alive():
                return 'running', ''
            if handle['error']:
                if handle['name'] == 'probe-ownership':
                    self.cache['ownership'] = {'error': handle['error']}
                    return 'succeeded', handle['error']
                if handle['name'] == 'probe-payload':
                    self.cache['payload'] = {'error': handle['error'], 'dir': str(self.repo_root / PAYLOAD_DIR)}
                    return 'succeeded', handle['error']
                return 'failed', handle['error']
            if handle['name'] == 'release-native':
                self.cache.pop('ownership', None)
            return 'succeeded', handle['result'] if isinstance(handle['result'], str) else ''
        control = self.app.control
        while True:
            job = control.jobs.get(handle['job']) if handle['job'] else None
            if job is not None and job['state'] == 'awaiting_confirmation':
                tokens = [t for t, p in control.pending.items() if p.get('_job') == handle['job']]
                for token in tokens:
                    try:
                        if not handle['board']:
                            control.reject(token, control.owner)
                            return 'failed', 'a software step asked for a confirmation; rejected'
                        control.confirm(token, control.owner)   # the owner's Yes in the Doctor dialog
                    except ValueError as exc:
                        return 'failed', str(exc)
                return 'running', ''
            if job is not None and job['state'] not in TERMINAL:
                return 'running', ''
            if job is not None and job['state'] != 'succeeded':
                return job['state'], (job.get('error') or {}).get('message', '')
            if not handle['steps']:
                self.cache.pop('ownership', None)
                return 'succeeded', ''
            try:
                self.advance(handle)
            except ValueError as exc:
                return 'failed', str(exc)

    def cancel(self, handle):
        if handle.get('job'):
            try:
                self.app.control.invoke('app.cancel-job', {'job': handle['job']}, 'tui')
            except ValueError as exc:
                self.app.note_error('Script Doctor: cancel refused: ' + str(exc))
        handle['steps'] = []

    # probes and the release
    def ownership_probe(self):
        """Snapshot this TUI on the UI thread; the files, discovery and the Windows check run on the worker."""
        a = self.app
        c, control = a.controller, a.control
        state = {'status': c.model.status.as_dict(), 'busy': bool(c.busy), 'control': control.control_state('tui'),
                 'pipeline': list(a.chips), 'files': {'child': None}, 'view': None,
                 'jobs': [control.job_view(j) for j in control.jobs.values()]}
        client = CannedClient(state, [str(x) for x in list(c.model.log)[-100:]], str(c.model.sample_state))
        me = {'instance': control.instance, 'pid': None, 'checkout': str(self.repo_root), 'mode': 'tui'}
        quiet = self.quiet()
        settings = {k: v for k, v in a.current_settings_cached().items() if isinstance(v, str)}
        env = cli.Env(self.repo_root, owners_dir=cli.core.ownership_directory(), settings=settings, port=c.port or None,
                      windows_python=getattr(c, 'windows_python', None) or None, instance=control.instance,
                      discover=self.discover, client=lambda instance: client, windows=self.windows)
        def work():
            env.discover = (lambda found=env.discover: [me] + [i for i in found() if i.get('instance') != control.instance])
            facts, _ = cli.gather(env, quiet_instance=control.instance if quiet else None)
            self.cache['ownership'] = {'findings': cli.classify(facts), 'facts': facts}
            return 'owner records read'
        return work

    def payload_probe(self):
        directory = self.repo_root / PAYLOAD_DIR
        self.cache['payload'] = {'arguments': cli.payload_arguments(directory), 'dir': str(directory)}
        return f'production payload in {directory}'

    def release(self, port):
        found = self.cache.get('ownership') or {}
        facts = found.get('facts') or {}
        record = next((r for r in facts.get('native_owners', []) if r['port'] == port and r['exists']), None)
        check = (facts.get('windows') or {}).get(port) or {}
        if record is None or not (check.get('pid_gone') and check.get('device_free')) or not self.quiet():
            raise ValueError('release refused: the record, the PID-gone and device-free proof or an idle disconnected TUI is missing')
        discover = self.discover or cli.Env._discover
        instance = self.app.control.instance
        def still_free():
            return self.quiet() and not [i for i in discover() if i.get('instance') != instance]
        def work():
            moved = cli.retire_native_record(
                self.repo_root, record, check, still_free=still_free, console_instances=1, tool='console Script Doctor',
                authority='wiki/tools/n2l-console/SPEC.md#doctor: the bin/n2l_doctor proof (PID gone, device free, '
                          'bytes unchanged, no other console) with this TUI disconnected and idle; moved, never deleted')
            return f'moved to {moved}'
        return work
