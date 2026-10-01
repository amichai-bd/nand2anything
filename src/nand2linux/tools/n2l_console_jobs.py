"""Operation receipts and composite continuations for attached application jobs.

Completion comes from the domain worker's consumed result, never disappearance
of a Python object or an unrelated UI error. Composite continuations retain the
job context that admitted them; the transport worker itself is never replaced.
"""
from __future__ import annotations
import time
import queue
import threading
import json
import uuid
from .n2l_console_control import ControlError, MAX_JOBS

TERMINAL = ('succeeded', 'failed', 'cancelled', 'unresolved')
WORKFLOWS = ('_screen', '_monitor', '_send', '_files_mode', '_copy', '_delete', '_keyboard_run', '_guided', '_flow')


class JobTracker:
    def __init__(self, control):
        self.control = control
        self.current = None
        self.operations = {}
        self.workflows = {}
        self.step_jobs = {}
        self.remote_jobs = {}
        self.sync_job = None
        self.handbacks = {}
        self.background = {}
        self.completions = queue.SimpleQueue()
        self.background_callbacks = {}
        app = control.app
        app.controller.lifecycle = lambda *args: self.lifecycle('console', *args)
        app.workbench.lifecycle = lambda *args: self.lifecycle('host', *args)
        self.install_continuations()

    def start_background(self, operation, function, complete=None):
        identifier = uuid.uuid4().hex
        cancelled = threading.Event()
        self.lifecycle('background', 'started', identifier, operation, None, None)
        key = self.operations.get(('background', identifier))
        self.background[identifier] = cancelled
        if complete is not None:
            self.background_callbacks[identifier] = complete
        if key:
            self.control.jobs[key]['_handles']['background'] = identifier
        def work():
            try:
                value, messages, error = function(cancelled)
            except Exception:
                value, messages, error = None, [], 'background operation failed'
            self.completions.put((identifier, operation, value, messages, error))
        threading.Thread(target=work, name='n2l-' + operation, daemon=True).start()
        return identifier

    def reserve(self, action, actor):
        jobs = self.control.jobs
        if len(jobs) >= MAX_JOBS:
            oldest = next((key for key, job in jobs.items() if job['state'] in TERMINAL), None)
            if oldest is None:
                raise ControlError('capacity', 'all retained jobs are active')
            # Eviction happens only if this invocation actually starts a job.
        key = uuid.uuid4().hex
        jobs[key] = {'id': key, 'action': action, 'source': self.control.source(actor),
                     'controller': self.control.label(actor), 'state': 'running',
                     'progress': {'current': None, 'total': None, 'unit': None, 'message': 'Starting'},
                     'started_at': time.time(), 'ended_at': None, 'result': None, 'error': None,
                     '_actor': actor, '_handles': {}, '_operations': set(), '_workflows': set(), '_started': False}
        return key

    def retain(self, key):
        jobs = self.control.jobs
        while len(jobs) > MAX_JOBS:
            oldest = next((other for other, job in jobs.items() if other != key and job['state'] in TERMINAL), None)
            if oldest is None:
                raise ControlError('capacity', 'no terminal job can be evicted')
            del jobs[oldest]

    def lifecycle(self, domain, kind, identifier, operation, result, error):
        pair = domain, identifier
        if domain == 'console' and kind == 'finished':
            for wait in self.handbacks.values():
                if wait['operation'] == identifier:
                    wait['receipt'] = (operation, result, error)
                    c = self.control.app.controller
                    wait['status'] = c.model.status.as_dict()
                    wait['identity_matches'] = c.session is wait['session'] and c.live_controls is wait['controls']
        if kind == 'started':
            key = self.current
            if key is None and domain == 'console' and operation == 'readtext':
                key = next((k for k, j in self.control.jobs.items() if j['action'] == 'console.command.refresh' and j['state'] not in TERMINAL), None)
            if key is None:
                # Legacy live startup may submit before the first UI request.
                action = ('console.command.' if domain == 'console' else 'host.') + operation.lower()
                if action not in self.control.actions:
                    return
                key = self.reserve(action, self.control.owner)
                self.retain(key)
            self.operations[pair] = key
            job = self.control.jobs[key]
            job['_operations'].add(pair)
            job['_handles'][domain] = identifier
            job['_started'] = True
        else:
            key = self.operations.pop(pair, None)
            if key is None:
                return
            job = self.control.jobs[key]
            job['_operations'].discard(pair)
            if error:
                uncertain = (domain == 'console' and operation in ('live', 'bridge', 'workbench', 'mailbox-files')
                             and not (operation in ('bridge', 'mailbox-files') and self.control.app.controller.session.status.health == 'ok'))
                job['error'] = {'code': 'unresolved' if uncertain else 'cancelled' if 'cancel' in str(error).lower() else 'operation_failed',
                                'message': f'{domain} {operation} did not complete successfully'}
            # Retain bounded safe result metadata, not arbitrary shell output.
            # Copy owns its verified publication receipt. A later relay
            # handback describes the helper ELF, not the copied file.
            if isinstance(result, dict) and 'files_copied' not in (job['result'] or {}):
                job['result'] = dict(job['result'] or {}, **json.loads(json.dumps({k: result[k] for k in ('sha256', 'bytes', 'artifact', 'mode', 'bundle', 'summary') if k in result}, default=str)))

    def await_handback(self):
        """Observe the exact existing worker; requesting exit is not completion."""
        key = self.current
        if key is None:
            return
        c = self.control.app.controller
        job = self.control.jobs[key]
        job['_started'] = True
        job['_workflows'].add('_handback')
        self.handbacks[key] = {'operation': c.operation_id, 'session': c.session,
                              'controls': c.live_controls, 'token': c.bridge_info.get('token'),
                              'files': self.control.app._files_mode, 'receipt': None}

    def poll_handbacks(self):
        app = self.control.app
        c = app.controller
        for key, wait in tuple(self.handbacks.items()):
            job = self.control.jobs[key]
            receipt = wait['receipt']
            error = None
            if receipt is None:
                if c.session is wait['session'] and c.live_controls is wait['controls']:
                    continue
                error = 'session changed before handback was verified'
            elif not wait['identity_matches']:
                error = 'session changed before handback was verified'
            elif receipt[2]:
                error = 'shell sync failed after bridge release' if receipt[0] == 'sync' else 'relay or bridge handback failed'
            elif receipt[0] == 'bridge':
                result = receipt[1] or {}
                if not result.get('released') or not wait['token'] or result.get('token') != wait['token']:
                    error = 'bridge release unproven'
                else:
                    job['result'] = {'bridge_released': True, 'shell_mode': wait['status']['mode']}
                    if wait['status']['mode'] != 'linux':
                        # Successful release is not program exit. Finish Return
                        # without injecting a shell probe into the foreground.
                        job['result']['program_exit'] = 'not observed'
                        job['_workflows'].discard('_handback')
                        del self.handbacks[key]
                        continue
                    # No bridge keys were sent and checked idle-shell provenance
                    # survived; retain the existing bounded Return sync.
                    previous, self.current = self.current, key
                    try:
                        with self.control.context(job['_actor'], job['action']):
                            c.submit('sync')
                        wait['operation'] = c.operation_id
                        wait['receipt'] = None
                    except Exception:
                        error = 'shell sync could not start after bridge release'
                    finally:
                        self.current = previous
                    if error is None:
                        continue
            elif wait['status']['mode'] != 'linux' or wait['status']['health'] != 'ok':
                error = 'shell readiness unproven after handback'
            elif wait['files'] is not None and app._files_mode is wait['files']:
                if wait['files']['stage'].startswith('blocked;'):
                    error = wait['files']['stage']
                else:
                    continue
            if error:
                job['error'] = {'code': 'unresolved', 'message': error}
            job['_workflows'].discard('_handback')
            del self.handbacks[key]

    def capture(self, key):
        if key is None or key not in self.control.jobs:
            return
        app, job = self.control.app, self.control.jobs[key]
        if app._sync_pending and self.sync_job is None:
            self.sync_job = key
            job['_workflows'].add('_sync_pending')
            job['_started'] = True
        for name in WORKFLOWS:
            if name == '_files_mode' and key in self.handbacks:
                continue  # Handback watches its receipt, not the resumed bridge lifetime.
            state = getattr(app, name)
            if state is not None and name not in self.workflows and '_control_job' not in state and state.get('stage') != 'active':
                state['_control_job'] = key
                self.workflows[name] = key
                job['_workflows'].add(name)
                job['_started'] = True
        if app.step is not None and id(app.step) not in self.step_jobs:
            self.step_jobs[id(app.step)] = (key, app.step)
            job['_operations'].add(('step', id(app.step)))
            job['_handles']['step'] = app.step
            job['_started'] = True
        remote = app.workbench.remote
        if remote:
            for domain, identifier, active in (
                ('file', remote.job, remote.file_steps is not None or remote.file_pending is not None),
                ('child', remote.reservation, remote.child_steps is not None or remote.child_pending is not None)):
                pair = domain, (id(remote), identifier)
                if active and pair not in self.remote_jobs:
                    self.remote_jobs[pair] = (key, remote)
                    job['_operations'].add(pair)
                    job['_handles'][domain] = remote
                    job['_started'] = True

    def error(self):
        if self.current and self.current in self.control.jobs:
            job = self.control.jobs[self.current]
            if job['error'] is None:
                job['error'] = {'code': 'operation_failed', 'message': 'application operation failed; inspect its diagnostics'}

    def install_continuations(self):
        app = self.control.app
        for method, workflow in (('advance_screen', '_screen'), ('advance_monitor', '_monitor'),
                                 ('advance_send', '_send'), ('advance_files_mode', '_files_mode'),
                                 ('advance_copy', '_copy'), ('advance_delete', '_delete'),
                                 ('advance_keyboard_run', '_keyboard_run'), ('advance_guided', '_guided'),
                                 ('advance_flow', '_flow')):
            original = getattr(app, method)
            def advance(original=original, workflow=workflow):
                key = self.workflows.get(workflow)
                if key is None:
                    return original()
                job = self.control.jobs[key]
                if job['state'] in TERMINAL:
                    return
                guided_copy = workflow == '_copy' and app._guided is not None and app._guided.get('_control_job') == key
                if job['state'] == 'cancelling' and workflow not in ('_files_mode', '_guided', '_flow') and not guided_copy:
                    state = getattr(app, workflow)
                    if job['_operations']:
                        return
                    if state and state.get('stage') == 'build' and workflow in ('_screen', '_monitor') and not any(k in state for k in ('result', 'error', 'args')):
                        return
                    job['error'] = {'code': 'cancelled', 'message': 'workflow stopped before its next step'}
                    if workflow == '_copy':
                        app.cancel_copy()
                    elif workflow == '_delete':
                        app.cancel_delete()
                    else:
                        setattr(app, workflow, None)
                    if getattr(app, workflow) is not None:
                        return
                    self.workflows.pop(workflow, None)
                    job['_workflows'].discard(workflow)
                    return
                previous, self.current = self.current, key
                try:
                    with self.control.context(job['_actor'], job['action']):
                        original()
                        self.capture(key)
                    state = getattr(app, workflow)
                    if state is None or (workflow == '_files_mode' and (state['stage'] == 'active' or state['stage'].startswith('blocked;'))):
                        if state and 'blocked' in state['stage']:
                            job['error'] = {'code': 'operation_failed' if state['stage'] == 'blocked; shell sync unproven' else 'unresolved', 'message': state['stage']}
                            job['result'] = dict(job['result'] or {}, bridge_released=state.get('bridge_released', False))
                        self.workflows.pop(workflow, None)
                        job['_workflows'].discard(workflow)
                finally:
                    self.current = previous
            setattr(app, method, advance)
        chain_sync = app.chain_sync
        def advance_sync():
            key = self.sync_job
            if key is None:
                return chain_sync()
            job = self.control.jobs[key]
            previous, self.current = self.current, key
            try:
                with self.control.context(job['_actor'], job['action']):
                    chain_sync()
                if not app._sync_pending:
                    job['_workflows'].discard('_sync_pending')
                    self.sync_job = None
            finally:
                self.current = previous
        app.chain_sync = advance_sync
        error = app.note_error
        def note(text):
            self.error()
            error(text)
        app.note_error = note

    def tick(self):
        self.poll_handbacks()
        while not self.completions.empty():
            identifier, operation, value, messages, error = self.completions.get_nowait()
            cancelled = self.background.pop(identifier, None)
            if cancelled is not None and cancelled.is_set():
                error = 'background operation cancelled'
            self.control.app.controller.model.log.extend(messages)
            if error:
                self.control.app.last_error = error
                self.control.app.controller.model.log.append('ERROR ' + error)
            callback = self.background_callbacks.pop(identifier, None)
            key = self.operations.get(('background', identifier))
            if callback is not None:
                previous, self.current = self.current, key
                job = self.control.jobs.get(key)
                if job and (job['state'] in TERMINAL or job['state'] == 'cancelling' or job['error']):
                    error = ('background operation cancelled' if job['state'] in ('cancelled', 'cancelling') or
                             (job['error'] or {}).get('code') == 'cancelled' else
                             'background continuation stopped after job failure')
                try:
                    with self.control.context(job['_actor'] if job else self.control.owner,
                                              job['action'] if job else operation):
                        callback(value, error)
                        self.capture(key)
                except Exception as exc:
                    error = str(exc)
                    self.control.app.note_error(error)
                finally:
                    self.current = previous
            self.lifecycle('background', 'finished', identifier, operation, value, error)
        for identifier, (key, step) in tuple(self.step_jobs.items()):
            if step.done:
                job = self.control.jobs[key]
                job['_operations'].discard(('step', identifier))
                if step.error:
                    job['error'] = {'code': 'cancelled' if 'cancel' in step.error.lower() else 'operation_failed', 'message': 'pipeline step failed; inspect retained step log'}
                del self.step_jobs[identifier]
        for pair, (key, remote) in tuple(self.remote_jobs.items()):
            domain, identifier = pair
            job = self.control.jobs[key]
            if self.control.app.workbench.remote is not remote:
                job['error'] = {'code': 'unresolved', 'message': 'remote session changed before completion'}
            elif getattr(remote, domain + '_fault'):
                job['error'] = {'code': 'unresolved', 'message': domain + ' outcome is uncertain'}
            elif getattr(remote, domain + '_steps') is not None or getattr(remote, domain + '_pending') is not None:
                if domain == 'file' and remote.transfer and job['action'] in (
                        'files.download', 'files.command.download',
                        'files.upload', 'files.command.upload',
                        'files.upload-data', 'files.command.upload-data',
                        'files.copy-to-host', 'files.copy-to-fpga'):
                    t = remote.transfer
                    job['progress'] = {'current': t['acknowledged'], 'total': t['total'], 'unit': 'bytes', 'message': 'acknowledged'}
                continue
            elif domain == 'child' and remote.child_state == remote.c.State.RUNNING:
                continue  # RUNNING ACK is not process completion
            elif domain == 'file' and remote.file_open:
                # Publish conflict and failed-but-open transfers need explicit
                # cancellation; they are not successful completed file jobs.
                if remote.conflict or remote.file_status.startswith('FAILED'):
                    job['error'] = {'code': 'operation_failed', 'message': 'file operation failed; explicit cleanup required'}
                else:
                    continue
            if domain == 'file' and remote.file_status == 'File job CANCELLED':
                job['error'] = {'code': 'cancelled', 'message': 'file cancellation acknowledged'}
            if domain == 'child' and remote.child_state == remote.c.State.CANCELLED:
                job['error'] = {'code': 'cancelled', 'message': 'reservation cancellation acknowledged'}
            if domain == 'child' and remote.child_state == remote.c.State.LAUNCH_ERROR:
                job['error'] = {'code': 'operation_failed', 'message': remote.child_status}
            if domain == 'file':
                action = job['action']
                if action in ('files.download', 'files.command.download'):
                    job['result'] = remote.download
                elif action in ('files.upload', 'files.command.upload',
                                'files.upload-data', 'files.command.upload-data'):
                    job['result'] = remote.uploaded
                elif action in ('files.copy-to-host', 'files.copy-to-fpga', 'build.copy-to-fpga', 'files.delete-selected'):
                    job['result'] = job['result'] or {'status': 'copy in progress'}
                else:
                    job['result'] = {'status': remote.file_status}
                if job['result'] is None and job['error'] is None:
                    job['error'] = {'code': 'operation_failed', 'message': 'file completion receipt missing'}
            else:
                job['result'] = {'status': remote.child_status}
            job['_operations'].discard(pair)
            del self.remote_jobs[pair]
        for job in self.control.jobs.values():
            if job['state'] in TERMINAL or not job['_started']:
                continue
            self.update_progress(job)
            if any(p.get('_job') == job['id'] for p in self.control.pending.values()):
                job['state'] = 'awaiting_confirmation'
                continue
            if job['_operations'] or job['_workflows'] or (job['action'] == 'console.command.refresh' and self.control.app.controller.refresh_left):
                if job['state'] == 'awaiting_confirmation':
                    job['state'] = 'running'
                continue
            error = job['error']
            state = ('unresolved' if error and error['code'] == 'unresolved' else
                     'cancelled' if error and error['code'] == 'cancelled' else
                     'failed' if error else 'succeeded')
            self.finish(job, state)

    def finish(self, job, state):
        job['state'], job['ended_at'] = state, time.time()
        job['progress'] = dict(job['progress'] or {}, message=state, state=state)
        self.control.emit('job', job=job['id'], action=job['action'], state=state, source=job['source'])
        self.control.activity = f"{job['controller']}: {job['action']} {state}"

    def update_progress(self, job):
        """Measured bytes only; all other phases have an explicitly unknown total."""
        app = self.control.app
        phase = job['action'] + ': ' + job['state']
        measured = None
        if 'host' in job['_handles']:
            phase = app.workbench.build_message
        if 'background' in job['_handles'] and app.workbench.saved_pending:
            phase = 'Validating local files'
        if 'step' in job['_handles']:
            phase = 'Pipeline: ' + job['action']
            step = job['_handles']['step']
            fraction = step.progress() if hasattr(step, 'progress') else None
            if fraction is not None:
                measured = dict(acknowledged=fraction * 100, total=100, unit='percent')
        for name in job['_workflows']:
            state = getattr(app, name, None)
            if isinstance(state, dict):
                phase = name.removeprefix('_') + ': ' + str(state.get('stage', 'working'))
        if '_guided' in job['_workflows'] and app._guided is not None:
            phase = app._guided['stage']
        if '_flow' in job['_workflows'] and app._flow is not None:
            phase = app.flow_summary() + ' · ' + phase
        copy_action = job['action'] in ('build.copy-to-fpga', 'files.copy-to-fpga', 'files.copy-to-host')
        if '_copy' in job['_workflows'] or (copy_action and app._copy is not None):
            progress = app.copy_progress()
            if progress is not None:
                job['progress'] = dict(progress, state=job['state'])
                return
        if copy_action and app._guided is not None and app._guided.get('stage') in ('closing Files', 'restoring VGA'):
            phase = ('Cancelling' if job['state'] == 'cancelling' else 'Finishing') + ' · returning control'
        remote = app.workbench.remote
        if remote and not copy_action and job['_handles'].get('file') is remote:
            transfer = remote.transfer
            if transfer and (remote.file_steps is not None or remote.file_pending is not None):
                measured = transfer
        job['progress'] = {
            'current': measured['acknowledged'] if measured else None,
            'total': measured['total'] if measured else None,
            'unit': measured.get('unit', 'bytes') if measured else None,
            'message': phase, 'state': job['state']}
