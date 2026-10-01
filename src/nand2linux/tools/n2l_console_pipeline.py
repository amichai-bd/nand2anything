"""Bring-up pipeline model for the console: honest per-stage state, remembered durations, one action.

Stages (in board order): FPGA · SOF · Programmed · UART · Monitor · Linux · Bridge · Screen · SDK · Program. Each chip
carries a state (ok / bad / unknown / running), where its truth comes from (`live` = checked now
from the open session or the filesystem, `last known` = remembered result with its age, `?` = not
verifiable yet), a one-line detail, and exactly one next action. Durations of completed actions are
remembered in `<repo>/workdir/console/pipeline.json` so the next run can show an estimate; a
documented default is used before any history exists. Nothing in this module touches a device.
"""
from __future__ import annotations
import json
import os
import statistics
import threading
import time
from pathlib import Path

from src.nand2linux.tools.n2l_console_sdk import repository_root

CHECKOUT = Path(__file__).resolve().parents[3]
ORDER = ('fpga', 'sof', 'programmed', 'uart', 'monitor', 'linux', 'bridge', 'screen', 'sdk', 'program')
LABELS = {'fpga': 'FPGA', 'sof': 'SOF', 'programmed': 'Programmed', 'uart': 'UART', 'monitor': 'Monitor', 'linux': 'Linux',
          'bridge': 'Bridge', 'screen': 'Screen', 'sdk': 'SDK', 'program': 'Program'}
# Before any history exists: typical durations measured on this machine (documented in the spec).
DEFAULT_ESTIMATES_S = {'connect': 20, 'sync': 3, 'bridge-probe': 2, 'screen': 25, 'relay-build': 2, 'relay-upload': 1500,
                       'fpga': 2, 'sof': 152, 'programmed': 40, 'build': 5, 'upload': 60, 'run': 5, 'verify-sdk': 8,
                       'monitor': 30}
# The path rule the Monitor chip explains (monitor/HAS.md): the monitor is the fast SoC-level check that
# runs through the boot ROM before Linux; Linux is the real flow. Once the monitor runs the ROM is gone.
MONITOR_RULE = 'monitor = fast SoC-level check before loading Linux; Linux = the real flow'
GLYPH = {'ok': '✔', 'bad': '✘', 'unknown': '?', 'running': '…'}


def history_path(checkout=CHECKOUT):
    return repository_root(checkout) / 'workdir/console/pipeline.json'


class History:
    """Remembered results and durations per step; small JSON, rewritten whole, never trusted blindly."""

    def __init__(self, path=None):
        self.path = Path(path) if path else history_path()
        self.data = {'runs': {}, 'last': {}}
        try:
            loaded = json.loads(self.path.read_text())
            if isinstance(loaded, dict):
                self.data['runs'] = {k: [float(x) for x in v][-20:] for k, v in loaded.get('runs', {}).items() if isinstance(v, list)}
                self.data['last'] = {k: v for k, v in loaded.get('last', {}).items() if isinstance(v, dict)}
        except (OSError, ValueError, TypeError, AttributeError):
            pass  # a malformed or wrong-shaped file loses the estimates, never the app

    def estimate(self, step):
        runs = self.data['runs'].get(step) or []
        return statistics.median(runs) if runs else DEFAULT_ESTIMATES_S.get(step)

    def source(self, step):
        return 'history' if self.data['runs'].get(step) else 'default'

    def record(self, step, seconds, ok, detail='', **extra):
        """`extra` are short string facts kept with the result (e.g. the detected JTAG cable)."""
        if ok and seconds is not None:
            self.data['runs'][step] = (self.data['runs'].get(step) or [])[-19:] + [round(float(seconds), 1)]
        self.data['last'][step] = {'ok': bool(ok), 'when': time.time(), 'seconds': None if seconds is None else round(float(seconds), 1),
                                   'detail': str(detail)[:200], **{k: str(v)[:200] for k, v in extra.items()}}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=1) + '\n')
        except OSError:
            pass  # a read-only workdir loses the estimate, never the action

    def last(self, step):
        return self.data['last'].get(step)


def age_text(when):
    if not when:
        return ''
    seconds = max(0, time.time() - when)
    if seconds < 90:
        return f'{int(seconds)} s ago'
    if seconds < 5400:
        return f'{int(seconds // 60)} min ago'
    return f'{seconds / 3600:.1f} h ago'


class StepRun:
    """One background step with a log tail and measured progress; one at a time per app."""

    def __init__(self, name, fn, estimate, log_path=None):
        self.name, self.fn, self.estimate = name, fn, estimate
        self.log, self.started, self.finished = [], time.monotonic(), None
        self.result, self.error = None, None
        self.cancel = threading.Event()
        self.log_path = Path(log_path) if log_path else None
        self.fraction = None  # set by the step when it knows real progress (0..1)
        self.thread = threading.Thread(target=self._work, name='n2l-step-' + name, daemon=True)
        self.thread.start()

    def _work(self):
        try:
            self.result = self.fn(self)
        except Exception as exc:  # reported to the UI on its tick, never raised into the app
            self.error = str(exc)
        finally:
            self.finished = time.monotonic()
            if self.log_path:
                try:
                    self.log_path.parent.mkdir(parents=True, exist_ok=True)
                    self.log_path.write_text('\n'.join(self.log) + '\n')
                except OSError:
                    pass

    def note(self, line):
        self.log.append(str(line)[:200])
        del self.log[:-400]

    @property
    def done(self):
        return self.finished is not None

    @property
    def elapsed(self):
        return (self.finished or time.monotonic()) - self.started

    def progress(self):
        """Measured fraction, or None when the total is unknown."""
        if self.fraction is not None:
            return max(0.0, min(1.0, self.fraction))
        return None

    def tail(self, count=6):
        return self.log[-count:]


def chip(key, state, detail, *, source='live', when=None, action=None, action_label=None, estimate=None):
    return {'key': key, 'label': LABELS[key], 'state': state, 'glyph': GLYPH[state], 'detail': detail,
            'source': source, 'age': age_text(when), 'action': action, 'action_label': action_label,
            'estimate': estimate}


def evaluate(controller, workbench, history, *, sdk_manifest='', screen_running=False, step=None, sof=None,
             monitor_running=False, boot=None):
    """The ten chips from the current host/session state. Pure function of its inputs.
    `sof` is the app's cached `n2l_console_quartus.sof_status()` (filesystem facts, rescanned by the app);
    `boot` its cached `n2l_console_quartus.boot_dir_status()` of the configured boot ROM directory (a
    stale one turns the SOF chip bad, names the changed inputs and relabels its action "Rebuild boot dir
    and synthesize"); `monitor_running` is the app's Monitor action in flight (build, plan, confirm or
    the loader transaction)."""
    s = controller.model.status
    connected = s.connection == 'connected'
    live = s.mode in ('live', 'bridge') and connected
    chips = []
    # FPGA: the last jtagconfig result with its age (a cable query is a live USB action, so it is
    # explicit: the chip's one action re-detects in ~2 s).
    last = history.last('fpga')
    if last:
        chips.append(chip('fpga', 'ok' if last['ok'] else 'bad', last['detail'] or 'jtagconfig result', source='last known',
                          when=last['when'], action='detect', action_label='Detect cable', estimate=history.estimate('fpga')))
    else:
        chips.append(chip('fpga', 'unknown', 'no cable detection yet', source='?', action='detect', action_label='Detect cable',
                          estimate=history.estimate('fpga')))
    # SOF: newest bitstream below workdir/ (live filesystem facts) with its age and the stale flag
    # from the staged snapshot's recorded source hashes; Synthesize is the one action.
    last = history.last('sof')
    # A configured boot ROM directory whose declared inputs changed would fail Synthesize closed, so the
    # chip says which inputs are stale and its one action rebuilds the directory first (SOF chip dialog).
    stale_boot = bool(boot and boot.get('stale'))
    synth = {'action': 'synth', 'action_label': 'Rebuild boot dir and synthesize' if stale_boot else 'Synthesize',
             'estimate': history.estimate('sof')}
    boot_note = f"; {boot['detail']}" if stale_boot else ''
    if sof and sof.get('path'):
        state = 'bad' if sof.get('stale') or stale_boot else 'ok'
        detail = f"{sof['name']} {age_text(sof['mtime'])}: {sof['detail']}" + boot_note
        chips.append(chip('sof', state, detail, when=sof['mtime'], **synth))
    elif last and not last['ok']:
        chips.append(chip('sof', 'bad', (last['detail'] or 'synthesis failed') + boot_note, source='last known', when=last['when'], **synth))
    else:
        chips.append(chip('sof', 'bad' if stale_boot else 'unknown', ((sof or {}).get('detail') or 'no SOF found — Synthesize') + boot_note,
                          source='?', **synth))
    # Programmed: verified live by a synced Linux prompt or the monitor's report; otherwise the last
    # programming result with its age. Programming resets the CPU, so its action is offered only while
    # the UART is closed.
    last = history.last('programmed')
    if connected and s.mode in ('linux', 'live', 'bridge', 'files', 'monitor'):
        proof = 'monitor report answered' if s.mode == 'monitor' else 'Linux prompt answered'
        chips.append(chip('programmed', 'ok', f'design running: {proof}' + (f"; programmed {age_text(last['when'])}" if last else '')))
    elif connected:
        chips.append(chip('programmed', 'ok' if last and last['ok'] else 'unknown',
                          (last['detail'] if last else 'no programming result yet') + ' — disconnect to program',
                          source='last known' if last else '?', when=last and last['when']))
    elif last:
        chips.append(chip('programmed', 'ok' if last['ok'] else 'bad', last['detail'] or 'programming result', source='last known',
                          when=last['when'], action='program', action_label='Program FPGA', estimate=history.estimate('programmed')))
    else:
        chips.append(chip('programmed', 'unknown', 'no programming result yet', source='?', action='program',
                          action_label='Program FPGA', estimate=history.estimate('programmed')))
    # UART: the open session is the truth; never probed.
    if connected:
        chips.append(chip('uart', 'ok', f'{s.port} @ {s.baud} connected', action='disconnect', action_label='Disconnect'))
    elif s.connection == 'close-unknown':
        chips.append(chip('uart', 'bad', 'native close unresolved — no reopen', action=None))
    else:
        detail = f'{s.port} configured, not connected' if s.port else 'no port configured'
        chips.append(chip('uart', 'bad' if s.health == 'quarantined' else 'unknown', detail,
                          action='connect', action_label='Connect & sync', estimate=history.estimate('connect')))
    # Monitor: the bring-up monitor's last report (remembered with its age) and its one action, offered
    # only where the boot ROM still listens (connected, mode unknown/loader). After a run the chip is
    # live truth (mode monitor); once Linux is loaded the monitor is a next-power-cycle matter.
    last = history.last('monitor')
    known = ('ok' if last['ok'] else 'bad', last['detail'] or 'monitor result') if last else None
    # Same guards as the app's can_run_monitor: the chip never offers what the click would refuse.
    offer = (connected and s.mode in ('unknown', 'loader') and s.health == 'ok' and not controller.busy
             and not getattr(controller, 'live_blocked', False)
             and not getattr(getattr(controller, 'session', None), 'passive_only', False))
    action = {'action': 'monitor', 'action_label': 'Run monitor', 'estimate': history.estimate('monitor')} if offer else {}
    if monitor_running:
        chips.append(chip('monitor', 'running', 'Monitor: build, load, G, report in progress', estimate=history.estimate('monitor')))
    elif connected and s.mode == 'monitor' and known:
        chips.append(chip('monitor', known[0], known[1] + ' — monitor idling; Linux needs the boot ROM again (reset or reprogram)',
                          when=last['when']))
    elif connected and s.mode == 'monitor':
        chips.append(chip('monitor', 'ok', 'monitor answered its report — idling; Linux needs the boot ROM again (reset or reprogram)'))
    elif known and offer:
        chips.append(chip('monitor', known[0], known[1] + (' — run again' if known[0] == 'bad' else ''), source='last known',
                          when=last['when'], **action))
    elif known:
        chips.append(chip('monitor', known[0], known[1] + ('' if connected else ' — connect first') +
                          (' — Linux loaded: the monitor runs before Linux' if connected and s.mode not in ('unknown', 'loader') else ''),
                          source='last known', when=last['when']))
    elif not connected:
        chips.append(chip('monitor', 'unknown', f'connect first ({MONITOR_RULE})', source='?'))
    elif offer:
        chips.append(chip('monitor', 'unknown', f'not run ({MONITOR_RULE})', source='?', **action))
    else:
        chips.append(chip('monitor', 'unknown', f'not run — Linux is loaded; the monitor runs before Linux ({MONITOR_RULE})', source='?'))
    # Linux prompt
    if connected and s.mode == 'monitor':
        chips.append(chip('linux', 'unknown', 'monitor loaded: Linux needs the boot ROM again — reset or reprogram, then Connect & sync, /load, /go', source='?'))
    elif connected and s.mode == 'files':
        chips.append(chip('linux', 'ok', 'Mailbox Files active; shell retained, VGA paused'))
    elif live:
        chips.append(chip('linux', 'ok', 'Linux prompt reachable through the bridge (keys as scancodes)' if s.mode == 'bridge'
                          else 'Linux prompt owned by the relay (live)'))
    elif connected and s.mode == 'linux' and s.health in ('ok', 'busy'):
        chips.append(chip('linux', 'ok', 'Linux prompt synced', action='sync', action_label='Sync', estimate=history.estimate('sync')))
    elif connected and s.health == 'faulted':
        chips.append(chip('linux', 'bad', s.fault or 'faulted', action='recover', action_label='Recover (read-only)'))
    elif connected:
        chips.append(chip('linux', 'unknown', f'mode {s.mode}: sync to verify the prompt', action='sync', action_label='Sync', estimate=history.estimate('sync')))
    else:
        chips.append(chip('linux', 'unknown', 'connect first', source='?'))
    # Bridge: the hardware host bridge (#161) — probed once per connection with PING (#163)
    info = getattr(controller, 'bridge_info', None) or {}
    present = getattr(controller, 'bridge_present', None)
    if not connected:
        chips.append(chip('bridge', 'unknown', 'connect first', source='?'))
    elif present is None:
        chips.append(chip('bridge', 'unknown', 'not probed yet on this connection', source='?',
                          action=None if live or s.mode == 'files' else 'bridge-probe', action_label='Probe bridge', estimate=history.estimate('bridge-probe')))
    elif present:
        owner = f"; owned by this console (token {info['token']})" if s.mode == 'bridge' and info.get('token') else ''
        chips.append(chip('bridge', 'ok', f"bridge v{info.get('version', '?')} present, mode {info.get('mode', 'run')}{owner}"))
    else:
        chips.append(chip('bridge', 'ok', 'no bridge in this bitstream: relay path', action=None if live or s.mode == 'files' else 'bridge-probe',
                          action_label='Probe again', estimate=history.estimate('bridge-probe')))
    # Screen (relay or bridge)
    if connected and s.mode == 'files':
        chips.append(chip('screen', 'running', 'VGA paused for Files; checked close required', action='return', action_label='Finish Files'))
    elif live:
        chips.append(chip('screen', 'ok', 'VGA mirrored live through the hardware bridge; keys go in as PS/2 scancodes' if s.mode == 'bridge'
                          else 'VGA mirrored live; typing goes to Linux', action='return', action_label='Return to shell'))
    elif screen_running:
        chips.append(chip('screen', 'running', 'Start screen in progress', estimate=history.estimate('screen')))
    elif connected and s.mode == 'linux':
        chips.append(chip('screen', 'bad', 'screen not mirrored', action='screen', action_label='Start screen', estimate=history.estimate('screen')))
    else:
        chips.append(chip('screen', 'unknown', 'needs a synced Linux prompt', source='?'))
    # SDK: manifest presence is live; the full verify is remembered (it is the Build's own precondition).
    manifest = Path(sdk_manifest) if sdk_manifest else None
    last = history.last('verify-sdk')
    if manifest and manifest.is_file():
        chips.append(chip('sdk', 'ok', f'{manifest.name} present' + (f"; verified {age_text(last['when'])}" if last and last['ok'] else ''),
                          source='live' if not last else 'last known', when=last and last['when'],
                          action='verify-sdk', action_label='Verify SDK', estimate=history.estimate('verify-sdk')))
    else:
        chips.append(chip('sdk', 'bad', 'no SDK manifest — Settings (F9)', action='settings', action_label='Settings'))
    # Program: last build / upload / child state from the local workbench
    remote = getattr(workbench, 'remote', None)
    result = getattr(workbench, 'result', None)
    if remote is not None and getattr(remote, 'child_state', None) is not None and str(remote.child_state).endswith('RUNNING'):
        chips.append(chip('program', 'running', 'program running on Linux', action='return', action_label='Return to shell'))
    elif remote is not None and getattr(remote, 'uploaded', None):
        up = remote.uploaded
        chips.append(chip('program', 'ok', f"uploaded {up.get('path')} ({up.get('bytes')} B)", action='files', action_label='Files tab'))
    elif result and result.get('status') == 'validated':
        chips.append(chip('program', 'ok', 'ELF built; upload it from Files', action='files', action_label='Files tab'))
    else:
        chips.append(chip('program', 'unknown', 'no program built yet — Build tab', action='build', action_label='Build tab', source='?'))
    if step is not None and not step.done:
        for c in chips:
            if c['key'] == step.name or (step.name == 'relay-build' and c['key'] == 'screen'):
                c['state'], c['glyph'] = 'running', GLYPH['running']
                c['detail'] = f"{step.name}: {int(step.elapsed)} s" + (f" of ~{int(step.estimate)} s" if step.estimate else '')
    return chips


def strip_text(chips):
    return '  '.join(f"{c['glyph']} {c['label']}" for c in chips)
