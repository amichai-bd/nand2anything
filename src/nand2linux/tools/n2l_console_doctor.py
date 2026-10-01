"""Console Doctor: one diagnosis bundle of the whole bring-up pipeline and one Herdr crewmate launch.

The Textual app (Doctor button, Ctrl-D, `/doctor`) calls `bundle` on its own live objects, `write_bundle`
to record the result below `<checkout>/workdir/console/doctor/<UTC stamp>/`, and `launch` to open a
new Herdr tab at the console's checkout and start a Codex (default) or Claude Code crewmate whose
prompt names the bundle, the skill `.agents/skills/console-doctor/SKILL.md` and the authority rule.
Nothing here touches the UART or the board: the bundle is read from objects the app already holds
and from files on disk, credentials (any key naming a token or identity) are redacted, and evidence
files are named by path, never copied. `launch` runs only the `herdr` argv lists `launch_plan`
composed, through an injectable `run` so tests never spawn anything.
"""
from __future__ import annotations
import json
import re
import subprocess
import time
from pathlib import Path

from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_console_pipeline as pipeline

SCHEMA = 1
CHECKOUT = Path(__file__).resolve().parents[3]
SKILL_PATH = '.agents/skills/console-doctor/SKILL.md'
WORKSPACE_LABEL = 'nand2anything'
HARNESSES = ('codex', 'claude')
# The verified autonomous launch arguments of .agents/skills/herdr-orchestration/SKILL.md (after `--`).
HARNESS_ARGS = {'codex': ['--yolo'], 'claude': ['--model', 'claude-fable-5-1', '--permission-mode', 'auto']}
AGENT_TIMEOUT_MS = '30000'
# A new tab's pane runs its login shell's startup files before herdr calls it "an available shell"; `agent start`
# into it earlier answers `agent_pane_busy`. The launch waits (bounded) for a shell-only foreground, then retries.
SHELLS = ('bash', 'zsh', 'sh', 'dash', 'fish')
PANE_READY_SECONDS = 20.0
PANE_POLL_SECONDS = 0.5
PANE_BUSY_MARKERS = ('agent_pane_busy', 'not an available shell')
# herdr's rule (its `invalid_agent_name` error): start with a lowercase letter; lowercase letters, digits, '-' or '_'; 1-32 chars.
AGENT_NAME_RE = re.compile(r'^[a-z][a-z0-9_-]{0,31}$')
STAMP_FORMAT = '%Y%m%d-%H%M%S'    # UTC, lowercase-safe: the bundle directory, tab label and agent name share it
PANE_PLACEHOLDER = '<pane>'        # replaced by `launch` once the new tab's pane id is known
REDACTED = '<redacted>'
TRANSCRIPT_LINES = 60
HISTORY_ENTRIES = 20
# Stated verbatim in the prompt, the skill and the spec; the owner fixed it.
AUTHORITY_RULE = (
    'Authority: software repairs are yours to run (connect, sync, Ctrl-C + listen + sync after PING noise, relay or '
    'boot-dir rebuild, guard archive with a release note when the evidence proves the guest is at its prompt, settings '
    'fixes). Every BOARD action (STOP handback to a quarantined relay, program SOF, load/go Linux, monitor run, warm '
    'reset, disconnecting a live relay) is offered only as a numbered multiple-choice question in this pane with one '
    '"(recommended)" option; wait for the owner\'s digit, restate the chosen action, then run it. Never assume a default.')


def redacted(value):
    """Recursively replace the value of any key that names a token or identity (token, native_token,
    native_identity, native_pid_start_token, ...); lists and nested dicts are walked."""
    if isinstance(value, dict):
        return {k: (REDACTED if is_secret(k) else redacted(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redacted(v) for v in value]
    return value


def is_secret(key):
    key = str(key).lower()
    return 'token' in key or 'identity' in key or 'password' in key or 'secret' in key


def read_record(path, limit=65536):
    """One JSON record by path: {'path', 'exists', 'content' | 'error'}; content is redacted."""
    path = Path(path)
    out = {'path': str(path), 'exists': path.is_file()}
    if not out['exists']:
        return out
    try:
        raw = path.read_bytes()
        if len(raw) > limit:
            out['error'] = f'record exceeds {limit} bytes; not parsed'
        else:
            out['content'] = redacted(json.loads(raw))
    except (OSError, ValueError) as exc:
        out['error'] = str(exc)
    return out


def _runner(run):
    """`run=None` binds subprocess.run at call time, so a test's patch of `subprocess.run` holds."""
    return subprocess.run if run is None else run


def repo_facts(repo_root, run=None):
    """head / branch / worktree of the console's checkout; 'unknown' when git cannot answer."""
    run = _runner(run)
    facts = {'root': str(repo_root)}
    for name, args in (('head', ['rev-parse', 'HEAD']), ('branch', ['rev-parse', '--abbrev-ref', 'HEAD']),
                       ('worktree', ['rev-parse', '--show-toplevel']), ('dirty', ['status', '--porcelain'])):
        try:
            done = run(['git', '-C', str(repo_root), *args], capture_output=True, text=True, timeout=10)
            ok, text = done.returncode == 0, done.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            ok, text = False, ''
        if name == 'dirty':
            facts[name] = bool(text) if ok else None      # None: git could not answer
        else:
            facts[name] = text if ok and text else 'unknown'
    return facts


def session_evidence(controller):
    """The current session's rx/tx/events paths, exactly as the guest guard records them."""
    session = getattr(controller, 'session', None)
    out = {'output': str(controller.output) if getattr(controller, 'output', None) else None,
           'session_output': str(controller.session_output) if getattr(controller, 'session_output', None) else None}
    if session is not None:
        for name, stream in (('rx', getattr(session, 'rx', None)), ('tx', getattr(session, 'tx', None)),
                             ('events', getattr(session, 'ev', None))):
            out[name] = str(getattr(stream, 'name', '')) or None
    elif out['session_output']:
        base = Path(out['session_output'])
        out.update(rx=str(base / 'rx.raw'), tx=str(base / 'tx.raw'), events=str(base / 'events.jsonl'))
    else:
        out.update(rx=None, tx=None, events=None)
    return out


def guard_records(port, owners_dir=None):
    """Guest guard and native owner records for the configured port (paths + redacted content)."""
    from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
    owners = Path(owners_dir) if owners_dir else core.ownership_directory()
    out = {'directory': str(owners), 'guest_guard': None, 'native_owner': None}
    if port:
        guard = GuestQuarantine(owners, port)
        out['guest_guard'] = read_record(guard.path) if guard.path else None
        # WindowsSerial writes <owners>/COMn.json; a /dev/tty path has no native record (basename keeps the join relative)
        out['native_owner'] = read_record(owners / (Path(str(port)).name + '.json'))
    return out


def quartus_records(checkout, sof=None, history=None):
    """SOF facts (the app's cached scan), the remembered FPGA / SOF / Programmed results and the newest
    console Quartus run records (paths only; their JSON is small and already redaction-free)."""
    runs = sorted((Path(checkout) / 'workdir/console/quartus').glob('*/result.json'), reverse=True)[:3]
    last = {step: (history.last(step) if history else None) for step in ('fpga', 'sof', 'programmed')}
    return {'sof': sof or {}, 'last': last, 'runs': [read_record(p) for p in runs]}


def history_entries(history, limit=HISTORY_ENTRIES):
    if history is None:
        return []
    entries = [{'step': step, **value} for step, value in history.data.get('last', {}).items() if isinstance(value, dict)]
    entries.sort(key=lambda e: e.get('when') or 0, reverse=True)
    return entries[:limit]


def chip_rows(chips):
    return [{'key': c['key'], 'state': c['state'], 'label': c['label'], 'detail': c['detail'], 'source': c['source'],
             'age': c.get('age', ''), 'action': c.get('action')} for c in chips]


def bundle(controller, workbench, settings, repo_root, *, chips=None, history=None, sof=None, owners_dir=None,
           run=None, now=None):
    """The diagnosis bundle (schema `SCHEMA`) from the objects the app already holds. Pure read."""
    now = time.time() if now is None else now
    s = controller.model.status
    session = getattr(controller, 'session', None)
    if chips is None:
        chips = pipeline.evaluate(controller, workbench, history or pipeline.History(),
                                  sdk_manifest=settings.get('sdk_manifest', ''), sof=sof)
    manifest = getattr(workbench, 'manifest', None)
    remote = getattr(workbench, 'remote', None)
    return {
        'schema': SCHEMA,
        'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now)),
        'repo': repo_facts(repo_root, run=run),
        'chips': chip_rows(chips),
        'status': {'connection': s.connection, 'mode': s.mode, 'health': s.health, 'fault': s.fault, 'port': s.port, 'baud': s.baud,
                   'busy': bool(controller.busy), 'live_blocked': bool(getattr(controller, 'live_blocked', False)),
                   'passive_only': bool(getattr(session, 'passive_only', False)),
                   'console_input': getattr(controller, 'console_input', 'legacy'),
                   'live_owner': bool(getattr(controller, 'live_controls', None))},
        'bridge': {'present': getattr(controller, 'bridge_present', None), 'prompt_noise': bool(getattr(controller, 'prompt_noise', False)),
                   'info': redacted(dict(getattr(controller, 'bridge_info', None) or {}))},
        'screen': {'sample_state': controller.model.sample_state, 'sample_time': controller.model.sample_time,
                   'frame_updates': controller.model.frame_updates},
        'evidence': session_evidence(controller),
        'records': guard_records(s.port or getattr(controller, 'port', None), owners_dir),
        'settings': redacted(dict(settings)),
        'workbench': {'manifest': str(manifest) if manifest else None, 'remote': remote is not None,
                      'child_state': str(getattr(remote, 'child_state', None)) if remote is not None else None,
                      'message': str(getattr(workbench, 'message', ''))[:200]},
        'quartus': quartus_records(repo_root, sof=sof, history=history),
        'history': history_entries(history),
        'transcript': [str(line) for line in list(controller.model.log)[-TRANSCRIPT_LINES:]],
        'output_tail': [str(line) for line in list(controller.model.output)[-TRANSCRIPT_LINES:]],
    }


def summary(data):
    """SUMMARY.md: every chip on one line, then fault, records, settings and evidence paths."""
    glyph = {'ok': '✔', 'bad': '✘', 'running': '…'}
    lines = [f"# Console Doctor bundle {data['timestamp']}", '',
             f"repo {data['repo'].get('branch')} @ {str(data['repo'].get('head'))[:12]} ({data['repo'].get('worktree')})"
             + (' — working tree dirty' if data['repo'].get('dirty') else ''), '', '## Pipeline', '']
    for c in data['chips']:
        source = '' if c['source'] == 'live' else f" [{c['source']}{', ' + c['age'] if c.get('age') else ''}]"
        lines.append(f"{glyph.get(c['state'], '?')} {c['key']} — {c['detail']}{source}")
    s = data['status']
    lines += ['', '## Status', '',
              f"connection {s['connection']}, mode {s['mode']}, health {s['health']}, port {s['port']} @ {s['baud']}, "
              f"busy {s['busy']}, live_blocked {s['live_blocked']}, passive {s['passive_only']}, console_input {s['console_input']}",
              f"fault: {s['fault'] or 'none'}",
              f"bridge present {data['bridge']['present']}, prompt_noise {data['bridge']['prompt_noise']}, info {json.dumps(data['bridge']['info'])}",
              f"screen: {data['screen']['sample_state']} (last sample {data['screen']['sample_time']})",
              '', '## Records', '']
    for name in ('guest_guard', 'native_owner'):
        record = data['records'].get(name)
        if not record:
            lines.append(f'{name}: no port configured')
        elif not record['exists']:
            lines.append(f"{name}: none ({record['path']})")
        else:
            lines.append(f"{name}: PRESENT {record['path']}")
            lines.append('    ' + json.dumps(record.get('content', record.get('error')), sort_keys=True)[:600])
    q = data['quartus']
    lines += [f"sof: {q['sof'].get('path') or 'none'} — {q['sof'].get('detail', '')}",
              *(f"last {step}: {json.dumps(v, sort_keys=True)}" for step, v in q['last'].items() if v),
              *(f"quartus run: {r['path']}" for r in q['runs']),
              '', '## Settings', '', *(f'{k}: {v}' for k, v in data['settings'].items()),
              '', '## Evidence paths', '', *(f'{k}: {v}' for k, v in data['evidence'].items()),
              '', '## Transcript tail', '', *data['transcript']]
    return '\n'.join(lines) + '\n'


def stamp_now(now=None):
    return time.strftime(STAMP_FORMAT, time.gmtime(time.time() if now is None else now))


def agent_name(stamp):
    """`doctor-<stamp>`, checked against herdr's agent-name rule (also the tab label)."""
    name = f'doctor-{stamp}'
    if not AGENT_NAME_RE.fullmatch(name):
        raise ValueError(f'agent name {name!r} breaks the herdr rule: lowercase letter first, then lowercase letters, digits, - or _, 1-32 chars')
    return name


def bundle_directory(checkout, stamp=None):
    """A new <checkout>/workdir/console/doctor/<stamp>/ and its stamp. An explicit stamp is never overwritten; an
    automatic one gets a `-N` suffix when two presses share a second."""
    base = Path(checkout) / 'workdir/console/doctor'
    if stamp is None:
        stamp = stamp_now()
        for n in range(1, 100):
            if not (base / stamp).exists():
                break
            stamp = f'{stamp_now()}-{n}'
    directory = base / stamp
    directory.mkdir(parents=True, exist_ok=False)
    return directory, stamp


def write_bundle(data, checkout, stamp=None):
    """bundle.json + SUMMARY.md in a new `bundle_directory`; returns the paths."""
    directory, stamp = bundle_directory(checkout, stamp)
    bundle_path, summary_path = directory / 'bundle.json', directory / 'SUMMARY.md'
    bundle_path.write_text(json.dumps(data, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    summary_path.write_text(summary(data), encoding='utf-8')   # ✔/✘ glyphs regardless of the locale
    return {'dir': str(directory), 'bundle': str(bundle_path), 'summary': str(summary_path), 'stamp': stamp}


def prompt(bundle_path, skill_path, authority_text=AUTHORITY_RULE):
    """The one prompt the crewmate receives: bundle, skill, goal, authority, handoff."""
    return (f'You are the console Doctor crewmate for the nand2linux console. Read the skill {skill_path} first, then the '
            f'diagnosis bundle {bundle_path} (and SUMMARY.md beside it). Diagnose what works and what does not, in pipeline '
            'order (FPGA/SOF/Programmed, UART, Linux, Bridge, Screen, SDK, Program), explain why in plain language, and '
            'repair it through the console\'s existing commands only. Goal: a stable console with Linux running and the VGA '
            'mirror live, so the owner can run commands, drop files through the window and read files out of the Linux '
            f'filesystem. {authority_text} Never delete evidence or guard records (move and archive only). End with a '
            f'one-paragraph status and the bundle path {bundle_path}.')


def workspace_id(run=None, label=WORKSPACE_LABEL):
    """The Herdr workspace labelled `label` from `herdr workspace list` (JSON); the focused one when
    several carry the label. ValueError names the problem in one line."""
    run = _runner(run)
    try:
        done = run(['herdr', 'workspace', 'list'], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'herdr workspace list failed: {exc}') from None
    if done.returncode != 0:
        raise ValueError(f'herdr workspace list exited {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}')
    try:
        spaces = json.loads(done.stdout)['result']['workspaces']
    except (ValueError, KeyError, TypeError):
        raise ValueError('herdr workspace list: unexpected output (no result.workspaces JSON)') from None
    matches = [w for w in spaces if w.get('label') == label]
    if not matches:
        raise ValueError(f'no Herdr workspace labelled {label}')
    focused = [w for w in matches if w.get('focused')]
    return (focused or matches)[0]['workspace_id']


def launch_plan(workspace_id, cwd, stamp, harness='codex', prompt_text=''):
    """The exact argv lists, in order: tab create, pane list (lookup), agent start (pane placeholder), agent prompt."""
    if harness not in HARNESSES:
        raise ValueError(f'doctor_harness: {harness!r} is not one of {", ".join(HARNESSES)}')
    name = agent_name(stamp)
    return [['herdr', 'tab', 'create', '--workspace', workspace_id, '--cwd', str(cwd), '--label', name],
            ['herdr', 'pane', 'list', '--workspace', workspace_id],
            ['herdr', 'agent', 'start', name, '--kind', harness, '--pane', PANE_PLACEHOLDER, '--timeout', AGENT_TIMEOUT_MS,
             '--', *HARNESS_ARGS[harness]],
            ['herdr', 'agent', 'prompt', name, prompt_text]]


def manual_command(plan, pane_id=None):
    """One shell line for the transcript when the launch fails: the remaining commands with the real pane id when
    the tab already exists (then the create step is left out), else all three with the pane id left to the operator."""
    def quote(argv):
        return ' '.join(a if a and all(ch.isalnum() or ch in '-_./:=<>' for ch in a) else "'" + a.replace("'", "'\\''") + "'"
                        for a in argv)
    start = [pane_id if a == PANE_PLACEHOLDER else a for a in plan[2]] if pane_id else plan[2]
    steps = ([] if pane_id else [plan[0]]) + [start, plan[3][:4] + ['<prompt>']]
    return ' && '.join(quote(argv) for argv in steps)


class LaunchError(ValueError):
    """One failing herdr step; `tab_id`/`pane_id` are set once the tab exists."""

    def __init__(self, message, tab_id=None, pane_id=None):
        super().__init__(message)
        self.tab_id, self.pane_id = tab_id, pane_id


def _panes(text):
    try:
        return {p['pane_id']: p for p in json.loads(text)['result']['panes']}
    except (ValueError, KeyError, TypeError):
        raise LaunchError('herdr pane list: unexpected output (no result.panes JSON)') from None


def _find(obj, key):
    """First value of `key` anywhere in a JSON tree (the tab create reply's tab id, wherever it sits)."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = _find(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find(v, key)
            if found is not None:
                return found
    return None


def pane_at_shell(text):
    """True when one `herdr pane process-info` reply shows only shells in the pane's foreground."""
    try:
        info = json.loads(text)['result']['process_info']
        names = [p.get('name') for p in info.get('foreground_processes') or []]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return bool(names) and all(n in SHELLS for n in names)


def launch(plan, run=None, *, sleep=time.sleep, clock=time.monotonic, ready_seconds=PANE_READY_SECONDS):
    """Run the plan: list panes, create the tab, list again and find the new pane (the pane whose tab_id is
    the created tab's, else the one pane that appeared at the tab's cwd), wait up to `ready_seconds` for its
    foreground to be a shell (`herdr pane process-info`), start the agent in it (an `agent_pane_busy` answer is
    retried until the same deadline), send the prompt. Returns tab/pane/agent names. LaunchError (one line) at
    the first failing step; a tab this call created is closed first (`herdr tab close`), so no orphan tab
    remains. Only when that close fails do the message and the error's `tab_id`/`pane_id` name it."""
    run = _runner(run)
    create, panes_argv, start, prompt_argv = plan
    cwd, label = create[create.index('--cwd') + 1], create[create.index('--label') + 1]

    def attempt(argv, what):
        try:
            done = run(argv, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f'{what} failed: {exc}'
        if done.returncode != 0:
            return False, f'{what} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}'
        return True, done.stdout

    def step(argv, what):
        ok, out = attempt(argv, what)
        if not ok:
            raise LaunchError(out)
        return out

    def close(tab_id, pane_id, reason):
        if not tab_id:
            raise LaunchError(f'{reason}; the created tab (label {label}) has no known id — close it by hand',
                              pane_id=pane_id)
        ok, out = attempt(['herdr', 'tab', 'close', tab_id], 'herdr tab close')
        if not ok:
            raise LaunchError(f'{reason}; {out}: tab {tab_id} pane {pane_id} (label {label}) already exist — reuse or close them',
                              tab_id=tab_id, pane_id=pane_id)
        raise LaunchError(f'{reason}; tab {tab_id} (label {label}) closed')

    before = _panes(step(panes_argv, 'herdr pane list'))
    created = step(create, 'herdr tab create')
    try:
        tab_id = _find(json.loads(created), 'tab_id')
    except ValueError:
        tab_id = None
    try:
        after = _panes(step(panes_argv, 'herdr pane list'))
    except LaunchError as exc:
        close(tab_id, None, str(exc))
    new = [p for pid, p in after.items() if pid not in before]
    match = [p for p in new if tab_id and p.get('tab_id') == tab_id] or [p for p in new if p.get('cwd') == cwd] or new
    if len(match) != 1:
        close(tab_id, None, f'herdr tab create {label}: new pane not identified ({len(match)} candidates)')
    pane_id = match[0]['pane_id']
    tab_id = tab_id or match[0].get('tab_id')
    deadline = clock() + ready_seconds
    while True:
        ok, out = attempt(['herdr', 'pane', 'process-info', '--pane', pane_id], 'herdr pane process-info')
        if ok and pane_at_shell(out):
            break
        if clock() >= deadline:
            close(tab_id, pane_id, f'pane {pane_id} is not an available shell after {ready_seconds:g} s')
        sleep(PANE_POLL_SECONDS)
    argv = [pane_id if a == PANE_PLACEHOLDER else a for a in start]
    while True:
        ok, out = attempt(argv, 'herdr agent start')
        if ok:
            break
        if not any(m in out for m in PANE_BUSY_MARKERS) or clock() >= deadline:
            close(tab_id, pane_id, out)
        sleep(PANE_POLL_SECONDS)
    ok, out = attempt(prompt_argv, 'herdr agent prompt')
    if not ok:
        close(tab_id, pane_id, out)
    return {'tab_id': tab_id, 'pane_id': pane_id, 'agent': start[3], 'label': label}
