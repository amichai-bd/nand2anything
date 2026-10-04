"""Attached control of one running Textual app; no serial or device ownership.

The finite registry is also the UI entry guard. Socket handlers execute on the
Textual asyncio loop. Existing domain workers and admission checks remain owners
of transport, target uncertainty and safe cancellation.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import time
import uuid

VERSION = 1
FRAME_LIMIT = 65536
EVENT_LIMIT = 1024
LOG_LIMIT = 1024 * 1024
LOG_BACKUPS = 3
MAX_SESSIONS = 64
MAX_JOBS = 128


def activity_text(events, limit=12000):
    """Newest command first, with its chronological details; audit stays untouched."""
    groups, active, jobs, requests = {}, {}, {}, {}
    previous = None
    for event in events:
        action = event.get('action')
        caller = event.get('caller', event.get('source', 'system'))
        pair = caller, action
        request = event.get('request_id')
        if event['kind'] == 'interaction' or (event['kind'] == 'attempt' and
                                             previous != (pair, 'interaction')):
            active[pair] = event['seq']
        key = jobs.get(event.get('job'))
        if key is None:
            key = (requests.setdefault((caller, request), event['seq']) if request else
                   active.get(pair, event['seq']))
        previous = pair, event['kind']
        if event.get('job'):
            jobs[event['job']] = key
        groups.setdefault(key, []).append(event)
    lines, size = [], 0
    for key in sorted(groups, reverse=True):
        for event in groups[key]:
            data = event.get('data', {})
            detail = ' '.join(str(data[k]) for k in ('state', 'code', 'interaction') if data.get(k))
            line = f"{event['seq']} {event.get('caller', event.get('source', 'system'))} {event['kind']} {event.get('action') or ''} {detail}"
            if size + len(line) + 1 > limit:
                return '\n'.join(lines)
            lines.append(line)
            size += len(line) + 1
    return '\n'.join(lines)


class ControlError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# Linux sun_path is 108 bytes including the terminating NUL. The socket name is
# '/' + a 32-hex instance + '.sock'.
SOCKET_PATH_LIMIT = 107
SOCKET_NAME_BYTES = 1 + 32 + len('.sock')


def private_directory(path):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ControlError('unsafe_path', 'symlink control directories are refused')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ControlError('unsafe_path', 'control directory must be owned by this user with mode 0700')
    return path


def runtime_path():
    """The selected runtime directory, not yet created or checked."""
    configured = os.environ.get('N2L_CONSOLE_RUNTIME')
    if configured:
        return Path(configured).absolute()
    base = os.environ.get('XDG_RUNTIME_DIR')
    return (Path(base) / 'n2l-console' if base else Path('/tmp') / f'n2l-console-{os.getuid()}').absolute()


def runtime_directory():
    return private_directory(runtime_path())


def encode(value):
    return (json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def rpc(path, request, timeout=5):
    """One bounded request/reply; usable by clients without importing Textual."""
    info = Path(path).lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ControlError('unsafe_endpoint', 'endpoint is not a private user socket')
    data = encode(request)
    if len(data) > FRAME_LIMIT:
        raise ControlError('too_large', 'request exceeds 64 KiB')
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(timeout)
        sock.connect(str(path))
        sock.sendall(data)
        reply = bytearray()
        while b'\n' not in reply:
            block = sock.recv(min(8192, FRAME_LIMIT + 1 - len(reply)))
            if not block:
                raise ControlError('disconnected', 'instance closed without a reply')
            reply.extend(block)
            if len(reply) > FRAME_LIMIT:
                raise ControlError('too_large', 'reply exceeds 64 KiB')
        return json.loads(reply)


def discover(directory=None):
    instances = []
    for path in sorted((directory or runtime_directory()).glob('*.sock')):
        try:
            reply = rpc(path, {'v': 1, 'id': 1, 'op': 'discover'}, timeout=2)
            if reply.get('ok'):
                instances.append(dict(reply['result'], socket=str(path)))
        except TimeoutError as exc:
            raise ControlError('timeout', 'a console endpoint did not respond; retry discovery explicitly') from exc
        except (OSError, ValueError):
            continue  # never remove another run's endpoint, even if unresponsive
    return instances


def page(values, offset=0, limit=32, budget=12000):
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 64:
        raise ControlError('invalid_arguments', 'offset >=0 and limit 1..64 required')
    entries, size = [], 0
    for value in values[offset:offset + limit]:
        length = len(encode(value))
        if size + length > budget:
            break
        entries.append(value)
        size += length
    return {'entries': entries, 'offset': offset, 'next': offset + len(entries), 'total': len(values)}


@dataclass
class Action:
    handler: object
    fields: dict
    mutate: bool = True
    button: str | None = None
    description: str = ''

    def validate(self, args):
        if not isinstance(args, dict) or set(args) != set(self.fields):
            raise ControlError('invalid_arguments', 'expected fields: ' + ', '.join(self.fields))
        for key, kind in self.fields.items():
            if type(args[key]) is not kind:
                raise ControlError('invalid_arguments', f'{key} must be {kind.__name__}')
        if len(encode(args)) > 32768:
            raise ControlError('invalid_arguments', 'arguments exceed 32 KiB')


class LocalControl:
    def __init__(self, app, root):
        self.app = app
        self.instance = uuid.uuid4().hex
        self.root = Path(root)
        self.directory = None
        self.path = None
        self.server = None
        self.sessions = {}
        self.owner = 'tui'
        self.generation = 1
        self.actions = {}
        self.events = deque(maxlen=EVENT_LIMIT)
        self.sequence = 0
        self.jobs = {}
        self.pending = {}
        self.depth = 0
        self.actor = 'tui'
        self.current_action = None
        self.follow = 'auto'
        self.follow_target = 'terminal'
        self.last_human = time.monotonic()
        self.activity = 'TUI owns control'
        self.last_activity = None
        self.last_state = None
        self.log_path = None
        self._writers = set()
        self.revision = 0
        self.log_error = False
        self.started = time.time()
        self.tracker = None
        self.request_id = None

    async def start(self):
        # Refuse an over-long socket path before any directory is created: bind()
        # would otherwise fail with an opaque OSError deep inside asyncio.
        size = len(os.fsencode(runtime_path() / (self.instance + '.sock')))
        if size > SOCKET_PATH_LIMIT:
            raise ControlError('unsafe_path', f'control socket path is {size} bytes; AF_UNIX allows at most '
                               f'{SOCKET_PATH_LIMIT}. Set N2L_CONSOLE_RUNTIME to a directory of at most '
                               f'{SOCKET_PATH_LIMIT - SOCKET_NAME_BYTES} bytes')
        self.directory = runtime_directory()
        self.path = self.directory / (self.instance + '.sock')
        logdir = private_directory(self.root / 'workdir' / 'console-control' / 'instances' / self.instance)
        self.log_path = logdir / 'actions.jsonl'
        self.server = await asyncio.start_unix_server(self.connection, path=str(self.path), limit=FRAME_LIMIT)
        os.chmod(self.path, 0o600)
        metadata = dict(self.identity(), socket=str(self.path), log=str(self.log_path))
        fd = os.open(logdir / 'run.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(encode(metadata))
        self.emit('started')

    async def close(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            for writer in tuple(self._writers):
                writer.close()
            self.path.unlink(missing_ok=True)
            self.emit('stopped')
        self.sessions.clear()
        self.pending.clear()

    def identity(self):
        return {'instance': self.instance, 'pid': os.getpid(), 'checkout': str(self.root), 'v': VERSION,
                'started_at': self.started, 'mode': self.source(self.owner), 'terminal': os.environ.get('TERM', '')}

    def emit(self, kind, *, actor=None, **metadata):
        # Call sites supply only finite action IDs, counters and enums. Never
        # serialize arguments, exceptions, model transcripts or session tokens.
        allowed = {'action', 'source', 'outcome', 'code', 'job', 'state', 'generation', 'connection', 'mode', 'health', 'interaction'}
        assert set(metadata) <= allowed
        self.sequence += 1
        if kind in ('accepted', 'rejected', 'takeover', 'confirmed', 'confirmation-rejected', 'job'):
            self.last_activity = datetime.now(timezone.utc).isoformat()
        self.revision += 1
        job = self.jobs.get(metadata.get('job')) if kind == 'job' else None
        origin = actor if actor is not None else self.actor if metadata.get('source') in ('cli', 'tui') else 'system'
        caller = job['controller'] if job else self.label(origin) if origin != 'system' else 'system'
        item = {'v': 1, 'seq': self.sequence, 'instance': self.instance,
                'at': datetime.now(timezone.utc).isoformat(), 'source': metadata.get('source', 'system'),
                'caller': caller, 'kind': kind,
                'revision': self.revision, 'request_id': self.request_id, 'job': metadata.get('job'),
                'action': metadata.get('action'), 'outcome': metadata.get('outcome'),
                'data': {k: v for k, v in metadata.items() if k not in ('source', 'job', 'action', 'outcome')}}
        self.events.append(item)
        try:
            if self.log_path:
                if self.log_path.exists() and self.log_path.stat().st_size + len(encode(item)) > LOG_LIMIT:
                    self.log_path.with_suffix('.jsonl.3').unlink(missing_ok=True)
                    for index in range(2, 0, -1):
                        src = self.log_path.with_suffix(f'.jsonl.{index}')
                        if src.exists():
                            src.rename(self.log_path.with_suffix(f'.jsonl.{index + 1}'))
                    self.log_path.rename(self.log_path.with_suffix('.jsonl.1'))
                fd = os.open(self.log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'ab') as stream:
                    stream.write(encode(item))
            self.log_error = False
        except OSError:
            self.log_error = True
            self.activity = 'Control log unavailable; new mutations refused'

    def label(self, actor):
        return 'TUI' if actor == 'tui' else self.sessions.get(actor, {}).get('label', 'CLI')

    def source(self, actor=None):
        return 'tui' if (actor or self.actor) == 'tui' else 'cli'

    @contextmanager
    def context(self, actor, action=None):
        previous = self.actor, self.current_action, self.depth
        self.actor, self.current_action = actor, action
        self.depth += 1
        try:
            yield
        finally:
            self.actor, self.current_action, self.depth = previous

    def take(self, actor, requester=None):
        requester = actor if requester is None else requester
        self.emit('takeover-attempt', source=self.source(requester), actor=requester)
        if self.log_error:
            raise ControlError('audit_unavailable', 'takeover intent could not be recorded')
        self.generation += 1
        self.owner = actor
        for pending in list(self.pending.values()):
            key = pending.get('_job')
            if key and key in self.jobs and self.jobs[key]['state'] == 'awaiting_confirmation':
                self.jobs[key]['error'] = {'code': 'cancelled', 'message': 'control_changed'}
                if self.app._guided is not None and self.app._guided.get('_control_job') == key:
                    self.jobs[key]['state'] = 'cancelling'
                else:
                    self.tracker.finish(self.jobs[key], 'cancelled')
                for name in tuple(self.jobs[key]['_workflows']):
                    state = getattr(self.app, name)
                    if state and state.get('stage') in ('confirm', 'plan', 'upload-offer'):
                        setattr(self.app, name, None)
                        self.tracker.workflows.pop(name, None)
                        self.jobs[key]['_workflows'].discard(name)
        self.pending.clear()
        self.app.controller.pending_program = None
        controls = self.app.controller.live_controls
        if controls is not None and self.app.controller.model.status.mode == 'bridge':
            controls.cancel_input()
        with self.context(actor, 'take-control'):
            self.app.exit_keyboard()
        # Dismiss confirmations, never other navigation/settings overlays.
        for screen in list(self.app.screen_stack[1:]):
            if hasattr(screen, 'on_confirm'):
                screen.dismiss()
        self.emit('takeover', source=self.source(requester), actor=requester, generation=self.generation)
        self.activity = f'{self.source(actor).upper()} took control · generation {self.generation}'
        return self.control_state(actor)

    def available(self, name, actor, facts=None):
        action = self.actions[name]
        if action.mutate and actor != self.owner:
            return False, 'not_owner'
        from .n2l_console_actions import availability
        allowed, reason = availability(self, name, facts)
        return allowed, None if allowed else 'unavailable'

    def control_state(self, actor):
        return {'mode': self.source(self.owner), 'generation': self.generation,
                'controller': self.label(self.owner), 'last_activity': self.last_activity, 'activity': self.activity,
                'is_owner': actor == self.owner}

    def capabilities(self, actor):
        from .n2l_console_actions import describe, ARGUMENT_ENUMS, availability_snapshot
        result = {}
        facts = availability_snapshot(self)
        for name, action in self.actions.items():
            allowed, reason = self.available(name, actor, facts)
            arguments = {k: {'type': {str: 'string', int: 'integer', bool: 'boolean', dict: 'object'}[v], 'required': True}
                         for k, v in action.fields.items()}
            for key, schema in arguments.items():
                if (name, key) in ARGUMENT_ENUMS:
                    schema['enum'] = ARGUMENT_ENUMS[name, key]
            result[name] = {'description': describe(name), 'mutating': action.mutate, 'arguments': arguments,
                            'available': allowed, 'reason': None if allowed else {'code': reason, 'message': 'current control or resource is unavailable'}}
        return result

    def invoke(self, name, args, actor='tui'):
        from .n2l_console import ConsoleError, Busy
        known = name if isinstance(name, str) and name in self.actions else 'unknown'
        self.emit('attempt', action=known, source=self.source(actor), actor=actor)
        key = None
        previous_job = self.tracker.current
        try:
            if known == 'unknown':
                raise ControlError('unknown_action', 'unknown command or action')
            action = self.actions[name]
            action.validate(args)
            allowed, reason = self.available(name, actor)
            if not allowed:
                from .n2l_console_actions import availability
                raise ControlError(reason, 'take control first' if reason == 'not_owner' else availability(self, name)[1])
            if self.log_error and action.mutate and name not in ('app.cancel-job', 'console.command.cancel', 'build.cancel', 'files.cancel', 'console.stop', 'input.leave'):
                raise ControlError('audit_unavailable', 'action intent could not be recorded')
            key = self.tracker.reserve(name, actor)
            self.tracker.current = key
            previous_error = self.app.last_error
            self.app.last_error = ''
            with self.context(actor, name):
                result = action.handler(**args)
            if action.mutate:
                self.tracker.capture(key)
            if self.app.last_error:
                raise ControlError('rejected', 'action refused; inspect application diagnostics')
            if not action.mutate:
                self.app.last_error = previous_error
            self.emit('accepted', action=name, source=self.source(actor), actor=actor)
            self.activity = f'{self.label(actor)}: {name}'
            if actor == 'tui':
                self.last_human = time.monotonic()
            elif not name.startswith('view.'):
                pane = 'build' if name.startswith('build.') else 'linux' if name.startswith(('files.', 'host.')) else 'vga' if name.startswith('input.') or name == 'console.screen' else 'terminal'
                self.follow_target = pane
                if self.follow == 'on' or self.follow == 'auto' and time.monotonic() - self.last_human >= 5:
                    with self.context(actor, name):
                        self.app.action_tab(pane)
            self.capture_program(actor, name, args)
            job = self.jobs[key]
            if not job['_started']:
                del self.jobs[key]
                key = None
            else:
                self.tracker.retain(key)
                if any(p.get('_job') == key for p in self.pending.values()):
                    job['state'] = 'awaiting_confirmation'
                self.emit('job', action=name, job=key, state=job['state'], source=self.source(actor), actor=actor)
            return {'value': json.loads(json.dumps(result, default=str)) if isinstance(result, (str, int, float, bool, dict, list)) else None,
                    'job': key, 'confirmations': self.confirmations(actor)}
        except (ValueError, OSError, ConsoleError) as exc:
            code = exc.code if isinstance(exc, ControlError) else 'busy' if isinstance(exc, Busy) else 'rejected'
            self.emit('rejected', action=known, source=self.source(actor), actor=actor, code=code)
            if key and key in self.jobs:
                job = self.jobs[key]
                if not job['_started']:
                    del self.jobs[key]
                else:
                    job['error'] = {'code': code, 'message': 'action failed'}
            raise ControlError(code, str(exc) if isinstance(exc, ControlError) else 'action failed validation') from exc
        finally:
            self.tracker.current = previous_job

    def capture_program(self, actor, name, args):
        if name not in {'console.command.' + op for op in ('load', 'dma-load', 'dma-probe', 'go', 'monitor', 'warm-reset', 'upload-program', 'run-program', 'live', 'workbench', 'upload-workbench')}:
            return
        pending = self.app.controller.pending_program
        if pending and not any(p.get('_program') is pending for p in self.pending.values()):
            digest = pending[1].get('confirmation')
            if digest:
                self.add_confirmation(actor, name, args, lambda: self.app.controller.command('/confirm ' + digest),
                                      'Execute exact pending program plan', program=pending, digest=digest)

    def confirmation_inputs(self):
        w = self.app.workbench
        r = w.remote
        return (str(w.selected_source), w.source_revision, str(w.browser.selected_data),
                w.browser.selected_data_sha256, w.browser.selected_data_bytes,
                json.dumps(w.result, sort_keys=True, default=str) if w.result else None,
                r.reservation if r else None)

    def add_confirmation(self, actor, action, args, callback, description, program=None, digest=None, screen=None):
        if len(self.pending) >= 16:
            raise ControlError('capacity', 'pending confirmation limit reached')
        if actor != self.owner:
            actor = self.owner  # a running continuation's new preview needs the current controller
        token = secrets.token_hex(24)
        key = self.tracker.current
        if key:
            self.jobs[key]['_started'] = True
        self.pending[token] = {'action': action, 'description': description, 'generation': self.generation,
                               'digest': digest or hashlib.sha256(encode(args)).hexdigest(), '_actor': actor,
                               '_callback': callback, '_program': program, '_screen': screen,
                               '_session': self.app.controller.session, '_remote': self.app.workbench.remote, '_job': key,
                               'preview': {'effect': description}, '_inputs': self.confirmation_inputs()}
        if program is not None:
            self.pending[token]['preview'] = json.loads(json.dumps(program[1], default=str))
        self.emit('confirmation', action=action if action in self.actions else 'workflow', source=self.source(actor), actor=actor)
        return token

    def confirmations(self, actor):
        return [dict(token=token, **{k: v for k, v in value.items() if not k.startswith('_')})
                for token, value in self.pending.items() if value['_actor'] == actor and value['generation'] == self.generation]

    def confirm(self, token, actor):
        from .n2l_console import ConsoleError, Busy
        pending = self.pending.get(token)
        if not pending or pending['_actor'] != actor or actor != self.owner or pending['generation'] != self.generation:
            raise ControlError('stale_confirmation', 'confirmation no longer belongs to current owner')
        if pending['_session'] is not self.app.controller.session or pending['_remote'] is not self.app.workbench.remote:
            del self.pending[token]
            raise ControlError('stale_confirmation', 'session changed since confirmation was prepared')
        if pending['_inputs'] != self.confirmation_inputs():
            del self.pending[token]
            raise ControlError('stale_confirmation', 'selection or reserved child changed')
        if pending['_program'] is not None and pending['_program'] is not self.app.controller.pending_program:
            del self.pending[token]
            raise ControlError('stale_confirmation', 'program plan changed')
        self.emit('confirm-attempt', action=pending['action'] if pending['action'] in self.actions else 'workflow', source=self.source(actor), actor=actor)
        if self.log_error:
            raise ControlError('audit_unavailable', 'confirmation intent could not be recorded')
        del self.pending[token]
        screen = pending['_screen']
        if screen is not None and screen in self.app.screen_stack:
            screen.dismiss()
        key = pending['_job']
        previous, self.tracker.current = self.tracker.current, key
        try:
            with self.context(actor, pending['action']):
                self.app.last_error = ''
                result = pending['_callback']()
                if self.app.last_error:
                    raise ControlError('rejected', 'confirmation failed; inspect application diagnostics')
            self.tracker.capture(key)
        except (ValueError, OSError, ConsoleError) as exc:
            code = exc.code if isinstance(exc, ControlError) else 'busy' if isinstance(exc, Busy) else 'rejected'
            if key and key in self.jobs:
                self.jobs[key]['error'] = {'code': code, 'message': 'confirmation execution failed'}
            self.emit('confirmation-failed', source=self.source(actor), actor=actor, code=code)
            raise ControlError(code, 'confirmation execution failed; inspect operation state') from exc
        finally:
            self.tracker.current = previous
        if key and self.jobs[key]['state'] == 'awaiting_confirmation' and not any(
                p.get('_job') == key for p in self.pending.values()):
            self.jobs[key]['state'] = 'running'
        self.emit('confirmed', action=pending['action'] if pending['action'] in self.actions else 'workflow', source=self.source(actor), actor=actor)
        return {'job': key, 'value': result if isinstance(result, (str, int, dict, list, bool)) else None, 'confirmations': self.confirmations(actor)}

    def reject(self, token, actor):
        pending = self.pending.get(token)
        if not pending or pending['_actor'] != actor or actor != self.owner:
            raise ControlError('stale_confirmation', 'confirmation not owned')
        del self.pending[token]
        if pending['_program'] is not None:
            self.app.controller.pending_program = None
        screen = pending['_screen']
        if screen in self.app.screen_stack:
            screen.dismiss()
        key = pending['_job']
        if key and key in self.jobs:
            self.jobs[key]['error'] = {'code': 'cancelled', 'message': 'confirmation rejected'}
        self.emit('confirmation-rejected', action=pending['action'] if pending['action'] in self.actions else 'workflow', source=self.source(actor), actor=actor)
        return {'rejected': True}

    def invalidate_job_confirmations(self, key, code):
        """Expire only a failed workflow's previews without attributing a user rejection."""
        for token, pending in tuple(self.pending.items()):
            if pending.get('_job') != key:
                continue
            del self.pending[token]
            screen = pending['_screen']
            if screen is not None and screen in self.app.screen_stack:
                screen.dismiss()
            self.emit('confirmation-invalidated', source='system', actor='system',
                      action=pending['action'] if pending['action'] in self.actions else 'workflow',
                      job=key, code=code)

    def job_view(self, job):
        return {k: v for k, v in job.items() if not k.startswith('_')}

    def tick(self):
        self.tracker.tick()
        s = self.app.controller.model.status
        state = (s.connection, s.mode, s.health)
        if state != self.last_state:
            self.emit('state', connection=s.connection, mode=s.mode, health=s.health)
            self.last_state = state

    def snapshot(self, actor):
        a, c, w = self.app, self.app.controller, self.app.workbench
        status = c.model.status.as_dict()
        status['fault'] = str(status.get('fault') or '')[:1024]
        host = page([{'name': e.name, 'kind': e.kind, 'size': e.size} for e in w.entries])
        host.update(cursor=w.cursor, busy=w.busy, message=w.message[:1024], selected=str(w.browser.selected or ''),
                    selected_data=str(w.browser.selected_data or ''), artifact=w.result)
        files = page(a._files_rows)
        files.update(status=w.remote.file_status if w.remote else None, child=w.remote.child_status if w.remote else None,
                     workflow=None if a._files_mode is None else {k: a._files_mode.get(k) for k in ('stage', 'bridge_released')},
                     host_directory=str(w.browser.directory), host_root=str(w.browser.root),
                     fpga_directory=a.q('#fs-path').value if a._mounted_ok else '/',
                     destinations={'host': str(w.browser.root), 'fpga': '/tmp/n2l-inbox'},
                     active_source=a.workspace.active,
                     uncertain={'host': a._host_uncertain, 'guest_replace': a._guest_uncertain},
                     checked={side: sorted(names) for side, names in a.workspace.checked.items()},
                     copy=None if a._copy is None else {'side': a._copy['side'], 'stage': a._copy['stage'],
                          'done': len(a._copy['receipts']), 'total': len(a._copy.get('files', [])),
                          'progress': a.copy_progress(),
                          'conflicts': [{k: value for k, value in entry.items() if k != 'identity'}
                                        for entry in a._copy.get('conflicts', [])]},
                     delete=None if a._delete is None else {'side': a._delete['side'], 'stage': a._delete['stage'],
                           'done': len(a._delete['done']), 'total': len(a._delete['files']) + len(a._delete['directories'])},
                     progress=a.workspace.progress[:1024], receipts=a.workspace.receipts[-16:])
        return {'instance': self.instance, 'revision': self.revision, 'control': self.control_state(actor),
                'status': status, 'busy': c.busy,
                'view': {'tab': a.q('#tabs').active if a._mounted_ok else 'terminal', 'section': w.tab,
                         'selection': {'host': w.cursor, 'files': a.selected_file() if a._mounted_ok else None},
                         'keyboard': a.keyboard, 'follow': self.follow},
                'host': host, 'files': files, 'build': a.build_info(), 'pipeline': self.app.chips,
                'limits': {'frame_bytes': FRAME_LIMIT, 'events': EVENT_LIMIT, 'log_bytes': LOG_LIMIT,
                           'log_segments': 4, 'attachments': MAX_SESSIONS, 'jobs': MAX_JOBS, 'dedup': 128, 'follow_idle_seconds': 5},
                'audit_available': not self.log_error, 'event_cursor': self.sequence,
                'confirmations': self.confirmations(actor),
                'jobs': [self.job_view(j) for j in list(self.jobs.values())[-16:]]}

    def authenticate(self, request):
        if request.get('instance') != self.instance:
            raise ControlError('stale_instance', 'attach to this running instance explicitly')
        token = request.get('session')
        if not isinstance(token, str) or token not in self.sessions:
            raise ControlError('invalid_session', 'attach first')
        return token

    def process(self, request):
        if not isinstance(request, dict) or request.get('v') != VERSION or not isinstance(request.get('op'), str):
            raise ControlError('invalid_request', 'v=1 and op are required')
        op = request['op']
        if op == 'discover':
            return self.identity()
        if op == 'attach':
            if request.get('instance') != self.instance:
                raise ControlError('stale_instance', 'instance identity required')
            if len(self.sessions) >= MAX_SESSIONS:
                raise ControlError('capacity', 'attachment limit reached')
            token = secrets.token_hex(32)
            self.sessions[token] = {'highwater': 0, 'cache': {}, 'label': 'CLI-' + str(len(self.sessions) + 1)}
            self.emit('attached', source='cli', actor=token)
            return {'session': token, 'instance': self.instance, 'generation': self.generation, 'next_id': 1}
        actor = self.authenticate(request)
        if op == 'take-control':
            return self.take(actor if request['mode'] == 'cli' else 'tui', requester=actor)
        if op == 'state':
            return self.snapshot(actor)
        if op == 'capabilities':
            return self.capabilities(actor)
        if op == 'events':
            after = request.get('after', 0)
            if type(after) is not int or after < 0 or after > self.sequence:
                raise ControlError('invalid_arguments', 'after must be an existing nonnegative cursor')
            first = self.events[0]['seq'] if self.events else self.sequence + 1
            limit = request.get('limit', 128)
            if type(limit) is not int or not 1 <= limit <= 128:
                raise ControlError('invalid_arguments', 'limit must be 1..128')
            batch = [e for e in self.events if e['seq'] > after][:limit]
            return {'gap': after < first - 1, 'oldest': first, 'revision': self.revision,
                    'next': batch[-1]['seq'] if batch else self.sequence, 'events': batch}
        if op == 'jobs':
            return [self.job_view(j) for j in self.jobs.values()]
        if op == 'job':
            job = self.jobs.get(request.get('job'))
            if not job:
                raise ControlError('not_found', 'job is not retained')
            return self.job_view(job)
        mutating = op == 'confirm' or (op == 'action' and self.actions.get(request.get('name'), Action(None, {})).mutate)
        if mutating and request.get('generation') != self.generation:
            raise ControlError('stale_generation', 'ownership changed; inspect state and explicitly take control')
        if op == 'action':
            return self.invoke(request.get('name'), request.get('args', {}), actor)
        if op == 'confirm':
            return self.confirm(request.get('token'), actor)
        raise ControlError('invalid_request', 'unknown operation')

    def request(self, request):
        if not isinstance(request, dict):
            raise ControlError('invalid_request', 'object required')
        schemas = {
            'discover': (set(), set()), 'attach': ({'instance'}, {'label'}),
            'state': (set(), set()), 'capabilities': (set(), set()),
            'take-control': ({'mode'}, set()), 'action': ({'name', 'args'}, {'expected_revision'}),
            'confirm': ({'token'}, {'expected_revision'}), 'jobs': (set(), set()),
            'job': ({'job'}, set()), 'events': ({'after'}, {'limit'}),
        }
        op = request.get('op')
        if request.get('v') != 1 or type(request.get('v')) is not int:
            raise ControlError('unsupported_version', 'protocol v=1 required')
        if type(request.get('id')) is not int or request['id'] <= 0:
            raise ControlError('invalid_request', 'positive integer id required')
        if not isinstance(op, str) or op not in schemas:
            raise ControlError('invalid_request', 'unknown operation')
        required, optional = schemas[op]
        envelope = {'v', 'id', 'op'} | (set() if op in ('discover', 'attach') else {'instance', 'session', 'generation'})
        if not required <= request.keys() or set(request) - (envelope | required | optional):
            raise ControlError('invalid_request', 'missing or unknown request fields')
        for field in ('instance', 'session', 'name', 'token', 'job', 'label'):
            if field in request and not isinstance(request[field], str):
                raise ControlError('invalid_arguments', field + ' must be string')
        if 'args' in request and not isinstance(request['args'], dict):
            raise ControlError('invalid_arguments', 'args must be object')
        for field in ('generation', 'expected_revision'):
            if field in request and (type(request[field]) is not int or request[field] < 0):
                raise ControlError('invalid_arguments', field + ' must be nonnegative integer')
        if op == 'take-control' and request['mode'] not in ('tui', 'cli'):
            raise ControlError('invalid_arguments', 'mode must be tui or cli')
        if request.get('op') in ('discover', 'attach'):
            return self.process(request)
        actor = self.authenticate(request)
        number = request.get('id')
        if type(number) is not int or number <= 0:
            raise ControlError('invalid_request', 'positive monotonic integer id required')
        session = self.sessions[actor]
        digest = hashlib.sha256(encode(request)).hexdigest()
        cache = session['cache']
        if number in cache:
            old_digest, result, error, revision = cache[number]
            if digest != old_digest:
                raise ControlError('request_conflict', 'request id reused with different payload')
            if error:
                raise ControlError(*error)
            return result
        if number <= session['highwater']:
            raise ControlError('outcome_expired', 'inspect current state; this request outcome is no longer retained')
        session['highwater'] = number
        result, error = None, None
        try:
            if 'expected_revision' in request and request['expected_revision'] != self.revision:
                raise ControlError('stale_revision', 'state revision changed')
            result = self.process(request)
        except (ValueError, OSError) as exc:
            error = (exc.code, str(exc)) if isinstance(exc, ControlError) else ('rejected', 'action failed validation')
        cache[number] = [digest, result, error, None]
        while len(cache) > 128:
            del cache[next(iter(cache))]
        if error:
            raise ControlError(*error)
        return result

    async def connection(self, reader, writer):
        if len(self._writers) >= 32:
            writer.close()
            return
        self._writers.add(writer)
        request_id = None
        request_actor = 'cli'
        request_action = 'unknown'
        try:
            try:
                raw = await asyncio.wait_for(reader.readline(), 5)
            except ValueError:
                raise ControlError('too_large', 'request exceeds 64 KiB')
            except asyncio.TimeoutError:
                raise ControlError('timeout', 'request deadline exceeded')
            if len(raw) > FRAME_LIMIT or not raw.endswith(b'\n'):
                raise ControlError('too_large', 'bounded newline JSON request required')
            try:
                request = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            except (ValueError, UnicodeError):
                raise ControlError('invalid_request', 'invalid JSON')
            if isinstance(request, dict):
                credential = request.get('session')
                if isinstance(credential, str) and credential in self.sessions:
                    request_actor = credential
                name = request.get('name')
                if isinstance(name, str) and name in self.actions:
                    request_action = name
                request_id = request.get('id')
                if not isinstance(request_id, (str, int)) or len(str(request_id)) > 128:
                    raise ControlError('invalid_request', 'id must be a short string or integer')
            self.request_id = request_id
            result = self.request(request)
            self.request_id = None
            response = {'v': 1, 'id': request_id, 'ok': True, 'result': result}
        except (ValueError, OSError, asyncio.TimeoutError) as exc:
            code = exc.code if isinstance(exc, ControlError) else 'invalid_request'
            self.emit('request-rejected', source='cli', actor=request_actor, action=request_action, code=code)
            response = {'v': 1, 'id': request_id, 'ok': False, 'error': {'code': code, 'message': str(exc)[:256] if isinstance(exc, ControlError) else 'invalid request'}}
        except Exception:
            self.emit('request-rejected', source='cli', actor=request_actor, action=request_action, code='operation_failed')
            response = {'v': 1, 'id': request_id, 'ok': False, 'error': {'code': 'operation_failed', 'message': 'application action failed'}}
        self.request_id = None
        response.update(instance=self.instance, revision=self.revision)
        if isinstance(locals().get('request'), dict):
            credential, number = request.get('session'), request.get('id')
            session = self.sessions.get(credential) if isinstance(credential, str) else None
            cached = session['cache'].get(number) if session and type(number) is int else None
            if cached and cached[0] == hashlib.sha256(encode(request)).hexdigest():
                if cached[3] is None:
                    cached[3] = response['revision']
                else:
                    response['revision'] = cached[3]
        try:
            payload = encode(response)
            if len(payload) > FRAME_LIMIT:
                payload = encode({'v': 1, 'id': request_id, 'instance': self.instance, 'revision': self.revision, 'ok': False, 'error': {'code': 'too_large', 'message': 'use bounded inspection'}})
            writer.write(payload)
            await asyncio.wait_for(writer.drain(), 2)
        except (ConnectionError, OSError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            self._writers.discard(writer)
