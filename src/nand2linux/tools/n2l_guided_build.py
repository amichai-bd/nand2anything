"""Confirmed Build handoffs composed from the existing Controller operations.

This layer owns sequencing and receipts, never transport or shell authority.
"""
from __future__ import annotations

import time
from pathlib import Path

from . import n2l_build_run as build_run, n2l_digest as digests, n2l_workbench as host
from .n2l_files_workspace import file_limit

FLOW_PHASES = ('build', 'copy', 'run')


class GuidedBuild:
    def confirm_build_flow(self, state):
        """Start Build+Copy+Run: the Build phase is the ordinary Build button's job."""
        c, wb = self.controller, self.workbench
        if (self._flow is not None or c.session is not state['session'] or
                self.control.generation != state['generation'] or wb.source_revision != state['revision'] or
                str(wb.selected_source) != state['source']):
            raise ValueError('Build+Copy+Run approval expired; review the action again')
        self._flow_phases = dict.fromkeys(FLOW_PHASES, 'pending')
        self._flow = dict(state, stage='build', phases=self._flow_phases)
        self._flow_phases['build'] = 'running'
        try:
            self.start_selected_build(True)
        except (OSError, ValueError, RuntimeError) as exc:
            self.flow_fail(str(exc))
            raise

    def flow_summary(self):
        phases = self._flow_phases or {}
        return 'Build+Copy+Run: ' + ' · '.join(f'{name.capitalize()} {phases.get(name, "pending")}'
                                               for name in FLOW_PHASES)

    def _flow_job(self):
        return self.control.jobs.get((self._flow or {}).get('_control_job'))

    def _flow_end(self, outcome):
        state, job = self._flow, self._flow_job()
        state['phases'][state['stage']] = outcome
        if job is not None:
            receipt = self._build_copy_receipt
            job['result'] = dict(job['result'] or {}, phases=dict(state['phases']))
            if receipt is not None:
                job['result']['copied'] = {k: receipt[k] for k in ('path', 'sha256', 'bytes', 'already_present')
                                           if k in receipt}
        self._flow = None

    def flow_fail(self, message):
        job = self._flow_job()
        if job is not None and job['error'] is None:
            job['error'] = {'code': 'operation_failed', 'message': message}
        phase = self._flow['stage']
        self._flow_end('failed')
        self.note_error(f'Build+Copy+Run stopped at {phase}: {message}')

    def advance_flow(self):
        """Chain the ordinary Build, Copy and Run steps; stop at the first failed phase.

        Each phase leaves exactly the state its own button would, so a stopped
        flow can be continued with the individual buttons."""
        state = self._flow
        if state is None:
            return
        wb, job = self.workbench, self._flow_job()
        stage = state['stage']
        try:
            if stage == 'build' and wb.busy:
                return
            if stage == 'copy' and (self._guided is not None or self._copy is not None or wb.saved_pending):
                return
            if stage == 'run' and (self._guided is not None or self._keyboard_run is not None or wb.saved_pending):
                return
            if job is not None and (job['error'] or job['state'] == 'cancelling'):
                cancelled = job['state'] == 'cancelling' or (job['error'] or {}).get('code') == 'cancelled'
                self._flow_end('cancelled' if cancelled else 'failed')
                return
            if stage == 'build':
                result = wb.result
                if not result or result.get('status') != 'validated':
                    self.flow_fail('Build did not produce a validated executable')
                    return
                state['phases']['build'], state['stage'], state['phases']['copy'] = 'succeeded', 'copy', 'running'
                self.start_build_copy(approved=lambda plan: self.confirm_guided(self.flow_plan(plan)))
            elif stage == 'copy':
                receipt = self._build_copy_receipt
                if receipt is None or receipt['sha256'] != (wb.result or {}).get('sha256'):
                    self.flow_fail('Copy did not return a verified Inbox receipt')
                    return
                copied = 'already present' if receipt.get('already_present') else 'succeeded'
                state['phases']['copy'], state['stage'], state['phases']['run'] = copied, 'run', 'running'
                self.offer_build_run(state['arguments'], approved=lambda plan: self.confirm_guided(self.flow_plan(plan)))
            elif not job or (job['result'] or {}).get('status') != 'command sent':
                self.flow_fail('Run command delivery unproven; never replayed')
            else:
                self._flow_end('succeeded')
        except (OSError, ValueError, RuntimeError) as exc:
            if self._flow is state:
                self.flow_fail(str(exc))

    def flow_plan(self, plan):
        """Build+Copy+Run keeps VGA stopped between Copy and Run and restores it once after Run."""
        state = self._flow
        if plan['kind'] == 'copy':
            state['restore'] = plan['restore']
            return dict(plan, restore=False, deferred=plan['restore'])
        return dict(plan, restore=plan['restore'] or state.get('restore', False))

    def run_receipt_current(self, receipt):
        """Copy's receipt is still what the guest holds: Run may skip Sync and the rehash.

        Any Session operation since the receipt (sync, exec, bridge/VGA, Files,
        input, reconnect) changes `guest_operations` or the Session and breaks it."""
        c = self.controller
        s = c.session
        return bool(receipt is not None and receipt.get('identity') is not None and s is not None and
                    receipt['session'] is s and receipt.get('operations') is not None and
                    getattr(s, 'guest_operations', None) == receipt['operations'] and
                    not s.run_output_pending and s.status.mode == 'linux' and s.status.health == 'ok' and
                    self._files_mode is None and not c.busy)

    def guided_available(self, kind='copy'):
        c, w = self.controller, self.workbench
        st, r = c.model.status, w.remote
        if (self._guided is not None or self._copy is not None or self._delete is not None or
                self._keyboard_run is not None or self._screen is not None or self._send is not None or
                w.busy or c.closing or c.live_blocked or c.session is None or
                getattr(c.session, 'passive_only', False) or st.connection != 'connected' or
                st.health not in ('ok', 'busy') or self._host_uncertain or self._guest_uncertain):
            return False
        if self._files_mode is not None:
            return bool(self._files_mode['stage'] == 'active' and
                        self._files_mode.get('backend') == 'mailbox' and
                        self._files_mode['session'] is c.session and r is not None and
                        r.controls.file_ready and not r.file_open and not r.file_fault and
                        r.file_steps is None and r.file_pending is None and not r.child_fault and
                        r.child_steps is None and r.child_pending is None and r.child_state is None)
        if r is not None or (kind == 'copy' and self.current_settings_cached().get('files_backend', 'mailbox') != 'mailbox'):
            return False
        return bool((st.mode == 'bridge' and self.live_session() and c.live_controls is not None and
                     not c.live_controls.exit.is_set()) or
                    (st.mode in ('linux', 'unknown') and st.health == 'ok' and not c.busy))

    def build_run_ready(self):
        receipt = self._build_copy_receipt
        return bool(self.guided_available('run') and receipt is not None and
                    receipt['session'] is self.controller.session and
                    receipt.get('source_revision', self.workbench.source_revision) == self.workbench.source_revision)

    def guided_plan(self, kind, payload):
        c = self.controller
        interval = self._files_mode
        return dict(kind=kind, payload=payload, session=c.session,
                    generation=self.control.generation, revision=self.workbench.source_revision,
                    inputs=self.control.confirmation_inputs(), controls=c.live_controls,
                    files=interval, restore=c.model.status.mode == 'bridge' or bool(interval and interval.get('resume')))

    @staticmethod
    def guided_effects(plan):
        steps = []
        if plan['files'] is not None and plan['kind'] == 'run':
            steps.append('Finish file browsing')
        elif plan['files'] is None and (plan['restore'] or plan.get('deferred')):
            steps.append('Pause VGA')
        check_shell = plan['files'] is None or plan['kind'] == 'run'
        if check_shell:
            steps.append('check Linux shell')
        steps.append('copy' if plan['kind'] == 'copy' else 'Run')
        if plan['kind'] == 'copy':
            steps.append('finish file browsing')
        if plan['restore']:
            steps.append('restore VGA')
        effect = ' → '.join(steps) + '.'
        if plan.get('deferred'):
            effect += ' VGA stays stopped until Run restores it.'
        elif not plan['restore']:
            effect += ' VGA stays stopped.'
        if check_shell:
            effect += ' If a program still owns input, the shell check may reach it. A failed check stops this action.'
        if plan['kind'] == 'copy' and plan['files'] is None:
            effect += (' One short Inbox check first: a file with the same name and SHA-256 is reported'
                       ' already present and not copied.')
        if plan['kind'] == 'run':
            effect += (' Directly after this Copy on the same Session with no other guest operation, Run skips'
                       ' the shell check and rehash and checks the recorded inode, mode and size instead.')
        return effect + ' No program is interrupted or retried. Replacing an existing file needs a separate decision.'

    def confirm_guided(self, plan):
        c = self.controller
        if (not self.guided_available(plan['kind']) or c.session is not plan['session'] or
                self.control.generation != plan['generation'] or
                self.control.confirmation_inputs() != plan['inputs'] or
                c.live_controls is not plan['controls'] or self._files_mode is not plan['files']):
            raise ValueError('Copy/Run approval expired; review the action again')
        state = self._guided = dict(plan, stage='validating selected file', started=time.monotonic())
        self.control.tracker.capture(self.control.tracker.current)
        self.exit_keyboard()
        try:
            self.begin_guided(state)
        except (OSError, ValueError, RuntimeError) as exc:
            self.guided_fail(str(exc))
            raise

    def begin_guided(self, state):
        if self._guided is not state:
            return
        if self.saved_boundary(lambda: self.begin_guided(state), approved_guided=state):
            return
        self.require_current_build()
        c = self.controller
        if (c.session is not state['session'] or c.live_controls is not state['controls'] or
                self._files_mode is not state['files'] or
                self.control.confirmation_inputs() != state['inputs']):
            raise ValueError('Copy/Run inputs changed during validation')
        if state['kind'] == 'copy':
            item = state['payload']
            data = host.regular_bytes(Path(item['build_artifact']), file_limit(state['controls']))
            if host.digest(data) != item['build_sha256'] or len(data) != item['files'][0]['size']:
                raise ValueError('Build artifact changed since validation')
        elif self._build_copy_receipt is not state['payload']['receipt']:
            raise ValueError('Run copy receipt changed; review the action again')
        state['begun'] = True
        # Existing queues belong only to the old bridge and are discarded at release.
        if self._files_mode is not None:
            self._files_mode['resume'] = False
            if state['kind'] == 'copy':
                self.guided_copy()
            else:
                self.guided_close()
        elif c.model.status.mode == 'bridge':
            state.update(stage='pausing VGA', token=c.bridge_info.get('token'),
                         operation=c.operation_id, started=time.monotonic())
            c.results.pop('bridge', None)
            c.live_controls.exit.set()
        elif state['kind'] == 'run' and self.run_receipt_current(state['payload']['receipt']):
            # Copy's checked handback or present check left this shell verified; nothing ran since.
            self.guided_act(state)
        else:
            self.guided_sync()

    def guided_sync(self):
        c = self.controller
        self._guided.update(stage='checking Linux shell', started=time.monotonic())
        c.results.pop('sync', None)
        c.submit('sync')
        self._guided['operation'] = c.operation_id

    def guided_act(self, state):
        if self._guided is not state:
            return
        if self.saved_boundary(lambda: self.guided_act(state), approved_guided=state):
            return
        if self.workbench.source_revision != state['revision']:
            raise ValueError('Selected source changed; handoff stopped before Copy/Run')
        self.require_current_build()
        if state['kind'] == 'copy':
            self.guided_present_check(state)
        else:
            self.confirm_build_run(state['payload'])
            state['stage'] = 'preparing program'

    def guided_present_check(self, state):
        """Before the Files preflight: one short shell check for an identical Inbox file.

        With Session proof of a Files v4 guest it is the image's `n2l-hostd
        --check` (xxHash32); otherwise the one typed legacy `sha256sum` check.
        The guest is never probed to decide."""
        item = state['payload']['files'][0]
        proven = getattr(state['payload']['session'], 'mailbox_version', lambda: None)()
        if (proven == build_run.HOSTD_CHECK_FILES_VERSION and
                item['size'] <= build_run.HOSTD_CHECK_MAX_BYTES):
            data = host.regular_bytes(Path(state['payload']['build_artifact']), build_run.HOSTD_CHECK_MAX_BYTES)
            if len(data) != item['size'] or host.digest(data) != item['sha256']:
                raise ValueError('Build artifact changed since validation')
            xxh32 = digests.value(digests.XXH32, data)
            self._guided_present_exec(state, (digests.XXH32, xxh32,
                                              build_run.hostd_present_check(item['target'], item['size'], xxh32)))
            return
        legacy = build_run.present_check(item['target'], item['size'], item['sha256'])
        if legacy is None:
            self.guided_copy()
            return
        self._guided_present_exec(state, (digests.SHA256, legacy[1], legacy[0]))

    def _guided_present_exec(self, state, present):
        c = self.controller
        state.update(stage='checking Inbox copy', present=present, started=time.monotonic())
        c.results.pop('exec', None)
        c.submit('exec', present[2])
        state['operation'] = c.operation_id

    def guided_present_reply(self, state, body):
        item = state['payload']['files'][0]
        path = build_run.FPGA_INBOX + '/' + item['target']
        kind, expected, _ = state['present']
        if kind == digests.XXH32:
            identity = build_run.hostd_present_identity(body, expected, path, item['size'])
        else:
            identity = build_run.present_identity(body, expected, path, item['size'])
        if identity is not None:
            self.guided_present(identity, kind, expected if kind == digests.XXH32 else item['sha256'])
        else:
            self.guided_copy()

    def guided_present(self, identity, kind, value):
        """The Inbox already holds these exact bytes: a Run-eligible receipt without a transfer."""
        state = self._guided
        payload = state['payload']
        item = payload['files'][0]
        receipt = {'path': build_run.FPGA_INBOX + '/' + item['target'], 'bytes': item['size'],
                   'sha256': item['sha256'], 'direction': 'to-fpga', 'already_present': True,
                   'identity': identity, 'check': {'alg': kind, 'value': value}, 'verified_by': 'guest-' + kind}
        self._build_copy_receipt = dict(receipt, session=payload['session'],
                                        operations=getattr(payload['session'], 'guest_operations', None),
                                        source_revision=self.workbench.source_revision,
                                        artifact=payload['build_artifact'])
        job = self.control.jobs.get(state.get('_control_job'))
        if job is not None:
            job['result'] = dict(job['result'] or {}, files_copied=0, bytes=0, direction='host',
                                 already_present=True,
                                 copied={k: receipt[k] for k in ('path', 'sha256', 'bytes', 'already_present')})
        self.workspace.progress = (f"Already present: {receipt['path']} has SHA-256 {receipt['sha256']}; "
                                   'no transfer')
        self.controller.model.log.append(self.workspace.progress)
        self.guided_restore()

    def guided_copy(self):
        state = self._guided
        self._build_copy_receipt = None
        self._copy = state['payload']
        state['stage'] = 'copying'
        self.workspace.progress = 'Preparing the verified file for Copy'
        if self._files_mode is None:
            self.start_files_mode(checked_sync=True)
            if self._files_mode is None:
                raise ValueError('Files could not start')
        self._files_mode['resume'] = False

    def guided_close(self):
        self._guided['stage'] = 'closing Files'
        self.confirm_finish_files(self._files_mode)

    def guided_fail(self, message, code='unresolved'):
        state = self._guided
        if state is None:
            return
        key = state.get('_control_job')
        job = self.control.jobs.get(key)
        if job:
            previous = job['error']
            job['error'] = {'code': previous['code'] if previous else code,
                            'message': ((previous['message'] + '; ') if previous else '') + message}
            job['result'] = dict(job['result'] or {}, phase=state['stage'],
                                 vga_restored=False if state['restore'] else None)
        # Do not let an already tracked sub-workflow advance after failed prep.
        if self._keyboard_run is not None and self._keyboard_run['stage'] == 'preparing':
            self._keyboard_run = None
        same_session = self.controller.session is state['session']
        if self._copy is not None:
            if same_session:
                self.cancel_copy()
            else:
                self._copy_fail('Linux session changed')
        if same_session and state['stage'] == 'restoring VGA' and self.controller.busy:
            self.controller.live_controls.exit.set()
        if self._files_mode and self._files_mode['stage'] in ('syncing', 'launching'):
            self._files_mode['stage'] = 'blocked; guided preparation stopped'
        if same_session and self._files_mode and self._files_mode['stage'] in ('active', 'returning') and self.controller.busy:
            self.controller.model.log.append(message)
            return
        self._guided = None
        self.note_error(message)

    def guided_restore(self):
        state, c = self._guided, self.controller
        if not state['restore']:
            self._guided = None
            return
        state.update(stage='restoring VGA', deadline=time.monotonic() + 10, frames=c.model.frame_updates)
        # Pause/close and shell-check completion each passed through Controller.poll,
        # draining the previous worker's progress before this new worker starts.
        # The sole Controller cannot have another producer during restoration.
        # Require both a new frame and live sample state, not a stale frame counter.
        c.bridge_info.pop('token', None)
        c.command('/bridge')
        state['restore_controls'] = c.live_controls
        state['operation'] = c.operation_id

    def advance_guided(self):
        state = self._guided
        if state is None:
            return
        c = self.controller
        job = self.control.jobs.get(state.get('_control_job'))
        try:
            if c.session is not state['session']:
                self.guided_fail('Session changed; handoff stopped. Inspect the current shell before another action.')
                return
            if c.live_blocked or c.model.status.health in ('faulted', 'quarantined'):
                self.guided_fail('Linux shell check or handback unproven; Copy/Run preparation stopped. '
                                 'Finish any foreground program deliberately and re-establish shell readiness.')
                return
            if job and (job['state'] == 'cancelling' or job['error']):
                if not state.get('begun'):
                    # Initial validation owns no device operation. The pre-existing
                    # mirror/Files worker belongs to its earlier job, not this one.
                    job['error'] = job['error'] or {'code': 'cancelled', 'message': 'cancelled before handoff'}
                    job['result'] = dict(job['result'] or {}, phase=state['stage'], vga_restored=None)
                    self._guided = None
                    return
                if state['stage'] == 'restoring VGA' and c.busy:
                    c.live_controls.exit.set()
                # Let in-flight bounded ownership checks settle; never advance into
                # sync, upload or input after cancellation. Close only our idle Files.
                if self._copy is not None:
                    if self._copy['stage'] not in ('cancelling', 'cancel-child', 'cancel-replace-read'):
                        self.cancel_copy()
                    return
                interval = self._files_mode
                if interval and interval['stage'] == 'active':
                    self.guided_close()
                    return
                if interval and interval['stage'] in ('syncing', 'launching'):
                    if c.busy:
                        return
                    self._files_mode = None
                if c.busy:
                    return
            if job and (job['error'] or job['state'] == 'cancelling'):
                self.guided_fail('Handoff stopped; inspect the recorded result before another action.',
                                 'cancelled' if job['state'] == 'cancelling' else 'unresolved')
                return
            interval = self._files_mode
            if interval and interval['stage'].startswith('blocked;'):
                self.guided_fail(interval['stage'] + '; handoff stopped. Inspect the shell before another action.')
                return
            stage = state['stage']
            if stage == 'pausing VGA' and not c.busy:
                result = c.results.get('bridge')
                if (c.operation_id != state['operation'] or c.live_controls is not state['controls'] or
                        not result or result['error'] or result.get('at', 0) < state['started'] or
                        not result['result'].get('released') or not state['token'] or
                        result['result'].get('token') != state['token']):
                    self.guided_fail('VGA release unproven; no shell check or Copy/Run was sent.')
                    return
                # Explicit plan consent permits this one bounded probe from unknown.
                # Never assign Linux mode based on release or old VGA contents.
                self.guided_sync()
            elif stage == 'checking Linux shell' and not c.busy:
                result = c.results.get('sync')
                if (c.operation_id != state['operation'] or not result or result['error'] or
                        result.get('at', 0) < state['started'] or result.get('result', {}).get('mode') != 'linux' or
                        c.model.status.mode != 'linux' or c.model.status.health != 'ok'):
                    reason = f" ({result['error']})" if result and result['error'] else ''
                    self.guided_fail(f'Linux shell check unproven{reason}; no Copy/Run was sent. Finish any foreground '
                                     'program deliberately and re-establish shell readiness.')
                    return
                state['stage'] = 'validating selected file'
                self.guided_act(state)
            elif stage == 'checking Inbox copy' and not c.busy:
                result = c.results.get('exec')
                if (c.operation_id != state['operation'] or not result or result['error'] or
                        result.get('at', 0) < state['started'] or c.model.status.mode != 'linux' or
                        c.model.status.health != 'ok'):
                    self.guided_fail('Inbox check unproven; no Copy was sent. Re-establish shell readiness.')
                    return
                self.guided_present_reply(state, result['result'])
            elif stage == 'copying' and self._copy is None:
                self.guided_close()
            elif stage == 'closing Files' and interval is None:
                if state['kind'] == 'run':
                    self.guided_sync()
                else:
                    self.guided_restore()
            elif stage in ('preparing program', 'starting program') and self._keyboard_run is None:
                if not job or not job['result'] or job['result'].get('status') != 'command sent':
                    self.guided_fail('Command delivery unproven; never replay automatically.')
                    return
                self.guided_restore()
            elif stage == 'restoring VGA':
                if (c.operation_id == state['operation'] and c.busy and c.live_controls is state['restore_controls'] and
                        c.live_controls is not None and c.live_controls.active and
                        c.model.status.mode == 'bridge' and c.bridge_info.get('token') and
                        c.model.frame_updates > state['frames'] and
                        c.model.sample_state == 'live sampled actual memory'):
                    if job:
                        job['result'] = dict(job['result'] or {}, vga_restored=True)
                        # The successful job does not own the lifetime of observation.
                        pair = ('console', state['operation'])
                        self.control.tracker.operations.pop(pair, None)
                        job['_operations'].discard(pair)
                    self._guided = None
                elif not c.busy or time.monotonic() >= state['deadline']:
                    self.guided_fail('VGA restoration unproven; the recorded Copy/Run result remains valid.')
        except (OSError, ValueError, RuntimeError) as exc:
            self.guided_fail(str(exc))
