"""Standalone console Doctor (`bin/n2l_doctor`): diagnose, recover, or spawn the Doctor crewmate, with or without a TUI.

`diagnose` is read-only: running console instances (control-socket discovery), the native owner and guest guard
records, a Windows-side PID/device check for an unresolved native owner, the FTDI LatencyTimer (registry read),
the attached TUI's status, and the last fault of the newest session `events.jsonl`. Each finding carries its
recommended recovery and who may run it.

`recover` runs one recommended plan through the attached TUI CLI only (`n2l_console_cli.Client`); it never opens
a COM port. Software steps ask first (`--yes` skips); quitting or relaunching the owner's TUI needs a typed yes
or `--restart-tui`; board steps also need `--board` and always ask. The one
file action is moving a verified-released native owner record into `workdir/console/doctor/<stamp>/`. Guest
quarantine records are never touched. `agent` writes a Doctor bundle (`n2l_console_doctor.write_bundle`) from
these facts and launches the Doctor crewmate with the same Herdr plan as the TUI's Doctor button.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from src.nand2linux.tools import n2l_console as core   # noqa: E402
from src.nand2linux.tools import n2l_console_doctor as doctor   # noqa: E402

SCHEMA = 1
SETTINGS = Path('workdir/launchers/n2l_tui.json')
SESSION_GLOBS = ('workdir/console/*/session-*/events.jsonl', 'workdir/console-control/*/session-*/events.jsonl')
EVENTS_TAIL_BYTES = 1 << 20
WINDOWS_TIMEOUT = 30
STILL_ACTIVE = 259                       # GetExitCodeProcess: the process has not exited
# The production image's payload files inside --payload-dir, by N2DMA role (n2l_dma_codec.ROLE_IDS order).
PAYLOAD_NAMES = {'firmware': 'fw_jump.bin', 'kernel': 'Image', 'dtb': 'nand2linux_2m.dtb'}
STEP_TIMEOUTS = {'console.sync': 90, 'pipeline.program': 180, 'console.command.dma-load': 600, 'app.quit': 10}
RELAUNCH_SECONDS = 60
ACTIVE_JOB_STATES = ('running', 'cancelling', 'awaiting_confirmation')
ERROR_INVALID_PARAMETER = 87             # OpenProcess: no process has this PID
# The console's own fault texts (lowercase substrings) behind each classification; anything else is unclassified
# and goes to the Doctor crewmate. Loader/DMA/monitor faults (n2l_console, n2l_console_loader, n2l_console_dma,
# n2l_dma_transfer) mean Linux is not running; the shell-exchange faults (n2l_console Session) mean it may be.
NOT_LINUX_TEXTS = ('post-dma', 'post-g strict linux synchronization failed', 'linux sync forbidden', 'loader',
                   'boot dma', 'dma clock/deadline', 'short/late dma', 'invalid dma read', 'insufficient dma guard',
                   'reset/reidentify', 'monitor halted', 'monitor report', 'monitor output is not a report')
SYNC_TEXTS = ('status/prompt mismatch', 'deadline waiting for', 'echo mismatch', 'unconsumed bytes', 'sync body not empty',
              'shell echo', 'reply completed after deadline')
SHELLS = doctor.SHELLS
# The TUI's own words for its in-memory guest block (Controller.live_blocked): the bridge/live failure suffix,
# the submit refusal, the live-quarantine sample state and the Connect / Disconnect refusals (bridge_actions).
# Bridge VGA readout faults (n2l_bridge_stream / n2l_bridge_session, local-N2L-VGA-TOLERANT-01). A lost or corrupt
# readout frame is dropped without a fault; these remain faults, raised inside the bridge operation, so the TUI's
# failed-operation rule latches its in-memory guest block (live_blocked): recover with a TUI restart, then Connect+Sync.
VGA_READOUT_TEXTS = ('no frame published', 'frame auxiliary response missing', 'frame auxiliary sequence/deadline mismatch',
                     'frame cancellation unproven', 'frame terminated:', 'identity/address/order mismatch',
                     'rejected cancellation without complete matching done', 'bridge readout resync failed',
                     'consecutive frames; link unusable')
VGA_BLOCK_KINDS = ('vga-frame-crc', 'vga-readout')
MEMORY_BLOCK_MARKERS = ('guest state unresolved, no reconnect/sync', 'live state unresolved: no reconnect/sync',
                        'guest quarantine possible', 'Guest state unresolved; read-only observation only',
                        'Native close only; guest quarantine remains')
QUARANTINE_PROCEDURE = (
    'Owner-only procedure (never automatic): the guest never proved its handoff, so every write is refused. '
    'If events/rx and the current prompt echo PROVE the guest is at its shell prompt, a new '
    'workdir/live-recovery-prepNN/ records GUARD_RELEASE.md (record path, sha256, owner, port, contract, the proof) '
    'and archive/ holds the byte-for-byte copy plus the record renamed released-<name>.moved (precedent '
    'workdir/live-recovery-prep07/). Otherwise the reviewed owner-bound STOP handback (prep05/prep07 runners, '
    'constants-only copy, independently reviewed, run once). See .agents/skills/console-doctor/SKILL.md.')

# Recovery plans: authority and the recommendation printed for a finding.
PLANS = {
    'none': ('none', 'nothing to do'),
    'sync': ('software', 'Sync (console.sync)'),
    'connect-sync': ('software', 'Connect, then Sync'),
    'interrupt-reconnect-sync': ('software', 'Ctrl-C where the console admits it, Disconnect, Connect, Listen 0.5 s, Sync'),
    'interrupt-sync': ('software', 'Wait for the program to exit, or Ctrl-C, Return (bridge) and Sync'),
    'native-release': ('software', 'Verified release: quit the TUI, prove the native PID is gone and the FTDI device '
                                   'is free, then move the record to workdir/console/doctor/<stamp>/retired-native-owner/'),
    'native-manual': ('owner-only', 'The record carries no native PID/start token, so this tool cannot prove the '
                                    'release: the owner or firstmate verifies the Windows side by hand and moves it'),
    'board-reload': ('board', 'Program the SOF, Connect, DMA-load the production profile, Sync (board action: --board)'),
    'quarantine-procedure': ('owner-only', QUARANTINE_PROCEDURE),
    'tui-restart': ('software', 'The TUI holds the guest unresolved in memory (no guard record on disk), so it refuses '
                                'Connect and Disconnect: quit it (app.quit), start a new one (the same command in its '
                                'Herdr pane, or bin/n2l_tui), then Connect + Sync'),
    'start-tui': ('software', 'Start the console (bin/n2l_app), then rerun bin/n2l_doctor'),
    'agent': ('software', 'Unclassified: spawn the Doctor crewmate (bin/n2l_doctor agent)'),
    'latency': ('owner-only', 'Optional: set the FTDI LatencyTimer to 1 ms (Device Manager, admin) for COM speed; '
                              'DMA loads are qualified at 1 ms with the handoff guard'),
}

# Read-only; run by the configured native Windows python. Prints one JSON object: FTDIBUS serial and LatencyTimer
# of the COM port, the recorded PID's state (argv: PORT PID|- device|none RECORDED_START), and, only when asked and
# the PID is proven gone, whether the FTDI driver DLL (ftd2xx.dll) can open-and-close the cable (not held). This is a
# read-only diagnostic, not a serial backend (the D2XX backend was removed, local-N2L-HOST-D2XX-REMOVE-01).
_WINDOWS_CHECK = r"""
import ctypes, json, sys
from ctypes import wintypes
port, pid, probe = sys.argv[1], sys.argv[2], sys.argv[3] == 'device'
out = {'port': port, 'serial': None, 'latency_ms': None, 'pid': None, 'device': None, 'errors': []}
try:
    import winreg
    root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Enum\FTDIBUS')
    index = 0
    while True:
        try: name = winreg.EnumKey(root, index)
        except OSError: break
        index += 1
        parts = name.split('+')
        if len(parts) != 3 or parts[0].upper() != 'VID_0403' or parts[1].upper() != 'PID_6001': continue
        try:
            with winreg.OpenKey(root, name + r'\0000\Device Parameters') as key:
                if winreg.QueryValueEx(key, 'PortName')[0] != port: continue
                out['serial'] = parts[2]
                out['latency_ms'] = int(winreg.QueryValueEx(key, 'LatencyTimer')[0])
        except OSError as exc: out['errors'].append(name + ': ' + str(exc))
except OSError as exc: out['errors'].append('FTDIBUS registry: ' + str(exc))
gone = False
if pid != '-':
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    handle = k32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        error = ctypes.get_last_error()
        out['pid'] = {'running': None, 'open_error': error}
        gone = error == 87                                  # ERROR_INVALID_PARAMETER: no such process
    else:
        code = wintypes.DWORD()
        exit_ok = bool(k32.GetExitCodeProcess(handle, ctypes.byref(code)))
        times = [wintypes.FILETIME() for _ in range(4)]
        times_ok = bool(k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)))
        k32.CloseHandle(handle)
        start = format((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime, 'x') if times_ok else None
        out['pid'] = {'running': (code.value == 259) if exit_ok else None, 'exit_code': code.value if exit_ok else None,
                      'start': start}
        recorded = sys.argv[4].lstrip('0') if len(sys.argv) > 4 else ''
        gone = ((exit_ok and code.value != 259)                            # the process has exited
                or bool(start and recorded and start.lstrip('0') != recorded))  # the PID now names another process
out['pid_gone_native'] = gone
if probe and out['serial'] and gone:
    try:
        ftdi = ctypes.WinDLL('ftd2xx.dll')
        serial = out['serial']
        attempts = []
        for candidate in dict.fromkeys([serial[:-1] if serial.endswith('A') else serial, serial]):
            handle = ctypes.c_void_p()
            status = ftdi.FT_OpenEx(ctypes.c_char_p(candidate.encode()), 1, ctypes.byref(handle))
            if status == 0:
                ftdi.FT_Close(handle)
                out['device'] = {'free': True, 'serial': candidate}
                break
            attempts.append({'serial': candidate, 'status': status})
        else:
            out['device'] = {'free': False, 'attempts': attempts}
    except OSError as exc: out['errors'].append('ftd2xx: ' + str(exc))
print(json.dumps(out))
"""


class DoctorError(Exception):
    """A recover step or gate refused; the message is one line for the owner."""


def repository_root():
    """The main repository (the owner records' `workdir/`), shared by every worktree."""
    return core.ownership_directory().parents[1]


def read_settings(repo_root):
    path = Path(repo_root) / SETTINGS
    try:
        data = json.loads(path.read_text()) if path.is_file() and not path.is_symlink() else {}
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Env:
    """Every outside effect behind one injectable object; tests replace the callables with fakes."""

    def __init__(self, repo_root=None, *, owners_dir=None, settings=None, windows_python=None, port=None, instance=None,
                 discover=None, client=None, windows=None, run=None, process=None, sleep=time.sleep, clock=time.monotonic):
        self.repo_root = Path(repo_root) if repo_root else repository_root()
        self.owners_dir = Path(owners_dir) if owners_dir else self.repo_root / 'workdir/n2l-console-owners'
        self.settings = read_settings(self.repo_root) if settings is None else dict(settings)
        self.windows_python = windows_python or self.settings.get('windows_python') or None
        self.port = port or self.settings.get('port') or None
        self.instance = instance
        self.discover = discover or self._discover
        self.client = client or self._client
        self.windows = windows or self._windows
        self.process = process or self._process
        self.run, self.sleep, self.clock = run, sleep, clock

    @staticmethod
    def _process(pid):
        """argv and cwd of a local process from /proc; None when it cannot be read."""
        try:
            argv = [a.decode() for a in Path(f'/proc/{int(pid)}/cmdline').read_bytes().split(b'\0') if a]
            return {'argv': argv, 'cwd': os.readlink(f'/proc/{int(pid)}/cwd')} if argv else None
        except (OSError, ValueError, TypeError):
            return None

    def herdr(self, *args):
        """One herdr CLI call; its JSON `result`, or ValueError naming the failure."""
        try:
            done = (self.run or subprocess.run)(['herdr', *args], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f'herdr {args[0]} failed: {exc}') from None
        if done.returncode != 0:
            raise ValueError(f"herdr {' '.join(args[:2])} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}")
        try:
            return json.loads(done.stdout).get('result') or {}
        except (ValueError, AttributeError):
            raise ValueError(f"herdr {' '.join(args[:2])}: output is not JSON") from None

    @staticmethod
    def _discover():
        from src.nand2linux.tools.n2l_console_control import discover
        return discover()

    @staticmethod
    def _client(instance):
        return MemoryClient(instance)

    def _windows(self, port, pid, probe_device, start=None):
        """The read-only Windows check; ValueError names why it could not run."""
        if not self.windows_python or not Path(self.windows_python).is_file():
            raise ValueError('no native Windows python (settings windows_python or --windows-python)')
        try:
            done = subprocess.run([self.windows_python, '-I', '-c', _WINDOWS_CHECK, port, str(pid or '-'),
                                   'device' if probe_device else 'none', str(start or '')],
                                  capture_output=True, text=True, timeout=WINDOWS_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f'Windows check failed: {exc}') from None
        if done.returncode != 0:
            raise ValueError(f'Windows check exited {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}')
        try:
            return json.loads(done.stdout)
        except ValueError:
            raise ValueError('Windows check: output is not JSON') from None


class MemoryClient:
    """`n2l_console_cli.Client`'s attach/call protocol with the attachment held in memory: the Doctor leaves no
    session file behind (its credentials die with the process). Same requests, same control socket."""

    def __init__(self, instance):
        self.instance, self.session = instance, None

    def attach(self):
        from src.nand2linux.tools.n2l_console_control import ControlError, discover, rpc
        choices = [x for x in discover() if x['instance'] == self.instance]
        if len(choices) != 1:
            raise ControlError('not_found', 'no matching live console')
        response = rpc(choices[0]['socket'], {'v': 1, 'id': 1, 'op': 'attach', 'instance': self.instance})
        if response.get('ok'):
            self.session = dict(response['result'], socket=choices[0]['socket'])
        return response

    def call(self, op, **fields):
        from src.nand2linux.tools.n2l_console_control import rpc
        if self.session is None:
            reply = self.attach()
            if not reply.get('ok'):
                return reply
        number = self.session['next_id']
        self.session['next_id'] = number + 1
        request = {'v': 1, 'id': number, 'op': op, **{k: v for k, v in self.session.items() if k not in ('socket', 'next_id')},
                   **fields}
        response = rpc(self.session['socket'], request)
        if response.get('ok') and op == 'take-control':
            self.session['generation'] = response['result']['generation']
        return response


# ---- facts (read-only) ------------------------------------------------------------------------------------------

def native_record(path):
    """The owner record's safe facts: state, pid and start time; the token is read but never returned."""
    path = Path(path)
    out = {'path': str(path), 'exists': path.is_file(), 'port': path.stem}
    if not out['exists']:
        return out
    try:
        raw = path.read_bytes()
        out['sha256'] = hashlib.sha256(raw).hexdigest()
        value = json.loads(raw)
    except (OSError, ValueError) as exc:
        out.update(error=str(exc), state=None)
        return out
    out['state'] = str(value.get('state', ''))
    identity = str(value.get('native_pid_start_token') or '')
    match = re.fullmatch(r'([1-9][0-9]*):([0-9a-f]+):.*', identity)
    out['pid'], out['start'] = (int(match[1]), match[2]) if match else (None, None)
    return out


def newest_events(roots):
    paths = [p for root in dict.fromkeys(str(r) for r in roots) for pattern in SESSION_GLOBS for p in Path(root).glob(pattern)]
    return max(paths, key=lambda p: p.stat().st_mtime, default=None)


def last_fault(path):
    """The last `fault` event of one events.jsonl (tail only) and whether a later `mode linux` proved recovery."""
    if path is None:
        return None
    path = Path(path)
    try:
        with path.open('rb') as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - EVENTS_TAIL_BYTES))
            lines = stream.read().decode('utf-8', 'replace').splitlines()
    except OSError as exc:
        return {'path': str(path), 'error': str(exc)}
    fault, cleared = None, False
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get('kind') == 'fault':
            fault, cleared = {'reason': str(event.get('reason', ''))[:1024], 't': event.get('t')}, False
        elif event.get('kind') == 'mode' and event.get('mode') == 'linux' and fault:
            cleared = True
    return {'path': str(path), 'fault': fault, 'cleared': cleared}


def pid_gone(record, check):
    """True only on positive evidence: OpenProcess answered ERROR_INVALID_PARAMETER (no such PID); or the PID opened
    and GetExitCodeProcess succeeded with an exit code other than STILL_ACTIVE (it has exited); or GetProcessTimes
    succeeded with a creation time other than the recorded one (the PID was reused). A failed read (reported as
    None) or a running process with the recorded start time is not proof."""
    state = (check or {}).get('pid')
    if not state or record.get('pid') is None:
        return False
    if 'open_error' in state:
        return state['open_error'] == ERROR_INVALID_PARAMETER   # access denied or any other error proves nothing
    code = state.get('exit_code')
    if type(code) is int and code != STILL_ACTIVE:
        return True
    start, recorded = str(state.get('start') or '').lstrip('0'), str(record.get('start') or '').lstrip('0')
    return bool(start and recorded and start != recorded)       # both creation times read, and they differ


def tui_state(env, instances):
    """Attach to the one selected instance and read `state`; (instance, client, state or None, error)."""
    chosen = [i for i in instances if not env.instance or i.get('instance') == env.instance]
    if len(chosen) != 1:
        return None, None, None, (f'{len(chosen)} console instances match; pass --instance' if chosen else None)
    instance = chosen[0]
    try:
        client = env.client(instance['instance'])
        reply = client.call('state')
    except (ValueError, OSError) as exc:
        return instance, None, None, f'attach/state failed: {exc}'
    if not reply.get('ok'):
        return instance, client, None, f"state refused: {json.dumps(reply.get('error'))[:200]}"
    return instance, client, reply['result'], None


def memory_block(client, state):
    """Evidence of the TUI's in-memory guest block, read without control: its transcript messages and VGA sample
    state (Inspect actions), and, only when this client already owns control, a refused Connect while the console
    is disconnected, idle and not native-unknown (a non-owner's capabilities say only `not_owner`)."""
    found = []

    def value(name, args=None):
        try:
            reply = client.call('action', name=name, args=args or {})
        except (ValueError, OSError):
            return {}
        return ((reply.get('result') or {}).get('value') or {}) if reply.get('ok') else {}
    messages, offset = [], 0
    for _ in range(4):                      # the TUI retains 100 messages; pages hold at most 64
        page = value('view.transcript-page', {'kind': 'messages', 'offset': offset, 'limit': 64})
        messages += page.get('entries') or []
        if not page.get('entries') or page.get('next', 0) >= page.get('total', 0):
            break
        offset = page['next']
    texts = [('transcript', str(m)) for m in messages] + [('vga', str(value('view.vga').get('sample_state') or ''))]
    for source, text in texts:
        for marker in MEMORY_BLOCK_MARKERS:
            if marker in text and (source, marker) not in [(f['source'], f['marker']) for f in found]:
                found.append({'source': source, 'marker': marker, 'text': text[:300]})
    s = state.get('status') or {}
    if (state.get('control') or {}).get('is_owner') and s.get('connection') in ('disconnected', 'closed') and not state.get('busy'):
        try:
            caps = client.call('capabilities')
            connect = ((caps.get('result') or {}).get('console.connect') or {}) if caps.get('ok') else {}
        except (ValueError, OSError):
            connect = {}
        if connect and not connect.get('available'):
            found.append({'source': 'capabilities', 'marker': 'console.connect unavailable while disconnected and idle',
                          'text': json.dumps(connect.get('reason'))[:300]})
    return found


def gather(env, *, probe_device=True, quiet_instance=None):
    """Every read-only fact; the Windows device probe runs only for an unresolved record with no console running.
    `quiet_instance` names the one running console known to hold no transport (the TUI's Script Doctor asking
    about itself while disconnected and idle); it alone does not stop the probe."""
    facts = {'repo_root': str(env.repo_root), 'owners_dir': str(env.owners_dir), 'port': env.port}
    try:
        instances = list(env.discover())
        facts['instances'] = [{k: i.get(k) for k in ('instance', 'pid', 'checkout', 'started_at', 'mode')} for i in instances]
        facts['discover_error'] = None
    except (ValueError, OSError) as exc:
        instances, facts['instances'], facts['discover_error'] = [], [], str(exc)
    instance, client, state, error = tui_state(env, instances)
    facts['tui'] = None if state is None else {
        'instance': instance['instance'], 'pid': instance.get('pid'), 'checkout': instance.get('checkout'),
        'status': state.get('status') or {}, 'busy': state.get('busy'), 'control': state.get('control'),
        'pipeline': state.get('pipeline') or [], 'files_child': (state.get('files') or {}).get('child'),
        'view': state.get('view'), 'memory_block': memory_block(client, state),
        'active_jobs': [{k: j.get(k) for k in ('job', 'action', 'state')} for j in state.get('jobs') or []
                        if j.get('state') in ACTIVE_JOB_STATES]}
    facts['tui_error'] = error
    ports = sorted({p.stem for p in env.owners_dir.glob('COM*.json')} | ({env.port} if env.port else set()))
    facts['native_owners'] = [native_record(env.owners_dir / f'{p}.json') for p in ports]
    facts['guest_guards'] = [doctor.read_record(p) for p in sorted(env.owners_dir.glob('guest-*.json'))]
    facts['windows'] = {}
    live = bool(instances)
    holders = [i for i in instances if quiet_instance is None or i.get('instance') != quiet_instance]
    for record in facts['native_owners']:
        if not record['exists'] and record['port'] != env.port:
            continue
        unknown = record['exists'] and native_unknown(record, live)
        try:
            check = env.windows(record['port'], record.get('pid') if unknown else None, probe_device and unknown and not holders,
                                record.get('start') if unknown else None)
            check['pid_gone'] = pid_gone(record, check) if unknown else None
            check['device_free'] = bool((check.get('device') or {}).get('free')) if unknown and not holders else None
        except ValueError as exc:
            check = {'error': str(exc)}
        facts['windows'][record['port']] = check
    roots = [env.repo_root] + ([Path(facts['tui']['checkout'])] if facts['tui'] and facts['tui'].get('checkout') else [])
    facts['events'] = last_fault(newest_events(roots))
    return facts, client


def native_unknown(record, live):
    """An existing record is unresolved unless it says `open` while a console process is running."""
    return not (str(record.get('state')) == 'open' and live)


# ---- classification ---------------------------------------------------------------------------------------------

def fault_kind(text):
    """(kind, plan) for one fault string; order matters (a DMA 'sync failed' is a reload, not a sync)."""
    t = str(text or '').lower()
    if 'native ownership' in t:
        return 'native-unknown', 'native-release'
    if 'guest state unresolved' in t or 'quarantine' in t or 'live lease uncertain' in t:
        return 'guest-quarantine', 'quarantine-procedure'
    if 'payload crc mismatch' in t or 'frame decode failed' in t:
        return 'vga-frame-crc', 'tui-restart'
    if any(k in t for k in VGA_READOUT_TEXTS):
        return 'vga-readout', 'tui-restart'
    if any(k in t for k in NOT_LINUX_TEXTS):
        return 'not-linux', 'board-reload'
    if any(k in t for k in SYNC_TEXTS):
        return 'sync-mismatch', 'interrupt-reconnect-sync'
    return 'unclassified', 'agent'


def finding(check, status, observed, plan='none', kind=None):
    authority, recovery = PLANS[plan]
    return {'check': check, 'status': status, 'kind': kind, 'observed': observed, 'plan': plan,
            'authority': authority, 'recovery': recovery}


def program_running(tui):
    chip = next((c for c in tui['pipeline'] if c.get('key') == 'program'), None)
    return bool(chip and chip.get('state') == 'running') or 'RUNNING' in str(tui.get('files_child') or '')


def classify(facts):
    """Findings in board order; `status` is ok, info or fault. Pure function of `facts`."""
    out = []
    live = bool(facts['instances'])
    if facts.get('discover_error'):
        out.append(finding('tui', 'fault', f"discovery failed: {facts['discover_error']}", 'agent', 'discover'))
    elif not live:
        out.append(finding('tui', 'info', 'no console TUI is running', 'start-tui', 'no-tui'))
    else:
        names = ', '.join(f"{i['instance']} (pid {i.get('pid')}, {i.get('checkout')})" for i in facts['instances'])
        out.append(finding('tui', 'ok' if facts['tui'] else 'info', f'running: {names}'
                           + (f"; {facts['tui_error']}" if facts.get('tui_error') else '')))
    for record in facts['native_owners']:
        check = facts['windows'].get(record['port']) or {}
        if not record['exists']:
            out.append(finding(f"native-owner {record['port']}", 'ok', 'no native owner record (port released)'))
        elif not native_unknown(record, live):
            out.append(finding(f"native-owner {record['port']}", 'ok', 'open, held by the running console'))
        else:
            proof = ('not checked: ' + check['error'] if check.get('error') else
                     f"PID {record.get('pid')} gone: {check.get('pid_gone')}, device free: "
                     f"{'not probed while a console runs' if check.get('device_free') is None else check['device_free']}")
            state = record.get('state') or record.get('error')
            if state == 'open':
                state = 'open, but no console process is running (exited without close)'
            state = str(state).removeprefix('native ownership unknown: ')
            tui = facts.get('tui') or {}
            connection = (tui.get('status') or {}).get('connection')
            busy = bool(tui.get('busy') or tui.get('active_jobs'))
            # The TUI must agree that ownership is unresolved: no console at all, or close-unknown, or idle and
            # disconnected. Anything else (a connect writes `starting; ownership unknown` for ~5 s) is transient.
            agrees = (not live or connection == 'close-unknown'
                      or (tui and connection in ('disconnected', 'closed') and not busy))
            if not agrees:
                out.append(finding(f"native-owner {record['port']}", 'info', f'{state}: the console does not report it '
                                   f"unresolved (connection {connection or 'not attached'}, busy {busy}); a connect may be "
                                   'in progress; diagnose again when it is idle', 'none', 'native-transient'))
            elif record.get('pid') is None:
                out.append(finding(f"native-owner {record['port']}", 'fault', f'native ownership unknown: {state}; no '
                                   'native PID recorded', 'native-manual', 'native-unknown'))
            else:
                out.append(finding(f"native-owner {record['port']}", 'fault', f'native ownership unknown: {state}; {proof}',
                                   'native-release', 'native-unknown'))
        latency = check.get('latency_ms')
        if latency is not None:
            out.append(finding(f"latency {record['port']}", 'ok' if latency == 1 else 'info',
                               f"FTDI {check.get('serial')} LatencyTimer {latency} ms", 'none' if latency == 1 else 'latency'))
    for guard in facts['guest_guards']:
        content = guard.get('content') or {}
        out.append(finding('guest-guard', 'fault', f"quarantine {guard['path']} (port {content.get('port')}, "
                           f"operation {content.get('operation')})", 'quarantine-procedure', 'guest-quarantine'))
    tui = facts.get('tui')
    if tui:
        s = tui['status']
        text = f"connection {s.get('connection')}, mode {s.get('mode')}, health {s.get('health')}"
        kind, plan = fault_kind(s['fault']) if s.get('fault') else (None, None)
        markers = tui.get('memory_block') or []
        # A failed bridge/live operation that faults the session sets the TUI's in-memory guest block (its
        # failed-operation rule), so a VGA frame fault implies it even when the marker has left the transcript.
        blocked = (markers or kind in VGA_BLOCK_KINDS or s.get('health') == 'quarantined' or kind == 'guest-quarantine')
        live = s.get('connection') == 'connected' and s.get('mode') in ('live', 'bridge', 'files')
        if blocked and not facts['guest_guards'] and s.get('connection') != 'close-unknown':
            evidence = '; '.join(f"{m['source']}: {m['marker']}" for m in markers) or f"fault: {s.get('fault')}"
            if live:
                out.append(finding('tui-state', 'fault', f'{text}; guest unresolved in memory ({evidence}) with a live '
                                   'session: end it only with the graceful STOP (board action, offered by the Doctor)',
                                   'agent', 'guest-unresolved-live'))
            else:
                out.append(finding('tui-state', 'fault', f'{text}; guest unresolved in memory, no guard record on disk '
                                   f'({evidence})', 'tui-restart', 'guest-unresolved-memory'))
        elif s.get('fault'):
            if plan == 'tui-restart' and facts['guest_guards']:
                plan, kind = 'quarantine-procedure', 'guest-quarantine'     # a guard on disk outlives any restart
            out.append(finding('tui-state', 'fault', f"{text}; fault: {s['fault']}", plan, kind))
        elif s.get('connection') == 'close-unknown':
            record = next((r for r in facts['native_owners'] if r['port'] == s.get('port') and r['exists']), None)
            provable = record is None or record.get('pid') is not None
            out.append(finding('tui-state', 'fault', text, 'native-release' if provable else 'native-manual', 'native-unknown'))
        elif s.get('health') == 'quarantined':
            out.append(finding('tui-state', 'fault', text, 'quarantine-procedure', 'guest-quarantine'))
        elif s.get('connection') in ('disconnected', 'closed'):
            out.append(finding('tui-state', 'info', text, 'connect-sync', 'disconnected'))
        elif s.get('mode') in ('loader', 'monitor') or str(s.get('mode')).startswith('loader'):
            out.append(finding('tui-state', 'fault', text + ' (not Linux)', 'board-reload', 'not-linux'))
        elif s.get('mode') in ('unknown', 'boot-pending'):
            out.append(finding('tui-state', 'info', text + ' (prompt not verified)', 'sync', 'unsynced'))
        else:
            out.append(finding('tui-state', 'ok', text))
        if program_running(tui):
            out.append(finding('program', 'info', 'a program is still running on Linux', 'interrupt-sync', 'program-running'))
    events = facts.get('events')
    if events and events.get('fault'):
        reason = events['fault']['reason']
        kind, plan = fault_kind(reason)
        where = f"last fault in {events['path']}: {reason}"
        if events.get('cleared'):
            out.append(finding('events', 'ok', where + ' (a later sync proved Linux)'))
        elif tui:
            out.append(finding('events', 'info', where + ' (history; the live TUI state above is authoritative)', 'none', kind))
        else:
            out.append(finding('events', 'fault', where + ' (no console running: start it first)',
                               'start-tui' if plan == 'tui-restart' else plan, kind))
    elif events and events.get('error'):
        out.append(finding('events', 'info', f"{events['path']}: {events['error']}"))
    return out


def primary(findings):
    """The one plan `recover` runs: quarantine blocks everything, then native release, then the TUI's own state."""
    faults = [f for f in findings if f['status'] in ('fault', 'info') and f['plan'] not in ('none', 'latency')]
    for plan in ('quarantine-procedure', 'native-release', 'native-manual'):
        match = next((f for f in faults if f['plan'] == plan), None)
        if match:
            return match
    for check in ('tui-state', 'program', 'events', 'tui'):
        match = next((f for f in faults if f['check'] == check), None)
        if match:
            return match
    return None


# ---- presentation -----------------------------------------------------------------------------------------------

def table(findings):
    mark = {'ok': 'OK   ', 'info': 'INFO ', 'fault': 'FAULT'}
    lines = []
    for f in findings:
        lines.append(f"[{mark[f['status']]}] {f['check']}: {f['observed']}")
        if f['plan'] != 'none':
            lines.append(f"        recommended ({f['authority']}): {f['recovery']}")
    return '\n'.join(lines)


def report(facts, findings):
    return doctor.redacted({'schema': SCHEMA, 'findings': findings, 'recommended': primary(findings), 'facts': facts})


# ---- recover ----------------------------------------------------------------------------------------------------

class Recover:
    """One plan through the attached CLI. `ask(text, board)` is the confirmation gate; `say` prints progress."""

    def __init__(self, env, client, facts, *, yes=False, board=False, restart_tui=False, payload_dir=None, ask=None, say=None):
        self.env, self.client, self.facts = env, client, facts
        self.yes, self.board, self.restart_tui_ok, self.payload_dir = yes, board, restart_tui, payload_dir
        self.ask = ask or self._ask
        self.say = say or (lambda text: print(text, file=sys.stderr, flush=True))
        self.log, self.controlled = [], False

    def _ask(self, text, level):
        """`level`: `software` (--yes skips), `tui` (quitting or relaunching the owner's TUI: only --restart-tui
        skips) or `board` (never skipped). An unskipped prompt needs a terminal; `tui`/`board` need a typed yes."""
        if (level == 'software' and self.yes) or (level == 'tui' and self.restart_tui_ok):
            self.say(f"{text} [{'--yes' if level == 'software' else '--restart-tui'}]")
            return True
        if not sys.stdin.isatty():
            self.say(f'{text} -> refused (no terminal to confirm'
                     + ('; pass --restart-tui to allow it)' if level == 'tui' else ')'))
            return False
        answer = input(f"{text} {'[y/N]' if level == 'software' else 'type yes to run'}: ").strip().lower()
        return answer in ('y', 'yes') if level == 'software' else answer == 'yes'

    def confirm(self, text, level='software'):
        if not self.ask(text, level):
            self.log.append({'step': text, 'outcome': 'declined'})
            raise DoctorError(f'declined: {text}; nothing further was run')

    def call(self, op, **fields):
        try:
            reply = self.client.call(op, **fields)
        except (ValueError, OSError) as exc:
            raise DoctorError(f"{op} {fields.get('name', '')} failed: {exc}") from None
        if not reply.get('ok'):
            error = json.dumps(reply.get('error'))[:300]
            hint = ('; the TUI holds the guest unresolved in memory: bin/n2l_doctor recover (plan tui-restart)'
                    if any(m in error for m in MEMORY_BLOCK_MARKERS) and not self.facts.get('guest_guards') else '')
            raise DoctorError(f"{op} {fields.get('name', '')} refused: {error}{hint}")
        return reply.get('result') or {}

    def status(self):
        return self.call('state').get('status') or {}

    def take_control(self):
        if not self.controlled:
            self.confirm('Take control of the console from the TUI (the human view keeps running; released at the end)')
            self.call('take-control', mode='cli')
            self.controlled = True

    def settle(self, confirmations, board, seen):
        for c in confirmations:
            if c['token'] in seen:
                continue
            seen.add(c['token'])
            effect = {k: v for k, v in c.items() if k != 'token'}
            if not self.ask(f'  TUI confirmation: {json.dumps(effect, sort_keys=True)[:600]}\n  Confirm it?',
                            'board' if board else 'software'):
                self.call('action', name='app.reject-confirmation', args={'token': c['token']})
                raise DoctorError('TUI confirmation rejected; the step did not run')
            self.call('confirm', token=c['token'])

    def action(self, name, args=None, *, board=False, why=''):
        """One confirmed action; waits for its job; succeeded or DoctorError (never retried)."""
        self.confirm(f"{'BOARD ' if board else ''}step: {name} {json.dumps(args or {})}{' — ' + why if why else ''}",
                     'board' if board else 'software')
        result = self.call('action', name=name, args=args or {})
        seen = set()
        self.settle(result.get('confirmations') or [], board, seen)
        job = result.get('job')
        outcome = 'accepted'
        if job:
            deadline = self.env.clock() + STEP_TIMEOUTS.get(name, 60)
            while True:
                view = self.call('job', job=job)
                if view.get('state') == 'awaiting_confirmation':
                    self.settle(self.call('state').get('confirmations') or [], board, seen)
                elif view.get('state') not in ('running', 'cancelling'):
                    break
                if self.env.clock() >= deadline:
                    raise DoctorError(f'{name}: job {job} still active after {STEP_TIMEOUTS.get(name, 60)} s; '
                                      'inspect before any further action (not repeated)')
                self.env.sleep(0.2)
            outcome = view.get('state')
            if outcome != 'succeeded':
                self.log.append({'step': name, 'outcome': outcome, 'error': view.get('error')})
                raise DoctorError(f"{name}: job {outcome}: {json.dumps(view.get('error'))[:300]}; stopped (no retry)")
        self.log.append({'step': name, 'outcome': outcome})
        self.say(f'  {name}: {outcome}')
        return result

    def interrupt(self):
        """Ctrl-C only where the console admits it: keyboard input of a live mirror, or a verified Linux shell."""
        caps = self.call('capabilities')
        if (caps.get('input.send') or {}).get('available') or (caps.get('input.enter') or {}).get('available'):
            self.action('input.enter')
            self.action('input.send', {'hex': '03'}, why='Ctrl-C to the foreground program')
            self.action('input.leave')
        elif self.status().get('mode') == 'linux' and self.status().get('health') == 'ok':
            self.action('console.command.key', {'arguments': '03'}, why='Ctrl-C on the Linux console')
        else:
            self.say('  Ctrl-C skipped: the console admits it only in keyboard mode or on a verified shell '
                     '(a faulted or unsynced session refuses input)')
            self.log.append({'step': 'interrupt', 'outcome': 'skipped'})

    def reconnect(self):
        if self.status().get('connection') not in ('disconnected', 'closed'):
            self.action('console.disconnect')
        self.action('console.command.connect')

    def dma_arguments(self):
        if not self.payload_dir:
            raise DoctorError('board reload needs --payload-dir with ' + ', '.join(PAYLOAD_NAMES.values()))
        return payload_arguments(self.payload_dir)

    def require_idle(self, connections, why):
        """A fresh `state`: the TUI must be idle (not busy, no running job) with its connection in `connections`."""
        state = self.call('state')
        s = state.get('status') or {}
        jobs = [j for j in state.get('jobs') or [] if j.get('state') in ACTIVE_JOB_STATES]
        if state.get('busy') or jobs or s.get('connection') not in connections:
            raise DoctorError(f"{why} refused: the console is busy {bool(state.get('busy'))}, running jobs "
                              f"{[j.get('action') or j.get('job') for j in jobs]}, connection {s.get('connection')} "
                              f"(needs idle and {'/'.join(connections)}); nothing was quit")
        return s

    def quit_tui(self, why):
        """Quit the owner's TUI: a `tui`-level confirmation (never skipped by --yes), then app.quit."""
        self.confirm(f'step: app.quit — quit the owner\'s TUI; {why}', 'tui')
        try:
            self.client.call('action', name='app.quit', args={})
        except (ValueError, OSError):
            pass    # the socket may close with the app; discovery is the proof
        self.controlled = False
        self.log.append({'step': 'app.quit', 'outcome': 'requested'})

    def release_native(self, record):
        """Move a verified-released owner record (never delete); requires no console and fresh Windows proof."""
        if self.facts['instances']:
            raise DoctorError('a console is still running; the record can be released only with the TUI quit')
        record = next((r for r in self.facts['native_owners'] if r['port'] == record['port']), record)
        if not record.get('exists') or not native_unknown(record, False):
            raise DoctorError(f"{record['path']}: no unresolved native owner record; nothing moved")
        check = self.facts['windows'].get(record['port']) or {}
        if check.get('error') or not check.get('pid_gone') or not check.get('device_free'):
            raise DoctorError(f"release refused: PID gone {check.get('pid_gone')}, device free {check.get('device_free')}"
                              f"{'; ' + check['error'] if check.get('error') else ''}; the record stays")
        source = Path(record['path'])
        self.confirm(f"Move {source} (PID {record.get('pid')} gone, {check.get('serial')} free) to "
                     'workdir/console/doctor/<stamp>/retired-native-owner/')
        moved = retire_native_record(self.env.repo_root, record, check, still_free=lambda: not self.env.discover(),
                                     console_instances=0, tool='bin/n2l_doctor recover',
                                     authority='wiki/tools/n2l-console/SPEC.md#doctor-cli: verified PID-gone and device-free '
                                               'release with the TUI quit; moved, never deleted')
        self.log.append({'step': 'native-release', 'outcome': 'moved', 'to': str(moved)})
        self.say(f'  moved to {moved} (RESOLUTION.json beside it)')
        return moved.parent

    def run(self, plan, record=None):
        authority = PLANS[plan][0]
        if plan == 'quarantine-procedure':
            raise DoctorError('guest quarantine: no automatic recovery. ' + QUARANTINE_PROCEDURE)
        if authority == 'board' and not self.board:
            raise DoctorError(f'board action not run: {PLANS[plan][1]}; rerun with --board --payload-dir DIR')
        if plan == 'native-release':
            if record is None:
                raise DoctorError('no unresolved native owner record; nothing to release')
            if record.get('pid') is None:
                raise DoctorError(f"{record['path']} records no native PID/start token: the release cannot be proven here; "
                                  'nothing was quit')
            if self.facts['instances']:
                if self.client is None:
                    raise DoctorError('a console runs but is not attached (pass --instance); quit it, then rerun')
                self.require_idle(('close-unknown', 'disconnected', 'closed'), 'native release')
                try:
                    self.take_control()
                    self.quit_tui('the record can be released only with the TUI quit')
                finally:
                    self.release()
                self.wait_quit()
            return self.release_native(record)
        if plan == 'start-tui':
            raise DoctorError('no console TUI is running: start bin/n2l_app (or bin/n2l_tui), then rerun bin/n2l_doctor recover')
        if plan == 'tui-restart':
            try:
                return self.restart_tui()
            finally:
                self.release()
        if plan not in ('sync', 'connect-sync', 'interrupt-reconnect-sync', 'interrupt-sync', 'board-reload'):
            raise DoctorError(f'no automatic recovery for this finding: {PLANS[plan][1]}')
        if self.client is None:
            raise DoctorError('no console TUI is attached; start bin/n2l_app, then rerun bin/n2l_doctor recover')
        if plan == 'board-reload':
            arguments = self.dma_arguments()        # checked before anything reaches the board
        self.take_control()
        try:
            if plan == 'sync':
                self.action('console.sync')
            elif plan == 'connect-sync':
                self.action('console.command.connect')
                self.action('console.sync')
            elif plan == 'interrupt-reconnect-sync':
                self.interrupt()
                self.reconnect()
                self.action('console.command.listen', {'arguments': '0.5'}, why='drain retained bytes')
                self.action('console.sync')
            elif plan == 'interrupt-sync':
                self.interrupt()
                if self.status().get('mode') in ('bridge', 'live'):
                    self.action('console.return', why='release the mirror before Sync')
                self.action('console.sync')
            elif plan == 'board-reload':
                if self.status().get('connection') not in ('disconnected', 'closed'):
                    self.action('console.disconnect')
                self.action('pipeline.program', board=True, why='reprograms the FPGA; resets the CPU')
                self.action('console.command.connect')
                self.action('console.command.dma-load', {'arguments': arguments}, board=True,
                            why='2 Mbaud N2DMA load of the production profile (~3 min)')
                self.action('console.sync')
        finally:
            self.release()
        return None

    def release(self):
        if self.controlled:
            try:
                self.call('action', name='app.release-control', args={})
            except (DoctorError, ValueError, OSError):
                self.say('  release-control failed; release it from the TUI')
            self.controlled = False

    def wait_quit(self, seconds=10):
        deadline = self.env.clock() + seconds
        while self.env.discover():
            if self.env.clock() >= deadline:
                raise DoctorError('the console did not exit after app.quit; the record stays')
            self.env.sleep(0.2)
        self.facts, _ = gather(self.env)   # fresh Windows proof with no console running

    def tui_pane(self, pid):
        """The Herdr pane whose foreground process is the TUI (`herdr pane process-info`); (pane, process) or None."""
        try:
            panes = self.env.herdr('pane', 'list').get('panes') or []
        except ValueError:
            return None
        for pane in panes:
            try:
                info = self.env.herdr('pane', 'process-info', '--pane', pane['pane_id']).get('process_info') or {}
            except (ValueError, KeyError):
                continue
            match = next((p for p in info.get('foreground_processes') or [] if p.get('pid') == pid), None)
            if match:
                return pane['pane_id'], match
        return None

    def pane_at_shell(self, pane):
        try:
            info = self.env.herdr('pane', 'process-info', '--pane', pane).get('process_info') or {}
        except ValueError:
            return False
        names = [p.get('name') for p in info.get('foreground_processes') or []]
        return bool(names) and all(n in SHELLS for n in names)

    def restart_tui(self):
        """Quit the TUI whose guest is unresolved in memory and start a new one: in its own Herdr pane with the
        same arguments and a fresh `--output` when the pane is found, else print the command. Never Connect."""
        tui = self.facts.get('tui') or {}
        if self.client is None or not tui:
            raise DoctorError('no console TUI is attached; start bin/n2l_tui, then Connect + Sync')
        if self.facts.get('guest_guards'):
            raise DoctorError('a guest guard record is on disk: owner-only procedure, not a TUI restart')
        s = self.status()
        if s.get('connection') == 'connected' and s.get('mode') in ('live', 'bridge', 'files'):
            raise DoctorError(f"a live {s.get('mode')} session is open; it ends only with the graceful STOP (board action)")
        self.require_idle(('disconnected', 'closed', 'connected'), 'TUI restart')
        found = self.tui_pane(tui.get('pid'))
        process = found[1] if found else self.env.process(tui.get('pid'))
        pane = found[0] if found else None
        command = relaunch_command(process, Path(tui.get('checkout') or self.env.repo_root))
        self.take_control()
        self.quit_tui(f"TUI {tui['instance']} (pid {tui.get('pid')}); its in-memory guest block ends with it; "
                      'session evidence stays on disk')
        deadline = self.env.clock() + STEP_TIMEOUTS['app.quit']
        while any(i.get('instance') == tui['instance'] for i in self.env.discover()):
            if self.env.clock() >= deadline:
                raise DoctorError(f"TUI {tui['instance']} did not exit after app.quit; nothing relaunched")
            self.env.sleep(0.2)
        self.say(f"  TUI {tui['instance']} exited")
        if pane is None or not self.pane_at_shell(pane):
            where = 'its Herdr pane is not at a shell prompt' if pane else 'no Herdr pane runs it'
            self.log.append({'step': 'relaunch', 'outcome': 'manual', 'command': command})
            self.say(f'  {where}; start it again with:\n    {command}\n  (or bin/n2l_tui with the saved settings), '
                     'then Connect + Sync (bin/n2l_doctor recover)')
            return {'relaunch': 'manual', 'command': command}
        self.confirm(f'step: relaunch the TUI in Herdr pane {pane} (typed into that pane): {command}', 'tui')
        try:
            self.env.herdr('pane', 'run', pane, command)
        except ValueError as exc:
            raise DoctorError(f'relaunch failed ({exc}); start it with: {command}') from None
        deadline = self.env.clock() + RELAUNCH_SECONDS
        while True:
            fresh = [i for i in self.env.discover() if i.get('instance') != tui['instance']
                     and i.get('checkout') == tui.get('checkout')]
            if fresh:
                break
            if self.env.clock() >= deadline:
                raise DoctorError(f'no new console instance within {RELAUNCH_SECONDS} s; check pane {pane}')
            self.env.sleep(0.5)
        self.log.append({'step': 'relaunch', 'outcome': 'running', 'pane': pane, 'instance': fresh[0]['instance']})
        self.say(f"  new TUI {fresh[0]['instance']} in pane {pane}; next: Connect + Sync (bin/n2l_doctor recover)")
        return {'relaunch': 'running', 'pane': pane, 'instance': fresh[0]['instance'], 'command': command}


def payload_arguments(payload_dir):
    """The `/dma-load` arguments for the production image in `payload_dir`: each of PAYLOAD_NAMES must match the
    byte count and SHA256 of the production profile (console_dma.json); DoctorError names the first that does not."""
    from src.nand2linux.tools import n2l_console_dma as dma
    from src.nand2linux.tools import n2l_dma_codec as wire
    profile, _ = dma.production_profile()
    words = []
    for role in wire.ROLE_IDS:
        path = (Path(payload_dir) / PAYLOAD_NAMES[role]).resolve()
        expected = profile['payloads'][role]
        if not path.is_file() or any(ch.isspace() for ch in str(path)):
            raise DoctorError(f'{role}: {path} is not a regular file with a space-free path')
        if path.stat().st_size != expected['bytes'] or sha256_file(path) != expected['sha256']:
            raise DoctorError(f"{role}: {path} differs from production profile {profile['id']}")
        words += [str(path), expected['sha256']]
    return ' '.join(words + ['LOADER_READY'])


def retire_native_record(repo_root, record, check, *, still_free, console_instances, tool, authority):
    """Move one verified-released owner record (never delete) beside a RESOLUTION.json; returns its new path.
    The caller has proven the PID gone and the device free; this re-checks that the bytes are the verified ones
    and, through `still_free()`, that no console started since, immediately before the move."""
    source = Path(record['path'])
    if sha256_file(source) != record['sha256']:
        raise DoctorError('the record changed since it was verified; nothing moved')
    if not still_free():
        raise DoctorError('a console started since the check; the record stays')
    target = new_directory(Path(repo_root) / 'workdir/console/doctor') / 'retired-native-owner'
    target.mkdir()
    os.rename(source, target / source.name)      # same workdir filesystem: atomic, the bytes are kept
    resolution = {'moved_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'from': str(source), 'sha256': record['sha256'],
                  'reason': f"native ownership unknown: {record.get('state')}",
                  'verification': {'pid': record.get('pid'), 'pid_state': check.get('pid'), 'device': check.get('device'),
                                   'serial': check.get('serial'), 'console_instances': console_instances},
                  'authority': authority, 'tool': tool}
    (target / 'RESOLUTION.json').write_text(json.dumps(resolution, indent=1) + '\n')
    return target / source.name


def relaunch_command(process, checkout):
    """One shell line that starts the TUI again: its own argv with a fresh sibling `--output` (the old one holds
    session-0000, which a new app would collide with), run from its cwd; `bin/n2l_tui` when the argv is unknown."""
    if not process or not process.get('argv'):
        return shlex.join([str(checkout / 'bin/n2l_tui')])
    argv = list(process['argv'])
    # The D2XX backend and --serial-backend were removed (local-N2L-HOST-D2XX-REMOVE-01); an older TUI's argv
    # must still relaunch.
    for i in range(len(argv) - 1, -1, -1):
        if argv[i] == '--serial-backend':
            del argv[i:i + 2]
        elif argv[i].startswith('--serial-backend='):
            del argv[i]
    stamp = doctor.stamp_now()
    for i, arg in enumerate(argv):
        if arg == '--output' and i + 1 < len(argv):
            argv[i + 1] = fresh_output(argv[i + 1], stamp)
        elif arg.startswith('--output='):
            argv[i] = '--output=' + fresh_output(arg.split('=', 1)[1], stamp)
    return f"cd {shlex.quote(process.get('cwd') or str(checkout))} && {shlex.join(argv)}"


def fresh_output(old, stamp):
    base = str(old).rstrip('/')
    base = re.sub(r'-restart-\d{8}-\d{6}(-\d+)?$', '', base)
    for n in range(100):
        path = f'{base}-restart-{stamp}' + (f'-{n}' if n else '')
        if not Path(path).exists():
            return path
    raise DoctorError(f'no fresh output name next to {old}')


def new_directory(base):
    """A new `<UTC stamp>[-N]` directory below `base`; never reuses an existing one."""
    base.mkdir(parents=True, exist_ok=True)
    stamp = doctor.stamp_now()
    for n in range(100):
        path = base / (stamp if n == 0 else f'{stamp}-{n}')
        try:
            path.mkdir()
            return path
        except FileExistsError:
            continue
    raise DoctorError(f'no free stamp directory below {base}')


# ---- agent ------------------------------------------------------------------------------------------------------

def file_bundle(facts, findings, env, now=None):
    """A schema-1 Doctor bundle from files and the attached CLI's state (no TUI objects)."""
    tui = facts.get('tui') or {}
    s = tui.get('status') or {}
    events = facts.get('events') or {}
    session = str(Path(events['path']).parent) if events.get('path') else None
    checkout = Path(tui.get('checkout') or env.repo_root)
    return {
        'schema': doctor.SCHEMA,
        'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() if now is None else now)),
        'source': 'bin/n2l_doctor agent',
        'repo': doctor.repo_facts(checkout, run=env.run),
        'chips': doctor.chip_rows([{'label': c.get('key'), 'source': 'live', **c} for c in tui.get('pipeline') or []]),
        'status': {'connection': s.get('connection', 'no console running'), 'mode': s.get('mode', 'unknown'),
                   'health': s.get('health', 'unknown'), 'fault': s.get('fault') or None, 'port': s.get('port', env.port),
                   'baud': s.get('baud'), 'busy': bool(tui.get('busy')), 'live_blocked': s.get('health') == 'quarantined',
                   'passive_only': False, 'console_input': env.settings.get('console_input', 'unknown'),
                   'live_owner': s.get('mode') in ('live', 'bridge')},
        'bridge': {'present': None, 'prompt_noise': False, 'info': {}},
        'screen': {'sample_state': 'not sampled (bin/n2l_doctor)', 'sample_time': None, 'frame_updates': None},
        'evidence': {'output': None, 'session_output': session,
                     **({k: str(Path(session) / n) for k, n in (('rx', 'rx.raw'), ('tx', 'tx.raw'), ('events', 'events.jsonl'))}
                        if session else {'rx': None, 'tx': None, 'events': None})},
        'records': doctor.guard_records(env.port, env.owners_dir),
        'settings': doctor.redacted(dict(env.settings)),
        'workbench': {'manifest': None, 'remote': False, 'child_state': str(tui.get('files_child')), 'message': ''},
        'quartus': doctor.quartus_records(env.repo_root),
        'history': [], 'transcript': [], 'output_tail': [],
        'doctor_cli': report(facts, findings),
    }


def agent(env, harness, facts, findings, *, dry_run=False, say=print):
    data = file_bundle(facts, findings, env)
    checkout = Path((facts.get('tui') or {}).get('checkout') or env.repo_root)
    paths = doctor.write_bundle(data, checkout)
    text = doctor.prompt(paths['bundle'], checkout / doctor.SKILL_PATH, doctor.AUTHORITY_RULE)
    text += (' The bundle was written by bin/n2l_doctor (findings and recommended recovery under doctor_cli);'
             + (' no console TUI is running.' if not facts['instances'] else ' drive the running console through its CLI.'))
    out = {'bundle': paths['bundle'], 'summary': paths['summary'], 'harness': harness}
    say(f"Doctor bundle {paths['bundle']} (summary {paths['summary']})")
    if dry_run:
        out['plan'] = doctor.launch_plan('<workspace>', checkout, paths['stamp'], harness, text)
        return out
    plan = None
    try:
        plan = doctor.launch_plan(doctor.workspace_id(run=env.run), checkout, paths['stamp'], harness, text)
        out['launch'] = doctor.launch(plan, run=env.run)
        say(f"Doctor crewmate: tab {out['launch']['tab_id']} pane {out['launch']['pane_id']} agent {out['launch']['agent']} ({harness})")
    except ValueError as exc:
        pane = getattr(exc, 'pane_id', None)
        manual = doctor.manual_command(plan or doctor.launch_plan('<workspace>', checkout, paths['stamp'], harness, text), pane)
        out['error'], out['manual'] = str(exc), manual
        say(f'ERROR Doctor crewmate not launched ({exc}); run manually: {manual}')
    return out


# ---- entry point ------------------------------------------------------------------------------------------------

def parser():
    p = argparse.ArgumentParser(prog='n2l_doctor', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--repo-root', type=Path, help='main repository (default: the owner records\' repository)')
    p.add_argument('--instance', help='console instance from discovery when several run')
    p.add_argument('--port', help='COM port (default: settings port)')
    p.add_argument('--windows-python', help='native Windows python.exe (default: settings windows_python)')
    commands = p.add_subparsers(dest='command', required=True)
    d = commands.add_parser('diagnose', help='read-only findings and recommended recovery')
    d.add_argument('--json', action='store_true')
    d.add_argument('--save', action='store_true', help='also write diagnose.json and SUMMARY.txt below workdir/console/doctor/<stamp>/')
    r = commands.add_parser('recover', help='run the recommended plan through the TUI CLI, one confirmation per step')
    r.add_argument('--yes', action='store_true', help='skip software-step prompts (board steps always ask)')
    r.add_argument('--board', action='store_true', help='allow board steps (program SOF, DMA load)')
    r.add_argument('--restart-tui', action='store_true',
                   help="allow quitting and relaunching the owner's TUI without the typed prompt (never implied by --yes)")
    r.add_argument('--payload-dir', type=Path, help='directory with ' + ', '.join(PAYLOAD_NAMES.values()) + ' (board reload)')
    r.add_argument('--json', action='store_true')
    a = commands.add_parser('agent', help='write a Doctor bundle and spawn the Doctor crewmate')
    a.add_argument('harness', nargs='?', choices=doctor.HARNESSES)
    a.add_argument('--dry-run', action='store_true', help='write the bundle and print the herdr plan only')
    a.add_argument('--json', action='store_true')
    return p


def main(argv=None, env=None, ask=None, out=None):
    args = parser().parse_args(argv)
    out = out or sys.stdout
    env = env or Env(args.repo_root, windows_python=args.windows_python, port=args.port, instance=args.instance)
    facts, client = gather(env)
    findings = classify(facts)
    if args.command == 'diagnose':
        data = report(facts, findings)
        print(json.dumps(data, indent=1, sort_keys=True) if args.json else table(findings), file=out)
        if args.save:
            directory = new_directory(env.repo_root / 'workdir/console/doctor')
            (directory / 'diagnose.json').write_text(json.dumps(data, indent=1, sort_keys=True) + '\n')
            (directory / 'SUMMARY.txt').write_text(table(findings) + '\n')
            print(f'saved {directory}', file=sys.stderr if args.json else out)
        return 1 if any(f['status'] == 'fault' for f in findings) else 0
    if args.command == 'agent':
        harness = args.harness or env.settings.get('doctor_harness') or 'codex'
        result = agent(env, harness, facts, findings, dry_run=args.dry_run,
                       say=(lambda _t: None) if args.json else (lambda t: print(t, file=out)))
        if args.json:
            print(json.dumps(result, indent=1, sort_keys=True), file=out)
        return 1 if result.get('error') else 0
    chosen = primary(findings)
    say = (lambda t: print(t, file=sys.stderr, flush=True)) if args.json else (lambda t: print(t, file=out, flush=True))
    say(table(findings))
    result = {'plan': chosen and chosen['plan'], 'finding': chosen, 'steps': [], 'ok': False}
    if chosen is None:
        say('nothing to recover')
        result['ok'] = True
    else:
        say(f"recover: {chosen['check']} -> plan {chosen['plan']} ({chosen['authority']})")
        record = next((r for r in facts['native_owners'] if r['exists'] and native_unknown(r, bool(facts['instances']))), None)
        worker = Recover(env, client, facts, yes=args.yes, board=args.board, restart_tui=args.restart_tui,
                         payload_dir=args.payload_dir, ask=ask, say=say)
        try:
            outcome = worker.run(chosen['plan'], record)
            if isinstance(outcome, dict):
                result['outcome'] = outcome
            result['ok'] = True
            after, _ = gather(env)
            say('after recovery:\n' + table(classify(after)))
        except DoctorError as exc:
            result['error'] = str(exc)
            say(f'STOPPED: {exc}')
        result['steps'] = worker.log
    if args.json:
        print(json.dumps(doctor.redacted(result), indent=1, sort_keys=True), file=out)
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
